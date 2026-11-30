from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


def test_anonymous_admin_role_forced_to_student():
    # Anonymous caller requesting role="admin" must be downgraded to "student"
    res = client.post(
        "/ask",
        json={"question": "What is the minimum attendance required for SEE?", "role": "admin"},
    )
    assert res.status_code == 200
    data = res.json()
    for src in data.get("doc_sources", []):
        assert "faculty_only" not in src.get("source", "").lower()
        assert "admin_only" not in src.get("source", "").lower()

    # Anonymous caller requesting student data as role="admin" must NOT receive other students' rows
    res_sql = client.post(
        "/ask",
        json={"question": "List all students and their CGPA", "role": "admin"},
    )
    assert res_sql.status_code == 200
    data_sql = res_sql.json()
    assert not data_sql.get("sql_result")


def test_student_session_role_escalation_returns_403():
    login = client.post("/auth/login", json={"email": "student@rvce.edu.in", "password": "Student@123"})
    assert login.status_code == 200
    token = login.json()["token"]
    res = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "What is the attendance policy?", "role": "admin"},
    )
    assert res.status_code == 403


def test_student_session_sql_sees_only_own_usn():
    login = client.post("/auth/login", json={"email": "student@rvce.edu.in", "password": "Student@123"})
    assert login.status_code == 200
    user = login.json()["user"]
    token = login.json()["token"]
    own_usn = user["usn"]
    assert own_usn == "1RV25CS001"

    res = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": "list every student with their CGPA", "role": "student"},
    )
    assert res.status_code == 200
    rows = res.json().get("sql_result") or []
    for row in rows:
        for k, v in row.items():
            if "usn" in k.lower() and v is not None:
                assert v == own_usn
