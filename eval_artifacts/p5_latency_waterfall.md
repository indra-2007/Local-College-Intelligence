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
