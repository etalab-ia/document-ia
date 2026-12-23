"""Local developer Streamlit interface for the Document IA QA toolkit.

Launch from the repository root with:
    uv run streamlit run qa/ui/app.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Ensure repository root is importable when launched via `streamlit run qa/ui/app.py`
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import streamlit as st

from qa.config import (
    DEFAULT_FIXTURES_DIR,
    ConfigError,
    ProdGuardError,
    ResolvedEnvConfig,
    load_env_config,
    load_environments_catalog,
)
from qa.models import LoadReport, RunReport
from qa.reporter import compare_reports, load_run_report
from qa.ui.helpers import (
    DEFAULT_REPORTS_DIR,
    DiscoveredReport,
    LatencyComparison,
    LoadComparisonReport,
    MetricDelta,
    ReportPathTraversalError,
    build_load_command,
    build_run_command,
    compare_load_reports,
    discover_all_scenarios,
    discover_local_fixtures,
    discover_reports,
    discover_synthetic_fixtures,
    load_any_report,
    load_load_report,
    resolve_report_path,
)

st.set_page_config(
    page_title="Document IA — QA Toolkit",
    page_icon=":material/biotech:",
    layout="wide",
)


def _timestamp_slug() -> str:
    return datetime.now(UTC).strftime("%Y%m%d_%H%M%S")


def _format_delta(metric: MetricDelta, *, precision: int = 1) -> str:
    sign = "+" if metric.delta > 0 else ""
    val = f"{sign}{metric.delta:.{precision}f}{metric.unit}"
    if metric.delta_pct is not None:
        pct_sign = "+" if metric.delta_pct > 0 else ""
        return f"{val} ({pct_sign}{metric.delta_pct:.1f}%)"
    return val


def _run_subprocess_streaming(cmd: list[str]) -> tuple[int, str]:
    """Execute a CLI command (list[str], never shell=True) and stream logs live."""
    log_placeholder = st.empty()
    log_placeholder.code("Démarrage en cours...", language="text")
    lines: list[str] = []

    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "NO_COLOR": "1",
    }

    process = subprocess.Popen(
        cmd,
        cwd=_REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
    )

    assert process.stdout is not None
    for raw_line in process.stdout:
        lines.append(raw_line.rstrip("\n"))
        # Show rolling tail during execution to keep UI responsive
        tail = "\n".join(lines[-200:])
        log_placeholder.code(tail, language="text")

    returncode = process.wait()
    full_output = "\n".join(lines)
    log_placeholder.code(full_output or "(aucune sortie)", language="text")
    return returncode, full_output


def _render_run_report(report: RunReport) -> None:
    """Render KPIs, results table, and assertion details for a RunReport."""
    s = report.summary
    with st.container(border=True):
        st.caption(
            f"Env: **{report.env}** (`{report.profile}`) · URL: `{report.base_url}` · "
            f"Début: `{report.started_at}` · Durée: **{report.duration_s:.2f}s**"
        )
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Total", s.total)
        c2.metric("Passed", s.passed)
        c3.metric("Failed", s.failed)
        c4.metric("Skipped", s.skipped)
        c5.metric("Errors", s.errors)

    rows: list[dict[str, Any]] = []
    for res in report.results:
        failed_assertions = sum(1 for a in res.assertions if not a.passed)
        rows.append(
            {
                "ID": res.id,
                "Type": res.kind,
                "Status": res.status,
                "Durée (ms)": round(res.duration_ms, 1),
                "Tags": ", ".join(res.tags),
                "Assertions KO": failed_assertions,
                "Message": res.message,
            }
        )

    st.dataframe(rows, width="stretch", hide_index=True)

    failed_or_errored = [r for r in report.results if r.status in ("FAIL", "ERROR")]
    if failed_or_errored:
        with st.expander(
            f"Détails des échecs / erreurs ({len(failed_or_errored)})",
            expanded=True,
        ):
            for res in failed_or_errored:
                st.markdown(
                    f"**`{res.id}`** — `{res.status}` ({res.duration_ms:.0f} ms)"
                )
                if res.message:
                    st.error(res.message)
                for assertion in res.assertions:
                    if not assertion.passed:
                        st.markdown(
                            f"- :material/cancel: `{assertion.path}`: "
                            f"{assertion.message or f'expected={assertion.expected!r}, actual={assertion.actual!r}'}"
                        )


def _render_load_report(report: LoadReport) -> None:
    """Render KPIs, latency percentiles, per-request chart, and records for a LoadReport."""
    a = report.assertions
    verdict_badge = ":green[PASS]" if a.all_passed else ":red[FAIL]"

    with st.container(border=True):
        st.markdown(
            f"### Verdict : {verdict_badge} — `{report.env}` · `{report.workflow_id}`"
        )
        st.caption(
            f"URL: `{report.base_url}` · Requêtes: **{report.total_requests}** · "
            f"Concurrence: **{report.concurrency}** · Idempotency: `{report.use_idempotency_key}` · "
            f"Durée totale: **{report.duration_s:.2f}s**"
        )

        k1, k2, k3, k4, k5, k6 = st.columns(6)
        k1.metric("Succès", f"{report.success_count}/{report.total_requests}")
        k2.metric("Taux succès", f"{a.success_rate_pct:.1f}%")
        k3.metric(
            "Zero-drop", "OK" if a.zero_drop else f"KO ({len(a.dropped_execution_ids)})"
        )
        k4.metric("HTTP 429", report.rate_limit_429_total)
        k5.metric("HTTP 503", report.backpressure_503_total)
        k6.metric("HTTP 500", report.http_500_total)

        st.divider()
        l1, l2, l3 = st.columns(3)
        l1.metric(
            "E2E p50",
            f"{report.e2e_latency.p50_ms:.0f} ms",
            help=f"avg={report.e2e_latency.avg_ms:.0f}ms, max={report.e2e_latency.max_ms:.0f}ms",
        )
        l2.metric(
            "E2E p95",
            f"{report.e2e_latency.p95_ms:.0f} ms",
            help=f"Submit p95={report.submit_latency.p95_ms:.0f}ms | Process p95={report.process_latency.p95_ms:.0f}ms",
        )
        l3.metric(
            "E2E p99",
            f"{report.e2e_latency.p99_ms:.0f} ms",
            help=f"Submit p99={report.submit_latency.p99_ms:.0f}ms | Process p99={report.process_latency.p99_ms:.0f}ms",
        )

    latency_rows = [
        {
            "Étape": label,
            "Samples": stats.count,
            "min (ms)": round(stats.min_ms, 1),
            "avg (ms)": round(stats.avg_ms, 1),
            "p50 (ms)": round(stats.p50_ms, 1),
            "p95 (ms)": round(stats.p95_ms, 1),
            "p99 (ms)": round(stats.p99_ms, 1),
            "max (ms)": round(stats.max_ms, 1),
        }
        for label, stats in (
            ("Submit", report.submit_latency),
            ("Process", report.process_latency),
            ("End-to-End", report.e2e_latency),
        )
    ]
    st.subheader("Distribution des latences")
    st.dataframe(latency_rows, width="stretch", hide_index=True)

    if report.records:
        st.subheader("Latences par requête (ms)")
        chart_data = [
            {
                "request_index": rec.request_index,
                "submit_ms": round(rec.submit_ms, 1),
                "process_ms": round(rec.process_ms, 1),
                "total_ms": round(rec.total_ms, 1),
            }
            for rec in sorted(report.records, key=lambda r: r.request_index)
        ]
        st.line_chart(
            chart_data,
            x="request_index",
            y=["submit_ms", "process_ms", "total_ms"],
            width="stretch",
        )

        st.subheader("Détail des requêtes")
        record_rows = [
            {
                "#": rec.request_index,
                "Fixture": rec.fixture_name,
                "Statut final": rec.final_status,
                "HTTP": rec.http_status,
                "Tentatives": rec.attempts,
                "Submit (ms)": round(rec.submit_ms, 1),
                "Process (ms)": round(rec.process_ms, 1),
                "Total (ms)": round(rec.total_ms, 1),
                "429": rec.rate_limit_429_count,
                "503": rec.backpressure_503_count,
                "Replays": rec.idempotent_replay_count,
                "Erreur": rec.error_detail or "",
            }
            for rec in report.records
        ]
        st.dataframe(record_rows, width="stretch", hide_index=True)


def _render_load_comparison(comparison: LoadComparisonReport) -> None:
    """Render side-by-side KPIs, latency deltas, and chart for 2 LoadReports."""
    with st.container(border=True):
        st.markdown(
            f"### Comparaison Charge : `{comparison.baseline_env}` (baseline) "
            f"→ `{comparison.target_env}` (cible)"
        )
        st.caption(
            f"Baseline: `{comparison.baseline_file}` ({comparison.baseline_total_requests} req, c={comparison.baseline_concurrency}) · "
            f"Cible: `{comparison.target_file}` ({comparison.target_total_requests} req, c={comparison.target_concurrency})"
        )

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric(
            "Durée totale",
            f"{comparison.duration_s.target:.2f}s",
            delta=_format_delta(comparison.duration_s, precision=2),
            delta_color="inverse",
        )
        m2.metric(
            "Taux succès",
            f"{comparison.success_rate_pct.target:.1f}%",
            delta=_format_delta(comparison.success_rate_pct, precision=1),
            delta_color="normal",
        )
        m3.metric(
            "HTTP 429",
            int(comparison.rate_limit_429_total.target),
            delta=_format_delta(comparison.rate_limit_429_total, precision=0),
            delta_color="inverse",
        )
        m4.metric(
            "HTTP 503",
            int(comparison.backpressure_503_total.target),
            delta=_format_delta(comparison.backpressure_503_total, precision=0),
            delta_color="inverse",
        )
        m5.metric(
            "HTTP 500",
            int(comparison.http_500_total.target),
            delta=_format_delta(comparison.http_500_total, precision=0),
            delta_color="inverse",
        )

    def _stage_rows(comp: LatencyComparison) -> list[dict[str, Any]]:
        return [
            {
                "Étape": comp.stage,
                "Percentile": pct_name,
                "Baseline (ms)": round(delta.baseline, 1),
                "Cible (ms)": round(delta.target, 1),
                "Delta (ms)": round(delta.delta, 1),
                "Delta (%)": (
                    f"{delta.delta_pct:+.1f}%" if delta.delta_pct is not None else "n/a"
                ),
            }
            for pct_name, delta in (
                ("avg", comp.avg),
                ("p50", comp.p50),
                ("p95", comp.p95),
                ("p99", comp.p99),
                ("max", comp.max),
            )
        ]

    all_rows = [
        *_stage_rows(comparison.submit_latency),
        *_stage_rows(comparison.process_latency),
        *_stage_rows(comparison.e2e_latency),
    ]
    st.subheader("Deltas de latence (ms & %)")
    st.dataframe(all_rows, width="stretch", hide_index=True)

    st.subheader("Graphique comparatif des percentiles E2E (ms)")
    chart_rows = [
        {
            "Metric": label,
            f"Baseline ({comparison.baseline_env})": round(delta.baseline, 1),
            f"Cible ({comparison.target_env})": round(delta.target, 1),
        }
        for label, delta in (
            ("E2E avg", comparison.e2e_latency.avg),
            ("E2E p50", comparison.e2e_latency.p50),
            ("E2E p95", comparison.e2e_latency.p95),
            ("E2E p99", comparison.e2e_latency.p99),
            ("Process p95", comparison.process_latency.p95),
            ("Submit p95", comparison.submit_latency.p95),
        )
    ]
    base_col = f"Baseline ({comparison.baseline_env})"
    target_col = f"Cible ({comparison.target_env})"
    st.bar_chart(
        chart_rows,
        x="Metric",
        y=[base_col, target_col],
        width="stretch",
    )


def _render_sidebar() -> tuple[str, bool, Path, ResolvedEnvConfig | None]:
    """Render environment selector, prod guard, fixtures_dir, and masked summary."""
    with st.sidebar:
        st.title(":material/biotech: Document IA QA")
        st.caption("Outil développeur local (non hébergé)")

        catalog = load_environments_catalog()
        env_names = list(catalog.environments.keys())
        default_idx = env_names.index("staging") if "staging" in env_names else 0
        selected_env = st.selectbox(
            "Environnement cible",
            options=env_names,
            index=default_idx,
            key="sidebar_env",
        )

        env_def = catalog.environments[selected_env]
        allow_prod = False
        if env_def.requires_explicit_allow:
            st.warning(
                "Environnement protégé (`prod`). Les tests de charge et chaos restent strictement bloqués.",
                icon=":material/warning:",
            )
            allow_prod = st.checkbox(
                "Autoriser la cible prod (`--allow-prod`)",
                value=False,
                key="sidebar_allow_prod",
            )

        fixtures_dir_raw = st.text_input(
            "Dossier fixtures (`--fixtures-dir`)",
            value=str(DEFAULT_FIXTURES_DIR),
            key="sidebar_fixtures_dir",
        )
        fixtures_dir = Path(fixtures_dir_raw.strip() or str(DEFAULT_FIXTURES_DIR))

        env_config: ResolvedEnvConfig | None = None
        try:
            env_config = load_env_config(
                selected_env,
                allow_prod=allow_prod,
                fixtures_dir_override=fixtures_dir,
            )
        except (ProdGuardError, ConfigError) as exc:
            st.error(str(exc), icon=":material/shield:")

        if env_config is not None:
            summary = env_config.masked_summary()
            with st.container(border=True):
                st.markdown("**Résumé configuration (masqué)**")
                st.markdown(f"- **Env** : `{summary['env']}` (`{summary['profile']}`)")
                st.markdown(f"- **URL** : `{summary['base_url']}`")
                st.markdown(f"- **API Key** : `{summary['api_key']}`")
                st.markdown(f"- **Admin Key** : `{summary['admin_api_key']}`")
                st.markdown(
                    f"- **Charge / Chaos** : "
                    f"{'Oui' if summary['allow_load'] else 'Non'} / "
                    f"{'Oui' if summary['allow_chaos'] else 'Non'}"
                )

    return selected_env, allow_prod, fixtures_dir, env_config


def _render_tab_scenarios(
    selected_env: str,
    allow_prod: bool,
    fixtures_dir: Path,
    env_config: ResolvedEnvConfig | None,
) -> None:
    """Tab 1: Discover, filter, and execute `qa run` scenarios."""
    st.header(":material/checklist: Scénarios (`qa run`)")

    try:
        declarative, protocols, all_tags = discover_all_scenarios(fixtures_dir)
    except Exception as exc:  # noqa: BLE001
        st.error(f"Impossible de charger les scénarios : {exc}")
        return

    all_ids = [sc.id for sc in declarative] + [pr.id for pr in protocols]

    with st.expander(
        f"Catalogue découvert : {len(declarative)} scénarios YAML + {len(protocols)} protocoles",
        expanded=False,
    ):
        catalog_rows = [
            {
                "ID": sc.id,
                "Type": "YAML",
                "Profil min": sc.min_profile,
                "Tags": ", ".join(sc.tags),
                "Description": sc.description,
            }
            for sc in declarative
        ] + [
            {
                "ID": pr.id,
                "Type": "Protocole",
                "Profil min": pr.min_profile,
                "Tags": ", ".join(pr.tags),
                "Description": pr.description,
            }
            for pr in protocols
        ]
        st.dataframe(catalog_rows, width="stretch", hide_index=True)

    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        selected_tags = st.multiselect(
            "Filtrer par tags (`--tags`)",
            options=all_tags,
            default=[],
            help="Vide = tags par défaut du profil (baseline ou develop).",
        )
    with col_f2:
        excluded_tags = st.multiselect(
            "Exclure des tags (`--exclude-tags`)",
            options=all_tags,
            default=[],
        )
    with col_f3:
        selected_ids = st.multiselect(
            "IDs exacts (`--id`)",
            options=all_ids,
            default=[],
            help="Sélectionne des scénarios ou protocoles précis.",
        )

    col_p1, col_p2, col_p3, col_p4 = st.columns([1, 1, 1, 2])
    with col_p1:
        concurrency = int(
            st.number_input("Concurrence (`-c`)", min_value=1, max_value=32, value=2)
        )
    with col_p2:
        strict_fixtures = st.checkbox("`--strict-fixtures`", value=False)
    with col_p3:
        verbose = st.checkbox("Verbose (`-v`)", value=False)
    with col_p4:
        default_run_report = f"{selected_env}_run_{_timestamp_slug()}.json"
        if "run_report_name" not in st.session_state:
            st.session_state["run_report_name"] = default_run_report
        report_name = st.text_input(
            "Nom du rapport (dans `qa/reports/`)",
            key="run_report_name",
        )

    cmd: list[str] | None = None
    cmd_error: str | None = None
    try:
        cmd = build_run_command(
            env=selected_env,
            allow_prod=allow_prod,
            fixtures_dir=fixtures_dir,
            tags=selected_tags,
            exclude_tags=excluded_tags,
            scenario_ids=selected_ids,
            concurrency=concurrency,
            strict_fixtures=strict_fixtures,
            verbose=verbose,
            report_name=report_name,
            reports_dir=DEFAULT_REPORTS_DIR,
        )
    except (ReportPathTraversalError, ValueError) as exc:
        cmd_error = str(exc)

    if cmd_error:
        st.error(cmd_error, icon=":material/error:")
    elif cmd is not None:
        st.code(" ".join(cmd), language="bash")

    can_run = env_config is not None and cmd is not None
    if st.button(
        "Lancer la campagne `qa run`",
        icon=":material/play_arrow:",
        type="primary",
        disabled=not can_run,
        width="stretch",
    ):
        assert cmd is not None
        st.subheader("Logs en temps réel")
        rc, _output = _run_subprocess_streaming(cmd)
        if rc == 0:
            st.success("Campagne terminée avec succès (exit code 0).")
        else:
            st.warning(f"Campagne terminée avec le code de sortie {rc}.")

        if report_name.strip():
            resolved = resolve_report_path(report_name, reports_dir=DEFAULT_REPORTS_DIR)
            if resolved.is_file():
                st.session_state["last_run_report_path"] = str(resolved)

    last_path_str = st.session_state.get("last_run_report_path")
    if isinstance(last_path_str, str) and Path(last_path_str).is_file():
        st.divider()
        st.subheader(f"Dernier rapport : `{Path(last_path_str).name}`")
        _render_run_report(load_run_report(Path(last_path_str)))


def _render_tab_load(
    selected_env: str,
    allow_prod: bool,
    fixtures_dir: Path,
    env_config: ResolvedEnvConfig | None,
) -> None:
    """Tab 2: Configure and execute `qa load` tests."""
    st.header(":material/speed: Test de charge (`qa load`)")

    if env_config is not None and not env_config.allow_load:
        st.error(
            f"Le test de charge est strictement interdit sur l'environnement `{selected_env}` (`allow_load=false`).",
            icon=":material/block:",
        )

    local_files = discover_local_fixtures(fixtures_dir)
    synthetic_files = discover_synthetic_fixtures()
    all_file_options = [*local_files, *synthetic_files]

    if "load_selected_files" not in st.session_state:
        st.session_state["load_selected_files"] = (
            local_files if local_files else ["synthetic:minimal_pdf"]
        )

    with st.container(horizontal=True):
        if st.button(
            f"Tous les vrais docs ({len(local_files)})",
            icon=":material/folder_open:",
            disabled=not local_files,
        ):
            st.session_state["load_selected_files"] = list(local_files)
            st.rerun()
        if st.button(
            "Fixture synthétique (`minimal_pdf`)",
            icon=":material/description:",
        ):
            st.session_state["load_selected_files"] = ["synthetic:minimal_pdf"]
            st.rerun()

    # Keep only valid options in session state when fixtures_dir changes
    valid_current = [
        f for f in st.session_state["load_selected_files"] if f in all_file_options
    ]
    if valid_current != st.session_state["load_selected_files"]:
        st.session_state["load_selected_files"] = valid_current

    selected_files = st.multiselect(
        "Fichiers à injecter en round-robin (`--files`)",
        options=all_file_options,
        key="load_selected_files",
        help="Sélectionne des fichiers réels (`qa/data/...`) et/ou synthétiques (`synthetic:...`).",
    )

    c1, c2, c3 = st.columns(3)
    with c1:
        requests_count = int(
            st.number_input("Requêtes (`-n`)", min_value=1, max_value=5000, value=10)
        )
    with c2:
        concurrency = int(
            st.number_input("Concurrence (`-c`)", min_value=1, max_value=200, value=5)
        )
    with c3:
        workflow_id = st.text_input(
            "Workflow ID (`--workflow-id`)",
            value="document-classification-extraction-v2",
        )

    c4, c5, c6, c7 = st.columns([1, 1, 1, 2])
    with c4:
        use_idempotency = st.checkbox("`--use-idempotency-key`", value=True)
    with c5:
        poll_interval = float(
            st.number_input(
                "Poll interval (s)",
                min_value=0.2,
                max_value=60.0,
                value=2.0,
                step=0.5,
            )
        )
    with c6:
        max_timeout = float(
            st.number_input(
                "Max timeout (s)",
                min_value=10.0,
                max_value=1800.0,
                value=180.0,
                step=10.0,
            )
        )
    with c7:
        if "load_report_name" not in st.session_state:
            st.session_state["load_report_name"] = (
                f"{selected_env}_load_{_timestamp_slug()}.json"
            )
        report_name = st.text_input(
            "Nom du rapport (dans `qa/reports/`)",
            key="load_report_name",
        )

    override_json = st.text_area(
        "Override JSON optionnel (`--override`)",
        value="",
        height=80,
        placeholder='{"extraction_parameters": {...}}',
    )

    cmd: list[str] | None = None
    cmd_error: str | None = None
    try:
        cmd = build_load_command(
            env=selected_env,
            requests=requests_count,
            concurrency=concurrency,
            workflow_id=workflow_id,
            files=selected_files,
            override_json=override_json or None,
            use_idempotency_key=use_idempotency,
            poll_interval=poll_interval,
            max_timeout=max_timeout,
            allow_prod=allow_prod,
            fixtures_dir=fixtures_dir,
            report_name=report_name,
            reports_dir=DEFAULT_REPORTS_DIR,
        )
    except (ReportPathTraversalError, ValueError) as exc:
        cmd_error = str(exc)

    if cmd_error:
        st.error(cmd_error, icon=":material/error:")
    elif cmd is not None:
        st.code(" ".join(cmd), language="bash")

    can_run = (
        env_config is not None
        and env_config.allow_load
        and cmd is not None
        and len(selected_files) > 0
    )
    if not selected_files:
        st.info("Sélectionne au moins un fichier pour lancer le test de charge.")

    if st.button(
        "Lancer le test de charge `qa load`",
        icon=":material/rocket_launch:",
        type="primary",
        disabled=not can_run,
        width="stretch",
    ):
        assert cmd is not None
        st.subheader("Logs en temps réel")
        rc, _output = _run_subprocess_streaming(cmd)
        if rc == 0:
            st.success(
                "Test de charge réussi : tous les invariants sont verts (exit 0)."
            )
        else:
            st.warning(f"Test de charge terminé avec le code de sortie {rc}.")

        if report_name.strip():
            resolved = resolve_report_path(report_name, reports_dir=DEFAULT_REPORTS_DIR)
            if resolved.is_file():
                st.session_state["last_load_report_path"] = str(resolved)

    last_path_str = st.session_state.get("last_load_report_path")
    if isinstance(last_path_str, str) and Path(last_path_str).is_file():
        st.divider()
        st.subheader(f"Dernier rapport de charge : `{Path(last_path_str).name}`")
        _render_load_report(load_load_report(Path(last_path_str)))


def _format_report_option(rep: DiscoveredReport) -> str:
    badge = "[RUN]" if rep.kind == "run" else "[LOAD]"
    return f"{badge} {rep.name} — env={rep.env} · {rep.summary_label}"


def _render_tab_reports() -> None:
    """Tab 3: Inspect any report or compare 2 RunReports / 2 LoadReports."""
    st.header(":material/analytics: Rapports & Comparaison")

    with st.container(horizontal=True):
        if st.button("Rafraîchir `qa/reports/`", icon=":material/refresh:"):
            st.rerun()

    reports = discover_reports(DEFAULT_REPORTS_DIR)
    if not reports:
        st.info(
            "Aucun rapport JSON trouvé dans `qa/reports/`. "
            "Lance une campagne depuis les onglets Scénarios ou Test de charge."
        )
        return

    mode = st.segmented_control(
        "Mode",
        options=["Inspecter un rapport", "Comparer 2 rapports"],
        default="Inspecter un rapport",
    )

    if mode == "Inspecter un rapport":
        selected = st.selectbox(
            "Sélectionner un rapport",
            options=reports,
            format_func=_format_report_option,
            key="inspect_report_select",
        )
        kind, model = load_any_report(selected.path)
        if kind == "run":
            assert isinstance(model, RunReport)
            _render_run_report(model)
        else:
            assert isinstance(model, LoadReport)
            _render_load_report(model)
        return

    # Mode: Comparer 2 rapports
    cmp_kind = st.segmented_control(
        "Type de rapports à comparer",
        options=["LoadReport (charge / latences)", "RunReport (non-régression)"],
        default="LoadReport (charge / latences)",
    )

    if cmp_kind == "RunReport (non-régression)":
        run_reports = [r for r in reports if r.kind == "run"]
        if len(run_reports) < 2:
            st.info("Il faut au moins 2 `RunReport` dans `qa/reports/` pour comparer.")
            return
        c1, c2 = st.columns(2)
        with c1:
            base_sel = st.selectbox(
                "Baseline (ex. sandbox)",
                options=run_reports,
                index=min(1, len(run_reports) - 1),
                format_func=_format_report_option,
                key="cmp_run_base",
            )
        with c2:
            target_sel = st.selectbox(
                "Cible (ex. staging)",
                options=run_reports,
                index=0,
                format_func=_format_report_option,
                key="cmp_run_target",
            )

        baseline_rep = load_run_report(base_sel.path)
        target_rep = load_run_report(target_sel.path)
        diff = compare_reports(
            baseline_rep,
            target_rep,
            baseline_file=base_sel.name,
            target_file=target_sel.name,
        )

        with st.container(border=True):
            st.markdown(
                f"### Comparaison Scénarios : `{diff.baseline_env}` → `{diff.target_env}`"
            )
            k1, k2, k3, k4, k5, k6 = st.columns(6)
            k1.metric("Régressions", diff.regressions)
            k2.metric("Améliorations", diff.improvements)
            k3.metric("Diffs fonctionnels", diff.functional_diffs_count)
            k4.metric("Inchangés", diff.unchanged)
            k5.metric("Ajoutés", diff.added)
            k6.metric("Retirés", diff.removed)

        diff_rows = [
            {
                "Scénario": item.scenario_id,
                "Verdict": item.verdict,
                "Baseline": item.baseline_status or "-",
                "Cible": item.target_status or "-",
                "Proc Base (ms)": item.baseline_processing_ms,
                "Proc Cible (ms)": item.target_processing_ms,
                "Delta (ms)": item.latency_delta_ms,
                "Delta (%)": (
                    f"{item.latency_delta_pct:+.1f}%"
                    if item.latency_delta_pct is not None
                    else "-"
                ),
                "Diffs": "; ".join(item.functional_diffs),
            }
            for item in diff.items
        ]
        st.dataframe(diff_rows, width="stretch", hide_index=True)
        return

    # LoadReport comparison
    load_reports = [r for r in reports if r.kind == "load"]
    if len(load_reports) < 2:
        st.info("Il faut au moins 2 `LoadReport` dans `qa/reports/` pour comparer.")
        return

    c1, c2 = st.columns(2)
    with c1:
        base_sel = st.selectbox(
            "Baseline (ex. staging Scalingo)",
            options=load_reports,
            index=min(1, len(load_reports) - 1),
            format_func=_format_report_option,
            key="cmp_load_base",
        )
    with c2:
        target_sel = st.selectbox(
            "Cible (ex. staging-scw Scaleway)",
            options=load_reports,
            index=0,
            format_func=_format_report_option,
            key="cmp_load_target",
        )

    baseline_load = load_load_report(base_sel.path)
    target_load = load_load_report(target_sel.path)
    load_cmp = compare_load_reports(
        baseline_load,
        target_load,
        baseline_file=base_sel.name,
        target_file=target_sel.name,
    )
    _render_load_comparison(load_cmp)


def main() -> None:
    selected_env, allow_prod, fixtures_dir, env_config = _render_sidebar()

    tab_run, tab_load, tab_reports = st.tabs(
        [
            ":material/checklist: Scénarios (qa run)",
            ":material/speed: Test de charge (qa load)",
            ":material/analytics: Rapports & Comparaison",
        ]
    )

    with tab_run:
        _render_tab_scenarios(selected_env, allow_prod, fixtures_dir, env_config)
    with tab_load:
        _render_tab_load(selected_env, allow_prod, fixtures_dir, env_config)
    with tab_reports:
        _render_tab_reports()


if __name__ == "__main__":
    main()
