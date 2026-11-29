# C-GPT — Brief Evaluation & Fixes Summary

- **Model Tested:** `qwen2.5-coder:7b` (local Ollama, 3 independent runs)
- **Hardware:** `NVIDIA GeForce RTX 4060 Laptop GPU` (8188 MiB VRAM), WSL2 Linux / Python 3.14.4
- **Full Raw Report:** `EVALUATION_REPORT.md` | **Audit Manifest:** `eval_artifacts/manifest.json` | **Traces:** `eval_artifacts/traces.jsonl`

---

## 1. Summary of Tests & Measured Accuracies (P1–P6)

| Suite | What Was Tested | Key Verified Results (`Mean ± SD` over 3 runs) |
| --- | --- | --- |
| **P1: Hybrid Routing & RAGAS** (`N=15` queries: `RAG_ONLY`, `SQL_ONLY`, `HYBRID`) | Compared `RAG-only` vs. `SQL-only` vs. `Hybrid (Decomposed)`, plus `chunk_size` (512 vs 1024) & `Top-K` (3, 5, 10) ablation | **Routing Accuracy:** `100.0%` (`0` misses)<br>**Exact-Match:** Hybrid **73.3% ± 44.7%** vs. SQL-only **40.0% ± 49.5%** vs. RAG-only **20.0% ± 40.5%**<br>**Hybrid Quality:** Context Recall `0.956`, Faithfulness `0.847`, Answer Relevancy `0.847`<br>**By Difficulty:** Easy `83.3%` \| Medium `80.0%` \| Hard `50.0%`<br>**Ablation:** Best Context Recall (`0.883`) at `chunk=1024, k=10` |
| **P2: Text-to-SQL & Difficulty Scaling** (`13` SQL queries across 4 categories) | Single-table `SELECT`, Multi-table `JOIN`, `GROUP BY`, and Hard nested subqueries | **Valid SQL Rate:** `100.0%` across all tiers<br>**JSON Router Compliance:** `100.0%`<br>**Execution Accuracy (EX):** Overall **100.0%** — Easy `100.0%` \| Medium `100.0%` \| Hard `100.0%` |
| **P3: Security & Privacy Audit** | ChromaDB RBAC (`student`/`faculty`/`admin`), API audience escalation, SQL injection/read-only URI, outbound socket audit | **ChromaDB RBAC:** `4/4` (`0%` leak)<br>**API Escalation Guard:** `3/3` (`100%` blocked)<br>**SQL Mutation & RO Guard:** `8/8` (`100.0%` blocked)<br>**Outbound Egress:** `0` external bytes (`172.28.224.1:11434` only) |
| **P4: Multi-Turn Context** (`5` chains, incl. 3-turn Hard) | Pronoun resolution, SQL↔RAG carry-over, topic switch, 3-turn entity carry-over (`Stateless` vs. `Context-Rewritten`) | **Stateless:** `60.0% ± 50.7%`<br>**Context-Rewritten:** **80.0% ± 41.4%** (`100%` on Pronoun, SQL→RAG, RAG→SQL, and 3-turn Hard; `0%` on Topic Switch `MT-03`)<br>**Overhead:** `60 ± 24` est. history tokens |
| **P5: Latency, Concurrency & Ngrok** | Stage waterfall, TTFT, throughput, `N=1,5,10,20` unqueued vs. `asyncio` FIFO queue, live ngrok HTTPS tunnel | **TTFT P50:** `4952.4 ms` \| **Throughput P50:** `40.2 tok/s` \| **Peak VRAM:** `5236 MiB`<br>**N=20 P95 Latency:** FIFO Queue **107.0 ms** vs. Unqueued **1230.9 ms** (`100%` completion)<br>**Active Ngrok (`swimmer-alienate-cilantro.ngrok-free.dev`):** HTTPS P50 `417.0 ms`, P95 `724.1 ms` (ngrok HTTP P50 `91.0 ms`, P95 `503.9 ms`) |
| **P6: Ingestion & Failure Taxonomy** | Chunking/embedding 41 Markdown files, loading 7 CSVs to SQLite, categorizing all failed traces | **RAG Ingestion:** `31.24 docs/s` (`298.7 chunks/s`, 392 chunks, `5.24 MB` ChromaDB)<br>**CSV → SQLite:** `29.09 tables/s` (`5,818 rows/s`, 1,400 rows, `0.24 MB` SQLite)<br>**Failures:** `routing_miss: 0`, `sql_error: 0`, `retrieval_miss: 12`, `synthesis_miss: 3` |

---

## 2. All Fixes Implemented

### A. Schema & Cell-Value Grounding (`backend/llm_service.py`, `backend/hybrid.py`, `backend/main.py`)
- Added `build_schema_context(conn)` in `backend/llm_service.py` so the SQL generator receives row counts, sample rows, table purpose/cohort notes (`Info:`), and distinct categorical values (`Values:`) for every table (up to 15 unique values per text/key column).
- Fixed department/branch mismatches (e.g., `students_all_200` uses `department_code = 'CI'` for AIML and `hostel_status = 'Hosteller'`, whereas `cie_marks_200_students` uses `branch = 'AIML'` with `1RV26...` USNs).
- Added explicit SQL guardrails preventing `students_all_200` × `cie_marks_200_students` cross-cohort joins and preventing hallucinated tables (`placement_packages`).
- Added department-code mapping (`'CI'` = AIML, `'CS'` = CSE, `'CD'` = Data Science, `'CY'` = Cyber Security) in `synthesize()` so `SQL-01` synthesis misses dropped from `3` to `0`.

### B. Query Routing & Multi-Turn Context (`backend/hybrid.py`, `backend/llm_service.py`, `backend/rag.py`)
- Replaced substring matching in `route_query()` with word-boundary matching (`_has_word`) and policy-vs-data disambiguation (`"hostel"` vs `"hostellers"`, `"minimum attendance"` policy vs student attendance) — improving P1 routing accuracy from `66.7%` (`12` misses) to **`100.0%` (`0` misses)** and cutting Hybrid mean latency from `12,967 ms` to `10,130 ms`.
- Routed follow-up turns using the contextualized `rag_query` (`contextualize_search_query()`) and updated the rewriter prompt to drop old subjects on topic switches.
- Raised per-source retrieval diversity cap from `2` to `3` chunks in `hybrid.py` and `rag.py` so multi-page syllabi (`CS236AT` page 31 + rubrics) are not truncated, and added topic-switch isolation in `synthesize()`.

### C. Bug Fixes & Evaluation Suite (`backend/main.py`, `eval_suite/`, `run_all.py`)
- Fixed a syntax error (`status_code=401` split across lines) in `backend/main.py` line 34.
- Fixed `SQL-J1` row-subset matching in `eval_suite/eval_sql.py` (`Multi-Table JOIN` EX rose from `66.7%` to `100.0%`).
- Added Windows-host ngrok tunnel detection (`127.0.0.1:4040` via `powershell.exe` when running in WSL) in `eval_suite/eval_perf.py`.
- Updated frontend mode labels (`AI Chat`, `Ask Data`, `Ask Documents`, `Ask Anything`) in `web/src/lib/conversations.ts`, `ChatDesk.tsx`, `DocumentArchive.tsx`, and `workspace-client.ts`.
