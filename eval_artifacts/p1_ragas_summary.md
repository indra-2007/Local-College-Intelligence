### P1: RAGAS-style (custom) Comparison (N=15 questions, averaged across 3 runs, temp=0, seed=42)

| Pipeline Mode | Source-File Precision@k (95% CI) | Context Recall (95% CI) | Faithfulness (self-judged) (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) | Latency ms (95% CI / Run Stability) |
| --- | --- | --- | --- | --- | --- | --- |
| RAG-only | 0.356 [0.278, 0.433] (n=15) | 0.453 [0.297, 0.603] (n=15) | 0.867 [0.667, 1.000] (n=15) | 0.358 [0.232, 0.507] (n=15) | 6.7% [1.2%, 29.8%] (n=15) | 6115 [5695, 6666] (n=15) (same=15/15) |
| SQL-only | 0.267 [0.067, 0.533] (n=15) | 0.103 [0.000, 0.250] (n=15) | 0.497 [0.247, 0.733] (n=15) | 0.560 [0.386, 0.722] (n=15) | 26.7% [10.9%, 52.0%] (n=15) | 8925 [5612, 11928] (n=15) (same=15/15) |
| Hybrid (Decomposed) | 0.467 [0.300, 0.644] (n=15) | 0.750 [0.644, 0.856] (n=15) | 0.713 [0.467, 0.913] (n=15) | 0.711 [0.592, 0.810] (n=15) | 26.7% [10.9%, 52.0%] (n=15) | 9907 [6832, 12693] (n=15) (same=15/15) |

### P1: Fact-Substring Match by Question Type & Mode Applicability

| Question Type | N | RAG-only | SQL-only | Hybrid (Decomposed) |
| --- | --- | --- | --- | --- |
| RAG_ONLY (RAG-capable) | 5 | 20.0% [3.6%, 62.4%] (n=5) | 0.0% [0.0%, 43.4%] (n=5) | 0.0% [0.0%, 43.4%] (n=5) |
| SQL_ONLY (SQL-capable) | 4 | 0.0% [0.0%, 49.0%] (n=4) | 75.0% [30.1%, 95.4%] (n=4) | 75.0% [30.1%, 95.4%] (n=4) |
| HYBRID (Requires Hybrid) | 6 | 0.0% [0.0%, 39.0%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) |

### P1: Hybrid Performance by Difficulty Tier

| Difficulty | N | Faithfulness (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) |
| --- | --- | --- | --- | --- |
| Easy | 6 | 0.800 [0.467, 0.983] (n=6) | 0.809 [0.695, 0.905] (n=6) | 50.0% [18.8%, 81.2%] (n=6) |
| Medium | 5 | 0.780 [0.380, 1.000] (n=5) | 0.676 [0.444, 0.832] (n=5) | 20.0% [3.6%, 62.4%] (n=5) |
| Hard | 4 | 0.500 [0.000, 1.000] (n=4) | 0.607 [0.338, 0.799] (n=4) | 0.0% [0.0%, 49.0%] (n=4) |
