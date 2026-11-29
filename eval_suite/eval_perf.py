"""
eval_suite/eval_perf.py
[P5] Hardware Latency Waterfall, TTFT, Tokens/Sec, FIFO Concurrency & Ngrok Check.
Outputs:
  - eval_artifacts/p5_latency_waterfall.{csv,md}
  - eval_artifacts/p5_concurrency_fifo.{csv,md}
  - eval_artifacts/p5_latency_concurrency.png
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import numpy as np
import requests

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    TraceLogger,
    write_csv_and_md,
)


def _sample_vram_ram() -> tuple[float | None, float | None]:
    vram_mb = None
    ram_mb = None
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
        ram_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
    except Exception:
        pass
    return vram_mb, ram_mb


def _pct(arr: list[float], q: float) -> float:
    return float(np.percentile(arr, q)) if arr else 0.0


def _measure_waterfall(trace: TraceLogger | None) -> tuple[list[list[Any]], dict[str, Any]]:
    import backend.hybrid as hybrid
    import backend.llm_service as llm_service
    from backend.main import _enforce_audience

    queries = [
        ("What is the minimum attendance required for SEE?", "student"),
        ("How many students are in the AIML department?", "faculty"),
        ("How many active students have CGPA >= 8.5 and what were CSE placement packages?", "faculty"),
        ("What is the EL team size for Semester III?", "student"),
        ("How many students have attendance below 75 in CI234AI?", "faculty"),
    ]

    rbac_ms, route_ms, retr_ms, gen_ms, ttft_ms, tps_list = [], [], [], [], [], []
    peak_vram, peak_ram = 0.0, 0.0

    tables, schema = hybrid._get_schema()

    for q, role in queries:
        # 1. RBAC Check
        t0 = time.perf_counter()
        _enforce_audience(role, {"id": "eval_user", "role": role})
        rbac_ms.append((time.perf_counter() - t0) * 1000.0)

        # 2. Query Rewrite / Route
        t0 = time.perf_counter()
        route = hybrid.route_query(q, tables)
        rq = llm_service.contextualize_search_query(q, None)
        route_ms.append((time.perf_counter() - t0) * 1000.0)

        # 3. SQL / Vector Retrieval
        t0 = time.perf_counter()
        sql_data = None
        rag_data = None
        if route in (hybrid.RAG_ONLY, hybrid.HYBRID):
            rag_data = hybrid.run_rag(rq, role)
        if route in (hybrid.SQL_ONLY, hybrid.HYBRID):
            sql_data = hybrid.run_sql(q, role, tables, schema)
        retr_ms.append((time.perf_counter() - t0) * 1000.0)

        # 4. LLM Generation (measure TTFT + tokens/sec via stream_chat)
        prompt = f"/no_think Answer concisely based on context:\nQ: {q}\nSQL: {sql_data}\nRAG: {(rag_data or {}).get('sources', [])}"
        t_gen0 = time.perf_counter()
        t_first = None
        chunks_out = []
        for b in llm_service.stream_chat(prompt=prompt, temperature=0.0, num_predict=120, num_ctx=2048):
            if t_first is None:
                t_first = time.perf_counter()
            chunks_out.append(b.decode("utf-8", errors="ignore"))
        t_gen1 = time.perf_counter()

        tot_gen = (t_gen1 - t_gen0) * 1000.0
        ttft = ((t_first - t_gen0) * 1000.0) if t_first else tot_gen
        text_out = "".join(chunks_out)
        est_tokens = max(1.0, len(text_out.split()) * 1.3)
        gen_secs = max(0.001, (t_gen1 - (t_first or t_gen0)))
        tps = est_tokens / gen_secs

        gen_ms.append(tot_gen)
        ttft_ms.append(ttft)
        tps_list.append(tps)

        vram, ram = _sample_vram_ram()
        if vram is not None:
            peak_vram = max(peak_vram, vram)
        if ram is not None:
            peak_ram = max(peak_ram, ram)

        if trace:
            trace.log({
                "stage": "P5_waterfall",
                "question": q,
                "route": route,
                "rbac_ms": round(rbac_ms[-1], 3),
                "route_ms": round(route_ms[-1], 2),
                "retrieval_ms": round(retr_ms[-1], 2),
                "generation_ms": round(tot_gen, 2),
                "ttft_ms": round(ttft, 2),
                "tokens_per_sec": round(tps, 2),
            })

    rows = [
        ["RBAC Check", f"{_pct(rbac_ms, 50):.3f}", f"{_pct(rbac_ms, 95):.3f}"],
        ["Query Rewrite & Route", f"{_pct(route_ms, 50):.1f}", f"{_pct(route_ms, 95):.1f}"],
        ["SQL / Vector Retrieval", f"{_pct(retr_ms, 50):.1f}", f"{_pct(retr_ms, 95):.1f}"],
        ["LLM Generation", f"{_pct(gen_ms, 50):.1f}", f"{_pct(gen_ms, 95):.1f}"],
        ["TTFT (First Token)", f"{_pct(ttft_ms, 50):.1f}", f"{_pct(ttft_ms, 95):.1f}"],
        ["Throughput (tokens/sec)", f"{_pct(tps_list, 50):.1f}", f"{_pct(tps_list, 95):.1f}"],
        ["Peak Resource (VRAM MiB / RAM MiB)", f"{peak_vram:.0f} MiB", f"{peak_ram:.1f} MiB"],
    ]

    write_csv_and_md(
        "p5_latency_waterfall",
        ["Stage / Metric", "P50 (or VRAM)", "P95 (or RAM)"],
        rows,
        title="P5: Hardware Latency Waterfall, TTFT & Resource Footprint",
    )
    return rows, {
        "ttft_p50_ms": round(_pct(ttft_ms, 50), 1),
        "tokens_per_sec_p50": round(_pct(tps_list, 50), 1),
        "peak_vram_mb": peak_vram,
        "peak_ram_mb": peak_ram,
    }


def _single_ollama_direct(prompt: str, model: str) -> tuple[bool, float]:
    from backend.config import OLLAMA_GENERATE_URL
    t0 = time.perf_counter()
    try:
        r = requests.post(
            OLLAMA_GENERATE_URL,
            json={"model": model, "prompt": prompt, "stream": False, "think": False, "options": {"num_predict": 24, "num_ctx": 512}},
            timeout=60,
        )
        ok = r.status_code == 200 and bool(r.json().get("response"))
    except Exception:
        ok = False
    return ok, (time.perf_counter() - t0) * 1000.0


def _single_fifo_queued(prompt: str, model: str) -> tuple[bool, float]:
    import backend.llm_service as llm_service
    t0 = time.perf_counter()
    try:
        res = llm_service.generate(prompt=prompt, model=model, num_predict=24, num_ctx=512)
        ok = bool(res.get("response"))
    except Exception:
        ok = False
    return ok, (time.perf_counter() - t0) * 1000.0


async def _run_asyncio_fifo_batch(n: int, prompt: str, model: str) -> list[tuple[bool, float]]:
    q: asyncio.Queue[int] = asyncio.Queue()
    for i in range(n):
        await q.put(i)
    results: list[tuple[bool, float]] = []

    async def worker():
        while not q.empty():
            _ = await q.get()
            res = await asyncio.to_thread(_single_fifo_queued, prompt, model)
            results.append(res)
            q.task_done()

    # Single FIFO consumer mirrors _llm_semaphore serialization
    await asyncio.gather(worker())
    return results


def _measure_concurrency(trace: TraceLogger | None) -> list[list[Any]]:
    import backend.llm_service as llm_service
    model = llm_service.get_active_model()
    prompt = "/no_think Reply with OK."

    levels = [1, 5, 10, 20]
    rows: list[list[Any]] = []
    for n in levels:
        # 1. Unqueued parallel HTTP calls
        with ThreadPoolExecutor(max_workers=n) as ex:
            futs = [ex.submit(_single_ollama_direct, prompt, model) for _ in range(n)]
            unq = [f.result() for f in as_completed(futs)]
        unq_ok = sum(1 for ok, _ in unq if ok) / n * 100.0
        unq_lats = [lat for _, lat in unq]

        # 2. asyncio FIFO queue
        fifo = asyncio.run(_run_asyncio_fifo_batch(n, prompt, model))
        fifo_ok = sum(1 for ok, _ in fifo if ok) / n * 100.0
        fifo_lats = [lat for _, lat in fifo]

        rows.append([
            n,
            f"{unq_ok:.1f}%",
            f"{_pct(unq_lats, 95):.1f}",
            f"{fifo_ok:.1f}%",
            f"{_pct(fifo_lats, 95):.1f}",
        ])

        if trace:
            trace.log({
                "stage": "P5_concurrency",
                "concurrency": n,
                "unqueued_completion_pct": round(unq_ok, 1),
                "unqueued_p95_ms": round(_pct(unq_lats, 95), 1),
                "fifo_completion_pct": round(fifo_ok, 1),
                "fifo_p95_ms": round(_pct(fifo_lats, 95), 1),
            })

    write_csv_and_md(
        "p5_concurrency_fifo",
        ["Concurrency (N)", "Unqueued Completion", "Unqueued P95 (ms)", "FIFO Queue Completion", "FIFO Queue P95 (ms)"],
        rows,
        title="P5: Unqueued Parallel vs asyncio FIFO Queue Stress Test",
    )
    return rows


def _check_ngrok_overhead() -> dict[str, Any]:
    tunnels = []
    try:
        r = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=1.5)
        tunnels = r.json().get("tunnels", [])
    except Exception:
        # When running inside WSL while ngrok runs on Windows host, query Windows localhost via powershell.exe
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
        return {"ngrok_active": False, "status": "skipped (ngrok inactive)"}

    pub_url = tunnels[0].get("public_url", "")
    local_addr = (tunnels[0].get("config") or {}).get("addr", "http://localhost:3000")
    http_metrics = ((tunnels[0].get("metrics") or {}).get("http") or {})
    ngrok_lats, local_lats = [], []
    for _ in range(5):
        try:
            t0 = time.perf_counter()
            requests.get(f"{pub_url}/api/gpu", headers={"ngrok-skip-browser-warning": "1"}, timeout=6)
            ngrok_lats.append((time.perf_counter() - t0) * 1000.0)
        except Exception:
            pass
        try:
            t0 = time.perf_counter()
            requests.get(f"{local_addr}/api/gpu", timeout=2)
            local_lats.append((time.perf_counter() - t0) * 1000.0)
        except Exception:
            pass

    if not ngrok_lats:
        return {"ngrok_active": True, "public_url": pub_url, "status": "tunnel reachable check failed"}

    ng_p50 = round(_pct(ngrok_lats, 50), 1)
    ng_p95 = round(_pct(ngrok_lats, 95), 1)
    loc_p50 = round(_pct(local_lats, 50), 1) if local_lats else None
    overhead = round(ng_p50 - loc_p50, 1) if loc_p50 is not None else None
    return {
        "ngrok_active": True,
        "public_url": pub_url,
        "target_addr": local_addr,
        "localhost_p50_ms": loc_p50,
        "ngrok_p50_ms": ng_p50,
        "ngrok_p95_ms": ng_p95,
        "overhead_p50_ms": overhead,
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
    unq_p95 = [float(r[2]) for r in conc_rows]
    fifo_p95 = [float(r[4]) for r in conc_rows]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(ns, unq_p95, marker="s", label="Unqueued Parallel P95 (ms)", color="#ef4444")
    ax.plot(ns, fifo_p95, marker="o", label="FIFO Queue P95 (ms)", color="#10b981")
    ax.set_xlabel("Concurrent Requests (N)")
    ax.set_ylabel("P95 Tail Latency (ms)")
    ax.set_title("P5: Concurrency Scaling — Unqueued vs FIFO Queue")
    ax.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(ARTIFACTS_DIR, "p5_latency_concurrency.png"), dpi=160)
    plt.close(fig)


def run_p5(trace: TraceLogger | None = None) -> dict[str, Any]:
    _, wf_meta = _measure_waterfall(trace)
    conc_rows = _measure_concurrency(trace)
    ngrok_meta = _check_ngrok_overhead()
    _plot_p5(conc_rows)

    return {
        "status": "ok",
        **wf_meta,
        "ngrok": ngrok_meta,
    }
