"""
backend/sql_access.py
Code-enforced read-only SQLite access and per-student row-level isolation.
"""

import re
import sqlite3
from backend.config import DB_PATH

USN_RE = re.compile(r"^1RV\d{2}[A-Z]{2}\d{3}$")
STUDENT_PUBLIC_TABLES: set[str] = set()  # explicit allow-list; default = none


def _tables_with_usn(conn: sqlite3.Connection) -> list[str]:
    out = []
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        cols = [c[1].lower() for c in conn.execute(f'PRAGMA table_info("{t}")')]
        if "usn" in cols:
            out.append(t)
    return out


def open_for_role(role: str, usn: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    if role != "student":
        return conn
    if not usn or not USN_RE.match(usn):
        conn.close()
        raise PermissionError("No student record is linked to this account.")
    for t in _tables_with_usn(conn):  # TEMP views shadow the real tables for this connection only
        conn.execute(f'CREATE TEMP VIEW "{t}" AS SELECT * FROM main."{t}" WHERE usn = \'{usn}\'')
    public = {t.lower() for t in STUDENT_PUBLIC_TABLES}

    def authorizer(action, a1, a2, dbname, source):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if source is not None or dbname == "temp":
                return sqlite3.SQLITE_OK
            if dbname == "main" and (a1 or "").lower() in public:
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY  # PRAGMA, ATTACH, sqlite_master, writes, direct main.<table>

    conn.set_authorizer(authorizer)
    return conn


def execute_readonly_sql(
    sql: str,
    role: str,
    usn: str | None = None,
    max_rows: int = 500,
) -> tuple[list[str], list[tuple]]:
    conn = open_for_role(role, usn)
    try:
        cur = conn.execute(sql)  # sqlite3 rejects stacked statements
        cols = [d[0] for d in (cur.description or [])]
        return cols, cur.fetchmany(max_rows)
    finally:
        conn.close()
