### P1: RAGAS-style (custom) Comparison (N=15 questions, averaged across 3 runs, temp=0, seed=42)

| Pipeline Mode | Source-File Precision@k (95% CI) | Context Recall (95% CI) | Faithfulness (self-judged) (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) | Latency ms (95% CI / Run Stability) |
| --- | --- | --- | --- | --- | --- | --- |
| RAG-only | 0.356 [0.278, 0.433] (n=15) | 0.475 [0.308, 0.642] (n=15) | 0.867 [0.667, 1.000] (n=15) | 0.367 [0.235, 0.521] (n=15) | 13.3% [3.7%, 37.9%] (n=15) | 5706 [5307, 6175] (n=15) (same=15/15) |
| SQL-only | 0.267 [0.067, 0.533] (n=15) | 0.103 [0.000, 0.250] (n=15) | 0.497 [0.247, 0.733] (n=15) | 0.573 [0.394, 0.739] (n=15) | 33.3% [15.2%, 58.3%] (n=15) | 8371 [5275, 11161] (n=15) (same=15/15) |
| Hybrid (Decomposed) | 0.467 [0.300, 0.644] (n=15) | 0.839 [0.733, 0.933] (n=15) | 0.713 [0.467, 0.913] (n=15) | 0.764 [0.637, 0.863] (n=15) | 53.3% [30.1%, 75.2%] (n=15) | 9307 [6490, 11863] (n=15) (same=15/15) |

### P1: Fact-Substring Match by Question Type & Mode Applicability

| Question Type | N | RAG-only | SQL-only | Hybrid (Decomposed) |
| --- | --- | --- | --- | --- |
| RAG_ONLY (RAG-capable) | 5 | 40.0% [11.8%, 76.9%] (n=5) | 0.0% [0.0%, 43.4%] (n=5) | 60.0% [23.1%, 88.2%] (n=5) |
| SQL_ONLY (SQL-capable) | 4 | 0.0% [0.0%, 49.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) |
| HYBRID (Requires Hybrid) | 6 | 0.0% [0.0%, 39.0%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) | 16.7% [3.0%, 56.4%] (n=6) |

### P1: Hybrid Performance by Difficulty Tier

| Difficulty | N | Faithfulness (95% CI) | Answer Relevancy (95% CI) | Fact-Substring Match (Wilson 95% CI) |
| --- | --- | --- | --- | --- |
| Easy | 6 | 0.800 [0.467, 0.983] (n=6) | 0.876 [0.815, 0.922] (n=6) | 83.3% [43.6%, 97.0%] (n=6) |
| Medium | 5 | 0.780 [0.380, 1.000] (n=5) | 0.729 [0.471, 0.886] (n=5) | 40.0% [11.8%, 76.9%] (n=5) |
| Hard | 4 | 0.500 [0.000, 1.000] (n=4) | 0.640 [0.367, 0.824] (n=4) | 25.0% [4.6%, 69.9%] (n=4) |
