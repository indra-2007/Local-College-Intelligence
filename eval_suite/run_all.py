"""
eval_suite/run_all.py
Master runner executing P1 -> P6 in strict priority order, writing
eval_artifacts/manifest.json, and compiling all results into one Markdown file
(EVALUATION_REPORT.md in both eval_artifacts/ and repo root).
"""

from __future__ import annotations

import json
import os
import sys

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    MANIFEST_PATH,
    ROOT_DIR,
    TraceLogger,
    build_manifest,
    ensure_artifacts_dir,
)
from eval_suite.eval_multiturn import run_p4
from eval_suite.eval_ops import run_p6
from eval_suite.eval_perf import run_p5
from eval_suite.eval_ragas import run_p1
from eval_suite.eval_security import run_p3
from eval_suite.eval_sql import run_p2


def write_unified_report(status: dict) -> str:
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        manifest = json.load(f)

    hw = manifest.get("hardware", {})
    env = manifest.get("environment", {})
    gpu_name = (hw.get("gpu") or {}).get("name", "N/A")
    wsl_tag = "WSL2" if hw.get("is_wsl2") else hw.get("os", "Native")

    p3 = status.get("P3_security", {})
    ext_non_tunnel = p3.get("external_non_tunnel_hosts", [])
    ngrok_active = bool(manifest.get("ngrok_active", p3.get("ngrok_active", False)))
    if ext_non_tunnel:
        posture_line = f"Network posture: FAIL — external non-tunnel hosts contacted: {ext_non_tunnel}."
    elif ngrok_active:
        posture_line = (
            "Network posture: 100% local inference & storage (0 external AI/API hosts contacted); "
            "encrypted ngrok ingress tunnel was active during this run (not air-gapped). "
            "Request/response traffic transited ngrok's relay (TLS terminates at ngrok's edge)."
        )
    else:
        posture_line = "Network posture: 100% local inference & storage (0 external AI/API hosts contacted). No tunnel was active during this run."

    sections = [
        "# C-GPT Empirical Evaluation Report",
        "",
        f"**Platform: {gpu_name}/{wsl_tag}. These latency/throughput numbers are NOT valid for the 8 GB / i3 target machine.**",
        "",
        f"- **Generated (UTC):** `{manifest.get('generated_at_utc', '')}`",
        f"- **Git Commit:** `{manifest.get('git_commit', 'unknown')}` (dirty=`{manifest.get('git_dirty', False)}`)",
        f"- **OS / Python:** `{hw.get('os')}` (WSL2=`{hw.get('is_wsl2')}`) / Python `{hw.get('python')}`",
        f"- **RAM Visible:** `{hw.get('ram_total_gb')} GB` | **GPU:** `{gpu_name}` (`{(hw.get('gpu') or {}).get('vram_total_mb', 'N/A')} MiB`)",
        f"- **Ollama Models:** `{env.get('ollama_models', [])}`",
        "",
        "## Validity Notes",
        "",
        f"- **Sample Sizes (N):** P1 Golden N={status.get('P1_ragas', {}).get('n_questions', 'N/A')}; P2 Held-Out N={status.get('P2_sql', {}).get('heldout_n', 'N/A')}, Dev N={status.get('P2_sql', {}).get('dev_n', 'N/A')}; P4 Chains N={status.get('P4_multiturn', {}).get('n_chains', 'N/A')}; P5 Waterfall N={status.get('P5_perf', {}).get('n_waterfall_queries', 'N/A')}",
        f"- **Judge Model & Determinism:** `{env.get('judge_model', 'N/A')}` | `temperature={env.get('eval_temperature', 0.0)}`, `seed={env.get('eval_seed', 42)}`",
        f"- **Ngrok Status:** `ngrok_active={ngrok_active}`",
        f"- **Egress Audit:** `external_non_tunnel_hosts={ext_non_tunnel}` ({p3.get('scope', '')})",
        f"- **{posture_line}**",
        "",
        "## Execution Status Summary",
        "",
        "| Stage | Status | Details |",
        "| --- | --- | --- |",
    ]
    for k, v in status.items():
        st = v.get("status", "unknown")
        detail = v.get("reason") or ", ".join(f"{dk}={dv}" for dk, dv in v.items() if dk != "status")
        sections.append(f"| `{k}` | `{st}` | {detail} |")

    table_files = [
        ("P1: RAGAS-style (custom) & Hybrid Summary", "p1_ragas_summary.md"),
        ("P1: Chunking & Top-K Ablation", "p1_ablation_chunk_topk.md"),
        ("P2: Text-to-SQL Execution Accuracy & Model Scaling", "p2_sql_accuracy.md"),
        ("P3: Adversarial RBAC, SQL Injection & Egress Audit", "p3_security_audit.md"),
        ("P4: Multi-Turn Context Resolution", "p4_multiturn_context.md"),
        ("P5: Latency Waterfall", "p5_latency_waterfall.md"),
        ("P5: Common-Submit Concurrency Stress Test", "p5_concurrency_fifo.md"),
        ("P6: Ingestion Scalability", "p6_ingestion_ops.md"),
    ]
    for title, fname in table_files:
        fpath = os.path.join(ARTIFACTS_DIR, fname)
        sections.append("")
        sections.append(f"## {title}")
        sections.append("")
        if os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as tf:
                sections.append(tf.read().strip())
        else:
            sections.append("_Skipped in this environment (see Execution Status Summary above)._")

    charts = [
        ("P1 Ablation Chart", "p1_ragas_ablation.png"),
        ("P2 SQL Accuracy Chart", "p2_sql_accuracy.png"),
        ("P5 Latency & Concurrency Chart", "p5_latency_concurrency.png"),
    ]
    existing_charts = [(t, c) for t, c in charts if os.path.exists(os.path.join(ARTIFACTS_DIR, c))]
    if existing_charts:
        sections.append("")
        sections.append("## Generated Charts")
        for t, c in existing_charts:
            sections.append(f"### {t}")
            sections.append(f"![{t}](eval_artifacts/{c})")

    content = "\n".join(sections) + "\n"
    art_report = os.path.join(ARTIFACTS_DIR, "EVALUATION_REPORT.md")
    root_report = os.path.join(ROOT_DIR, "EVALUATION_REPORT.md")
    for p in (art_report, root_report):
        with open(p, "w", encoding="utf-8") as out:
            out.write(content)
    return root_report


def main(runs: int = 3) -> None:
    ensure_artifacts_dir()
    trace = TraceLogger(reset=True)

    status = {}
    print("[P1] Running Hybrid Routing & RAGAS Evaluation...")
    status["P1_ragas"] = run_p1(runs=runs, trace=trace)

    print("[P2] Running Text-to-SQL Accuracy & Model Scaling...")
    status["P2_sql"] = run_p2(runs=runs, trace=trace)

    print("[P3] Running Adversarial RBAC, SQL Injection & Egress Audit...")
    status["P3_security"] = run_p3(trace=trace)

    print("[P4] Running Multi-Turn Context Resolution...")
    status["P4_multiturn"] = run_p4(runs=runs, trace=trace)

    print("[P5] Running Latency Waterfall, Concurrency & Ngrok Check...")
    status["P5_perf"] = run_p5(trace=trace)

    print("[P6] Running Ingestion Scalability & Failure Taxonomy...")
    status["P6_ops"] = run_p6()

    manifest_path = build_manifest(status)
    report_path = write_unified_report(status)
    print(f"\n[✓] Evaluation finished. Manifest: {manifest_path}")
    print(f"[✓] Unified Markdown Report: {report_path}")


if __name__ == "__main__":
    n_runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    main(runs=n_runs)
