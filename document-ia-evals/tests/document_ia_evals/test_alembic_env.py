import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

from alembic.config import Config
from sqlalchemy import pool

from document_ia_infra.data.data_settings import DatabaseSettings

_EVALS_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_ENV_PATH = _EVALS_ROOT / "alembic" / "env.py"
_ALEMBIC_INI_PATH = _EVALS_ROOT / "alembic.ini"


def test_alembic_env_offline_mode_handles_percent_url_without_config_parser() -> None:
    """Passwords with `%` and `%(here)s` bypass ConfigParser even with empty `alembic.ini`."""
    expected_sync_url = (
        "postgresql+psycopg2://user:p%40ss%25%(here)sword@localhost:5432/evals"
    )
    fake_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:p%40ss%25%(here)sword@localhost:5432/evals",
        POSTGRES_SSL_MODE=None,
        POSTGRES_SCHEMA=None,
    )

    alembic_config = Config(str(_ALEMBIC_INI_PATH))

    spec = importlib.util.spec_from_file_location(
        "evals_alembic_env_offline_test", _ALEMBIC_ENV_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    with (
        patch("dotenv.load_dotenv") as mock_load_dotenv,
        patch("logging.config.fileConfig") as mock_file_config,
        patch("alembic.context.config", alembic_config, create=True),
        patch("alembic.context.is_offline_mode", return_value=True, create=True),
        patch("alembic.context.configure", create=True) as mock_configure,
        patch("alembic.context.begin_transaction", create=True),
        patch("alembic.context.run_migrations", create=True),
        patch("document_ia_infra.data.data_settings.database_settings", fake_settings),
    ):
        spec.loader.exec_module(module)

    mock_load_dotenv.assert_called_once()
    mock_file_config.assert_called_once_with(
        str(_ALEMBIC_INI_PATH), disable_existing_loggers=False
    )
    assert alembic_config.get_main_option("sqlalchemy.url") == ""
    mock_configure.assert_called_once()
    assert mock_configure.call_args.kwargs["url"] == expected_sync_url


def test_alembic_env_online_mode_handles_percent_url_and_propagates_sslmode_and_schema() -> (
    None
):
    """Online migrations pass exact URL, NullPool, sslmode, schema options and dispose engine."""
    expected_sync_url = (
        "postgresql+psycopg2://user:p%40ss%25%(here)sword@localhost:5432/evals"
    )
    fake_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:p%40ss%25%(here)sword@localhost:5432/evals",
        POSTGRES_SSL_MODE="require",
        POSTGRES_SCHEMA="evals",
    )

    alembic_config = Config(str(_ALEMBIC_INI_PATH))
    mock_connectable = MagicMock()
    mock_connection = MagicMock()
    mock_connectable.connect.return_value.__enter__.return_value = mock_connection

    spec = importlib.util.spec_from_file_location(
        "evals_alembic_env_online_test", _ALEMBIC_ENV_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    with (
        patch("dotenv.load_dotenv") as mock_load_dotenv,
        patch("logging.config.fileConfig") as mock_file_config,
        patch("alembic.context.config", alembic_config, create=True),
        patch("alembic.context.is_offline_mode", return_value=False, create=True),
        patch("alembic.context.configure", create=True) as mock_configure,
        patch("alembic.context.begin_transaction", create=True),
        patch("alembic.context.run_migrations", create=True),
        patch(
            "sqlalchemy.create_engine", return_value=mock_connectable
        ) as mock_create_engine,
        patch("document_ia_infra.data.data_settings.database_settings", fake_settings),
    ):
        spec.loader.exec_module(module)

    mock_load_dotenv.assert_called_once()
    mock_file_config.assert_called_once_with(
        str(_ALEMBIC_INI_PATH), disable_existing_loggers=False
    )
    assert alembic_config.get_main_option("sqlalchemy.url") == ""
    mock_create_engine.assert_called_once_with(
        expected_sync_url,
        poolclass=pool.NullPool,
        connect_args={
            "sslmode": "require",
            "options": '-c search_path="evals",public',
        },
    )
    mock_configure.assert_called_once()
    assert mock_configure.call_args.kwargs["connection"] is mock_connection
    mock_connectable.dispose.assert_called_once()


def test_alembic_env_online_mode_propagates_verify_ca_and_sslrootcert(
    tmp_path: Path,
) -> None:
    """Online migrations propagate sslmode=verify-ca and sslrootcert to create_engine."""
    ca_cert = tmp_path / "rdb-ca.pem"
    ca_cert.write_text("dummy-ca-file-for-psycopg2-path-validation", encoding="utf-8")

    expected_sync_url = "postgresql+psycopg2://user:pass@localhost:5432/evals"
    fake_settings = DatabaseSettings(
        POSTGRESQL_URL="postgresql://user:pass@localhost:5432/evals",
        POSTGRES_SSL_MODE="verify-ca",
        POSTGRES_SSL_ROOT_CERT=str(ca_cert),
        POSTGRES_SCHEMA="evals",
    )

    alembic_config = Config(str(_ALEMBIC_INI_PATH))
    mock_connectable = MagicMock()
    mock_connection = MagicMock()
    mock_connectable.connect.return_value.__enter__.return_value = mock_connection

    spec = importlib.util.spec_from_file_location(
        "evals_alembic_env_online_verify_ca_test", _ALEMBIC_ENV_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    with (
        patch("dotenv.load_dotenv"),
        patch("logging.config.fileConfig"),
        patch("alembic.context.config", alembic_config, create=True),
        patch("alembic.context.is_offline_mode", return_value=False, create=True),
        patch("alembic.context.configure", create=True) as mock_configure,
        patch("alembic.context.begin_transaction", create=True),
        patch("alembic.context.run_migrations", create=True),
        patch(
            "sqlalchemy.create_engine", return_value=mock_connectable
        ) as mock_create_engine,
        patch("document_ia_infra.data.data_settings.database_settings", fake_settings),
    ):
        spec.loader.exec_module(module)

    mock_create_engine.assert_called_once_with(
        expected_sync_url,
        poolclass=pool.NullPool,
        connect_args={
            "sslmode": "verify-ca",
            "sslrootcert": str(ca_cert),
            "options": '-c search_path="evals",public',
        },
    )
    mock_configure.assert_called_once()
    mock_connectable.dispose.assert_called_once()
