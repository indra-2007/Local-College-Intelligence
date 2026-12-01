"""
backend/hybrid.py
Unified Hybrid Query Pipeline for Local College Intelligence (C-GPT).

Routing modes:
  SQL_ONLY  — structured data questions (attendance %, marks, student records, fees)
  RAG_ONLY  — policy/regulation/handbook questions answered from ChromaDB docs
  HYBRID    — queries that require BOTH: e.g. "who is below the minimum threshold?"
              Runs SQL and RAG in parallel, then fuses results into one grounded answer.

RBAC:
  - ChromaDB: role filter enforced INSIDE the vector query (pre-retrieval).
  - SQL: student role gets WHERE clause injection to restrict to their own USN if
         student context is resolvable; all roles are SELECT-only (safety gate).
  - LLM never executes SQL — Python does.

Concurrency:
  LLM calls are serialized via _llm_semaphore in backend/llm_service.py so
  concurrent requests do not contend for GPU VRAM.
"""

import re
import time
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

import backend.llm_service as llm_service
import backend.sql_access as sql_access
from backend.config import DB_PATH, CHROMA_DIR, CHROMA_COLLECTION, EMBED_MODEL
from backend.rag import _get_embedder, _get_collection, VALID_ROLES

# ── Route labels ──────────────────────────────────────────────────────────────
SQL_ONLY = "SQL_ONLY"
RAG_ONLY = "RAG_ONLY"
HYBRID   = "HYBRID"

# SQL safety gate (cheap pre-filter; real enforcement is backend/sql_access.py)
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(drop|delete|update|insert|replace|alter|truncate|create|attach|detach|pragma|vacuum|load_extension)\b",
    re.IGNORECASE,
)


def _strip_sql_literals_and_comments(sql: str) -> str:
    no_comments = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"", "''", no_comments)


def _is_safe_sql(sql: str) -> bool:
    cleaned = _strip_sql_literals_and_comments(sql).strip()
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return False
    return not bool(_FORBIDDEN_SQL_RE.search(cleaned))


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _get_db():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


def _get_schema(role: str = "admin", usn: str | None = None) -> tuple[list[str], str]:
    """Return (table_names, schema_text) with sample rows and distinct categorical values."""
    conn = _get_db()
    sample_conn = None
    allowed_tables = None
    try:
        if role == "student":
            allowed_tables = sql_access._tables_with_usn(conn) + list(sql_access.STUDENT_PUBLIC_TABLES)
            try:
                sample_conn = sql_access.open_for_role("student", usn)
            except PermissionError:
                return [], ""
        return llm_service.build_schema_context(conn, allowed_tables=allowed_tables, sample_conn=sample_conn)
    finally:
        if sample_conn is not None:
            sample_conn.close()
        conn.close()


def _extract_sql(raw: str) -> str:
    match = re.search(r"```(?:sql)?\s*((?:SELECT|WITH)\b.*?)```", raw, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip().rstrip(";]").strip()
    match = re.search(r"((?:SELECT|WITH)\b.*)", raw, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip().rstrip(";]").strip()
    return raw.strip().rstrip(";]").strip()


def _split_sql_statements(sql: str) -> list[str]:
    """Split SQL on semicolons outside quoted literals; return non-empty statements."""
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < len(sql) and sql[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ";" and not in_single and not in_double:
            part = "".join(buf).strip()
            if part:
                stmts.append(part)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


# ─── Step 1: Query Router ────────────────────────────────────────────────────

_DATA_ENTITY_SIGNALS = (
    "student", "students", "usn", "1rv", "cgpa", "cie", "marks", "total cie",
    "el score", "q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8",
    "hosteller", "hostellers", "day scholar", "kcet", "comedk",
    "bus_opted", "attendance__", "classes attended", "branch", "section",
)
_DOC_SIGNALS = (
    "policy", "policies", "regulation", "regulations", "handbook", "circular",
    "syllabus", "syllabi", "document", "documents", "threshold", "target", "attainment",
    "covered", "topics", "topic", "unit", "units", "module", "modules",
    "eligibility", "eligible", "condonation", "scheme", "rule", "rules", "criteria",
    "stand for", "represent", "meaning", "definition", "consequence", "penalty",
    "fee", "fees", "tuition", "quota", "passing", "standard", "standards",
    "minimum", "cutoff", "hostel", "available", "semester", "credit", "credits",
    "library", "borrow", "hours", "calendar", "timetable", "schedule", "scheduled",
    "exam", "see", "see theory", "see practical", "pass", "fail criteria",
    "placement", "placements", "package", "packages", "salary", "salaries",
    "lpa", "offer", "offers", "recruited", "recruiter", "recruiters", "hired",
)


def _has_word(text: str, phrase: str) -> bool:
    return bool(re.search(r"\b" + re.escape(phrase) + r"\b", text))


def route_query(
    question: str,
    tables: list[str],
    model: str | None = None,
    history: list[dict] | None = None,
) -> str:
    """
    Fast query routing: evaluates word-boundary deterministic signals (<1ms).
    Falls back to LLM classification only for ambiguous queries.
    """
    q_lower = question.lower()
    # Check concrete SQL entities (or table names)
    has_entity = any(_has_word(q_lower, sig) for sig in _DATA_ENTITY_SIGNALS) or any(
        _has_word(q_lower, t.lower()) for t in tables
    ) or ("1rv" in q_lower)
    # 'attendance' counts as data when asking about actual student/course attendance, not pure policy
    is_pure_att_policy = any(
        p in q_lower for p in ("minimum attendance", "attendance policy", "attendance requirement", "attendance required")
    )
    has_att_data = _has_word(q_lower, "attendance") and not is_pure_att_policy
    has_data = has_entity or has_att_data

    # Pure scheme/policy/placement questions without student/table entities shouldn't force SQL
    has_doc = any(_has_word(q_lower, sig) for sig in _DOC_SIGNALS)
    # 'department' or 'dept' alone with 'students' is SQL_ONLY; don't let generic words hijack SQL_ONLY
    if has_data and has_doc:
        return HYBRID
    if has_data and not has_doc:
        return SQL_ONLY
    if has_doc and not has_data:
        return RAG_ONLY

    # Fallback path: call LLM only for ambiguous/unrecognized queries
    sql_hint = ", ".join(tables) if tables else "none"
    history_block = llm_service.format_history(history, max_turns=2)
    prompt = (
        "/no_think Classify the user question for an institutional AI system.\n\n"
        f"Available SQL tables: {sql_hint}\n"
        "Available documents: regulations, handbooks, circulars, syllabi, fee policies, hostel info.\n\n"
        "Return ONLY JSON with one key 'route': exactly 'SQL_ONLY', 'RAG_ONLY', or 'HYBRID'.\n\n"
        f"{history_block}"
        f"Question: {question}\n\n"
        'JSON:'
    )

    route = RAG_ONLY
    try:
        result = llm_service.generate(
            prompt=prompt,
            model=model,
            temperature=0.0,
            num_predict=20,
            num_ctx=1024,
        )
        raw = result.get("response", "").strip()
        m = re.search(r'\{.*?"route"\s*:\s*"(SQL_ONLY|RAG_ONLY|HYBRID)".*?\}', raw, re.DOTALL)
        if m:
            route = m.group(1)
        else:
            for label in (HYBRID, SQL_ONLY, RAG_ONLY):
                if label in raw.upper():
                    route = label
                    break
    except Exception:
        route = RAG_ONLY

    return route


# ─── Step 2a: SQL sub-task ───────────────────────────────────────────────────

def run_sql(
    question: str,
    role: str,
    tables: list[str],
    schema: str,
    model: str | None = None,
    history: list[dict] | None = None,
    doc_hint: str = "",
    usn: str | None = None,
) -> dict:
    """
    Generate and execute a SELECT query.
    Returns { sql, result, columns, row_count, error }.
    RBAC: all roles are SELECT-only. Student role gets an extra safety note in
    the prompt (USN-level restriction requires a user→USN mapping, not yet in auth).
    """
    if not tables:
        return {"sql": None, "result": [], "columns": [], "row_count": 0,
                "error": "No structured data tables available."}

    role_note = ""
    if role == "student":
        if not usn or not sql_access.USN_RE.match(usn):
            return {"sql": None, "result": [], "columns": [], "row_count": 0,
                    "error": "No student record is linked to this account."}
        role_note = (  # hint only, NOT a security control
            "IMPORTANT: This query is for a student — only return aggregate or summary data, "
            "never return a full list of all students' private records.\n"
        )

    clean_history = []
    if history:
        for t in history:
            c = str(t.get("content", ""))
            if "SQL execution failed" in c:
                c = c.split("SQL execution failed")[0].strip()
            if c:
                clean_history.append({"role": t.get("role"), "content": c})
    history_block = llm_service.format_history(clean_history, max_turns=3)
    hint_block = f"Relevant policy/document context (use exact thresholds/rules from here if needed):\n{doc_hint}\n\n" if doc_hint else ""
    prompt = (
        f"/no_think SQLite expert. Output ONLY a SELECT SQL query — no explanation, no markdown.\n\n"
        f"Tables:\n{schema}\n\n"
        f"{hint_block}"
        f"{role_note}"
        "Rules:\n"
        "- Use ONLY exact column names from the schema above (including trailing underscores like el_score__max_40_ and attendance__); pick the single best table whose columns match the question unless asked across multiple courses.\n"
        "- Prefer filtering directly on that table's own columns instead of subqueries to other tables.\n"
        "- Numeric columns compare as numbers.\n"
        "- IMPORTANT: 'attendance__' is ALREADY a 0–100 percentage (e.g. 86 means 86%) — NEVER multiply or divide 'attendance__' by 100.0 or total_classes_held (use WHERE attendance__ < 75 and AVG(attendance__) directly; only use '* 100.0 / total_classes_held' with 'classes_attended').\n"
        "- CRITICAL for SQLite integer division on marks: SQLite does integer division on integers (12 / 15 = 0!). "
        "ALWAYS multiply by 100.0 FIRST and use .0 on divisors when dividing *_max_N_ sums by the SUM of their max values "
        "(e.g. AVG((q1_score__max_5_ + q5_score__max_10_) * 100.0 / 15.0)), NEVER write / 15 * 100 or / 100.\n"
        "- If the question is a follow-up: if it asks about additional or all courses, expand or switch accordingly; otherwise reuse the relevant table and WHERE filter from the previous turn and add the requested columns.\n"
        "- Never write a JOIN without a valid ON condition.\n"
        "- NEVER put policy text, explanations, or string literals in SELECT (select ONLY table columns or SQL aggregates like COUNT/AVG/ROUND). Policy/handbook text is answered separately by RAG.\n"
        "- CRITICAL for cell values: ALWAYS use the EXACT values shown in 'Values:' above (case-sensitive). Never invent values not in 'Values:'. If part of the question asks about data not stored in any table (such as fee payment status or dues), OMIT that condition completely (do NOT filter on student_status and do NOT use UNION for it) and query ONLY the part of the question supported by actual columns. Never put user abbreviations directly into WHERE without checking 'Values:':\n"
        "  * In students_all_200: AIML / AI & ML = department_code = 'CI' (or program = 'CSE (AI & ML)'); CSE = department_code = 'CS' (or program = 'CSE'); Data Science / CSD = department_code = 'CD' (or program = 'Computer Science & Design'); Cyber Security = department_code = 'CY' (or program = 'CSE (Cyber Security)'); hostel = hostel_status = 'Hosteller'; day scholar = hostel_status = 'Day Scholar'.\n"
        "  * In cie_marks_200_students: branch uses 'AIML', 'CD', 'CSE', 'CY' (1RV25... USNs, joinable with students_all_200 on usn).\n"
        "  * In attendance_* tables: 'department' is the course-offering dept ('CI', 'CS', 'MA'), NOT the student's branch. To filter attendance by student branch/program, JOIN students_all_200 s ON a.usn = s.usn and filter on s.department_code or s.program.\n"
        "- No markdown, no comments; end with semicolon.\n\n"
        f"{history_block}"
        f"Question: {question}\n"
        "SQL:"
    )

    t_gen0 = time.perf_counter()
    try:
        result = llm_service.generate(
            prompt=prompt,
            model=model,
            temperature=0.0,
            seed=42,
            num_predict=600,
            num_ctx=4096,
        )
    except RuntimeError as e:
        return {"sql": None, "result": [], "columns": [], "row_count": 0, "error": str(e),
                "sql_generation_ms": round((time.perf_counter() - t_gen0) * 1000.0, 2), "sql_execution_ms": 0.0}
    sql_gen_ms = round((time.perf_counter() - t_gen0) * 1000.0, 2)

    raw_sql = result.get("response", "").strip()
    sql = _extract_sql(raw_sql)

    stmts = [s for s in _split_sql_statements(sql) if re.match(r"^(SELECT|WITH)\b", s.strip(), re.IGNORECASE)]
    if not stmts or not _is_safe_sql(sql) or not all(_is_safe_sql(s) for s in stmts):
        return {"sql": sql, "result": [], "columns": [], "row_count": 0,
                "error": "Generated SQL contains forbidden operations. Rejected.",
                "sql_generation_ms": sql_gen_ms, "sql_execution_ms": 0.0}

    conn = _get_db()
    stmts = [llm_service.repair_sql_column_names(s, conn) for s in stmts]
    conn.close()
    sql = "; ".join(stmts)
    t_exec0 = time.perf_counter()
    try:
        if len(stmts) == 1:
            cols, rows = sql_access.execute_readonly_sql(stmts[0], role, usn)
            df = pd.DataFrame(rows, columns=cols)
        else:
            combined_rows: list[dict] = []
            for idx, stmt in enumerate(stmts, 1):
                c_i, r_i = sql_access.execute_readonly_sql(stmt, role, usn)
                for row in r_i:
                    combined_rows.append({"query_part": idx, **dict(zip(c_i, row))})
            df = pd.DataFrame(combined_rows)
    except PermissionError as e:
        return {"sql": None, "result": [], "columns": [], "row_count": 0, "error": str(e),
                "sql_generation_ms": sql_gen_ms, "sql_execution_ms": round((time.perf_counter() - t_exec0) * 1000.0, 2)}
    except Exception as e:
        return {"sql": sql, "result": [], "columns": [], "row_count": 0,
                "error": f"SQL execution failed: {e}",
                "sql_generation_ms": sql_gen_ms, "sql_execution_ms": round((time.perf_counter() - t_exec0) * 1000.0, 2)}
    sql_exec_ms = round((time.perf_counter() - t_exec0) * 1000.0, 2)

    # Drop accidental string-literal policy columns emitted by the SQL generator (e.g. `'attendance__ below 75%...'`)
    keep_cols = [c for c in df.columns if not (str(c).startswith("'") or (len(str(c)) > 35 and " " in str(c)))]
    if keep_cols and len(keep_cols) < len(df.columns):
        df = df[keep_cols]

    clean_df = df.astype(object).where(pd.notnull(df), None)
    return {
        "sql": sql,
        "result": clean_df.to_dict(orient="records"),
        "columns": list(df.columns),
        "row_count": len(df),
        "error": None,
        "sql_generation_ms": sql_gen_ms,
        "sql_execution_ms": sql_exec_ms,
    }


# ─── Step 2b: RAG sub-task ───────────────────────────────────────────────────

def run_rag(question: str, role: str, k: int = 6) -> dict:
    """
    Retrieve top-k role-filtered chunks from ChromaDB.
    Fetches a wider candidate pool (max(k*2, 12)) and applies keyword-overlap
    re-ranking + per-source diversity (max 2 chunks per document) so one large
    handbook does not crowd out specific policy/CO-PO documents.
    Does NOT call the LLM — that happens in the synthesis step.
    """
    embedder = _get_embedder()
    q_vec = embedder.encode([question], normalize_embeddings=True).tolist()
    fetch_k = max(k * 3, 18)

    try:
        col = _get_collection()
        results = col.query(
            query_embeddings=q_vec,
            n_results=fetch_k,
            where={f"role_{role}": True},
        )
    except Exception as e:
        return {"chunks": [], "sources": [], "error": str(e)}

    docs   = results["documents"][0]
    metas  = results["metadatas"][0]
    dists  = results["distances"][0]

    # Re-rank candidates: vector distance minus a small bonus for keyword hits in source/section/text
    q_tokens = {w for w in re.findall(r"[a-z0-9]{2,}", question.lower()) if w not in {
        "what", "is", "the", "of", "by", "on", "and", "to", "in", "for", "are", "how",
        "with", "from", "that", "this", "which", "students", "student", "compared",
    }}

    scored = []
    for doc, m, d in zip(docs, metas, dists):
        hay = f"{m.get('source', '')} {m.get('section', '')} {doc[:300]}".lower()
        hits = sum(1 for tok in q_tokens if tok in hay)
        adj_score = d - min(hits * 0.03, 0.25)
        scored.append((adj_score, doc, m, d))

    scored.sort(key=lambda x: x[0])

    # Keep at most 3 chunks per source file and prefer distinct (source, section) pairs first
    picked = []
    overflow = []
    per_source: dict[str, int] = {}
    seen_sections: set[tuple[str, str]] = set()
    for _, doc, m, d in scored:
        src = m["source"]
        sec_key = (src, m.get("section", ""))
        if per_source.get(src, 0) >= 3:
            continue
        if sec_key in seen_sections:
            overflow.append((doc, m, d))
            continue
        seen_sections.add(sec_key)
        per_source[src] = per_source.get(src, 0) + 1
        picked.append((doc, m, d))
        if len(picked) >= k:
            break
    for doc, m, d in overflow:
        if len(picked) >= k:
            break
        src = m["source"]
        if per_source.get(src, 0) < 3:
            per_source[src] = per_source.get(src, 0) + 1
            picked.append((doc, m, d))

    chunks = [(doc, m["source"], m["section"], round(d, 4))
              for doc, m, d in picked]
    sources = [{"source": m["source"], "section": m["section"], "distance": round(d, 4)}
               for _, m, d in picked]

    return {"chunks": chunks, "sources": sources, "error": None}


# ─── Step 3: Synthesis ────────────────────────────────────────────────────────

def synthesize(
    question: str,
    role: str,
    route: str,
    sql_data: dict | None,
    rag_data: dict | None,
    model: str | None = None,
    history: list[dict] | None = None,
    return_timings: bool = False,
) -> str | tuple[str, float, float]:
    """
    Build a grounded synthesis prompt fusing SQL rows + RAG chunks and call the LLM.
    """
    sections = []

    if sql_data and sql_data.get("result") and not sql_data.get("error"):
        rows = sql_data["result"]
        cols = sql_data["columns"]
        # Render up to 120 rows (bounded by ~6000 chars) so late-alphabet students (e.g. V-Z) are not cut off
        header = " | ".join(cols)
        divider = "-" * len(header)
        rendered_rows = []
        total_chars = 0
        for row in rows[:120]:
            line = " | ".join(str(row.get(c, "")) for c in cols)
            if total_chars + len(line) > 6000:
                break
            rendered_rows.append(line)
            total_chars += len(line) + 1
        rows_str = "\n".join(rendered_rows)
        omitted = len(rows) - len(rendered_rows)
        suffix = f"\n... ({omitted} more rows)" if omitted > 0 else ""
        sections.append(
            f"[STRUCTURED DATA — SQL result ({len(rows)} rows)]\n"
            f"Query: {sql_data['sql']}\n\n"
            f"{header}\n{divider}\n{rows_str}{suffix}"
        )
    elif sql_data and sql_data.get("error"):
        sections.append(f"[STRUCTURED DATA — unavailable: {sql_data['error']}]")
    elif sql_data and sql_data.get("sql"):
        sections.append(
            f"[STRUCTURED DATA — SQL query returned 0 matching rows]\n"
            f"Query: {sql_data['sql']}"
        )

    if rag_data and rag_data.get("chunks"):
        doc_parts = []
        for text, source, section, dist in rag_data["chunks"]:
            doc_parts.append(f"[{source} › {section}]\n{text}")
        sections.append("[DOCUMENT CONTEXT]\n" + "\n\n---\n\n".join(doc_parts))
    elif rag_data and rag_data.get("error"):
        sections.append(f"[DOCUMENT CONTEXT — unavailable: {rag_data['error']}]")

    combined_context = "\n\n" + "\n\n".join(sections) if sections else ""

    route_instruction = {
        SQL_ONLY: "Use the structured SQL result to answer precisely.",
        RAG_ONLY: "Use the document context to answer. Cite sources as [filename › section].",
        HYBRID:   (
            "Fuse the SQL result rows and document context to answer. "
            "Quote the exact policy threshold from the documents and cross-reference it "
            "with the actual student numbers. Cite document sources as [filename › section]."
        ),
    }.get(route, "Answer from the provided context.")

    history_block = llm_service.format_history(history, max_turns=6)
    prompt = (
        "/no_think You are an institutional AI assistant for RVCE, Bengaluru.\n"
        "Answer ONLY from the context and previous turns in this chat provided below. Do not use any external knowledge.\n\n"
        "Rules:\n"
        "- Cite document sources as [filename › section] when you use them.\n"
        "- Focus ONLY on the current Question; if the user switched to a new course/topic compared to earlier turns, do NOT carry over course codes or syllabus details from the old course.\n"
        "- Department code mapping in SQL results: 'CI' = AIML / CSE (AI & ML), 'CS' = CSE, 'CD' = Data Science / Computer Science & Design, 'CY' = Cyber Security. When SQL filters by department_code = 'CI', treat that result as the AIML department.\n"
        "- NEVER output [SQL: ...] or raw SQL code blocks in your answer — SQL is already displayed separately in the UI dropdown.\n"
        "- If one source (SQL or Documents) returned 0 rows or is unavailable, STILL answer using the other source that IS available and explicitly mention the 0-row / unavailable part.\n"
        "- Never misattribute SQL rows to an unsupported part of the question: if a requested field (such as fee payment status) is not in the database/tables (e.g. student_status only shows 'Active'), explicitly state that fee payment records are not available in the database and report the returned rows ONLY for the condition they actually match.\n"
        "- Only say 'I could not find this in the available data.' if NEITHER source contains relevant information.\n"
        "- Never invent numbers, dates, or rules.\n"
        "- If the SQL result has 15 or fewer rows, list every qualifying row. If it has more than 15 rows, state the exact total count and summarize/highlight key subsets (e.g., those below 75% vs 75–84%) rather than cutting off mid-list — the full table is already shown below.\n"
        f"- {route_instruction}\n"
        "- Be direct and concise: answer immediately in 3–6 sentences or bullet points without filler preamble (e.g. do not write 'To answer the question, I will first...').\n"
        f"{combined_context}\n\n"
        f"{history_block}"
        f"Question ({role}): {question}\n\n"
        "Answer:"
    )

    t_s0 = time.perf_counter()
    t_first = None
    chunks_out: list[str] = []
    try:
        for b in llm_service.stream_chat(
            prompt=prompt,
            model=model,
            temperature=0.0,
            seed=42,
            num_predict=320,
            num_ctx=3072,
        ):
            if t_first is None:
                t_first = time.perf_counter()
            chunks_out.append(b.decode("utf-8", errors="ignore"))
    except RuntimeError as e:
        err = f"[LLM error: {e}]"
        tot = round((time.perf_counter() - t_s0) * 1000.0, 2)
        return (err, tot, tot) if return_timings else err

    t_s1 = time.perf_counter()
    tot_ms = round((t_s1 - t_s0) * 1000.0, 2)
    ttft_ms = round(((t_first - t_s0) * 1000.0) if t_first else tot_ms, 2)
    ans = "".join(chunks_out).strip()
    ans = re.sub(r"\[SQL:\s*.*?\]", "", ans, flags=re.IGNORECASE | re.DOTALL)
    ans = re.sub(r"```sql\b.*?```", "", ans, flags=re.IGNORECASE | re.DOTALL).strip()
    ans = ans or "I could not find this in the available data."
    return (ans, ttft_ms, tot_ms) if return_timings else ans


# ─── External AI Handoff Classifier ──────────────────────────────────────────

# Source files / prefixes that contain academic/syllabus content safe & meaningful for external AI
_ELIGIBLE_SOURCE_PREFIXES = (
    "syllabus_", "scheme_",
    # Legacy numbered syllabus/scheme prefixes kept for backwards compatibility
    "03_cse_syllabus", "24_scheme", "25_syllabus", "26_syllabus",
)
_INELIGIBLE_SOURCES = (
    "fee_payment_circular", "nri_pg_fees", "ug_fee_structure",
    "academic_calendar_", "timetable_", "rvce_hostel_", "hostel_README",
    "handbook_clubs_", "handbook_student_services", "attendance_grading",
    "el_team_rules", "library_", "placement_", "rvce_anti_ragging",
    "01_regulations", "02_regulations",
    "15_fee_", "22_nri_pg_fees", "10_hostel_", "12_academic_calendar_",
    "16_exam_", "23_disciplinary",
)
# Personal-data or internal institutional signals → never eligible for external AI
_PERSONAL_SIGNALS = (
    "my attendance", "my marks", "my cie", "my usn", "my cgpa",
    "my fee", "my room", "my seat", "my timetable",
    "usn", "cie marks", "total_cie", "fee", "fees", "hostel", "mess",
    "timetable", "bus route", "room number", "list all students",
    "all students", "which students", "how many students", "student_status",
    "not eligible for see", "anti-ragging", "disciplinary", "academic calendar",
)
# Broad/full-syllabus signals
_BROAD_SIGNALS = (
    "entire syllabus", "all units", "full course", "complete syllabus",
    "all topics", "whole syllabus", "all modules",
)
# Conceptual/academic question signals
_CONCEPT_SIGNALS = (
    "explain", "what is", "how does", "how do", "describe", "compare",
    "difference between", "define", "example", "examples", "study",
    "learn", "understand", "concept", "algorithm", "theory", "types of",
    "advantages", "disadvantages", "applications", "use case",
)


_NOT_FOUND_PATTERNS = (
    r"i could not find this in the available (?:documents|data)\.?[^.\n]*\.?",
    r"no matching (?:passage|rows|campus information) was found\.?",
    r"\[?(?:structured data|document context)\s*[—-]\s*(?:unavailable|sql query returned 0 matching rows)[^\n]*\]?",
)


def _clean_handoff_answer(answer: str) -> str:
    """Strip inline source citations and 'could not find' boilerplate from an answer."""
    text = answer or ""
    # Remove inline citations like [03_cse_syllabus_co_po.md › Unit 1] or [SQL: ...]
    text = re.sub(r"\[SQL:\s*.*?\]", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\[[^\]]*?\.(?:md|pdf|csv|txt)[^\]]*\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[[^\]\n]*?[›>][^\]\n]*?\]", "", text)
    # Remove 'could not find' / unavailable boilerplate
    for pat in _NOT_FOUND_PATTERNS:
        text = re.sub(pat, "", text, flags=re.IGNORECASE)
    # Clean leftover empty bullets / extra spaces / blank lines
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and ln not in ("-", "*", "•")]
    return "\n".join(lines).strip()


def _extract_important_context(cleaned_answer: str, max_chars: int = 2500) -> str:
    """Keep the full cleaned answer when within max_chars, or trim cleanly at a boundary."""
    if len(cleaned_answer) <= max_chars:
        return cleaned_answer
    # Prefer keeping structured/bullet lines or complete sentences up to max_chars
    cut = cleaned_answer[:max_chars]
    last_break = max(cut.rfind("\n"), cut.rfind(". "))
    if last_break > max_chars // 2:
        return cut[: last_break + 1].strip()
    return cut.strip() + "…"


def _source_eligible(sources: list[dict]) -> bool:
    """Return True if any retrieved source belongs to an academic/syllabus doc."""
    if not sources:
        return False
    for s in sources:
        src = s.get("source", "")
        if any(src.startswith(bad) for bad in _INELIGIBLE_SOURCES):
            continue
        if any(src.startswith(p) for p in _ELIGIBLE_SOURCE_PREFIXES):
            return True
    return False


def _classify_handoff(
    question: str,
    route: str,
    sql_data: dict | None,
    rag_data: dict | None,
    role: str,
    answer: str,
) -> dict:
    """
    Classify whether the response is eligible for external AI handoff.

    Returns:
        {
          "eligible": bool,
          "context":  str,   # role-aware, privacy-safe prompt payload
          "topic":    str,   # short topic label
          "is_broad": bool,  # True when full-syllabus payload is included
        }
    """
    q = question.lower()

    # Hard block: personal data or internal institutional/admin questions
    if any(sig in q for sig in _PERSONAL_SIGNALS):
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    # Hard block: SQL_ONLY and HYBRID touch private institutional student/marks/attendance tables;
    # external AIs should only be offered for academic, syllabus, or public-knowledge RAG questions.
    if route in (SQL_ONLY, HYBRID):
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    cleaned_answer = _clean_handoff_answer(answer)

    is_conceptual = any(sig in q for sig in _CONCEPT_SIGNALS)
    sources = (rag_data or {}).get("sources", []) or []
    src_ok = _source_eligible(sources)

    # If RAG found nothing (empty cleaned_answer), allow handoff only for conceptual questions
    # and never include "could not find" boilerplate in the prompt.
    if not cleaned_answer:
        if not is_conceptual:
            return {"eligible": False, "context": "", "topic": "", "is_broad": False}
        topic_words = [w for w in question.split() if len(w) > 3 and w[0].isupper()]
        topic = " ".join(topic_words[:3]) if topic_words else question[:40]
        return {
            "eligible": True,
            "context": f"Question: {question}",
            "topic": topic,
            "is_broad": False,
        }

    # If docs were retrieved and none are academic/syllabus-eligible (e.g. fee/hostel/timetable), block handoff
    if sources and not src_ok:
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    if not src_ok and not is_conceptual:
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    # Determine if broad or specific
    is_broad = any(sig in q for sig in _BROAD_SIGNALS)

    if is_broad:
        chunks = (rag_data or {}).get("chunks", []) or []
        chunk_texts = []
        total = 0
        for chunk in chunks:
            text = chunk[0] if isinstance(chunk, (list, tuple)) else chunk.get("text", "")
            text = _clean_handoff_answer(text)
            if not text:
                continue
            if total + len(text) > 3500:
                break
            chunk_texts.append(text)
            total += len(text)
        summary_block = _extract_important_context(cleaned_answer, 1500)
        context = f"Question: {question}\n\nSummary:\n{summary_block}"
        if chunk_texts:
            context += "\n\nSyllabus/Reference Content:\n" + "\n---\n".join(chunk_texts)
    else:
        context = (
            f"Question: {question}\n\n"
            f"Key Context:\n{_extract_important_context(cleaned_answer, 2500)}"
        )

    # Topic label: first meaningful noun phrase from question
    topic_words = [w for w in question.split() if len(w) > 3 and w[0].isupper()]
    topic = " ".join(topic_words[:3]) if topic_words else question[:40]

    return {
        "eligible": True,
        "context": context[:5000],
        "topic": topic,
        "is_broad": is_broad,
    }


# ─── Main entry point ─────────────────────────────────────────────────────────

def ask(
    question: str,
    role: str,
    model: str | None = None,
    history: list[dict] | None = None,
    usn: str | None = None,
) -> dict:
    """
    Unified hybrid query entry point.

    Args:
        question: User's natural-language question.
        role:     One of 'student', 'faculty', 'hod', 'admin'.
        model:    Generation model (None = active model from llm_service).
        history:  Recent turns from the current chat session only.


    Returns:
        {
            answer:       str,
            route:        'SQL_ONLY' | 'RAG_ONLY' | 'HYBRID',
            sql_query:    str | None,
            sql_result:   list[dict] | None,
            sql_columns:  list[str] | None,
            sql_row_count: int | None,
            doc_sources:  list[{source, section, distance}],
            time_taken_ms: int,
        }
    """
    t0 = time.time()
    role = role.strip().lower()
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Must be one of {VALID_ROLES}.")

    tables, schema = _get_schema(role=role, usn=usn)

    # ── 1. Route classification ───────────────────────────────────────────────
    t_r0 = time.perf_counter()
    rag_query = llm_service.contextualize_search_query(question, history, model=model)
    route = route_query(rag_query if history else question, tables, model, history=history)
    route_ms = round((time.perf_counter() - t_r0) * 1000.0, 2)

    # ── 2. Run sub-tasks (SQL and/or RAG; parallel when HYBRID) ──────────────
    sql_data: dict | None = None
    rag_data: dict | None = None
    vector_search_ms = 0.0

    if route == HYBRID:
        t_v0 = time.perf_counter()
        rag_data = run_rag(rag_query, role)
        vector_search_ms = round((time.perf_counter() - t_v0) * 1000.0, 2)
        doc_hint = "\n".join(
            f"[{src}]: {text[:350]}"
            for text, src, _, _ in (rag_data.get("chunks") or [])[:3]
        )
        sql_data = run_sql(question, role, tables, schema, model, history, doc_hint=doc_hint, usn=usn)
    elif route == SQL_ONLY:
        sql_data = run_sql(question, role, tables, schema, model, history, usn=usn)
    elif route == RAG_ONLY:
        t_v0 = time.perf_counter()
        rag_data = run_rag(rag_query, role)
        vector_search_ms = round((time.perf_counter() - t_v0) * 1000.0, 2)

    # ── 3. Synthesize final answer ────────────────────────────────────────────
    answer, synth_ttft_ms, synth_total_ms = synthesize(
        question, role, route, sql_data, rag_data, model, history=history, return_timings=True
    )

    time_taken_ms = round((time.time() - t0) * 1000)
    timings = {
        "route_ms": route_ms,
        "vector_search_ms": vector_search_ms,
        "sql_generation_ms": float((sql_data or {}).get("sql_generation_ms", 0.0)),
        "sql_execution_ms": float((sql_data or {}).get("sql_execution_ms", 0.0)),
        "synthesis_ttft_ms": synth_ttft_ms,
        "synthesis_total_ms": synth_total_ms,
    }

    handoff = _classify_handoff(question, route, sql_data, rag_data, role, answer)

    return {
        "answer":           answer,
        "route":            route,
        "sql_query":        sql_data.get("sql") if sql_data else None,
        "sql_result":       sql_data.get("result") if sql_data else None,
        "sql_columns":      sql_data.get("columns") if sql_data else None,
        "sql_row_count":    sql_data.get("row_count") if sql_data else None,
        "sql_error":        sql_data.get("error") if sql_data else None,
        "doc_sources":      rag_data.get("sources", []) if rag_data else [],
        "time_taken_ms":    time_taken_ms,
        "timings":          timings,
        "external_handoff": handoff,
    }
