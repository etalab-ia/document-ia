import ssl
from unittest.mock import patch

import pytest
from sqlalchemy.pool import NullPool

from document_ia_infra.data.data_settings import DatabaseSettings
from document_ia_infra.data.database import DatabaseManager

_TEST_DB_URL = "postgresql://user:pass@localhost:5432/evals"
_EXPECTED_SYNC_DB_URL = "postgresql+psycopg2://user:pass@localhost:5432/evals"


@pytest.mark.parametrize("ssl_mode", ["require", "prefer", "allow"])
def test_ensure_sync_engine_translates_ssl_to_sslmode_without_schema(
    ssl_mode: str,
) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        original_ssl_context = manager.engine_kwargs["connect_args"]["ssl"]
        assert isinstance(original_ssl_context, ssl.SSLContext)

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {"sslmode": ssl_mode}
        assert "ssl" not in sync_kwargs["connect_args"]

        # Async engine_kwargs must remain untouched (no mutation)
        assert manager.engine_kwargs["connect_args"] == {"ssl": original_ssl_context}


@pytest.mark.parametrize(
    "ssl_mode",
    ["disable", "allow", "prefer", "require", "verify-ca", "verify-full"],
)
def test_ensure_sync_engine_propagates_all_valid_ssl_modes(ssl_mode: str) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {"sslmode": ssl_mode}
        assert "ssl" not in sync_kwargs["connect_args"]


def test_ensure_sync_engine_rejects_invalid_ssl_mode() -> None:
    invalid_secret_mode = "invalid-ssl-mode-secret-token"
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=invalid_secret_mode,
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)

        with pytest.raises(ValueError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
            manager._ensure_sync_engine()

        assert invalid_secret_mode not in str(exc_info.value)
        mock_create_engine.assert_not_called()


def test_ensure_sync_engine_is_idempotent() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="require",
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)

        manager._ensure_sync_engine()
        first_engine = manager._sync_engine
        first_session_factory = manager._sync_session_factory

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert manager._sync_engine is first_engine
        assert manager._sync_session_factory is first_session_factory


def test_ensure_sync_engine_with_ssl_and_schema() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="require",
        POSTGRES_SCHEMA="evals",
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        original_ssl_context = manager.engine_kwargs["connect_args"]["ssl"]
        assert isinstance(original_ssl_context, ssl.SSLContext)
        assert manager.engine_kwargs["connect_args"]["server_settings"] == {
            "search_path": '"evals", public'
        }

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {
            "sslmode": "require",
            "options": '-c search_path="evals",public',
        }
        assert "ssl" not in sync_kwargs["connect_args"]
        assert "server_settings" not in sync_kwargs["connect_args"]

        # Async engine_kwargs must remain untouched (no mutation)
        assert manager.engine_kwargs["connect_args"] == {
            "ssl": original_ssl_context,
            "server_settings": {"search_path": '"evals", public'},
        }


def test_ensure_sync_engine_without_ssl_and_without_schema() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=None,
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        assert "connect_args" not in manager.engine_kwargs

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert "connect_args" not in sync_kwargs


def test_ensure_sync_engine_without_ssl_and_with_schema() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=None,
        POSTGRES_SCHEMA="evals",
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {
            "options": '-c search_path="evals",public',
        }
        assert "ssl" not in sync_kwargs["connect_args"]
        assert "sslmode" not in sync_kwargs["connect_args"]
        assert "server_settings" not in sync_kwargs["connect_args"]


def test_ensure_sync_engine_removes_ssl_when_ssl_mode_is_none() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=None,
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        fake_ssl_context = ssl.create_default_context()
        manager.engine_kwargs["connect_args"] = {"ssl": fake_ssl_context}

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert "connect_args" not in sync_kwargs
        # Original engine_kwargs must remain untouched
        assert manager.engine_kwargs["connect_args"] == {"ssl": fake_ssl_context}
