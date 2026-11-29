### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 31.24 docs/s | 298.7 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 29.09 tables/s | 5818 rows/s | 0.24 MB (SQLite) |
