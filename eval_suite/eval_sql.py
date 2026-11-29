"""
eval_suite/eval_sql.py
[P2] Text-to-SQL Execution Accuracy (EX), Valid SQL Rate & Model Scaling.
Outputs:
  - eval_artifacts/p2_sql_accuracy.{csv,md}
  - eval_artifacts/p2_sql_accuracy.png
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from typing import Any

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    ROOT_DIR,
    TraceLogger,
    fmt_mean_sd,
    mean_sd,
    write_csv_and_md,
)

SQL_BENCHMARK: list[dict[str, str]] = [
    # ── Single-table SELECT (Easy) ────────────────────────────────────────────
    {
        "id": "SQL-S1",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "question": "How many students are in the AIML department?",
        "gold_sql": "SELECT COUNT(*) FROM students_all_200 WHERE department_code = 'CI';",
    },
    {
        "id": "SQL-S2",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "question": "How many CSE students are hostellers?",
        "gold_sql": "SELECT COUNT(*) FROM students_all_200 WHERE department_code = 'CS' AND hostel_status = 'Hosteller';",
    },
    {
        "id": "SQL-S3",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "question": "How many students have attendance below 75 in CI234AI?",
        "gold_sql": "SELECT COUNT(*) FROM attendance_ci234ai WHERE attendance__ < 75;",
    },
    {
        "id": "SQL-S4",
        "category": "Single-Table SELECT",
        "difficulty": "Easy",
        "question": "What is the average Total CIE Marks for the AIML branch?",
        "gold_sql": "SELECT AVG(total_cie_marks) FROM cie_marks_200_students WHERE branch = 'AIML';",
    },
    # ── Multi-table JOIN (Medium) ─────────────────────────────────────────────
    {
        "id": "SQL-J1",
        "category": "Multi-Table JOIN",
        "difficulty": "Medium",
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
        "question": "Count students by department_code in students_all_200.",
        "gold_sql": "SELECT department_code, COUNT(*) FROM students_all_200 GROUP BY department_code;",
    },
    {
        "id": "SQL-G2",
        "category": "GROUP BY Aggregation",
        "difficulty": "Medium",
        "question": "Show the average Total CIE Marks for each branch in cie_marks_200_students.",
        "gold_sql": "SELECT branch, AVG(total_cie_marks) FROM cie_marks_200_students GROUP BY branch;",
    },
    {
        "id": "SQL-G3",
        "category": "GROUP BY Aggregation",
        "difficulty": "Medium",
        "question": "Count students by admission_type in students_all_200.",
        "gold_sql": "SELECT admission_type, COUNT(*) FROM students_all_200 GROUP BY admission_type;",
    },
    # ── Hard Multi-Table & Nested Subquery ────────────────────────────────────
    {
        "id": "SQL-H1",
        "category": "Hard Multi-Table & Subquery",
        "difficulty": "Hard",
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
        "question": "Which students in students_all_200 have the highest current_cgpa in each section (A and B)?",
        "gold_sql": (
            "SELECT section, student_name, current_cgpa FROM students_all_200 s1 "
            "WHERE current_cgpa = (SELECT MAX(current_cgpa) FROM students_all_200 s2 WHERE s2.section = s1.section);"
        ),
    },
]


def _normalize_result_set(rows: list[tuple[Any, ...]]) -> set[tuple[str, ...]]:
    norm = set()
    for r in rows:
        cells = []
        for v in r:
            if isinstance(v, float):
                cells.append(f"{v:.2f}")
            elif isinstance(v, int):
                cells.append(f"{float(v):.2f}")
            else:
                cells.append(str(v).strip().lower())
        norm.add(tuple(sorted(cells)))
    return norm


def _results_match(gold_rows: list[tuple[Any, ...]], pred_dicts: list[dict[str, Any]]) -> bool:
    if not pred_dicts and not gold_rows:
        return True
    if not pred_dicts or not gold_rows:
        return False
    pred_rows = [tuple(d.values()) for d in pred_dicts]
    g_set = _normalize_result_set(gold_rows)
    p_set = _normalize_result_set(pred_rows)
    if g_set == p_set:
        return True
    # Also allow superset of columns if single-row scalar matches
    if len(gold_rows) == 1 and len(gold_rows[0]) == 1 and len(pred_rows) == 1:
        g_val = list(g_set)[0][0]
        if g_val in list(p_set)[0]:
            return True
    # Allow extra/superset columns when row count matches and all gold cell values appear in each predicted row
    if len(g_set) == len(p_set):
        g_sorted = sorted(g_set)
        p_sorted = sorted(p_set)
        if all(set(gr).issubset(set(pr)) for gr, pr in zip(g_sorted, p_sorted)):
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
            res = llm_service.generate(prompt=prompt, model=model, temperature=0.0, num_predict=25, num_ctx=1024)
            raw = (res.get("response") or "").strip()
            if re.search(r'\{\s*"route"\s*:\s*"(SQL_ONLY|RAG_ONLY|HYBRID)"\s*\}', raw):
                ok += 1
        except Exception:
            pass
    return (ok / len(prompts)) * 100.0


def _plot_p2(rows: list[list[Any]]) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return

    labels = [f"{r[0]}\n({r[1]})" for r in rows]
    ex_vals = [float(str(r[3]).split("%")[0]) for r in rows]
    valid_vals = [float(str(r[2]).split("%")[0]) for r in rows]

    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(9, 4.6))
    ax.bar([i - 0.18 for i in x], valid_vals, width=0.36, label="Valid SQL Rate (%)", color="#38bdf8")
    ax.bar([i + 0.18 for i in x], ex_vals, width=0.36, label="Execution Accuracy EX (%)", color="#10b981")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, rotation=15, ha="right")
    ax.set_ylim(0, 110)
    ax.set_ylabel("Percentage (%)")
    ax.set_title("P2: Text-to-SQL Valid Rate & Execution Accuracy")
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

    tables, schema = hybrid._get_schema()
    conn = sqlite3.connect(DB_PATH)
    gold_cache = {item["id"]: conn.execute(item["gold_sql"]).fetchall() for item in SQL_BENCHMARK}
    conn.close()

    summary_rows: list[list[Any]] = []
    overall_ex_list: list[float] = []

    for model in installed:
        json_comp = _test_json_router_compliance(model)
        by_cat: dict[str, dict[str, list[float]]] = {}
        by_diff: dict[str, dict[str, list[float]]] = {d: {"valid": [], "ex": [], "lat": []} for d in ("Easy", "Medium", "Hard")}
        for item in SQL_BENCHMARK:
            by_cat.setdefault(item["category"], {"valid": [], "ex": [], "syntax_err": [], "lat": []})

        for run_idx in range(1, runs + 1):
            for item in SQL_BENCHMARK:
                t0 = time.perf_counter()
                res = hybrid.run_sql(item["question"], "faculty", tables, schema, model=model)
                dt_ms = (time.perf_counter() - t0) * 1000.0

                is_valid = 100.0 if res.get("error") is None else 0.0
                is_syntax_err = 100.0 if res.get("error") is not None else 0.0
                is_ex = 100.0 if (is_valid and _results_match(gold_cache[item["id"]], res.get("result") or [])) else 0.0

                cat_d = by_cat[item["category"]]
                cat_d["valid"].append(is_valid)
                cat_d["ex"].append(is_ex)
                cat_d["syntax_err"].append(is_syntax_err)
                cat_d["lat"].append(dt_ms)
                diff_d = by_diff[item.get("difficulty", "Medium")]
                diff_d["valid"].append(is_valid)
                diff_d["ex"].append(is_ex)
                diff_d["lat"].append(dt_ms)
                overall_ex_list.append(is_ex)

                if trace:
                    trace.log({
                        "stage": "P2_sql",
                        "run": run_idx,
                        "model": model,
                        "qid": item["id"],
                        "category": item["category"],
                        "question": item["question"],
                        "generated_sql": res.get("sql"),
                        "sql_error": res.get("error"),
                        "valid_sql": bool(is_valid),
                        "execution_match": bool(is_ex),
                        "latency_ms": round(dt_ms, 1),
                    })

        for cat, d in by_cat.items():
            summary_rows.append([
                model,
                cat,
                fmt_mean_sd(d["valid"], 1, pct=True),
                fmt_mean_sd(d["ex"], 1, pct=True),
                fmt_mean_sd(d["syntax_err"], 1, pct=True),
                f"{json_comp:.1f}%",
                fmt_mean_sd(d["lat"], 0),
            ])

    write_csv_and_md(
        "p2_sql_accuracy",
        [
            "Model",
            "Query Category",
            "Valid SQL Rate",
            "Execution Accuracy (EX)",
            "SQL Error Rate",
            "JSON Router Compliance",
            "Latency (ms)",
        ],
        summary_rows,
        title=f"P2: Text-to-SQL Execution Accuracy & Model Scaling ({runs} runs)",
    )
    diff_lines = [
        "",
        "### P2: SQL Execution Accuracy by Difficulty Tier",
        "",
        "| Difficulty | Valid SQL Rate | Execution Accuracy (EX) | Latency (ms) |",
        "| --- | --- | --- | --- |",
    ]
    for d in ("Easy", "Medium", "Hard"):
        dd = by_diff[d]
        diff_lines.append(
            f"| {d} | {fmt_mean_sd(dd['valid'], 1, pct=True)} | "
            f"{fmt_mean_sd(dd['ex'], 1, pct=True)} | {fmt_mean_sd(dd['lat'], 0)} |"
        )
    with open(os.path.join(ARTIFACTS_DIR, "p2_sql_accuracy.md"), "a", encoding="utf-8") as mf:
        mf.write("\n".join(diff_lines) + "\n")
    _plot_p2(summary_rows)

    ex_mu, _ = mean_sd(overall_ex_list)
    return {
        "status": "ok",
        "runs": runs,
        "models_tested": installed,
        "overall_execution_accuracy_pct": round(ex_mu, 2),
    }
