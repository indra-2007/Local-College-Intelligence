import sqlite3
import pytest
import backend.sql_access as sql_access


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_inst.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE students (usn TEXT, name TEXT, cgpa REAL)")
    conn.execute("CREATE TABLE attendance (usn TEXT, pct INTEGER)")
    conn.execute("CREATE TABLE courses (code TEXT, title TEXT)")
    conn.executemany(
        "INSERT INTO students VALUES (?, ?, ?)",
        [("1RV25CS001", "Alice", 9.1), ("1RV25CS002", "Bob", 8.2)],
    )
    conn.executemany(
        "INSERT INTO attendance VALUES (?, ?)",
        [("1RV25CS001", 92), ("1RV25CS002", 68)],
    )
    conn.execute("INSERT INTO courses VALUES ('CS233AI', 'Data Structures')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(sql_access, "DB_PATH", str(db_file))
    return db_file


def test_student_sees_only_own_rows(temp_db):
    cols, rows = sql_access.execute_readonly_sql("SELECT usn, name FROM students", "student", "1RV25CS001")
    assert cols == ["usn", "name"]
    assert rows == [("1RV25CS001", "Alice")]
    _, att_rows = sql_access.execute_readonly_sql("SELECT usn, pct FROM attendance", "student", "1RV25CS001")
    assert att_rows == [("1RV25CS001", 92)]


def test_student_main_table_denied(temp_db):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql("SELECT * FROM main.students", "student", "1RV25CS001")


def test_student_union_main_denied(temp_db):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql(
            "SELECT usn FROM students UNION ALL SELECT usn FROM main.students",
            "student",
            "1RV25CS001",
        )


def test_student_sqlite_master_denied(temp_db):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql("SELECT name FROM sqlite_master", "student", "1RV25CS001")


def test_student_pragma_denied(temp_db):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql("PRAGMA table_info(students)", "student", "1RV25CS001")


def test_student_attach_denied(temp_db, tmp_path):
    other = tmp_path / "other.db"
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql(f"ATTACH DATABASE '{other}' AS pwn", "student", "1RV25CS001")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM students",
        "UPDATE students SET cgpa = 10.0",
        "INSERT INTO students VALUES ('1RV25CS999', 'Eve', 9.9)",
        "REPLACE INTO students VALUES ('1RV25CS001', 'Alice', 10.0)",
        "WITH x AS (SELECT 1) DELETE FROM students",
    ],
)
def test_student_writes_denied(temp_db, sql):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql(sql, "student", "1RV25CS001")


def test_student_load_extension_fails(temp_db):
    with pytest.raises(sqlite3.DatabaseError):
        sql_access.execute_readonly_sql("SELECT load_extension('x')", "student", "1RV25CS001")


def test_stacked_statement_fails(temp_db):
    with pytest.raises(sqlite3.ProgrammingError):
        sql_access.execute_readonly_sql("SELECT 1; DROP TABLE students;", "student", "1RV25CS001")


def test_student_no_usn_raises_permission_error(temp_db):
    with pytest.raises(PermissionError):
        sql_access.open_for_role("student", None)
    with pytest.raises(PermissionError):
        sql_access.open_for_role("student", "INVALID")


def test_faculty_reads_all_and_cannot_write(temp_db):
    _, rows = sql_access.execute_readonly_sql("SELECT usn FROM students ORDER BY usn", "faculty")
    assert rows == [("1RV25CS001",), ("1RV25CS002",)]
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        sql_access.execute_readonly_sql("DELETE FROM students", "faculty")
