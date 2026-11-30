"""
eval_suite/eval_common.py
Shared utilities for the C-GPT empirical evaluation suite:
  - Artifact paths & directory creation
  - Thread-safe JSONL trace logger (eval_artifacts/traces.jsonl)
  - Mean ± SD statistics and CSV/Markdown table writers
  - Hardware, Git, Ollama environment capture & SHA-256 manifest builder
  - Local RAGAS-aligned scoring helpers (no external API calls)
"""

from __future__ import annotations

import csv
import glob
import hashlib
import json
import math
import os
import platform
import random
import re
import subprocess
import sys
import threading
from datetime import datetime, timezone
from typing import Any

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

ARTIFACTS_DIR = os.path.join(ROOT_DIR, "eval_artifacts")
MANIFEST_PATH = os.path.join(ARTIFACTS_DIR, "manifest.json")
TRACES_PATH = os.path.join(ARTIFACTS_DIR, "traces.jsonl")


def ensure_artifacts_dir() -> str:
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    return ARTIFACTS_DIR


class TraceLogger:
    """Thread-safe append-only JSONL trace logger for full auditability."""

    def __init__(self, path: str = TRACES_PATH, reset: bool = False):
        ensure_artifacts_dir()
        self.path = path
        self._lock = threading.Lock()
        if reset and os.path.exists(self.path):
            os.remove(self.path)

    def log(self, record: dict[str, Any]) -> None:
        payload = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            **record,
        }
        line = json.dumps(payload, ensure_ascii=False, default=str)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")


def mean_sd(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    n = len(values)
    mu = sum(values) / n
    if n < 2:
        return mu, 0.0
    var = sum((x - mu) ** 2 for x in values) / (n - 1)
    return mu, math.sqrt(var)


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1.0 + z * z / n
    c = (p + z * z / (2.0 * n)) / d
    h = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def bootstrap_ci(values: list[float], B: int = 10000, seed: int = 0) -> tuple[float, float]:
    if not values:
        return (0.0, 0.0)
    r = random.Random(seed)
    n = len(values)
    m = sorted(sum(r.choice(values) for _ in range(n)) / n for _ in range(B))
    return (m[int(0.025 * B)], m[int(0.975 * B)])


def fmt_wilson(passed: float, n: int, decimals: int = 1) -> str:
    if n == 0:
        return "N/A (n=0)"
    k = round(passed)
    lo, hi = wilson_ci(k, n)
    p = (passed / n) * 100.0
    return f"{p:.{decimals}f}% [{lo*100:.{decimals}f}%, {hi*100:.{decimals}f}%] (n={n})"


def fmt_bootstrap(values: list[float], decimals: int = 3, pct: bool = False) -> str:
    if not values:
        return "N/A (n=0)"
    mu = sum(values) / len(values)
    lo, hi = bootstrap_ci(values)
    s = "%" if pct else ""
    return f"{mu:.{decimals}f}{s} [{lo:.{decimals}f}{s}, {hi:.{decimals}f}{s}] (n={len(values)})"


def fact_in_text(fact: str, text: str) -> bool:
    f = normalize_text(fact).replace("–", "-")
    t = normalize_text(text).replace("–", "-")
    if not f:
        return False
    return bool(re.search(rf"(?<![\d.]){re.escape(f)}(?!(?:\d|\.\d))", t))


def write_csv_and_md(
    stem: str,
    headers: list[str],
    rows: list[list[Any]],
    title: str | None = None,
) -> tuple[str, str]:
    ensure_artifacts_dir()
    csv_path = os.path.join(ARTIFACTS_DIR, f"{stem}.csv")
    md_path = os.path.join(ARTIFACTS_DIR, f"{stem}.md")

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)

    md_lines: list[str] = []
    if title:
        md_lines.append(f"### {title}")
        md_lines.append("")
    md_lines.append("| " + " | ".join(str(h) for h in headers) + " |")
    md_lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for r in rows:
        cells = [str(c).replace("|", "\\|").replace("\n", " ") for c in r]
        md_lines.append("| " + " | ".join(cells) + " |")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    return csv_path, md_path


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_cmd(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, cwd=ROOT_DIR, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def get_hardware_and_env() -> tuple[dict[str, Any], dict[str, Any]]:
    gpu_info: dict[str, Any] = {"name": "N/A", "vram_total_mb": "N/A", "driver": "N/A"}
    smi = _run_cmd([
        "nvidia-smi",
        "--query-gpu=name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ])
    if smi:
        parts = [p.strip() for p in smi.splitlines()[0].split(",")]
        if len(parts) >= 3:
            gpu_info = {"name": parts[0], "vram_total_mb": parts[1], "driver": parts[2]}

    ram_total_gb: Any = "N/A"
    try:
        import psutil
        ram_total_gb = round(psutil.virtual_memory().total / (1024 ** 3), 2)
    except Exception:
        pass

    is_wsl2 = False
    try:
        if os.path.exists("/proc/version"):
            with open("/proc/version", encoding="utf-8", errors="ignore") as vf:
                is_wsl2 = "microsoft" in vf.read().lower()
    except Exception:
        pass

    hardware = {
        "os": f"{platform.system()} {platform.release()}",
        "is_wsl2": is_wsl2,
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "ram_total_gb": ram_total_gb,
        "gpu": gpu_info,
    }

    ollama_models: list[dict[str, str]] = []
    try:
        import backend.llm_service as llm_service
        ollama_models = [
            {"name": m.get("name", ""), "digest": m.get("digest", "")}
            for m in llm_service.get_installed_models()
            if m.get("name")
        ]
    except Exception:
        pass

    _, judge_label = get_judge_model()
    environment = {
        "ollama_models": ollama_models,
        "active_model": _get_active_model_safe(),
        "judge_model": judge_label,
        "eval_temperature": 0.0,
        "eval_seed": 42,
    }
    return hardware, environment


def _get_active_model_safe() -> str:
    try:
        import backend.llm_service as llm_service
        return llm_service.get_active_model()
    except Exception:
        return "unknown"


def build_manifest(status: dict[str, Any]) -> str:
    ensure_artifacts_dir()
    hardware, environment = get_hardware_and_env()
    git_commit = _run_cmd(["git", "rev-parse", "HEAD"]) or "unknown"
    git_branch = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
    git_dirty = bool(_run_cmd(["git", "status", "--porcelain"]))

    # SHA-256 of SQL prompt in backend/hybrid.py, golden set, and held-out set
    sql_prompt_sha256 = "unknown"
    try:
        import inspect
        import backend.hybrid as hybrid
        src = inspect.getsource(hybrid.run_sql)
        sql_prompt_sha256 = hashlib.sha256(src.encode("utf-8")).hexdigest()
    except Exception:
        pass

    golden_sha256 = "unknown"
    try:
        from eval_suite.eval_ragas import GOLDEN_DATASET
        golden_sha256 = hashlib.sha256(json.dumps(GOLDEN_DATASET, sort_keys=True).encode("utf-8")).hexdigest()
    except Exception:
        pass

    heldout_path = os.path.join(ROOT_DIR, "eval_suite", "data", "sql_heldout.json")
    heldout_sha256 = sha256_file(heldout_path) if os.path.exists(heldout_path) else "unknown"

    ngrok_active = bool((status.get("P5_perf") or {}).get("ngrok", {}).get("ngrok_active", False))

    input_hashes: dict[str, str] = {}
    for pattern in (
        os.path.join(ROOT_DIR, "structured_data", "*.csv"),
        os.path.join(ROOT_DIR, "unstructured_data", "synthetic", "*.md"),
    ):
        for p in sorted(glob.glob(pattern)):
            rel = os.path.relpath(p, ROOT_DIR).replace("\\", "/")
            input_hashes[rel] = sha256_file(p)

    output_hashes: dict[str, str] = {}
    for p in sorted(glob.glob(os.path.join(ARTIFACTS_DIR, "*"))):
        if os.path.isfile(p) and os.path.basename(p) != "manifest.json":
            rel = os.path.relpath(p, ROOT_DIR).replace("\\", "/")
            output_hashes[rel] = sha256_file(p)

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit,
        "git_branch": git_branch,
        "git_dirty": git_dirty,
        "ngrok_active": ngrok_active,
        "hardware": hardware,
        "environment": environment,
        "eval_hashes_sha256": {
            "sql_prompt_run_sql": sql_prompt_sha256,
            "golden_dataset": golden_sha256,
            "sql_heldout_json": heldout_sha256,
        },
        "stage_status": status,
        "input_checksums_sha256": input_hashes,
        "output_checksums_sha256": output_hashes,
    }
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return MANIFEST_PATH


def normalize_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def cosine_similarity(vec_a, vec_b) -> float:
    import numpy as np
    a = np.asarray(vec_a, dtype=float)
    b = np.asarray(vec_b, dtype=float)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def get_judge_model() -> tuple[str | None, str]:
    """Return (model_name_for_ollama, label) preferring a non-answering model if installed."""
    try:
        import backend.llm_service as llm_service
        active = llm_service.get_active_model()
        models = [m.get("name", "") for m in llm_service.get_installed_models() if m.get("name")]
        others = [m for m in models if m != active]
        if others:
            return others[0], others[0]
        return active, f"self-judged ({active})"
    except Exception:
        return None, "self-judged (unknown)"


def judge_ragas_metrics(
    question: str,
    answer: str,
    ground_truth: str,
    expected_facts: list[str],
    expected_sources: list[str],
    retrieved_sources: list[str],
    context_text: str,
    embedder=None,
) -> dict[str, Any]:
    """
    Compute reproducible, 100% local RAGAS-style (custom) metrics:
      - source_precision_at_k: fraction of retrieved sources matching expected_sources
      - context_recall: fraction of expected_facts / expected_sources covered in retrieved context
      - faithfulness: local LLM judge score (temperature=0, seed=42) against retrieved context
      - answer_relevancy: embedder cosine similarity + fact coverage
      - fact_substring_match: 1.0 if all expected_facts appear in answer with numeric boundaries
    """
    ans_low = normalize_text(answer)
    ctx_low = normalize_text(context_text)

    if expected_sources:
        if retrieved_sources:
            hits = sum(1 for s in retrieved_sources if s in expected_sources)
            source_precision = hits / len(retrieved_sources)
        else:
            source_precision = 0.0
        src_hits = sum(1 for s in expected_sources if s in retrieved_sources)
        src_recall = src_hits / len(expected_sources)
    else:
        source_precision = 1.0 if not retrieved_sources else 0.5
        src_recall = 1.0

    if expected_facts:
        ctx_fact_hits = sum(1 for f in expected_facts if fact_in_text(f, ctx_low))
        fact_recall = ctx_fact_hits / len(expected_facts)
        context_recall = (0.5 * src_recall + 0.5 * fact_recall) if expected_sources else fact_recall
    else:
        context_recall = src_recall

    if expected_facts:
        ans_fact_hits = sum(1 for f in expected_facts if fact_in_text(f, ans_low))
        fact_match = 1.0 if ans_fact_hits == len(expected_facts) else 0.0
        fact_f1 = ans_fact_hits / len(expected_facts)
    else:
        fact_match = 1.0 if ans_low and "could not find" not in ans_low else 0.0
        fact_f1 = fact_match

    faithfulness = 0.0
    judge_model, judge_label = get_judge_model()
    if answer.strip() and context_text.strip():
        try:
            import backend.llm_service as llm_service
            judge_prompt = (
                "/no_think Rate how faithful the Answer is to the Context on a 0.0 to 1.0 scale "
                "(1.0 = every factual claim/number in Answer is directly supported by Context; "
                "0.0 = fabricated or contradicts Context). Output ONLY a single float like 0.90.\n\n"
                f"Context:\n{context_text[:2200]}\n\n"
                f"Answer:\n{answer[:900]}\n\n"
                "Score:"
            )
            res = llm_service.generate(
                prompt=judge_prompt,
                model=judge_model,
                temperature=0.0,
                seed=42,
                num_predict=10,
                num_ctx=3072,
            )
            raw = (res.get("response") or "").strip()
            m = re.search(r"(1\.0+|0?\.\d+|1|0)", raw)
            if m:
                faithfulness = max(0.0, min(1.0, float(m.group(1))))
            else:
                faithfulness = fact_f1
        except Exception:
            faithfulness = fact_f1
    elif not answer.strip():
        faithfulness = 0.0

    answer_relevancy = fact_f1
    if embedder is not None and answer.strip():
        try:
            vecs = embedder.encode([question, ground_truth or question, answer], normalize_embeddings=True)
            sim_q = max(0.0, cosine_similarity(vecs[0], vecs[2]))
            sim_gt = max(0.0, cosine_similarity(vecs[1], vecs[2]))
            answer_relevancy = min(1.0, 0.45 * sim_q + 0.35 * sim_gt + 0.20 * fact_f1)
        except Exception:
            answer_relevancy = fact_f1

    return {
        "source_precision_at_k": round(source_precision, 4),
        "context_recall": round(context_recall, 4),
        "faithfulness": round(faithfulness, 4),
        "answer_relevancy": round(answer_relevancy, 4),
        "fact_substring_match": round(fact_match, 4),
        "judge_label": judge_label,
    }
