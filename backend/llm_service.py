"""
backend/llm_service.py
Centralized LLM generation service.

All AI modules (chat, ask-sql, ask-docs) must call generate() from here.
Active model is shared across all modules and can be switched at runtime.

Thread-safety: _active_model is protected by a threading.Lock so concurrent
requests cannot race when switching models.
"""

import json
import threading
import requests
from backend.config import (
    OLLAMA_GENERATE_URL,
    OLLAMA_CHAT_URL,
    OLLAMA_TAGS_URL,
    DEFAULT_MODEL,
)

# ── Active model state & GPU serialization ────────────────────────────────────
_lock = threading.Lock()
_llm_semaphore = threading.Semaphore(1)  # Serialize non-streaming LLM calls for GPU VRAM
_active_model: str = DEFAULT_MODEL


def get_active_model() -> str:
    """Return the currently active generation model name."""
    with _lock:
        return _active_model


def get_installed_models() -> list[dict]:
    """
    Query Ollama for installed models.
    Returns a list of model info dicts (name, size, etc.).
    Raises RuntimeError if Ollama is unreachable.
    Never downloads models automatically.
    """
    try:
        resp = requests.get(OLLAMA_TAGS_URL, timeout=5)
        resp.raise_for_status()
        return resp.json().get("models", [])
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Cannot reach Ollama at {OLLAMA_TAGS_URL}: {e}")


def set_active_model(name: str) -> bool:
    """
    Switch the active generation model.
    Validates that the model is already installed in Ollama.
    Returns True on success. Raises ValueError if model is not installed.
    Never auto-downloads models.
    """
    global _active_model
    models = get_installed_models()
    installed_names = [m["name"] for m in models]
    if name not in installed_names:
        raise ValueError(
            f"Model '{name}' is not installed in Ollama. "
            f"Installed models: {installed_names}. "
            "Pull it first with: ollama pull <model-name>"
        )
    with _lock:
        _active_model = name
    return True


def generate(
    prompt: str,
    model: str | None = None,
    stream: bool = False,
    **options,
) -> dict:
    """
    Send a generation request to Ollama.

    Args:
        prompt:  The full prompt string.
        model:   Model name to use. If None, uses the active model.
        stream:  Whether to request a streaming response (returns raw response).
        **options: Ollama generation options (temperature, num_predict, etc.)

    Returns:
        Parsed JSON response dict from Ollama (when stream=False).
        Raw requests.Response object (when stream=True — caller handles streaming).

    Raises:
        RuntimeError: If Ollama is unreachable or returns an error.
    """
    resolved_model = model or get_active_model()

    default_options = {
        "num_gpu": 99,  # Force all layers offloaded to NVIDIA GPU VRAM
    }
    if options:
        default_options.update(options)

    payload = {
        "model": resolved_model,
        "prompt": prompt,
        "stream": stream,
        "think": False,
        "keep_alive": -1,   # keep model loaded in GPU VRAM indefinitely
        "options": default_options,
    }

    if stream:
        try:
            resp = requests.post(
                OLLAMA_GENERATE_URL,
                json=payload,
                stream=True,
                timeout=120,
            )
            resp.raise_for_status()
            return resp  # caller iterates the streaming response
        except requests.exceptions.ConnectionError:
            raise RuntimeError(
                f"Cannot reach Ollama at {OLLAMA_GENERATE_URL}. "
                "Make sure Ollama is running. "
                "If running in WSL, set OLLAMA_BASE_URL=http://172.28.224.1:11434 in your .env file."
            )
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Ollama request failed: {e}")

    with _llm_semaphore:
        try:
            resp = requests.post(
                OLLAMA_GENERATE_URL,
                json=payload,
                stream=False,
                timeout=120,
            )
            resp.raise_for_status()
        except requests.exceptions.ConnectionError:
            raise RuntimeError(
                f"Cannot reach Ollama at {OLLAMA_GENERATE_URL}. "
                "Make sure Ollama is running. "
                "If running in WSL, set OLLAMA_BASE_URL=http://172.28.224.1:11434 in your .env file."
            )
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Ollama request failed: {e}")

        return resp.json()


def format_history(history: list[dict] | None, max_turns: int = 6) -> str:
    """Format recent turns from the current chat session into a compact prompt block."""
    if not history:
        return ""
    lines = []
    for turn in history[-max_turns:]:
        role = str(turn.get("role", "")).strip().lower()
        content = str(turn.get("content", "")).strip()
        if role not in ("user", "assistant") or not content:
            continue
        label = "User" if role == "user" else "Assistant"
        lines.append(f"{label}: {content[:700]}")
    if not lines:
        return ""
    return "Previous conversation in this chat:\n" + "\n".join(lines) + "\n\n"


def contextualize_search_query(
    question: str,
    history: list[dict] | None,
    model: str | None = None,
) -> str:
    """
    If the current question is a follow-up referencing earlier turns in this chat,
    rewrite it into a standalone search query so vector retrieval stays on topic
    (handling both pronoun references and subject switches like 'give for OS also').
    """
    if not history:
        return question
    recent = [
        t for t in history[-4:]
        if str(t.get("role", "")).lower() in ("user", "assistant")
        and str(t.get("content", "")).strip()
    ]
    last_user = next(
        (str(t.get("content", "")).strip() for t in reversed(recent)
         if str(t.get("role", "")).lower() == "user"),
        "",
    )
    if not last_user:
        return question

    q_words = question.lower().split()
    followup_markers = {
        "it", "its", "them", "those", "that", "these", "this", "above", "same",
        "they", "he", "she", "their", "her", "his", "also", "too", "else",
        "another", "other", "more", "details", "credits", "syllabus",
    }
    is_followup = len(q_words) <= 10 or any(w.strip("?.,!") in followup_markers for w in q_words)
    if not is_followup:
        return question

    convo_lines = []
    for t in recent:
        label = "User" if str(t.get("role", "")).lower() == "user" else "Assistant"
        convo_lines.append(f"{label}: {str(t.get('content', '')).strip()[:280]}")
    convo = "\n".join(convo_lines)

    rewrite_prompt = (
        "/no_think Rewrite the latest user follow-up into ONE self-contained search question "
        "using the chat history. "
        "IMPORTANT: If the follow-up switches to a NEW subject/course (e.g. 'give for Quantum Computing Essentials also', 'what about OS?'), "
        "DROP the old subject completely and ask ONLY about the new subject while keeping the original question intent. "
        "If the follow-up uses pronouns ('her', 'his', 'they', 'their', 'that'), replace them with the exact entity/USN from history. "
        "Output ONLY the rewritten question, nothing else.\n\n"
        f"{convo}\n"
        f"Latest follow-up: {question}\n"
        "Standalone question:"
    )
    try:
        res = generate(
            prompt=rewrite_prompt,
            model=model,
            temperature=0.0,
            num_predict=55,
            num_ctx=1024,
        )
        rewritten = (res.get("response") or "").strip().splitlines()[0].strip().strip('"')
        if rewritten and len(rewritten) >= 6:
            return rewritten
    except Exception:
        pass

    return f"{last_user} {question}"


def repair_sql_column_names(sql: str, conn) -> str:
    """
    If the LLM dropped/doubled underscores on column names (e.g. 'el_score__max_40'
    instead of 'el_score__max_40_'), map them back to the exact SQLite column names
    by comparing underscore-collapsed forms.
    """
    import re
    import sqlite3

    def _norm(name: str) -> str:
        return re.sub(r"_+", "_", name.lower()).strip("_")

    try:
        tables = [
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        ]
        norm_map: dict[str, set[str]] = {}
        all_cols: set[str] = set()
        for tbl in tables:
            for col_info in conn.execute(f'PRAGMA table_info("{tbl}");').fetchall():
                col = col_info[1]
                all_cols.add(col)
                norm_map.setdefault(_norm(col), set()).add(col)
    except sqlite3.Error:
        return sql

    # Replace identifiers that aren't exact column names but uniquely match a normalized column
    def _replace_ident(match: re.Match) -> str:
        word = match.group(0)
        if word in all_cols:
            return word
        candidates = norm_map.get(_norm(word))
        if candidates and len(candidates) == 1:
            return next(iter(candidates))
        return word

    return re.sub(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", _replace_ident, sql)


def build_schema_context(
    conn,
    allowed_tables: list[str] | None = None,
    sample_conn=None,
) -> tuple[list[str], str]:
    """
    Build (table_names, schema_text) including row counts, 1 sample row, and
    distinct categorical values (<= 15 unique values) for text/key columns so
    the SQL generator knows exact cell values (e.g. 'CI' vs 'AIML', 'Hosteller').
    When allowed_tables / sample_conn are supplied (e.g. student role), table
    definitions come from conn while sample rows & values come only from sample_conn.
    """
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
    tables = [row[0] for row in cur.fetchall()]
    if allowed_tables is not None:
        allowed_set = {t.lower() for t in allowed_tables}
        tables = [t for t in tables if t.lower() in allowed_set]
    sc = sample_conn if sample_conn is not None else conn
    blocks = []
    numeric_value_cols = {"credits", "semester", "batch_year"}

    table_notes = {
        "students_all_200": (
            "200 Sem-3 students (USNs 1RV25..., joinable with attendance_* on usn). "
            "department_code: 'CI'=AIML, 'CS'=CSE, 'CD'=Data Science, 'CY'=Cyber Security."
        ),
        "cie_marks_200_students": (
            "200 students (USNs 1RV26..., SEPARATE cohort — NEVER JOIN with students_all_200 or attendance_* on usn). "
            "Contains branch ('AIML','CD','CSE','CY'), Q1-Q8 scores, CO/PO tags, EL score, total_cie_marks."
        ),
    }

    for t in tables:
        cols = conn.execute(f'PRAGMA table_info("{t}");').fetchall()
        col_names = [c[1] for c in cols]
        col_defs = ", ".join(f"{c[1]} {c[2]}" for c in cols)
        try:
            row_count = sc.execute(f'SELECT COUNT(*) FROM "{t}";').fetchone()[0]
            lines = [f"[{t}] ({row_count} rows) Columns: {col_defs}"]
        except Exception:
            lines = [f"[{t}] Columns: {col_defs}"]

        if t in table_notes:
            lines.append(f"    Info: {table_notes[t]}")
        elif t.startswith("attendance_"):
            lines.append(
                "    Info: 200 Sem-3 students (USNs 1RV25..., joinable with students_all_200 on usn). "
                "'department' is the course-offering dept, NOT student branch."
            )

        try:
            row = sc.execute(f'SELECT * FROM "{t}" LIMIT 1;').fetchone()
            if row:
                sample = ", ".join(f"{col_names[j]}={repr(v)}" for j, v in enumerate(row))
                lines.append(f"    e.g. {sample}")
        except Exception:
            pass

        val_parts = []
        for _, col_name, col_type, _, _, _ in cols:
            is_text = "TEXT" in (col_type or "").upper() or "CHAR" in (col_type or "").upper()
            if not is_text and col_name not in numeric_value_cols:
                continue
            try:
                rows = sc.execute(
                    f'SELECT DISTINCT "{col_name}" FROM "{t}" '
                    f'WHERE "{col_name}" IS NOT NULL ORDER BY "{col_name}" LIMIT 16;'
                ).fetchall()
                vals = [r[0] for r in rows]
                if 1 <= len(vals) <= 15:
                    val_parts.append(f"{col_name}={vals}")
            except Exception:
                continue
        if val_parts:
            lines.append("    Values: " + "; ".join(val_parts))

        blocks.append("\n".join(lines))

    return tables, "\n\n".join(blocks)


def stream_chat(
    prompt: str | None = None,
    messages: list[dict] | None = None,
    model: str | None = None,
    **options,
):
    """
    Generator yielding UTF-8 text chunks from Ollama (/api/chat or /api/generate),
    serialized by _llm_semaphore and closing the upstream stream on disconnect/Stop.
    """
    resolved_model = model or get_active_model()
    use_chat = bool(messages)
    url = OLLAMA_CHAT_URL if use_chat else OLLAMA_GENERATE_URL
    payload: dict = {
        "model": resolved_model,
        "stream": True,
        "think": False,
        "keep_alive": -1,
    }
    if use_chat:
        payload["messages"] = messages
    else:
        payload["prompt"] = prompt or ""
    if options:
        payload["options"] = options

    with _llm_semaphore:
        try:
            resp = requests.post(url, json=payload, stream=True, timeout=120)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError:
            raise RuntimeError(
                f"Cannot reach Ollama at {url}. "
                "Make sure Ollama is running."
            )
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Ollama request failed: {e}")

        try:
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                try:
                    record = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                if record.get("error"):
                    raise RuntimeError(str(record["error"]))
                text = (record.get("message") or {}).get("content") or record.get("response")
                if isinstance(text, str) and text:
                    yield text.encode("utf-8")
                if record.get("done"):
                    break
        finally:
            resp.close()

