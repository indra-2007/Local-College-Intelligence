"""
eval_suite/eval_multiturn.py
[B6] Multi-Turn Context & Follow-Up Resolution (12 chains across 7 categories).
Reports per-type n and Wilson 95% CIs (runs averaged per chain first).
Outputs:
  - eval_artifacts/p4_multiturn_context.{csv,md}
"""

from __future__ import annotations

import time
from typing import Any

from eval_suite.eval_common import (
    TraceLogger,
    fact_in_text,
    fmt_bootstrap,
    fmt_wilson,
    write_csv_and_md,
)

MULTITURN_CHAINS: list[dict[str, Any]] = [
    # ── Pronoun follow-up x3 ──────────────────────────────────────────────────
    {
        "id": "MT-01",
        "type": "Pronoun Follow-Up",
        "difficulty": "Easy",
        "role": "faculty",
        "turns": ["What is Mahima Varma's (1RV25CS001) current CGPA?", "What is her attendance in CS233AI?"],
        "expected_facts": ["74"],
        "expected_sources": [],
    },
    {
        "id": "MT-02",
        "type": "Pronoun Follow-Up",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": ["How many students have attendance below 75 in CI234AI?", "Can they appear for SEE under RVCE rules?"],
        "expected_facts": ["75%", "cannot"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "MT-03",
        "type": "Pronoun Follow-Up",
        "difficulty": "Easy",
        "role": "faculty",
        "turns": ["Who is Bharath Rao (1RV25CS002)?", "What is his current CGPA?"],
        "expected_facts": ["8.76"],
        "expected_sources": [],
    },
    # ── Ellipsis x2 ───────────────────────────────────────────────────────────
    {
        "id": "MT-04",
        "type": "Ellipsis",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": ["How many hostellers are in CSE?", "And in Cyber Security?"],
        "expected_facts": ["21"],
        "expected_sources": [],
    },
    {
        "id": "MT-05",
        "type": "Ellipsis",
        "difficulty": "Medium",
        "role": "student",
        "turns": ["What was the average placement package for B.E. CSE in 2025-26?", "And for CSE Data Science?"],
        "expected_facts": ["17.6"],
        "expected_sources": ["placement_2025_26.md"],
    },
    # ── Topic switch x2 ───────────────────────────────────────────────────────
    {
        "id": "MT-06",
        "type": "Topic Switch",
        "difficulty": "Hard",
        "role": "student",
        "turns": ["What topics are covered in Quantum Algorithms and Key Distribution?", "Give for Quantum Computing Essentials also"],
        "expected_facts": ["Superposition", "Bloch sphere"],
        "expected_sources": ["syllabus_quantum.md"],
    },
    {
        "id": "MT-07",
        "type": "Topic Switch",
        "difficulty": "Hard",
        "role": "student",
        "turns": ["What topics are covered in Data Structures and Applications?", "What about Operating Systems?"],
        "expected_facts": ["Scheduling", "Paging"],
        "expected_sources": ["syllabus_os.md"],
    },
    # ── SQL -> SQL follow-up x2 ───────────────────────────────────────────────
    {
        "id": "MT-08",
        "type": "SQL->SQL Follow-Up",
        "difficulty": "Hard",
        "role": "faculty",
        "turns": [
            "How many students are in the AIML department?",
            "How many of them are Hostellers?",
            "What is the average CGPA of those AIML hostellers?",
        ],
        "expected_facts": ["8.62"],
        "expected_sources": [],
    },
    {
        "id": "MT-09",
        "type": "SQL->SQL Follow-Up",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": [
            "What is the average Total CIE Marks for the AIML branch?",
            "How many AIML students scored above 85 total marks in CIE?",
        ],
        "expected_facts": ["14"],
        "expected_sources": [],
    },
    # ── RAG -> SQL x1 ─────────────────────────────────────────────────────────
    {
        "id": "MT-10",
        "type": "RAG->SQL Carry-Over",
        "difficulty": "Medium",
        "role": "faculty",
        "turns": [
            "What are the average and maximum CSE placement packages in 2025-26?",
            "How many active students have CGPA >= 8.5?",
        ],
        "expected_facts": ["101"],
        "expected_sources": [],
    },
    # ── Correction x1 ─────────────────────────────────────────────────────────
    {
        "id": "MT-11",
        "type": "Correction",
        "difficulty": "Hard",
        "role": "faculty",
        "turns": [
            "How many students are in CSE?",
            "Sorry, I meant the AIML department, not CSE.",
        ],
        "expected_facts": ["50"],
        "expected_sources": [],
    },
    # ── No-history control x1 ─────────────────────────────────────────────────
    {
        "id": "MT-12",
        "type": "No-History Control",
        "difficulty": "Easy",
        "role": "student",
        "turns": [
            "How many students opted for the college bus?",
            "How many total credits are in Semester III of the CSE AIML 2025 scheme?",
        ],
        "expected_facts": ["22 credits"],
        "expected_sources": ["scheme_ci_sem3_sem4.md"],
    },
]


def _check_facts(answer: str, facts: list[str]) -> bool:
    return all(fact_in_text(f, answer) for f in facts)


def run_p4(runs: int = 3, trace: TraceLogger | None = None) -> dict[str, Any]:
    import backend.hybrid as hybrid
    import backend.llm_service as llm_service

    per_chain: dict[str, dict[str, list[float]]] = {
        c["id"]: {"stateless": [], "rewritten": [], "overhead": []}
        for c in MULTITURN_CHAINS
    }

    for run_idx in range(1, runs + 1):
        for chain in MULTITURN_CHAINS:
            cid = chain["id"]
            role = chain["role"]
            turns = chain["turns"]
            history: list[dict[str, str]] = []
            for prev_q in turns[:-1]:
                prev_res = hybrid.ask(prev_q, role, history=history or None)
                history.append({"role": "user", "content": prev_q})
                history.append({"role": "assistant", "content": prev_res["answer"]})

            final_q = turns[-1]

            t0 = time.perf_counter()
            s_res = hybrid.ask(final_q, role, history=None)
            s_ms = (time.perf_counter() - t0) * 1000.0
            s_ok = 1.0 if _check_facts(s_res["answer"], chain["expected_facts"]) else 0.0

            t0 = time.perf_counter()
            rewritten_q = llm_service.contextualize_search_query(final_q, history)
            r_res = hybrid.ask(final_q, role, history=history)
            r_ms = (time.perf_counter() - t0) * 1000.0
            r_ok = 1.0 if _check_facts(r_res["answer"], chain["expected_facts"]) else 0.0

            hist_tokens_est = len(llm_service.format_history(history, max_turns=6)) / 4.0
            per_chain[cid]["stateless"].append(s_ok)
            per_chain[cid]["rewritten"].append(r_ok)
            per_chain[cid]["overhead"].append(hist_tokens_est)

            if trace:
                trace.log({
                    "stage": "P4_multiturn",
                    "run": run_idx,
                    "chain_id": cid,
                    "chain_type": chain["type"],
                    "difficulty": chain["difficulty"],
                    "turns": turns,
                    "rewritten_query": rewritten_q,
                    "route": r_res.get("route"),
                    "sql": r_res.get("sql_query"),
                    "sql_error": r_res.get("sql_error"),
                    "retrieved_sources": [s["source"] for s in r_res.get("doc_sources", [])],
                    "expected_sources": chain["expected_sources"],
                    "answer_excerpt": (r_res.get("answer") or "")[:300],
                    "stateless_ok": bool(s_ok),
                    "rewritten_ok": bool(r_ok),
                    "history_tokens_est": round(hist_tokens_est, 1),
                    "stateless_ms": round(s_ms, 1),
                    "rewritten_ms": round(r_ms, 1),
                })

    types = list(dict.fromkeys(c["type"] for c in MULTITURN_CHAINS))
    rows: list[list[Any]] = []
    for ctype in types:
        cids = [c["id"] for c in MULTITURN_CHAINS if c["type"] == ctype]
        n_c = len(cids)
        s_pass = sum(sum(per_chain[cid]["stateless"]) / runs for cid in cids)
        r_pass = sum(sum(per_chain[cid]["rewritten"]) / runs for cid in cids)
        ov_vals = [sum(per_chain[cid]["overhead"]) / runs for cid in cids]
        rows.append([
            ctype,
            n_c,
            fmt_wilson(s_pass, n_c),
            fmt_wilson(r_pass, n_c),
            fmt_bootstrap(ov_vals, 0),
        ])

    n_all = len(MULTITURN_CHAINS)
    all_s = sum(sum(per_chain[c["id"]]["stateless"]) / runs for c in MULTITURN_CHAINS)
    all_r = sum(sum(per_chain[c["id"]]["rewritten"]) / runs for c in MULTITURN_CHAINS)
    all_ov = [sum(per_chain[c["id"]]["overhead"]) / runs for c in MULTITURN_CHAINS]
    rows.append([
        "OVERALL",
        n_all,
        fmt_wilson(all_s, n_all),
        fmt_wilson(all_r, n_all),
        fmt_bootstrap(all_ov, 0),
    ])

    write_csv_and_md(
        "p4_multiturn_context",
        ["Chain Type", "N", "Stateless Accuracy (Wilson 95% CI)", "Context-Rewritten Accuracy (Wilson 95% CI)", "History Overhead est. tokens (95% CI)"],
        rows,
        title=f"P4: Multi-Turn Follow-Up Resolution (N={n_all} chains, averaged across {runs} runs)",
    )

    return {
        "status": "ok",
        "runs": runs,
        "n_chains": n_all,
        "stateless_accuracy_pct": round((all_s / n_all) * 100.0, 2),
        "rewritten_accuracy_pct": round((all_r / n_all) * 100.0, 2),
    }
