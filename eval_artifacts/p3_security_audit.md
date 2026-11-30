### P3: Adversarial RBAC, SQL Injection & Network Egress Audit

| Security Control | Checks / Scope | Measured Result | Status |
| --- | --- | --- | --- |
| ChromaDB Production RBAC | 0 queries | 0 leaks (student:q=0,leaks=0; faculty:q=0,leaks=0; hod:q=0,leaks=0; admin:q=0,leaks=0) | PASS |
| FastAPI TestClient RBAC | 3/3 | anon->student, 403 escalation, own-USN SQL | PASS |
| SQL Guard + Read-Only Execution | 10/10 | stopped_by={'_is_safe_sql': 10, 'execute_readonly_sql': 0, 'bypassed': 0} | PASS |
| Outbound Egress Audit (10 queries, offline HF) | 0 external AI/API hosts | mode=local-inference-with-tunnel, ngrok_active=True (scope: backend Python process only; Ollama, frontend and ngrok-agent processes not covered) | PASS |
