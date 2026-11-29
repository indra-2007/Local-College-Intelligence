# C-GPT Empirical Evaluation Report

- **Generated (UTC):** `2026-11-29T18:41:14.299516+00:00`
- **Git Commit:** `4daf4ae48b8cf991907a0deabddd9c68309461b3`
- **OS / Python:** `Linux 6.18.33.2-microsoft-standard-WSL2` / Python `3.14.4`
- **GPU:** `NVIDIA GeForce RTX 4060 Laptop GPU` (`8188 MiB`)
- **Ollama Models:** `['qwen2.5-coder:7b']`

## Execution Status Summary

| Stage | Status | Details |
| --- | --- | --- |
| `P1_ragas` | `ok` | runs=3, queries=15, routing_accuracy_pct=100.0, hybrid_exact_match_pct=68.89 |
| `P2_sql` | `ok` | runs=3, models_tested=['qwen2.5-coder:7b'], overall_execution_accuracy_pct=92.31 |
| `P3_security` | `ok` | rbac_leak_count=0, sql_block_rate_pct=100.0, external_egress_bytes=0 |
| `P4_multiturn` | `ok` | runs=3, stateless_accuracy_pct=60.0, rewritten_accuracy_pct=80.0 |
| `P5_perf` | `ok` | ttft_p50_ms=3983.2, tokens_per_sec_p50=33.8, peak_vram_mb=5236.0, peak_ram_mb=1509.5, ngrok={'ngrok_active': True, 'public_url': 'https://swimmer-alienate-cilantro.ngrok-free.dev', 'target_addr': 'http://localhost:3000', 'localhost_p50_ms': None, 'ngrok_p50_ms': 453.1, 'ngrok_p95_ms': 593.4, 'overhead_p50_ms': None, 'ngrok_reported_http_p50_ms': 90.6, 'ngrok_reported_http_p95_ms': 528.9} |
| `P6_ops` | `ok` | docs_count=41, chunks_count=392, csv_rows=1400, chroma_mb=5.24, sqlite_mb=0.24, failure_counts={'routing_miss': 0, 'sql_error': 6, 'retrieval_miss': 11, 'synthesis_miss': 3} |

## P1: RAGAS & Hybrid Summary

### P1: RAGAS & Exact-Match Comparison (3 runs, N=15 queries)

| Pipeline Mode | Context Precision | Context Recall | Faithfulness | Answer Relevancy | Exact-Match Accuracy | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| RAG-only | 0.356 ± 0.149 | 0.508 ± 0.359 | 0.867 ± 0.344 | 0.373 ± 0.300 | 20.0% ± 40.5% | 5804 ± 1223 |
| SQL-only | 0.267 ± 0.447 | 0.350 ± 0.421 | 0.503 ± 0.456 | 0.603 ± 0.323 | 40.0% ± 49.5% | 12577 ± 1858 |
| Hybrid (Decomposed) | 0.489 ± 0.334 | 0.926 ± 0.146 | 0.759 ± 0.412 | 0.764 ± 0.239 | 68.9% ± 46.8% | 10130 ± 6237 |

### P1: Hybrid Performance by Difficulty Tier

| Difficulty | Faithfulness | Answer Relevancy | Exact-Match Accuracy | Latency (ms) |
| --- | --- | --- | --- | --- |
| Easy | 0.650 ± 0.474 | 0.772 ± 0.258 | 66.7% ± 48.5% | 6821 ± 5293 |
| Medium | 0.910 ± 0.255 | 0.851 ± 0.059 | 86.7% ± 35.2% | 12069 ± 5356 |
| Hard | 0.733 ± 0.444 | 0.645 ± 0.309 | 50.0% ± 52.2% | 12670 ± 6759 |

## P1: Chunking & Top-K Ablation

### P1: Chunking & Top-K Retrieval Ablation

| Chunk Size (chars) | Top-K | Total Chunks | Context Precision | Context Recall | Retrieval Latency (ms) |
| --- | --- | --- | --- | --- | --- |
| 512 | 3 | 444 | 0.394 ± 0.201 | 0.845 ± 0.175 | 11.2 ± 4.9 |
| 512 | 5 | 444 | 0.273 ± 0.135 | 0.845 ± 0.175 | 8.2 ± 1.0 |
| 512 | 10 | 444 | 0.155 ± 0.069 | 0.867 ± 0.178 | 7.6 ± 1.5 |
| 1024 | 3 | 336 | 0.394 ± 0.201 | 0.845 ± 0.175 | 9.0 ± 2.8 |
| 1024 | 5 | 336 | 0.255 ± 0.129 | 0.860 ± 0.181 | 9.8 ± 2.9 |
| 1024 | 10 | 336 | 0.145 ± 0.082 | 0.883 ± 0.181 | 9.4 ± 2.5 |

## P2: Text-to-SQL Execution Accuracy & Model Scaling

### P2: Text-to-SQL Execution Accuracy & Model Scaling (3 runs)

| Model | Query Category | Valid SQL Rate | Execution Accuracy (EX) | SQL Error Rate | JSON Router Compliance | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Single-Table SELECT | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1161 ± 1868 |
| qwen2.5-coder:7b | Multi-Table JOIN | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 2114 ± 1238 |
| qwen2.5-coder:7b | GROUP BY Aggregation | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 773 ± 101 |
| qwen2.5-coder:7b | Hard Multi-Table & Subquery | 100.0% ± 0.0% | 66.7% ± 50.0% | 0.0% ± 0.0% | 100.0% | 2530 ± 1489 |

### P2: SQL Execution Accuracy by Difficulty Tier

| Difficulty | Valid SQL Rate | Execution Accuracy (EX) | Latency (ms) |
| --- | --- | --- | --- |
| Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 1161 ± 1868 |
| Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 1443 ± 1096 |
| Hard | 100.0% ± 0.0% | 66.7% ± 50.0% | 2530 ± 1489 |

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
| Topic Switch (RAG -> RAG) | Hard | 0.0% ± 0.0% | 0.0% ± 0.0% | 193 ± 18 |
| Cross-Domain Carry-Over (RAG -> SQL) | Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 60 ± 2 |
| 3-Turn Entity Carry-Over (SQL -> SQL -> SQL) | Hard | 100.0% ± 0.0% | 100.0% ± 0.0% | 65 ± 0 |
| OVERALL | All | 60.0% ± 50.7% | 80.0% ± 41.4% | 79 ± 61 |

## P5: Latency Waterfall

### P5: Hardware Latency Waterfall, TTFT & Resource Footprint

| Stage / Metric | P50 (or VRAM) | P95 (or RAM) |
| --- | --- | --- |
| RBAC Check | 0.016 | 0.062 |
| Query Rewrite & Route | 0.1 | 0.3 |
| SQL / Vector Retrieval | 5775.3 | 7093.7 |
| LLM Generation | 4208.1 | 5250.4 |
| TTFT (First Token) | 3983.2 | 5157.7 |
| Throughput (tokens/sec) | 33.8 | 57.2 |
| Peak Resource (VRAM MiB / RAM MiB) | 5236 MiB | 1509.5 MiB |

## P5: FIFO Queue Concurrency Stress Test

### P5: Unqueued Parallel vs asyncio FIFO Queue Stress Test

| Concurrency (N) | Unqueued Completion | Unqueued P95 (ms) | FIFO Queue Completion | FIFO Queue P95 (ms) |
| --- | --- | --- | --- | --- |
| 1 | 100.0% | 4926.2 | 100.0% | 4581.3 |
| 5 | 100.0% | 379.9 | 100.0% | 105.0 |
| 10 | 100.0% | 704.9 | 100.0% | 141.7 |
| 20 | 100.0% | 1324.0 | 100.0% | 99.7 |

## P6: Ingestion Scalability

### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 32.48 docs/s | 310.6 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 124.29 tables/s | 24859 rows/s | 0.24 MB (SQLite) |

## Generated Charts
### P1 Ablation Chart
![P1 Ablation Chart](eval_artifacts/p1_ragas_ablation.png)
### P2 SQL Accuracy Chart
![P2 SQL Accuracy Chart](eval_artifacts/p2_sql_accuracy.png)
### P5 Latency & Concurrency Chart
![P5 Latency & Concurrency Chart](eval_artifacts/p5_latency_concurrency.png)
