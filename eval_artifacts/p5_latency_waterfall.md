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
