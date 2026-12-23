"""Pure, Streamlit-free helper functions for the Document IA QA local UI.

Provides:
- Strict report path validation confined to `qa/reports/` (no path traversal)
- JSON report discovery and automatic type detection (`"run"` vs `"load"`)
- Safe CLI command builders (`list[str]`, never `shell=True`) for `qa run` and `qa load`
- Structured comparison between two `LoadReport` instances (ms & % deltas)
- Local fixture discovery in `qa/data/` (excluding `scenarios/`, hidden files, `README.md`)
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from qa.config import DEFAULT_FIXTURES_DIR, PACKAGE_DIR
from qa.fixtures import (
    DEFAULT_SCENARIOS_DIR,
    discover_scenario_files,
    list_synthetic_fixtures,
)
from qa.models import LatencyStats, LoadReport, RunReport, ScenarioDefinition
from qa.runners.protocol_runner import PROTOCOL_SCENARIOS, ProtocolScenarioSpec
from qa.runners.scenario_runner import load_scenarios

DEFAULT_REPORTS_DIR = PACKAGE_DIR / "reports"

ReportKind = Literal["run", "load"]

_EXCLUDED_ROOT_FILES = frozenset({"readme.md"})


class ReportPathTraversalError(ValueError):
    """Raised when a report filename is invalid or escapes the reports directory."""


@dataclass(frozen=True, slots=True)
class DiscoveredReport:
    """Metadata summary for a JSON QA report discovered on disk."""

    path: Path
    name: str
    kind: ReportKind
    env: str
    started_at: str
    duration_s: float
    summary_label: str
    mtime: float


class MetricDelta(BaseModel):
    """Delta between a baseline and a target scalar metric."""

    metric: str
    baseline: float
    target: float
    delta: float
    delta_pct: float | None = None
    unit: str = ""
    higher_is_better: bool = False


class LatencyComparison(BaseModel):
    """Percentile-by-percentile latency comparison for one pipeline stage."""

    stage: Literal["submit", "process", "e2e"]
    avg: MetricDelta
    p50: MetricDelta
    p95: MetricDelta
    p99: MetricDelta
    max: MetricDelta


class LoadComparisonReport(BaseModel):
    """Structured comparison between two LoadReport JSON files."""

    baseline_env: str
    target_env: str
    baseline_file: str = ""
    target_file: str = ""
    baseline_workflow_id: str
    target_workflow_id: str
    baseline_total_requests: int
    target_total_requests: int
    baseline_concurrency: int
    target_concurrency: int
    duration_s: MetricDelta
    success_rate_pct: MetricDelta
    rate_limit_429_total: MetricDelta
    backpressure_503_total: MetricDelta
    http_500_total: MetricDelta
    submit_latency: LatencyComparison
    process_latency: LatencyComparison
    e2e_latency: LatencyComparison


def resolve_report_path(
    report_name: str,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> Path:
    """Validate and confine a report filename strictly inside `reports_dir`.

    Rejects empty strings, null bytes, absolute paths, home-relative paths (`~`),
    parent directory traversal (`..`), backslashes, and symlink escapes.
    Automatically appends `.json` if no `.json` suffix is present.
    """
    cleaned = report_name.strip()
    if not cleaned:
        raise ReportPathTraversalError("Report filename cannot be empty.")
    if "\x00" in cleaned:
        raise ReportPathTraversalError("Report filename contains a null byte.")
    if "\\" in cleaned:
        raise ReportPathTraversalError(
            f"Backslashes are forbidden in report filename: '{cleaned}'."
        )
    if cleaned.startswith("~"):
        raise ReportPathTraversalError(
            f"Home-relative paths are forbidden for report filename: '{cleaned}'."
        )

    candidate_rel = Path(cleaned)
    if candidate_rel.is_absolute():
        raise ReportPathTraversalError(
            f"Absolute paths are forbidden for report filename: '{cleaned}'."
        )
    if ".." in candidate_rel.parts:
        raise ReportPathTraversalError(
            f"Parent directory traversal ('..') is forbidden: '{cleaned}'."
        )
    if any(part.startswith(".") for part in candidate_rel.parts):
        raise ReportPathTraversalError(
            f"Hidden path components are forbidden in report filename: '{cleaned}'."
        )

    if not cleaned.lower().endswith(".json"):
        cleaned = f"{cleaned}.json"
        candidate_rel = Path(cleaned)

    base_resolved = reports_dir.resolve()
    raw_target = base_resolved / candidate_rel

    # Guard against symlink traversal along existing parents or the target itself
    if raw_target.is_symlink():
        raise ReportPathTraversalError(
            f"Refusing to write report through symlink: '{raw_target}'."
        )

    resolved_target = raw_target.resolve()
    if resolved_target == base_resolved or not resolved_target.is_relative_to(
        base_resolved
    ):
        raise ReportPathTraversalError(
            f"Report path '{report_name}' escapes reports directory '{reports_dir}'."
        )

    return resolved_target


def detect_report_kind(payload: dict[str, Any]) -> ReportKind | None:
    """Detect whether a parsed JSON object is a `LoadReport` or a `RunReport`."""
    if "records" in payload and "assertions" in payload and "total_requests" in payload:
        return "load"
    if "results" in payload and "summary" in payload and "env" in payload:
        return "run"
    return None


def load_load_report(path: Path) -> LoadReport:
    """Load and validate a `LoadReport` JSON file."""
    return LoadReport.model_validate_json(path.read_text(encoding="utf-8"))


def load_any_report(
    path: Path,
) -> tuple[Literal["run"], RunReport] | tuple[Literal["load"], LoadReport]:
    """Load a JSON report from disk and return `(kind, model)`."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"Report file '{path}' does not contain a JSON object.")
    kind = detect_report_kind(raw)
    if kind == "load":
        return "load", LoadReport.model_validate(raw)
    if kind == "run":
        return "run", RunReport.model_validate(raw)
    raise ValueError(f"Unrecognized QA report schema in '{path}'.")


def _summarize_discovered_payload(kind: ReportKind, payload: dict[str, Any]) -> str:
    if kind == "run":
        summary = payload.get("summary") or {}
        passed = int(summary.get("passed", 0))
        total = int(summary.get("total", 0))
        failed = int(summary.get("failed", 0))
        errors = int(summary.get("errors", 0))
        return f"{passed}/{total} PASS (fail={failed}, err={errors})"

    assertions = payload.get("assertions") or {}
    success_count = int(payload.get("success_count", 0))
    total_requests = int(payload.get("total_requests", 0))
    success_rate = float(assertions.get("success_rate_pct", 0.0))
    e2e = payload.get("e2e_latency") or {}
    p95 = float(e2e.get("p95_ms", 0.0))
    return (
        f"{success_count}/{total_requests} OK ({success_rate:.1f}%) | p95={p95:.0f}ms"
    )


def discover_reports(
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> list[DiscoveredReport]:
    """Discover valid `RunReport` and `LoadReport` JSON files in `reports_dir`.

    Non-JSON files, hidden files, symlinks escaping `reports_dir`, and malformed
    JSON files are safely ignored. Results are sorted newest-first by mtime.
    """
    if not reports_dir.is_dir():
        return []

    base_resolved = reports_dir.resolve()
    discovered: list[DiscoveredReport] = []

    for entry in sorted(reports_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.suffix.lower() != ".json":
            continue
        if not entry.is_file():
            continue
        resolved = entry.resolve()
        if not resolved.is_relative_to(base_resolved):
            continue
        try:
            raw = json.loads(resolved.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue

        kind = detect_report_kind(raw)
        if kind is None:
            continue

        env_val = str(raw.get("env", "unknown"))
        started_at = str(raw.get("started_at", ""))
        try:
            duration_s = float(raw.get("duration_s", 0.0))
        except (TypeError, ValueError):
            duration_s = 0.0
        try:
            mtime = resolved.stat().st_mtime
        except OSError:
            mtime = 0.0

        discovered.append(
            DiscoveredReport(
                path=resolved,
                name=entry.name,
                kind=kind,
                env=env_val,
                started_at=started_at,
                duration_s=duration_s,
                summary_label=_summarize_discovered_payload(kind, raw),
                mtime=mtime,
            )
        )

    discovered.sort(key=lambda item: (-item.mtime, item.name))
    return discovered


def discover_local_fixtures(
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR,
) -> list[str]:
    """Discover local document files inside `fixtures_dir`.

    Returns sorted relative POSIX paths (usable directly with `--files`).
    Excludes `scenarios/`, hidden files/directories, `README.md` at the root,
    and any symlink escaping `fixtures_dir`.
    """
    if not fixtures_dir.is_dir():
        return []

    base_resolved = fixtures_dir.resolve()
    found: list[str] = []

    for path in base_resolved.rglob("*"):
        if not path.is_file():
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(base_resolved):
            continue
        rel = path.relative_to(base_resolved)
        parts = rel.parts
        if not parts:
            continue
        if any(part.startswith(".") for part in parts):
            continue
        if parts[0].lower() == "scenarios":
            continue
        if len(parts) == 1 and parts[0].lower() in _EXCLUDED_ROOT_FILES:
            continue
        found.append(rel.as_posix())

    return sorted(found)


def discover_synthetic_fixtures() -> list[str]:
    """Return sorted `synthetic:<name>` fixture identifiers."""
    return list_synthetic_fixtures()


def discover_all_scenarios(
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR,
) -> tuple[list[ScenarioDefinition], list[ProtocolScenarioSpec], list[str]]:
    """Discover declarative YAML scenarios, protocol scenarios, and all sorted tags."""
    scenario_files = discover_scenario_files(
        fixtures_dir=fixtures_dir,
        default_scenarios_dir=DEFAULT_SCENARIOS_DIR,
    )
    declarative = load_scenarios(scenario_files)
    protocols = list(PROTOCOL_SCENARIOS.values())

    tag_set: set[str] = set()
    for sc in declarative:
        tag_set.update(t.lower() for t in sc.tags)
    for pr in protocols:
        tag_set.update(t.lower() for t in pr.tags)

    return declarative, protocols, sorted(tag_set)


def _clean_items(values: list[str] | None) -> list[str]:
    if not values:
        return []
    return [v.strip() for v in values if v and v.strip()]


def build_run_command(
    *,
    env: str,
    python_executable: str = sys.executable,
    allow_prod: bool = False,
    base_url: str | None = None,
    fixtures_dir: Path | None = None,
    tags: list[str] | None = None,
    exclude_tags: list[str] | None = None,
    scenario_ids: list[str] | None = None,
    concurrency: int = 2,
    strict_fixtures: bool = False,
    verbose: bool = False,
    report_name: str | None = None,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> list[str]:
    """Build a safe argv list for `python -m qa run ...` (never `shell=True`)."""
    cleaned_env = env.strip()
    if not cleaned_env:
        raise ValueError("Environment name cannot be empty.")
    if concurrency < 1:
        raise ValueError("Concurrency must be >= 1.")

    cmd: list[str] = [python_executable, "-m", "qa", "run", "--env", cleaned_env]

    if allow_prod:
        cmd.append("--allow-prod")
    if base_url and base_url.strip():
        cmd.extend(["--base-url", base_url.strip()])
    if fixtures_dir is not None:
        cmd.extend(["--fixtures-dir", str(fixtures_dir)])

    cleaned_tags = _clean_items(tags)
    if cleaned_tags:
        cmd.extend(["--tags", ",".join(cleaned_tags)])

    cleaned_exclude = _clean_items(exclude_tags)
    if cleaned_exclude:
        cmd.extend(["--exclude-tags", ",".join(cleaned_exclude)])

    cleaned_ids = _clean_items(scenario_ids)
    if cleaned_ids:
        cmd.extend(["--id", ",".join(cleaned_ids)])

    cmd.extend(["-c", str(concurrency)])

    if strict_fixtures:
        cmd.append("--strict-fixtures")
    if verbose:
        cmd.append("-v")

    if report_name and report_name.strip():
        report_path = resolve_report_path(report_name, reports_dir=reports_dir)
        cmd.extend(["--report", str(report_path)])

    return cmd


def build_load_command(
    *,
    env: str,
    requests: int = 10,
    concurrency: int = 5,
    workflow_id: str = "document-classification-extraction-v2",
    files: list[str] | None = None,
    override_json: str | None = None,
    use_idempotency_key: bool = True,
    poll_interval: float = 2.0,
    max_timeout: float | None = None,
    python_executable: str = sys.executable,
    allow_prod: bool = False,
    base_url: str | None = None,
    fixtures_dir: Path | None = None,
    report_name: str | None = None,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> list[str]:
    """Build a safe argv list for `python -m qa load ...` (never `shell=True`)."""
    cleaned_env = env.strip()
    if not cleaned_env:
        raise ValueError("Environment name cannot be empty.")
    if requests < 1:
        raise ValueError("Number of requests must be >= 1.")
    if concurrency < 1:
        raise ValueError("Concurrency must be >= 1.")
    if poll_interval <= 0:
        raise ValueError("Poll interval must be > 0.")
    if max_timeout is not None and max_timeout <= 0:
        raise ValueError("Max timeout must be > 0.")
    cleaned_workflow = workflow_id.strip()
    if not cleaned_workflow:
        raise ValueError("Workflow ID cannot be empty.")

    cmd: list[str] = [python_executable, "-m", "qa", "load", "--env", cleaned_env]

    if allow_prod:
        cmd.append("--allow-prod")
    if base_url and base_url.strip():
        cmd.extend(["--base-url", base_url.strip()])
    if fixtures_dir is not None:
        cmd.extend(["--fixtures-dir", str(fixtures_dir)])

    cmd.extend(["-n", str(requests), "-c", str(concurrency)])
    cmd.extend(["--workflow-id", cleaned_workflow])

    cleaned_files = _clean_items(files)
    if cleaned_files:
        cmd.extend(["--files", ",".join(cleaned_files)])

    if override_json and override_json.strip():
        try:
            parsed = json.loads(override_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid --override JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("--override must be a JSON object.")
        cmd.extend(["--override", json.dumps(parsed, separators=(",", ":"))])

    cmd.append(
        "--use-idempotency-key" if use_idempotency_key else "--no-use-idempotency-key"
    )
    cmd.extend(["--poll-interval", str(poll_interval)])

    if max_timeout is not None:
        cmd.extend(["--max-timeout", str(max_timeout)])

    if report_name and report_name.strip():
        report_path = resolve_report_path(report_name, reports_dir=reports_dir)
        cmd.extend(["--report", str(report_path)])

    return cmd


def compute_metric_delta(
    metric: str,
    baseline: float,
    target: float,
    *,
    unit: str = "",
    higher_is_better: bool = False,
) -> MetricDelta:
    """Compute absolute and percentage delta from baseline to target."""
    delta = round(target - baseline, 3)
    delta_pct: float | None = None
    if baseline != 0:
        delta_pct = round(((target - baseline) / baseline) * 100.0, 1)
    return MetricDelta(
        metric=metric,
        baseline=round(baseline, 3),
        target=round(target, 3),
        delta=delta,
        delta_pct=delta_pct,
        unit=unit,
        higher_is_better=higher_is_better,
    )


def _compare_latency_stats(
    stage: Literal["submit", "process", "e2e"],
    baseline: LatencyStats,
    target: LatencyStats,
) -> LatencyComparison:
    return LatencyComparison(
        stage=stage,
        avg=compute_metric_delta(
            f"{stage}.avg_ms", baseline.avg_ms, target.avg_ms, unit="ms"
        ),
        p50=compute_metric_delta(
            f"{stage}.p50_ms", baseline.p50_ms, target.p50_ms, unit="ms"
        ),
        p95=compute_metric_delta(
            f"{stage}.p95_ms", baseline.p95_ms, target.p95_ms, unit="ms"
        ),
        p99=compute_metric_delta(
            f"{stage}.p99_ms", baseline.p99_ms, target.p99_ms, unit="ms"
        ),
        max=compute_metric_delta(
            f"{stage}.max_ms", baseline.max_ms, target.max_ms, unit="ms"
        ),
    )


def compare_load_reports(
    baseline: LoadReport,
    target: LoadReport,
    *,
    baseline_file: str = "",
    target_file: str = "",
) -> LoadComparisonReport:
    """Compute a structured delta comparison between two `LoadReport` runs."""
    return LoadComparisonReport(
        baseline_env=baseline.env,
        target_env=target.env,
        baseline_file=baseline_file,
        target_file=target_file,
        baseline_workflow_id=baseline.workflow_id,
        target_workflow_id=target.workflow_id,
        baseline_total_requests=baseline.total_requests,
        target_total_requests=target.total_requests,
        baseline_concurrency=baseline.concurrency,
        target_concurrency=target.concurrency,
        duration_s=compute_metric_delta(
            "duration_s", baseline.duration_s, target.duration_s, unit="s"
        ),
        success_rate_pct=compute_metric_delta(
            "success_rate_pct",
            baseline.assertions.success_rate_pct,
            target.assertions.success_rate_pct,
            unit="%",
            higher_is_better=True,
        ),
        rate_limit_429_total=compute_metric_delta(
            "rate_limit_429_total",
            float(baseline.rate_limit_429_total),
            float(target.rate_limit_429_total),
        ),
        backpressure_503_total=compute_metric_delta(
            "backpressure_503_total",
            float(baseline.backpressure_503_total),
            float(target.backpressure_503_total),
        ),
        http_500_total=compute_metric_delta(
            "http_500_total",
            float(baseline.http_500_total),
            float(target.http_500_total),
        ),
        submit_latency=_compare_latency_stats(
            "submit", baseline.submit_latency, target.submit_latency
        ),
        process_latency=_compare_latency_stats(
            "process", baseline.process_latency, target.process_latency
        ),
        e2e_latency=_compare_latency_stats(
            "e2e", baseline.e2e_latency, target.e2e_latency
        ),
    )
