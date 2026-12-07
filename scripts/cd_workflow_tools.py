#!/usr/bin/env python3
"""Stdlib-only CD workflow planning, PR preview commenting, and release notes tool.

Subcommands:
- `plan`: Evaluates GitHub Actions event context (`release`, `push` on
  `sandbox`/`develop`, `pull_request` labeled `build-preview`,
  `workflow_dispatch`), enforces fail-closed security
  guardrails, auto-detects open PR numbers when needed, and emits the dynamic
  build matrix to `$GITHUB_OUTPUT`.
- `update-release-notes`: Consolidates the 6 component inventories into
  `dist/release-images-inventory.json`, renders an idempotent Markdown digest
  table between HTML markers, updates the GitHub Release body, uploads the
  consolidated JSON asset, and appends the summary to `$GITHUB_STEP_SUMMARY`.
- `comment-pr-preview`: Loads the 4 core component inventories for a
  `build-preview` pull request build, renders a Markdown table of full Scaleway
  tags and immutable digests, and idempotently posts or updates a PR comment.

Zero third-party dependencies (Python 3.12+ stdlib only).
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, cast
import urllib.error
import urllib.parse
import urllib.request

SEMVER_TAG_RE: re.Pattern[str] = re.compile(
    r"^v[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$"
)
SCW_ENDPOINT_RE: re.Pattern[str] = re.compile(
    r"^rg\.[a-z0-9-]+\.scw\.cloud/[a-z0-9][a-z0-9._-]*$"
)
PR_NUMBER_RE: re.Pattern[str] = re.compile(r"^[1-9][0-9]*$")
GIT_SHA_RE: re.Pattern[str] = re.compile(r"^[0-9a-fA-F]{40}$")
GITHUB_REPO_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

PROTECTED_BRANCHES: frozenset[str] = frozenset({"main", "develop", "sandbox"})
PREVIEW_LABEL_NAME: str = "build-preview"
GITHUB_API_HOST: str = "https://api.github.com"
GITHUB_API_TIMEOUT_SECONDS: int = 15
CHECK_RUNS_PER_PAGE: int = 100
CHECK_RUNS_MAX_PAGES: int = 20
REQUIRED_CI_CHECK_NAMES: tuple[str, ...] = (
    "Ruff lint and Pytest (api)",
    "Ruff lint and Pytest (infra)",
    "Ruff lint and Pytest (worker)",
    "Ruff lint and Pytest (schemas)",
    "Ruff lint and Pytest (evals)",
    "Ruff lint and Pytest (auto-scaler)",
    "Gitleaks (historique complet)",
    "uv (verrou de workspace)",
)
_GITHUB_API_NETWORK_ERRORS: tuple[type[Exception], ...] = (
    urllib.error.URLError,
    TimeoutError,
    OSError,
    json.JSONDecodeError,
)

START_MARKER: str = "<!-- document-ia-cd-images:start -->"
END_MARKER: str = "<!-- document-ia-cd-images:end -->"
PREVIEW_COMMENT_MARKER: str = "<!-- document-ia-cd-preview -->"


def _sanitize_gha_message(message: str) -> str:
    """Prevent GitHub Actions workflow command injection via newlines."""
    return message.replace("\r", " ").replace("\n", " ")


@dataclass(frozen=True)
class ComponentSpec:
    """Static build specification for a deployable container image."""

    artifact: str
    dockerfile: str
    target: str
    role: str
    is_core: bool
    scw_supported: bool


COMPONENT_CATALOG: tuple[ComponentSpec, ...] = (
    ComponentSpec(
        artifact="document-ia-api",
        dockerfile="document-ia-api/Dockerfile",
        target="",
        role="api",
        is_core=True,
        scw_supported=True,
    ),
    ComponentSpec(
        artifact="document-ia-worker",
        dockerfile="document-ia-worker/Dockerfile",
        target="worker",
        role="worker",
        is_core=True,
        scw_supported=True,
    ),
    ComponentSpec(
        artifact="document-ia-remove-ppi",
        dockerfile="document-ia-worker/Dockerfile",
        target="remove_ppi",
        role="remove-ppi",
        is_core=True,
        scw_supported=True,
    ),
    ComponentSpec(
        artifact="document-ia-replicate-analytics",
        dockerfile="document-ia-worker/Dockerfile",
        target="replicate_analytics",
        role="replicate-analytics",
        is_core=True,
        scw_supported=True,
    ),
    ComponentSpec(
        artifact="document-ia-evals",
        dockerfile="document-ia-evals/Dockerfile",
        target="",
        role="evals",
        is_core=False,
        scw_supported=True,
    ),
    ComponentSpec(
        artifact="document-ia-auto-scaler",
        dockerfile="document-ia-auto-scaler/Dockerfile",
        target="",
        role="auto-scaler",
        is_core=False,
        scw_supported=False,
    ),
)

EXPECTED_RELEASE_COMPONENTS: tuple[str, ...] = tuple(
    spec.artifact for spec in COMPONENT_CATALOG
)
EXPECTED_CORE_COMPONENTS: tuple[str, ...] = tuple(
    spec.artifact for spec in COMPONENT_CATALOG if spec.is_core
)


class CDWorkflowError(RuntimeError):
    """Fail-closed error raised during CD planning or release notes updates."""


@dataclass(frozen=True)
class PlanResult:
    """Outputs emitted by the `plan` job to downstream workflow jobs."""

    matrix: dict[str, list[dict[str, str]]]
    scw_registry_host: str
    environment: str
    release_tag: str
    notices: tuple[str, ...] = ()


def validate_scw_endpoint(endpoint: str) -> str:
    """Validate SCW_REGISTRY_ENDPOINT and return the registry host."""
    cleaned = endpoint.strip()
    if not cleaned:
        raise CDWorkflowError(
            "SCW_REGISTRY_ENDPOINT repository variable is required when pushing "
            "to Scaleway Container Registry (fail-closed)."
        )
    if not SCW_ENDPOINT_RE.match(cleaned) or cleaned.endswith("/") or "//" in cleaned:
        raise CDWorkflowError(
            "SCW_REGISTRY_ENDPOINT is malformed: expected 'rg.<region>.scw.cloud/<namespace>' "
            "without scheme, double slashes, or trailing slash."
        )
    return cleaned.split("/", 1)[0]


def verify_release_commit_on_main(git_sha: str, release_tag: str) -> None:
    """Ensure the release commit is an ancestor of `origin/main`."""
    try:
        subprocess.run(
            [
                "git",
                "fetch",
                "--no-tags",
                "origin",
                "+refs/heads/main:refs/remotes/origin/main",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CDWorkflowError(
            f"Failed to fetch origin/main while verifying release tag '{release_tag}': "
            f"{exc.stderr.strip() or exc.returncode}"
        ) from None

    merge_base = subprocess.run(
        ["git", "merge-base", "--is-ancestor", git_sha, "origin/main"],
        check=False,
        capture_output=True,
        text=True,
    )
    if merge_base.returncode != 0:
        raise CDWorkflowError(
            f"Refusing to publish release tag '{release_tag}' ({git_sha}): "
            "commit is not an ancestor of origin/main."
        )


def detect_open_pr_number(
    repository: str,
    branch_name: str,
    gh_token: str,
) -> tuple[int | None, str | None]:
    """Query GitHub REST API for a unique open PR matching `owner:branch`.

    Returns `(pr_number, notice_message)`. Never logs or leaks `gh_token`.
    """
    repo_cleaned = repository.strip()
    if not GITHUB_REPO_RE.match(repo_cleaned):
        return (
            None,
            "Unable to auto-detect PR number: GITHUB_REPOSITORY is missing or invalid; "
            "falling back to 'pr-<short_sha>'.",
        )

    owner, repo = repo_cleaned.split("/", 1)
    head_param = urllib.parse.quote(f"{owner}:{branch_name}", safe="")
    url = (
        f"{GITHUB_API_HOST}/repos/{urllib.parse.quote(owner, safe='')}/"
        f"{urllib.parse.quote(repo, safe='')}/pulls?head={head_param}&state=open"
    )
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "document-ia-cd-planner/1.0",
    }
    cleaned_token = gh_token.strip()
    if cleaned_token:
        headers["Authorization"] = f"Bearer {cleaned_token}"

    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(
            request, timeout=GITHUB_API_TIMEOUT_SECONDS
        ) as response:
            raw_payload: object = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return (
            None,
            f"GitHub PR auto-detection failed with HTTP {exc.code}; "
            "falling back to 'pr-<short_sha>'.",
        )
    except _GITHUB_API_NETWORK_ERRORS:
        return (
            None,
            "GitHub PR auto-detection could not complete; "
            "falling back to 'pr-<short_sha>'.",
        )

    if not isinstance(raw_payload, list):
        return (
            None,
            "GitHub PR auto-detection returned an unexpected response; "
            "falling back to 'pr-<short_sha>'.",
        )

    pulls = cast(list[object], raw_payload)
    if len(pulls) == 1 and isinstance(pulls[0], dict):
        first_pull = cast(dict[str, Any], pulls[0])
        pr_num: object = first_pull.get("number")
        if isinstance(pr_num, int) and not isinstance(pr_num, bool) and pr_num >= 1:
            return pr_num, None

    if len(pulls) == 0:
        return (
            None,
            f"No open pull request found for branch '{branch_name}'; "
            "falling back to 'pr-<short_sha>'.",
        )
    return (
        None,
        f"Multiple ({len(pulls)}) open pull requests found for branch '{branch_name}'; "
        "falling back to 'pr-<short_sha>'.",
    )


def _fetch_commit_check_runs(
    owner: str,
    repo: str,
    commit_sha: str,
    gh_token: str,
) -> list[dict[str, Any]]:
    """Fetch all GitHub Check Runs for `owner/repo@commit_sha` with pagination.

    Never logs or leaks `gh_token` in error messages.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "document-ia-cd-planner/1.0",
    }
    cleaned_token = gh_token.strip()
    if cleaned_token:
        headers["Authorization"] = f"Bearer {cleaned_token}"

    quoted_owner = urllib.parse.quote(owner, safe="")
    quoted_repo = urllib.parse.quote(repo, safe="")
    all_runs: list[dict[str, Any]] = []

    for page in range(1, CHECK_RUNS_MAX_PAGES + 1):
        url = (
            f"{GITHUB_API_HOST}/repos/{quoted_owner}/{quoted_repo}/commits/"
            f"{commit_sha}/check-runs?per_page={CHECK_RUNS_PER_PAGE}&page={page}"
        )
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(
                request, timeout=GITHUB_API_TIMEOUT_SECONDS
            ) as response:
                raw_payload: object = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise CDWorkflowError(
                f"Failed to query GitHub check runs for {owner}/{repo}@{commit_sha[:7]}: "
                f"HTTP {exc.code}."
            ) from None
        except _GITHUB_API_NETWORK_ERRORS:
            raise CDWorkflowError(
                f"Failed to query GitHub check runs for {owner}/{repo}@{commit_sha[:7]}: "
                "network or JSON decoding error."
            ) from None

        if not isinstance(raw_payload, dict):
            raise CDWorkflowError(
                f"Unexpected GitHub check runs payload for {owner}/{repo}@{commit_sha[:7]}: "
                "expected JSON object."
            )

        payload = cast(dict[str, Any], raw_payload)
        raw_runs: object = payload.get("check_runs")
        if not isinstance(raw_runs, list):
            raise CDWorkflowError(
                f"Unexpected GitHub check runs payload for {owner}/{repo}@{commit_sha[:7]}: "
                "missing 'check_runs' list."
            )

        page_runs = cast(list[object], raw_runs)
        for entry in page_runs:
            if isinstance(entry, dict):
                all_runs.append(cast(dict[str, Any], entry))

        raw_total: object = payload.get("total_count")
        total_count = (
            raw_total
            if isinstance(raw_total, int) and not isinstance(raw_total, bool)
            else None
        )

        if not page_runs:
            break
        if total_count is not None:
            if len(all_runs) >= total_count:
                break
        elif len(page_runs) < CHECK_RUNS_PER_PAGE:
            break

    return all_runs


def verify_ci_checks_passed(
    repository: str,
    commit_sha: str,
    gh_token: str,
    *,
    poll_interval_seconds: float = 15.0,
    max_wait_seconds: float = 900.0,
) -> None:
    """Verify all required CI Check Runs succeeded for `commit_sha`.

    - Deduplicates check runs by `name`, keeping the highest `id` (latest re-run).
    - Fails fast immediately (0s wait) if any required check completed without
      `conclusion == "success"`.
    - Succeeds immediately (0s wait) if all required checks completed with
      `conclusion == "success"`.
    - Polls with a bounded timeout (`max_wait_seconds`) when required checks are
      missing (CI starting) or still `queued`/`in_progress`.
    """
    repo_cleaned = _validate_github_repo(repository, env_var="GITHUB_REPOSITORY")
    sha_cleaned = commit_sha.strip()
    if not GIT_SHA_RE.match(sha_cleaned):
        raise CDWorkflowError(
            f"Invalid or missing commit SHA '{sha_cleaned}': "
            "expected 40-char hex commit SHA."
        )

    owner, repo = repo_cleaned.split("/", 1)
    deadline = time.monotonic() + max(0.0, max_wait_seconds)

    while True:
        check_runs = _fetch_commit_check_runs(owner, repo, sha_cleaned, gh_token)

        latest_by_name: dict[str, dict[str, Any]] = {}
        latest_id_by_name: dict[str, int] = {}
        for run in check_runs:
            name: object = run.get("name")
            run_id: object = run.get("id")
            if not isinstance(name, str) or not name:
                continue
            normalized_id = (
                run_id
                if isinstance(run_id, int) and not isinstance(run_id, bool)
                else -1
            )
            if (
                name not in latest_id_by_name
                or normalized_id >= latest_id_by_name[name]
            ):
                latest_id_by_name[name] = normalized_id
                latest_by_name[name] = run

        failed: list[str] = []
        pending: list[str] = []
        missing: list[str] = []

        for check_name in REQUIRED_CI_CHECK_NAMES:
            run = latest_by_name.get(check_name)
            if run is None:
                missing.append(check_name)
                continue
            status = str(run.get("status") or "").strip().lower()
            conclusion = str(run.get("conclusion") or "").strip().lower()
            if status == "completed":
                if conclusion != "success":
                    failed.append(f"{check_name} ({conclusion or 'unknown'})")
            else:
                pending.append(f"{check_name} ({status or 'unknown'})")

        if failed:
            raise CDWorkflowError(
                f"Refusing CD build for {sha_cleaned[:7]}: required CI check(s) failed: "
                f"{', '.join(failed)}."
            )

        if not missing and not pending:
            return

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            details: list[str] = []
            if missing:
                details.append(f"missing: {', '.join(missing)}")
            if pending:
                details.append(f"in progress: {', '.join(pending)}")
            raise CDWorkflowError(
                f"Timed out waiting for required CI checks on {sha_cleaned[:7]} "
                f"({'; '.join(details)})."
            )

        sleep_seconds = min(max(0.0, poll_interval_seconds), remaining)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)


def compute_plan(env: Mapping[str, str]) -> PlanResult:
    """Compute the dynamic CD matrix and enforce all fail-closed guardrails."""
    event_name = env.get("GITHUB_EVENT_NAME", "").strip()
    git_ref = env.get("GITHUB_REF", "").strip()
    ref_name = env.get("GITHUB_REF_NAME", "").strip()
    ref_type = env.get("GITHUB_REF_TYPE", "").strip()
    git_sha = env.get("GITHUB_SHA", "").strip()
    repository = env.get("GITHUB_REPOSITORY", "").strip()
    registry = env.get("REGISTRY", "ghcr.io").strip() or "ghcr.io"
    registry_namespace = (
        env.get("REGISTRY_NAMESPACE", "etalab-ia").strip() or "etalab-ia"
    )
    scw_endpoint = env.get("SCW_REGISTRY_ENDPOINT", "").strip()
    scw_secret = env.get("SCW_REGISTRY_SECRET_KEY", "").strip()

    if not GIT_SHA_RE.match(git_sha):
        raise CDWorkflowError(
            f"Invalid or missing GITHUB_SHA '{git_sha}': expected 40-char hex commit SHA."
        )

    short_sha = git_sha[:7]
    sha12 = git_sha[:12]
    notices: list[str] = []

    selected_specs: list[ComponentSpec]
    ghcr_push_enabled = False
    scw_push_enabled = False
    scw_tag_suffixes: list[str] = []
    release_tag = ""
    environment = ""
    ci_check_commit_sha: str | None = None

    if event_name == "release":
        release_tag = env.get("RELEASE_TAG_NAME", "").strip() or ref_name
        if not SEMVER_TAG_RE.match(release_tag):
            raise CDWorkflowError(
                f"Refusing to publish release tag '{release_tag}': tag must match "
                f"lowercase semver pattern {SEMVER_TAG_RE.pattern}."
            )
        verify_release_commit_on_main(git_sha, release_tag)
        selected_specs = list(COMPONENT_CATALOG)
        ghcr_push_enabled = True
        scw_push_enabled = True
        scw_tag_suffixes = [release_tag, f"sha-{sha12}"]
        environment = "production"

    elif event_name == "push" and git_ref == "refs/heads/sandbox":
        selected_specs = [spec for spec in COMPONENT_CATALOG if spec.is_core]
        ghcr_push_enabled = False
        scw_push_enabled = True
        scw_tag_suffixes = [f"sandbox-{short_sha}"]
        environment = "sandbox"

    elif event_name == "push" and git_ref == "refs/heads/develop":
        selected_specs = [spec for spec in COMPONENT_CATALOG if spec.is_core]
        ghcr_push_enabled = False
        scw_push_enabled = True
        scw_tag_suffixes = [f"staging-{short_sha}"]
        environment = "staging"
        ci_check_commit_sha = git_sha

    elif event_name == "pull_request":
        pr_label_name = env.get("PR_LABEL_NAME", "").strip()
        if pr_label_name != PREVIEW_LABEL_NAME:
            raise CDWorkflowError(
                f"Refusing pull_request trigger for label '{pr_label_name}': "
                f"expected '{PREVIEW_LABEL_NAME}' (fail-closed)."
            )

        pr_head_repo = env.get("PR_HEAD_REPO", "").strip()
        if not repository or not pr_head_repo or pr_head_repo != repository:
            raise CDWorkflowError(
                f"Refusing pull_request trigger from external or unknown repository "
                f"'{pr_head_repo}' (expected '{repository}', fail-closed)."
            )

        raw_pr_number = env.get("PR_NUMBER", "").strip()
        if not PR_NUMBER_RE.match(raw_pr_number):
            raise CDWorkflowError(
                f"Invalid or missing PR_NUMBER '{raw_pr_number}': "
                "must match ^[1-9][0-9]*$."
            )

        pr_head_sha = env.get("PR_HEAD_SHA", "").strip()
        if pr_head_sha:
            if not GIT_SHA_RE.match(pr_head_sha):
                raise CDWorkflowError(
                    f"Invalid PR_HEAD_SHA '{pr_head_sha}': "
                    "expected 40-char hex commit SHA."
                )
            tag_short_sha = pr_head_sha[:7]
        else:
            tag_short_sha = short_sha

        selected_specs = [spec for spec in COMPONENT_CATALOG if spec.is_core]
        ghcr_push_enabled = False
        scw_push_enabled = True
        scw_tag_suffixes = [f"pr-{raw_pr_number}-{tag_short_sha}"]
        environment = f"pr-{raw_pr_number}"
        ci_check_commit_sha = pr_head_sha or git_sha

    elif event_name == "workflow_dispatch":
        push_to_scaleway = (
            env.get("INPUT_PUSH_TO_SCALEWAY", "").strip().lower() == "true"
        )
        include_evals = env.get("INPUT_INCLUDE_EVALS", "").strip().lower() == "true"
        raw_pr_number = env.get("INPUT_PR_NUMBER", "").strip()

        if raw_pr_number and not PR_NUMBER_RE.match(raw_pr_number):
            raise CDWorkflowError(
                f"Invalid pr_number input '{raw_pr_number}': must match ^[1-9][0-9]*$."
            )

        selected_specs = [
            spec
            for spec in COMPONENT_CATALOG
            if spec.is_core or (include_evals and spec.role == "evals")
        ]
        ghcr_push_enabled = False
        scw_push_enabled = push_to_scaleway

        if push_to_scaleway:
            if raw_pr_number:
                scw_tag_suffixes = [f"pr-{raw_pr_number}-{short_sha}"]
                environment = f"pr-{raw_pr_number}"
            elif (
                ref_type == "branch" and ref_name and ref_name not in PROTECTED_BRANCHES
            ):
                detected_pr, notice = detect_open_pr_number(
                    repository=repository,
                    branch_name=ref_name,
                    gh_token=env.get("GH_TOKEN", ""),
                )
                if notice:
                    notices.append(notice)
                if detected_pr is not None:
                    scw_tag_suffixes = [f"pr-{detected_pr}-{short_sha}"]
                    environment = f"pr-{detected_pr}"
                else:
                    scw_tag_suffixes = [f"pr-{short_sha}"]
                    environment = "pr"
            else:
                notices.append(
                    f"Skipping PR auto-detection for ref '{ref_name or git_ref}' "
                    f"(type='{ref_type or 'unknown'}'); using fallback tag 'pr-{short_sha}'."
                )
                scw_tag_suffixes = [f"pr-{short_sha}"]
                environment = "pr"
        else:
            scw_tag_suffixes = []
            environment = "dry-run"

    else:
        raise CDWorkflowError(
            f"Unsupported CD trigger event='{event_name}' ref='{git_ref}' (fail-closed)."
        )

    any_scw_push = scw_push_enabled and any(
        spec.scw_supported for spec in selected_specs
    )
    scw_registry_host = ""
    if any_scw_push:
        scw_registry_host = validate_scw_endpoint(scw_endpoint)
        if not scw_secret:
            raise CDWorkflowError(
                "SCW_REGISTRY_SECRET_KEY secret is not configured (fail-closed)."
            )

    if ci_check_commit_sha is not None:
        verify_ci_checks_passed(
            repository=repository,
            commit_sha=ci_check_commit_sha,
            gh_token=env.get("GH_TOKEN", ""),
        )

    matrix_items: list[dict[str, str]] = []
    for spec in selected_specs:
        image_repo = f"{registry}/{registry_namespace}/{spec.artifact}"
        local_tag = f"{spec.artifact}:{git_sha}"

        if ghcr_push_enabled:
            ghcr_tags = ",".join(
                [
                    f"{image_repo}:{release_tag}",
                    f"{image_repo}:sha-{sha12}",
                    f"{image_repo}:latest",
                ]
            )
            ghcr_should_push = "true"
        else:
            ghcr_tags = ""
            ghcr_should_push = "false"

        if scw_push_enabled and spec.scw_supported:
            scw_image_repo = f"{scw_endpoint}/{spec.artifact}"
            scw_tags = ",".join(
                f"{scw_image_repo}:{suffix}" for suffix in scw_tag_suffixes
            )
            scw_should_push = "true"
        else:
            scw_image_repo = ""
            scw_tags = ""
            scw_should_push = "false"

        matrix_items.append(
            {
                "artifact": spec.artifact,
                "dockerfile": spec.dockerfile,
                "target": spec.target,
                "role": spec.role,
                "local_tag": local_tag,
                "image_repo": image_repo,
                "ghcr_should_push": ghcr_should_push,
                "ghcr_tags": ghcr_tags,
                "scw_should_push": scw_should_push,
                "scw_image_repo": scw_image_repo,
                "scw_tags": scw_tags,
            }
        )

    return PlanResult(
        matrix={"include": matrix_items},
        scw_registry_host=scw_registry_host,
        environment=environment,
        release_tag=release_tag,
        notices=tuple(notices),
    )


def write_github_outputs(output_path: Path, values: Mapping[str, str]) -> None:
    """Write key=value outputs safely to `$GITHUB_OUTPUT` (no newlines permitted)."""
    lines: list[str] = []
    for key, val in values.items():
        if "\n" in val or "\r" in val:
            raise CDWorkflowError(
                f"Refusing to write multiline value to GITHUB_OUTPUT key '{key}'."
            )
        lines.append(f"{key}={val}\n")
    with output_path.open("a", encoding="utf-8") as handle:
        handle.writelines(lines)


def _md_code(value: str) -> str:
    sanitized = (
        value.replace("\r", " ")
        .replace("\n", " ")
        .replace("`", "'")
        .replace("|", "\\|")
    )
    return f"`{sanitized}`"


def _extract_short_tags(tags: object) -> str:
    if not isinstance(tags, list) or not tags:
        return "*None*"
    tag_list = cast(list[object], tags)
    short = [str(tag).rsplit(":", 1)[-1] for tag in tag_list]
    return ", ".join(_md_code(t) for t in short)


def _extract_full_tags(tags: object) -> str:
    if not isinstance(tags, list) or not tags:
        return "*Unavailable*"
    tag_list = cast(list[object], tags)
    cleaned = [str(tag).strip() for tag in tag_list if str(tag).strip()]
    if not cleaned:
        return "*Unavailable*"
    return ", ".join(_md_code(t) for t in cleaned)


def load_component_inventories(
    inventory_dir: Path,
    git_sha: str,
    *,
    expected_components: tuple[str, ...] = EXPECTED_RELEASE_COMPONENTS,
) -> list[dict[str, Any]]:
    """Load and validate all required component inventories."""
    if not GIT_SHA_RE.match(git_sha):
        raise CDWorkflowError(
            f"Invalid or missing GITHUB_SHA '{git_sha}': expected 40-char hex commit SHA."
        )

    inventories: dict[str, dict[str, Any]] = {}
    for path in sorted(inventory_dir.glob("*-inventory.json")):
        raw_data: object = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw_data, dict):
            raise CDWorkflowError(
                f"Invalid inventory payload in '{path.name}': expected JSON object."
            )
        data = cast(dict[str, Any], raw_data)
        if data.get("git_sha") != git_sha:
            raise CDWorkflowError(
                f"Inventory '{path.name}' git_sha mismatch: "
                f"expected '{git_sha}', got '{data.get('git_sha')}'."
            )
        artifact: object = data.get("artifact")
        role: object = data.get("role")
        if not isinstance(artifact, str) or not artifact.strip():
            raise CDWorkflowError(
                f"Inventory '{path.name}' is missing a valid 'artifact' field."
            )
        if not isinstance(role, str) or not role.strip():
            raise CDWorkflowError(
                f"Inventory '{path.name}' is missing a valid 'role' field."
            )
        inventories[artifact] = data

    missing = [name for name in expected_components if name not in inventories]
    if missing:
        raise CDWorkflowError(
            f"Missing required component inventories: {', '.join(missing)}"
        )

    return [inventories[name] for name in expected_components]


def render_release_section(
    release_tag: str,
    ordered_components: list[dict[str, Any]],
) -> str:
    """Render the Markdown digest & supply-chain section between HTML markers."""
    lines: list[str] = [
        START_MARKER,
        f"## Container Images & Verifiable Digests (`{release_tag}`)",
        "",
        "| Component | Role | Tags | Scaleway Digest (Kapsule) | GHCR Digest |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]

    for item in ordered_components:
        artifact = str(item["artifact"])
        role = str(item["role"])
        scw_tags = item.get("scw_published_tags")
        ghcr_tags = item.get("published_tags")
        display_tags = _extract_short_tags(scw_tags if scw_tags else ghcr_tags)

        scw_digest_raw = item.get("scw_repo_digest")
        if role == "auto-scaler":
            scw_cell = "*N/A (replaced by KEDA)*"
        elif isinstance(scw_digest_raw, str) and scw_digest_raw.strip():
            scw_cell = _md_code(scw_digest_raw.strip())
        else:
            scw_cell = "*Unavailable*"

        ghcr_digest_raw = item.get("repo_digest")
        if isinstance(ghcr_digest_raw, str) and ghcr_digest_raw.strip():
            ghcr_cell = _md_code(ghcr_digest_raw.strip())
        else:
            ghcr_cell = "*Unavailable*"

        lines.append(
            f"| {_md_code(artifact)} | {_md_code(role)} | {display_tags} | "
            f"{scw_cell} | {ghcr_cell} |"
        )

    lines.extend(
        [
            "",
            "> **Note**: GHCR also publishes the `:latest` tag for all 6 components. "
            "Scaleway Container Registry intentionally excludes `:latest` and "
            "`document-ia-auto-scaler` (replaced by KEDA on Scaleway Kapsule).",
            "",
            "<details>",
            "<summary>Build & Supply Chain Manifest (`flake.lock` / `uv.lock` / Image IDs)</summary>",
            "",
            "| Component | Image ID | `flake.lock` SHA-256 | `uv.lock` SHA-256 | Nix Runtime Store Path |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
    )

    for item in ordered_components:
        artifact = str(item["artifact"])
        image_id = str(item.get("image_id", ""))
        flake_sha = str(item.get("flake_lock_sha256", ""))
        uv_sha = str(item.get("uv_lock_sha256", ""))
        nix_path = str(item.get("nix_runtime_store_path", ""))
        lines.append(
            f"| {_md_code(artifact)} | {_md_code(image_id)} | {_md_code(flake_sha)} | "
            f"{_md_code(uv_sha)} | {_md_code(nix_path)} |"
        )

    lines.extend(["", "</details>", END_MARKER])
    return "\n".join(lines)


def merge_release_body(current_body: str, section_block: str) -> str:
    """Idempotently replace or append the digest section in a GitHub Release body."""
    start_idx = current_body.find(START_MARKER)
    end_idx = current_body.find(END_MARKER)
    if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
        updated_body = (
            current_body[:start_idx]
            + section_block
            + current_body[end_idx + len(END_MARKER) :]
        )
        if not updated_body.endswith("\n"):
            updated_body += "\n"
        return updated_body
    if current_body.strip():
        return current_body.rstrip() + "\n\n" + section_block + "\n"
    return section_block + "\n"


def render_pr_preview_comment(
    pr_number: str,
    head_sha: str,
    ordered_components: list[dict[str, Any]],
    *,
    run_url: str = "",
) -> str:
    """Render an idempotent PR preview comment listing Scaleway tags and digests."""
    short_sha = head_sha[:7]
    lines: list[str] = [
        PREVIEW_COMMENT_MARKER,
        f"## 🚀 Scaleway Preview Images (`pr-{pr_number}` — `{short_sha}`)",
        "",
        "| Component | Role | Scaleway Tag | Scaleway Digest |",
        "| :--- | :--- | :--- | :--- |",
    ]

    for item in ordered_components:
        artifact = str(item["artifact"])
        role = str(item["role"])
        scw_tag_cell = _extract_full_tags(item.get("scw_published_tags"))

        scw_digest_raw = item.get("scw_repo_digest")
        if isinstance(scw_digest_raw, str) and scw_digest_raw.strip():
            scw_digest_cell = _md_code(scw_digest_raw.strip())
        else:
            scw_digest_cell = "*Unavailable*"

        lines.append(
            f"| {_md_code(artifact)} | {_md_code(role)} | "
            f"{scw_tag_cell} | {scw_digest_cell} |"
        )

    lines.append("")
    cleaned_run_url = run_url.strip()
    if cleaned_run_url.startswith("https://") and not any(
        ch in cleaned_run_url for ch in ("\r", "\n", " ", "\t", ")")
    ):
        lines.append(f"Workflow run: [View logs & artifacts]({cleaned_run_url})")
        lines.append("")

    lines.append(
        f"> **Retention**: Preview images for `pr-{pr_number}` are automatically "
        "deleted when this pull request is closed or after 7 days."
    )
    return "\n".join(lines)


def _validate_github_repo(repo: str, *, env_var: str = "GH_REPO") -> str:
    cleaned = repo.strip()
    if not GITHUB_REPO_RE.match(cleaned):
        raise CDWorkflowError(
            f"Invalid or missing {env_var} '{cleaned}': expected '<owner>/<repo>'."
        )
    owner, name = cleaned.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise CDWorkflowError(
            f"Invalid {env_var} '{cleaned}': '.' and '..' path segments are forbidden."
        )
    return cleaned


def _parse_paginated_json_arrays(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse one or more concatenated JSON arrays emitted by `gh api --paginate`."""
    decoder = json.JSONDecoder()
    text = raw_stdout.strip()
    if not text:
        return []
    pos = 0
    items: list[dict[str, Any]] = []
    while pos < len(text):
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            break
        chunk, next_pos = decoder.raw_decode(text, pos)
        pos = next_pos
        if not isinstance(chunk, list):
            raise CDWorkflowError(
                "Unexpected response from GitHub comments API: expected JSON array."
            )
        for entry in cast(list[object], chunk):
            if isinstance(entry, dict):
                items.append(cast(dict[str, Any], entry))
    return items


def comment_pr_preview(
    env: Mapping[str, str],
    *,
    inventory_dir: Path = Path("dist/inventory"),
    comment_path: Path = Path("dist/pr-preview-comment.md"),
) -> str:
    """Post or idempotently update a PR comment with Scaleway preview images."""
    pr_number = env.get("PR_NUMBER", "").strip()
    if not PR_NUMBER_RE.match(pr_number):
        raise CDWorkflowError(
            f"Invalid or missing PR_NUMBER '{pr_number}': must match ^[1-9][0-9]*$."
        )

    git_sha = env.get("GITHUB_SHA", "").strip()
    if not GIT_SHA_RE.match(git_sha):
        raise CDWorkflowError(
            f"Invalid or missing GITHUB_SHA '{git_sha}': expected 40-char hex commit SHA."
        )

    pr_head_sha = env.get("PR_HEAD_SHA", "").strip()
    if pr_head_sha:
        if not GIT_SHA_RE.match(pr_head_sha):
            raise CDWorkflowError(
                f"Invalid PR_HEAD_SHA '{pr_head_sha}': expected 40-char hex commit SHA."
            )
        head_sha = pr_head_sha
    else:
        head_sha = git_sha

    repo = _validate_github_repo(env.get("GH_REPO", ""))

    ordered_components = load_component_inventories(
        inventory_dir,
        git_sha,
        expected_components=EXPECTED_CORE_COMPONENTS,
    )

    comment_body = render_pr_preview_comment(
        pr_number,
        head_sha,
        ordered_components,
        run_url=env.get("RUN_URL", ""),
    )
    comment_path.parent.mkdir(parents=True, exist_ok=True)
    comment_path.write_text(comment_body + "\n", encoding="utf-8")

    try:
        list_proc = subprocess.run(
            [
                "gh",
                "api",
                "--paginate",
                f"repos/{repo}/issues/{pr_number}/comments",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CDWorkflowError(
            f"Failed to list comments on PR #{pr_number}: "
            f"{exc.stderr.strip() or exc.returncode}"
        ) from None

    comments = _parse_paginated_json_arrays(list_proc.stdout or "")
    existing_comment_id: int | None = None
    for comment in comments:
        body: object = comment.get("body")
        cid: object = comment.get("id")
        if (
            isinstance(body, str)
            and PREVIEW_COMMENT_MARKER in body
            and isinstance(cid, int)
            and not isinstance(cid, bool)
            and cid > 0
        ):
            existing_comment_id = cid

    if existing_comment_id is not None:
        try:
            subprocess.run(
                [
                    "gh",
                    "api",
                    "-X",
                    "PATCH",
                    f"repos/{repo}/issues/comments/{existing_comment_id}",
                    "-F",
                    f"body=@{comment_path}",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            raise CDWorkflowError(
                f"Failed to update preview comment {existing_comment_id} on PR #{pr_number}: "
                f"{exc.stderr.strip() or exc.returncode}"
            ) from None
    else:
        try:
            subprocess.run(
                [
                    "gh",
                    "pr",
                    "comment",
                    pr_number,
                    "--body-file",
                    str(comment_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            raise CDWorkflowError(
                f"Failed to create preview comment on PR #{pr_number}: "
                f"{exc.stderr.strip() or exc.returncode}"
            ) from None

    return comment_body


def update_release_notes(
    env: Mapping[str, str],
    *,
    inventory_dir: Path = Path("dist/inventory"),
    consolidated_path: Path = Path("dist/release-images-inventory.json"),
    body_path: Path = Path("dist/release-body.md"),
) -> str:
    """Consolidate inventories, update GitHub Release body, and upload JSON asset."""
    release_tag = env.get("RELEASE_TAG", "").strip()
    git_sha = env.get("GITHUB_SHA", "").strip()

    if not release_tag or not SEMVER_TAG_RE.match(release_tag):
        raise CDWorkflowError(f"Invalid or missing RELEASE_TAG '{release_tag}'.")
    if not GIT_SHA_RE.match(git_sha):
        raise CDWorkflowError(
            f"Invalid or missing GITHUB_SHA '{git_sha}': expected 40-char hex commit SHA."
        )

    ordered_components = load_component_inventories(inventory_dir, git_sha)

    consolidated = {
        "release_tag": release_tag,
        "git_sha": git_sha,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "components": ordered_components,
    }
    consolidated_path.parent.mkdir(parents=True, exist_ok=True)
    consolidated_path.write_text(
        json.dumps(consolidated, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    section_block = render_release_section(release_tag, ordered_components)

    try:
        view_proc = subprocess.run(
            ["gh", "release", "view", release_tag, "--json", "body"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CDWorkflowError(
            f"Failed to read GitHub Release '{release_tag}': "
            f"{exc.stderr.strip() or exc.returncode}"
        ) from None
    raw_body_payload: object = json.loads(view_proc.stdout or "{}")
    raw_body: object = (
        cast(dict[str, Any], raw_body_payload).get("body")
        if isinstance(raw_body_payload, dict)
        else None
    )
    current_body = raw_body if isinstance(raw_body, str) else ""

    updated_body = merge_release_body(current_body, section_block)
    body_path.parent.mkdir(parents=True, exist_ok=True)
    body_path.write_text(updated_body, encoding="utf-8")

    subprocess.run(
        ["gh", "release", "edit", release_tag, "--notes-file", str(body_path)],
        check=True,
    )
    subprocess.run(
        [
            "gh",
            "release",
            "upload",
            release_tag,
            str(consolidated_path),
            "--clobber",
        ],
        check=True,
    )

    step_summary = env.get("GITHUB_STEP_SUMMARY", "").strip()
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as summary_file:
            summary_file.write(section_block + "\n")

    return section_block


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="CD workflow planner, PR preview commenter, and release notes updater."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "plan", help="Compute dynamic build matrix and validate guardrails."
    )
    update_parser = subparsers.add_parser(
        "update-release-notes",
        help="Consolidate inventories and update GitHub Release notes.",
    )
    update_parser.add_argument(
        "--inventory-dir",
        default="dist/inventory",
        help="Directory containing per-component *-inventory.json files.",
    )
    update_parser.add_argument(
        "--output-inventory",
        default="dist/release-images-inventory.json",
        help="Output path for consolidated release inventory JSON.",
    )
    update_parser.add_argument(
        "--output-body",
        default="dist/release-body.md",
        help="Output path for updated release body Markdown.",
    )
    comment_parser = subparsers.add_parser(
        "comment-pr-preview",
        help="Post or update an idempotent PR comment with Scaleway preview image tags and digests.",
    )
    comment_parser.add_argument(
        "--inventory-dir",
        default="dist/inventory",
        help="Directory containing per-component *-inventory.json files.",
    )
    comment_parser.add_argument(
        "--output-comment",
        default="dist/pr-preview-comment.md",
        help="Output path for rendered PR preview comment Markdown.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "plan":
            result = compute_plan(os.environ)
            for notice in result.notices:
                print(f"::notice::{_sanitize_gha_message(notice)}")

            matrix_json = json.dumps(result.matrix, separators=(",", ":"))
            outputs = {
                "matrix": matrix_json,
                "scw_registry_host": result.scw_registry_host,
                "environment": result.environment,
                "release_tag": result.release_tag,
            }

            github_output = os.environ.get("GITHUB_OUTPUT", "").strip()
            if github_output:
                write_github_outputs(Path(github_output), outputs)
            else:
                print(json.dumps(outputs, indent=2, sort_keys=True))
            return 0

        if args.command == "update-release-notes":
            update_release_notes(
                os.environ,
                inventory_dir=Path(args.inventory_dir),
                consolidated_path=Path(args.output_inventory),
                body_path=Path(args.output_body),
            )
            return 0

        if args.command == "comment-pr-preview":
            comment_pr_preview(
                os.environ,
                inventory_dir=Path(args.inventory_dir),
                comment_path=Path(args.output_comment),
            )
            return 0
    except (
        CDWorkflowError,
        subprocess.CalledProcessError,
        OSError,
        json.JSONDecodeError,
    ) as exc:
        print(f"::error::{_sanitize_gha_message(str(exc))}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
