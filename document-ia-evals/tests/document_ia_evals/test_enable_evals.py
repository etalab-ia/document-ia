"""Unit tests for the ENABLE_EVALS feature flag."""

import ast
from pathlib import Path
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
    """Admin navigation includes Pipeline Evaluation, Prompt Playground, and Data in order when enabled."""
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
    assert [p.page for p in pages["Data"]] == ["pages/export_dataset.py"]  # pyright: ignore [reportAttributeAccessIssue]
    assert [p.page for p in pages["Prompt Playground"]] == [  # pyright: ignore [reportAttributeAccessIssue]
        "pages/prompt_playground.py"
    ]


def test_build_navigation_pages_admin_evals_disabled() -> None:
    """Admin navigation hides Pipeline Evaluation, Prompt Playground, and Data when disabled."""
    from document_ia_evals.app import build_navigation_pages

    with patch("document_ia_evals.app.st.Page", side_effect=_fake_page):
        pages = build_navigation_pages("admin", enable_evals=False)

    assert list(pages.keys()) == [
        "Home",
        "API Playground",
        "Tool",
        "Administration",
    ]
    assert "Pipeline Evaluation" not in pages
    assert "Prompt Playground" not in pages
    assert "Data" not in pages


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
    error_message = mock_st.error.call_args.args[0]
    assert (
        error_message
        == "⛔ La brique d'évaluation est désactivée sur cet environnement."
    )
    assert "ENABLE_EVALS" not in error_message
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
    error_message = mock_st.error.call_args.args[0]
    assert (
        error_message
        == "⛔ La brique d'évaluation est désactivée sur cet environnement."
    )
    assert "ENABLE_EVALS" not in error_message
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


def test_enforce_page_auth_checks_admin_role_before_evals_flag() -> None:
    """Authenticated non-admin user hits the RBAC guard before the ENABLE_EVALS check."""
    mock_st = MagicMock()
    mock_st.user = SimpleNamespace(is_logged_in=True)
    mock_st.session_state = {
        "current_user_email": "user@beta.gouv.fr",
        "current_user_role": "user",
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
    assert "Accès refusé" in mock_st.error.call_args.args[0]
    mock_st.stop.assert_called_once()


@pytest.mark.parametrize("enable_evals", [True, False])
def test_home_page_features_adapt_to_enable_evals(enable_evals: bool) -> None:
    """Home page markdown lists eval features only when ENABLE_EVALS is True."""
    with patch("streamlit.set_page_config"):
        from document_ia_evals.pages import home as home_page

    mock_st = MagicMock()

    with (
        patch.object(home_page, "enforce_page_auth"),
        patch.object(home_page, "st", mock_st),
        patch.object(
            home_page,
            "config",
            SimpleNamespace(ENABLE_EVALS=enable_evals, ALLOW_INSECURE_REQUESTS=False),
        ),
    ):
        home_page.main()

    mock_st.markdown.assert_called_once()
    rendered_markdown = mock_st.markdown.call_args.args[0]
    assert "- Execute a workflow on a document" in rendered_markdown
    assert "- Retrieve results of an execution" in rendered_markdown
    if enable_evals:
        assert "- Create ground truth" in rendered_markdown
        assert "- Create new predictions" in rendered_markdown
    else:
        assert "- Create ground truth" not in rendered_markdown
        assert "- Create new predictions" not in rendered_markdown


def _has_enforce_page_auth_with_requires_evals_true(file_path: Path) -> bool:
    """Return True if the AST contains enforce_page_auth(..., requires_evals=True)."""
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_target = (isinstance(func, ast.Name) and func.id == "enforce_page_auth") or (
            isinstance(func, ast.Attribute) and func.attr == "enforce_page_auth"
        )
        if not is_target:
            continue
        for kw in node.keywords:
            if (
                kw.arg == "requires_evals"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
            ):
                return True
    return False


def test_all_evals_pages_enforce_requires_evals_guard() -> None:
    """All 10 evals pages (Pipeline Evaluation, Prompt Playground, Data) call enforce_page_auth(..., requires_evals=True)."""
    import document_ia_evals.app as app_module

    with patch("document_ia_evals.app.st.Page", side_effect=_fake_page):
        pages = app_module.build_navigation_pages("admin", enable_evals=True)

    evals_sections = ("Pipeline Evaluation", "Prompt Playground", "Data")
    evals_page_paths = [
        p.page  # pyright: ignore [reportAttributeAccessIssue]
        for section in evals_sections
        for p in pages[section]
    ]
    assert len(evals_page_paths) == 10

    package_root = Path(app_module.__file__).resolve().parent
    missing_guard = [
        rel_path
        for rel_path in evals_page_paths
        if not _has_enforce_page_auth_with_requires_evals_true(package_root / rel_path)
    ]
    assert missing_guard == [], (
        f"Pages missing enforce_page_auth(..., requires_evals=True): {missing_guard}"
    )
