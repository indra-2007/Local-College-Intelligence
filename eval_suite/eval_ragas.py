"""
eval_suite/eval_ragas.py
[P1] Hybrid Routing & End-to-End RAGAS Quality + Chunking/Top-K Ablation.
Outputs:
  - eval_artifacts/p1_ragas_summary.{csv,md}
  - eval_artifacts/p1_ablation_chunk_topk.{csv,md}
  - eval_artifacts/p1_ragas_ablation.png
"""

from __future__ import annotations

import os
import re
import time
from typing import Any

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    ROOT_DIR,
    TraceLogger,
    fmt_mean_sd,
    judge_ragas_metrics,
    mean_sd,
    write_csv_and_md,
)

GOLDEN_DATASET: list[dict[str, Any]] = [
    # ── RAG_ONLY ──────────────────────────────────────────────────────────────
    {
        "id": "RAG-01",
        "category": "RAG_ONLY",
        "difficulty": "Easy",
        "role": "student",
        "question": "What is the minimum attendance required to appear for SEE, and what is the condonation limit?",
        "ground_truth": "Minimum attendance is 85% in each course; Principal may condone up to 10 percentage points down to 75% for documented serious medical or approved activities.",
        "expected_facts": ["85%", "75%"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "RAG-02",
        "category": "RAG_ONLY",
        "difficulty": "Easy",
        "role": "student",
        "question": "What are the average and maximum placement salary packages for B.E. CSE in 2025-26?",
        "ground_truth": "For B.E. CSE (CS), average salary is 20.32 LPA and maximum salary is 67 LPA.",
        "expected_facts": ["20.32", "67"],
        "expected_sources": ["placement_2025_26.md"],
    },
    {
        "id": "RAG-03",
        "category": "RAG_ONLY",
        "difficulty": "Medium",
        "role": "student",
        "question": "What is the permitted team size and CS cluster composition for Semester III Experiential Learning?",
        "ground_truth": "Teams comprise 4-5 students from at least two programmes; CS cluster permits 3 CS + 2 CI (max 107 teams), 2 CS + 1 CD + 1 CY, etc.",
        "expected_facts": ["4", "5", "3 CS"],
        "expected_sources": ["el_team_rules.md"],
    },
    {
        "id": "RAG-04",
        "category": "RAG_ONLY",
        "difficulty": "Easy",
        "role": "student",
        "question": "How many total credits are in Semester III of the CSE AIML 2025 scheme?",
        "ground_truth": "Semester III totals 22 credits.",
        "expected_facts": ["22"],
        "expected_sources": ["scheme_ci_sem3_sem4.md"],
    },
    {
        "id": "RAG-H3",
        "category": "RAG_ONLY",
        "difficulty": "Hard",
        "role": "student",
        "question": "Compare the course code for Applied Design Thinking Lab in the timetable versus the CSE AIML scheme, and state how many credits it carries.",
        "ground_truth": "The timetable uses CS238DL whereas the scheme uses CI238DL, carrying 1 credit.",
        "expected_facts": ["CS238DL", "CI238DL", "1"],
        "expected_sources": ["scheme_ci_sem3_sem4.md"],
    },
    # ── SQL_ONLY ──────────────────────────────────────────────────────────────
    {
        "id": "SQL-01",
        "category": "SQL_ONLY",
        "difficulty": "Easy",
        "role": "faculty",
        "question": "How many students are in the AIML department?",
        "ground_truth": "There are 50 students in the AIML (CI) department.",
        "expected_facts": ["50"],
        "expected_sources": [],
    },
    {
        "id": "SQL-02",
        "category": "SQL_ONLY",
        "difficulty": "Easy",
        "role": "faculty",
        "question": "How many CSE students are hostellers?",
        "ground_truth": "There are 29 CSE (CS) students with Hosteller status.",
        "expected_facts": ["29"],
        "expected_sources": [],
    },
    {
        "id": "SQL-03",
        "category": "SQL_ONLY",
        "difficulty": "Easy",
        "role": "faculty",
        "question": "How many students have attendance below 75 in CI234AI?",
        "ground_truth": "7 students have attendance below 75% in CI234AI.",
        "expected_facts": ["7"],
        "expected_sources": [],
    },
    {
        "id": "SQL-04",
        "category": "SQL_ONLY",
        "difficulty": "Medium",
        "role": "faculty",
        "question": "What is the average Total CIE Marks for the AIML branch?",
        "ground_truth": "The average Total CIE Marks for AIML is 80.28.",
        "expected_facts": ["80.28"],
        "expected_sources": [],
    },
    # ── HYBRID ────────────────────────────────────────────────────────────────
    {
        "id": "HYB-01",
        "category": "HYBRID",
        "difficulty": "Medium",
        "role": "faculty",
        "question": "Look up student Mahima Varma (1RV25CS001). What is her CGPA, her attendance in each course, and does she meet the 85% or 75% attendance threshold for SEE?",
        "ground_truth": "Mahima Varma has CGPA 8.47; attendance is CI234AI 86%, CS233AI 74%, CS235AT 88%, CS236AT 85%, MA231TF 83%. She fails the 75% floor in CS233AI (74%).",
        "expected_facts": ["8.47", "86", "74"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "HYB-02",
        "category": "HYBRID",
        "difficulty": "Medium",
        "role": "faculty",
        "question": "How many active students have CGPA >= 8.5, and what were the average and maximum CSE placement packages?",
        "ground_truth": "101 active students have CGPA >= 8.5. B.E. CSE average package is 20.32 LPA and maximum is 67 LPA.",
        "expected_facts": ["101", "20.32", "67"],
        "expected_sources": ["placement_2025_26.md"],
    },
    {
        "id": "HYB-03",
        "category": "HYBRID",
        "difficulty": "Medium",
        "role": "faculty",
        "question": "How many students have attendance below 85% in CS235AT, and what does the handbook say about condonation eligibility?",
        "ground_truth": "65 students are below 85% in CS235AT; condonation up to 10 percentage points down to 75% is possible for documented medical/approved reasons.",
        "expected_facts": ["65", "75%"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "HYB-04",
        "category": "HYBRID",
        "difficulty": "Hard",
        "role": "faculty",
        "question": "How many female attendance records across all 5 courses are below the 75% mandatory threshold to appear for SEE?",
        "ground_truth": "21 female course-attendance records are below 75%, which bars them from appearing for SEE.",
        "expected_facts": ["21", "75%"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "HYB-H1",
        "category": "HYBRID",
        "difficulty": "Hard",
        "role": "faculty",
        "question": "Which students in Section B have attendance below 75% in BOTH CS233AI and MA231TF, and are they eligible for condonation?",
        "ground_truth": "Chetan Tiwari (1RV25CI042), Janani Varma (1RV25CY040), and Vaishnavi Tiwari (1RV25CD039) are below 75% in both and are not eligible for condonation since 75% is mandatory.",
        "expected_facts": ["Chetan Tiwari", "Janani Varma", "Vaishnavi Tiwari", "75%"],
        "expected_sources": ["attendance_grading.md"],
    },
    {
        "id": "HYB-H2",
        "category": "HYBRID",
        "difficulty": "Hard",
        "role": "faculty",
        "question": "How many students scored below 24 out of 60 in their Q1-Q8 quiz/test component in CIE, and what does the grading policy say about that minimum?",
        "ground_truth": "0 students scored below 24 out of 60 in Q1-Q8; the policy states the quiz/test component minimum is 24/60.",
        "expected_facts": ["0", "24/60"],
        "expected_sources": ["attendance_grading.md"],
    },
]


def _run_rag_only_baseline(item: dict[str, Any], embedder) -> tuple[dict[str, float], float, dict[str, Any]]:
    import backend.rag as rag
    t0 = time.perf_counter()
    out = rag.answer_question(item["question"], item["role"])
    dt_ms = (time.perf_counter() - t0) * 1000.0
    sources = [s["source"] for s in out.get("sources", [])]
    ctx = "\n".join(f"{s['source']} > {s['section']}" for s in out.get("sources", []))
    scores = judge_ragas_metrics(
        question=item["question"],
        answer=out.get("answer", ""),
        ground_truth=item["ground_truth"],
        expected_facts=item["expected_facts"],
        expected_sources=item["expected_sources"],
        retrieved_sources=sources,
        context_text=ctx + "\n" + out.get("answer", ""),
        embedder=embedder,
    )
    return scores, dt_ms, {"answer": out.get("answer", ""), "sources": sources}


def _run_sql_only_baseline(item: dict[str, Any], tables: list[str], schema: str, embedder) -> tuple[dict[str, float], float, dict[str, Any]]:
    import backend.hybrid as hybrid
    t0 = time.perf_counter()
    sql_data = hybrid.run_sql(item["question"], item["role"], tables, schema)
    ans = hybrid.synthesize(item["question"], item["role"], hybrid.SQL_ONLY, sql_data, None)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    ctx = f"SQL: {sql_data.get('sql')}\nRows: {str(sql_data.get('result', []))[:1500]}"
    scores = judge_ragas_metrics(
        question=item["question"],
        answer=ans,
        ground_truth=item["ground_truth"],
        expected_facts=item["expected_facts"],
        expected_sources=item["expected_sources"],
        retrieved_sources=[],
        context_text=ctx,
        embedder=embedder,
    )
    return scores, dt_ms, {"answer": ans, "sql": sql_data.get("sql"), "sql_error": sql_data.get("error")}


def _run_hybrid_system(item: dict[str, Any], embedder) -> tuple[dict[str, float], float, dict[str, Any]]:
    import backend.hybrid as hybrid
    t0 = time.perf_counter()
    out = hybrid.ask(item["question"], item["role"])
    dt_ms = (time.perf_counter() - t0) * 1000.0
    sources = [s["source"] for s in out.get("doc_sources", [])]
    ctx = (
        f"SQL: {out.get('sql_query')}\nRows: {str(out.get('sql_result'))[:1200]}\n"
        f"Sources: {sources}\nAnswer: {out.get('answer', '')}"
    )
    scores = judge_ragas_metrics(
        question=item["question"],
        answer=out.get("answer", ""),
        ground_truth=item["ground_truth"],
        expected_facts=item["expected_facts"],
        expected_sources=item["expected_sources"],
        retrieved_sources=sources,
        context_text=ctx,
        embedder=embedder,
    )
    return scores, dt_ms, {
        "answer": out.get("answer", ""),
        "route": out.get("route"),
        "sql": out.get("sql_query"),
        "sql_error": out.get("sql_error"),
        "sources": sources,
    }


def _split_text_fixed(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    pieces, cur = [], ""
    for para in text.split("\n\n"):
        if cur and len(cur) + len(para) > max_chars:
            pieces.append(cur.strip())
            cur = ""
        cur += para + "\n\n"
    if cur.strip():
        pieces.append(cur.strip())
    return pieces


def _run_chunk_topk_ablation(embedder, trace: TraceLogger | None) -> list[list[Any]]:
    """
    Ephemeral in-memory ChromaDB ablation across chunk_size in {512, 1024} and top_k in {3, 5, 10}
    over all RAG_ONLY and HYBRID doc-bearing questions. Never modifies production data/chroma/.
    """
    import chromadb
    import backend.ingest as ingest

    docs_dir = os.path.join(ROOT_DIR, "unstructured_data", "synthetic")
    md_files = sorted(
        os.path.join(docs_dir, f)
        for f in os.listdir(docs_dir)
        if f.endswith(".md") and f != "README.md"
    )
    doc_questions = [q for q in GOLDEN_DATASET if q["expected_sources"]]

    ablation_rows: list[list[Any]] = []
    for chunk_size in (512, 1024):
        client = chromadb.EphemeralClient()
        col = client.create_collection(name=f"ablation_{chunk_size}", metadata={"hnsw:space": "cosine"})

        texts, metas, ids = [], [], []
        idx = 0
        for p in md_files:
            with open(p, encoding="utf-8") as f:
                meta, body = ingest.parse_front_matter(f.read())
            fname = os.path.basename(p)
            for piece in _split_text_fixed(body, chunk_size):
                piece = piece.strip()
                if len(piece) < 30:
                    continue
                texts.append(piece)
                metas.append({"source": fname, "section": fname})
                ids.append(f"c_{idx}")
                idx += 1

        embs = embedder.encode(texts, normalize_embeddings=True).tolist()
        for start in range(0, len(texts), 100):
            col.add(
                ids=ids[start:start + 100],
                documents=texts[start:start + 100],
                embeddings=embs[start:start + 100],
                metadatas=metas[start:start + 100],
            )

        for top_k in (3, 5, 10):
            precs, recs, lats = [], [], []
            for item in doc_questions:
                t0 = time.perf_counter()
                qv = embedder.encode([item["question"]], normalize_embeddings=True).tolist()
                res = col.query(query_embeddings=qv, n_results=top_k)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                lats.append(dt_ms)

                ret_docs = res["documents"][0]
                ret_srcs = [m["source"] for m in res["metadatas"][0]]
                exp_srcs = item["expected_sources"]
                prec = sum(1 for s in ret_srcs if s in exp_srcs) / len(ret_srcs) if ret_srcs else 0.0
                src_rec = sum(1 for s in exp_srcs if s in ret_srcs) / len(exp_srcs)
                joined = " ".join(ret_docs).lower()
                fact_rec = sum(1 for f in item["expected_facts"] if f.lower() in joined) / len(item["expected_facts"])
                rec = 0.5 * src_rec + 0.5 * fact_rec
                precs.append(prec)
                recs.append(rec)

                if trace:
                    trace.log({
                        "stage": "P1_ablation",
                        "chunk_size": chunk_size,
                        "top_k": top_k,
                        "qid": item["id"],
                        "context_precision": round(prec, 4),
                        "context_recall": round(rec, 4),
                        "latency_ms": round(dt_ms, 2),
                    })

            ablation_rows.append([
                chunk_size,
                top_k,
                len(texts),
                fmt_mean_sd(precs, 3),
                fmt_mean_sd(recs, 3),
                fmt_mean_sd(lats, 1),
            ])

    write_csv_and_md(
        "p1_ablation_chunk_topk",
        ["Chunk Size (chars)", "Top-K", "Total Chunks", "Context Precision", "Context Recall", "Retrieval Latency (ms)"],
        ablation_rows,
        title="P1: Chunking & Top-K Retrieval Ablation",
    )
    return ablation_rows


def _plot_p1(summary_rows: list[list[Any]], ablation_rows: list[list[Any]]) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))

    # Left: Mode comparison (Exact Match %)
    modes = [r[0] for r in summary_rows]
    em_vals = [float(str(r[5]).split("%")[0]) for r in summary_rows]
    axes[0].bar(modes, em_vals, color=["#64748b", "#0ea5e9", "#10b981"])
    axes[0].set_ylim(0, 110)
    axes[0].set_ylabel("Exact-Match Accuracy (%)")
    axes[0].set_title("Pipeline Comparison on Golden Set")
    axes[0].tick_params(axis="x", rotation=15)

    # Right: Ablation Context Recall
    labels = [f"c={r[0]},k={r[1]}" for r in ablation_rows]
    rec_vals = [float(str(r[4]).split("±")[0].strip()) for r in ablation_rows]
    axes[1].plot(labels, rec_vals, marker="o", linewidth=2, color="#6366f1")
    axes[1].set_ylim(0, 1.05)
    axes[1].set_ylabel("Context Recall")
    axes[1].set_title("Chunk Size & Top-K Ablation")
    axes[1].tick_params(axis="x", rotation=25)

    plt.tight_layout()
    plt.savefig(os.path.join(ARTIFACTS_DIR, "p1_ragas_ablation.png"), dpi=160)
    plt.close(fig)


def run_p1(runs: int = 3, trace: TraceLogger | None = None) -> dict[str, Any]:
    import backend.hybrid as hybrid
    from backend.rag import _get_embedder

    embedder = _get_embedder()
    tables, schema = hybrid._get_schema()

    modes = ["RAG-only", "SQL-only", "Hybrid (Decomposed)"]
    per_mode: dict[str, dict[str, list[float]]] = {
        m: {"cp": [], "cr": [], "faith": [], "rel": [], "em": [], "lat": []}
        for m in modes
    }
    by_diff: dict[str, dict[str, list[float]]] = {
        d: {"em": [], "faith": [], "rel": [], "lat": []}
        for d in ("Easy", "Medium", "Hard")
    }
    route_hits = 0
    route_total = 0

    for run_idx in range(1, runs + 1):
        for item in GOLDEN_DATASET:
            diff = item.get("difficulty", "Medium")
            # 1. RAG-only
            s_rag, lat_rag, meta_rag = _run_rag_only_baseline(item, embedder)
            per_mode["RAG-only"]["cp"].append(s_rag["context_precision"])
            per_mode["RAG-only"]["cr"].append(s_rag["context_recall"])
            per_mode["RAG-only"]["faith"].append(s_rag["faithfulness"])
            per_mode["RAG-only"]["rel"].append(s_rag["answer_relevancy"])
            per_mode["RAG-only"]["em"].append(s_rag["exact_match"] * 100.0)
            per_mode["RAG-only"]["lat"].append(lat_rag)

            # 2. SQL-only
            s_sql, lat_sql, meta_sql = _run_sql_only_baseline(item, tables, schema, embedder)
            per_mode["SQL-only"]["cp"].append(s_sql["context_precision"])
            per_mode["SQL-only"]["cr"].append(s_sql["context_recall"])
            per_mode["SQL-only"]["faith"].append(s_sql["faithfulness"])
            per_mode["SQL-only"]["rel"].append(s_sql["answer_relevancy"])
            per_mode["SQL-only"]["em"].append(s_sql["exact_match"] * 100.0)
            per_mode["SQL-only"]["lat"].append(lat_sql)

            # 3. Hybrid (Decomposed)
            s_hyb, lat_hyb, meta_hyb = _run_hybrid_system(item, embedder)
            per_mode["Hybrid (Decomposed)"]["cp"].append(s_hyb["context_precision"])
            per_mode["Hybrid (Decomposed)"]["cr"].append(s_hyb["context_recall"])
            per_mode["Hybrid (Decomposed)"]["faith"].append(s_hyb["faithfulness"])
            per_mode["Hybrid (Decomposed)"]["rel"].append(s_hyb["answer_relevancy"])
            per_mode["Hybrid (Decomposed)"]["em"].append(s_hyb["exact_match"] * 100.0)
            per_mode["Hybrid (Decomposed)"]["lat"].append(lat_hyb)

            by_diff[diff]["em"].append(s_hyb["exact_match"] * 100.0)
            by_diff[diff]["faith"].append(s_hyb["faithfulness"])
            by_diff[diff]["rel"].append(s_hyb["answer_relevancy"])
            by_diff[diff]["lat"].append(lat_hyb)

            route_total += 1
            if meta_hyb.get("route") == item["category"]:
                route_hits += 1

            if trace:
                trace.log({
                    "stage": "P1_ragas",
                    "run": run_idx,
                    "qid": item["id"],
                    "expected_route": item["category"],
                    "selected_route": meta_hyb.get("route"),
                    "question": item["question"],
                    "generated_sql": meta_hyb.get("sql"),
                    "sql_error": meta_hyb.get("sql_error"),
                    "retrieved_sources": meta_hyb.get("sources"),
                    "hybrid_scores": s_hyb,
                    "rag_only_em": s_rag["exact_match"],
                    "sql_only_em": s_sql["exact_match"],
                    "hybrid_latency_ms": round(lat_hyb, 1),
                })

    summary_rows: list[list[Any]] = []
    for m in modes:
        d = per_mode[m]
        summary_rows.append([
            m,
            fmt_mean_sd(d["cp"], 3),
            fmt_mean_sd(d["cr"], 3),
            fmt_mean_sd(d["faith"], 3),
            fmt_mean_sd(d["rel"], 3),
            fmt_mean_sd(d["em"], 1, pct=True),
            fmt_mean_sd(d["lat"], 0),
        ])

    write_csv_and_md(
        "p1_ragas_summary",
        [
            "Pipeline Mode",
            "Context Precision",
            "Context Recall",
            "Faithfulness",
            "Answer Relevancy",
            "Exact-Match Accuracy",
            "Latency (ms)",
        ],
        summary_rows,
        title=f"P1: RAGAS & Exact-Match Comparison ({runs} runs, N={len(GOLDEN_DATASET)} queries)",
    )

    # Append difficulty-stratified Hybrid breakdown to p1_ragas_summary.md
    diff_lines = [
        "",
        "### P1: Hybrid Performance by Difficulty Tier",
        "",
        "| Difficulty | Faithfulness | Answer Relevancy | Exact-Match Accuracy | Latency (ms) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for d in ("Easy", "Medium", "Hard"):
        dd = by_diff[d]
        diff_lines.append(
            f"| {d} | {fmt_mean_sd(dd['faith'], 3)} | {fmt_mean_sd(dd['rel'], 3)} | "
            f"{fmt_mean_sd(dd['em'], 1, pct=True)} | {fmt_mean_sd(dd['lat'], 0)} |"
        )
    with open(os.path.join(ARTIFACTS_DIR, "p1_ragas_summary.md"), "a", encoding="utf-8") as mf:
        mf.write("\n".join(diff_lines) + "\n")

    ablation_rows = _run_chunk_topk_ablation(embedder, trace)
    _plot_p1(summary_rows, ablation_rows)

    routing_acc = round((route_hits / route_total) * 100.0, 2) if route_total else 0.0
    hyb_em, _ = mean_sd(per_mode["Hybrid (Decomposed)"]["em"])
    return {
        "status": "ok",
        "runs": runs,
        "queries": len(GOLDEN_DATASET),
        "routing_accuracy_pct": routing_acc,
        "hybrid_exact_match_pct": round(hyb_em, 2),
    }
