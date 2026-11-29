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
