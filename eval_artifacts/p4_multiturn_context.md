### P4: Multi-Turn Follow-Up Resolution (N=12 chains, averaged across 3 runs)

| Chain Type | N | Stateless Accuracy (Wilson 95% CI) | Context-Rewritten Accuracy (Wilson 95% CI) | History Overhead est. tokens (95% CI) |
| --- | --- | --- | --- | --- |
| Pronoun Follow-Up | 3 | 33.3% [6.1%, 79.2%] (n=3) | 100.0% [43.8%, 100.0%] (n=3) | 38 [35, 39] (n=3) |
| Ellipsis | 2 | 0.0% [0.0%, 65.8%] (n=2) | 100.0% [34.2%, 100.0%] (n=2) | 42 [33, 51] (n=2) |
| Topic Switch | 2 | 0.0% [0.0%, 65.8%] (n=2) | 0.0% [0.0%, 65.8%] (n=2) | 99 [98, 100] (n=2) |
| SQL->SQL Follow-Up | 2 | 50.0% [9.5%, 90.5%] (n=2) | 50.0% [9.5%, 90.5%] (n=2) | 54 [42, 65] (n=2) |
| RAG->SQL Carry-Over | 1 | 100.0% [20.7%, 100.0%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 59 [59, 59] (n=1) |
| Correction | 1 | 0.0% [0.0%, 79.3%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 32 [32, 32] (n=1) |
| No-History Control | 1 | 100.0% [20.7%, 100.0%] (n=1) | 100.0% [20.7%, 100.0%] (n=1) | 36 [36, 36] (n=1) |
| OVERALL | 12 | 33.3% [13.8%, 60.9%] (n=12) | 75.0% [46.8%, 91.1%] (n=12) | 53 [41, 66] (n=12) |
