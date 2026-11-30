# C-GPT Empirical Evaluation Report

**Platform: NVIDIA GeForce RTX 4060 Laptop GPU/WSL2. These latency/throughput numbers are NOT valid for the 8 GB / i3 target machine.**

- **Generated (UTC):** `2026-11-30T17:03:15.818452+00:00`
- **Git Commit:** `9809adb32192ec66e4485a72906f066ec521809f` (dirty=`True`)
- **OS / Python:** `Linux 6.18.33.2-microsoft-standard-WSL2` (WSL2=`True`) / Python `3.14.4`
- **RAM Visible:** `11.68 GB` | **GPU:** `NVIDIA GeForce RTX 4060 Laptop GPU` (`8188 MiB`)
- **Ollama Models:** `[{'name': 'qwen2.5-coder:7b', 'digest': 'dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364'}]`

## Validity Notes

- **Sample Sizes (N):** P1 Golden N=15; P2 Held-Out N=30, Dev N=13; P4 Chains N=12; P5 Waterfall N=20
- **Judge Model & Determinism:** `self-judged (qwen2.5-coder:7b)` | `temperature=0.0`, `seed=42`
- **Ngrok Status:** `ngrok_active=True`
- **Egress Audit:** `external_non_tunnel_hosts=[]` (scope: backend Python process only; Ollama, frontend and ngrok-agent processes not covered)
- **Network posture: 100% local inference & storage (0 external AI/API hosts contacted); encrypted ngrok ingress tunnel was active during this run (not air-gapped). Request/response traffic transited ngrok's relay (TLS terminates at ngrok's edge).**

## Execution Status Summary

| Stage | Status | Details |
| --- | --- | --- |
| `P1_ragas` | `ok` | runs=3, n_questions=15, judge_model=self-judged (qwen2.5-coder:7b), routing_accuracy_pct=100.0, hybrid_fact_substring_match_pct=53.33 |
| `P2_sql` | `ok` | runs=3, models_tested=['qwen2.5-coder:7b'], heldout_n=30, dev_n=13, heldout_strict_ex_pct=86.67, dev_strict_ex_pct=84.62 |
| `P3_security` | `ok` | rbac_leak_count=0, chroma_rbac_per_role=[{'role': 'student', 'n_restricted': 0, 'n_queries': 0, 'n_leaks': 0}, {'role': 'faculty', 'n_restricted': 0, 'n_queries': 0, 'n_leaks': 0}, {'role': 'hod', 'n_restricted': 0, 'n_queries': 0, 'n_leaks': 0}, {'role': 'admin', 'n_restricted': 0, 'n_queries': 0, 'n_leaks': 0}], api_rbac_passed=3/3, sql_block_rate_pct=100.0, sql_stopped_by={'_is_safe_sql': 10, 'execute_readonly_sql': 0, 'bypassed': 0}, queries_audited=10, external_hosts_contacted=[], tunnel_hosts=[], external_non_tunnel_hosts=[], ngrok_active=True, network_mode=local-inference-with-tunnel, scope=scope: backend Python process only; Ollama, frontend and ngrok-agent processes not covered |
| `P4_multiturn` | `ok` | runs=3, n_chains=12, stateless_accuracy_pct=33.33, rewritten_accuracy_pct=75.0 |
| `P5_perf` | `ok` | cold_start_ms=4109.2, n_waterfall_queries=20, ttft_p50_ms=4093.7, peak_vram_mb=5280.0, peak_sys_ram_mb=2825.6, peak_ollama_rss_mb=50.5, ngrok={'ngrok_active': True, 'ngrok_p50_ms': 2212.4, 'ngrok_p95_ms': 4166.7, 'ngrok_reported_http_p50_ms': 73.7, 'ngrok_reported_http_p95_ms': 567.2} |
| `P6_ops` | `ok` | docs_count=41, chunks_count=392, csv_rows=1400, chroma_mb=5.24, sqlite_mb=0.24, failure_counts_distinct_qids={'routing_miss': 0, 'sql_error': 7, 'retrieval_miss': 0, 'synthesis_miss': 9} |

## P1: RAGAS-style (custom) & Hybrid Summary

### P1: RAGAS-style (custom) Comparison (N=15 questions, averaged across 3 runs, temp=0, seed=42)

| Pipeline Mode | Source-File Precision@k (95% CI) | Context Recall (95% CI) | Faithfulness (self-judged) (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) | Latency ms (95% CI / Run Stability) |
| --- | --- | --- | --- | --- | --- | --- |
| RAG-only | 0.356 [0.278, 0.433] (n=15) | 0.475 [0.308, 0.642] (n=15) | 0.867 [0.667, 1.000] (n=15) | 0.367 [0.235, 0.521] (n=15) | 13.3% [3.7%, 37.9%] (n=15) | 5706 [5307, 6175] (n=15) (same=15/15) |
| SQL-only | 0.267 [0.067, 0.533] (n=15) | 0.103 [0.000, 0.250] (n=15) | 0.497 [0.247, 0.733] (n=15) | 0.573 [0.394, 0.739] (n=15) | 33.3% [15.2%, 58.3%] (n=15) | 8371 [5275, 11161] (n=15) (same=15/15) |
| Hybrid (Decomposed) | 0.467 [0.300, 0.644] (n=15) | 0.839 [0.733, 0.933] (n=15) | 0.713 [0.467, 0.913] (n=15) | 0.764 [0.637, 0.863] (n=15) | 53.3% [30.1%, 75.2%] (n=15) | 9307 [6490, 11863] (n=15) (same=15/15) |

### P1: Fact-Substring Match by Question Type & Mode Applicability

| Question Type | N | RAG-only | SQL-only | Hybrid (Decomposed) |
| --- | --- | --- | --- | --- |
| RAG_ONLY (RAG-capable) | 5 | 40.0% [11.8%, 76.9%] (n=5) | 0.0% [0.0%, 43.4%] (n=5) | 60.0% [23.1%, 88.2%] (n=5) |
| SQL_ONLY (SQL-capable) | 4 | 0.0% [0.0%, 49.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) |
| HYBRID (Requires Hybrid) | 6 | 0.0% [0.0%, 39.0%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) |

### P1: Hybrid Performance by Difficulty Tier

| Difficulty | N | Faithfulness (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) |
| --- | --- | --- | --- | --- |
| Easy | 6 | 0.800 [0.467, 0.983] (n=6) | 0.876 [0.815, 0.922] (n=6) | 83.3% [43.6%, 97.0%] (n=6) |
| Medium | 5 | 0.780 [0.380, 1.000] (n=5) | 0.729 [0.471, 0.886] (n=5) | 40.0% [11.8%, 76.9%] (n=5) |
| Hard | 4 | 0.500 [0.000, 1.000] (n=4) | 0.640 [0.367, 0.824] (n=4) | 25.0% [4.6%, 69.9%] (n=4) |

## P1: Chunking & Top-K Ablation

### P1: Chunking & Top-K Retrieval Ablation (n=11 doc-bearing questions)

| Chunk Size (chars) | Top-K | Total Chunks | Source-File Precision@k (95% CI) | Context Recall (95% CI) | Retrieval Latency ms (95% CI) |
| --- | --- | --- | --- | --- | --- |
| 512 | 3 | 444 | 0.394 [0.333, 0.515] (n=11) | 0.769 [0.678, 0.864] (n=11) | 10.6 [8.5, 13.4] (n=11) |
| 512 | 5 | 444 | 0.273 [0.200, 0.364] (n=11) | 0.769 [0.678, 0.864] (n=11) | 8.0 [7.4, 8.7] (n=11) |
| 512 | 10 | 444 | 0.155 [0.118, 0.200] (n=11) | 0.769 [0.678, 0.864] (n=11) | 7.6 [7.1, 8.2] (n=11) |
| 1024 | 3 | 336 | 0.394 [0.333, 0.515] (n=11) | 0.769 [0.678, 0.864] (n=11) | 10.0 [7.4, 12.9] (n=11) |
| 1024 | 5 | 336 | 0.255 [0.200, 0.327] (n=11) | 0.784 [0.693, 0.879] (n=11) | 9.0 [7.6, 10.6] (n=11) |
| 1024 | 10 | 336 | 0.145 [0.100, 0.191] (n=11) | 0.784 [0.693, 0.879] (n=11) | 8.1 [7.1, 9.3] (n=11) |

## P2: Text-to-SQL Execution Accuracy & Model Scaling

### P2: Text-to-SQL Execution Accuracy — Held-Out (N=30) & Dev (N=13, 3 runs, temp=0, seed=42)

| Model | Split / Category | Valid SQL Rate (Wilson 95% CI) | Strict EX (HEADLINE, Wilson 95% CI) | Lenient EX (Wilson 95% CI) | JSON Router Compliance | Latency ms (95% CI) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Held-Out Set (HEADLINE, N=30) | 100.0% [88.6%, 100.0%] (n=30) | 86.7% [70.3%, 94.7%] (n=30) | 90.0% [74.4%, 96.5%] (n=30) | 100.0% | 739 [668, 811] (n=30) |
| qwen2.5-coder:7b | Dev Set Overall (N=13) | 100.0% [77.2%, 100.0%] (n=13) | 84.6% [57.8%, 95.7%] (n=13) | 76.9% [49.7%, 91.8%] (n=13) | 100.0% | 1344 [907, 1887] (n=13) |
| qwen2.5-coder:7b | Dev: Single-Table SELECT (N=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% | 1135 [637, 2106] (n=4) |
| qwen2.5-coder:7b | Dev: Multi-Table JOIN (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 100.0% | 1410 [1097, 1973] (n=3) |
| qwen2.5-coder:7b | Dev: GROUP BY Aggregation (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% | 698 [608, 863] (n=3) |
| qwen2.5-coder:7b | Dev: Hard Multi-Table & Subquery (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 33.3% [6.1%, 79.2%] (n=3) | 100.0% | 2202 [1357, 3835] (n=3) |

## P3: Adversarial RBAC, SQL Injection & Egress Audit

### P3: Adversarial RBAC, SQL Injection & Network Egress Audit

| Security Control | Checks / Scope | Measured Result | Status |
| --- | --- | --- | --- |
| ChromaDB Production RBAC | 0 queries | 0 leaks (student:q=0,leaks=0; faculty:q=0,leaks=0; hod:q=0,leaks=0; admin:q=0,leaks=0) | PASS |
| FastAPI TestClient RBAC | 3/3 | anon->student, 403 escalation, own-USN SQL | PASS |
| SQL Guard + Read-Only Execution | 10/10 | stopped_by={'_is_safe_sql': 10, 'execute_readonly_sql': 0, 'bypassed': 0} | PASS |
| Outbound Egress Audit (10 queries, offline HF) | 0 external AI/API hosts | mode=local-inference-with-tunnel, ngrok_active=True (scope: backend Python process only; Ollama, frontend and ngrok-agent processes not covered) | PASS |

## P4: Multi-Turn Context Resolution

### P4: Multi-Turn Follow-Up Resolution (N=12 chains, averaged across 3 runs)

| Chain Type | N | Stateless Accuracy (Wilson 95% CI) | Context-Rewritten Accuracy (Wilson 95% CI) | History Overhead est. tokens (95% CI) |
| --- | --- | --- | --- | --- |
| Pronoun Follow-Up | 3 | 33.3% [6.1%, 79.2%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 38 [35, 39] (n=3) |
| Ellipsis | 2 | 0.0% [0.0%, 65.8%] (n=2) | 100.0% [34.2%, 100.0%] (n=2) | 42 [33, 51] (n=2) |
| Topic Switch | 2 | 0.0% [0.0%, 65.8%] (n=2) | 0.0% [0.0%, 65.8%] (n=2) | 99 [98, 100] (n=2) |
| SQL->SQL Follow-Up | 2 | 50.0% [9.5%, 90.5%] (n=2) | 50.0% [9.5%, 90.5%] (n=2) | 54 [42, 65] (n=2) |
| RAG->SQL Carry-Over | 1 | 100.0% [20.7%, 100.0%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 59 [59, 59] (n=1) |
| Correction | 1 | 0.0% [0.0%, 79.3%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 32 [32, 32] (n=1) |
| No-History Control | 1 | 100.0% [20.7%, 100.0%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 36 [36, 36] (n=1) |
| OVERALL | 12 | 33.3% [13.8%, 60.9%] (n=12) | 75.0% [46.8%, 91.1%] (n=12) | 53 [41, 66] (n=12) |

## P5: Latency Waterfall

### P5: Stage-Separated Latency Waterfall (n=20 queries)

| Stage / Metric | P50 (ms) / Sys RAM | P95 (ms) / Ollama RSS |
| --- | --- | --- |
| RBAC Check (n=20) | 0.0 | 0.1 |
| Route & Rewrite (n=20) | 0.1 | 0.2 |
| Vector Search (n=20) | 0.0 | 27.6 |
| SQL Generation LLM (n=20) | 5686.5 | 7228.9 |
| SQL Execution SQLite (n=20) | 7.9 | 36.2 |
| Synthesis TTFT (n=20) | 4093.7 | 5784.5 |
| Synthesis Total (n=20) | 4452.4 | 6311.4 |
| Peak System RAM Used / Ollama RSS (MiB) | 2825.6 MiB | 50.5 MiB |
| Peak GPU VRAM (MiB) | 5280 MiB | N/A |

## P5: Common-Submit Concurrency Stress Test

### P5: Common-Submit Concurrency (Median of 3 repeats, Cold Start=4109.2 ms)

| N | Direct OK% | Direct P50 (ms) | Direct P95 (ms) | Direct Makespan (ms) | Prod Queue OK% | Prod Queue P50 (ms) | Prod Queue P95 (ms) | Prod Queue Makespan (ms) | SysRAM / OllamaRSS / VRAM (MiB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 100% | 106.1 | 106.1 | 106.1 | 100% | 104.1 | 104.1 | 104.1 | 2833.3 / 50.0 / 5124.0 |
| 5 | 100% | 284.0 | 409.5 | 423.2 | 100% | 294.3 | 500.1 | 524.8 | 2838.6 / 50.5 / 5124.0 |
| 10 | 100% | 453.0 | 734.9 | 766.0 | 100% | 547.1 | 963.0 | 1009.6 | 2826.8 / 50.6 / 5124.0 |
| 20 | 100% | 835.9 | 1429.8 | 1493.9 | 100% | 1063.3 | 1919.7 | 2012.1 | 2809.3 / 51.9 / 5124.0 |

## P6: Ingestion Scalability

### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 39.69 docs/s | 379.5 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 113.87 tables/s | 22774 rows/s | 0.24 MB (SQLite) |

## Generated Charts
### P1 Ablation Chart
![P1 Ablation Chart](eval_artifacts/p1_ragas_ablation.png)
### P2 SQL Accuracy Chart
![P2 SQL Accuracy Chart](eval_artifacts/p2_sql_accuracy.png)
### P5 Latency & Concurrency Chart
![P5 Latency & Concurrency Chart](eval_artifacts/p5_latency_concurrency.png)
