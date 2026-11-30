"""
Institutional AI Backend
Pipeline: Upload CSV → SQLite → LLM generates SQL → Python executes SQL → result returned
"""

import os
import sqlite3
import re
import io
import requests
import pandas as pd
from fastapi import FastAPI, UploadFile, File, HTTPException, Request, Header
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional

# ─── Config ───────────────────────────────────────────────────────────────────
from backend.config import DB_PATH, DEFAULT_MODEL, OLLAMA_GENERATE_URL, STRUCTURED_DIR, DOCS_DIR as UNSTRUCTURED_DIR
import backend.llm_service as llm_service

_ROLE_RANK = {"student": 0, "faculty": 1, "hod": 2, "admin": 3}


def _optional_current_user(authorization: Optional[str]):
    """Validate Bearer token when supplied; return None if omitted."""
    if not authorization:
        return None
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header.")
    token = authorization.split("Bearer ", 1)[1].strip()
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Session expired or invalid token.")
    return user


def _enforce_audience(requested_role: str, user: Optional[dict]) -> str:
    requested = requested_role.strip().lower()
    if requested not in _ROLE_RANK:
        raise HTTPException(status_code=400, detail=f"Invalid role '{requested_role}'.")
    if user is None:
        return "student"  # never trust a client-supplied role without a session
    session_role = str(user.get("role", "student")).lower()
    if _ROLE_RANK[requested] > _ROLE_RANK.get(session_role, 0):
        raise HTTPException(status_code=403, detail="Forbidden")
    return requested


def _require_staff(user: Optional[dict]):
    if user is not None and str(user.get("role", "student")).lower() == "student":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: students cannot upload, replace, or delete campus datasets.",
        )

app = FastAPI(title="Institutional AI Backend", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Next.js server proxies all requests — browsers never hit this directly
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    """
    1. Create auth/chat DB tables and seed dev accounts if not present.
    2. Auto-load structured data from structured_data/ into SQLite if tables are missing.
    3. Warmup Ollama so the first real query isn't slow.
    """
    # Ensure auth + chat persistence tables exist
    from backend.auth_storage import init_storage_db as _init_db
    _init_db()

    # Auto-load structured datasets into SQLite if database has no tables yet
    try:
        from backend.load_structured import load_all_structured
        if not list_tables():
            load_all_structured(overwrite=False)
    except Exception as e:
        print(f"[startup] Note on structured data sync: {e}")

    # ── Stage 1: Pre-load RAG singletons (embedder + ChromaDB collection) ──
    print("[startup] Pre-loading RAG embedder and ChromaDB collection ...")
    try:
        from backend.rag import _get_embedder, _get_collection
        _get_embedder()
        _get_collection()
        print("[startup] ✓ RAG embedder and ChromaDB collection loaded.")
    except Exception as e:
        print(f"[startup] ⚠ RAG pre-load note: {e}")

    # ── Stage 2: LLM warmup — load model weights into GPU VRAM ──────────
    print("[startup] Warming up LLM (loading weights into GPU VRAM) ...")
    try:
        llm_service.generate(
            prompt="hi",
            model=llm_service.get_active_model(),
            num_predict=1,
            num_ctx=2048,
        )
        print("[startup] ✓ LLM loaded into GPU VRAM.")
    except Exception:
        pass  # non-fatal — server still starts even if Ollama is not yet up

    # ── Stage 3: Full end-to-end RAG pipeline warmup ─────────────────────
    # Runs a real question through embed → chroma → LLM so the first actual
    # user query has zero cold-start latency.
    print("[startup] Running full RAG pipeline warmup ...")
    try:
        from backend.rag import answer_question
        answer_question("What is the minimum attendance required?", "student")
        print("[startup] ✓ RAG pipeline fully warm — first query will be instant.")
    except Exception as e:
        print(f"[startup] ⚠ RAG warmup query failed (server still starts): {e}")


# ─── Helpers ──────────────────────────────────────────────────────────────────

def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return sqlite3.connect(DB_PATH)


def list_tables():
    conn = get_db()
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
    tables = [row[0] for row in cur.fetchall()]
    conn.close()
    return tables


def get_schema():
    """
    Return (table_names_list, schema_text) with sample rows and distinct
    categorical values so the LLM maps user terms to exact cell values.
    """
    conn = get_db()
    try:
        return llm_service.build_schema_context(conn)
    finally:
        conn.close()


def is_safe_sql(sql: str) -> bool:
    """Block destructive SQL — LLM output is never trusted for writes."""
    forbidden = ["drop", "delete", "update", "insert", "alter", "truncate", "create", "attach"]
    return not any(word in sql.lower() for word in forbidden)


def extract_sql(raw: str) -> str:
    """Strip markdown fences and explanatory text, return just the SQL."""
    # Try ```sql ... ``` block first
    match = re.search(r"```(?:sql)?\s*(SELECT.*?)```", raw, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip().rstrip(";]").strip()
    # Fall back: grab everything from first SELECT to end of string
    match = re.search(r"(SELECT\b.*)", raw, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip().rstrip(";]").strip()
    return raw.strip().rstrip(";]").strip()


# ─── Model Management Routes ──────────────────────────────────────────────────

@app.get("/models")
def get_models():
    """Return all models currently installed in Ollama."""
    try:
        models = llm_service.get_installed_models()
        return {
            "models": [m["name"] for m in models],
            "active": llm_service.get_active_model(),
        }
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/models/active")
def get_active_model():
    """Return the currently active generation model."""
    return {"active_model": llm_service.get_active_model()}


class SetModelRequest(BaseModel):
    model: str


@app.post("/models/active")
def set_active_model(req: SetModelRequest):
    """
    Switch the active generation model.
    Model must already be installed in Ollama — never auto-downloads.
    """
    try:
        llm_service.set_active_model(req.model)
        return {"status": "ok", "active_model": req.model}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


# ─── Health & Tables ──────────────────────────────────────────────────────────

import subprocess


@app.get("/gpu")
def gpu_stats():
    """Return live GPU stats from nvidia-smi (runs on the server machine)."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.total,memory.used,memory.free,temperature.gpu,name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return {"available": False, "error": result.stderr.strip()}

        line = result.stdout.strip().split("\n")[0]
        parts = [p.strip() for p in line.split(",")]
        return {
            "available": True,
            "gpu_util_pct": int(parts[0]),
            "mem_total_mb": int(parts[1]),
            "mem_used_mb": int(parts[2]),
            "mem_free_mb": int(parts[3]),
            "temperature_c": int(parts[4]),
            "gpu_name": parts[5],
        }
    except FileNotFoundError:
        return {"available": False, "error": "nvidia-smi not found"}
    except Exception as e:
        return {"available": False, "error": str(e)}


@app.get("/health")
def health():
    return {
        "status": "ok",
        "db": DB_PATH,
        "tables": list_tables(),
        "active_model": llm_service.get_active_model(),
        "ollama_url": OLLAMA_GENERATE_URL,
    }


@app.get("/tables")
def get_tables():
    tables = list_tables()
    if not tables:
        try:
            from backend.load_structured import load_all_structured
            load_all_structured(overwrite=False)
            tables = list_tables()
        except Exception:
            pass
    conn = get_db()
    result = {}
    for t in tables:
        cur = conn.execute(f"SELECT COUNT(*) FROM {t};")
        result[t] = {"rows": cur.fetchone()[0]}
    conn.close()
    return {"tables": result}


# ─── Upload ───────────────────────────────────────────────────────────────────

@app.post("/upload")
async def upload_file(file: UploadFile = File(...), authorization: Optional[str] = Header(default=None)):
    """
    Receive a file from the frontend:
    - If .md / .txt: Save to DOCS_DIR and rebuild RAG ChromaDB index.
    - If .csv / .xlsx / .xls / .json / .sql: Save to STRUCTURED_DIR and load into SQLite.
    """
    user = _optional_current_user(authorization)
    _require_staff(user)

    filename = file.filename or "upload"
    name, ext = os.path.splitext(filename)
    ext = ext.lower()

    raw_bytes = await file.read()

    # ── 1. Unstructured documents for RAG (.md, .txt) ──
    if ext in (".md", ".txt"):
        os.makedirs(UNSTRUCTURED_DIR, exist_ok=True)
        clean_filename = re.sub(r"[^\w\.\-]", "_", filename)
        target_path = os.path.join(UNSTRUCTURED_DIR, clean_filename)
        with open(target_path, "wb") as f:
            f.write(raw_bytes)

        # Trigger RAG ingest
        try:
            import backend.ingest as ingest
            ingest.build_index()
            # Invalidate cached Chroma collection in rag.py
            import backend.rag as rag
            rag._chroma_col = None
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"File saved to {clean_filename}, but document indexing failed: {e}",
            )

        return {
            "status": "ok",
            "type": "unstructured",
            "filename": clean_filename,
            "saved_path": f"unstructured_data/synthetic/{clean_filename}",
            "message": f"Saved to unstructured_data/synthetic/{clean_filename} and indexed into ChromaDB.",
        }

    # ── 2. Structured data for SQL (.csv, .xlsx, .xls, .json, .sql) ──
    table_name = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")
    if not table_name:
        raise HTTPException(status_code=400, detail="Invalid filename")

    os.makedirs(STRUCTURED_DIR, exist_ok=True)
    clean_filename = re.sub(r"[^\w\.\-]", "_", filename)
    target_path = os.path.join(STRUCTURED_DIR, clean_filename)
    with open(target_path, "wb") as f:
        f.write(raw_bytes)

    if ext == ".sql":
        try:
            sql_text = raw_bytes.decode("utf-8", errors="ignore")
            conn = get_db()
            conn.executescript(sql_text)
            conn.commit()
            conn.close()
            return {
                "status": "ok",
                "type": "structured",
                "table": table_name,
                "saved_path": f"structured_data/{clean_filename}",
                "message": f"Saved to structured_data/{clean_filename} and executed SQL into SQLite.",
            }
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Failed to execute SQL script: {e}")

    try:
        def _read(raw: bytes, ext: str, skip: int = 0):
            if ext in (".csv", ""):
                return pd.read_csv(io.BytesIO(raw), skiprows=skip)
            return pd.read_excel(io.BytesIO(raw), skiprows=skip)

        def _has_title_row(df) -> bool:
            """Return True if the first row looks like a banner/title, not real headers."""
            unnamed = sum(1 for c in df.columns if str(c).startswith("Unnamed:"))
            first = str(df.columns[0])
            if unnamed > len(df.columns) / 2:
                return True
            if len(first) > 25 and (" " in first or "&" in first):
                return True
            return False

        if ext in (".csv", ""):
            df = _read(raw_bytes, ext)
            if _has_title_row(df):
                df = _read(raw_bytes, ext, skip=1)
        elif ext in (".xlsx", ".xls"):
            df = _read(raw_bytes, ext)
            if _has_title_row(df):
                df = _read(raw_bytes, ext, skip=1)
        elif ext == ".json":
            df = pd.read_json(io.BytesIO(raw_bytes))
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported format '{ext}'. Use CSV, XLSX, JSON, SQL, or MD/TXT.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Could not parse file: {e}")

    df.columns = [re.sub(r"[^a-z0-9_]", "_", str(c).strip().lower()) for c in df.columns]

    # Clean percentage strings → real numbers
    for col in df.select_dtypes(include=['object', 'str']).columns:
        non_null = df[col].dropna()
        if len(non_null) == 0:
            continue
        str_vals = non_null.astype(str).str.strip()
        pct_matches = str_vals[str_vals.str.match(r"^\d+(\.\d+)?%$")]
        if len(pct_matches) > 0 and (len(pct_matches) / len(str_vals)) > 0.5:
            df[col] = pd.to_numeric(
                df[col].astype(str).str.strip().str.rstrip("%"),
                errors="coerce",
            )

    conn = get_db()
    # Explicitly drop existing table before recreating to ensure clean indexing and schema
    conn.execute(f'DROP TABLE IF EXISTS "{table_name}";')
    df.to_sql(table_name, conn, if_exists="replace", index=False)
    conn.commit()
    conn.close()

    return {
        "status": "ok",
        "type": "structured",
        "table": table_name,
        "rows": len(df),
        "columns": list(df.columns),
        "preview": df.head(3).astype(object).where(pd.notnull(df.head(3)), None).to_dict(orient="records"),
        "saved_path": f"structured_data/{clean_filename}",
        "message": f"Saved to structured_data/{clean_filename}, replaced old table, and indexed into SQLite '{table_name}'.",
    }


@app.get("/documents")
def list_documents():
    """List all RAG documents stored in unstructured_data/synthetic."""
    if not os.path.exists(UNSTRUCTURED_DIR):
        return {"documents": []}
    docs = []
    for f in sorted(os.listdir(UNSTRUCTURED_DIR)):
        if f.endswith((".md", ".txt")):
            full_path = os.path.join(UNSTRUCTURED_DIR, f)
            size = os.path.getsize(full_path)
            docs.append({"name": f, "size": size})
    return {"documents": docs}


# ─── Ask SQL ──────────────────────────────────────────────────────────────────

class AskRequest(BaseModel):
    prompt: str
    model: str | None = None  # None = use active model
    history: list[dict] | None = None


@app.post("/ask-sql")
def ask_sql(req: AskRequest, authorization: Optional[str] = Header(default=None)):
    """
    Full pipeline:
    1. Build schema-aware few-shot prompt with clearly separated table blocks
    2. LLM generates SQL text only
    3. Safety gate: reject anything destructive
    4. Python (not LLM) executes SELECT against SQLite
    5. Return results + generated SQL for transparency
    """
    user = _optional_current_user(authorization)
    effective_role = _enforce_audience("student" if user is None else str(user.get("role", "student")), user)
    tables, schema = get_schema()
    if not tables:
        raise HTTPException(status_code=400, detail="No data uploaded yet. Upload a CSV first.")

    role_note = ""
    if effective_role == "student":
        role_note = (
            "IMPORTANT: This query is for a student — only return aggregate or summary data, "
            "never return a full list of all students' private records.\n"
        )

    clean_history = []
    if req.history:
        for t in req.history:
            c = str(t.get("content", ""))
            if "SQL execution failed" in c:
                c = c.split("SQL execution failed")[0].strip()
            if c:
                clean_history.append({"role": t.get("role"), "content": c})
    history_block = llm_service.format_history(clean_history, max_turns=3)
    prompt = (
        "/no_think SQLite expert. Output ONLY a SELECT SQL query — no explanation, no markdown.\n\n"
        f"Tables:\n{schema}\n\n"
        f"{role_note}"
        "Rules: use ONLY exact column names from the schema above (including trailing underscores like el_score__max_40_ and attendance__); "
        "pick the single best table whose columns match the question UNLESS asked for 'each course', 'every course', 'all courses', or 'across courses' — for multi-course attendance queries, ALWAYS use a single JOIN with a compact subquery uniting all 5 attendance tables:\n"
        "  SELECT s.usn, s.student_name, s.current_cgpa, a.course_name, a.attendance__ FROM students_all_200 s JOIN (SELECT usn, course_name, attendance__ FROM attendance_ci234ai UNION ALL SELECT usn, course_name, attendance__ FROM attendance_cs233ai UNION ALL SELECT usn, course_name, attendance__ FROM attendance_cs235at UNION ALL SELECT usn, course_name, attendance__ FROM attendance_cs236at UNION ALL SELECT usn, course_name, attendance__ FROM attendance_ma231tf) a ON s.usn = a.usn WHERE s.usn = '...';\n"
        "prefer filtering directly on that table's own columns instead of subqueries; "
        "numeric columns compare as numbers (e.g. WHERE attendance__ < 80, not < '80%'); "
        "IMPORTANT: 'attendance__' is ALREADY a 0–100 percentage (e.g. 86 means 86%) — NEVER multiply or divide 'attendance__' by 100.0 or total_classes_held (use WHERE attendance__ < 75 and AVG(attendance__) directly; only use '* 100.0 / total_classes_held' with 'classes_attended'); "
        "CRITICAL for SQLite integer division on marks: SQLite does integer division on integers (12 / 15 = 0); ALWAYS multiply by 100.0 FIRST and use .0 on divisors when dividing *_max_N_ sums by the SUM of their max values (e.g. (q1_score__max_5_ + q5_score__max_10_) * 100.0 / 15.0), NEVER / 15 * 100 or / 100; "
        "if the question is a follow-up: if it asks to 'check in every course', 'all courses', or a different course, expand to UNION ALL or switch to that course; otherwise reuse the SAME table and WHERE filter from the previous turn's [SQL: ...] and add the requested columns; never write a JOIN without an ON clause; "
        "CRITICAL: There is NO 'placement_packages' table in the database — placement salary/package data exists ONLY in documents (RAG); if asked about student count/CGPA AND packages/salaries, ONLY query students_all_200 for the student count/CGPA and NEVER join cie_marks_200_students or compute AVG/MAX of marks/CGPA as a substitute; "
        "CRITICAL: NEVER query markdown filenames (such as handbook_academic_assessment, attendance_grading, placement_2025_26, scheme_ci_sem3_sem4) as SQL tables — they are documents, NOT SQL tables; "
        "CRITICAL: NEVER join students_all_200 with cie_marks_200_students on usn (they are separate cohorts: 1RV25... vs 1RV26...); "
        "CRITICAL: To get credits per course, query the 'credits' column from each attendance_* table (e.g. SELECT DISTINCT course_code, course_name, credits FROM attendance_ci234ai) — do NOT try to get credits from students_all_200 as it has no 'course_code' or 'credits' column; "
        "CRITICAL for cell values: ALWAYS use the EXACT values shown in 'Values:' above (case-sensitive). Never put user abbreviations directly into WHERE without checking 'Values:': "
        "in students_all_200, AIML / AI & ML = department_code = 'CI' (or program = 'CSE (AI & ML)'), CSE = department_code = 'CS' (or program = 'CSE'), Data Science / CSD = department_code = 'CD' (or program = 'Computer Science & Design'), Cyber Security = department_code = 'CY' (or program = 'CSE (Cyber Security)'), hostel = hostel_status = 'Hosteller', day scholar = hostel_status = 'Day Scholar'; "
        "in cie_marks_200_students, branch uses 'AIML', 'CD', 'CSE', 'CY' (has 1RV26... USNs, separate from students_all_200 1RV25... USNs — never JOIN them on usn); "
        "in attendance_* tables, 'department' is the course-offering dept ('CI', 'CS', 'MA'), NOT the student's branch — to filter attendance by student branch/program, JOIN students_all_200 s ON a.usn = s.usn and filter on s.department_code or s.program; "
        "no markdown, no comments; end with semicolon.\n\n"
        f"{history_block}"
        f"Question: {req.prompt}\n"
        "SQL:"
    )

    try:
        result = llm_service.generate(
            prompt=prompt,
            model=req.model,  # None = use shared active model
            temperature=0.0,
            num_predict=450,
            num_ctx=4096,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))

    raw_sql = result.get("response", "").strip()
    generated_sql = extract_sql(raw_sql)

    # Safety gate — never execute destructive SQL from LLM output
    if not is_safe_sql(generated_sql):
        return {
            "error": "Generated SQL contains forbidden operations. Rejected.",
            "generated_sql": generated_sql,
            "result": [],
        }

    if not generated_sql.upper().startswith("SELECT"):
        return {
            "error": "LLM did not produce a SELECT statement.",
            "generated_sql": generated_sql,
            "result": [],
        }

    # Python executes — NOT the LLM
    conn = get_db()
    generated_sql = llm_service.repair_sql_column_names(generated_sql, conn)
    try:
        result_df = pd.read_sql_query(generated_sql, conn)
    except Exception as e:
        err_msg = str(e)
        if ("incomplete input" in err_msg or "syntax error" in err_msg) and any(
            w in req.prompt.lower() for w in ("each course", "every course", "all courses", "across courses", "all 5")
        ):
            usn_m = re.search(r"1RV\d{2}[A-Z]{2}\d{3}", req.prompt.upper())
            if usn_m:
                recovered_sql = (
                    "SELECT s.usn, s.student_name, s.current_cgpa, a.course_name, a.attendance__ "
                    "FROM students_all_200 s JOIN ("
                    "SELECT usn, course_name, attendance__ FROM attendance_ci234ai UNION ALL "
                    "SELECT usn, course_name, attendance__ FROM attendance_cs233ai UNION ALL "
                    "SELECT usn, course_name, attendance__ FROM attendance_cs235at UNION ALL "
                    "SELECT usn, course_name, attendance__ FROM attendance_cs236at UNION ALL "
                    "SELECT usn, course_name, attendance__ FROM attendance_ma231tf"
                    f") a ON s.usn = a.usn WHERE s.usn = '{usn_m.group(0)}';"
                )
                try:
                    result_df = pd.read_sql_query(recovered_sql, conn)
                    generated_sql = recovered_sql
                    err_msg = None
                except Exception:
                    pass
        if err_msg:
            conn.close()
            return {
                "error": f"SQL execution failed: {err_msg}",
                "generated_sql": generated_sql,
                "result": [],
            }
    conn.close()

    clean_df = result_df.astype(object).where(pd.notnull(result_df), None)
    return {
        "sql": generated_sql,
        "result": clean_df.to_dict(orient="records"),
        "row_count": len(result_df),
        "columns": list(result_df.columns),
    }


# ─── Table Preview & Delete ───────────────────────────────────────────────────

@app.get("/preview/{table_name}")
def preview_table(table_name: str, limit: int = 10):
    if table_name not in list_tables():
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found.")
    conn = get_db()
    df = pd.read_sql_query(f"SELECT * FROM {table_name} LIMIT {limit};", conn)
    conn.close()
    clean_df = df.astype(object).where(pd.notnull(df), None)
    return {"table": table_name, "columns": list(df.columns), "rows": clean_df.to_dict(orient="records")}


@app.delete("/tables/{table_name}")
def delete_table(table_name: str, authorization: Optional[str] = Header(default=None)):
    """Drop a table from SQLite and remove corresponding file from structured_data/."""
    user = _optional_current_user(authorization)
    _require_staff(user)
    if table_name not in list_tables():
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found.")
    safe_name = re.sub(r"[^a-z0-9_]", "", table_name)
    conn = get_db()
    conn.execute(f'DROP TABLE IF EXISTS "{safe_name}";')
    conn.commit()
    conn.close()

    # Also clean up source file from structured_data/ if present
    if os.path.exists(STRUCTURED_DIR):
        for fname in os.listdir(STRUCTURED_DIR):
            n, _ = os.path.splitext(fname)
            if re.sub(r"[^a-z0-9_]", "_", n.lower()).strip("_") == safe_name:
                try:
                    os.remove(os.path.join(STRUCTURED_DIR, fname))
                except Exception:
                    pass

    return {"status": "deleted", "table": table_name}


# ─── Streaming Chat ──────────────────────────────────────────────────────────

class ChatTurn(BaseModel):
    role: str
    content: str


class ChatStreamRequest(BaseModel):
    prompt: str | None = None
    messages: list[ChatTurn] | None = None
    model: str | None = None


@app.post("/chat")
def chat_stream(req: ChatStreamRequest, authorization: Optional[str] = Header(default=None)):
    """Stream UTF-8 text from Ollama via centralized llm_service (GPU-serialized)."""
    _optional_current_user(authorization)
    turns = [t.model_dump() for t in req.messages] if req.messages else None
    if not turns and (not req.prompt or not req.prompt.strip()):
        raise HTTPException(status_code=400, detail="Enter a message first.")

    gen = llm_service.stream_chat(
        prompt=req.prompt,
        messages=turns,
        model=req.model,
        temperature=0.7,
        top_p=0.9,
        top_k=40,
        repeat_penalty=1.1,
        num_predict=1024,
    )
    # Prime the generator up to the first chunk or connection error before sending 200
    try:
        first = next(gen)
    except StopIteration:
        first = b""
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    def _stream():
        if first:
            yield first
        yield from gen

    return StreamingResponse(
        _stream(),
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# ─── Hybrid Unified Query ────────────────────────────────────────────────────

class AskRequest2(BaseModel):
    question: str
    role: str          # "student" | "faculty" | "hod" | "admin"
    model: str | None = None
    history: list[dict] | None = None


@app.post("/ask")
def ask(req: AskRequest2, authorization: Optional[str] = Header(default=None)):
    """
    Unified hybrid query endpoint (C-GPT).

    Automatically routes between SQL_ONLY, RAG_ONLY, and HYBRID depending on
    the nature of the question. Runs sub-tasks, fuses results, and returns a
    single grounded answer with full execution transparency.
    """
    user = _optional_current_user(authorization)
    effective_role = _enforce_audience(req.role, user)

    from backend.hybrid import ask as hybrid_ask
    try:
        result = hybrid_ask(
            question=req.question,
            role=effective_role,
            model=req.model,
            history=req.history,
            usn=(user or {}).get("usn"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return result


# ─── RAG / Unstructured docs ──────────────────────────────────────────────────

class AskDocsRequest(BaseModel):
    question: str
    role: str  # "student" | "faculty" | "hod" | "admin"
    model: str | None = None  # None = use active model
    history: list[dict] | None = None


@app.post("/ask-docs")
def ask_docs(req: AskDocsRequest, authorization: Optional[str] = Header(default=None)):
    """
    RAG pipeline for unstructured institutional documents stored in ChromaDB.
    """
    user = _optional_current_user(authorization)
    effective_role = _enforce_audience(req.role, user)
    from backend.rag import answer_question  # lazy import so main.py starts fast

    try:
        result = answer_question(
            question=req.question,
            role=effective_role,
            model=req.model,  # None = use active model (resolved inside rag.py)
            history=req.history,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    return result


# ─── Authentication ───────────────────────────────────────────────────────────

from backend.auth_storage import (
    authenticate_user,
    create_auth_session,
    get_user_by_token,
    delete_auth_session,
    init_storage_db,
)
from fastapi import Header


def _get_current_user(authorization: Optional[str] = Header(default=None)):
    """Dependency: extract and validate Bearer token from Authorization header."""
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header.")
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Session expired or invalid token.")
    return user


class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/auth/login")
def login(req: LoginRequest):
    user = authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_auth_session(user["id"])
    return {"status": "ok", "user": user, "token": token}


@app.get("/auth/me")
def me(authorization: Optional[str] = Header(default=None)):
    user = _get_current_user(authorization)
    return {"user": user}


@app.post("/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if token:
        delete_auth_session(token)
    return {"status": "ok"}


# ─── Chat History ─────────────────────────────────────────────────────────────

from backend.auth_storage import (
    get_user_chat_sessions,
    get_chat_session,
    upsert_chat_session,
    delete_chat_session,
)


@app.get("/chats")
def list_chats(authorization: Optional[str] = Header(default=None)):
    """Return all chat sessions for the authenticated user."""
    user = _get_current_user(authorization)
    sessions = get_user_chat_sessions(user["id"])
    return sessions


class ChatSessionBody(BaseModel):
    id: Optional[str] = None
    title: str = "Untitled chat"
    model: str = "qwen2.5-coder:7b"
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None
    messages: list = []


@app.post("/chats")
def save_chat(body: ChatSessionBody, authorization: Optional[str] = Header(default=None)):
    """Create or update a chat session and all its messages."""
    user = _get_current_user(authorization)
    try:
        result = upsert_chat_session(body.model_dump(), user["id"])
    except PermissionError:
        raise HTTPException(status_code=403, detail="This conversation belongs to another user.")
    return result


@app.get("/chats/{session_id}")
def get_chat(session_id: str, authorization: Optional[str] = Header(default=None)):
    """Get a single chat session by ID (must belong to authenticated user)."""
    user = _get_current_user(authorization)
    session = get_chat_session(session_id, user["id"])
    if not session:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return session


@app.delete("/chats/{session_id}")
def delete_chat(session_id: str, authorization: Optional[str] = Header(default=None)):
    """Delete a chat session (must belong to authenticated user)."""
    user = _get_current_user(authorization)
    deleted = delete_chat_session(session_id, user["id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found or access denied.")
    return {"status": "deleted", "id": session_id}

