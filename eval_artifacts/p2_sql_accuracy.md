### P2: Text-to-SQL Execution Accuracy & Model Scaling (3 runs)

| Model | Query Category | Valid SQL Rate | Execution Accuracy (EX) | SQL Error Rate | JSON Router Compliance | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Single-Table SELECT | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1162 ± 1859 |
| qwen2.5-coder:7b | Multi-Table JOIN | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1981 ± 1300 |
| qwen2.5-coder:7b | GROUP BY Aggregation | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 721 ± 111 |
| qwen2.5-coder:7b | Hard Multi-Table & Subquery | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 2404 ± 1290 |

### P2: SQL Execution Accuracy by Difficulty Tier

| Difficulty | Valid SQL Rate | Execution Accuracy (EX) | Latency (ms) |
| --- | --- | --- | --- |
| Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 1162 ± 1859 |
| Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 1351 ± 1105 |
| Hard | 100.0% ± 0.0% | 100.0% ± 0.0% | 2404 ± 1290 |
