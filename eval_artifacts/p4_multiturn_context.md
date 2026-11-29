### P4: Multi-Turn Follow-Up Resolution (3 runs)

| Chain Type | Difficulty | Stateless Accuracy | Context-Rewritten Accuracy | History Overhead (est. tokens) |
| --- | --- | --- | --- | --- |
| Pronoun Resolution (SQL -> SQL) | Easy | 100.0% ± 0.0% | 100.0% ± 0.0% | 36 ± 2 |
| Cross-Domain Carry-Over (SQL -> RAG) | Medium | 0.0% ± 0.0% | 100.0% ± 0.0% | 39 ± 0 |
| Topic Switch (RAG -> RAG) | Hard | 0.0% ± 0.0% | 0.0% ± 0.0% | 193 ± 18 |
| Cross-Domain Carry-Over (RAG -> SQL) | Medium | 100.0% ± 0.0% | 100.0% ± 0.0% | 60 ± 2 |
| 3-Turn Entity Carry-Over (SQL -> SQL -> SQL) | Hard | 100.0% ± 0.0% | 100.0% ± 0.0% | 65 ± 0 |
| OVERALL | All | 60.0% ± 50.7% | 80.0% ± 41.4% | 79 ± 61 |
