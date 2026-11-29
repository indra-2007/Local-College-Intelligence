"""
eval_suite/eval_multiturn.py
[P4] Multi-Turn Context & Follow-Up Resolution (Stateless vs Context-Rewritten).
Outputs:
  - eval_artifacts/p4_multiturn_context.{csv,md}
"""

from __future__ import annotations

import time
from typing import Any

from eval_suite.eval_common import (
    TraceLogger,
    fmt_mean_sd,
    mean_sd,
    normalize_text,
    write_csv_and_md,
)

MULTITURN_CHAINS: list[dict[str, Any]] = [
    {
        "id": "MT-01",
        "type": "Pronoun Resolution (SQL -> SQL)",
        "difficulty": "Easy",
        "role": "faculty",
        "turns": ["What is Mahima Varma's (1RV25CS001) current CGPA?", "What is her attendance in CS233AI?"],
        "expected_facts": ["74"],
    },
    {
        "id": "MT-02",
        "type": "Cross-Domain Carry-Over (SQL -> RAG)",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": ["How many students have attendance below 75 in CI234AI?", "Can they appear for SEE under RVCE rules?"],
        "expected_facts": ["75%", "cannot"],
    },
    {
        "id": "MT-03",
        "type": "Topic Switch (RAG -> RAG)",
        "difficulty": "Hard",
        "role": "student",
        "turns": ["What is covered in Quantum Algorithms and Key Distribution?", "Give for Quantum Computing Essentials also"],
        "expected_facts": ["CS236AT"],
    },
    {
        "id": "MT-04",
        "type": "Cross-Domain Carry-Over (RAG -> SQL)",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": ["What are the average and maximum CSE placement packages in 2025-26?", "How many active students have CGPA >= 8.5 for that?"],
        "expected_facts": ["101"],
    },
    {
        "id": "MT-05",
        "type": "3-Turn Entity Carry-Over (SQL -> SQL -> SQL)",
        "difficulty": "Hard",
        "role": "faculty",
        "turns": [
            "How many students are in the AIML department?",
            "How many of them are Hostellers?",
            "What is the average CGPA of those AIML hostellers?",
        ],
        "expected_facts": ["8.62"],
    },
]


def _check_facts(answer: str, facts: list[str]) -> bool:
    low = normalize_text(answer)
    return all(normalize_text(f) in low for f in facts)


def run_p4(runs: int = 3, trace: TraceLogger | None = None) -> dict[str, Any]:
    import backend.hybrid as hybrid
    import backend.llm_service as llm_service

    stateless_acc: list[float] = []
    rewritten_acc: list[float] = []
    stateless_lat: list[float] = []
    rewritten_lat: list[float] = []
    overhead_chars: list[float] = []

    by_type: dict[str, dict[str, list[float]]] = {
        c["type"]: {"stateless": [], "rewritten": [], "overhead_tok": []}
        for c in MULTITURN_CHAINS
    }

    for run_idx in range(1, runs + 1):
        for chain in MULTITURN_CHAINS:
            role = chain["role"]
            turns = chain["turns"]
            history: list[dict[str, str]] = []
            for prev_q in turns[:-1]:
                prev_res = hybrid.ask(prev_q, role, history=history or None)
                history.append({"role": "user", "content": prev_q})
                history.append({"role": "assistant", "content": prev_res["answer"]})

            final_q = turns[-1]

            # 1. Stateless final turn (no history)
            t0 = time.perf_counter()
            s_res = hybrid.ask(final_q, role, history=None)
            s_ms = (time.perf_counter() - t0) * 1000.0
            s_ok = 100.0 if _check_facts(s_res["answer"], chain["expected_facts"]) else 0.0
            stateless_acc.append(s_ok)
            stateless_lat.append(s_ms)
            by_type[chain["type"]]["stateless"].append(s_ok)

            # 2. Context-Rewritten final turn (with history)
            t0 = time.perf_counter()
            rewritten_q = llm_service.contextualize_search_query(final_q, history)
            r_res = hybrid.ask(final_q, role, history=history)
            r_ms = (time.perf_counter() - t0) * 1000.0
            r_ok = 100.0 if _check_facts(r_res["answer"], chain["expected_facts"]) else 0.0
            rewritten_acc.append(r_ok)
            rewritten_lat.append(r_ms)
            by_type[chain["type"]]["rewritten"].append(r_ok)

            hist_tokens_est = len(llm_service.format_history(history, max_turns=6)) / 4.0
            overhead_chars.append(hist_tokens_est)
            by_type[chain["type"]]["overhead_tok"].append(hist_tokens_est)

            if trace:
                trace.log({
                    "stage": "P4_multiturn",
                    "run": run_idx,
                    "chain_id": chain["id"],
                    "chain_type": chain["type"],
                    "difficulty": chain.get("difficulty", "Medium"),
                    "turns": turns,
                    "rewritten_query": rewritten_q,
                    "stateless_ok": bool(s_ok),
                    "rewritten_ok": bool(r_ok),
                    "history_tokens_est": round(hist_tokens_est, 1),
                    "stateless_ms": round(s_ms, 1),
                    "rewritten_ms": round(r_ms, 1),
                })

    diff_map = {c["type"]: c.get("difficulty", "Medium") for c in MULTITURN_CHAINS}
    rows: list[list[Any]] = []
    for ctype, d in by_type.items():
        rows.append([
            ctype,
            diff_map.get(ctype, "Medium"),
            fmt_mean_sd(d["stateless"], 1, pct=True),
            fmt_mean_sd(d["rewritten"], 1, pct=True),
            fmt_mean_sd(d["overhead_tok"], 0),
        ])
    rows.append([
        "OVERALL",
        "All",
        fmt_mean_sd(stateless_acc, 1, pct=True),
        fmt_mean_sd(rewritten_acc, 1, pct=True),
        fmt_mean_sd(overhead_chars, 0),
    ])

    write_csv_and_md(
        "p4_multiturn_context",
        ["Chain Type", "Difficulty", "Stateless Accuracy", "Context-Rewritten Accuracy", "History Overhead (est. tokens)"],
        rows,
        title=f"P4: Multi-Turn Follow-Up Resolution ({runs} runs)",
    )

    s_mu, _ = mean_sd(stateless_acc)
    r_mu, _ = mean_sd(rewritten_acc)
    return {
        "status": "ok",
        "runs": runs,
        "stateless_accuracy_pct": round(s_mu, 2),
        "rewritten_accuracy_pct": round(r_mu, 2),
    }
