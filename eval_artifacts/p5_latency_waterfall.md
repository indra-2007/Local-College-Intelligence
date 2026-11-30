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
