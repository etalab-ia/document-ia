import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import contextmanager
from typing import Any, Dict, Generator, Optional

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.asyncio.session import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from document_ia_infra.data.data_settings import (
    DatabaseSettings,
    analytics_database_settings,
    normalize_ssl_mode,
    validate_ssl_root_cert_path,
)
from document_ia_infra.data.data_settings import database_settings as settings
from document_ia_infra.data.schema_validation import validate_schema_identifier

logger = logging.getLogger(__name__)


def build_sync_connect_args(
    db_settings: DatabaseSettings,
    base_connect_args: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build psycopg2-compatible ``connect_args`` from ``DatabaseSettings``."""
    sync_connect_args: dict[str, Any] = (
        dict(base_connect_args) if base_connect_args is not None else {}
    )
    sync_connect_args.pop("ssl", None)

    ssl_mode = normalize_ssl_mode(db_settings.POSTGRES_SSL_MODE)
    if ssl_mode is not None:
        sync_connect_args["sslmode"] = ssl_mode

    if ssl_mode in ("verify-ca", "verify-full") and db_settings.POSTGRES_SSL_ROOT_CERT:
        normalized_cert = db_settings.POSTGRES_SSL_ROOT_CERT.strip()
        if normalized_cert:
            cert_path = validate_ssl_root_cert_path(normalized_cert)
            sync_connect_args["sslrootcert"] = str(cert_path)

    if db_settings.POSTGRES_SCHEMA:
        schema = validate_schema_identifier(db_settings.POSTGRES_SCHEMA)
        sync_connect_args.pop("server_settings", None)
        sync_connect_args["options"] = f'-c search_path="{schema}",public'

    return sync_connect_args


class Base(DeclarativeBase):
    pass


class DatabaseManager:
    def __init__(
        self,
        *,
        db_settings: DatabaseSettings = settings,
        pool_size: int = settings.DB_POOL_SIZE,
        max_overflow: int = settings.DB_MAX_OVERFLOW,
        pool_timeout: int = settings.DB_POOL_TIMEOUT,
        pool_recycle: int = settings.DB_POOL_RECYCLE,
        pool_pre_ping: bool = settings.DB_POOL_PRE_PING,
        use_null_pool: bool = False,
    ):
        self.db_settings = db_settings
        self.use_null_pool = use_null_pool
        self.engine_kwargs: Dict[str, Any] = {
            "echo": False,
            "future": True,
            "hide_parameters": True,
        }

        self.ssl_context = db_settings.get_ssl_context()
        if self.ssl_context is not None:
            self.engine_kwargs["connect_args"] = {"ssl": self.ssl_context}

        if db_settings.POSTGRES_SCHEMA:
            schema = validate_schema_identifier(db_settings.POSTGRES_SCHEMA)
            connect_args = self.engine_kwargs.setdefault("connect_args", {})
            server_settings = connect_args.setdefault("server_settings", {})
            server_settings["search_path"] = f'"{schema}", public'

        if use_null_pool:
            self.async_engine = create_async_engine(
                db_settings.get_database_url(async_connection=True),
                poolclass=NullPool,
                **self.engine_kwargs,
            )
        else:
            self.async_engine = create_async_engine(
                db_settings.get_database_url(async_connection=True),
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout,
                pool_recycle=pool_recycle,
                pool_pre_ping=pool_pre_ping,
                **self.engine_kwargs,
            )

        # Session factory for async usage (API/worker)
        self.local_session = async_sessionmaker(
            bind=self.async_engine, class_=AsyncSession, expire_on_commit=False
        )

        # Lazy sync engine/session for Streamlit/scripts only
        self._sync_engine: Optional[Any] = None
        self._sync_session_factory: Optional[sessionmaker[Session]] = None

    async def async_get_db(self) -> AsyncGenerator[AsyncSession, None]:
        async with self.local_session() as db:
            yield db

    # --- Sync helpers (lazy init) ---
    def _ensure_sync_engine(self) -> None:
        if self._sync_engine is not None and self._sync_session_factory is not None:
            return
        sync_engine_kwargs = {**self.engine_kwargs}
        sync_connect_args = build_sync_connect_args(
            self.db_settings,
            base_connect_args=sync_engine_kwargs.get("connect_args"),
        )
        if sync_connect_args:
            sync_engine_kwargs["connect_args"] = sync_connect_args
        else:
            sync_engine_kwargs.pop("connect_args", None)
        # NullPool to avoid holding connections in sync contexts
        sync_engine_kwargs["poolclass"] = NullPool
        self._sync_engine = create_engine(
            self.db_settings.get_database_url(async_connection=False),
            **sync_engine_kwargs,
        )
        self._sync_session_factory = sessionmaker(
            bind=self._sync_engine,
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

    def get_sync_session(self) -> Session:
        self._ensure_sync_engine()
        assert self._sync_session_factory is not None
        return self._sync_session_factory()

    @contextmanager
    def sync_session_context(self) -> Generator[Session, None, None]:
        self._ensure_sync_engine()
        assert self._sync_session_factory is not None
        session = self._sync_session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    async def dispose_async(self) -> None:
        try:
            await self.async_engine.dispose()
        finally:
            try:
                if self._sync_engine is not None:
                    self._sync_engine.dispose()
            except Exception:
                pass


database_manager = DatabaseManager()

# Instantiated lazily (not at import time) because it requires the ANALYTICS_* environment variables.
_analytics_database_manager: Optional[DatabaseManager] = None


def get_analytics_database_manager() -> DatabaseManager:
    """Return the shared analytics DatabaseManager, building it on first use."""
    global _analytics_database_manager
    if _analytics_database_manager is None:
        _analytics_database_manager = DatabaseManager(
            db_settings=analytics_database_settings
        )
    return _analytics_database_manager
