import csv
import io
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models.question import QuestionBank
from app.models.enums import DifficultyLevel, QuestionType, QuestionReviewStatus
from app.schemas.question import QuestionCreate, OptionCreate
from app.services.question_service import create_question


def export_questions_as_json(questions: List[QuestionBank]) -> str:
    payload = []
    for q in questions:
        payload.append(
            {
                "id": q.id,
                "subject": q.subject,
                "question_type": q.question_type.value if hasattr(q.question_type, "value") else str(q.question_type),
                "difficulty": q.difficulty.value if hasattr(q.difficulty, "value") else str(q.difficulty),
                "question_text": q.question_text,
                "marks": float(q.marks),
                "negative_marks": float(q.negative_marks),
                "model_answer": q.model_answer,
                "review_status": q.review_status,
                "options": [
                    {"option_text": o.option_text, "is_correct": bool(o.is_correct)}
                    for o in q.options
                ],
            }
        )
    return json.dumps({"questions": payload}, indent=2)


def export_questions_as_csv(questions: List[QuestionBank]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "subject",
            "question_type",
            "difficulty",
            "marks",
            "negative_marks",
            "review_status",
            "question_text",
            "options_json",
            "model_answer",
        ]
    )
    for q in questions:
        q_type = q.question_type.value if hasattr(q.question_type, "value") else str(q.question_type)
        diff = q.difficulty.value if hasattr(q.difficulty, "value") else str(q.difficulty)
        opts_json = json.dumps(
            [{"option_text": o.option_text, "is_correct": bool(o.is_correct)} for o in q.options]
        )
        writer.writerow(
            [
                q.id,
                q.subject,
                q_type,
                diff,
                float(q.marks),
                float(q.negative_marks),
                q.review_status,
                q.question_text,
                opts_json,
                q.model_answer or "",
            ]
        )
    return buf.getvalue()


def export_questions_as_markdown(questions: List[QuestionBank]) -> str:
    blocks: List[str] = []
    for idx, q in enumerate(questions, start=1):
        q_type = q.question_type.value if hasattr(q.question_type, "value") else str(q.question_type)
        diff = q.difficulty.value if hasattr(q.difficulty, "value") else str(q.difficulty)
        lines = [
            f"## Q{idx}",
            f"- Subject: {q.subject}",
            f"- Type: {q_type}",
            f"- Difficulty: {diff}",
            f"- Marks: {float(q.marks)}",
            f"- Negative Marks: {float(q.negative_marks)}",
            f"- Status: {q.review_status}",
            "",
            f"Question: {q.question_text}",
        ]
        if q.options:
            lines.append("")
            lines.append("Options:")
            for opt in q.options:
                mark = "x" if opt.is_correct else " "
                lines.append(f"- [{mark}] {opt.option_text}")
        if q.model_answer:
            lines.append("")
            lines.append(f"Model Answer: {q.model_answer}")
        blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks)


def _parse_options_from_row(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_json = row.get("options_json") or row.get("options")
    if isinstance(raw_json, list):
        return raw_json
    if isinstance(raw_json, str) and raw_json.strip():
        stripped = raw_json.strip()
        if stripped.startswith("["):
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return parsed
        # Support pipe-delimited options e.g. "A|B|C|D" with correct_options="0" or "A"
        parts = [p.strip() for p in stripped.split("|") if p.strip()]
        correct_raw = str(row.get("correct_options") or row.get("correct") or "").strip()
        correct_tokens = {c.strip() for c in correct_raw.split(",") if c.strip()}
        opts = []
        for idx, text in enumerate(parts):
            is_corr = (
                str(idx) in correct_tokens
                or str(idx + 1) in correct_tokens
                or text in correct_tokens
            )
            opts.append({"option_text": text, "is_correct": is_corr})
        return opts
    return []


def _parse_csv_items(content: str) -> List[Dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(content.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV file is missing a header row")
    items: List[Dict[str, Any]] = []
    for row in reader:
        normalized = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
        opts = _parse_options_from_row(normalized)
        items.append(
            {
                "subject": normalized.get("subject", ""),
                "question_type": normalized.get("question_type") or normalized.get("type") or "",
                "difficulty": normalized.get("difficulty") or "medium",
                "marks": normalized.get("marks") or 1.0,
                "negative_marks": normalized.get("negative_marks") or 0.0,
                "question_text": normalized.get("question_text") or normalized.get("question") or "",
                "model_answer": normalized.get("model_answer") or None,
                "options": opts,
            }
        )
    return items


def _parse_json_items(content: str) -> List[Dict[str, Any]]:
    parsed = json.loads(content)
    if isinstance(parsed, dict) and isinstance(parsed.get("questions"), list):
        return parsed["questions"]
    if isinstance(parsed, list):
        return parsed
    raise ValueError("JSON import must be a list of question objects or {\"questions\": [...]}")


def _parse_markdown_items(content: str) -> List[Dict[str, Any]]:
    blocks = [b.strip() for b in re.split(r"\n\s*---\s*\n|\n(?=##\s+Q?\d*)", content.strip()) if b.strip()]
    items: List[Dict[str, Any]] = []
    for blk in blocks:
        lines = blk.splitlines()
        meta: Dict[str, str] = {}
        options: List[Dict[str, Any]] = []
        question_lines: List[str] = []
        model_lines: List[str] = []
        mode: Optional[str] = None

        for raw_ln in lines:
            ln = raw_ln.strip()
            if not ln or ln.startswith("## "):
                continue
            m_meta = re.match(r"^[-*]?\s*(Subject|Type|Difficulty|Marks|Negative Marks|Status)\s*:\s*(.+)$", ln, re.I)
            if m_meta:
                meta[m_meta.group(1).lower()] = m_meta.group(2).strip()
                mode = None
                continue
            m_q = re.match(r"^(?:Question|Prompt)\s*:\s*(.*)$", ln, re.I)
            if m_q:
                mode = "question"
                if m_q.group(1).strip():
                    question_lines.append(m_q.group(1).strip())
                continue
            if re.match(r"^Options\s*:?$", ln, re.I):
                mode = "options"
                continue
            m_ma = re.match(r"^Model Answer\s*:\s*(.*)$", ln, re.I)
            if m_ma:
                mode = "model"
                if m_ma.group(1).strip():
                    model_lines.append(m_ma.group(1).strip())
                continue

            m_opt = re.match(r"^[-*]\s*\[(x|X|\s)\]\s*(.+)$", ln)
            if m_opt:
                options.append(
                    {
                        "option_text": m_opt.group(2).strip(),
                        "is_correct": m_opt.group(1).lower() == "x",
                    }
                )
                continue

            if mode == "question":
                question_lines.append(ln)
            elif mode == "model":
                model_lines.append(ln)

        items.append(
            {
                "subject": meta.get("subject", ""),
                "question_type": meta.get("type", "mcq"),
                "difficulty": meta.get("difficulty", "medium"),
                "marks": meta.get("marks", 1.0),
                "negative_marks": meta.get("negative marks", 0.0),
                "question_text": " ".join(question_lines).strip(),
                "model_answer": " ".join(model_lines).strip() or None,
                "options": options,
            }
        )
    return items


def import_questions_from_text(
    db: Session,
    creator_id: int,
    fmt: str,
    content: str,
    target_review_status: str = "draft",
) -> Dict[str, Any]:
    """Parse CSV, JSON, or structured Markdown and import valid questions with per-row errors."""
    clean_fmt = (fmt or "").strip().lower()
    if clean_fmt in ("md", "markdown"):
        clean_fmt = "markdown"
    if clean_fmt not in ("csv", "json", "markdown"):
        raise ValueError(f"Unsupported import format '{fmt}'. Use csv, json, or markdown.")

    if target_review_status not in (
        QuestionReviewStatus.DRAFT.value,
        QuestionReviewStatus.UNVERIFIED.value,
        QuestionReviewStatus.APPROVED.value,
    ):
        raise ValueError("target_review_status must be 'draft', 'unverified', or 'approved'")

    if clean_fmt == "csv":
        raw_items = _parse_csv_items(content)
    elif clean_fmt == "json":
        raw_items = _parse_json_items(content)
    else:
        raw_items = _parse_markdown_items(content)

    imported_ids: List[int] = []
    errors: List[Dict[str, Any]] = []

    for idx, raw in enumerate(raw_items, start=1):
        try:
            q_type = QuestionType(str(raw.get("question_type", "")).strip().lower())
            diff = DifficultyLevel(str(raw.get("difficulty", "medium")).strip().lower())
            marks = float(raw.get("marks", 1.0))
            neg_marks = float(raw.get("negative_marks", 0.0) or 0.0)
            opts_raw = raw.get("options") or []
            opts = [
                OptionCreate(
                    option_text=str(o.get("option_text", "")).strip(),
                    is_correct=bool(o.get("is_correct", False)),
                )
                for o in opts_raw
            ] if opts_raw else None

            q_in = QuestionCreate(
                subject=str(raw.get("subject", "")).strip(),
                question_text=str(raw.get("question_text", "")).strip(),
                question_type=q_type,
                difficulty=diff,
                marks=marks,
                negative_marks=neg_marks,
                model_answer=str(raw["model_answer"]).strip() if raw.get("model_answer") else None,
                review_status=QuestionReviewStatus(target_review_status),
                source_metadata={"imported_format": clean_fmt},
                options=opts,
            )
            created = create_question(db=db, question_in=q_in, creator_id=creator_id)
            imported_ids.append(created.id)
        except Exception as exc:
            db.rollback()
            errors.append(
                {
                    "row": idx,
                    "preview": str(raw.get("question_text", ""))[:80] or f"Row {idx}",
                    "error": str(exc),
                }
            )

    return {
        "format": clean_fmt,
        "target_review_status": target_review_status,
        "total_rows": len(raw_items),
        "imported_count": len(imported_ids),
        "failed_count": len(errors),
        "imported_ids": imported_ids,
        "errors": errors,
    }
