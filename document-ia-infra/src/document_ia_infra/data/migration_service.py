import asyncio
import hashlib
import logging
import ssl
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

from document_ia_infra.data.data_settings import (
    AnalyticsDatabaseSettings,
    analytics_database_settings,
    database_settings,
)
from document_ia_infra.data.database import (
    DatabaseManager,
    database_manager,
    get_analytics_database_manager,
)
from document_ia_infra.data.schema_validation import validate_schema_identifier

logger = logging.getLogger(__name__)

# Backwards-compatible alias
_validate_schema_identifier = validate_schema_identifier

DEFAULT_MIGRATION_LOCK_TIMEOUT_SECONDS: float = 120.0
DEFAULT_MIGRATION_UPGRADE_TIMEOUT_SECONDS: float = 300.0


def _advisory_lock_key(scope: str) -> int:
    """Compute a deterministic signed int64 PostgreSQL advisory lock key."""
    digest = hashlib.sha256(f"document-ia:alembic:{scope}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _is_insufficient_privilege_error(exc: DBAPIError) -> bool:
    """Detect PostgreSQL SQLSTATE 42501 / InsufficientPrivilegeError across drivers."""
    orig = exc.orig
    if orig is None:
        return False
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if sqlstate == "42501":
        return True
    return type(orig).__name__ == "InsufficientPrivilegeError"


def _has_alembic_layout(directory: Path) -> bool:
    return (directory / "alembic.ini").is_file() and (directory / "alembic").is_dir()


def _find_project_root(
    current_file: Path | None = None,
    cwd: Path | None = None,
) -> Path:
    """Locate the directory containing ``alembic.ini`` and the ``alembic/`` folder.

    Resolution order:
    1. Packaged wheel bundle (``<module_dir>/_alembic``) — used in non-editable
       deployments (Docker Nix ``FROM scratch``, Scalingo ``UV_NO_EDITABLE=1``).
    2. Parents of the source file — used in local editable development
       (resolves to ``document-ia-infra/``).
    3. Current working directory and its parents.
    4. Container fallback ``/app``.
    """
    base_file = current_file if current_file is not None else Path(__file__)
    resolved_file = base_file.resolve()

    # 1. Packaged wheel resources (document_ia_infra/data/_alembic)
    bundled_dir = resolved_file.parent / "_alembic"
    if _has_alembic_layout(bundled_dir):
        return bundled_dir

    # 2. Source file parents (editable dev install -> document-ia-infra/)
    for p in resolved_file.parents:
        if _has_alembic_layout(p):
            return p

    # 3. Current working directory and its parents
    base_cwd = cwd if cwd is not None else Path.cwd()
    for p in (base_cwd, *base_cwd.parents):
        if _has_alembic_layout(p):
            return p

    # 4. Container fallback (/app)
    app_dir = Path("/app")
    if _has_alembic_layout(app_dir):
        return app_dir

    raise FileNotFoundError(
        "Unable to locate alembic.ini and alembic/ directory from "
        f"file={resolved_file} or cwd={base_cwd}."
    )


class MigrationService:
    def __init__(self, project_root: Path | None = None):
        root = project_root or _find_project_root()
        self.alembic_ini_path = root / "alembic.ini"
        self.alembic_script_location = root / "alembic"

    async def _get_db_revision(
        self, engine: AsyncEngine, schema: str | None = None
    ) -> str | None:
        """Retourne la révision Alembic en DB (ou None si table absente)."""
        if schema:
            validate_schema_identifier(schema)
            query = f'SELECT version_num FROM "{schema}".alembic_version'
        else:
            query = "SELECT version_num FROM alembic_version"
        async with engine.connect() as conn:
            try:
                res = await conn.exec_driver_sql(query)
                return res.scalar_one_or_none()
            except ProgrammingError:
                # table alembic_version absente
                return None

    def _revisions_between(
        self, cfg: Config, lower: str | None, upper: str | None
    ) -> list[str]:
        """
        Retourne la liste des révisions à appliquer pour aller de `lower` -> `upper`.
        - `lower` peut être None (équivaut à <base>)
        - L’ordre retourné est du plus ancien vers le plus récent.
        """
        script = ScriptDirectory.from_config(cfg)

        # Alembic itère à l’envers; on inverse à la fin pour un ordre chronologique
        lower_ref = lower or "base"
        upper_ref = upper or "head"

        revs = list(script.iterate_revisions(upper=upper_ref, lower=lower_ref))
        revs.reverse()  # ordre base -> head

        out: list[str] = []
        for r in revs:
            msg = (r.doc or "").strip()
            label = f"{r.revision}" if not msg else f"{r.revision} - {msg}"
            out.append(label)
        return out

    async def _run_migrations(
        self,
        *,
        db_url: str,
        engine: AsyncEngine,
        label: str,
        schema: str | None = None,
        is_analytics: bool = False,
        ssl_context: ssl.SSLContext | bool | str | None = None,
        lock_timeout_seconds: float = DEFAULT_MIGRATION_LOCK_TIMEOUT_SECONDS,
        upgrade_timeout_seconds: float = DEFAULT_MIGRATION_UPGRADE_TIMEOUT_SECONDS,
    ) -> None:
        if schema:
            validate_schema_identifier(schema)

        cfg = Config(str(self.alembic_ini_path))
        # Pass the DB URL via attributes rather than set_main_option("sqlalchemy.url", ...)
        # to bypass ConfigParser %-interpolation (prevents crashes & credential leaks
        # when passwords contain percent-encoded or literal '%' characters).
        cfg.attributes["sqlalchemy_url"] = db_url
        cfg.set_main_option("script_location", str(self.alembic_script_location))
        # Ne pas laisser Alembic reconfigurer les logs
        cfg.attributes["skip_file_config"] = True
        cfg.attributes["is_analytics"] = is_analytics
        cfg.attributes["ssl_context"] = ssl_context
        if schema:
            cfg.attributes["schema"] = schema

        scope = f"{'analytics' if is_analytics else 'main'}:{schema or 'public'}"
        lock_key = _advisory_lock_key(scope)

        logger.info(
            "Acquiring PostgreSQL advisory lock for Alembic migrations %s (scope=%s, key=%d)...",
            label,
            scope,
            lock_key,
        )

        async with engine.connect() as raw_conn:
            # Use AUTOCOMMIT so the dedicated lock connection stays `idle` rather
            # than `idle in transaction` while `command.upgrade()` runs (up to 300s).
            lock_conn = await raw_conn.execution_options(isolation_level="AUTOCOMMIT")
            lock_acquired = False
            try:
                try:
                    await asyncio.wait_for(
                        lock_conn.execute(
                            text("SELECT pg_advisory_lock(:lock_key)"),
                            {"lock_key": lock_key},
                        ),
                        timeout=lock_timeout_seconds,
                    )
                except BaseException as exc:
                    if isinstance(exc, TimeoutError):
                        logger.error(
                            "Timed out after %.1fs acquiring PostgreSQL advisory lock "
                            "for Alembic migrations %s (scope=%s, key=%d)",
                            lock_timeout_seconds,
                            label,
                            scope,
                            lock_key,
                        )
                    # Physically close the pooled connection so a lock acquired right
                    # before timeout/cancellation cannot remain held in the pool.
                    try:
                        await lock_conn.invalidate()
                    except Exception:
                        logger.warning(
                            "Failed to invalidate lock connection after acquisition failure "
                            "for Alembic migrations %s (scope=%s, key=%d).",
                            label,
                            scope,
                            lock_key,
                            exc_info=True,
                        )
                    raise

                lock_acquired = True
                logger.info(
                    "Acquired PostgreSQL advisory lock for Alembic migrations %s (scope=%s, key=%d)",
                    label,
                    scope,
                    lock_key,
                )

                before = await self._get_db_revision(engine, schema=schema)

                logger.info(
                    "Démarrage des migrations Alembic %s -> head (rév. avant: %s)",
                    label,
                    before or "<base>",
                )

                # Upgrade (bloquant, dans un thread) + timeout
                await asyncio.wait_for(
                    asyncio.to_thread(command.upgrade, cfg, "head"),
                    timeout=upgrade_timeout_seconds,
                )

                after = await self._get_db_revision(engine, schema=schema)

                if before == after:
                    logger.info(
                        "Aucune migration à appliquer %s (DB déjà à jour). Rév. courante: %s",
                        label,
                        after or "<base>",
                    )
                else:
                    applied = self._revisions_between(cfg, lower=before, upper=after)
                    if applied:
                        logger.info(
                            "Migrations appliquées %s (%d): %s",
                            label,
                            len(applied),
                            ", ".join(applied),
                        )
                    else:
                        logger.info(
                            "Migrations appliquées %s (bornes): %s -> %s",
                            label,
                            before or "<base>",
                            after or "<inconnue>",
                        )

                logger.info(
                    "Révision %s avant: %s | après: %s",
                    label,
                    before or "<base>",
                    after or "<inconnue>",
                )
                logger.info("Migrations Alembic %s terminées avec succès ✅", label)
            finally:
                if lock_acquired:
                    try:
                        await lock_conn.execute(
                            text("SELECT pg_advisory_unlock(:lock_key)"),
                            {"lock_key": lock_key},
                        )
                        logger.info(
                            "Released PostgreSQL advisory lock for Alembic migrations %s (scope=%s, key=%d)",
                            label,
                            scope,
                            lock_key,
                        )
                    except Exception:
                        logger.warning(
                            "Failed to explicitly release PostgreSQL advisory lock "
                            "for Alembic migrations %s (scope=%s, key=%d); "
                            "invalidating connection to force session close and lock release.",
                            label,
                            scope,
                            lock_key,
                            exc_info=True,
                        )
                        try:
                            await lock_conn.invalidate()
                        except Exception:
                            logger.warning(
                                "Failed to invalidate lock connection for Alembic migrations "
                                "%s (scope=%s, key=%d).",
                                label,
                                scope,
                                lock_key,
                                exc_info=True,
                            )
                    except BaseException:
                        logger.warning(
                            "Interrupted while releasing PostgreSQL advisory lock "
                            "for Alembic migrations %s (scope=%s, key=%d); "
                            "invalidating connection to force session close and lock release.",
                            label,
                            scope,
                            lock_key,
                            exc_info=True,
                        )
                        try:
                            await lock_conn.invalidate()
                        except Exception:
                            logger.warning(
                                "Failed to invalidate lock connection for Alembic migrations "
                                "%s (scope=%s, key=%d).",
                                label,
                                scope,
                                lock_key,
                                exc_info=True,
                            )
                        raise

    async def auto_migrate(self) -> None:
        await self._run_migrations(
            db_url=database_settings.get_database_url(async_connection=True),
            engine=database_manager.async_engine,
            label="(base applicative)",
            is_analytics=False,
            ssl_context=database_settings.get_ssl_context(),
        )

    async def auto_migrate_analytics(
        self,
        *,
        db_settings: AnalyticsDatabaseSettings | None = None,
        db_manager: DatabaseManager | None = None,
    ) -> None:
        """Applique la chaîne de migrations à la base analytics.

        Le schéma complet est créé (dont des tables non répliquées qui restent
        vides), garantissant une parité stricte pour organization et
        event_store. La migration de seed applicative (``4f4ecb83db27``) est
        ignorée via ``is_analytics=True``.

        Compatible PostgreSQL 16 moindre privilège : vérifie d'abord l'existence
        du schéma dans ``information_schema.schemata`` avant d'exécuter
        ``CREATE SCHEMA`` afin d'éviter un échec ``42501`` lorsque le rôle ne
        dispose pas du privilège ``CREATE`` sur la base.
        """
        settings = (
            db_settings if db_settings is not None else analytics_database_settings
        )
        if not settings.is_configured():
            logger.info(
                "Base analytics non configurée (ANALYTICS_*), migration ignorée."
            )
            return

        schema = settings.POSTGRES_SCHEMA
        analytics_manager = (
            db_manager if db_manager is not None else get_analytics_database_manager()
        )

        if schema:
            validate_schema_identifier(schema)
            async with analytics_manager.async_engine.begin() as conn:
                exists_res = await conn.execute(
                    text(
                        "SELECT 1 FROM information_schema.schemata "
                        "WHERE schema_name = :schema"
                    ),
                    {"schema": schema},
                )
                if exists_res.scalar_one_or_none() is not None:
                    logger.info(
                        "Schéma PostgreSQL '%s' déjà existant, CREATE SCHEMA ignoré.",
                        schema,
                    )
                else:
                    try:
                        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                    except DBAPIError as exc:
                        if _is_insufficient_privilege_error(exc):
                            raise PermissionError(
                                f"PostgreSQL schema '{schema}' does not exist and the "
                                "database role lacks CREATE privilege on the database. "
                                "Pre-create the schema (e.g. via infrastructure tooling) "
                                "or grant CREATE privilege."
                            ) from exc
                        raise
                    logger.info("Schéma PostgreSQL '%s' créé avec succès.", schema)

        await self._run_migrations(
            db_url=settings.get_database_url(async_connection=True),
            engine=analytics_manager.async_engine,
            label=f"(base analytics, schema: {schema or 'public'})",
            schema=schema,
            is_analytics=True,
            ssl_context=settings.get_ssl_context(),
        )


migration_service = MigrationService()
