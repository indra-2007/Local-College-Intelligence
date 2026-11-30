"""
eval_suite/eval_sql.py
[B5] Text-to-SQL Execution Accuracy (strict_match & lenient_match) on Dev (13q)
and Held-Out (30q) sets, with Wilson 95% CIs over questions.
Outputs:
  - eval_artifacts/p2_sql_accuracy.{csv,md}
  - eval_artifacts/p2_sql_accuracy.png
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter
from typing import Any

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    ROOT_DIR,
    TraceLogger,
    fmt_bootstrap,
    fmt_wilson,
    write_csv_and_md,
)

HELDOUT_PATH = os.path.join(ROOT_DIR, "eval_suite", "data", "sql_heldout.json")

SQL_BENCHMARK: list[dict[str, Any]] = [
    # ── Single-table SELECT (Easy) ────────────────────────────────────────────
    {
        "id": "SQL-S1",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "order_sensitive": False,
        "question": "How many students are in the AIML department?",
        "gold_sql": "SELECT COUNT(*) FROM students_all_200 WHERE department_code = 'CI';",
    },
    {
        "id": "SQL-S2",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "order_sensitive": False,
        "question": "How many CSE students are hostellers?",
        "gold_sql": "SELECT COUNT(*) FROM students_all_200 WHERE department_code = 'CS' AND hostel_status = 'Hosteller';",
    },
    {
        "id": "SQL-S3",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "order_sensitive": False,
        "question": "How many students have attendance below 75 in CI234AI?",
        "gold_sql": "SELECT COUNT(*) FROM attendance_ci234ai WHERE attendance__ < 75;",
    },
    {
        "id": "SQL-S4",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "order_sensitive": False,
        "question": "What is the average Total CIE Marks for the AIML branch?",
        "gold_sql": "SELECT AVG(total_cie_marks) FROM cie_marks_200_students WHERE branch = 'AIML';",
    },
    # ── Multi-table JOIN (Medium) ─────────────────────────────────────────────
    {
        "id": "SQL-J1",
        "category": "Multi-Table JOIN",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "List Mahima Varma's (1RV25CS001) CGPA and attendance in each course across all 5 courses.",
        "gold_sql": (
            "SELECT s.student_name, s.current_cgpa, a.course_name, a.attendance__ "
            "FROM students_all_200 s JOIN ("
            "SELECT usn, course_name, attendance__ FROM attendance_ci234ai UNION ALL "
            "SELECT usn, course_name, attendance__ FROM attendance_cs233ai UNION ALL "
            "SELECT usn, course_name, attendance__ FROM attendance_cs235at UNION ALL "
            "SELECT usn, course_name, attendance__ FROM attendance_cs236at UNION ALL "
            "SELECT usn, course_name, attendance__ FROM attendance_ma231tf"
            ") a ON s.usn = a.usn WHERE s.usn = '1RV25CS001';"
        ),
    },
    {
        "id": "SQL-J2",
        "category": "Multi-Table JOIN",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "How many AIML department students have attendance below 80 in CS235AT?",
        "gold_sql": (
            "SELECT COUNT(*) FROM students_all_200 s "
            "JOIN attendance_cs235at a ON s.usn = a.usn "
            "WHERE s.department_code = 'CI' AND a.attendance__ < 80;"
        ),
    },
    {
        "id": "SQL-J3",
        "category": "Multi-Table JOIN",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "How many hosteller students have attendance below 75 in CS233AI?",
        "gold_sql": (
            "SELECT COUNT(*) FROM students_all_200 s "
            "JOIN attendance_cs233ai a ON s.usn = a.usn "
            "WHERE s.hostel_status = 'Hosteller' AND a.attendance__ < 75;"
        ),
    },
    # ── GROUP BY Aggregations (Medium) ────────────────────────────────────────
    {
        "id": "SQL-G1",
        "category": "GROUP BY Aggregation",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "Count students by department_code in students_all_200.",
        "gold_sql": "SELECT department_code, COUNT(*) FROM students_all_200 GROUP BY department_code;",
    },
    {
        "id": "SQL-G2",
        "category": "GROUP BY Aggregation",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "Show the average Total CIE Marks for each branch in cie_marks_200_students.",
        "gold_sql": "SELECT branch, AVG(total_cie_marks) FROM cie_marks_200_students GROUP BY branch;",
    },
    {
        "id": "SQL-G3",
        "category": "GROUP BY Aggregation",
        "difficulty": "Medium",
        "order_sensitive": False,
        "question": "Count students by admission_type in students_all_200.",
        "gold_sql": "SELECT admission_type, COUNT(*) FROM students_all_200 GROUP BY admission_type;",
    },
    # ── Hard Multi-Table & Nested Subquery ────────────────────────────────────
    {
        "id": "SQL-H1",
        "category": "Hard Multi-Table & Subquery",
        "difficulty": "Hard",
        "order_sensitive": False,
        "question": "Find students who have attendance below 75 in more than one course across all 5 attendance tables, showing their USN, student name, and number of courses below 75.",
        "gold_sql": (
            "SELECT s.usn, s.student_name, COUNT(*) AS failed_courses "
            "FROM students_all_200 s JOIN ("
            "SELECT usn, attendance__ FROM attendance_ci234ai UNION ALL "
            "SELECT usn, attendance__ FROM attendance_cs233ai UNION ALL "
            "SELECT usn, attendance__ FROM attendance_cs235at UNION ALL "
            "SELECT usn, attendance__ FROM attendance_cs236at UNION ALL "
            "SELECT usn, attendance__ FROM attendance_ma231tf"
            ") a ON s.usn = a.usn WHERE a.attendance__ < 75 "
            "GROUP BY s.usn, s.student_name HAVING COUNT(*) > 1;"
        ),
    },
    {
        "id": "SQL-H2",
        "category": "Hard Multi-Table & Subquery",
        "difficulty": "Hard",
        "order_sensitive": False,
        "question": "For each department_code in students_all_200, calculate the percentage of students who are Hostellers rounded to 1 decimal place.",
        "gold_sql": (
            "SELECT department_code, "
            "ROUND(SUM(CASE WHEN hostel_status = 'Hosteller' THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1) "
            "FROM students_all_200 GROUP BY department_code;"
        ),
    },
    {
        "id": "SQL-H3",
        "category": "Hard Multi-Table & Subquery",
        "difficulty": "Hard",
        "order_sensitive": False,
        "question": "Which students in students_all_200 have the highest current_cgpa in each section (A and B)? Return all students tied for the highest.",
        "gold_sql": (
            "SELECT section, student_name, current_cgpa FROM students_all_200 s1 "
            "WHERE current_cgpa = (SELECT MAX(current_cgpa) FROM students_all_200 s2 WHERE s2.section = s1.section);"
        ),
    },
]


def _norm_val(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1.00" if v else "0.00"
    if isinstance(v, (int, float)):
        return f"{float(v):.2f}"
    return str(v).strip().lower()


def strict_match(
    gold_cols: list[str],
    gold_rows: list[tuple[Any, ...]],
    pred_dicts: list[dict[str, Any]],
    order_sensitive: bool = False,
) -> bool:
    """
    Strict execution comparator:
      - equal row counts
      - every named gold column must exist in predicted columns (extra pred cols ignored;
        single/aggregate expressions match positionally if pred has matching unnamed/aliased agg col)
      - exact multiset (Counter) match, or exact ordered list match if order_sensitive=True
    """
    if len(gold_rows) != len(pred_dicts):
        return False
    if not gold_rows and not pred_dicts:
        return True

    pred_cols_raw = list(pred_dicts[0].keys())
    pred_cols_low = [c.lower() for c in pred_cols_raw]

    col_indices: list[int] = []
    for gi, gc in enumerate(gold_cols):
        gc_low = gc.lower()
        is_expr = any(op in gc_low for op in ("(", ")", "*", "+", "-", "/"))
        if gc_low in pred_cols_low:
            col_indices.append(pred_cols_low.index(gc_low))
        elif is_expr:
            # Map aggregate/expression column by matching position or first remaining agg-like col
            if gi < len(pred_cols_raw):
                col_indices.append(gi)
            else:
                return False
        else:
            return False

    gold_tuples = [tuple(_norm_val(v) for v in row) for row in gold_rows]
    pred_tuples = []
    for d in pred_dicts:
        vals = list(d.values())
        pred_tuples.append(tuple(_norm_val(vals[idx]) for idx in col_indices))

    if order_sensitive:
        return gold_tuples == pred_tuples
    return Counter(gold_tuples) == Counter(pred_tuples)


def _normalize_result_set_lenient(rows: list[tuple[Any, ...]]) -> set[tuple[str, ...]]:
    norm = set()
    for r in rows:
        norm.add(tuple(sorted(_norm_val(v) for v in r)))
    return norm


def _results_match_lenient(gold_rows: list[tuple[Any, ...]], pred_dicts: list[dict[str, Any]]) -> bool:
    if not pred_dicts and not gold_rows:
        return True
    if not pred_dicts or not gold_rows:
        return False
    pred_rows = [tuple(d.values()) for d in pred_dicts]
    g_set = _normalize_result_set_lenient(gold_rows)
    p_set = _normalize_result_set_lenient(pred_rows)
    if g_set == p_set:
        return True
    if len(gold_rows) == 1 and len(gold_rows[0]) == 1 and len(pred_rows) == 1:
        g_val = list(g_set)[0][0]
        if g_val in list(p_set)[0]:
            return True
    if len(g_set) == len(p_set):
        if all(set(gr).issubset(set(pr)) for gr, pr in zip(sorted(g_set), sorted(p_set))):
            return True
    return False


def _test_json_router_compliance(model: str) -> float:
    import backend.llm_service as llm_service
    prompts = [
        "Explain the grading policy in RVCE.",
        "Count active students with CGPA above 8.5.",
        "Which students fail the 85% attendance requirement?",
    ]
    ok = 0
    for q in prompts:
        prompt = (
            "/no_think Classify the question. Return ONLY JSON with one key 'route': "
            "'SQL_ONLY', 'RAG_ONLY', or 'HYBRID'.\nQuestion: " + q + "\nJSON:"
        )
        try:
            res = llm_service.generate(prompt=prompt, model=model, temperature=0.0, seed=42, num_predict=25, num_ctx=1024)
            raw = (res.get("response") or "").strip()
            if re.search(r'\{\s*"route"\s*:\s*"(SQL_ONLY|RAG_ONLY|HYBRID)"\s*\}', raw):
                ok += 1
        except Exception:
            pass
    return (ok / len(prompts)) * 100.0


def _eval_dataset(
    dataset: list[dict[str, Any]],
    model: str,
    runs: int,
    tables: list[str],
    schema: str,
    gold_cache: dict[str, tuple[list[str], list[tuple[Any, ...]]]],
    stage_name: str,
    trace: TraceLogger | None,
) -> dict[str, dict[str, list[float]]]:
    import backend.hybrid as hybrid

    per_q: dict[str, dict[str, list[float]]] = {
        item["id"]: {"valid": [], "strict": [], "lenient": [], "lat": []}
        for item in dataset
    }
    for run_idx in range(1, runs + 1):
        for item in dataset:
            qid = item["id"]
            t0 = time.perf_counter()
            res = hybrid.run_sql(item["question"], item.get("role", "faculty"), tables, schema, model=model)
            dt_ms = (time.perf_counter() - t0) * 1000.0

            is_valid = 1.0 if res.get("error") is None else 0.0
            gold_cols, gold_rows = gold_cache[qid]
            pred_dicts = res.get("result") or []
            is_strict = 1.0 if (is_valid and strict_match(gold_cols, gold_rows, pred_dicts, bool(item.get("order_sensitive")))) else 0.0
            is_lenient = 1.0 if (is_valid and _results_match_lenient(gold_rows, pred_dicts)) else 0.0

            per_q[qid]["valid"].append(is_valid)
            per_q[qid]["strict"].append(is_strict)
            per_q[qid]["lenient"].append(is_lenient)
            per_q[qid]["lat"].append(dt_ms)

            if trace:
                trace.log({
                    "stage": stage_name,
                    "run": run_idx,
                    "model": model,
                    "qid": qid,
                    "category": item.get("category", "Held-Out"),
                    "question": item["question"],
                    "sql": res.get("sql"),
                    "sql_error": res.get("error"),
                    "valid_sql": bool(is_valid),
                    "strict_match": bool(is_strict),
                    "lenient_match": bool(is_lenient),
                    "latency_ms": round(dt_ms, 1),
                })
    return per_q


def _plot_p2(rows: list[list[Any]]) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return

    labels = [f"{r[0]}\n({r[1]})" for r in rows]
    strict_vals = [float(str(r[3]).split("%")[0]) for r in rows]
    lenient_vals = [float(str(r[4]).split("%")[0]) for r in rows]

    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    ax.bar([i - 0.18 for i in x], strict_vals, width=0.36, label="Strict EX (%)", color="#10b981")
    ax.bar([i + 0.18 for i in x], lenient_vals, width=0.36, label="Lenient EX (%)", color="#38bdf8")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, rotation=15, ha="right")
    ax.set_ylim(0, 110)
    ax.set_ylabel("Execution Accuracy (%)")
    ax.set_title("P2: Text-to-SQL Strict vs Lenient Execution Accuracy")
    ax.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(ARTIFACTS_DIR, "p2_sql_accuracy.png"), dpi=160)
    plt.close(fig)


def run_p2(runs: int = 3, trace: TraceLogger | None = None) -> dict[str, Any]:
    import backend.hybrid as hybrid
    import backend.llm_service as llm_service
    from backend.config import DB_PATH

    try:
        installed = [m["name"] for m in llm_service.get_installed_models() if m.get("name")]
    except Exception:
        installed = [llm_service.get_active_model()]
    if not installed:
        installed = [llm_service.get_active_model()]

    with open(HELDOUT_PATH, encoding="utf-8") as f:
        heldout_raw = json.load(f)
    heldout_set = [item for item in heldout_raw if item.get("question", "").strip() and item.get("gold_sql", "").strip()]

    tables, schema = hybrid._get_schema()
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    gold_cache: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
    for item in SQL_BENCHMARK + heldout_set:
        cur = conn.execute(item["gold_sql"])
        cols = [d[0] for d in (cur.description or [])]
        gold_cache[item["id"]] = (cols, cur.fetchall())
    conn.close()

    summary_rows: list[list[Any]] = []
    headline_strict_pct = 0.0
    dev_strict_pct = 0.0

    for model in installed:
        json_comp = _test_json_router_compliance(model)
        dev_pq = _eval_dataset(SQL_BENCHMARK, model, runs, tables, schema, gold_cache, "P2_sql", trace)
        ho_pq = _eval_dataset(heldout_set, model, runs, tables, schema, gold_cache, "P2_sql_heldout", trace)

        # Held-Out HEADLINE row
        ho_ids = [it["id"] for it in heldout_set]
        ho_val = sum(sum(ho_pq[q]["valid"]) / runs for q in ho_ids)
        ho_str = sum(sum(ho_pq[q]["strict"]) / runs for q in ho_ids)
        ho_len = sum(sum(ho_pq[q]["lenient"]) / runs for q in ho_ids)
        ho_lat = [sum(ho_pq[q]["lat"]) / runs for q in ho_ids]
        headline_strict_pct = round((ho_str / len(ho_ids)) * 100.0, 2) if ho_ids else 0.0
        summary_rows.append([
            model,
            f"Held-Out Set (HEADLINE, N={len(ho_ids)})",
            fmt_wilson(ho_val, len(ho_ids)),
            fmt_wilson(ho_str, len(ho_ids)),
            fmt_wilson(ho_len, len(ho_ids)),
            f"{json_comp:.1f}%",
            fmt_bootstrap(ho_lat, 0),
        ])

        # Dev Set overall row
        dev_ids = [it["id"] for it in SQL_BENCHMARK]
        dev_val = sum(sum(dev_pq[q]["valid"]) / runs for q in dev_ids)
        dev_str = sum(sum(dev_pq[q]["strict"]) / runs for q in dev_ids)
        dev_len = sum(sum(dev_pq[q]["lenient"]) / runs for q in dev_ids)
        dev_lat = [sum(dev_pq[q]["lat"]) / runs for q in dev_ids]
        dev_strict_pct = round((dev_str / len(dev_ids)) * 100.0, 2) if dev_ids else 0.0
        summary_rows.append([
            model,
            f"Dev Set Overall (N={len(dev_ids)})",
            fmt_wilson(dev_val, len(dev_ids)),
            fmt_wilson(dev_str, len(dev_ids)),
            fmt_wilson(dev_len, len(dev_ids)),
            f"{json_comp:.1f}%",
            fmt_bootstrap(dev_lat, 0),
        ])

        # Dev Set by category
        cats = list(dict.fromkeys(it["category"] for it in SQL_BENCHMARK))
        for cat in cats:
            c_ids = [it["id"] for it in SQL_BENCHMARK if it["category"] == cat]
            c_val = sum(sum(dev_pq[q]["valid"]) / runs for q in c_ids)
            c_str = sum(sum(dev_pq[q]["strict"]) / runs for q in c_ids)
            c_len = sum(sum(dev_pq[q]["lenient"]) / runs for q in c_ids)
            c_lat = [sum(dev_pq[q]["lat"]) / runs for q in c_ids]
            summary_rows.append([
                model,
                f"Dev: {cat} (N={len(c_ids)})",
                fmt_wilson(c_val, len(c_ids)),
                fmt_wilson(c_str, len(c_ids)),
                fmt_wilson(c_len, len(c_ids)),
                f"{json_comp:.1f}%",
                fmt_bootstrap(c_lat, 0),
            ])

    write_csv_and_md(
        "p2_sql_accuracy",
        [
            "Model",
            "Split / Category",
            "Valid SQL Rate (Wilson 95% CI)",
            "Strict EX (HEADLINE, Wilson 95% CI)",
            "Lenient EX (Wilson 95% CI)",
            "JSON Router Compliance",
            "Latency ms (95% CI)",
        ],
        summary_rows,
        title=f"P2: Text-to-SQL Execution Accuracy — Held-Out (N={len(heldout_set)}) & Dev (N={len(SQL_BENCHMARK)}, {runs} runs, temp=0, seed=42)",
    )
    _plot_p2(summary_rows)

    return {
        "status": "ok",
        "runs": runs,
        "models_tested": installed,
        "heldout_n": len(heldout_set),
        "dev_n": len(SQL_BENCHMARK),
        "heldout_strict_ex_pct": headline_strict_pct,
        "dev_strict_ex_pct": dev_strict_pct,
    }
