import asyncio
import importlib.util
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import DBAPIError, ProgrammingError

from document_ia_infra.data import migrate as migrate_cli
from document_ia_infra.data.data_settings import DatabaseSettings
from document_ia_infra.data.database import DatabaseManager
from document_ia_infra.data.migration_service import (
    MigrationService,
    _advisory_lock_key,
    _find_project_root,
)
from document_ia_infra.data.schema_validation import validate_schema_identifier

from .ssl_test_helpers import write_test_ca_cert


def _make_scalar_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


def _make_mock_engine_with_lock_conn() -> tuple[MagicMock, AsyncMock]:
    raw_conn = AsyncMock()
    mock_lock_conn = AsyncMock()
    mock_lock_conn.invalidate = AsyncMock()
    raw_conn.execution_options = AsyncMock(return_value=mock_lock_conn)
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__aenter__.return_value = raw_conn
    return mock_engine, mock_lock_conn


@pytest.mark.asyncio
async def test_auto_migrate_analytics_preexisting_schema_skips_create_schema() -> None:
    service = MigrationService()
    fake_ssl = ssl.create_default_context()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = "data_prod"
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/analytics"
    )
    mock_settings.get_ssl_context.return_value = fake_ssl

    mock_conn = AsyncMock()
    mock_conn.execute.return_value = _make_scalar_result(1)
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__aenter__.return_value = mock_conn

    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with patch.object(
        service, "_run_migrations", new_callable=AsyncMock
    ) as mock_run_migrations:
        await service.auto_migrate_analytics(
            db_settings=mock_settings,
            db_manager=mock_manager,
        )

        # Only the information_schema.schemata check must be executed; no CREATE SCHEMA
        mock_conn.execute.assert_awaited_once()
        sql_text = str(mock_conn.execute.call_args[0][0])
        assert "information_schema.schemata" in sql_text
        assert mock_conn.execute.call_args[0][1] == {"schema": "data_prod"}

        mock_run_migrations.assert_awaited_once_with(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/analytics",
            engine=mock_engine,
            label="(base analytics, schema: data_prod)",
            schema="data_prod",
            is_analytics=True,
            ssl_context=fake_ssl,
        )


@pytest.mark.asyncio
async def test_auto_migrate_analytics_missing_schema_creates_schema_then_migrates() -> (
    None
):
    service = MigrationService()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = "custom_analytics"
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/db"
    )
    mock_settings.get_ssl_context.return_value = None

    mock_conn = AsyncMock()
    mock_conn.execute.side_effect = [
        _make_scalar_result(None),  # schema does not exist
        MagicMock(),  # CREATE SCHEMA succeeds
    ]
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__aenter__.return_value = mock_conn

    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with (
        patch(
            "document_ia_infra.data.migration_service.analytics_database_settings",
            mock_settings,
        ),
        patch(
            "document_ia_infra.data.migration_service.get_analytics_database_manager",
            return_value=mock_manager,
        ),
        patch.object(
            service, "_run_migrations", new_callable=AsyncMock
        ) as mock_run_migrations,
    ):
        await service.auto_migrate_analytics()

        assert mock_conn.execute.await_count == 2
        first_sql = str(mock_conn.execute.call_args_list[0][0][0])
        second_sql = str(mock_conn.execute.call_args_list[1][0][0])
        assert "information_schema.schemata" in first_sql
        assert second_sql == 'CREATE SCHEMA "custom_analytics"'

        mock_run_migrations.assert_awaited_once_with(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/db",
            engine=mock_engine,
            label="(base analytics, schema: custom_analytics)",
            schema="custom_analytics",
            is_analytics=True,
            ssl_context=None,
        )


@pytest.mark.asyncio
async def test_auto_migrate_analytics_missing_schema_without_create_privilege_raises_permission_error() -> (
    None
):
    service = MigrationService()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = "data_staging"
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/analytics"
    )
    mock_settings.get_ssl_context.return_value = None

    class InsufficientPrivilegeError(Exception):
        sqlstate = "42501"

    pg_exc = ProgrammingError(
        'CREATE SCHEMA "data_staging"',
        {},
        InsufficientPrivilegeError("permission denied for database docia_analytics"),
    )

    mock_conn = AsyncMock()
    mock_conn.execute.side_effect = [
        _make_scalar_result(None),
        pg_exc,
    ]
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__aenter__.return_value = mock_conn

    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with patch.object(
        service, "_run_migrations", new_callable=AsyncMock
    ) as mock_run_migrations:
        with pytest.raises(PermissionError, match="data_staging"):
            await service.auto_migrate_analytics(
                db_settings=mock_settings,
                db_manager=mock_manager,
            )

        mock_run_migrations.assert_not_called()


@pytest.mark.asyncio
async def test_auto_migrate_analytics_reraises_non_privilege_dbapi_error() -> None:
    service = MigrationService()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = "data_staging"
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/analytics"
    )
    mock_settings.get_ssl_context.return_value = None

    class DiskFullError(Exception):
        sqlstate = "53100"

    db_exc = DBAPIError.instance(
        'CREATE SCHEMA "data_staging"',
        {},
        DiskFullError("could not write"),
        Exception,
    )

    mock_conn = AsyncMock()
    mock_conn.execute.side_effect = [
        _make_scalar_result(None),
        db_exc,
    ]
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__aenter__.return_value = mock_conn

    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with patch.object(
        service, "_run_migrations", new_callable=AsyncMock
    ) as mock_run_migrations:
        with pytest.raises(DBAPIError):
            await service.auto_migrate_analytics(
                db_settings=mock_settings,
                db_manager=mock_manager,
            )

        mock_run_migrations.assert_not_called()


@pytest.mark.parametrize(
    "invalid_schema",
    [
        'data_prod"; DROP TABLE organization; --',
        "123_starts_with_digit",
        "has-dash",
        "has space",
        "",
        "schema.nested",
    ],
)
@pytest.mark.asyncio
async def test_auto_migrate_analytics_rejects_invalid_schema_identifier(
    invalid_schema: str,
) -> None:
    with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
        validate_schema_identifier(invalid_schema)

    if not invalid_schema:
        return

    service = MigrationService()
    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = invalid_schema

    mock_manager = MagicMock()
    mock_manager.async_engine = MagicMock()

    with patch.object(
        service, "_run_migrations", new_callable=AsyncMock
    ) as mock_run_migrations:
        with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
            await service.auto_migrate_analytics(
                db_settings=mock_settings,
                db_manager=mock_manager,
            )

        mock_manager.async_engine.begin.assert_not_called()
        mock_run_migrations.assert_not_called()


@pytest.mark.asyncio
async def test_get_db_revision_queries_qualified_schema_without_public_fallback() -> (
    None
):
    service = MigrationService()

    mock_conn = AsyncMock()
    mock_conn.exec_driver_sql.return_value = _make_scalar_result("rev_123")
    mock_engine = MagicMock()
    mock_engine.connect.return_value.__aenter__.return_value = mock_conn

    rev = await service._get_db_revision(mock_engine, schema="data_dev")

    assert rev == "rev_123"
    mock_conn.exec_driver_sql.assert_awaited_once_with(
        'SELECT version_num FROM "data_dev".alembic_version'
    )

    # When the schema's alembic_version table does not exist yet, return None
    # without falling back to public.alembic_version.
    mock_conn.exec_driver_sql.reset_mock()
    mock_conn.exec_driver_sql.side_effect = ProgrammingError(
        'SELECT version_num FROM "data_dev".alembic_version',
        {},
        Exception('relation "data_dev.alembic_version" does not exist'),
    )
    missing_rev = await service._get_db_revision(mock_engine, schema="data_dev")
    assert missing_rev is None
    mock_conn.exec_driver_sql.assert_awaited_once_with(
        'SELECT version_num FROM "data_dev".alembic_version'
    )


def test_validate_schema_identifier_does_not_echo_raw_value() -> None:
    secret_url = "postgresql://admin:super_secret_password@db.internal:5432/analytics"
    with pytest.raises(ValueError) as exc_info:
        validate_schema_identifier(secret_url)

    message = str(exc_info.value)
    assert f"length={len(secret_url)}" in message
    assert "super_secret_password" not in message
    assert secret_url not in message


def test_database_manager_quotes_and_validates_postgres_schema() -> None:
    valid_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:pass@localhost:5432/analytics",
        POSTGRES_SCHEMA="Data_Prod",
    )

    with (
        patch(
            "document_ia_infra.data.database.create_async_engine"
        ) as mock_async_engine,
        patch("document_ia_infra.data.database.create_engine") as mock_sync_engine,
    ):
        manager = DatabaseManager(db_settings=valid_settings)
        assert manager.engine_kwargs["hide_parameters"] is True
        assert (
            manager.engine_kwargs["connect_args"]["server_settings"]["search_path"]
            == '"Data_Prod", public'
        )
        mock_async_engine.assert_called_once()

        manager._ensure_sync_engine()
        mock_sync_engine.assert_called_once()
        sync_kwargs = mock_sync_engine.call_args.kwargs
        assert (
            sync_kwargs["connect_args"]["options"]
            == '-c search_path="Data_Prod",public'
        )
        assert "server_settings" not in sync_kwargs["connect_args"]

    invalid_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:pass@localhost:5432/analytics",
        POSTGRES_SCHEMA='bad"; DROP TABLE organization; --',
    )
    with patch("document_ia_infra.data.database.create_async_engine") as mock_engine:
        with pytest.raises(ValueError) as exc_info:
            DatabaseManager(db_settings=invalid_settings)
        assert "DROP TABLE" not in str(exc_info.value)
        mock_engine.assert_not_called()


@pytest.mark.asyncio
async def test_auto_migrate_analytics_without_schema() -> None:
    service = MigrationService()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = True
    mock_settings.POSTGRES_SCHEMA = None
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/db"
    )
    mock_settings.get_ssl_context.return_value = None

    mock_engine = MagicMock()
    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with (
        patch(
            "document_ia_infra.data.migration_service.analytics_database_settings",
            mock_settings,
        ),
        patch(
            "document_ia_infra.data.migration_service.get_analytics_database_manager",
            return_value=mock_manager,
        ),
        patch.object(
            service, "_run_migrations", new_callable=AsyncMock
        ) as mock_run_migrations,
    ):
        await service.auto_migrate_analytics()

        mock_engine.begin.assert_not_called()
        mock_run_migrations.assert_awaited_once_with(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/db",
            engine=mock_engine,
            label="(base analytics, schema: public)",
            schema=None,
            is_analytics=True,
            ssl_context=None,
        )


@pytest.mark.asyncio
async def test_auto_migrate_analytics_skipped_when_not_configured() -> None:
    service = MigrationService()

    mock_settings = MagicMock()
    mock_settings.is_configured.return_value = False

    mock_manager = MagicMock()

    with patch.object(
        service, "_run_migrations", new_callable=AsyncMock
    ) as mock_run_migrations:
        await service.auto_migrate_analytics(
            db_settings=mock_settings,
            db_manager=mock_manager,
        )

        mock_run_migrations.assert_not_called()
        mock_manager.async_engine.begin.assert_not_called()


@pytest.mark.asyncio
async def test_auto_migrate_passes_is_analytics_false_and_ssl_context() -> None:
    service = MigrationService()
    fake_ssl = ssl.create_default_context()

    mock_settings = MagicMock()
    mock_settings.get_database_url.return_value = (
        "postgresql+asyncpg://user:pass@localhost:5432/main"
    )
    mock_settings.get_ssl_context.return_value = fake_ssl

    mock_engine = MagicMock()
    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with (
        patch(
            "document_ia_infra.data.migration_service.database_settings",
            mock_settings,
        ),
        patch(
            "document_ia_infra.data.migration_service.database_manager",
            mock_manager,
        ),
        patch.object(
            service, "_run_migrations", new_callable=AsyncMock
        ) as mock_run_migrations,
    ):
        await service.auto_migrate()

        mock_run_migrations.assert_awaited_once_with(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
            engine=mock_engine,
            label="(base applicative)",
            is_analytics=False,
            ssl_context=fake_ssl,
        )


def test_migration_4f4ecb83db27_skips_when_is_analytics_without_importing_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = MigrationService()
    migration_file = (
        service.alembic_script_location
        / "versions"
        / "4f4ecb83db27_create_document_ia_organization_and_.py"
    )
    assert migration_file.is_file()

    # Block any attempt to import document_ia_api (simulates replicate-analytics container)
    monkeypatch.setitem(sys.modules, "document_ia_api", None)
    monkeypatch.setitem(sys.modules, "document_ia_api.core", None)
    monkeypatch.setitem(sys.modules, "document_ia_api.core.config", None)
    monkeypatch.setitem(
        sys.modules,
        "document_ia_api.application.services.api_key.api_key_helper",
        None,
    )

    spec = importlib.util.spec_from_file_location(
        "test_mig_4f4ecb83db27", migration_file
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    fake_ctx = SimpleNamespace(
        config=SimpleNamespace(attributes={"is_analytics": True})
    )
    execute_mock = MagicMock()
    monkeypatch.setattr(module.op, "get_context", lambda: fake_ctx)
    monkeypatch.setattr(module.op, "execute", execute_mock)

    module.upgrade()
    module.downgrade()

    execute_mock.assert_not_called()


def test_find_project_root_prefers_packaged_alembic_bundle(tmp_path: Path) -> None:
    # Simulate wheel site-packages layout: document_ia_infra/data/migration_service.py
    # with bundled _alembic/ sibling
    data_dir = (
        tmp_path
        / "venv"
        / "lib"
        / "python3.14"
        / "site-packages"
        / "document_ia_infra"
        / "data"
    )
    bundled = data_dir / "_alembic"
    (bundled / "alembic").mkdir(parents=True)
    (bundled / "alembic.ini").touch()
    fake_file = data_dir / "migration_service.py"
    fake_file.touch()

    # Even if CWD also has an alembic.ini, the packaged wheel bundle takes priority
    other_cwd = tmp_path / "other_cwd"
    (other_cwd / "alembic").mkdir(parents=True)
    (other_cwd / "alembic.ini").touch()

    root = _find_project_root(current_file=fake_file, cwd=other_cwd)
    assert root == bundled


def test_find_project_root_from_editable_source_parents(tmp_path: Path) -> None:
    infra_root = tmp_path / "document-ia-infra"
    (infra_root / "alembic").mkdir(parents=True)
    (infra_root / "alembic.ini").touch()
    fake_file = (
        infra_root / "src" / "document_ia_infra" / "data" / "migration_service.py"
    )
    fake_file.parent.mkdir(parents=True)
    fake_file.touch()

    unrelated_cwd = tmp_path / "somewhere_else"
    unrelated_cwd.mkdir()

    root = _find_project_root(current_file=fake_file, cwd=unrelated_cwd)
    assert root == infra_root


def test_find_project_root_from_cwd_parent(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "alembic").mkdir(parents=True)
    (app_dir / "alembic.ini").touch()

    src_dir = app_dir / "src" / "document_ia_api"
    src_dir.mkdir(parents=True)

    fake_file = tmp_path / "somewhere_else" / "migration_service.py"
    fake_file.parent.mkdir(parents=True)
    fake_file.touch()

    root = _find_project_root(current_file=fake_file, cwd=src_dir)
    assert root == app_dir


def test_find_project_root_raises_when_missing(tmp_path: Path) -> None:
    fake_file = tmp_path / "no_alembic" / "migration_service.py"
    fake_file.parent.mkdir(parents=True)
    fake_file.touch()
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()

    with pytest.raises(FileNotFoundError, match="Unable to locate alembic.ini"):
        _find_project_root(current_file=fake_file, cwd=empty_cwd)


def test_migration_service_custom_project_root(tmp_path: Path) -> None:
    custom_root = tmp_path / "custom"
    service = MigrationService(project_root=custom_root)
    assert service.alembic_ini_path == custom_root / "alembic.ini"
    assert service.alembic_script_location == custom_root / "alembic"


def test_validate_schema_identifier_rejects_trailing_newline_and_length_over_63() -> (
    None
):
    with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
        validate_schema_identifier("data_prod\n")

    with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
        validate_schema_identifier("a" * 64)

    max_len_schema = "a" * 63
    assert validate_schema_identifier(max_len_schema) == max_len_schema


@pytest.mark.asyncio
async def test_run_migrations_handles_percent_in_db_url_via_attributes() -> None:
    service = MigrationService()
    percent_url = "postgresql+asyncpg://user:p%25ss%word@localhost:5432/db"
    captured_cfg: dict[str, Any] = {}

    def fake_upgrade(cfg: Any, target: str) -> None:
        captured_cfg["cfg"] = cfg
        captured_cfg["target"] = target

    mock_engine, _ = _make_mock_engine_with_lock_conn()
    with (
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=[None, None],
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=fake_upgrade,
        ),
    ):
        await service._run_migrations(
            db_url=percent_url,
            engine=mock_engine,
            label="(test percent url)",
            is_analytics=True,
            ssl_context=None,
        )

    cfg = captured_cfg["cfg"]
    assert captured_cfg["target"] == "head"
    assert cfg.attributes["sqlalchemy_url"] == percent_url
    assert cfg.get_main_option("sqlalchemy.url") is None
    assert "ssl_context" in cfg.attributes
    assert cfg.attributes["ssl_context"] is None
    assert cfg.attributes["is_analytics"] is True


async def _execute_infra_alembic_env(
    cfg: object,
    *,
    module_name: str,
) -> MagicMock:
    service = MigrationService()
    alembic_env_path = service.alembic_script_location / "env.py"

    mock_connection = AsyncMock()
    mock_connectable = MagicMock()
    mock_connectable.connect.return_value.__aenter__.return_value = mock_connection
    mock_connectable.dispose = AsyncMock()

    spec = importlib.util.spec_from_file_location(module_name, alembic_env_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    with (
        patch("alembic.context.config", cfg, create=True),
        patch("alembic.context.is_offline_mode", return_value=False, create=True),
        patch(
            "sqlalchemy.ext.asyncio.create_async_engine",
            return_value=mock_connectable,
        ) as mock_create_async_engine,
    ):
        await asyncio.to_thread(spec.loader.exec_module, module)

    mock_connectable.dispose.assert_awaited_once()
    return mock_create_async_engine


@pytest.mark.asyncio
async def test_auto_migrate_propagates_verify_ca_and_disable_to_alembic_env(
    tmp_path: Path,
) -> None:
    ca_file = write_test_ca_cert(
        tmp_path / "main-ca.pem", common_name="Document IA Migration Test CA"
    )
    service = MigrationService()

    # 1. verify-ca with custom CA -> SSLContext(CERT_REQUIRED, check_hostname=False)
    verify_ca_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:pass@localhost:5432/main",
        POSTGRES_SSL_MODE="verify-ca",
        POSTGRES_SSL_ROOT_CERT=str(ca_file),
    )
    captured: dict[str, object] = {}

    def capture_upgrade(cfg: object, target: str) -> None:
        captured["cfg"] = cfg

    mock_engine, _ = _make_mock_engine_with_lock_conn()
    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with (
        patch(
            "document_ia_infra.data.migration_service.database_settings",
            verify_ca_settings,
        ),
        patch(
            "document_ia_infra.data.migration_service.database_manager",
            mock_manager,
        ),
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=[None, None],
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=capture_upgrade,
        ),
    ):
        await service.auto_migrate()

    mock_create_async_engine = await _execute_infra_alembic_env(
        captured["cfg"], module_name="infra_alembic_env_main_verify_ca"
    )
    mock_create_async_engine.assert_called_once()
    connect_args = mock_create_async_engine.call_args.kwargs["connect_args"]
    ssl_arg = connect_args["ssl"]
    assert isinstance(ssl_arg, ssl.SSLContext)
    assert ssl_arg.verify_mode == ssl.CERT_REQUIRED
    assert ssl_arg.check_hostname is False
    assert ssl_arg.cert_store_stats()["x509_ca"] >= 1

    # 2. disable -> connect_args["ssl"] is False
    disable_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:pass@localhost:5432/main",
        POSTGRES_SSL_MODE="disable",
    )
    captured.clear()

    with (
        patch(
            "document_ia_infra.data.migration_service.database_settings",
            disable_settings,
        ),
        patch(
            "document_ia_infra.data.migration_service.database_manager",
            mock_manager,
        ),
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=[None, None],
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=capture_upgrade,
        ),
    ):
        await service.auto_migrate()

    mock_create_async_engine = await _execute_infra_alembic_env(
        captured["cfg"], module_name="infra_alembic_env_main_disable"
    )
    mock_create_async_engine.assert_called_once()
    connect_args = mock_create_async_engine.call_args.kwargs["connect_args"]
    assert connect_args["ssl"] is False


@pytest.mark.asyncio
async def test_auto_migrate_analytics_propagates_verify_ca_and_disable_to_alembic_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from document_ia_infra.data.data_settings import AnalyticsDatabaseSettings

    ca_file = write_test_ca_cert(
        tmp_path / "analytics-ca.pem", common_name="Document IA Migration Test CA"
    )
    service = MigrationService()

    # 1. verify-ca with custom CA
    monkeypatch.setenv(
        "ANALYTICS_POSTGRESQL_URL", "postgresql://user:pass@localhost:5432/analytics"
    )
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_MODE", "verify-ca")
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_ROOT_CERT", str(ca_file))
    monkeypatch.setenv("ANALYTICS_POSTGRES_SCHEMA", "data_prod")
    analytics_verify_ca = AnalyticsDatabaseSettings()

    captured: dict[str, object] = {}

    def capture_upgrade(cfg: object, target: str) -> None:
        captured["cfg"] = cfg

    mock_conn = AsyncMock()
    mock_conn.execute.return_value = _make_scalar_result(1)
    mock_engine, _ = _make_mock_engine_with_lock_conn()
    mock_engine.begin.return_value.__aenter__.return_value = mock_conn
    mock_manager = MagicMock()
    mock_manager.async_engine = mock_engine

    with (
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=[None, None],
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=capture_upgrade,
        ),
    ):
        await service.auto_migrate_analytics(
            db_settings=analytics_verify_ca,
            db_manager=mock_manager,
        )

    mock_create_async_engine = await _execute_infra_alembic_env(
        captured["cfg"], module_name="infra_alembic_env_analytics_verify_ca"
    )
    mock_create_async_engine.assert_called_once()
    connect_args = mock_create_async_engine.call_args.kwargs["connect_args"]
    assert connect_args["server_settings"] == {"search_path": '"data_prod", public'}
    ssl_arg = connect_args["ssl"]
    assert isinstance(ssl_arg, ssl.SSLContext)
    assert ssl_arg.verify_mode == ssl.CERT_REQUIRED
    assert ssl_arg.check_hostname is False
    assert ssl_arg.cert_store_stats()["x509_ca"] >= 1

    # 2. disable -> connect_args["ssl"] is False
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_MODE", "disable")
    monkeypatch.delenv("ANALYTICS_POSTGRES_SSL_ROOT_CERT", raising=False)
    analytics_disable = AnalyticsDatabaseSettings()
    captured.clear()

    with (
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=[None, None],
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=capture_upgrade,
        ),
    ):
        await service.auto_migrate_analytics(
            db_settings=analytics_disable,
            db_manager=mock_manager,
        )

    mock_create_async_engine = await _execute_infra_alembic_env(
        captured["cfg"], module_name="infra_alembic_env_analytics_disable"
    )
    mock_create_async_engine.assert_called_once()
    connect_args = mock_create_async_engine.call_args.kwargs["connect_args"]
    assert connect_args["server_settings"] == {"search_path": '"data_prod", public'}
    assert connect_args["ssl"] is False


def test_advisory_lock_key_deterministic_signed_int64_and_distinct() -> None:
    scopes = [
        "main:public",
        "main:custom_schema",
        "analytics:public",
        "analytics:data_prod",
        "analytics:data_staging",
    ]
    min_int64 = -(2**63)
    max_int64 = 2**63 - 1

    keys = [_advisory_lock_key(scope) for scope in scopes]
    for scope, key in zip(scopes, keys, strict=True):
        assert isinstance(key, int)
        assert min_int64 <= key <= max_int64
        # Deterministic across repeated calls
        assert _advisory_lock_key(scope) == key

    # All scopes produce distinct keys
    assert len(set(keys)) == len(scopes)


@pytest.mark.asyncio
async def test_run_migrations_acquires_and_releases_advisory_lock_in_order() -> None:
    service = MigrationService()
    events: list[tuple[str, Any]] = []
    expected_key = _advisory_lock_key("analytics:data_prod")

    async def fake_execute(statement: Any, params: dict[str, Any]) -> None:
        sql_str = str(statement)
        if "pg_advisory_lock" in sql_str:
            events.append(("lock", params["lock_key"]))
        elif "pg_advisory_unlock" in sql_str:
            events.append(("unlock", params["lock_key"]))

    mock_engine, mock_lock_conn = _make_mock_engine_with_lock_conn()
    mock_lock_conn.execute.side_effect = fake_execute

    rev_calls = 0

    async def fake_get_db_revision(
        engine: Any, schema: str | None = None
    ) -> str | None:
        nonlocal rev_calls
        rev_calls += 1
        events.append((f"get_rev_{rev_calls}", schema))
        return "rev_1"

    def fake_upgrade(cfg: Any, target: str) -> None:
        events.append(("upgrade", target))

    with (
        patch.object(service, "_get_db_revision", side_effect=fake_get_db_revision),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=fake_upgrade,
        ),
    ):
        await service._run_migrations(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/analytics",
            engine=mock_engine,
            label="(base analytics, schema: data_prod)",
            schema="data_prod",
            is_analytics=True,
        )

    assert events == [
        ("lock", expected_key),
        ("get_rev_1", "data_prod"),
        ("upgrade", "head"),
        ("get_rev_2", "data_prod"),
        ("unlock", expected_key),
    ]


@pytest.mark.asyncio
async def test_run_migrations_releases_advisory_lock_when_upgrade_raises() -> None:
    service = MigrationService()
    expected_key = _advisory_lock_key("main:public")
    executed_sql: list[tuple[str, dict[str, Any]]] = []

    async def fake_execute(statement: Any, params: dict[str, Any]) -> None:
        executed_sql.append((str(statement), params))

    mock_engine, mock_lock_conn = _make_mock_engine_with_lock_conn()
    mock_lock_conn.execute.side_effect = fake_execute

    with (
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            return_value="rev_before",
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=RuntimeError("migration failed"),
        ),
    ):
        with pytest.raises(RuntimeError, match="migration failed"):
            await service._run_migrations(
                db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
                engine=mock_engine,
                label="(base applicative)",
                is_analytics=False,
            )

    assert len(executed_sql) == 2
    assert "pg_advisory_lock" in executed_sql[0][0]
    assert executed_sql[0][1] == {"lock_key": expected_key}
    assert "pg_advisory_unlock" in executed_sql[1][0]
    assert executed_sql[1][1] == {"lock_key": expected_key}


@pytest.mark.asyncio
async def test_run_migrations_lock_acquisition_timeout() -> None:
    service = MigrationService()
    mock_engine, mock_lock_conn = _make_mock_engine_with_lock_conn()

    async def slow_lock(statement: Any, params: dict[str, Any]) -> None:
        await asyncio.sleep(0.5)

    mock_lock_conn.execute.side_effect = slow_lock

    with (
        patch.object(
            service, "_get_db_revision", new_callable=AsyncMock
        ) as mock_get_rev,
        patch(
            "document_ia_infra.data.migration_service.command.upgrade"
        ) as mock_upgrade,
    ):
        with pytest.raises(TimeoutError):
            await service._run_migrations(
                db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
                engine=mock_engine,
                label="(base applicative)",
                is_analytics=False,
                lock_timeout_seconds=0.05,
            )

    mock_get_rev.assert_not_awaited()
    mock_upgrade.assert_not_called()
    # Only the lock attempt was executed; unlock must not be called when lock was never acquired
    assert mock_lock_conn.execute.await_count == 1
    assert "pg_advisory_lock" in str(mock_lock_conn.execute.call_args[0][0])
    # Connection must be invalidated to avoid returning a locked session to the pool
    mock_lock_conn.invalidate.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_migrations_uses_autocommit_for_advisory_lock_connection() -> None:
    service = MigrationService()
    events: list[str] = []

    raw_conn = AsyncMock()
    mock_lock_conn = AsyncMock()
    mock_lock_conn.invalidate = AsyncMock()

    async def fake_execution_options(**kwargs: Any) -> AsyncMock:
        events.append(f"execution_options:{kwargs.get('isolation_level')}")
        return mock_lock_conn

    async def fake_execute(statement: Any, params: dict[str, Any]) -> None:
        sql_str = str(statement)
        if "pg_advisory_lock" in sql_str:
            events.append("lock")
        elif "pg_advisory_unlock" in sql_str:
            events.append("unlock")

    raw_conn.execution_options = AsyncMock(side_effect=fake_execution_options)
    mock_lock_conn.execute.side_effect = fake_execute

    mock_engine = MagicMock()
    mock_engine.connect.return_value.__aenter__.return_value = raw_conn

    with (
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=["rev_1", "rev_1"],
        ),
        patch("document_ia_infra.data.migration_service.command.upgrade"),
    ):
        await service._run_migrations(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
            engine=mock_engine,
            label="(base applicative)",
            is_analytics=False,
        )

    raw_conn.execution_options.assert_awaited_once_with(isolation_level="AUTOCOMMIT")
    assert events == ["execution_options:AUTOCOMMIT", "lock", "unlock"]
    mock_lock_conn.invalidate.assert_not_awaited()


@pytest.mark.asyncio
async def test_run_migrations_invalidates_connection_when_unlock_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = MigrationService()

    # 1. Upgrade succeeds, unlock fails -> warning logged, connection invalidated, no exception raised
    mock_engine, mock_lock_conn = _make_mock_engine_with_lock_conn()

    async def fail_on_unlock(statement: Any, params: dict[str, Any]) -> None:
        if "pg_advisory_unlock" in str(statement):
            raise RuntimeError("connection dropped during unlock")

    mock_lock_conn.execute.side_effect = fail_on_unlock

    with (
        caplog.at_level("WARNING"),
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            side_effect=["rev_1", "rev_1"],
        ),
        patch("document_ia_infra.data.migration_service.command.upgrade"),
    ):
        await service._run_migrations(
            db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
            engine=mock_engine,
            label="(base applicative)",
            is_analytics=False,
        )

    mock_lock_conn.invalidate.assert_awaited_once()
    assert any(
        "invalidating connection" in record.getMessage() for record in caplog.records
    )

    # 2. Upgrade raises AND unlock fails -> original upgrade exception is preserved
    caplog.clear()
    mock_engine_2, mock_lock_conn_2 = _make_mock_engine_with_lock_conn()
    mock_lock_conn_2.execute.side_effect = fail_on_unlock

    with (
        caplog.at_level("WARNING"),
        patch.object(
            service,
            "_get_db_revision",
            new_callable=AsyncMock,
            return_value="rev_1",
        ),
        patch(
            "document_ia_infra.data.migration_service.command.upgrade",
            side_effect=ValueError("alembic upgrade failed"),
        ),
    ):
        with pytest.raises(ValueError, match="alembic upgrade failed"):
            await service._run_migrations(
                db_url="postgresql+asyncpg://user:pass@localhost:5432/main",
                engine=mock_engine_2,
                label="(base applicative)",
                is_analytics=False,
            )

    mock_lock_conn_2.invalidate.assert_awaited_once()
    assert any(
        "invalidating connection" in record.getMessage() for record in caplog.records
    )


@pytest.mark.asyncio
async def test_migrate_cli_run_main_migrations_success_and_failure() -> None:
    # 1. Success path
    with (
        patch(
            "document_ia_infra.data.migrate.migration_service.auto_migrate",
            new_callable=AsyncMock,
        ) as mock_auto_migrate,
        patch(
            "document_ia_infra.data.migrate.database_manager.dispose_async",
            new_callable=AsyncMock,
        ) as mock_dispose,
    ):
        await migrate_cli.run_main_migrations()
        mock_auto_migrate.assert_awaited_once()
        mock_dispose.assert_awaited_once()

    # 2. Failure path still disposes engine in finally
    with (
        patch(
            "document_ia_infra.data.migrate.migration_service.auto_migrate",
            new_callable=AsyncMock,
            side_effect=RuntimeError("db unreachable"),
        ) as mock_auto_migrate,
        patch(
            "document_ia_infra.data.migrate.database_manager.dispose_async",
            new_callable=AsyncMock,
        ) as mock_dispose,
    ):
        with pytest.raises(RuntimeError, match="db unreachable"):
            await migrate_cli.run_main_migrations()
        mock_auto_migrate.assert_awaited_once()
        mock_dispose.assert_awaited_once()


def test_migrate_cli_main_returns_exit_code() -> None:
    # 1. Exit code 0 on success
    with (
        patch(
            "document_ia_infra.data.migrate.migration_service.auto_migrate",
            new_callable=AsyncMock,
        ) as mock_auto_migrate,
        patch(
            "document_ia_infra.data.migrate.database_manager.dispose_async",
            new_callable=AsyncMock,
        ) as mock_dispose,
    ):
        assert migrate_cli.main() == 0
        mock_auto_migrate.assert_awaited_once()
        mock_dispose.assert_awaited_once()

    # 2. Exit code 1 on failure
    with (
        patch(
            "document_ia_infra.data.migrate.migration_service.auto_migrate",
            new_callable=AsyncMock,
            side_effect=RuntimeError("migration error"),
        ) as mock_auto_migrate,
        patch(
            "document_ia_infra.data.migrate.database_manager.dispose_async",
            new_callable=AsyncMock,
        ) as mock_dispose,
    ):
        assert migrate_cli.main() == 1
        mock_auto_migrate.assert_awaited_once()
        mock_dispose.assert_awaited_once()
