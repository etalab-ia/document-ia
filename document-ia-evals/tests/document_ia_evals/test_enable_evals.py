"""Unit tests for the ENABLE_EVALS feature flag."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from document_ia_evals.components.auth_ui import enforce_page_auth
from document_ia_evals.utils.config import Config


class _StopExecution(Exception):
    """Sentinel exception raised by mocked st.stop() to halt execution."""


def test_config_enable_evals_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """ENABLE_EVALS should default to True when unset."""
    monkeypatch.delenv("ENABLE_EVALS", raising=False)
    cfg = Config(_env_file=None)  # pyright: ignore [reportCallIssue]
    assert cfg.ENABLE_EVALS is True


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("false", False),
        ("False", False),
        ("0", False),
        ("true", True),
        ("True", True),
        ("1", True),
    ],
)
def test_config_enable_evals_env_parsing(
    monkeypatch: pytest.MonkeyPatch, raw_value: str, expected: bool
) -> None:
    """ENABLE_EVALS should parse boolean environment variable values."""
    monkeypatch.setenv("ENABLE_EVALS", raw_value)
    cfg = Config(_env_file=None)  # pyright: ignore [reportCallIssue]
    assert cfg.ENABLE_EVALS is expected


def _fake_page(
    page: str, *, title: str | None = None, default: bool = False
) -> SimpleNamespace:
    return SimpleNamespace(page=page, title=title, default=default)


def test_build_navigation_pages_admin_evals_enabled() -> None:
    """Admin navigation includes Pipeline Evaluation and Data in order when enabled."""
    from document_ia_evals.app import build_navigation_pages

    with patch("document_ia_evals.app.st.Page", side_effect=_fake_page):
        pages = build_navigation_pages("admin", enable_evals=True)

    assert list(pages.keys()) == [
        "Home",
        "API Playground",
        "Pipeline Evaluation",
        "Prompt Playground",
        "Data",
        "Tool",
        "Administration",
    ]
    assert len(pages["Pipeline Evaluation"]) == 8
    assert [p.page for p in pages["Data"]] == ["pages/export_dataset.py"]
    assert [p.page for p in pages["Prompt Playground"]] == [
        "pages/prompt_playground.py"
    ]


def test_build_navigation_pages_admin_evals_disabled() -> None:
    """Admin navigation hides Pipeline Evaluation and Data when disabled, keeping Prompt Playground."""
    from document_ia_evals.app import build_navigation_pages

    with patch("document_ia_evals.app.st.Page", side_effect=_fake_page):
        pages = build_navigation_pages("admin", enable_evals=False)

    assert list(pages.keys()) == [
        "Home",
        "API Playground",
        "Prompt Playground",
        "Tool",
        "Administration",
    ]
    assert "Pipeline Evaluation" not in pages
    assert "Data" not in pages
    assert [p.page for p in pages["Prompt Playground"]] == [
        "pages/prompt_playground.py"
    ]


@pytest.mark.parametrize("enable_evals", [False, True])
def test_build_navigation_pages_non_admin(enable_evals: bool) -> None:
    """Non-admin users always see only API Playground regardless of ENABLE_EVALS."""
    from document_ia_evals.app import build_navigation_pages

    with patch("document_ia_evals.app.st.Page", side_effect=_fake_page):
        pages = build_navigation_pages("user", enable_evals=enable_evals)

    assert list(pages.keys()) == ["API Playground"]
    assert len(pages["API Playground"]) == 3


def test_enforce_page_auth_blocks_evals_when_disabled_normal_admin() -> None:
    """Authenticated admin is stopped on requires_evals=True page when ENABLE_EVALS=False."""
    mock_st = MagicMock()
    mock_st.user = SimpleNamespace(is_logged_in=True)
    mock_st.session_state = {
        "current_user_email": "admin@beta.gouv.fr",
        "current_user_role": "admin",
    }
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=False,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=False),
        ),
    ):
        with pytest.raises(_StopExecution):
            enforce_page_auth(required_role="admin", requires_evals=True)

    mock_st.error.assert_called_once()
    assert "ENABLE_EVALS=false" in mock_st.error.call_args.args[0]
    mock_st.stop.assert_called_once()


def test_enforce_page_auth_blocks_evals_when_disabled_local_bypass() -> None:
    """Local bypass is also stopped on requires_evals=True page when ENABLE_EVALS=False."""
    mock_st = MagicMock()
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=True,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=False),
        ),
    ):
        with pytest.raises(_StopExecution):
            enforce_page_auth(required_role="admin", requires_evals=True)

    mock_st.error.assert_called_once()
    assert "ENABLE_EVALS=false" in mock_st.error.call_args.args[0]
    mock_st.stop.assert_called_once()


def test_enforce_page_auth_allows_non_evals_page_when_disabled() -> None:
    """Authenticated admin can access requires_evals=False page when ENABLE_EVALS=False."""
    mock_st = MagicMock()
    mock_st.user = SimpleNamespace(is_logged_in=True)
    mock_st.session_state = {
        "current_user_email": "admin@beta.gouv.fr",
        "current_user_role": "admin",
    }
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=False,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=False),
        ),
    ):
        enforce_page_auth(required_role="admin", requires_evals=False)

    mock_st.error.assert_not_called()
    mock_st.stop.assert_not_called()


def test_enforce_page_auth_allows_non_evals_page_when_disabled_local_bypass() -> None:
    """Local bypass can access requires_evals=False page when ENABLE_EVALS=False."""
    mock_st = MagicMock()
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=True,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=False),
        ),
    ):
        enforce_page_auth(required_role="admin", requires_evals=False)

    mock_st.error.assert_not_called()
    mock_st.stop.assert_not_called()


def test_enforce_page_auth_allows_evals_when_enabled() -> None:
    """Authenticated admin can access requires_evals=True page when ENABLE_EVALS=True."""
    mock_st = MagicMock()
    mock_st.user = SimpleNamespace(is_logged_in=True)
    mock_st.session_state = {
        "current_user_email": "admin@beta.gouv.fr",
        "current_user_role": "admin",
    }
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=False,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=True),
        ),
    ):
        enforce_page_auth(required_role="admin", requires_evals=True)

    mock_st.error.assert_not_called()
    mock_st.stop.assert_not_called()


def test_enforce_page_auth_checks_login_before_evals_flag() -> None:
    """Unauthenticated user hits the login guard before the ENABLE_EVALS check."""
    mock_st = MagicMock()
    mock_st.user = SimpleNamespace(is_logged_in=False)
    mock_st.button.return_value = False
    mock_st.stop.side_effect = _StopExecution

    with (
        patch("document_ia_evals.components.auth_ui.st", mock_st),
        patch(
            "document_ia_evals.components.auth_ui.is_local_bypass_allowed",
            return_value=False,
        ),
        patch(
            "document_ia_evals.components.auth_ui.config",
            SimpleNamespace(ENABLE_EVALS=False),
        ),
    ):
        with pytest.raises(_StopExecution):
            enforce_page_auth(required_role="admin", requires_evals=True)

    mock_st.error.assert_called_once()
    assert "Authentification requise" in mock_st.error.call_args.args[0]
    mock_st.stop.assert_called_once()
