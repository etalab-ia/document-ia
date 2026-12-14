from __future__ import annotations

import ast
from email.message import Message
import importlib.util
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
import urllib.error
from unittest.mock import patch

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT_PATH = REPO_ROOT / "scripts" / "cd_workflow_tools.py"
PRUNE_SCRIPT_PATH = REPO_ROOT / "scripts" / "prune_scw_registry.py"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

TEST_SHA = "0123456789abcdef0123456789abcdef01234567"
TEST_SCW_ENDPOINT = "rg.fr-par.scw.cloud/registry-documentia-shared"
TEST_SCW_SECRET = "scw-secret-value-never-log-xyz"
SHA_PIN_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")


@pytest.fixture(scope="module")
def cd_mod() -> Any:
    """Load `scripts/cd_workflow_tools.py` dynamically for unit tests."""
    module_name = "cd_workflow_tools"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class _FakeHTTPResponse:
    def __init__(self, payload: Any) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _base_env(**overrides: str) -> dict[str, str]:
    env = {
        "GITHUB_SHA": TEST_SHA,
        "GITHUB_REPOSITORY": "etalab-ia/document-ia",
        "REGISTRY": "ghcr.io",
        "REGISTRY_NAMESPACE": "etalab-ia",
        "SCW_REGISTRY_ENDPOINT": TEST_SCW_ENDPOINT,
        "SCW_REGISTRY_SECRET_KEY": TEST_SCW_SECRET,
    }
    env.update(overrides)
    return env


@pytest.mark.parametrize("script_path", [SCRIPT_PATH, PRUNE_SCRIPT_PATH])
def test_cd_and_prune_scripts_are_python_312_syntax_compatible(
    script_path: Path,
) -> None:
    """Ensure scripts run on ubuntu-latest system python3 (Python 3.12)."""
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(script_path), feature_version=(3, 12))
    assert isinstance(tree, ast.Module)


def test_plan_release_builds_6_images_pushes_6_ghcr_and_5_scw_no_latest(
    cd_mod: Any,
) -> None:
    env = _base_env(
        GITHUB_EVENT_NAME="release",
        GITHUB_REF="refs/tags/v2.3.4",
        GITHUB_REF_NAME="v2.3.4",
        RELEASE_TAG_NAME="v2.3.4",
    )
    ok_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch("subprocess.run", return_value=ok_proc):
        plan = cd_mod.compute_plan(env)

    items = plan.matrix["include"]
    assert len(items) == 6
    assert plan.environment == "production"
    assert plan.release_tag == "v2.3.4"
    assert plan.scw_registry_host == "rg.fr-par.scw.cloud"

    for item in items:
        assert item["ghcr_should_push"] == "true"
        assert ":v2.3.4" in item["ghcr_tags"]
        assert f":sha-{TEST_SHA[:12]}" in item["ghcr_tags"]
        assert ":latest" in item["ghcr_tags"]
        if item["role"] == "auto-scaler":
            assert item["scw_should_push"] == "false"
            assert item["scw_image_repo"] == ""
            assert item["scw_tags"] == ""
        else:
            assert item["scw_should_push"] == "true"
            assert item["scw_image_repo"] == f"{TEST_SCW_ENDPOINT}/{item['artifact']}"
            assert ":v2.3.4" in item["scw_tags"]
            assert f":sha-{TEST_SHA[:12]}" in item["scw_tags"]
            assert ":latest" not in item["scw_tags"]


def test_plan_release_rejects_invalid_tag_and_non_main_commit(cd_mod: Any) -> None:
    bad_tag_env = _base_env(
        GITHUB_EVENT_NAME="release",
        RELEASE_TAG_NAME="V1.0.0",
    )
    with pytest.raises(cd_mod.CDWorkflowError, match="lowercase semver"):
        cd_mod.compute_plan(bad_tag_env)

    not_ancestor_env = _base_env(
        GITHUB_EVENT_NAME="release",
        RELEASE_TAG_NAME="v1.0.0",
    )

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    with patch("subprocess.run", side_effect=fake_run):
        with pytest.raises(cd_mod.CDWorkflowError, match="not an ancestor"):
            cd_mod.compute_plan(not_ancestor_env)


@pytest.mark.parametrize(
    ("branch", "expected_env", "expected_prefix"),
    [
        ("sandbox", "sandbox", "sandbox-"),
        ("develop", "staging", "staging-"),
    ],
)
def test_plan_push_sandbox_and_develop_5_scw_images(
    cd_mod: Any, branch: str, expected_env: str, expected_prefix: str
) -> None:
    env = _base_env(
        GITHUB_EVENT_NAME="push",
        GITHUB_REF=f"refs/heads/{branch}",
        GITHUB_REF_NAME=branch,
        GITHUB_REF_TYPE="branch",
        GH_TOKEN="ghs_test_token",
    )
    with patch.object(cd_mod, "verify_ci_checks_passed") as mock_verify_ci:
        plan = cd_mod.compute_plan(env)
    if branch == "develop":
        mock_verify_ci.assert_called_once_with(
            repository="etalab-ia/document-ia",
            commit_sha=TEST_SHA,
            gh_token="ghs_test_token",
        )
    else:
        mock_verify_ci.assert_not_called()
    items = plan.matrix["include"]
    assert len(items) == 5
    assert plan.environment == expected_env
    assert plan.scw_registry_host == "rg.fr-par.scw.cloud"
    artifacts = [item["artifact"] for item in items]
    assert artifacts == [
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    ]
    for item in items:
        assert item["ghcr_should_push"] == "false"
        assert item["scw_should_push"] == "true"
        assert item["scw_tags"] == (
            f"{TEST_SCW_ENDPOINT}/{item['artifact']}:{expected_prefix}{TEST_SHA[:7]}"
        )


def test_plan_workflow_dispatch_explicit_pr_and_invalid_pr(cd_mod: Any) -> None:
    env = _base_env(
        GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_REF="refs/heads/feat/test",
        GITHUB_REF_NAME="feat/test",
        GITHUB_REF_TYPE="branch",
        INPUT_PUSH_TO_SCALEWAY="true",
        INPUT_PR_NUMBER="42",
    )
    plan = cd_mod.compute_plan(env)
    items = plan.matrix["include"]
    assert len(items) == 5
    assert [item["artifact"] for item in items] == [
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    ]
    assert plan.environment == "pr-42"
    assert all(item["scw_tags"].endswith(f":pr-42-{TEST_SHA[:7]}") for item in items)

    for bad_pr in ("0", "-1", "abc", "42;rm -rf /", "042"):
        bad_env = _base_env(
            GITHUB_EVENT_NAME="workflow_dispatch",
            INPUT_PUSH_TO_SCALEWAY="true",
            INPUT_PR_NUMBER=bad_pr,
        )
        with pytest.raises(cd_mod.CDWorkflowError, match="Invalid pr_number"):
            cd_mod.compute_plan(bad_env)


def test_plan_workflow_dispatch_autodetects_pr_and_falls_back(cd_mod: Any) -> None:
    env = _base_env(
        GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_REF="refs/heads/ci/scaleway-container-registry-cd",
        GITHUB_REF_NAME="ci/scaleway-container-registry-cd",
        GITHUB_REF_TYPE="branch",
        INPUT_PUSH_TO_SCALEWAY="true",
        INPUT_PR_NUMBER="",
        GH_TOKEN="ghs_test_token_do_not_log",
    )
    with patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse([{"number": 307}]),
    ):
        plan = cd_mod.compute_plan(env)

    assert len(plan.matrix["include"]) == 5
    artifacts = [i["artifact"] for i in plan.matrix["include"]]
    assert "document-ia-evals" in artifacts
    assert "document-ia-auto-scaler" not in artifacts
    assert plan.environment == "pr-307"
    assert plan.notices == ()
    assert all(
        item["scw_tags"].endswith(f":pr-307-{TEST_SHA[:7]}")
        for item in plan.matrix["include"]
    )

    # 0 open PRs -> fallback pr-<short_sha> + notice
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse([])):
        fallback_plan = cd_mod.compute_plan(env)
    assert fallback_plan.environment == "pr"
    assert len(fallback_plan.notices) == 1
    assert all(
        item["scw_tags"].endswith(f":pr-{TEST_SHA[:7]}")
        for item in fallback_plan.matrix["include"]
    )


def test_plan_workflow_dispatch_dry_run_no_scw_credentials_needed(
    cd_mod: Any,
) -> None:
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_SHA": TEST_SHA,
        "GITHUB_REF": "refs/heads/feat/dry",
        "GITHUB_REF_NAME": "feat/dry",
        "GITHUB_REF_TYPE": "branch",
        "INPUT_PUSH_TO_SCALEWAY": "false",
        "SCW_REGISTRY_ENDPOINT": "",
        "SCW_REGISTRY_SECRET_KEY": "",
    }
    plan = cd_mod.compute_plan(env)
    items = plan.matrix["include"]
    assert len(items) == 5
    assert [item["artifact"] for item in items] == [
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    ]
    assert plan.environment == "dry-run"
    assert plan.scw_registry_host == ""
    for item in items:
        assert item["ghcr_should_push"] == "false"
        assert item["scw_should_push"] == "false"


def test_plan_fail_fast_on_missing_or_malformed_scw_config(cd_mod: Any) -> None:
    for bad_ep in (
        "",
        "https://rg.fr-par.scw.cloud/ns",
        "rg.fr-par.scw.cloud/ns/",
        "rg.fr-par.scw.cloud//ns",
    ):
        env = _base_env(
            GITHUB_EVENT_NAME="push",
            GITHUB_REF="refs/heads/develop",
            SCW_REGISTRY_ENDPOINT=bad_ep,
        )
        with pytest.raises(cd_mod.CDWorkflowError, match="SCW_REGISTRY_ENDPOINT"):
            cd_mod.compute_plan(env)

    missing_secret_env = _base_env(
        GITHUB_EVENT_NAME="push",
        GITHUB_REF="refs/heads/develop",
        SCW_REGISTRY_SECRET_KEY="",
    )
    with pytest.raises(cd_mod.CDWorkflowError, match="SCW_REGISTRY_SECRET_KEY"):
        cd_mod.compute_plan(missing_secret_env)


def _write_all_6_inventories(
    inventory_dir: Path,
    cd_mod: Any,
    *,
    git_sha: str = TEST_SHA,
    inject_dirty_chars: bool = False,
) -> None:
    inventory_dir.mkdir(parents=True, exist_ok=True)
    for spec in cd_mod.COMPONENT_CATALOG:
        image_id = "sha256:abc`def|ghi\njkl" if inject_dirty_chars else "sha256:123456"
        payload = {
            "artifact": spec.artifact,
            "role": spec.role,
            "git_sha": git_sha,
            "image_id": image_id,
            "published_tags": [
                f"ghcr.io/etalab-ia/{spec.artifact}:v1.0.0",
                f"ghcr.io/etalab-ia/{spec.artifact}:sha-{git_sha[:12]}",
                f"ghcr.io/etalab-ia/{spec.artifact}:latest",
            ],
            "repo_digest": f"ghcr.io/etalab-ia/{spec.artifact}@sha256:aaaa",
            "scw_published_tags": (
                [
                    f"{TEST_SCW_ENDPOINT}/{spec.artifact}:v1.0.0",
                    f"{TEST_SCW_ENDPOINT}/{spec.artifact}:sha-{git_sha[:12]}",
                ]
                if spec.scw_supported
                else []
            ),
            "scw_repo_digest": (
                f"{TEST_SCW_ENDPOINT}/{spec.artifact}@sha256:bbbb"
                if spec.scw_supported
                else None
            ),
            "flake_lock_sha256": "f" * 64,
            "uv_lock_sha256": "u" * 64,
            "nix_runtime_store_path": "/nix/store/abc-env",
        }
        (inventory_dir / f"{spec.artifact}-inventory.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )


def _write_scw_5_inventories(
    inventory_dir: Path,
    cd_mod: Any,
    *,
    pr_number: str = "307",
    head_short_sha: str = "abcdef0",
    git_sha: str = TEST_SHA,
    inject_dirty_chars: bool = False,
    omit_digest_for_role: str | None = None,
) -> None:
    inventory_dir.mkdir(parents=True, exist_ok=True)
    for spec in cd_mod.COMPONENT_CATALOG:
        if not spec.scw_supported:
            continue
        scw_tag = f"{TEST_SCW_ENDPOINT}/{spec.artifact}:pr-{pr_number}-{head_short_sha}"
        scw_digest: str | None = f"{TEST_SCW_ENDPOINT}/{spec.artifact}@sha256:deadbeef"
        if inject_dirty_chars and spec.role == "api":
            scw_tag = f"{scw_tag}`pipe|new\nline"
            scw_digest = f"{scw_digest}`bad|ch\r\nar"
        if omit_digest_for_role == spec.role:
            scw_digest = None
        payload = {
            "artifact": spec.artifact,
            "role": spec.role,
            "environment": f"pr-{pr_number}",
            "git_sha": git_sha,
            "image_id": "sha256:123456",
            "published_tags": [],
            "repo_digest": None,
            "scw_published_tags": [scw_tag],
            "scw_repo_digest": scw_digest,
            "flake_lock_sha256": "f" * 64,
            "uv_lock_sha256": "u" * 64,
            "nix_runtime_store_path": "/nix/store/abc-env",
        }
        (inventory_dir / f"{spec.artifact}-inventory.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )


def test_update_release_notes_null_body_idempotent_merge_and_sanitization(
    cd_mod: Any, tmp_path: Path
) -> None:
    inv_dir = tmp_path / "inventory"
    out_inv = tmp_path / "release-images-inventory.json"
    out_body = tmp_path / "release-body.md"
    summary = tmp_path / "step-summary.md"
    _write_all_6_inventories(inv_dir, cd_mod, inject_dirty_chars=True)

    calls: list[list[str]] = []

    def fake_gh(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["gh", "release", "view"]:
            # Test body: null handling
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout='{"body": null}', stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    env = {
        "RELEASE_TAG": "v1.0.0",
        "GITHUB_SHA": TEST_SHA,
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    with patch("subprocess.run", side_effect=fake_gh):
        section = cd_mod.update_release_notes(
            env,
            inventory_dir=inv_dir,
            consolidated_path=out_inv,
            body_path=out_body,
        )

    assert out_inv.is_file()
    consolidated = json.loads(out_inv.read_text(encoding="utf-8"))
    assert consolidated["release_tag"] == "v1.0.0"
    assert len(consolidated["components"]) == 6

    # Sanitization: backticks, pipes, newlines escaped/stripped inside _md_code
    assert "`sha256:abc'def\\|ghi jkl`" in section
    assert "*N/A (replaced by KEDA)*" in section
    assert summary.read_text(encoding="utf-8").startswith(cd_mod.START_MARKER)

    # Verify idempotent merge preserves user content around markers
    existing_body = (
        "## Changelog\n- Fix bug\n\n"
        f"{cd_mod.START_MARKER}\nOLD CONTENT\n{cd_mod.END_MARKER}\n\n"
        "Footer notes."
    )
    merged = cd_mod.merge_release_body(existing_body, section)
    assert "## Changelog" in merged
    assert "Footer notes." in merged
    assert "OLD CONTENT" not in merged
    assert merged.count(cd_mod.START_MARKER) == 1
    assert merged.count(cd_mod.END_MARKER) == 1

    # Verify gh release upload uses --clobber
    assert any(c[:3] == ["gh", "release", "upload"] and "--clobber" in c for c in calls)


def test_update_release_notes_fails_closed_on_missing_component_or_sha_mismatch(
    cd_mod: Any, tmp_path: Path
) -> None:
    inv_dir = tmp_path / "inventory"
    _write_all_6_inventories(inv_dir, cd_mod)
    (inv_dir / "document-ia-evals-inventory.json").unlink()

    with pytest.raises(cd_mod.CDWorkflowError, match="Missing required component"):
        cd_mod.load_component_inventories(inv_dir, TEST_SHA)

    # Restore and corrupt git_sha
    _write_all_6_inventories(inv_dir, cd_mod)
    with pytest.raises(cd_mod.CDWorkflowError, match="git_sha mismatch"):
        cd_mod.load_component_inventories(inv_dir, "f" * 40)


@pytest.mark.parametrize("bad_sha", ["", "   ", "not-a-sha", "0123456"])
def test_update_release_notes_rejects_empty_or_invalid_github_sha(
    cd_mod: Any, tmp_path: Path, bad_sha: str
) -> None:
    inv_dir = tmp_path / "inventory"
    _write_all_6_inventories(inv_dir, cd_mod)

    with pytest.raises(cd_mod.CDWorkflowError, match="Invalid or missing GITHUB_SHA"):
        cd_mod.update_release_notes(
            {"RELEASE_TAG": "v1.0.0", "GITHUB_SHA": bad_sha},
            inventory_dir=inv_dir,
            consolidated_path=tmp_path / "out.json",
            body_path=tmp_path / "body.md",
        )

    with pytest.raises(cd_mod.CDWorkflowError, match="Invalid or missing GITHUB_SHA"):
        cd_mod.load_component_inventories(inv_dir, bad_sha)


@pytest.mark.parametrize(
    "workflow_filename",
    [
        "document-ia-cd.yml",
        "_scw-registry-prune.yml",
        "registry-cleanup.yml",
    ],
)
def test_workflow_yaml_owasp_cicd_compliance(workflow_filename: str) -> None:
    workflow_path = WORKFLOWS_DIR / workflow_filename
    assert workflow_path.is_file(), f"Missing workflow {workflow_path}"

    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)

    # 0. Forbidden trigger: pull_request_target must never be present
    # (PyYAML 1.1 parses unquoted `on:` key as boolean True)
    triggers = data.get("on") if "on" in data else data.get(True)
    assert triggers is not None
    if isinstance(triggers, dict):
        assert "pull_request_target" not in triggers, (
            f"{workflow_filename} must never use pull_request_target."
        )
    elif isinstance(triggers, list):
        assert "pull_request_target" not in triggers
    else:
        assert str(triggers) != "pull_request_target"

    # 1. Root permissions must be explicitly empty ({})
    assert data.get("permissions") == {}, (
        f"{workflow_filename} must declare `permissions: {{}}` at root."
    )

    jobs = data.get("jobs", {})
    assert isinstance(jobs, dict) and len(jobs) > 0

    for job_name, job in jobs.items():
        assert isinstance(job, dict)
        # Reusable workflow call uses local path
        if "uses" in job:
            uses_val = str(job["uses"])
            if not uses_val.startswith("./.github/workflows/"):
                assert SHA_PIN_RE.match(uses_val), (
                    f"{workflow_filename} job '{job_name}' must SHA-pin uses: {uses_val}"
                )

        steps = job.get("steps", [])
        if not isinstance(steps, list):
            continue
        for idx, step in enumerate(steps):
            assert isinstance(step, dict)
            # 2. 100% of third-party `uses:` must be 40-hex SHA pinned
            if "uses" in step:
                uses_val = str(step["uses"])
                if not uses_val.startswith("./"):
                    assert SHA_PIN_RE.match(uses_val), (
                        f"{workflow_filename} job '{job_name}' step #{idx} "
                        f"must SHA-pin uses: {uses_val}"
                    )
                if uses_val.startswith("actions/checkout@"):
                    with_block = step.get("with", {})
                    assert with_block.get("persist-credentials") is False, (
                        f"{workflow_filename} job '{job_name}' step #{idx} "
                        "actions/checkout must set persist-credentials: false"
                    )
                if uses_val.startswith("docker/build-push-action@"):
                    with_block = step.get("with", {})
                    assert with_block.get("platforms") == "linux/amd64", (
                        f"{workflow_filename} build-push-action must pin platforms: linux/amd64"
                    )

            # 3. Zero `${{` interpolation inside `run:` blocks
            if "run" in step:
                run_script = str(step["run"])
                assert "${{" not in run_script, (
                    f"{workflow_filename} job '{job_name}' step #{idx} "
                    "contains forbidden `${{` interpolation inside `run:`."
                )


@pytest.mark.parametrize(
    "bad_endpoint",
    [
        "ghcr.io/etalab-ia",
        "evil.example.com/ns",
        "rg.fr-par.scw.cloud/ns/extra",
        "rg..scw.cloud/ns",
        "rg.fr-par.scw.cloud.evil.test/ns",
    ],
)
def test_plan_rejects_non_scaleway_registry_host(
    cd_mod: Any, bad_endpoint: str
) -> None:
    """SEC-02: reject any non-Scaleway host or extra path segment."""
    with pytest.raises(
        cd_mod.CDWorkflowError, match=r"rg\.<region>\.scw\.cloud/<namespace>"
    ):
        cd_mod.validate_scw_endpoint(bad_endpoint)

    env = _base_env(
        GITHUB_EVENT_NAME="push",
        GITHUB_REF="refs/heads/develop",
        SCW_REGISTRY_ENDPOINT=bad_endpoint,
    )
    with pytest.raises(
        cd_mod.CDWorkflowError, match=r"rg\.<region>\.scw\.cloud/<namespace>"
    ):
        cd_mod.compute_plan(env)


def test_detect_open_pr_number_handles_multiple_prs_http_errors_and_never_leaks_token(
    cd_mod: Any,
) -> None:
    secret_token = "ghs_super_secret_token_must_never_leak_999"

    # Multiple open PRs -> fallback + notice without token
    with patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse([{"number": 10}, {"number": 11}]),
    ):
        pr_num, notice = cd_mod.detect_open_pr_number(
            "etalab-ia/document-ia", "feat/multi", secret_token
        )
    assert pr_num is None
    assert notice is not None
    assert "Multiple (2)" in notice
    assert secret_token not in notice

    # HTTP error -> fallback + notice without token
    http_err = urllib.error.HTTPError(
        url="https://api.github.com/repos/etalab-ia/document-ia/pulls",
        code=403,
        msg=f"Forbidden ({secret_token})",
        hdrs=Message(),
        fp=io.BytesIO(b'{"message": "rate limit"}'),
    )
    with patch("urllib.request.urlopen", side_effect=http_err):
        pr_num, notice = cd_mod.detect_open_pr_number(
            "etalab-ia/document-ia", "feat/http-err", secret_token
        )
    assert pr_num is None
    assert notice is not None
    assert "HTTP 403" in notice
    assert secret_token not in notice

    # Network URLError -> fallback + notice without token
    url_err = urllib.error.URLError(f"connection failed with {secret_token}")
    with patch("urllib.request.urlopen", side_effect=url_err):
        pr_num, notice = cd_mod.detect_open_pr_number(
            "etalab-ia/document-ia", "feat/net-err", secret_token
        )
    assert pr_num is None
    assert notice is not None
    assert "could not complete" in notice
    assert secret_token not in notice


def test_update_release_notes_validates_role_and_propagates_gh_view_stderr(
    cd_mod: Any, tmp_path: Path
) -> None:
    """QUAL-03: missing role fails closed and gh release view stderr is surfaced."""
    inv_dir = tmp_path / "inventory"
    _write_all_6_inventories(inv_dir, cd_mod)

    # Remove 'role' from one component inventory
    api_inv_path = inv_dir / "document-ia-api-inventory.json"
    api_payload = json.loads(api_inv_path.read_text(encoding="utf-8"))
    del api_payload["role"]
    api_inv_path.write_text(json.dumps(api_payload), encoding="utf-8")

    with pytest.raises(cd_mod.CDWorkflowError, match="missing a valid 'role' field"):
        cd_mod.load_component_inventories(inv_dir, TEST_SHA)

    # Restore inventories and simulate gh release view failure with stderr
    _write_all_6_inventories(inv_dir, cd_mod)
    view_err = subprocess.CalledProcessError(
        returncode=1,
        cmd=["gh", "release", "view", "v1.0.0", "--json", "body"],
        stderr="release not found on GitHub",
    )
    with patch("subprocess.run", side_effect=view_err):
        with pytest.raises(cd_mod.CDWorkflowError, match="release not found on GitHub"):
            cd_mod.update_release_notes(
                {"RELEASE_TAG": "v1.0.0", "GITHUB_SHA": TEST_SHA},
                inventory_dir=inv_dir,
                consolidated_path=tmp_path / "out.json",
                body_path=tmp_path / "body.md",
            )


def test_scw_registry_prune_checks_out_trusted_default_branch() -> None:
    """SEC-01: _scw-registry-prune.yml must check out scripts/prune_scw_registry.py from a trusted ref."""
    workflow_path = WORKFLOWS_DIR / "_scw-registry-prune.yml"
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    triggers = data.get("on") if "on" in data else data.get(True)
    assert isinstance(triggers, dict)

    inputs = triggers["workflow_call"]["inputs"]
    assert "script_ref" in inputs
    assert inputs["script_ref"]["type"] == "string"
    assert inputs["script_ref"]["required"] is False
    assert inputs["script_ref"]["default"] == ""

    steps = data["jobs"]["prune"]["steps"]
    checkout_steps = [
        step
        for step in steps
        if isinstance(step, dict)
        and str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert len(checkout_steps) == 1
    with_block = checkout_steps[0]["with"]
    assert (
        with_block.get("ref")
        == "${{ inputs.script_ref || github.event.repository.default_branch }}"
    )
    assert with_block.get("persist-credentials") is False


def test_plan_pull_request_build_preview_internal_repo(cd_mod: Any) -> None:
    head_sha = "abcdef0123456789abcdef0123456789abcdef01"
    env = _base_env(
        GITHUB_EVENT_NAME="pull_request",
        GITHUB_REF="refs/pull/307/merge",
        PR_LABEL_NAME="build-preview",
        PR_NUMBER="307",
        PR_HEAD_REPO="etalab-ia/document-ia",
        PR_HEAD_SHA=head_sha,
        GH_TOKEN="ghs_pr_token",
    )
    with patch.object(cd_mod, "verify_ci_checks_passed") as mock_verify_ci:
        plan = cd_mod.compute_plan(env)
    mock_verify_ci.assert_called_once_with(
        repository="etalab-ia/document-ia",
        commit_sha=head_sha,
        gh_token="ghs_pr_token",
    )
    items = plan.matrix["include"]
    assert len(items) == 5
    assert plan.environment == "pr-307"
    assert plan.scw_registry_host == "rg.fr-par.scw.cloud"
    assert [item["artifact"] for item in items] == [
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    ]
    for item in items:
        assert item["ghcr_should_push"] == "false"
        assert item["ghcr_tags"] == ""
        assert item["scw_should_push"] == "true"
        assert item["scw_tags"] == (
            f"{TEST_SCW_ENDPOINT}/{item['artifact']}:pr-307-{head_sha[:7]}"
        )

    # When PR_HEAD_SHA is omitted, falls back to GITHUB_SHA
    env_no_head_sha = _base_env(
        GITHUB_EVENT_NAME="pull_request",
        GITHUB_REF="refs/pull/307/merge",
        PR_LABEL_NAME="build-preview",
        PR_NUMBER="307",
        PR_HEAD_REPO="etalab-ia/document-ia",
        PR_HEAD_SHA="",
        GH_TOKEN="ghs_pr_token",
    )
    with patch.object(cd_mod, "verify_ci_checks_passed") as mock_verify_ci_fallback:
        fallback_plan = cd_mod.compute_plan(env_no_head_sha)
    mock_verify_ci_fallback.assert_called_once_with(
        repository="etalab-ia/document-ia",
        commit_sha=TEST_SHA,
        gh_token="ghs_pr_token",
    )
    assert all(
        item["scw_tags"].endswith(f":pr-307-{TEST_SHA[:7]}")
        for item in fallback_plan.matrix["include"]
    )


def test_plan_pull_request_rejects_wrong_label_fork_invalid_pr_and_invalid_sha(
    cd_mod: Any,
) -> None:
    # Wrong or missing label
    for bad_label in ("", "enhancement", "build-preview-2"):
        env = _base_env(
            GITHUB_EVENT_NAME="pull_request",
            PR_LABEL_NAME=bad_label,
            PR_NUMBER="307",
            PR_HEAD_REPO="etalab-ia/document-ia",
            PR_HEAD_SHA=TEST_SHA,
        )
        with pytest.raises(cd_mod.CDWorkflowError, match="build-preview"):
            cd_mod.compute_plan(env)

    # Fork or missing head repo (defense in depth)
    for bad_repo in ("", "attacker/document-ia", "etalab-ia/other-repo"):
        env = _base_env(
            GITHUB_EVENT_NAME="pull_request",
            PR_LABEL_NAME="build-preview",
            PR_NUMBER="307",
            PR_HEAD_REPO=bad_repo,
            PR_HEAD_SHA=TEST_SHA,
        )
        with pytest.raises(
            cd_mod.CDWorkflowError, match="external or unknown repository"
        ):
            cd_mod.compute_plan(env)

    # Invalid or missing PR_NUMBER
    for bad_pr in ("", "0", "-1", "abc", "042", "307;rm -rf /"):
        env = _base_env(
            GITHUB_EVENT_NAME="pull_request",
            PR_LABEL_NAME="build-preview",
            PR_NUMBER=bad_pr,
            PR_HEAD_REPO="etalab-ia/document-ia",
            PR_HEAD_SHA=TEST_SHA,
        )
        with pytest.raises(
            cd_mod.CDWorkflowError, match="Invalid or missing PR_NUMBER"
        ):
            cd_mod.compute_plan(env)

    # Invalid PR_HEAD_SHA
    for bad_sha in ("not-a-sha", "0123456", "g" * 40):
        env = _base_env(
            GITHUB_EVENT_NAME="pull_request",
            PR_LABEL_NAME="build-preview",
            PR_NUMBER="307",
            PR_HEAD_REPO="etalab-ia/document-ia",
            PR_HEAD_SHA=bad_sha,
        )
        with pytest.raises(cd_mod.CDWorkflowError, match="Invalid PR_HEAD_SHA"):
            cd_mod.compute_plan(env)


def test_comment_pr_preview_creates_new_comment_with_5_scw_images_and_sanitization(
    cd_mod: Any, tmp_path: Path
) -> None:
    head_sha = "abcdef0123456789abcdef0123456789abcdef01"
    inv_dir = tmp_path / "inventory"
    comment_path = tmp_path / "pr-preview-comment.md"
    _write_scw_5_inventories(
        inv_dir,
        cd_mod,
        pr_number="307",
        head_short_sha=head_sha[:7],
        inject_dirty_chars=True,
        omit_digest_for_role="worker",
    )

    calls: list[list[str]] = []

    def fake_gh(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["gh", "api", "--paginate"]:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=json.dumps([{"id": 101, "body": "Regular review comment"}]),
                stderr="",
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    env = {
        "GH_REPO": "etalab-ia/document-ia",
        "PR_NUMBER": "307",
        "PR_HEAD_SHA": head_sha,
        "GITHUB_SHA": TEST_SHA,
        "RUN_URL": "https://github.com/etalab-ia/document-ia/actions/runs/987654321",
    }
    with patch("subprocess.run", side_effect=fake_gh):
        body = cd_mod.comment_pr_preview(
            env, inventory_dir=inv_dir, comment_path=comment_path
        )

    assert comment_path.is_file()
    assert comment_path.read_text(encoding="utf-8").strip() == body.strip()
    assert body.startswith(cd_mod.PREVIEW_COMMENT_MARKER)
    assert "## 🚀 Scaleway Preview Images (`pr-307` — `abcdef0`)" in body
    assert "| Component | Role | Scaleway Tag | Scaleway Digest |" in body

    # All 5 Scaleway components present with full tags & digests; auto-scaler excluded
    assert len(cd_mod.EXPECTED_SCW_COMPONENTS) == 5
    for artifact in cd_mod.EXPECTED_SCW_COMPONENTS:
        assert f"`{artifact}`" in body
        assert f"{TEST_SCW_ENDPOINT}/{artifact}:pr-307-abcdef0" in body
    assert "`document-ia-evals`" in body
    assert "document-ia-auto-scaler" not in body

    # Sanitization of backticks, pipes, and newlines + Unavailable fallback
    expected_api_tag = (
        f"{TEST_SCW_ENDPOINT}/document-ia-api:pr-307-{head_sha[:7]}'pipe\\|new line"
    )
    assert f"`{expected_api_tag}`" in body
    assert f"`{TEST_SCW_ENDPOINT}/document-ia-api@sha256:deadbeef'bad\\|ch  ar`" in body
    assert "*Unavailable*" in body
    assert "https://github.com/etalab-ia/document-ia/actions/runs/987654321" in body
    assert "7 days" in body

    # Non-HTTPS run URL must be ignored
    unsafe_rendered = cd_mod.render_pr_preview_comment(
        "307",
        head_sha,
        cd_mod.load_component_inventories(
            inv_dir, TEST_SHA, expected_components=cd_mod.EXPECTED_SCW_COMPONENTS
        ),
        run_url="javascript:alert(1)",
    )
    assert "javascript:" not in unsafe_rendered

    # Verified gh commands: list comments + gh pr comment create
    assert calls == [
        [
            "gh",
            "api",
            "--paginate",
            "repos/etalab-ia/document-ia/issues/307/comments",
        ],
        [
            "gh",
            "pr",
            "comment",
            "307",
            "--body-file",
            str(comment_path),
        ],
    ]


def test_comment_pr_preview_updates_existing_marked_comment_idempotently(
    cd_mod: Any, tmp_path: Path
) -> None:
    inv_dir = tmp_path / "inventory"
    comment_path = tmp_path / "pr-preview-comment.md"
    _write_scw_5_inventories(
        inv_dir,
        cd_mod,
        pr_number="307",
        head_short_sha=TEST_SHA[:7],
    )

    calls: list[list[str]] = []
    # Simulate multi-page concatenated JSON arrays emitted by `gh api --paginate`
    paginated_stdout = json.dumps(
        [
            {"id": 100, "body": "Unrelated comment"},
            {"id": 200, "body": f"{cd_mod.PREVIEW_COMMENT_MARKER}\nOld preview #1"},
            {"id": True, "body": f"{cd_mod.PREVIEW_COMMENT_MARKER}\nBool id ignored"},
            {"id": 0, "body": f"{cd_mod.PREVIEW_COMMENT_MARKER}\nZero id ignored"},
        ]
    ) + json.dumps(
        [
            {"id": 350, "body": f"{cd_mod.PREVIEW_COMMENT_MARKER}\nOld preview #2"},
            {"id": 400, "body": "Another human review comment"},
        ]
    )

    def fake_gh(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["gh", "api", "--paginate"]:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout=paginated_stdout, stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    # Omit PR_HEAD_SHA to verify fallback to GITHUB_SHA
    env = {
        "GH_REPO": "etalab-ia/document-ia",
        "PR_NUMBER": "307",
        "GITHUB_SHA": TEST_SHA,
    }
    with patch("subprocess.run", side_effect=fake_gh):
        body = cd_mod.comment_pr_preview(
            env, inventory_dir=inv_dir, comment_path=comment_path
        )

    assert f"## 🚀 Scaleway Preview Images (`pr-307` — `{TEST_SHA[:7]}`)" in body
    assert calls == [
        [
            "gh",
            "api",
            "--paginate",
            "repos/etalab-ia/document-ia/issues/307/comments",
        ],
        [
            "gh",
            "api",
            "-X",
            "PATCH",
            "repos/etalab-ia/document-ia/issues/comments/350",
            "-F",
            f"body=@{comment_path}",
        ],
    ]


def test_comment_pr_preview_fails_closed_on_missing_inventory_and_invalid_inputs(
    cd_mod: Any, tmp_path: Path
) -> None:
    inv_dir = tmp_path / "inventory"
    comment_path = tmp_path / "pr-preview-comment.md"
    _write_scw_5_inventories(inv_dir, cd_mod)

    # Missing Scaleway component inventory (including evals)
    (inv_dir / "document-ia-evals-inventory.json").unlink()
    with pytest.raises(cd_mod.CDWorkflowError, match="Missing required component"):
        cd_mod.comment_pr_preview(
            {
                "GH_REPO": "etalab-ia/document-ia",
                "PR_NUMBER": "307",
                "GITHUB_SHA": TEST_SHA,
            },
            inventory_dir=inv_dir,
            comment_path=comment_path,
        )

    _write_scw_5_inventories(inv_dir, cd_mod)

    # Invalid PR_NUMBER
    for bad_pr in ("", "0", "-5", "abc", "042"):
        with pytest.raises(
            cd_mod.CDWorkflowError, match="Invalid or missing PR_NUMBER"
        ):
            cd_mod.comment_pr_preview(
                {
                    "GH_REPO": "etalab-ia/document-ia",
                    "PR_NUMBER": bad_pr,
                    "GITHUB_SHA": TEST_SHA,
                },
                inventory_dir=inv_dir,
                comment_path=comment_path,
            )

    # Invalid GITHUB_SHA
    for bad_sha in ("", "not-a-sha", "0123456"):
        with pytest.raises(
            cd_mod.CDWorkflowError, match="Invalid or missing GITHUB_SHA"
        ):
            cd_mod.comment_pr_preview(
                {
                    "GH_REPO": "etalab-ia/document-ia",
                    "PR_NUMBER": "307",
                    "GITHUB_SHA": bad_sha,
                },
                inventory_dir=inv_dir,
                comment_path=comment_path,
            )

    # Invalid PR_HEAD_SHA
    with pytest.raises(cd_mod.CDWorkflowError, match="Invalid PR_HEAD_SHA"):
        cd_mod.comment_pr_preview(
            {
                "GH_REPO": "etalab-ia/document-ia",
                "PR_NUMBER": "307",
                "GITHUB_SHA": TEST_SHA,
                "PR_HEAD_SHA": "short",
            },
            inventory_dir=inv_dir,
            comment_path=comment_path,
        )

    # Invalid GH_REPO (including '.' and '..')
    for bad_repo in ("", "no-slash", "./document-ia", "etalab-ia/..", "a/b/c"):
        with pytest.raises(cd_mod.CDWorkflowError, match="GH_REPO"):
            cd_mod.comment_pr_preview(
                {
                    "GH_REPO": bad_repo,
                    "PR_NUMBER": "307",
                    "GITHUB_SHA": TEST_SHA,
                },
                inventory_dir=inv_dir,
                comment_path=comment_path,
            )

    # Propagates stderr when gh api fails
    api_err = subprocess.CalledProcessError(
        returncode=1,
        cmd=[
            "gh",
            "api",
            "--paginate",
            "repos/etalab-ia/document-ia/issues/307/comments",
        ],
        stderr="HTTP 403: Resource not accessible by integration",
    )
    with patch("subprocess.run", side_effect=api_err):
        with pytest.raises(
            cd_mod.CDWorkflowError,
            match="Resource not accessible by integration",
        ):
            cd_mod.comment_pr_preview(
                {
                    "GH_REPO": "etalab-ia/document-ia",
                    "PR_NUMBER": "307",
                    "GITHUB_SHA": TEST_SHA,
                },
                inventory_dir=inv_dir,
                comment_path=comment_path,
            )


def test_cd_workflow_pull_request_preview_label_guardrails() -> None:
    """Verify document-ia-cd.yml pull_request trigger, plan guardrails, and finalize-pr-preview job."""
    workflow_path = WORKFLOWS_DIR / "document-ia-cd.yml"
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    triggers = data.get("on") if "on" in data else data.get(True)
    assert isinstance(triggers, dict)

    assert "pull_request_target" not in triggers
    assert triggers.get("pull_request") == {"types": ["labeled"]}

    jobs = data["jobs"]
    plan_if = str(jobs["plan"].get("if", ""))
    assert "github.event_name != 'pull_request'" in plan_if
    assert "github.event.label.name == 'build-preview'" in plan_if
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository" in plan_if
    )

    assert "remove-preview-label" not in jobs
    finalize_job = jobs["finalize-pr-preview"]
    assert finalize_job.get("permissions") == {
        "contents": "read",
        "pull-requests": "write",
    }
    assert finalize_job.get("needs") == ["plan", "build-verify-and-publish"]
    finalize_if = str(finalize_job.get("if", ""))
    assert "always()" in finalize_if
    assert "github.event_name == 'pull_request'" in finalize_if
    assert "github.event.label.name == 'build-preview'" in finalize_if
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository"
        in finalize_if
    )

    finalize_steps = finalize_job.get("steps", [])
    assert len(finalize_steps) == 4

    checkout_step, download_step, comment_step, remove_step = finalize_steps
    for success_step in (checkout_step, download_step, comment_step):
        assert "needs.build-verify-and-publish.result == 'success'" in str(
            success_step.get("if", "")
        )

    assert str(checkout_step.get("uses", "")).startswith("actions/checkout@")
    assert checkout_step["with"]["sparse-checkout"] == "scripts/cd_workflow_tools.py"
    assert checkout_step["with"]["sparse-checkout-cone-mode"] is False
    assert checkout_step["with"]["persist-credentials"] is False

    assert str(download_step.get("uses", "")).startswith("actions/download-artifact@")
    assert download_step["with"]["pattern"] == "inventory-*"
    assert download_step["with"]["path"] == "dist/inventory"
    assert download_step["with"]["merge-multiple"] is True

    assert "comment-pr-preview" in str(comment_step.get("run", ""))
    assert "always()" in str(remove_step.get("if", ""))
    assert "--remove-label" in str(remove_step.get("run", ""))


def test_cd_workflow_plan_has_checks_read_and_no_duplicate_ci_job() -> None:
    """Verify plan has checks: read, CI is not re-run via workflow_call, and build depends only on plan."""
    ci_path = WORKFLOWS_DIR / "document-ia-ci.yml"
    ci_data = yaml.safe_load(ci_path.read_text(encoding="utf-8"))
    assert isinstance(ci_data, dict)
    ci_triggers = ci_data.get("on") if "on" in ci_data else ci_data.get(True)
    assert isinstance(ci_triggers, dict)
    assert "workflow_call" not in ci_triggers
    assert ci_data["concurrency"]["group"] == "${{ github.workflow }}-${{ github.ref }}"

    cd_path = WORKFLOWS_DIR / "document-ia-cd.yml"
    cd_data = yaml.safe_load(cd_path.read_text(encoding="utf-8"))
    assert isinstance(cd_data, dict)
    jobs = cd_data["jobs"]

    assert "ci" not in jobs
    for job in jobs.values():
        assert job.get("uses") != "./.github/workflows/document-ia-ci.yml"

    plan_job = jobs["plan"]
    assert plan_job.get("timeout-minutes") == 20
    assert plan_job.get("permissions") == {
        "contents": "read",
        "pull-requests": "read",
        "checks": "read",
    }

    build_job = jobs["build-verify-and-publish"]
    assert build_job.get("needs") == ["plan"]


def _make_required_check_runs(
    cd_mod: Any,
    *,
    overrides: dict[str, tuple[str, str | None]] | None = None,
    start_id: int = 100,
) -> list[dict[str, Any]]:
    overrides = overrides or {}
    runs: list[dict[str, Any]] = []
    for idx, name in enumerate(cd_mod.REQUIRED_CI_CHECK_NAMES):
        status, conclusion = overrides.get(name, ("completed", "success"))
        runs.append(
            {
                "id": start_id + idx,
                "name": name,
                "status": status,
                "conclusion": conclusion,
            }
        )
    return runs


def test_verify_ci_checks_passed_all_success_immediate(cd_mod: Any) -> None:
    payload = {
        "total_count": len(cd_mod.REQUIRED_CI_CHECK_NAMES),
        "check_runs": _make_required_check_runs(cd_mod),
    }
    with (
        patch(
            "urllib.request.urlopen", return_value=_FakeHTTPResponse(payload)
        ) as mock_urlopen,
        patch("time.sleep") as mock_sleep,
    ):
        cd_mod.verify_ci_checks_passed(
            "etalab-ia/document-ia", TEST_SHA, "ghs_secret_token"
        )

    assert mock_urlopen.call_count == 1
    mock_sleep.assert_not_called()


def test_verify_ci_checks_passed_fails_fast_on_failure_without_sleep(
    cd_mod: Any,
) -> None:
    payload = {
        "total_count": len(cd_mod.REQUIRED_CI_CHECK_NAMES),
        "check_runs": _make_required_check_runs(
            cd_mod,
            overrides={
                "Ruff lint and Pytest (worker)": ("completed", "failure"),
                "Ruff lint and Pytest (api)": ("in_progress", None),
            },
        ),
    }
    with (
        patch(
            "urllib.request.urlopen", return_value=_FakeHTTPResponse(payload)
        ) as mock_urlopen,
        patch("time.sleep") as mock_sleep,
    ):
        with pytest.raises(
            cd_mod.CDWorkflowError,
            match=r"Ruff lint and Pytest \(worker\) \(failure\)",
        ):
            cd_mod.verify_ci_checks_passed(
                "etalab-ia/document-ia", TEST_SHA, "ghs_secret_token"
            )

    assert mock_urlopen.call_count == 1
    mock_sleep.assert_not_called()


def test_verify_ci_checks_passed_deduplicates_rerun_by_highest_id(
    cd_mod: Any,
) -> None:
    runs = _make_required_check_runs(cd_mod, start_id=200)
    # Add an older failed run (lower id) for one of the required checks
    runs.append(
        {
            "id": 50,
            "name": "Ruff lint and Pytest (infra)",
            "status": "completed",
            "conclusion": "failure",
        }
    )
    payload = {"total_count": len(runs), "check_runs": runs}
    with (
        patch(
            "urllib.request.urlopen", return_value=_FakeHTTPResponse(payload)
        ) as mock_urlopen,
        patch("time.sleep") as mock_sleep,
    ):
        cd_mod.verify_ci_checks_passed(
            "etalab-ia/document-ia", TEST_SHA, "ghs_secret_token"
        )

    assert mock_urlopen.call_count == 1
    mock_sleep.assert_not_called()


def test_verify_ci_checks_passed_polls_until_in_progress_checks_succeed(
    cd_mod: Any,
) -> None:
    first_payload = {
        "total_count": len(cd_mod.REQUIRED_CI_CHECK_NAMES),
        "check_runs": _make_required_check_runs(
            cd_mod,
            overrides={"Gitleaks (historique complet)": ("in_progress", None)},
        ),
    }
    second_payload = {
        "total_count": len(cd_mod.REQUIRED_CI_CHECK_NAMES),
        "check_runs": _make_required_check_runs(cd_mod),
    }
    with (
        patch(
            "urllib.request.urlopen",
            side_effect=[
                _FakeHTTPResponse(first_payload),
                _FakeHTTPResponse(second_payload),
            ],
        ) as mock_urlopen,
        patch("time.monotonic", side_effect=[0.0, 1.0, 16.0]),
        patch("time.sleep") as mock_sleep,
    ):
        cd_mod.verify_ci_checks_passed(
            "etalab-ia/document-ia",
            TEST_SHA,
            "ghs_secret_token",
            poll_interval_seconds=15.0,
            max_wait_seconds=60.0,
        )

    assert mock_urlopen.call_count == 2
    mock_sleep.assert_called_once_with(15.0)


def test_verify_ci_checks_passed_timeout_and_never_leaks_token(cd_mod: Any) -> None:
    secret_token = "ghs_super_secret_check_runs_token_999"
    # Missing Gitleaks and in_progress api check
    runs = [
        run
        for run in _make_required_check_runs(
            cd_mod,
            overrides={"Ruff lint and Pytest (api)": ("in_progress", None)},
        )
        if run["name"] != "Gitleaks (historique complet)"
    ]
    payload = {"total_count": len(runs), "check_runs": runs}

    with (
        patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(payload)),
        patch("time.monotonic", side_effect=[0.0, 5.0, 31.0]),
        patch("time.sleep") as mock_sleep,
    ):
        with pytest.raises(cd_mod.CDWorkflowError) as exc_info:
            cd_mod.verify_ci_checks_passed(
                "etalab-ia/document-ia",
                TEST_SHA,
                secret_token,
                poll_interval_seconds=15.0,
                max_wait_seconds=30.0,
            )

    err_msg = str(exc_info.value)
    assert "Timed out waiting for required CI checks" in err_msg
    assert "Gitleaks (historique complet)" in err_msg
    assert "Ruff lint and Pytest (api) (in_progress)" in err_msg
    assert secret_token not in err_msg
    mock_sleep.assert_called_once_with(15.0)

    # HTTP error must also fail closed without leaking gh_token
    http_err = urllib.error.HTTPError(
        url="https://api.github.com/repos/etalab-ia/document-ia/commits/x/check-runs",
        code=403,
        msg=f"Forbidden ({secret_token})",
        hdrs=Message(),
        fp=io.BytesIO(b'{"message": "forbidden"}'),
    )
    with patch("urllib.request.urlopen", side_effect=http_err):
        with pytest.raises(cd_mod.CDWorkflowError) as http_exc_info:
            cd_mod.verify_ci_checks_passed(
                "etalab-ia/document-ia", TEST_SHA, secret_token
            )
    assert "HTTP 403" in str(http_exc_info.value)
    assert secret_token not in str(http_exc_info.value)


def test_cd_workflow_dispatch_has_no_include_evals_input(cd_mod: Any) -> None:
    """Verify include_evals input and INPUT_INCLUDE_EVALS env var are removed from document-ia-cd.yml."""
    workflow_path = WORKFLOWS_DIR / "document-ia-cd.yml"
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)

    triggers = data.get("on") if "on" in data else data.get(True)
    assert isinstance(triggers, dict)
    dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
    assert "include_evals" not in dispatch_inputs

    plan_steps = data["jobs"]["plan"]["steps"]
    plan_step = next(step for step in plan_steps if step.get("id") == "plan")
    plan_env = plan_step.get("env", {})
    assert "INPUT_INCLUDE_EVALS" not in plan_env

    # Ensure scw_supported is the single source of truth on ComponentSpec
    assert not hasattr(cd_mod.COMPONENT_CATALOG[0], "is_core")
    assert cd_mod.EXPECTED_SCW_COMPONENTS == (
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    )
