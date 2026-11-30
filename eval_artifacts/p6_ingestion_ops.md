### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 39.69 docs/s | 379.5 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 113.87 tables/s | 22774 rows/s | 0.24 MB (SQLite) |
