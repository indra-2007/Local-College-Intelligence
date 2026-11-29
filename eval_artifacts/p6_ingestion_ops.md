### P6: Ingestion Scalability & Storage Footprint

| Pipeline | Files | Units (Chunks/Rows) | File Throughput | Unit Throughput | Disk Footprint |
| --- | --- | --- | --- | --- | --- |
| Markdown RAG Ingestion | 41 | 392 | 32.48 docs/s | 310.6 chunks/s | 5.24 MB (ChromaDB) |
| Structured CSV -> SQLite | 7 | 1400 | 124.29 tables/s | 24859 rows/s | 0.24 MB (SQLite) |
