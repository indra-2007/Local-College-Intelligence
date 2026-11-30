"""
eval_suite/eval_perf.py
[B2 & B3] Stage-Separated Latency Waterfall (>=20 queries), Warm/Cold Start,
and Fair Common-Submit Concurrency Benchmark (Direct Parallel vs Production llm_service).
Outputs:
  - eval_artifacts/p5_latency_waterfall.{csv,md}
  - eval_artifacts/p5_concurrency_fifo.{csv,md}
  - eval_artifacts/p5_latency_concurrency.png
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import requests

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    TraceLogger,
    write_csv_and_md,
)


def _sample_system_resources() -> dict[str, float | None]:
    vram_mb = None
    sys_ram_used_mb = None
    ollama_rss_mb = None
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
        if out:
            vram_mb = float(out.splitlines()[0].strip())
    except Exception:
        pass
    try:
        import psutil
        vm = psutil.virtual_memory()
        sys_ram_used_mb = round(vm.used / (1024 * 1024), 1)
        rss = 0.0
        for p in psutil.process_iter(["name", "memory_info"]):
            if "ollama" in (p.info.get("name") or "").lower() and p.info.get("memory_info"):
                rss += p.info["memory_info"].rss / (1024 * 1024)
        if rss > 0:
            ollama_rss_mb = round(rss, 1)
    except Exception:
        pass
    if ollama_rss_mb is None:
        try:
            ps = subprocess.check_output(
                ["powershell.exe", "-NoProfile", "-Command", "(Get-Process ollama* -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum"],
                text=True, stderr=subprocess.DEVNULL, timeout=4,
            ).strip()
            if ps and float(ps) > 0:
                ollama_rss_mb = round(float(ps) / (1024 * 1024), 1)
        except Exception:
            pass
    return {"vram_mb": vram_mb, "sys_ram_used_mb": sys_ram_used_mb, "ollama_rss_mb": ollama_rss_mb}


def _pct(arr: list[float], q: float) -> float:
    return float(np.percentile(arr, q)) if arr else 0.0


def _fmt_dist(arr: list[float]) -> tuple[str, str]:
    if not arr:
        return "0.0", "0.0"
    if len(arr) >= 20:
        return f"{_pct(arr, 50):.1f}", f"{_pct(arr, 95):.1f}"
    return f"{_pct(arr, 50):.1f} (med)", f"{min(arr):.1f}–{max(arr):.1f} (range)"


def _measure_waterfall(trace: TraceLogger | None) -> tuple[list[list[Any]], dict[str, Any]]:
    import backend.hybrid as hybrid
    from backend.main import _enforce_audience

    queries = [
        ("What is the minimum attendance required for SEE?", "student"),
        ("What are the average and maximum CSE placement packages?", "student"),
        ("What is the EL team size for Semester III?", "student"),
        ("How many total credits are in Semester III of CSE AIML?", "student"),
        ("What are the library borrowing rules for students?", "student"),
        ("What is the UG tuition fee structure?", "student"),
        ("What is covered in Operating Systems syllabus?", "student"),
        ("How many students are in the AIML department?", "faculty"),
        ("How many CSE students are hostellers?", "faculty"),
        ("How many students have attendance below 75 in CI234AI?", "faculty"),
        ("What is the average Total CIE Marks for AIML?", "faculty"),
        ("Count students by department_code in students_all_200.", "faculty"),
        ("Count students by admission_type in students_all_200.", "faculty"),
        ("How many active students have CGPA >= 8.5?", "faculty"),
        ("Look up Mahima Varma (1RV25CS001) CGPA and attendance in CS233AI.", "faculty"),
        ("How many active students have CGPA >= 8.5 and what are CSE packages?", "faculty"),
        ("How many students are below 85% in CS235AT and can they get condonation?", "faculty"),
        ("How many female attendance records across all 5 courses are below 75%?", "faculty"),
        ("Which Section B students have below 75% in both CS233AI and MA231TF?", "faculty"),
        ("What is the average CGPA of hostellers in Cyber Security?", "faculty"),
    ]

    stages: dict[str, list[float]] = {
        "rbac_ms": [],
        "route_ms": [],
        "vector_search_ms": [],
        "sql_generation_ms": [],
        "sql_execution_ms": [],
        "synthesis_ttft_ms": [],
        "synthesis_total_ms": [],
    }
    peak_vram, peak_sys_ram, peak_ollama_rss = 0.0, 0.0, 0.0

    for q, role in queries:
        t0 = time.perf_counter()
        _enforce_audience(role, {"id": "eval_user", "role": role})
        stages["rbac_ms"].append((time.perf_counter() - t0) * 1000.0)

        res = hybrid.ask(q, role)
        tm = res.get("timings") or {}
        for k in ("route_ms", "vector_search_ms", "sql_generation_ms", "sql_execution_ms", "synthesis_ttft_ms", "synthesis_total_ms"):
            stages[k].append(float(tm.get(k, 0.0)))

        r = _sample_system_resources()
        if r["vram_mb"]:
            peak_vram = max(peak_vram, r["vram_mb"])
        if r["sys_ram_used_mb"]:
            peak_sys_ram = max(peak_sys_ram, r["sys_ram_used_mb"])
        if r["ollama_rss_mb"]:
            peak_ollama_rss = max(peak_ollama_rss, r["ollama_rss_mb"])

        if trace:
            trace.log({"stage": "P5_waterfall", "question": q, "route": res.get("route"), **tm})

    n_q = len(queries)
    rows = [
        [f"RBAC Check (n={n_q})", *_fmt_dist(stages["rbac_ms"])],
        [f"Route & Rewrite (n={n_q})", *_fmt_dist(stages["route_ms"])],
        [f"Vector Search (n={n_q})", *_fmt_dist(stages["vector_search_ms"])],
        [f"SQL Generation LLM (n={n_q})", *_fmt_dist(stages["sql_generation_ms"])],
        [f"SQL Execution SQLite (n={n_q})", *_fmt_dist(stages["sql_execution_ms"])],
        [f"Synthesis TTFT (n={n_q})", *_fmt_dist(stages["synthesis_ttft_ms"])],
        [f"Synthesis Total (n={n_q})", *_fmt_dist(stages["synthesis_total_ms"])],
        ["Peak System RAM Used / Ollama RSS (MiB)", f"{peak_sys_ram:.1f} MiB", f"{peak_ollama_rss:.1f} MiB"],
        ["Peak GPU VRAM (MiB)", f"{peak_vram:.0f} MiB", "N/A"],
    ]

    write_csv_and_md(
        "p5_latency_waterfall",
        ["Stage / Metric", "P50 (ms) / Sys RAM", "P95 (ms) / Ollama RSS"],
        rows,
        title=f"P5: Stage-Separated Latency Waterfall (n={n_q} queries)",
    )
    return rows, {
        "n_waterfall_queries": n_q,
        "ttft_p50_ms": round(_pct(stages["synthesis_ttft_ms"], 50), 1),
        "peak_vram_mb": peak_vram,
        "peak_sys_ram_mb": peak_sys_ram,
        "peak_ollama_rss_mb": peak_ollama_rss,
    }


def _single_direct_ollama(prompt: str, model: str, barrier: threading.Barrier, t_ref: list[float]) -> tuple[bool, float]:
    from backend.config import OLLAMA_GENERATE_URL
    barrier.wait()
    if t_ref[0] == 0.0:
        t_ref[0] = time.perf_counter()
    try:
        r = requests.post(
            OLLAMA_GENERATE_URL,
            json={"model": model, "prompt": prompt, "stream": False, "think": False, "options": {"num_predict": 24, "num_ctx": 512, "temperature": 0.0, "seed": 42}},
            timeout=120,
        )
        ok = r.status_code == 200 and bool(r.json().get("response"))
    except Exception:
        ok = False
    return ok, (time.perf_counter() - t_ref[0]) * 1000.0


def _single_prod_llm_service(prompt: str, model: str, barrier: threading.Barrier, t_ref: list[float]) -> tuple[bool, float]:
    import backend.llm_service as llm_service
    barrier.wait()
    if t_ref[0] == 0.0:
        t_ref[0] = time.perf_counter()
    try:
        res = llm_service.generate(prompt=prompt, model=model, temperature=0.0, seed=42, num_predict=24, num_ctx=512)
        ok = bool(res.get("response"))
    except Exception:
        ok = False
    return ok, (time.perf_counter() - t_ref[0]) * 1000.0


def _run_concurrent_arm(n: int, fn, prompt: str, model: str) -> tuple[float, float, float, float]:
    barrier = threading.Barrier(n)
    t_ref = [time.perf_counter()]
    with ThreadPoolExecutor(max_workers=n) as ex:
        futs = [ex.submit(fn, prompt, model, barrier, t_ref) for _ in range(n)]
        res = [f.result() for f in futs]
    ok_rate = sum(1 for ok, _ in res if ok) / n * 100.0
    lats = [lat for _, lat in res]
    return _pct(lats, 50), _pct(lats, 95), max(lats), ok_rate


def _measure_cold_start(model: str) -> float | None:
    import backend.llm_service as llm_service
    for cmd in (["ollama", "stop", model], ["powershell.exe", "-NoProfile", "-Command", f"ollama stop {model}"]):
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
            break
        except Exception:
            continue
    time.sleep(1.0)
    t0 = time.perf_counter()
    try:
        llm_service.generate(prompt="/no_think Reply with OK.", model=model, temperature=0.0, seed=42, num_predict=8, num_ctx=512)
        return round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        return None


def _measure_concurrency(trace: TraceLogger | None) -> tuple[list[list[Any]], float | None]:
    import backend.llm_service as llm_service
    model = llm_service.get_active_model()
    prompt = "/no_think Reply with OK."

    cold_ms = _measure_cold_start(model)
    # 2 warm-up throwaway requests before concurrency measurement
    for _ in range(2):
        llm_service.generate(prompt=prompt, model=model, temperature=0.0, seed=42, num_predict=8, num_ctx=512)

    levels = [1, 5, 10, 20]
    rows: list[list[Any]] = []
    for n in levels:
        dir_p50s, dir_p95s, dir_mks, dir_oks = [], [], [], []
        ser_p50s, ser_p95s, ser_mks, ser_oks = [], [], [], []
        for _ in range(3):
            p50, p95, mk, ok = _run_concurrent_arm(n, _single_direct_ollama, prompt, model)
            dir_p50s.append(p50); dir_p95s.append(p95); dir_mks.append(mk); dir_oks.append(ok)

            p50, p95, mk, ok = _run_concurrent_arm(n, _single_prod_llm_service, prompt, model)
            ser_p50s.append(p50); ser_p95s.append(p95); ser_mks.append(mk); ser_oks.append(ok)

        res_snap = _sample_system_resources()
        rows.append([
            n,
            f"{_pct(dir_oks, 50):.0f}%",
            f"{_pct(dir_p50s, 50):.1f}",
            f"{_pct(dir_p95s, 50):.1f}",
            f"{_pct(dir_mks, 50):.1f}",
            f"{_pct(ser_oks, 50):.0f}%",
            f"{_pct(ser_p50s, 50):.1f}",
            f"{_pct(ser_p95s, 50):.1f}",
            f"{_pct(ser_mks, 50):.1f}",
            f"{res_snap['sys_ram_used_mb']} / {res_snap['ollama_rss_mb']} / {res_snap['vram_mb']}",
        ])

        if trace:
            trace.log({
                "stage": "P5_concurrency",
                "concurrency": n,
                "direct_p50_ms": round(_pct(dir_p50s, 50), 1),
                "direct_p95_ms": round(_pct(dir_p95s, 50), 1),
                "direct_makespan_ms": round(_pct(dir_mks, 50), 1),
                "prod_queue_p50_ms": round(_pct(ser_p50s, 50), 1),
                "prod_queue_p95_ms": round(_pct(ser_p95s, 50), 1),
                "prod_queue_makespan_ms": round(_pct(ser_mks, 50), 1),
            })

    write_csv_and_md(
        "p5_concurrency_fifo",
        [
            "N",
            "Direct OK%", "Direct P50 (ms)", "Direct P95 (ms)", "Direct Makespan (ms)",
            "Prod Queue OK%", "Prod Queue P50 (ms)", "Prod Queue P95 (ms)", "Prod Queue Makespan (ms)",
            "SysRAM / OllamaRSS / VRAM (MiB)",
        ],
        rows,
        title=f"P5: Common-Submit Concurrency (Median of 3 repeats, Cold Start={cold_ms} ms)",
    )
    return rows, cold_ms


def _check_ngrok_overhead() -> dict[str, Any]:
    """Probe ngrok status without ever recording the ngrok URL in any output."""
    tunnels = []
    try:
        r = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=1.5)
        tunnels = r.json().get("tunnels", [])
    except Exception:
        try:
            ps_out = subprocess.check_output(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "(Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 2) | ConvertTo-Json -Depth 4",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=6,
            ).strip()
            if ps_out:
                tunnels = json.loads(ps_out).get("tunnels", [])
        except Exception:
            tunnels = []

    if not tunnels:
        return {"ngrok_active": False, "status": "inactive"}

    pub_url = tunnels[0].get("public_url", "")
    http_metrics = ((tunnels[0].get("metrics") or {}).get("http") or {})
    ngrok_lats = []
    for _ in range(5):
        try:
            t0 = time.perf_counter()
            requests.get(f"{pub_url}/api/gpu", headers={"ngrok-skip-browser-warning": "1"}, timeout=6)
            ngrok_lats.append((time.perf_counter() - t0) * 1000.0)
        except Exception:
            pass

    return {
        "ngrok_active": True,
        "ngrok_p50_ms": round(_pct(ngrok_lats, 50), 1) if ngrok_lats else None,
        "ngrok_p95_ms": round(_pct(ngrok_lats, 95), 1) if ngrok_lats else None,
        "ngrok_reported_http_p50_ms": round(http_metrics.get("p50", 0) / 1e6, 1) if http_metrics.get("p50") else None,
        "ngrok_reported_http_p95_ms": round(http_metrics.get("p95", 0) / 1e6, 1) if http_metrics.get("p95") else None,
    }


def _plot_p5(conc_rows: list[list[Any]]) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return

    ns = [int(r[0]) for r in conc_rows]
    dir_p95 = [float(r[3]) for r in conc_rows]
    ser_p95 = [float(r[7]) for r in conc_rows]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(ns, dir_p95, marker="s", label="Direct Parallel P95 (ms)", color="#ef4444")
    ax.plot(ns, ser_p95, marker="o", label="Production Semaphore Queue P95 (ms)", color="#10b981")
    ax.set_xlabel("Concurrent Requests (N)")
    ax.set_ylabel("End-to-End P95 Latency from Common Submit (ms)")
    ax.set_title("P5: Concurrency Scaling — Direct Parallel vs Production Queue")
    ax.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(ARTIFACTS_DIR, "p5_latency_concurrency.png"), dpi=160)
    plt.close(fig)


def run_p5(trace: TraceLogger | None = None) -> dict[str, Any]:
    _, wf_meta = _measure_waterfall(trace)
    conc_rows, cold_ms = _measure_concurrency(trace)
    ngrok_meta = _check_ngrok_overhead()
    _plot_p5(conc_rows)

    return {
        "status": "ok",
        "cold_start_ms": cold_ms,
        **wf_meta,
        "ngrok": ngrok_meta,
    }
