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
