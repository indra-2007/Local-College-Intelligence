"""
eval_suite/eval_ops.py
[P6] Ingestion Scalability & Automated Failure Taxonomy.
Outputs:
  - eval_artifacts/p6_ingestion_ops.{csv,md}
  - eval_artifacts/failure_taxonomy.json
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from typing import Any

import pandas as pd

from eval_suite.eval_common import (
    ARTIFACTS_DIR,
    ROOT_DIR,
    TRACES_PATH,
    write_csv_and_md,
)


def _dir_size_mb(path: str) -> float:
    if not os.path.exists(path):
        return 0.0
    if os.path.isfile(path):
        return os.path.getsize(path) / (1024 * 1024)
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            total += os.path.getsize(os.path.join(root, fn))
    return total / (1024 * 1024)


def _benchmark_ingestion() -> tuple[list[list[Any]], dict[str, Any]]:
    import chromadb
    import backend.ingest as ingest
    from backend.config import CHROMA_DIR, DB_PATH, DOCS_DIR, STRUCTURED_DIR
    from backend.rag import _get_embedder

    embedder = _get_embedder()

    # 1. Markdown chunking + embedding + ChromaDB insert into isolated EphemeralClient
    md_files = sorted(
        os.path.join(DOCS_DIR, f)
        for f in os.listdir(DOCS_DIR)
        if f.endswith(".md") and f != "README.md"
    )
    t0 = time.perf_counter()
    all_chunks = []
    for p in md_files:
        all_chunks.extend(ingest.chunk_document(p))
    texts = [c["text"] for c in all_chunks]
    metas = [c["metadata"] for c in all_chunks]
    ids = [f"bench_{i}" for i in range(len(all_chunks))]
    embs = embedder.encode(texts, normalize_embeddings=True).tolist()

    client = chromadb.EphemeralClient()
    col = client.create_collection("ingest_bench", metadata={"hnsw:space": "cosine"})
    for start in range(0, len(texts), 100):
        col.add(
            ids=ids[start:start + 100],
            documents=texts[start:start + 100],
            embeddings=embs[start:start + 100],
            metadatas=metas[start:start + 100],
        )
    doc_secs = max(0.001, time.perf_counter() - t0)

    # 2. Structured CSV -> SQLite (:memory:) benchmark
    csv_files = sorted(
        os.path.join(STRUCTURED_DIR, f)
        for f in os.listdir(STRUCTURED_DIR)
        if f.endswith(".csv")
    )
    t1 = time.perf_counter()
    conn = sqlite3.connect(":memory:")
    total_rows = 0
    for p in csv_files:
        df = pd.read_csv(p)
        df.columns = [re.sub(r"[^a-z0-9_]", "_", c.strip().lower()) for c in df.columns]
        tname = re.sub(r"[^a-z0-9_]", "_", os.path.splitext(os.path.basename(p))[0].lower())
        df.to_sql(tname, conn, if_exists="replace", index=False)
        total_rows += len(df)
    conn.close()
    csv_secs = max(0.001, time.perf_counter() - t1)

    chroma_mb = _dir_size_mb(CHROMA_DIR)
    sqlite_mb = _dir_size_mb(DB_PATH)

    rows = [
        ["Markdown RAG Ingestion", len(md_files), len(all_chunks), f"{len(md_files)/doc_secs:.2f} docs/s", f"{len(all_chunks)/doc_secs:.1f} chunks/s", f"{chroma_mb:.2f} MB (ChromaDB)"],
        ["Structured CSV -> SQLite", len(csv_files), total_rows, f"{len(csv_files)/csv_secs:.2f} tables/s", f"{total_rows/csv_secs:.0f} rows/s", f"{sqlite_mb:.2f} MB (SQLite)"],
    ]

    write_csv_and_md(
        "p6_ingestion_ops",
        ["Pipeline", "Files", "Units (Chunks/Rows)", "File Throughput", "Unit Throughput", "Disk Footprint"],
        rows,
        title="P6: Ingestion Scalability & Storage Footprint",
    )
    return rows, {
        "docs_count": len(md_files),
        "chunks_count": len(all_chunks),
        "csv_rows": total_rows,
        "chroma_mb": round(chroma_mb, 2),
        "sqlite_mb": round(sqlite_mb, 2),
    }


def _build_failure_taxonomy() -> dict[str, Any]:
    taxonomy: dict[str, Any] = {
        "counts": {
            "routing_miss": 0,
            "sql_error": 0,
            "retrieval_miss": 0,
            "synthesis_miss": 0,
        },
        "cases": [],
    }
    if not os.path.exists(TRACES_PATH):
        out_path = os.path.join(ARTIFACTS_DIR, "failure_taxonomy.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(taxonomy, f, indent=2)
        return taxonomy

    with open(TRACES_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            stage = rec.get("stage", "")

            if stage == "P1_ragas":
                hyb = rec.get("hybrid_scores", {})
                if rec.get("selected_route") != rec.get("expected_route"):
                    taxonomy["counts"]["routing_miss"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("qid"), "type": "routing_miss", "detail": f"{rec.get('selected_route')} != {rec.get('expected_route')}"})
                elif rec.get("sql_error"):
                    taxonomy["counts"]["sql_error"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("qid"), "type": "sql_error", "detail": rec.get("sql_error")})
                elif hyb.get("context_recall", 1.0) < 0.99:
                    taxonomy["counts"]["retrieval_miss"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("qid"), "type": "retrieval_miss", "detail": f"recall={hyb.get('context_recall')}"})
                elif hyb.get("exact_match", 1.0) < 1.0:
                    taxonomy["counts"]["synthesis_miss"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("qid"), "type": "synthesis_miss", "detail": "expected_facts missing in answer"})

            elif stage == "P2_sql":
                if not rec.get("valid_sql") or not rec.get("execution_match"):
                    taxonomy["counts"]["sql_error"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("qid"), "type": "sql_error", "detail": rec.get("sql_error") or "execution mismatch"})

            elif stage == "P4_multiturn":
                if not rec.get("rewritten_ok"):
                    taxonomy["counts"]["retrieval_miss"] += 1
                    taxonomy["cases"].append({"stage": stage, "qid": rec.get("chain_id"), "type": "retrieval_miss", "detail": f"rewritten='{rec.get('rewritten_query')}'"})

    out_path = os.path.join(ARTIFACTS_DIR, "failure_taxonomy.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(taxonomy, f, indent=2, ensure_ascii=False)
    return taxonomy


def run_p6() -> dict[str, Any]:
    _, ingest_meta = _benchmark_ingestion()
    tax = _build_failure_taxonomy()
    return {
        "status": "ok",
        **ingest_meta,
        "failure_counts": tax["counts"],
    }
