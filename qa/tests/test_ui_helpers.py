"""Unit tests for qa.ui.helpers (report discovery, CLI builders, load comparison, fixtures)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from qa.models import (
    LatencyStats,
    LoadAssertions,
    LoadReport,
    RunReport,
    RunSummary,
    ScenarioResult,
)
from qa.reporter import save_json_report
from qa.ui.helpers import (
    ReportPathTraversalError,
    build_load_command,
    build_run_command,
    compare_load_reports,
    detect_report_kind,
    discover_local_fixtures,
    discover_reports,
    discover_synthetic_fixtures,
    load_any_report,
    resolve_report_path,
)


def _sample_run_report(env: str = "staging") -> RunReport:
    return RunReport(
        env=env,
        profile="develop",
        base_url="https://api.staging.example.test",
        duration_s=12.5,
        summary=RunSummary(total=2, passed=2, failed=0, skipped=0, errors=0),
        results=[
            ScenarioResult(
                id="smoke-health",
                status="PASS",
                duration_ms=42.0,
                tags=["smoke"],
            ),
            ScenarioResult(
                id="proto-idempotency",
                kind="protocol",
                status="PASS",
                duration_ms=310.0,
                tags=["idempotency"],
            ),
        ],
    )


def _sample_load_report(
    *,
    env: str = "staging",
    duration_s: float = 100.0,
    success_rate_pct: float = 100.0,
    e2e_p50: float = 4000.0,
    e2e_p95: float = 8000.0,
    e2e_p99: float = 10000.0,
    submit_p95: float = 200.0,
    process_p95: float = 6000.0,
    rate_limit_429: int = 2,
    backpressure_503: int = 1,
    http_500: int = 0,
) -> LoadReport:
    return LoadReport(
        env=env,
        profile="develop",
        base_url=f"https://{env}.example.test",
        workflow_id="document-classification-extraction-v2",
        duration_s=duration_s,
        total_requests=20,
        concurrency=5,
        use_idempotency_key=True,
        accepted_count=20,
        success_count=20,
        rate_limit_429_total=rate_limit_429,
        backpressure_503_total=backpressure_503,
        http_500_total=http_500,
        submit_latency=LatencyStats(
            count=20,
            min_ms=50.0,
            avg_ms=100.0,
            p50_ms=90.0,
            p95_ms=submit_p95,
            p99_ms=submit_p95 + 50.0,
            max_ms=submit_p95 + 100.0,
        ),
        process_latency=LatencyStats(
            count=20,
            min_ms=1000.0,
            avg_ms=3500.0,
            p50_ms=3200.0,
            p95_ms=process_p95,
            p99_ms=process_p95 + 1000.0,
            max_ms=process_p95 + 1500.0,
        ),
        e2e_latency=LatencyStats(
            count=20,
            min_ms=1200.0,
            avg_ms=4200.0,
            p50_ms=e2e_p50,
            p95_ms=e2e_p95,
            p99_ms=e2e_p99,
            max_ms=e2e_p99 + 500.0,
        ),
        assertions=LoadAssertions(
            zero_drop=True,
            zero_idempotency_duplicates=True,
            zero_http_500=(http_500 == 0),
            http_500_count=http_500,
            success_rate_pct=success_rate_pct,
            all_passed=(http_500 == 0),
        ),
        records=[],
    )


def test_resolve_report_path_confinement_and_auto_suffix(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()

    resolved = resolve_report_path("staging_run", reports_dir=reports_dir)
    assert resolved == (reports_dir / "staging_run.json").resolve()

    resolved_explicit = resolve_report_path(
        "nested/campaign.json", reports_dir=reports_dir
    )
    assert resolved_explicit == (reports_dir / "nested" / "campaign.json").resolve()


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "   ",
        "../escape.json",
        "sub/../../escape.json",
        "/tmp/escape.json",
        "~/escape.json",
        r"..\escape.json",
        "bad\x00name.json",
        ".hidden.json",
    ],
)
def test_resolve_report_path_rejects_traversal_and_invalid_names(
    tmp_path: Path, bad_name: str
) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()

    with pytest.raises(ReportPathTraversalError):
        resolve_report_path(bad_name, reports_dir=reports_dir)


def test_resolve_report_path_rejects_symlink_escape(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = reports_dir / "escape.json"
    link.symlink_to(outside)

    with pytest.raises(ReportPathTraversalError):
        resolve_report_path("escape.json", reports_dir=reports_dir)


def test_discover_reports_detects_run_and_load_and_ignores_noise(
    tmp_path: Path,
) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()

    run_path = save_json_report(_sample_run_report("sandbox"), reports_dir / "run.json")
    load_path = save_json_report(
        _sample_load_report(env="staging-scw"), reports_dir / "load.json"
    )
    # Set explicit mtimes so ordering is deterministic (load.json newer than run.json)
    os.utime(run_path, (1_700_000_000, 1_700_000_000))
    os.utime(load_path, (1_700_000_100, 1_700_000_100))

    # Noise files that must be safely ignored
    (reports_dir / "api.log").write_text("logs", encoding="utf-8")
    (reports_dir / "broken.json").write_text("{not-json", encoding="utf-8")
    (reports_dir / "other.json").write_text(
        json.dumps({"hello": "world"}), encoding="utf-8"
    )
    (reports_dir / ".hidden.json").write_text(
        _sample_run_report().model_dump_json(), encoding="utf-8"
    )

    discovered = discover_reports(reports_dir)
    assert [r.name for r in discovered] == ["load.json", "run.json"]
    assert discovered[0].kind == "load"
    assert discovered[0].env == "staging-scw"
    assert discovered[1].kind == "run"
    assert discovered[1].env == "sandbox"

    kind_run, model_run = load_any_report(run_path)
    assert kind_run == "run"
    assert isinstance(model_run, RunReport)

    kind_load, model_load = load_any_report(load_path)
    assert kind_load == "load"
    assert isinstance(model_load, LoadReport)

    assert detect_report_kind({"unrelated": True}) is None
    with pytest.raises(ValueError, match="Unrecognized QA report schema"):
        load_any_report(reports_dir / "other.json")


def test_build_run_command_valid_and_rejects_traversal(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    fixtures_dir = tmp_path / "data"

    cmd = build_run_command(
        env="staging",
        python_executable="/usr/bin/python3",
        allow_prod=False,
        fixtures_dir=fixtures_dir,
        tags=["baseline", "security"],
        exclude_tags=["webhook"],
        scenario_ids=["smoke-health"],
        concurrency=4,
        strict_fixtures=True,
        verbose=True,
        report_name="staging_run.json",
        reports_dir=reports_dir,
    )

    assert cmd == [
        "/usr/bin/python3",
        "-m",
        "qa",
        "run",
        "--env",
        "staging",
        "--fixtures-dir",
        str(fixtures_dir),
        "--tags",
        "baseline,security",
        "--exclude-tags",
        "webhook",
        "--id",
        "smoke-health",
        "-c",
        "4",
        "--strict-fixtures",
        "-v",
        "--report",
        str((reports_dir / "staging_run.json").resolve()),
    ]

    with pytest.raises(ReportPathTraversalError):
        build_run_command(
            env="staging",
            report_name="../evil.json",
            reports_dir=reports_dir,
        )

    with pytest.raises(ValueError, match="Concurrency"):
        build_run_command(env="staging", concurrency=0)


def test_build_load_command_valid_and_validations(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()

    cmd = build_load_command(
        env="staging-scw",
        requests=25,
        concurrency=8,
        workflow_id="document-classification-extraction-v2",
        files=["avis_imposition/avis.pdf", "synthetic:minimal_pdf"],
        override_json='{"foo": "bar"}',
        use_idempotency_key=False,
        poll_interval=1.5,
        max_timeout=240.0,
        python_executable="/usr/bin/python3",
        report_name="scw_load",
        reports_dir=reports_dir,
    )

    assert cmd == [
        "/usr/bin/python3",
        "-m",
        "qa",
        "load",
        "--env",
        "staging-scw",
        "-n",
        "25",
        "-c",
        "8",
        "--workflow-id",
        "document-classification-extraction-v2",
        "--files",
        "avis_imposition/avis.pdf,synthetic:minimal_pdf",
        "--override",
        '{"foo":"bar"}',
        "--no-use-idempotency-key",
        "--poll-interval",
        "1.5",
        "--max-timeout",
        "240.0",
        "--report",
        str((reports_dir / "scw_load.json").resolve()),
    ]

    with pytest.raises(ReportPathTraversalError):
        build_load_command(
            env="staging-scw",
            report_name="/etc/passwd",
            reports_dir=reports_dir,
        )

    with pytest.raises(ValueError, match="Invalid --override JSON"):
        build_load_command(env="staging-scw", override_json="{bad")

    with pytest.raises(ValueError, match="JSON object"):
        build_load_command(env="staging-scw", override_json="[1, 2, 3]")


def test_compare_load_reports_computes_deltas_and_handles_zero_baseline() -> None:
    baseline = _sample_load_report(
        env="staging",
        duration_s=100.0,
        success_rate_pct=95.0,
        e2e_p50=4000.0,
        e2e_p95=8000.0,
        e2e_p99=10000.0,
        submit_p95=200.0,
        process_p95=6000.0,
        rate_limit_429=4,
        backpressure_503=2,
        http_500=0,
    )
    target = _sample_load_report(
        env="staging-scw",
        duration_s=80.0,
        success_rate_pct=100.0,
        e2e_p50=3000.0,
        e2e_p95=6000.0,
        e2e_p99=9000.0,
        submit_p95=150.0,
        process_p95=4500.0,
        rate_limit_429=1,
        backpressure_503=0,
        http_500=1,
    )

    cmp = compare_load_reports(
        baseline,
        target,
        baseline_file="staging.json",
        target_file="staging_scw.json",
    )

    assert cmp.baseline_env == "staging"
    assert cmp.target_env == "staging-scw"
    assert cmp.duration_s.delta == -20.0
    assert cmp.duration_s.delta_pct == -20.0
    assert cmp.success_rate_pct.delta == 5.0
    assert cmp.e2e_latency.p95.delta == -2000.0
    assert cmp.e2e_latency.p95.delta_pct == -25.0
    assert cmp.submit_latency.p95.delta == -50.0
    assert cmp.process_latency.p95.delta == -1500.0
    assert cmp.rate_limit_429_total.delta == -3.0
    assert cmp.backpressure_503_total.delta == -2.0
    # Baseline http_500 was 0 -> delta is +1.0, delta_pct is None (no ZeroDivisionError)
    assert cmp.http_500_total.delta == 1.0
    assert cmp.http_500_total.delta_pct is None


def test_discover_local_and_synthetic_fixtures(tmp_path: Path) -> None:
    fixtures_dir = tmp_path / "data"
    (fixtures_dir / "avis_imposition").mkdir(parents=True)
    (fixtures_dir / "visale").mkdir(parents=True)
    (fixtures_dir / "scenarios").mkdir(parents=True)
    (fixtures_dir / ".hidden_dir").mkdir(parents=True)

    (fixtures_dir / "avis_imposition" / "avis_2024.pdf").write_bytes(b"%PDF")
    (fixtures_dir / "visale" / "visa.png").write_bytes(b"\x89PNG")
    (fixtures_dir / "scenarios" / "real.yaml").write_text(
        "scenarios: []", encoding="utf-8"
    )
    (fixtures_dir / ".gitkeep").write_text("", encoding="utf-8")
    (fixtures_dir / ".hidden_dir" / "secret.pdf").write_bytes(b"%PDF")
    (fixtures_dir / "README.md").write_text("# readme", encoding="utf-8")

    # Symlink escaping fixtures_dir must be excluded
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF")
    (fixtures_dir / "escape.pdf").symlink_to(outside)

    local_files = discover_local_fixtures(fixtures_dir)
    assert local_files == ["avis_imposition/avis_2024.pdf", "visale/visa.png"]

    synthetic_files = discover_synthetic_fixtures()
    assert "synthetic:minimal_pdf" in synthetic_files
    assert all(item.startswith("synthetic:") for item in synthetic_files)
