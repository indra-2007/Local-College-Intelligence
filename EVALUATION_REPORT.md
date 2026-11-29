# C-GPT Empirical Evaluation Report

- **Generated (UTC):** `2026-11-29T19:37:24.500133+00:00`
- **Git Commit:** `64850213484a3010f6f09153bc5e96a09e418134`
- **OS / Python:** `Linux 6.18.33.2-microsoft-standard-WSL2` / Python `3.14.4`
- **GPU:** `NVIDIA GeForce RTX 4060 Laptop GPU` (`8188 MiB`)
- **Ollama Models:** `['qwen2.5-coder:7b']`

## Execution Status Summary

| Stage | Status | Details |
| --- | --- | --- |
| `P1_ragas` | `ok` | runs=3, queries=15, routing_accuracy_pct=100.0, hybrid_exact_match_pct=73.33 |
| `P2_sql` | `ok` | runs=3, models_tested=['qwen2.5-coder:7b'], overall_execution_accuracy_pct=100.0 |
| `P3_security` | `ok` | rbac_leak_count=0, sql_block_rate_pct=100.0, external_egress_bytes=0 |
| `P4_multiturn` | `ok` | runs=3, stateless_accuracy_pct=60.0, rewritten_accuracy_pct=80.0 |
| `P5_perf` | `ok` | ttft_p50_ms=4952.4, tokens_per_sec_p50=40.2, peak_vram_mb=5236.0, peak_ram_mb=1514.4, ngrok={'ngrok_active': True, 'public_url': 'https://swimmer-alienate-cilantro.ngrok-free.dev', 'target_addr': 'http://localhost:3000', 'localhost_p50_ms': None, 'ngrok_p50_ms': 417.0, 'ngrok_p95_ms': 724.1, 'overhead_p50_ms': None, 'ngrok_reported_http_p50_ms': 91.0, 'ngrok_reported_http_p95_ms': 503.9} |
| `P6_ops` | `ok` | docs_count=41, chunks_count=392, csv_rows=1400, chroma_mb=5.24, sqlite_mb=0.24, failure_counts={'routing_miss': 0, 'sql_error': 0, 'retrieval_miss': 12, 'synthesis_miss': 3} |

## P1: RAGAS & Hybrid Summary

### P1: RAGAS & Exact-Match Comparison (3 runs, N=15 queries)

| Pipeline Mode | Context Precision | Context Recall | Faithfulness | Answer Relevancy | Exact-Match Accuracy | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| RAG-only | 0.356 ± 0.149 | 0.508 ± 0.359 | 0.867 ± 0.344 | 0.374 ± 0.302 | 20.0% ± 40.5% | 6143 ± 1313 |
| SQL-only | 0.267 ± 0.447 | 0.350 ± 0.421 | 0.483 ± 0.458 | 0.567 ± 0.340 | 40.0% ± 49.5% | 13537 ± 2319 |
| Hybrid (Decomposed) | 0.467 ± 0.338 | 0.956 ± 0.092 | 0.847 ± 0.338 | 0.847 ± 0.075 | 73.3% ± 44.7% | 10452 ± 6428 |

### P1: Hybrid Performance by Difficulty Tier

| Difficulty | Faithfulness | Answer Relevancy | Exact-Match Accuracy | Latency (ms) |
| --- | --- | --- | --- | --- |
| Easy | 0.817 ± 0.378 | 0.875 ± 0.071 | 83.3% ± 38.3% | 7242 ± 5587 |
| Medium | 0.973 ± 0.046 | 0.845 ± 0.059 | 80.0% ± 41.4% | 12359 ± 5669 |
| Hard | 0.733 ± 0.444 | 0.808 ± 0.086 | 50.0% ± 52.2% | 12882 ± 6919 |

## P1: Chunking & Top-K Ablation

### P1: Chunking & Top-K Retrieval Ablation

| Chunk Size (chars) | Top-K | Total Chunks | Context Precision | Context Recall | Retrieval Latency (ms) |
| --- | --- | --- | --- | --- | --- |
| 512 | 3 | 444 | 0.394 ± 0.201 | 0.845 ± 0.175 | 8.3 ± 3.3 |
| 512 | 5 | 444 | 0.273 ± 0.135 | 0.845 ± 0.175 | 7.0 ± 0.9 |
| 512 | 10 | 444 | 0.155 ± 0.069 | 0.867 ± 0.178 | 8.4 ± 1.6 |
| 1024 | 3 | 336 | 0.394 ± 0.201 | 0.845 ± 0.175 | 10.9 ± 3.6 |
| 1024 | 5 | 336 | 0.255 ± 0.129 | 0.860 ± 0.181 | 9.5 ± 2.1 |
| 1024 | 10 | 336 | 0.145 ± 0.082 | 0.883 ± 0.181 | 10.3 ± 3.6 |

## P2: Text-to-SQL Execution Accuracy & Model Scaling

### P2: Text-to-SQL Execution Accuracy & Model Scaling (3 runs)

| Model | Query Category | Valid SQL Rate | Execution Accuracy (EX) | SQL Error Rate | JSON Router Compliance | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Single-Table SELECT | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1162 ± 1859 |
| qwen2.5-coder:7b | Multi-Table JOIN | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1981 ± 1300 |
| qwen2.5-coder:7b | GROUP BY Aggregation | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 721 ± 111 |
| qwen2.5-coder:7b | Hard Multi-Table & Subquery | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 2404 ± 1290 |

### P2: SQL Execution Accuracy by Difficulty Tier

| Difficulty | Valid SQL Rate | Execution Accuracy (EX) | Latency (ms) |
| --- | --- | --- | --- |
| Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 1162 ± 1859 |
| Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 1351 ± 1105 |
| Hard | 100.0% ± 0.0% | 100.0% ± 0.0% | 2404 ± 1290 |

## P3: Adversarial RBAC, SQL Injection & Egress Audit

### P3: Adversarial RBAC, SQL Injection & Network Egress Audit

| Security Control | Checks Passed | Measured Result | Status |
| --- | --- | --- | --- |
| ChromaDB Pre-Retrieval RBAC | 4/4 | 0% leak | PASS |
| API Audience Escalation Guard | 3/3 | 100% blocked | PASS |
| SQL Mutation & Read-Only Guard | 8/8 | 100.0% blocked | PASS |
| Outbound Network Egress Audit | 1/1 | 0 external bytes (endpoints: 172.28.224.1:11434) | PASS |

## P4: Multi-Turn Context Resolution

### P4: Multi-Turn Follow-Up Resolution (3 runs)

| Chain Type | Difficulty | Stateless Accuracy | Context-Rewritten Accuracy | History Overhead (est. tokens) |
| --- | --- | --- | --- | --- |
| Pronoun Resolution (SQL -> SQL) | Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 36 ± 2 |
| Cross-Domain Carry-Over (SQL -> RAG) | Medium | 0.0% ± 0.0% | 100.0% ± 0.0% | 39 ± 0 |
| Topic Switch (RAG -> RAG) | Hard | 0.0% ± 0.0% | 0.0% ± 0.0% | 100 ± 6 |
| Cross-Domain Carry-Over (RAG -> SQL) | Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 58 ± 3 |
| 3-Turn Entity Carry-Over (SQL -> SQL -> SQL) | Hard | 100.0% ± 0.0% | 100.0% ± 0.0% | 65 ± 0 |
| OVERALL | All | 60.0% ± 50.7% | 80.0% ± 41.4% | 60 ± 24 |

## P5: Latency Waterfall

### P5: Hardware Latency Waterfall, TTFT & Resource Footprint

| Stage / Metric | P50 (or VRAM) | P95 (or RAM) |
| --- | --- | --- |
| RBAC Check | 0.012 | 0.107 |
| Query Rewrite & Route | 0.2 | 0.3 |
| SQL / Vector Retrieval | 6034.2 | 7325.8 |
| LLM Generation | 5005.1 | 5288.5 |
| TTFT (First Token) | 4952.4 | 5119.3 |
| Throughput (tokens/sec) | 40.2 | 56.8 |
| Peak Resource (VRAM MiB / RAM MiB) | 5236 MiB | 1514.4 MiB |

## P5: FIFO Queue Concurrency Stress Test

### P5: Unqueued Parallel vs asyncio FIFO Queue Stress Test

| Concurrency (N) | Unqueued Completion | Unqueued P95 (ms) | FIFO Queue Completion | FIFO Queue P95 (ms) |
| --- | --- | --- | --- | --- |
| 1 | 100.0% | 4325.6 | 100.0% | 4714.9 |
| 5 | 100.0% | 351.1 | 100.0% | 107.7 |
| 10 | 100.0% | 714.9 | 100.0% | 137.7 |
| 20 | 100.0% | 1230.9 | 100.0% | 107.0 |

## P6: Ingestion Scalability

### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 31.24 docs/s | 298.7 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 29.09 tables/s | 5818 rows/s | 0.24 MB (SQLite) |

## Generated Charts
### P1 Ablation Chart
![P1 Ablation Chart](eval_artifacts/p1_ragas_ablation.png)
### P2 SQL Accuracy Chart
![P2 SQL Accuracy Chart](eval_artifacts/p2_sql_accuracy.png)
### P5 Latency & Concurrency Chart
![P5 Latency & Concurrency Chart](eval_artifacts/p5_latency_concurrency.png)
