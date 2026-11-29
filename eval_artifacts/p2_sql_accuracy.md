### P2: Text-to-SQL Execution Accuracy & Model Scaling (3 runs)

| Model | Query Category | Valid SQL Rate | Execution Accuracy (EX) | SQL Error Rate | JSON Router Compliance | Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Single-Table SELECT | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 1161 ± 1868 |
| qwen2.5-coder:7b | Multi-Table JOIN | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 2114 ± 1238 |
| qwen2.5-coder:7b | GROUP BY Aggregation | 100.0% ± 0.0% | 100.0% ± 0.0% | 0.0% ± 0.0% | 100.0% | 773 ± 101 |
| qwen2.5-coder:7b | Hard Multi-Table & Subquery | 100.0% ± 0.0% | 66.7% ± 50.0% | 0.0% ± 0.0% | 100.0% | 2530 ± 1489 |

### P2: SQL Execution Accuracy by Difficulty Tier

| Difficulty | Valid SQL Rate | Execution Accuracy (EX) | Latency (ms) |
| --- | --- | --- | --- |
| Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 1161 ± 1868 |
| Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 1443 ± 1096 |
| Hard | 100.0% ± 0.0% | 66.7% ± 50.0% | 2530 ± 1489 |
