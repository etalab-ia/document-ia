import importlib.util
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import DBAPIError, ProgrammingError

from document_ia_infra.data.migration_service import (
    MigrationService,
    _find_project_root,
    _validate_schema_identifier,
)


def _make_scalar_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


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
    if invalid_schema:
        with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
            _validate_schema_identifier(invalid_schema)
    else:
        with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
            _validate_schema_identifier(invalid_schema)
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
        _validate_schema_identifier("data_prod\n")

    with pytest.raises(ValueError, match="Invalid PostgreSQL schema identifier"):
        _validate_schema_identifier("a" * 64)

    max_len_schema = "a" * 63
    assert _validate_schema_identifier(max_len_schema) == max_len_schema


@pytest.mark.asyncio
async def test_run_migrations_handles_percent_in_db_url_via_attributes() -> None:
    service = MigrationService()
    percent_url = "postgresql+asyncpg://user:p%25ss%word@localhost:5432/db"
    captured_cfg = {}

    def fake_upgrade(cfg, target):
        captured_cfg["cfg"] = cfg
        captured_cfg["target"] = target

    mock_engine = MagicMock()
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
