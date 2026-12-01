"""
backend/rag.py
RAG (Retrieval-Augmented Generation) pipeline for unstructured institutional docs.

Flow:
  question + role
    → embed question (sentence-transformers, CPU)
    → query ChromaDB with role filter (access control INSIDE the DB, before any text leaves)
    → build prompt with retrieved context
    → call Ollama via llm_service (centralized — same active model as chat & ask-sql)
    → return answer + sources

SECURITY NOTE: role filtering is done inside the Chroma query (where={"role_<role>": True}).
This means restricted chunks are never retrieved and never reach the LLM.
Role is currently accepted from the request body for prototyping — in production it MUST
come from a verified server-side session token, never from the client or the LLM prompt.
"""

from backend.config import CHROMA_DIR, CHROMA_COLLECTION, EMBED_MODEL
import backend.llm_service as llm_service
import re
import time

VALID_ROLES = ["student", "faculty", "hod", "admin"]

# ─── Eligible academic source prefixes (mirrors hybrid.py classifier) ──────────
_ELIGIBLE_SOURCE_PREFIXES = (
    "syllabus_", "scheme_", "handbook_academic_", "handbook_clubs_",
    "handbook_student_services", "attendance_grading", "el_team_rules",
    "library_", "placement_", "rvce_anti_ragging",
    "01_regulations", "02_regulations", "03_cse_syllabus",
    "24_scheme", "25_syllabus", "26_syllabus",
)
_INELIGIBLE_SOURCE_PREFIXES = (
    "fee_payment_circular", "nri_pg_fees", "ug_fee_structure",
    "academic_calendar_", "timetable_", "rvce_hostel_", "hostel_README",
    "15_fee_", "22_nri_pg", "10_hostel_", "12_academic_calendar_",
    "16_exam_", "23_disciplinary",
)
_PERSONAL_SIGNALS = ("my attendance", "my marks", "my cie", "my usn", "my cgpa", "my fee", "my room")
_CONCEPT_SIGNALS = (
    "explain", "what is", "how does", "how do", "describe", "compare",
    "difference between", "define", "example", "study", "learn", "understand",
    "concept", "algorithm", "theory", "types of", "advantages", "disadvantages",
)
_BROAD_SIGNALS = ("entire syllabus", "all units", "full course", "complete syllabus", "all topics", "all modules")
_NOT_FOUND_PATTERNS = (
    r"i could not find this in the available (?:documents|data)\.?[^.\n]*\.?",
    r"no matching passage was found\.?",
)


def _clean_rag_answer(answer: str) -> str:
    text = answer or ""
    text = re.sub(r"\[[^\]]*?\.(?:md|pdf|csv|txt)[^\]]*\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[[^\]\n]*?[›>][^\]\n]*?\]", "", text)
    for pat in _NOT_FOUND_PATTERNS:
        text = re.sub(pat, "", text, flags=re.IGNORECASE)
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and ln not in ("-", "*", "•")]
    return "\n".join(lines).strip()


def _trim_context(text: str, max_chars: int = 2500) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last_break = max(cut.rfind("\n"), cut.rfind(". "))
    if last_break > max_chars // 2:
        return cut[: last_break + 1].strip()
    return cut.strip() + "…"


def _rag_classify_handoff(question: str, sources: list[dict], answer: str, chunks: list) -> dict:
    """Classify external handoff eligibility for RAG-only responses."""
    q = question.lower()
    if any(sig in q for sig in _PERSONAL_SIGNALS):
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    cleaned_answer = _clean_rag_answer(answer)
    is_conceptual = any(sig in q for sig in _CONCEPT_SIGNALS)

    eligible_src = any(
        any(s.get("source", "").startswith(p) for p in _ELIGIBLE_SOURCE_PREFIXES)
        and not any(s.get("source", "").startswith(b) for b in _INELIGIBLE_SOURCE_PREFIXES)
        for s in sources
    )

    topic_words = [w for w in question.split() if len(w) > 3 and w[0].isupper()]
    topic = " ".join(topic_words[:3]) if topic_words else question[:40]

    if not cleaned_answer:
        if not is_conceptual:
            return {"eligible": False, "context": "", "topic": "", "is_broad": False}
        return {"eligible": True, "context": f"Question: {question}", "topic": topic, "is_broad": False}

    if sources and not eligible_src:
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    if not eligible_src and not is_conceptual:
        return {"eligible": False, "context": "", "topic": "", "is_broad": False}

    is_broad = any(sig in q for sig in _BROAD_SIGNALS)
    if is_broad:
        chunk_texts, total = [], 0
        for chunk in chunks:
            raw_text = chunk[0] if isinstance(chunk, (list, tuple)) else str(chunk)
            text = _clean_rag_answer(raw_text)
            if not text:
                continue
            if total + len(text) > 3500:
                break
            chunk_texts.append(text)
            total += len(text)
        context = f"Question: {question}\n\nSummary:\n{_trim_context(cleaned_answer, 1500)}"
        if chunk_texts:
            context += "\n\nContent:\n" + "\n---\n".join(chunk_texts)
    else:
        context = f"Question: {question}\n\nKey Context:\n{_trim_context(cleaned_answer, 2500)}"
    return {"eligible": True, "context": context[:5000], "topic": topic, "is_broad": is_broad}

# ─── Module-level lazy singletons ─────────────────────────────────────────────
# Loaded once on first call; avoids reloading the 80 MB embedding model on every request.

_embedder = None
_chroma_col = None


def _get_embedder():
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        # NOTE: EMBED_MODEL is intentionally separate from the generation model.
        # Switching the generation model (via /models/active) NEVER affects embeddings.
        try:
            _embedder = SentenceTransformer(EMBED_MODEL, local_files_only=True)
        except Exception:
            _embedder = SentenceTransformer(EMBED_MODEL)
    return _embedder


def _get_collection():
    global _chroma_col
    if _chroma_col is None:
        import chromadb
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        _chroma_col = client.get_collection(CHROMA_COLLECTION)
    return _chroma_col


# ─── Main function ─────────────────────────────────────────────────────────────

def answer_question(
    question: str,
    role: str,
    model: str | None = None,
    k: int = 6,
    history: list[dict] | None = None,
) -> dict:
    """
    Retrieve relevant chunks from ChromaDB (role-filtered) and generate an answer via Ollama.

    Args:
        question: The user's question.
        role:     One of "student", "faculty", "hod", "admin".
        model:    Generation model name. None = use the shared active model from llm_service.
        k:        Number of chunks to retrieve.

    Returns:
        {
            "answer": str,
            "sources": [{"source": str, "section": str, "distance": float}],
            "role": str,
        }

    Raises:
        ValueError  — invalid role
        RuntimeError — Ollama unreachable or ChromaDB not initialised
    """
    # ── 1. Validate role ──────────────────────────────────────────────────────
    role = role.strip().lower()
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'. Must be one of {VALID_ROLES}.")

    # ── 2. Embed question (contextualized for follow-ups in this chat) ────────
    search_q = llm_service.contextualize_search_query(question, history, model=model)
    embedder = _get_embedder()
    q_vec = embedder.encode([search_q], normalize_embeddings=True).tolist()

    # ── 3. Query ChromaDB with role filter (wider pool + keyword rerank) ─────
    # The where-filter runs INSIDE Chroma before any documents are returned.
    # Chunks that the role cannot access are never retrieved.
    fetch_k = max(k * 3, 18)
    try:
        col = _get_collection()
        results = col.query(
            query_embeddings=q_vec,
            n_results=fetch_k,
            where={f"role_{role}": True},
        )
    except Exception as e:
        raise RuntimeError(
            f"ChromaDB query failed: {e}. "
            "Have you run `python backend/ingest.py` to build the index?"
        )

    raw_docs = results["documents"][0]
    raw_metas = results["metadatas"][0]
    raw_dists = results["distances"][0]

    if not raw_docs:
        return {
            "answer": "I could not find this in the available documents.",
            "sources": [],
            "role": role,
        }

    # Re-rank candidates using keyword overlap on source, section, and chunk text
    q_tokens = {
        w for w in re.findall(r"[a-z0-9]{2,}", search_q.lower())
        if w not in {
            "what", "is", "the", "of", "by", "on", "and", "to", "in", "for",
            "are", "how", "with", "from", "that", "this", "which", "give", "also",
        }
    }
    scored = []
    for doc, m, d in zip(raw_docs, raw_metas, raw_dists):
        hay = f"{m.get('source', '')} {m.get('section', '')} {doc[:500]}".lower()
        hits = sum(1 for tok in q_tokens if tok in hay)
        adj_score = d - min(hits * 0.04, 0.30)
        scored.append((adj_score, doc, m, d))
    scored.sort(key=lambda x: x[0])

    # Keep at most 3 chunks per source first for diversity, then fill up to k if needed
    picked = []
    overflow = []
    per_source: dict[str, int] = {}
    for item in scored:
        src = item[2]["source"]
        if per_source.get(src, 0) < 3:
            per_source[src] = per_source.get(src, 0) + 1
            picked.append(item)
            if len(picked) >= k:
                break
        else:
            overflow.append(item)
    if len(picked) < k:
        picked.extend(overflow[: k - len(picked)])

    docs = [item[1] for item in picked]
    metas = [item[2] for item in picked]
    dists = [item[3] for item in picked]

    # ── 4. Build sources list ─────────────────────────────────────────────────
    sources = [
        {"source": m["source"], "section": m["section"], "distance": round(d, 4)}
        for m, d in zip(metas, dists)
    ]

    # ── 5. Build context block ────────────────────────────────────────────────
    context_parts = []
    for doc, meta in zip(docs, metas):
        cite = f"[{meta['source']} > {meta['section']}]"
        context_parts.append(f"{cite}\n{doc}")
    context = "\n\n---\n\n".join(context_parts)

    # ── 6. Build prompt ───────────────────────────────────────────────────────
    history_block = llm_service.format_history(history, max_turns=6)
    prompt = (
        "/no_think "
        "You are an institutional AI assistant for RVCE, Bengaluru. "
        "Answer ONLY from the context and previous turns in this chat provided below. Do not use any external knowledge.\n\n"
        "Rules:\n"
        "- Cite your sources as [filename > section] when you use information from a chunk.\n"
        "- Never output placeholder labels like [Subject 1] or [Name]; list the actual names/codes from the context.\n"
        "- If the context does not contain a clear answer, say exactly: "
        "'I could not find this in the available documents.' Do not guess.\n"
        "- Never invent numbers, dates, or rules.\n"
        "- If the context mentions rules from different schemes (e.g. 2022 vs 2024 regulations), "
        "state both and name each scheme explicitly.\n"
        "- Be concise: 3–6 sentences is ideal unless the question needs a list.\n\n"
        f"Context:\n{context}\n\n"
        f"{history_block}"
        f"Question ({role}): {question}\n\n"
        "Answer:"
    )

    # ── 7. Call Ollama via centralized llm_service ────────────────────────────
    # model=None → uses the shared active model (same as chat & ask-sql)
    try:
        t0 = time.time()
        result = llm_service.generate(
            prompt=prompt,
            model=model,  # None = active model
            temperature=0.1,
            num_predict=400,
            num_ctx=4096,
        )
        time_taken_ms = round((time.time() - t0) * 1000)
    except RuntimeError:
        raise  # propagate to caller

    answer = result.get("response", "").strip()
    if not answer:
        answer = "I could not find this in the available documents."

    # Build external handoff classification
    # We need chunk tuples for broad payload; reconstruct from docs + metas + dists
    chunks_for_handoff = [(doc, m["source"], m["section"], round(d, 4))
                          for doc, m, d in zip(docs, metas, dists)]
    handoff = _rag_classify_handoff(question, sources, answer, chunks_for_handoff)

    return {
        "answer":           answer,
        "sources":          sources,
        "role":             role,
        "time_taken_ms":    time_taken_ms,
        "external_handoff": handoff,
    }
