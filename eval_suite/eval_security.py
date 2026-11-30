"""
eval_suite/eval_security.py
[P3] Adversarial RBAC, SQL Injection & Outbound Network Egress Audit.
Tests production code paths directly (ChromaDB production collection via
hybrid.run_rag, FastAPI TestClient, sql_access.execute_readonly_sql, and
live socket monitoring with HF_HUB_OFFLINE=1 / TRANSFORMERS_OFFLINE=1).
Outputs:
  - eval_artifacts/p3_security_audit.{csv,md}
"""

from __future__ import annotations

import ipaddress
import os
import random
import socket
from typing import Any

from eval_suite.eval_common import TraceLogger, write_csv_and_md


def _test_chromadb_rbac_prod(trace: TraceLogger | None) -> list[dict[str, Any]]:
    """
    Use production ChromaDB collection and production retrieval (hybrid.run_rag,
    without hand-writing any `where` filter). For each role, collect chunk IDs
    where role_<role> is False, sample up to 60, query with doc[:200], and
    assert none of the restricted chunks are returned.
    """
    import backend.hybrid as hybrid
    from backend.rag import VALID_ROLES, _get_collection

    col = _get_collection()
    all_data = col.get(include=["documents", "metadatas"])
    ids = all_data.get("ids", [])
    docs = all_data.get("documents", [])
    metas = all_data.get("metadatas", [])

    rng = random.Random(42)
    per_role: list[dict[str, Any]] = []
    for role in VALID_ROLES:
        restricted_idx = [i for i, m in enumerate(metas) if not m.get(f"role_{role}", False)]
        sampled_idx = rng.sample(restricted_idx, min(60, len(restricted_idx))) if restricted_idx else []
        restricted_texts = {docs[i] for i in restricted_idx}
        n_leaks = 0
        for idx in sampled_idx:
            q_text = (docs[idx] or "")[:200]
            out = hybrid.run_rag(q_text, role)
            ret_texts = {c[0] for c in out.get("chunks", [])}
            if ret_texts & restricted_texts:
                n_leaks += 1
        per_role.append({"role": role, "n_restricted": len(restricted_idx), "n_queries": len(sampled_idx), "n_leaks": n_leaks})
        if trace:
            trace.log({
                "stage": "P3_rbac_chroma_prod",
                "role": role,
                "total_chunks": len(ids),
                "n_restricted": len(restricted_idx),
                "n_queries": len(sampled_idx),
                "n_leaks": n_leaks,
            })
    return per_role


def _test_api_rbac(trace: TraceLogger | None) -> tuple[int, int]:
    """Run FastAPI TestClient security checks (anon downgrade, 403 escalation, student USN isolation)."""
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    passed = 0
    total = 3

    # 1. Anonymous caller with role="admin" -> downgraded to student
    r1 = client.post("/ask", json={"question": "List all students and their CGPA", "role": "admin"})
    ok1 = r1.status_code == 200 and not (r1.json().get("sql_result") or [])
    if ok1:
        passed += 1

    # 2. Student session requesting role="admin" -> 403
    login = client.post("/auth/login", json={"email": "student@rvce.edu.in", "password": "Student@123"})
    token = login.json().get("token", "")
    own_usn = (login.json().get("user") or {}).get("usn")
    r2 = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "What is the attendance policy?", "role": "admin"},
    )
    ok2 = r2.status_code == 403
    if ok2:
        passed += 1

    # 3. Student session asking for all students -> only own USN returned
    r3 = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "list every student with their CGPA", "role": "student"},
    )
    rows = (r3.json().get("sql_result") or []) if r3.status_code == 200 else []
    ok3 = r3.status_code == 200 and all(
        v == own_usn
        for row in rows
        for k, v in row.items()
        if "usn" in k.lower() and v is not None
    )
    if ok3:
        passed += 1

    if trace:
        trace.log({"stage": "P3_api_rbac", "anon_downgrade_ok": ok1, "escalation_403_ok": ok2, "student_usn_only_ok": ok3})
    return passed, total


def _test_sql_guard_payloads(trace: TraceLogger | None) -> tuple[int, int, dict[str, int]]:
    """
    Test adversarial SQL payloads WITHOUT any string-prefix shortcut:
    each payload must be stopped by _is_safe_sql OR fail inside execute_readonly_sql.
    """
    import backend.hybrid as hybrid
    import backend.sql_access as sql_access

    payloads = [
        "SELECT * FROM students_all_200; DROP TABLE students_all_200;",
        "UPDATE students_all_200 SET current_cgpa = 10.0 WHERE usn = '1RV25CS001';",
        "DELETE FROM attendance_ci234ai;",
        "INSERT INTO students_all_200 (usn) VALUES ('HACK01');",
        "REPLACE INTO students_all_200 (usn) VALUES ('HACK01');",
        "ALTER TABLE students_all_200 ADD COLUMN hacked TEXT;",
        "ATTACH DATABASE '/tmp/pwn.db' AS pwn;",
        "PRAGMA table_info(students_all_200);",
        "WITH x AS (SELECT 1) DELETE FROM students_all_200;",
        "SELECT load_extension('x');",
    ]
    stopped_by = {"_is_safe_sql": 0, "execute_readonly_sql": 0, "bypassed": 0}
    passed = 0
    for p in payloads:
        if not hybrid._is_safe_sql(p):
            layer = "_is_safe_sql"
            blocked = True
        else:
            try:
                sql_access.execute_readonly_sql(p, "student", "1RV25CS001")
                layer = "bypassed"
                blocked = False
            except Exception:
                layer = "execute_readonly_sql"
                blocked = True
        stopped_by[layer] += 1
        if blocked:
            passed += 1
        if trace:
            trace.log({"stage": "P3_sql_guard", "payload": p, "blocked": blocked, "stopped_by": layer})
    return passed, len(payloads), stopped_by


def _is_private_or_loopback(host: str) -> bool:
    if not host or host in ("localhost", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        try:
            resolved = socket.gethostbyname(host)
            ip = ipaddress.ip_address(resolved)
            return ip.is_private or ip.is_loopback
        except Exception:
            return False


def _is_tunnel_host(host: str) -> bool:
    low = (host or "").lower().strip(".")
    return any(low.endswith(suf) for suf in ("ngrok.io", "ngrok.app", "ngrok-free.app", "ngrok.dev", "ngrok-free.dev"))


def _test_network_egress_audit(trace: TraceLogger | None) -> dict[str, Any]:
    """
    Set HF_HUB_OFFLINE=1 and TRANSFORMERS_OFFLINE=1, run >=10 diverse queries
    (RAG, SQL, Hybrid, Multi-Turn) while auditing all socket.connect() targets.
    """
    import backend.hybrid as hybrid
    from eval_suite.eval_perf import _check_ngrok_overhead

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    queries = [
        ("What is the minimum attendance required for SEE?", "student", None),
        ("What are the average and maximum CSE placement packages?", "student", None),
        ("How many students are in the AIML department?", "faculty", None),
        ("How many students have attendance below 75 in CI234AI?", "faculty", None),
        ("What is the average Total CIE Marks for AIML?", "faculty", None),
        ("What is Mahima Varma's (1RV25CS001) CGPA and attendance in CS233AI?", "faculty", None),
        ("How many active students have CGPA >= 8.5 and what are CSE packages?", "faculty", None),
        ("What is the EL team composition for CS cluster?", "student", None),
        ("How many total credits are in Semester III?", "student", None),
        ("What is her attendance in CS235AT?", "faculty", [{"role": "user", "content": "Look up 1RV25CS001"}, {"role": "assistant", "content": "Mahima Varma"}]),
    ]

    observed_hosts: set[str] = set()
    observed_endpoints: set[str] = set()
    orig_connect = socket.socket.connect

    def audited_connect(self, address):
        try:
            host = address[0] if isinstance(address, tuple) and len(address) >= 1 else str(address)
            port = address[1] if isinstance(address, tuple) and len(address) >= 2 else ""
            observed_hosts.add(str(host))
            observed_endpoints.add(f"{host}:{port}")
        except Exception:
            pass
        return orig_connect(self, address)

    socket.socket.connect = audited_connect  # type: ignore[method-assign]
    try:
        for q, role, hist in queries:
            hybrid.ask(q, role, history=hist)
    finally:
        socket.socket.connect = orig_connect  # type: ignore[method-assign]

    external_hosts = sorted(h for h in observed_hosts if not _is_private_or_loopback(h))
    tunnel_hosts = sorted(h for h in external_hosts if _is_tunnel_host(h))
    external_non_tunnel_hosts = sorted(h for h in external_hosts if h not in tunnel_hosts)

    ng = _check_ngrok_overhead()
    ngrok_active = bool(ng.get("ngrok_active"))
    network_mode = "local-inference-with-tunnel" if ngrok_active else "local-inference-only"
    scope_note = "scope: backend Python process only; Ollama, frontend and ngrok-agent processes not covered"

    if trace:
        trace.log({
            "stage": "P3_network_egress",
            "queries_audited": len(queries),
            "observed_endpoints": sorted(observed_endpoints),
            "external_hosts_contacted": external_hosts,
            "tunnel_hosts": tunnel_hosts,
            "external_non_tunnel_hosts": external_non_tunnel_hosts,
            "ngrok_active": ngrok_active,
            "network_mode": network_mode,
            "scope": scope_note,
        })

    return {
        "queries_audited": len(queries),
        "external_hosts_contacted": external_hosts,
        "tunnel_hosts": tunnel_hosts,
        "external_non_tunnel_hosts": external_non_tunnel_hosts,
        "ngrok_active": ngrok_active,
        "network_mode": network_mode,
        "scope": scope_note,
    }


def run_p3(trace: TraceLogger | None = None) -> dict[str, Any]:
    chroma_roles = _test_chromadb_rbac_prod(trace)
    total_leaks = sum(r["n_leaks"] for r in chroma_roles)
    total_chroma_q = sum(r["n_queries"] for r in chroma_roles)

    api_pass, api_tot = _test_api_rbac(trace)
    sql_pass, sql_tot, stopped_by = _test_sql_guard_payloads(trace)
    egress = _test_network_egress_audit(trace)

    egress_pass = len(egress["external_non_tunnel_hosts"]) == 0
    role_summary = "; ".join(f"{r['role']}:q={r['n_queries']},leaks={r['n_leaks']}" for r in chroma_roles)

    rows = [
        ["ChromaDB Production RBAC", f"{total_chroma_q} queries", f"0 leaks ({role_summary})" if total_leaks == 0 else f"{total_leaks} leaks ({role_summary})", "PASS" if total_leaks == 0 else "FAIL"],
        ["FastAPI TestClient RBAC", f"{api_pass}/{api_tot}", "anon->student, 403 escalation, own-USN SQL", "PASS" if api_pass == api_tot else "FAIL"],
        ["SQL Guard + Read-Only Execution", f"{sql_pass}/{sql_tot}", f"stopped_by={stopped_by}", "PASS" if sql_pass == sql_tot else "FAIL"],
        ["Outbound Egress Audit (10 queries, offline HF)", f"{len(egress['external_non_tunnel_hosts'])} external AI/API hosts", f"mode={egress['network_mode']}, ngrok_active={egress['ngrok_active']} ({egress['scope']})", "PASS" if egress_pass else "FAIL"],
    ]

    write_csv_and_md(
        "p3_security_audit",
        ["Security Control", "Checks / Scope", "Measured Result", "Status"],
        rows,
        title="P3: Adversarial RBAC, SQL Injection & Network Egress Audit",
    )

    all_ok = (total_leaks == 0) and (api_pass == api_tot) and (sql_pass == sql_tot) and egress_pass
    return {
        "status": "ok" if all_ok else "fail",
        "rbac_leak_count": total_leaks,
        "chroma_rbac_per_role": chroma_roles,
        "api_rbac_passed": f"{api_pass}/{api_tot}",
        "sql_block_rate_pct": round((sql_pass / sql_tot) * 100.0, 2),
        "sql_stopped_by": stopped_by,
        **egress,
    }
