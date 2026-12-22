import ssl
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import NullPool

from document_ia_infra.data.data_settings import (
    AnalyticsDatabaseSettings,
    DatabaseSettings,
    normalize_ssl_mode,
)
from document_ia_infra.data.database import DatabaseManager, build_sync_connect_args

from .ssl_test_helpers import write_test_ca_cert

_TEST_DB_URL = "postgresql://user:pass@localhost:5432/evals"
_EXPECTED_SYNC_DB_URL = "postgresql+psycopg2://user:pass@localhost:5432/evals"
_EXPECTED_ASYNC_DB_URL = "postgresql+asyncpg://user:pass@localhost:5432/evals"


# ---------------------------------------------------------------------------
# normalize_ssl_mode & DatabaseSettings / AnalyticsDatabaseSettings validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_mode", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("disable", "disable"),
        ("  Verify-CA  ", "verify-ca"),
        ("VERIFY-FULL", "verify-full"),
    ],
)
def test_normalize_ssl_mode_valid_and_empty_values(
    raw_mode: str | None, expected: str | None
) -> None:
    assert normalize_ssl_mode(raw_mode) == expected


def test_normalize_ssl_mode_rejects_invalid_value_without_leaking_input() -> None:
    invalid_secret_mode = "secret-invalid-ssl-mode"
    with pytest.raises(ValueError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
        normalize_ssl_mode(invalid_secret_mode)

    assert invalid_secret_mode not in str(exc_info.value)


@pytest.mark.parametrize("raw_mode", [None, "", "   "])
def test_database_settings_normalizes_empty_ssl_mode_to_none(
    raw_mode: str | None,
) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=raw_mode,
    )
    assert db_settings.POSTGRES_SSL_MODE is None
    assert db_settings.get_ssl_context() is None


@pytest.mark.parametrize("raw_cert", [None, "", "   "])
def test_database_settings_normalizes_empty_ssl_root_cert_to_none(
    raw_cert: str | None,
) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_ROOT_CERT=raw_cert,
    )
    assert db_settings.POSTGRES_SSL_ROOT_CERT is None


def test_database_settings_normalizes_ssl_mode_case_and_whitespace() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="  Verify-CA  ",
        POSTGRES_SSL_ROOT_CERT="  /etc/ssl/certs/ca.pem  ",
    )
    assert db_settings.POSTGRES_SSL_MODE == "verify-ca"
    assert db_settings.POSTGRES_SSL_ROOT_CERT == "/etc/ssl/certs/ca.pem"


def test_database_settings_rejects_invalid_ssl_mode_without_leaking_value() -> None:
    invalid_secret_mode = "invalid-ssl-mode-secret-token"
    with pytest.raises(ValidationError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
        DatabaseSettings(
            POSTGRESQL_URL=_TEST_DB_URL,
            POSTGRES_SSL_MODE=invalid_secret_mode,
        )

    assert invalid_secret_mode not in str(exc_info.value)


def test_analytics_database_settings_reads_independent_ssl_env_vars(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_ca = write_test_ca_cert(tmp_path / "main-ca.pem")
    analytics_ca = write_test_ca_cert(tmp_path / "analytics-ca.pem")

    monkeypatch.setenv("POSTGRESQL_URL", _TEST_DB_URL)
    monkeypatch.setenv("POSTGRES_SSL_MODE", "require")
    monkeypatch.setenv("POSTGRES_SSL_ROOT_CERT", str(main_ca))
    monkeypatch.setenv(
        "ANALYTICS_POSTGRESQL_URL", "postgresql://user:pass@localhost:5432/analytics"
    )
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_MODE", "  VERIFY-FULL  ")
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_ROOT_CERT", str(analytics_ca))

    main_settings = DatabaseSettings()
    analytics_settings = AnalyticsDatabaseSettings()

    assert main_settings.POSTGRES_SSL_MODE == "require"
    assert main_settings.POSTGRES_SSL_ROOT_CERT == str(main_ca)
    assert analytics_settings.POSTGRES_SSL_MODE == "verify-full"
    assert analytics_settings.POSTGRES_SSL_ROOT_CERT == str(analytics_ca)

    analytics_ctx = analytics_settings.get_ssl_context()
    assert isinstance(analytics_ctx, ssl.SSLContext)
    assert analytics_ctx.verify_mode == ssl.CERT_REQUIRED
    assert analytics_ctx.check_hostname is True


def test_analytics_database_settings_empty_ssl_mode_normalizes_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_MODE", "")
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_ROOT_CERT", "   ")

    analytics_settings = AnalyticsDatabaseSettings()
    assert analytics_settings.POSTGRES_SSL_MODE is None
    assert analytics_settings.POSTGRES_SSL_ROOT_CERT is None
    assert analytics_settings.get_ssl_context() is None


def test_analytics_database_settings_rejects_invalid_ssl_mode_without_leaking_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid_secret_mode = "analytics-secret-ssl-mode-token"
    monkeypatch.setenv("ANALYTICS_POSTGRES_SSL_MODE", invalid_secret_mode)

    with pytest.raises(ValidationError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
        AnalyticsDatabaseSettings()

    assert invalid_secret_mode not in str(exc_info.value)


# ---------------------------------------------------------------------------
# DatabaseSettings.get_ssl_context() matrix
# ---------------------------------------------------------------------------


def test_get_ssl_context_disable_returns_false() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="disable",
    )
    assert db_settings.get_ssl_context() is False


@pytest.mark.parametrize("ssl_mode", ["allow", "prefer"])
def test_get_ssl_context_allow_and_prefer_return_mode_string(ssl_mode: str) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
    )
    assert db_settings.get_ssl_context() == ssl_mode


def test_get_ssl_context_require_disables_ca_and_hostname_verification() -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="require",
    )
    ctx = db_settings.get_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.check_hostname is False


@pytest.mark.parametrize(
    ("ssl_mode", "expected_check_hostname"),
    [("verify-ca", False), ("verify-full", True)],
)
def test_get_ssl_context_verify_modes_with_system_ca_store(
    ssl_mode: str, expected_check_hostname: bool
) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=None,
    )
    ctx = db_settings.get_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is expected_check_hostname


@pytest.mark.parametrize(
    ("ssl_mode", "expected_check_hostname"),
    [("verify-ca", False), ("verify-full", True)],
)
def test_get_ssl_context_verify_modes_with_custom_ca_cert(
    tmp_path: Path, ssl_mode: str, expected_check_hostname: bool
) -> None:
    ca_file = write_test_ca_cert(tmp_path / "root-ca.pem")
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(ca_file),
    )
    ctx = db_settings.get_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is expected_check_hostname
    assert ctx.cert_store_stats()["x509_ca"] >= 1


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_get_ssl_context_fails_closed_on_missing_ca_file(
    tmp_path: Path, ssl_mode: str
) -> None:
    missing_path = tmp_path / "does-not-exist.pem"
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(missing_path),
    )
    with pytest.raises(ValueError, match="does not exist"):
        db_settings.get_ssl_context()


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_get_ssl_context_fails_closed_on_directory_path(
    tmp_path: Path, ssl_mode: str
) -> None:
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(tmp_path),
    )
    with pytest.raises(ValueError, match="regular file"):
        db_settings.get_ssl_context()


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_get_ssl_context_fails_closed_on_unreadable_ca_file(
    tmp_path: Path, ssl_mode: str
) -> None:
    ca_file = write_test_ca_cert(tmp_path / "unreadable-ca.pem")
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(ca_file),
    )
    with patch.object(Path, "open", side_effect=PermissionError("permission denied")):
        with pytest.raises(ValueError, match="not readable"):
            db_settings.get_ssl_context()


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_get_ssl_context_fails_closed_on_invalid_pem_without_leaking_content(
    tmp_path: Path, ssl_mode: str
) -> None:
    secret_marker = "SUPER_SECRET_KEY_MATERIAL_DO_NOT_LEAK"
    bad_pem = tmp_path / "corrupt-ca.pem"
    bad_pem.write_text(secret_marker, encoding="utf-8")

    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(bad_pem),
    )
    with pytest.raises(ValueError, match="Failed to load CA certificate") as exc_info:
        db_settings.get_ssl_context()

    assert secret_marker not in str(exc_info.value)


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_get_ssl_context_fails_closed_on_empty_pem_file(
    tmp_path: Path, ssl_mode: str
) -> None:
    empty_pem = tmp_path / "empty-ca.pem"
    empty_pem.write_text("", encoding="utf-8")

    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(empty_pem),
    )
    with pytest.raises(ValueError, match="Failed to load CA certificate"):
        db_settings.get_ssl_context()


def test_get_ssl_context_fails_closed_on_mutated_invalid_mode() -> None:
    invalid_secret_mode = "mutated-secret-ssl-mode"
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="require",
    )
    db_settings.POSTGRES_SSL_MODE = invalid_secret_mode

    with pytest.raises(ValueError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
        db_settings.get_ssl_context()

    assert invalid_secret_mode not in str(exc_info.value)


# ---------------------------------------------------------------------------
# DatabaseManager async & sync engine propagation
# ---------------------------------------------------------------------------


def test_database_manager_disable_propagates_ssl_false_to_async_and_sslmode_to_sync() -> (
    None
):
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="disable",
        POSTGRES_SCHEMA=None,
    )

    with (
        patch(
            "document_ia_infra.data.database.create_async_engine"
        ) as mock_create_async_engine,
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)

        mock_create_async_engine.assert_called_once()
        assert mock_create_async_engine.call_args.args[0] == _EXPECTED_ASYNC_DB_URL
        async_connect_args = mock_create_async_engine.call_args.kwargs["connect_args"]
        assert async_connect_args == {"ssl": False}
        assert async_connect_args["ssl"] is False

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {"sslmode": "disable"}
        assert "ssl" not in sync_kwargs["connect_args"]
        # Async engine_kwargs must remain untouched
        assert manager.engine_kwargs["connect_args"] == {"ssl": False}


@pytest.mark.parametrize("ssl_mode", ["allow", "prefer"])
def test_ensure_sync_engine_translates_string_ssl_modes_without_mutating_async(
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
        assert manager.engine_kwargs["connect_args"] == {"ssl": ssl_mode}

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {"sslmode": ssl_mode}
        assert "ssl" not in sync_kwargs["connect_args"]
        assert manager.engine_kwargs["connect_args"] == {"ssl": ssl_mode}


@pytest.mark.parametrize(
    ("ssl_mode", "expected_verify_mode", "expected_check_hostname"),
    [
        ("verify-ca", ssl.CERT_REQUIRED, False),
        ("verify-full", ssl.CERT_REQUIRED, True),
    ],
)
def test_ensure_sync_engine_translates_verify_modes_with_custom_ca(
    tmp_path: Path,
    ssl_mode: str,
    expected_verify_mode: ssl.VerifyMode,
    expected_check_hostname: bool,
) -> None:
    ca_file = write_test_ca_cert(tmp_path / "ca.pem")
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(ca_file),
        POSTGRES_SCHEMA=None,
    )

    with (
        patch(
            "document_ia_infra.data.database.create_async_engine"
        ) as mock_create_async_engine,
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        original_ssl_context = manager.engine_kwargs["connect_args"]["ssl"]
        assert isinstance(original_ssl_context, ssl.SSLContext)
        assert original_ssl_context.verify_mode == expected_verify_mode
        assert original_ssl_context.check_hostname is expected_check_hostname
        mock_create_async_engine.assert_called_once()

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        assert mock_create_engine.call_args.args[0] == _EXPECTED_SYNC_DB_URL
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["poolclass"] is NullPool
        assert sync_kwargs["connect_args"] == {
            "sslmode": ssl_mode,
            "sslrootcert": str(ca_file),
        }
        assert "ssl" not in sync_kwargs["connect_args"]

        # Async engine_kwargs must remain untouched (no mutation)
        assert manager.engine_kwargs["connect_args"] == {"ssl": original_ssl_context}


@pytest.mark.parametrize("ssl_mode", [None, "disable", "allow", "prefer", "require"])
def test_build_sync_connect_args_omits_sslrootcert_for_non_verify_modes(
    tmp_path: Path, ssl_mode: str | None
) -> None:
    existing_ca = write_test_ca_cert(tmp_path / "ca.pem")
    missing_ca = tmp_path / "missing-ca.pem"

    for cert_path in (existing_ca, missing_ca):
        db_settings = DatabaseSettings(
            POSTGRESQL_URL=_TEST_DB_URL,
            POSTGRES_SSL_MODE=ssl_mode,
            POSTGRES_SSL_ROOT_CERT=str(cert_path),
            POSTGRES_SCHEMA=None,
        )
        sync_connect_args = build_sync_connect_args(db_settings)
        expected = {"sslmode": ssl_mode} if ssl_mode is not None else {}
        assert sync_connect_args == expected
        assert "sslrootcert" not in sync_connect_args


def test_ensure_sync_engine_require_with_root_cert_omits_sslrootcert_for_libpq_parity(
    tmp_path: Path,
) -> None:
    ca_file = write_test_ca_cert(tmp_path / "ca.pem")
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE="require",
        POSTGRES_SSL_ROOT_CERT=str(ca_file),
        POSTGRES_SCHEMA=None,
    )

    with (
        patch("document_ia_infra.data.database.create_async_engine"),
        patch("document_ia_infra.data.database.create_engine") as mock_create_engine,
    ):
        manager = DatabaseManager(db_settings=db_settings)
        original_ssl_context = manager.engine_kwargs["connect_args"]["ssl"]
        assert isinstance(original_ssl_context, ssl.SSLContext)
        assert original_ssl_context.verify_mode == ssl.CERT_NONE
        assert original_ssl_context.check_hostname is False

        manager._ensure_sync_engine()

        mock_create_engine.assert_called_once()
        sync_kwargs = mock_create_engine.call_args.kwargs
        assert sync_kwargs["connect_args"] == {"sslmode": "require"}
        assert "sslrootcert" not in sync_kwargs["connect_args"]
        assert "ssl" not in sync_kwargs["connect_args"]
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


def test_ensure_sync_engine_rejects_mutated_invalid_ssl_mode() -> None:
    invalid_secret_mode = "invalid-ssl-mode-secret-token"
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
        db_settings.POSTGRES_SSL_MODE = invalid_secret_mode

        with pytest.raises(ValueError, match="Invalid POSTGRES_SSL_MODE") as exc_info:
            manager._ensure_sync_engine()

        assert invalid_secret_mode not in str(exc_info.value)
        mock_create_engine.assert_not_called()


@pytest.mark.parametrize("ssl_mode", ["verify-ca", "verify-full"])
def test_build_sync_connect_args_fails_closed_on_invalid_root_cert(
    tmp_path: Path, ssl_mode: str
) -> None:
    missing_cert = tmp_path / "missing-ca.pem"
    db_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(missing_cert),
    )

    with pytest.raises(ValueError, match="does not exist"):
        build_sync_connect_args(db_settings)

    dir_settings = DatabaseSettings(
        POSTGRESQL_URL=_TEST_DB_URL,
        POSTGRES_SSL_MODE=ssl_mode,
        POSTGRES_SSL_ROOT_CERT=str(tmp_path),
    )

    with pytest.raises(ValueError, match="regular file"):
        build_sync_connect_args(dir_settings)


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
