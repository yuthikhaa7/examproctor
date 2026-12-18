import io
import json
import os
import re
import zlib
import logging
from typing import Any, Dict, List, Optional, Tuple
import httpx

from app.models.enums import DifficultyLevel, QuestionType

logger = logging.getLogger("pdf_question_service")

try:
    import pypdf  # type: ignore
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False


QUESTION_TYPE_ALIASES: Dict[str, QuestionType] = {
    "mcq": QuestionType.MCQ,
    "single mcq": QuestionType.MCQ,
    "single_mcq": QuestionType.MCQ,
    "mcq_single": QuestionType.MCQ,
    "multi_select": QuestionType.MULTI_SELECT,
    "multi-select": QuestionType.MULTI_SELECT,
    "multiselect": QuestionType.MULTI_SELECT,
    "mcq_multiple": QuestionType.MULTI_SELECT,
    "image_upload": QuestionType.IMAGE_UPLOAD,
    "image / diagram prompt": QuestionType.IMAGE_UPLOAD,
    "diagram": QuestionType.IMAGE_UPLOAD,
    "image": QuestionType.IMAGE_UPLOAD,
    "short_answer": QuestionType.SHORT_ANSWER,
    "long_answer": QuestionType.LONG_ANSWER,
    "subjective": QuestionType.LONG_ANSWER,
    "text": QuestionType.SHORT_ANSWER,
}

# Pattern matching digits, math symbols, or algebraic equations
NUMERIC_OR_EQUATION_RE = re.compile(
    r"(\d|[=+\-*/^%<>≤≥≠≈∑∫√πλ]|"
    r"\b[a-zA-Z]\s*=\s*[a-zA-Z]|"
    r"\bf\s*\(\s*[a-zA-Z]\s*\))",
    re.UNICODE,
)


def normalize_question_type(raw_type: str) -> QuestionType:
    key = (raw_type or "mcq").strip().lower()
    if key in QUESTION_TYPE_ALIASES:
        return QUESTION_TYPE_ALIASES[key]
    return QuestionType(key)


def contains_numbers_or_equations(text: str) -> bool:
    if not text:
        return False
    # Allow normal hyphenated English words (e.g. "client-server", "real-time")
    cleaned = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", " ", text)
    # Allow forward slashes in common phrases like "and/or" or "read/write" ONLY if not math?
    # Better: strictly check digits and math operators
    return bool(NUMERIC_OR_EQUATION_RE.search(cleaned))


def sanitize_no_numbers_or_equations(text: str) -> str:
    """Strictly strip digits, formulas, and mathematical operators from text."""
    if not text:
        return ""
    s = text
    # Remove parenthetical equations/formulas like (x + y = z) or (2n)
    s = re.sub(r"\([^)]*[\d=+\-*/^<>≤≥≠≈∑∫√]+[^)]*\)", "", s)
    # Replace hyphenated words safely before stripping '-'
    s = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", " ", s)
    # Replace slash between words with " or "
    s = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z])", " or ", s)
    # Strip digits and math operators
    s = re.sub(r"[\d=+\-*/^%<>≤≥≠≈∑∫√]+", " ", s)
    # Collapse spaces
    s = re.sub(r"\s{2,}", " ", s).strip()
    s = re.sub(r"\s+([,.;:?!])", r"\1", s)
    return s


def _unescape_pdf_literal(raw: bytes) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x5C and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            if nxt in (0x6E,):  # \n
                out.append(0x0A)
                i += 2
                continue
            elif nxt in (0x72,):  # \r
                out.append(0x0D)
                i += 2
                continue
            elif nxt in (0x74,):  # \t
                out.append(0x09)
                i += 2
                continue
            elif nxt in (0x28, 0x29, 0x5C):  # \( \) \\
                out.append(nxt)
                i += 2
                continue
            elif 0x30 <= nxt <= 0x37:  # octal
                oct_digits = raw[i + 1 : i + 4]
                m = re.match(rb"[0-7]{1,3}", oct_digits)
                if m:
                    out.append(int(m.group(0), 8) & 0xFF)
                    i += 1 + len(m.group(0))
                    continue
        out.append(b)
        i += 1
    try:
        return out.decode("utf-8", errors="ignore")
    except Exception:
        return out.decode("latin-1", errors="ignore")


_PDF_LITERAL_OR_NL_RE = re.compile(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)|T\*|Td|TD|ET")


def _extract_text_from_pdf_stream(stream_bytes: bytes) -> str:
    """Fast regex extraction of text operators from a decoded PDF content stream."""
    chunks: List[str] = []
    # Cap scanned bytes per stream to keep large PDFs responsive
    view = stream_bytes[:250_000]
    for m in _PDF_LITERAL_OR_NL_RE.finditer(view):
        if m.group(1) is not None:
            text = _unescape_pdf_literal(m.group(1))
            if text:
                chunks.append(text)
        else:
            chunks.append("\n")

    raw_text = "".join(chunks)
    clean_lines: List[str] = []
    for ln in raw_text.splitlines():
        cleaned = _clean_pdf_line(ln)
        if cleaned:
            clean_lines.append(cleaned)
    return "\n".join(clean_lines)


def _clean_pdf_line(line: str) -> str:
    """Strip control/non-printable characters and reject garbled CID/font glyph noise."""
    if not line:
        return ""
    # Replace control chars except space/tab
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", line)
    s = re.sub(r"[ \t]+", " ", s).strip()
    if len(s) < 2:
        return ""
    # Reject lines dominated by non-printable or gibberish symbols
    printable_ascii = sum(1 for ch in s if 32 <= ord(ch) <= 126)
    alpha_count = sum(1 for ch in s if ch.isalpha())
    if len(s) > 0 and (printable_ascii / len(s)) < 0.75:
        return ""
    if alpha_count < 2:
        return ""
    # Reject single-character spaced glyph artifacts like "a b c d e"
    tokens = s.split()
    if len(tokens) >= 5 and sum(1 for t in tokens if len(t) == 1) / len(tokens) > 0.7:
        return ""
    return s


def _pure_python_extract_pages(pdf_bytes: bytes) -> List[Dict[str, Any]]:
    """
    Lightweight pure-Python PDF page text extractor.
    Handles uncompressed and FlateDecode streams across multi-page PDFs.
    """
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("Uploaded file is not a valid PDF document (missing %PDF header)")

    # Extract stream ... endstream blocks (bounded to avoid hangs on huge binary PDFs)
    stream_pattern = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.DOTALL)
    extracted_pages: List[str] = []
    total_chars = 0

    for match in stream_pattern.finditer(pdf_bytes):
        if len(extracted_pages) >= 160 or total_chars >= 300_000:
            break
        raw_stream = match.group(1)
        if len(raw_stream) > 512_000:
            continue
        # Check preceding dict for FlateDecode and skip binary image/font streams
        header_slice = pdf_bytes[max(0, match.start() - 350) : match.start()]
        if b"/Subtype /Image" in header_slice or b"/Subtype/Image" in header_slice:
            continue
        decoded = raw_stream
        if b"FlateDecode" in header_slice:
            try:
                decoded = zlib.decompress(raw_stream)
            except Exception:
                try:
                    decoded = zlib.decompress(raw_stream.strip())
                except Exception:
                    continue
        if b"Tj" in decoded or b"TJ" in decoded or b"BT" in decoded:
            text = _extract_text_from_pdf_stream(decoded)
            if text.strip():
                extracted_pages.append(text.strip())
                total_chars += len(text)

    # If no BT/ET streams decoded, try raw text heuristic
    if not extracted_pages:
        raw_str = pdf_bytes.decode("latin-1", errors="ignore")
        literals = [_clean_pdf_line(lit) for lit in re.findall(r"\(([^()]{4,})\)\s*Tj", raw_str)]
        literals = [l for l in literals if l]
        if literals:
            extracted_pages.append("\n".join(literals))

    return [
        {"page_number": idx + 1, "text": txt}
        for idx, txt in enumerate(extracted_pages)
    ]


def extract_pdf_pages(pdf_bytes: bytes) -> List[Dict[str, Any]]:
    """Extract per-page text from a PDF using pypdf when available, else pure-Python fallback."""
    if not pdf_bytes or len(pdf_bytes) < 16:
        raise ValueError("Uploaded PDF file is empty or corrupted")

    if PYPDF_AVAILABLE:
        try:
            reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
            pages = []
            for idx, page in enumerate(reader.pages):
                raw_txt = page.extract_text() or ""
                cleaned_lines = [c for c in (_clean_pdf_line(ln) for ln in raw_txt.splitlines()) if c]
                pages.append({"page_number": idx + 1, "text": "\n".join(cleaned_lines)})
            if any(p["text"] for p in pages):
                return pages
        except Exception as exc:
            logger.debug(f"pypdf extraction fallback triggered: {exc}")

    pages = _pure_python_extract_pages(pdf_bytes)
    if not pages:
        raise ValueError("No extractable text found in PDF. Ensure the PDF contains selectable text (not scanned images).")
    return pages


def _is_heading_line(line: str) -> bool:
    s = line.strip()
    if len(s) < 5 or len(s) > 90:
        return False
    if s.endswith((".", "?", "!", ",", ";", ":")):
        return False
    alpha_chars = sum(1 for c in s if c.isalpha())
    if alpha_chars < 4 or (alpha_chars / len(s)) < 0.5:
        return False
    if re.match(r"^(chapter|section|unit|module|part|topic)\s+[\divx]+[:.\s-]", s, re.I):
        return True
    if re.match(r"^\d+(\.\d+){0,2}\.?\s+[A-Z][A-Za-z]", s):
        return True
    words = s.split()
    if 2 <= len(words) <= 8 and s.isupper() and all(any(c.isalpha() for c in w) for w in words):
        return True
    if 2 <= len(words) <= 8 and all(w[:1].isupper() for w in words if len(w) > 3):
        return True
    return False


def _group_pages_into_sections(pages: List[Dict[str, Any]], max_sections: int = 25) -> List[Dict[str, Any]]:
    """Group pages cleanly into bounded page-range sections for large PDFs."""
    non_empty = [p for p in pages if (p.get("text") or "").strip()]
    if not non_empty:
        return []
    total = len(non_empty)
    chunk_size = max(1, (total + max_sections - 1) // max_sections)
    grouped: List[Dict[str, Any]] = []
    for i in range(0, total, chunk_size):
        chunk = non_empty[i : i + chunk_size]
        p_start = int(chunk[0]["page_number"])
        p_end = int(chunk[-1]["page_number"])
        body = "\n\n".join(p["text"] for p in chunk).strip()
        first_line = next((ln.strip() for ln in body.splitlines() if len(ln.strip()) >= 5), "")
        title_suffix = f": {first_line[:48]}" if first_line else ""
        label = f"Page {p_start}{title_suffix}" if p_start == p_end else f"Pages {p_start}-{p_end}{title_suffix}"
        grouped.append(
            {
                "id": f"sec_{len(grouped) + 1}",
                "title": label,
                "page_start": p_start,
                "page_end": p_end,
                "char_count": len(body),
                "word_count": len(body.split()),
                "preview": body[:200] + ("..." if len(body) > 200 else ""),
                "content": body,
            }
        )
    return grouped


def detect_pdf_sections(pages: List[Dict[str, Any]], max_sections: int = 30) -> List[Dict[str, Any]]:
    """Detect clean structured sections/topics with page ranges, capped for large PDFs."""
    sections: List[Dict[str, Any]] = []
    current_title: Optional[str] = None
    current_start_page = 1
    current_lines: List[str] = []

    def flush_section(end_page: int) -> None:
        nonlocal current_title, current_lines
        body = "\n".join(current_lines).strip()
        if current_title and len(body) >= 40:
            sections.append(
                {
                    "id": f"sec_{len(sections) + 1}",
                    "title": current_title,
                    "page_start": current_start_page,
                    "page_end": end_page,
                    "char_count": len(body),
                    "word_count": len(body.split()),
                    "preview": body[:200] + ("..." if len(body) > 200 else ""),
                    "content": body,
                }
            )
        current_title = None
        current_lines = []

    for page in pages:
        pnum = int(page["page_number"])
        lines = [ln.strip() for ln in (page.get("text") or "").splitlines() if ln.strip()]
        for ln in lines:
            if _is_heading_line(ln):
                flush_section(max(current_start_page, pnum - (1 if not current_lines else 0)))
                current_title = ln
                current_start_page = pnum
                current_lines = []
            else:
                if current_title is None:
                    current_title = f"Page {pnum} Overview"
                    current_start_page = pnum
                current_lines.append(ln)

    if pages:
        flush_section(int(pages[-1]["page_number"]))

    # If a large PDF yields too many noisy headings or none, group cleanly by page ranges
    if not sections or len(sections) > max_sections:
        grouped = _group_pages_into_sections(pages, max_sections=min(25, max_sections))
        if grouped:
            return grouped

    return sections[:max_sections]


def filter_pdf_content(
    pages: List[Dict[str, Any]],
    sections: List[Dict[str, Any]],
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
    selected_sections: Optional[List[str]] = None,
) -> Tuple[str, List[str]]:
    """Filter extracted PDF text by selected section titles/IDs and/or page range."""
    chosen_titles: List[str] = []
    chunks: List[str] = []

    if selected_sections:
        wanted = {s.strip().lower() for s in selected_sections if s and s.strip()}
        for sec in sections:
            if sec["id"].lower() in wanted or sec["title"].lower() in wanted:
                if page_start and sec["page_end"] < page_start:
                    continue
                if page_end and sec["page_start"] > page_end:
                    continue
                chosen_titles.append(sec["title"])
                chunks.append(f"{sec['title']}\n{sec['content']}")

    if not chunks:
        for p in pages:
            pnum = int(p["page_number"])
            if page_start and pnum < page_start:
                continue
            if page_end and pnum > page_end:
                continue
            txt = (p.get("text") or "").strip()
            if txt:
                chunks.append(txt)
        if not chosen_titles:
            chosen_titles = [
                sec["title"]
                for sec in sections
                if (not page_start or sec["page_end"] >= page_start)
                and (not page_end or sec["page_start"] <= page_end)
            ]

    combined = "\n\n".join(chunks).strip()
    if not combined:
        raise ValueError("Selected page range or sections yielded no readable text.")
    return combined[:80000], chosen_titles


def _extract_candidate_facts(text: str, no_numbers_or_equations: bool) -> List[Dict[str, str]]:
    """Extract clean declarative sentences and key concept terms from source text."""
    raw_sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    facts: List[Dict[str, str]] = []
    stopwords = {
        "which", "their", "there", "these", "those", "about", "where", "while",
        "through", "between", "within", "using", "because", "although", "however",
        "should", "would", "could", "other", "system", "process", "method",
    }

    for sent in raw_sentences:
        s = re.sub(r"\s+", " ", sent).strip()
        if len(s) < 25:
            continue
        if no_numbers_or_equations:
            if contains_numbers_or_equations(s):
                s = sanitize_no_numbers_or_equations(s)
            if len(s) < 20 or contains_numbers_or_equations(s):
                continue

        # Identify subject/concept phrase before "is/are/refers to/means/enables"
        m = re.match(
            r"^([A-Za-z][A-Za-z\s]{2,45}?)\s+(?:is|are|refers to|means|enables|provides|ensures|represents)\s+(.+)$",
            s,
            re.IGNORECASE,
        )
        if m:
            concept = m.group(1).strip(" ,:;-")
            definition = m.group(2).strip().rstrip(".")
        else:
            words = [w.strip(".,:;!?()[]{}\"'") for w in s.split()]
            keywords = [w for w in words if len(w) >= 5 and w.isalpha() and w.lower() not in stopwords]
            concept = keywords[0] if keywords else "Core Concept"
            definition = s.rstrip(".")

        facts.append({"concept": concept, "definition": definition, "sentence": s.rstrip(".") + "."})

    return facts


def _generate_with_llm(
    source_text: str,
    subject: str,
    q_type: QuestionType,
    difficulty: DifficultyLevel,
    count: int,
    max_marks: float,
    negative_marks: float,
    no_numbers_or_equations: bool,
) -> Optional[List[Dict[str, Any]]]:
    api_key = (
        os.environ.get("OPENAI_API_KEY")
        or os.environ.get("LLM_API_KEY")
    )
    if not api_key:
        return None

    try:
        constraint = (
            "STRICT CONSTRAINT: Do NOT include any digits (0-9), numbers, arithmetic, formulas, variables, or equations anywhere in question_text, options, or model_answer. Use purely conceptual and qualitative wording."
            if no_numbers_or_equations
            else "Questions may include conceptual or quantitative material grounded in the excerpt."
        )
        system_prompt = (
            "You are an expert academic assessment author. Generate exam questions strictly grounded in the provided excerpt.\n"
            f"Target type: {q_type.value}, difficulty: {difficulty.value}, subject: {subject}, count: {count}.\n"
            f"{constraint}\n"
            "Return strictly valid JSON: {\"questions\": [{\"question_text\": str, \"model_answer\": str, \"options\": [{\"option_text\": str, \"is_correct\": bool}]}]}."
        )
        payload = {
            "model": os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": source_text[:12000]},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.3,
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code == 200:
                parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
                items = parsed.get("questions") or []
                if isinstance(items, list) and len(items) > 0:
                    return items[:count]
    except Exception as exc:
        logger.warning(f"LLM PDF question generation failed, falling back to deterministic engine: {exc}")
    return None


def _generate_deterministic_questions(
    source_text: str,
    subject: str,
    q_type: QuestionType,
    difficulty: DifficultyLevel,
    count: int,
    max_marks: float,
    negative_marks: float,
    no_numbers_or_equations: bool,
    selected_topics: List[str],
) -> List[Dict[str, Any]]:
    facts = _extract_candidate_facts(source_text, no_numbers_or_equations)

    # If strict no-numbers filtering removed all facts, synthesize conceptual facts from clean words
    if not facts:
        clean_words = [
            w for w in re.findall(r"\b[A-Za-z]{5,}\b", sanitize_no_numbers_or_equations(source_text))
        ]
        topic_label = sanitize_no_numbers_or_equations(selected_topics[0]) if selected_topics else subject
        unique_terms = list(dict.fromkeys(clean_words))[:12] or [subject, "architecture", "integrity", "verification"]
        for term in unique_terms:
            facts.append(
                {
                    "concept": term.capitalize(),
                    "definition": f"a foundational conceptual principle within {topic_label}",
                    "sentence": f"{term.capitalize()} is a foundational conceptual principle within {topic_label}.",
                }
            )

    distractor_pool = [f["definition"] for f in facts] + [
        f"an unrelated administrative procedure outside {subject}",
        "a purely manual paper archival workflow without automated validation",
        "a deprecated legacy convention that bypasses verification checks",
        "an optional cosmetic layout rule with no functional impact",
    ]

    generated: List[Dict[str, Any]] = []
    for idx in range(count):
        fact = facts[idx % len(facts)]
        concept = fact["concept"]
        definition = fact["definition"]
        sentence = fact["sentence"]

        difficulty_stem = {
            DifficultyLevel.EASY: "Which statement accurately describes",
            DifficultyLevel.MEDIUM: "How does the material characterize the role of",
            DifficultyLevel.HARD: "Which conceptual analysis best explains the behavior and significance of",
        }[difficulty]

        if q_type in (QuestionType.MCQ, QuestionType.MCQ_SINGLE):
            q_text = f"{difficulty_stem} {concept}?"
            correct_opt = definition[:220]
            other_defs = [d[:220] for d in distractor_pool if d != definition]
            # Guarantee 3 distinct distractors
            distractors: List[str] = []
            for d in other_defs:
                if d and d not in distractors and d != correct_opt:
                    distractors.append(d)
                if len(distractors) == 3:
                    break
            while len(distractors) < 3:
                distractors.append(f"An alternative mechanism unrelated to {concept}")

            options = [{"option_text": correct_opt, "is_correct": True}] + [
                {"option_text": d, "is_correct": False} for d in distractors
            ]
            # Rotate correct answer position deterministically across items
            shift = idx % len(options)
            options = options[shift:] + options[:shift]
            model_ans = f"Correct Option: {correct_opt}. Reference: {sentence}"

        elif q_type in (QuestionType.MULTI_SELECT, QuestionType.MCQ_MULTIPLE):
            second_fact = facts[(idx + 1) % len(facts)]
            q_text = f"Select all conceptual statements that accurately apply to {concept} and related principles in {subject}."
            c1 = sentence[:220]
            c2 = second_fact["sentence"][:220]
            if c2 == c1:
                c2 = f"{concept} contributes directly to reliable system behavior in {subject}."
            d1 = f"{concept} operates completely independently of core {subject} principles."
            d2 = f"{concept} is solely used to bypass standard validation rules."
            options = [
                {"option_text": c1, "is_correct": True},
                {"option_text": d1, "is_correct": False},
                {"option_text": c2, "is_correct": True},
                {"option_text": d2, "is_correct": False},
            ]
            model_ans = f"Correct selections cover: {c1} and {c2}"

        elif q_type == QuestionType.IMAGE_UPLOAD:
            q_text = (
                f"Create and upload a clearly labeled conceptual diagram illustrating {concept} "
                f"and explain its primary components and relationships."
            )
            options = []
            model_ans = (
                f"Expected diagram must clearly label {concept}, illustrate how it connects to "
                f"key components ({definition}), and include concise conceptual annotations."
            )

        else:
            verb = "Define and briefly explain" if q_type in (QuestionType.SHORT_ANSWER, QuestionType.TEXT) else "Analyze in detail"
            q_text = f"{verb} the concept of {concept} as presented in the source material."
            options = []
            model_ans = f"{sentence} Key concept: {concept} — {definition}."

        if no_numbers_or_equations:
            q_text = sanitize_no_numbers_or_equations(q_text)
            model_ans = sanitize_no_numbers_or_equations(model_ans)
            for opt in options:
                opt["option_text"] = sanitize_no_numbers_or_equations(opt["option_text"])
                if not opt["option_text"]:
                    opt["option_text"] = f"Conceptual option regarding {sanitize_no_numbers_or_equations(concept)}"

        generated.append(
            {
                "subject": subject.strip(),
                "question_text": q_text,
                "question_type": q_type.value,
                "difficulty": difficulty.value,
                "marks": float(max_marks),
                "negative_marks": float(negative_marks),
                "model_answer": model_ans,
                "options": options,
                "source_topic": selected_topics[idx % len(selected_topics)] if selected_topics else subject,
            }
        )

    return generated


def generate_questions_from_pdf_bytes(
    pdf_bytes: bytes,
    filename: str,
    subject: str,
    question_type: str = "mcq",
    difficulty: str = "medium",
    count: int = 3,
    max_marks: float = 2.0,
    negative_marks: float = 0.0,
    no_numbers_or_equations: bool = False,
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
    selected_sections: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Extract PDF structure, filter to chosen topics/page range, and generate questions."""
    pages = extract_pdf_pages(pdf_bytes)
    sections = detect_pdf_sections(pages)
    filtered_text, chosen_topics = filter_pdf_content(
        pages=pages,
        sections=sections,
        page_start=page_start,
        page_end=page_end,
        selected_sections=selected_sections,
    )

    q_type_enum = normalize_question_type(question_type)
    diff_enum = DifficultyLevel(difficulty.strip().lower())
    safe_count = max(1, min(20, int(count)))

    llm_items = _generate_with_llm(
        source_text=filtered_text,
        subject=subject,
        q_type=q_type_enum,
        difficulty=diff_enum,
        count=safe_count,
        max_marks=max_marks,
        negative_marks=negative_marks,
        no_numbers_or_equations=no_numbers_or_equations,
    )

    items: List[Dict[str, Any]] = []
    if llm_items:
        for raw in llm_items:
            q_txt = str(raw.get("question_text", "")).strip()
            m_ans = str(raw.get("model_answer", "")).strip()
            opts = raw.get("options") or []
            if no_numbers_or_equations:
                q_txt = sanitize_no_numbers_or_equations(q_txt)
                m_ans = sanitize_no_numbers_or_equations(m_ans)
                opts = [
                    {
                        "option_text": sanitize_no_numbers_or_equations(str(o.get("option_text", ""))),
                        "is_correct": bool(o.get("is_correct", False)),
                    }
                    for o in opts
                ]
            if q_txt:
                items.append(
                    {
                        "subject": subject.strip(),
                        "question_text": q_txt,
                        "question_type": q_type_enum.value,
                        "difficulty": diff_enum.value,
                        "marks": float(max_marks),
                        "negative_marks": float(negative_marks),
                        "model_answer": m_ans or None,
                        "options": opts if q_type_enum in (QuestionType.MCQ, QuestionType.MULTI_SELECT) else [],
                        "source_topic": chosen_topics[0] if chosen_topics else subject,
                    }
                )

    if not items:
        items = _generate_deterministic_questions(
            source_text=filtered_text,
            subject=subject,
            q_type=q_type_enum,
            difficulty=diff_enum,
            count=safe_count,
            max_marks=max_marks,
            negative_marks=negative_marks,
            no_numbers_or_equations=no_numbers_or_equations,
            selected_topics=chosen_topics,
        )

    return {
        "filename": filename,
        "page_count": len(pages),
        "sections": [
            {k: v for k, v in sec.items() if k != "content"}
            for sec in sections
        ],
        "selected_topics": chosen_topics,
        "no_numbers_or_equations": no_numbers_or_equations,
        "generated_items": items,
    }
