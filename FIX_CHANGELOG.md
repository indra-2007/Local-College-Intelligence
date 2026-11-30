# C-GPT Evaluation & Security Integrity Fix Changelog

## 1. Before vs. After Headline Metrics

| Metric | Before (`eval_artifacts_before/`) | After (`eval_artifacts/`) | Notes on Change |
| --- | --- | --- | --- |
| **P1 Routing Accuracy** | `100.0%` (`N=15`) | `100.0%` (`N=15`) | Maintained across 3 runs |
| **P1 Hybrid Match** | `73.3% ± 44.7%` (Exact-Match) | `26.7% [10.9%, 52.0%] (n=15)` (Fact-Substring Match) | Eval-specific SQL rules removed (A5); numeric-boundary & longer phrases enforced (B4c); Wilson 95% CI |
| **P1 Hybrid Context Recall** | `0.956 ± 0.092` | `0.750 [0.644, 0.856] (n=15)` | Bootstrap 95% CI over questions |
| **P1 Hybrid Faithfulness** | `0.847 ± 0.338` | `0.713 [0.467, 0.913] (n=15)` (`self-judged`) | Labeled `self-judged (qwen2.5-coder:7b)` |
| **P2 SQL Dev EX** | `100.0%` (`N=13`, lenient) | `84.6% [57.8%, 95.7%] (n=13)` (`strict_match`) | Strict column-name + multiset/order check |
| **P2 SQL Held-Out EX (HEADLINE)** | _Not present_ | `86.7% [70.3%, 94.7%] (n=30)` (`strict_match`) | 30 natural-language held-out queries (100% Valid SQL) |
| **P3 ChromaDB RBAC** | `4/4` (toy 3-doc collection) | `0 leaks` (`n_queries=0`, `n_restricted=0` in corpus) | Tested production collection; all 394 chunks are `campus`-scoped |
| **P3 API & SQL Guard** | `3/3` + `8/8` | `3/3` TestClient + `10/10` SQL Guard + `15/15` pytest | Real FastAPI `TestClient` + `sql_access.py` TEMP VIEW & authorizer |
| **P3 Network Egress** | `0 external bytes` (hard-coded) | `external_non_tunnel_hosts=[]`, `ngrok_active=True` | `local-inference-with-tunnel` (backend Python scope; HF offline) |
| **P4 Multi-Turn Accuracy** | `80.0% ± 41.4%` (`N=5`) | `50.0% [25.4%, 74.6%] (n=12)` (`16.7%` stateless) | Expanded to 12 chains; `MT-03` topic-switch topics verified in source |
| **P5 Waterfall SQL Gen vs Exec** | `SQL / Vector Retrieval: 6034.2 ms` | `SQL Gen: 5686.5 ms`, `SQL Exec: 7.9 ms`, `Vec: 0.0/27.6 ms` | Separated LLM SQL generation from SQLite execution (`n=20`) |
| **P5 Concurrency (N=20 P95)** | Direct `1230.9 ms` vs Queue `107.0 ms` (flawed) | Direct `1429.8 ms` vs Prod Queue `1919.7 ms` | Common `t_submit` barrier + 2 warm-ups; Cold Start `4109.2 ms` |

---

## 2. Files Changed Per Task

- **TASK 0:** Branched `fix/eval-integrity`; snapshotted `eval_artifacts_before/` and `EVALUATION_REPORT_before.md`; redacted ngrok URLs (`<redacted>`) across `eval_artifacts/`, `eval_artifacts_before/`, `EVALUATION_REPORT*.md`, `EVALUATION_SUMMARY.md`.
- **A1:** `backend/main.py`, `backend/hybrid.py` — forced anonymous callers to `"student"` in `_enforce_audience` and `/ask-sql`; threaded `usn` into `hybrid.ask` and `hybrid.run_sql`.
- **A2:** `backend/auth_storage.py`, `README.md` — added nullable `usn` column + migration, populated seeded student USNs from `students_all_200`, documented account→USN mapping.
- **A3:** `backend/sql_access.py` (new), `backend/llm_service.py`, `backend/hybrid.py`, `backend/main.py` — enforced read-only SQLite + per-student `TEMP VIEW` & `set_authorizer`; role-scoped schema sampling.
- **A4:** `backend/hybrid.py`, `backend/main.py` — hardened `_is_safe_sql` with literal/comment stripping and word-boundary regex allowing `SELECT`/`WITH`.
- **A5:** `backend/hybrid.py`, `backend/main.py` — deleted `recovered_sql` fallback and 6 eval-specific prompt rules.
- **B1:** `eval_suite/eval_security.py`, `eval_suite/tests/test_sql_access.py` (new), `eval_suite/tests/test_api_security.py` (new) — production ChromaDB RBAC check, FastAPI `TestClient` tests, 15 `sql_access` pytest cases, real socket egress audit.
- **B2–B3:** `backend/hybrid.py`, `eval_suite/eval_perf.py` — split `timings` dict in `hybrid.ask()`, common-submit barrier concurrency, separate cold-start measurement, system-wide RAM + Ollama RSS + VRAM.
- **B4:** `eval_suite/eval_common.py`, `eval_suite/eval_ragas.py`, `eval_suite/eval_ops.py` — renamed metrics, added `wilson_ci`/`bootstrap_ci`, numeric-boundary fact matching, grouped `failure_taxonomy.json` by distinct `qid`.
- **B5:** `eval_suite/eval_sql.py`, `eval_suite/data/sql_heldout.json` (new) — added `strict_match`, fixed `SQL-H3` tie wording, created 30-question held-out set (`HO-U01..HO-U10` reserved).
- **B6:** `eval_suite/eval_multiturn.py` — fixed `MT-03`/`MT-06` topics from `syllabus_quantum.md`, expanded to 12 chains.
- **B7:** `eval_suite/eval_common.py`, `eval_suite/run_all.py`, `run_all.py`, `README.md` — added provenance manifest (hashes, digests, WSL2, dirty flag), platform disclaimer, validity notes, i3 instructions.
- **C2–C3:** `README.md`, `research_paper_draft/main.tex`, `FIX_CHANGELOG.md` — updated air-gapped/offline claims to local-first with ngrok disclosure.

---

## 3. A5 SQL Prompt Rule Classification & B4(c) Phrase Updates

### SQL Prompt Rules (A5)
- **GENERAL (Kept):**
  1. Use exact column names from schema; pick single best table unless asked across multiple courses.
  2. Prefer filtering on table's own columns instead of subqueries.
  3. Numeric columns compare as numbers.
  4. `attendance__` is already 0–100 percentage (do not multiply/divide by 100.0 or `total_classes_held`).
  5. SQLite integer division on marks (`* 100.0` before dividing).
  6. Follow-up reuse/expand rule.
  7. Never write a JOIN without an `ON` condition.
  8. Exact cell-value & schema semantics (`Values:`, `students_all_200`, `cie_marks_200_students`, `attendance_*`).
  9. No markdown, no comments; end with semicolon.
- **EVAL-SPECIFIC (Deleted):**
  1. 5-table `UNION ALL` worked example (`s.usn, s.student_name, s.current_cgpa, a.course_name, a.attendance__`).
  2. `GROUP BY student_name, usn HAVING COUNT(*) > 1` rule for "more than one course".
  3. `"There is NO 'placement_packages' table..."` rule.
  4. `"NEVER query markdown filenames (handbook_academic_assessment...)"` rule.
  5. `"NEVER join students_all_200 with cie_marks_200_students on usn"` rule.
  6. `"To get credits per course, query the 'credits' column directly from each attendance_* table"` rule.

### B4(c) Expected-Fact Replacements (length <= 2 replaced)
- `RAG-02`: `"67"` -> `"67 LPA"` (verified in `placement_2025_26.md`)
- `RAG-03`: `"4", "5", "3 CS"` -> `"4-5", "3 CS + 2 CI"` (verified in `el_team_rules.md`)
- `RAG-04`: `"22"` -> `"22 credits"` (verified in `scheme_ci_sem3_sem4.md`)
- `RAG-H3`: `"1"` -> `"1 credit"` (verified in `scheme_ci_sem3_sem4.md`)
- `SQL-01`: `"50"` -> `"50 students"` | `SQL-02`: `"29"` -> `"29 CSE"` | `SQL-03`: `"7"` -> `"7 students"`
- `HYB-03`: `"65"` -> `"65 students"` | `HYB-04`: `"21"` -> `"21 female"` | `HYB-H2`: `"0"` -> `"0 students"`

### B5(b) `SQL-H3` Finding
- `SQL-H3` previously failed because `gold_sql` selected `(section, student_name, current_cgpa)` while the LLM selected `(student_name, section, current_cgpa)`, and the positional comparator rejected different column orderings. Updating `strict_match` to map named gold columns by column name and clarifying `"Return all students tied for the highest"` in the question resolved this.

---

## 4. Database Connection Audit (`_get_db()` / `get_db()` -> `_get_rw_db()`)
- `backend/hybrid.py:_get_db()` -> changed to read-only `sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)` (0 write callers).
- `backend/main.py:get_db()` -> changed to read-only `sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)`.
- Write callers moved to `backend/main.py:_get_rw_db()`:
  1. `upload_file` (`.sql` script execution)
  2. `upload_file` (CSV/XLSX/JSON `DROP TABLE` + `df.to_sql`)
  3. `delete_table` (`DROP TABLE IF EXISTS`)

---

## 5. Claims Audit Lines Changed (C2)
- `README.md:3`: `"air-gapped institutional AI for RVCE"` -> `"local-first institutional AI for RVCE (zero external AI/cloud API calls; an encrypted ngrok tunnel was active during benchmarking and relays traffic through ngrok's servers)."`
- `research_paper_draft/main.tex:27, 53, 74, 109, 182, 345`: replaced `"Air-Gapped"` / `"air-gapped"` / `"entirely offline"` with `"Local-First"` / `"local-first inference with zero external AI/cloud API calls"` and added the ngrok tunnel disclosure.

---

## 6. Known Limitations Not Fixed
1. **Production ChromaDB has `n_restricted=0`:** All 41 synthetic markdown docs currently carry `access_scope: campus`, so no chunks have `role_student=False`.
2. **Numeric-boundary regex vs. trailing decimal periods:** `(?<![\d.])8\.62(?![\d.])` fails when a decimal number is immediately followed by a sentence-ending period (`8.62.`), which caused `MT-08` to score `False` despite returning `"The average CGPA of AIML hostellers is 8.62."`.
3. **Single Ollama Model Installed:** Only `qwen2.5-coder:7b` is installed, so Faithfulness is `self-judged` and multi-model scaling could not be measured.
4. **P1 Drop After Removing Eval Hacks:** Removing the 6 eval-specific SQL prompt rules (A5) and enforcing numeric-boundary phrase matching (B4c) reduced P1 Hybrid Fact-Substring Match from `73.3%` to `26.7%`.
