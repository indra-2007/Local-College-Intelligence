### P2: Text-to-SQL Execution Accuracy — Held-Out (N=30) & Dev (N=13, 3 runs, temp=0, seed=42)

| Model | Split / Category | Valid SQL Rate (Wilson 95% CI) | Strict EX (HEADLINE, Wilson 95% CI) | Lenient EX (Wilson 95% CI) | JSON Router Compliance | Latency ms (95% CI) |
| --- | --- | --- | --- | --- | --- | --- |
| qwen2.5-coder:7b | Held-Out Set (HEADLINE, N=30) | 100.0% [88.6%, 100.0%] (n=30) | 86.7% [70.3%, 94.7%] (n=30) | 90.0% [74.4%, 96.5%] (n=30) | 100.0% | 739 [668, 811] (n=30) |
| qwen2.5-coder:7b | Dev Set Overall (N=13) | 100.0% [77.2%, 100.0%] (n=13) | 84.6% [57.8%, 95.7%] (n=13) | 76.9% [49.7%, 91.8%] (n=13) | 100.0% | 1344 [907, 1887] (n=13) |
| qwen2.5-coder:7b | Dev: Single-Table SELECT (N=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% [51.0%, 100.0%] (n=4) | 100.0% | 1135 [637, 2106] (n=4) |
| qwen2.5-coder:7b | Dev: Multi-Table JOIN (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 100.0% | 1410 [1097, 1973] (n=3) |
| qwen2.5-coder:7b | Dev: GROUP BY Aggregation (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 100.0% | 698 [608, 863] (n=3) |
| qwen2.5-coder:7b | Dev: Hard Multi-Table & Subquery (N=3) | 100.0% [43.8%, 100.0%] (n=3) | 66.7% [20.8%, 93.9%] (n=3) | 33.3% [6.1%, 79.2%] (n=3) | 100.0% | 2202 [1357, 3835] (n=3) |
