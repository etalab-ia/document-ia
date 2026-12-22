import ssl
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from document_ia_infra.core.BaseDocumentIaSettings import BaseDocumentIaSettings

VALID_POSTGRES_SSL_MODES = frozenset(
    {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
)


def normalize_ssl_mode(value: str | None) -> str | None:
    """Normalize and validate a PostgreSQL SSL mode value.

    Strips whitespace, lowercases, maps empty strings to ``None``, and raises
    ``ValueError`` (without echoing the raw input) if the mode is unsupported.
    """
    if value is None:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    if normalized not in VALID_POSTGRES_SSL_MODES:
        raise ValueError(
            "Invalid POSTGRES_SSL_MODE value. "
            f"Expected one of: {sorted(VALID_POSTGRES_SSL_MODES)}."
        )
    return normalized


def validate_ssl_root_cert_path(cert_path: str) -> Path:
    """Validate that a PostgreSQL CA root certificate path exists and is a readable file.

    Fails closed by raising ``ValueError`` without leaking file contents.
    """
    path = Path(cert_path)
    try:
        if not path.exists():
            raise ValueError(
                "POSTGRES_SSL_ROOT_CERT points to a file that does not exist."
            )
        if not path.is_file():
            raise ValueError("POSTGRES_SSL_ROOT_CERT must point to a regular file.")
        with path.open("rb"):
            pass
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError("POSTGRES_SSL_ROOT_CERT is not readable.") from exc
    return path


class DatabaseSettings(BaseDocumentIaSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True)

    POSTGRES_DB: str | None = Field(default=None)
    POSTGRES_HOST: str | None = Field(default=None)
    POSTGRES_PORT: int = Field(default=5432)
    POSTGRES_SSL_MODE: str | None = Field(default=None)
    POSTGRES_SSL_ROOT_CERT: str | None = Field(default=None)

    POSTGRES_USER: str | None = Field(default=None)
    POSTGRES_PASSWORD: SecretStr | None = Field(default=None)
    POSTGRES_SCHEMA: str | None = Field(default=None)

    POSTGRESQL_URL: str | None = Field(default=None)

    WEBHOOK_SECRET_ENCRYPTION_KEY: SecretStr | None = Field(default=None)

    DB_POOL_SIZE: int = Field(default=5, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=5, ge=0)
    DB_POOL_TIMEOUT: int = Field(default=30)  # seconds to wait
    DB_POOL_RECYCLE: int = Field(default=1800)  # seconds to recycle
    DB_POOL_PRE_PING: bool = Field(default=True)
    WORKER_DB_MAX_CONNECTIONS: int | None = Field(default=None, ge=1)

    @field_validator("POSTGRES_SSL_MODE")
    @classmethod
    def _validate_ssl_mode(cls, value: str | None) -> str | None:
        return normalize_ssl_mode(value)

    @field_validator("POSTGRES_SSL_ROOT_CERT")
    @classmethod
    def _normalize_ssl_root_cert(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        return normalized

    def _sanitize_postgresql_url(self, url: str, async_connection: bool = False) -> str:
        """Sanitize PostgreSQL URL by removing unsupported SSL parameters."""
        parsed = urlparse(url)

        # Remove query parameters that asyncpg doesn't support
        # asyncpg handles SSL through the ssl parameter, not URL parameters
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"

        # Convert postgres:// or postgresql:// to postgresql+asyncpg:// or postgresql+psycopg2://
        clean_url = clean_url.replace("postgres://", "postgresql://")

        if async_connection:
            if not clean_url.startswith("postgresql+asyncpg://"):
                clean_url = clean_url.replace("postgresql://", "postgresql+asyncpg://")
        else:
            if not (
                clean_url.startswith("postgresql+psycopg2://")
                or clean_url.startswith("postgresql+psycopg://")
            ):
                clean_url = clean_url.replace("postgresql://", "postgresql+psycopg2://")

        return clean_url

    def _create_postgresql_url(
        self,
        user: str,
        password: str,
        host: str,
        port: int,
        db: str,
        async_connection: bool = False,
    ) -> str:
        """Create PostgreSQL URL."""
        return self._sanitize_postgresql_url(
            f"postgresql://{user}:{password}@{host}:{port}/{db}", async_connection
        )

    # Build database URI from individual components or use POSTGRESQL_URL
    def get_database_url(self, async_connection: bool = False) -> str:
        # If POSTGRESQL_URL is provided, use it directly
        if self.POSTGRESQL_URL:
            return self._sanitize_postgresql_url(self.POSTGRESQL_URL, async_connection)

        # Fallback to individual components
        if not all(
            [
                self.POSTGRES_HOST is not None,
                self.POSTGRES_DB is not None,
                self.POSTGRES_USER is not None,
                self.POSTGRES_PASSWORD is not None,
            ]
        ):
            raise ValueError("Missing required PostgreSQL configuration")

        assert self.POSTGRES_PASSWORD is not None
        password = self.POSTGRES_PASSWORD.get_secret_value()

        return self._create_postgresql_url(
            self.POSTGRES_USER or "",
            password,
            self.POSTGRES_HOST or "",
            self.POSTGRES_PORT or 5432,
            self.POSTGRES_DB or "",
            async_connection,
        )

    def get_ssl_context(self) -> ssl.SSLContext | bool | str | None:
        """Build the asyncpg ``ssl`` parameter for PostgreSQL connections."""
        ssl_mode = normalize_ssl_mode(self.POSTGRES_SSL_MODE)
        if ssl_mode is None:
            return None

        if ssl_mode == "disable":
            return False

        if ssl_mode in ("allow", "prefer"):
            return ssl_mode

        if ssl_mode == "require":
            # Require TLS encryption without CA verification (libpq sslmode=require).
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE
            return ssl_context

        # verify-ca / verify-full
        cafile: str | None = None
        if self.POSTGRES_SSL_ROOT_CERT is not None:
            normalized_cert = self.POSTGRES_SSL_ROOT_CERT.strip()
            if normalized_cert:
                cafile = str(validate_ssl_root_cert_path(normalized_cert))

        try:
            ssl_context = ssl.create_default_context(cafile=cafile)
        except (ssl.SSLError, OSError) as exc:
            raise ValueError(
                "Failed to load CA certificate from POSTGRES_SSL_ROOT_CERT."
            ) from exc

        ssl_context.check_hostname = ssl_mode == "verify-full"
        ssl_context.verify_mode = ssl.CERT_REQUIRED
        return ssl_context

    def is_configured(self) -> bool:
        """Whether enough settings are present to build a database URL."""
        if self.POSTGRESQL_URL:
            return True
        return all(
            [
                self.POSTGRES_HOST is not None,
                self.POSTGRES_DB is not None,
                self.POSTGRES_USER is not None,
                self.POSTGRES_PASSWORD is not None,
            ]
        )


class AnalyticsDatabaseSettings(DatabaseSettings):
    """Connection settings for the analytics destination database.

    Reuses DatabaseSettings' URL/SSL logic but reads dedicated ANALYTICS_* env
    vars so the analytics database is fully independent from the main one.
    """

    POSTGRESQL_URL: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRESQL_URL"
    )
    POSTGRES_DB: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_DB"
    )
    POSTGRES_HOST: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_HOST"
    )
    POSTGRES_PORT: int = Field(default=5432, validation_alias="ANALYTICS_POSTGRES_PORT")
    POSTGRES_SSL_MODE: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_SSL_MODE"
    )
    POSTGRES_SSL_ROOT_CERT: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_SSL_ROOT_CERT"
    )
    POSTGRES_USER: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_USER"
    )
    POSTGRES_PASSWORD: SecretStr | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_PASSWORD"
    )
    POSTGRES_SCHEMA: str | None = Field(
        default=None, validation_alias="ANALYTICS_POSTGRES_SCHEMA"
    )


database_settings = DatabaseSettings()
analytics_database_settings = AnalyticsDatabaseSettings()
