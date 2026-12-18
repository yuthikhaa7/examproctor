import json
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, status, Query, HTTPException, UploadFile, File, Form, Response, Body
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.user import User
from app.models.enums import DifficultyLevel, QuestionType, QuestionReviewStatus
from app.schemas.question import (
    QuestionCreate,
    QuestionUpdate,
    QuestionResponse,
    OptionCreate,
)
from app.auth.dependencies import require_examiner_or_admin
from app.services.question_service import (
    create_question,
    list_questions,
    get_question,
    update_question,
    delete_question,
    bulk_update_review_status,
)
from app.services.pdf_question_service import (
    extract_pdf_pages,
    detect_pdf_sections,
    generate_questions_from_pdf_bytes,
)
from app.services.question_io_service import (
    export_questions_as_csv,
    export_questions_as_json,
    export_questions_as_markdown,
    import_questions_from_text,
)

router = APIRouter(prefix="/questions", tags=["Question Bank Management"])


@router.post(
    "",
    response_model=QuestionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new question in the question bank",
)
def create_new_question(
    question_in: QuestionCreate,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> QuestionResponse:
    """
    Create a new question with options, subject, marks, difficulty, and model answer.
    Restricted to authorized Examiners and Administrators.
    """
    question = create_question(db=db, question_in=question_in, creator_id=current_user.id)
    return QuestionResponse.model_validate(question)


@router.get(
    "",
    response_model=List[QuestionResponse],
    summary="List questions with optional subject, difficulty, question-type, and review_status filtering",
)
def get_questions_list(
    subject: Optional[str] = Query(default=None, description="Filter by subject"),
    difficulty: Optional[DifficultyLevel] = Query(default=None, description="Filter by difficulty"),
    question_type: Optional[QuestionType] = Query(default=None, description="Filter by question type"),
    review_status: Optional[str] = Query(default=None, description="Filter by review status (draft, unverified, approved, all)"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> List[QuestionResponse]:
    """
    List questions with filtering and pagination.
    Restricted to authorized Examiners and Administrators.
    """
    questions = list_questions(
        db=db,
        subject=subject,
        difficulty=difficulty,
        question_type=question_type,
        review_status=review_status,
        skip=skip,
        limit=limit,
    )
    return [QuestionResponse.model_validate(q) for q in questions]


class BulkApproveRequest(BaseModel):
    question_ids: List[int] = Field(..., min_length=1)
    review_status: str = Field(default="approved", pattern="^(approved|draft|unverified)$")


@router.post(
    "/pdf-sections",
    summary="Extract sections, headings, and page ranges from an uploaded PDF",
)
async def inspect_pdf_sections(
    file: UploadFile = File(...),
    current_user: User = Depends(require_examiner_or_admin),
) -> Dict[str, Any]:
    contents = await file.read()
    try:
        pages = extract_pdf_pages(contents)
        sections = detect_pdf_sections(pages)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to inspect PDF sections: {str(exc)}",
        )

    return {
        "filename": file.filename or "document.pdf",
        "page_count": len(pages),
        "sections": [{k: v for k, v in s.items() if k != "content"} for s in sections],
        "pages": [
            {
                "page_number": p["page_number"],
                "char_count": len(p["text"]),
                "preview": p["text"][:200] + ("..." if len(p["text"]) > 200 else ""),
            }
            for p in pages
        ],
    }


@router.post(
    "/generate-from-pdf",
    summary="Generate draft/unverified questions from an uploaded PDF with topic/page & format controls",
)
def generate_questions_from_pdf(
    file: UploadFile = File(...),
    action: str = Form(default="generate"),
    subject: str = Form(default="General"),
    question_type: str = Form(default="mcq"),
    difficulty: str = Form(default="medium"),
    count: int = Form(default=3),
    max_marks: float = Form(default=2.0),
    negative_marks: float = Form(default=0.0),
    no_numbers_or_equations: bool = Form(default=False),
    page_start: Optional[int] = Form(default=None),
    page_end: Optional[int] = Form(default=None),
    selected_sections: Optional[str] = Form(default=None),
    review_status: str = Form(default="draft"),
    save_to_bank: bool = Form(default=True),
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    contents = file.file.read()
    if max_marks <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="max_marks must be > 0")
    if negative_marks < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="negative_marks must be >= 0")

    if action == "inspect":
        try:
            pages = extract_pdf_pages(contents)
            sections = detect_pdf_sections(pages)
            return {
                "filename": file.filename or "document.pdf",
                "page_count": len(pages),
                "sections": [{k: v for k, v in s.items() if k != "content"} for s in sections],
                "questions": [],
            }
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to inspect PDF: {str(exc)}",
            )

    parsed_sections: Optional[List[str]] = None
    if selected_sections:
        stripped = selected_sections.strip()
        if stripped.startswith("["):
            try:
                parsed_sections = [str(x) for x in json.loads(stripped)]
            except Exception:
                parsed_sections = [s.strip() for s in stripped.split(",") if s.strip()]
        else:
            parsed_sections = [s.strip() for s in stripped.split(",") if s.strip()]

    target_status = review_status.strip().lower()
    if target_status not in ("draft", "unverified", "approved"):
        target_status = "draft"

    try:
        result = generate_questions_from_pdf_bytes(
            pdf_bytes=contents,
            filename=file.filename or "document.pdf",
            subject=subject,
            question_type=question_type,
            difficulty=difficulty,
            count=count,
            max_marks=max_marks,
            negative_marks=negative_marks,
            no_numbers_or_equations=no_numbers_or_equations,
            page_start=page_start,
            page_end=page_end,
            selected_sections=parsed_sections,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"PDF question generation failed: {str(exc)}",
        )

    saved_questions: List[QuestionResponse] = []
    if save_to_bank:
        try:
            for item in result["generated_items"]:
                opts = (
                    [OptionCreate(**o) for o in item["options"]]
                    if item.get("options")
                    else None
                )
                q_in = QuestionCreate(
                    subject=item["subject"],
                    question_text=item["question_text"],
                    question_type=QuestionType(item["question_type"]),
                    difficulty=DifficultyLevel(item["difficulty"]),
                    marks=item["marks"],
                    negative_marks=item["negative_marks"],
                    model_answer=item.get("model_answer"),
                    review_status=QuestionReviewStatus(target_status),
                    source_metadata={
                        "source": "pdf_generation",
                        "filename": result["filename"],
                        "topic": item.get("source_topic"),
                        "no_numbers_or_equations": no_numbers_or_equations,
                        "page_start": page_start,
                        "page_end": page_end,
                    },
                    options=opts,
                )
                created = create_question(db=db, question_in=q_in, creator_id=current_user.id)
                saved_questions.append(QuestionResponse.model_validate(created))
        except Exception as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Generated questions failed validation or save: {str(exc)}",
            )

    return {
        "filename": result["filename"],
        "page_count": result["page_count"],
        "sections": result["sections"],
        "selected_topics": result["selected_topics"],
        "no_numbers_or_equations": no_numbers_or_equations,
        "generated_count": len(result["generated_items"]),
        "saved_questions": [q.model_dump() for q in saved_questions],
        "drafts": result["generated_items"] if not save_to_bank else [],
    }


@router.get(
    "/export",
    summary="Export filtered Question Bank items in CSV, JSON, or Markdown format",
)
def export_questions(
    format: str = Query(default="json", pattern="^(csv|json|markdown|md)$"),
    subject: Optional[str] = Query(default=None),
    difficulty: Optional[DifficultyLevel] = Query(default=None),
    question_type: Optional[QuestionType] = Query(default=None),
    review_status: Optional[str] = Query(default=None),
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Response:
    questions = list_questions(
        db=db,
        subject=subject,
        difficulty=difficulty,
        question_type=question_type,
        review_status=review_status,
        skip=0,
        limit=1000,
    )
    fmt = format.lower()
    if fmt == "csv":
        body = export_questions_as_csv(questions)
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="question_bank.csv"'},
        )
    if fmt in ("markdown", "md"):
        body = export_questions_as_markdown(questions)
        return Response(
            content=body,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="question_bank.md"'},
        )
    body = export_questions_as_json(questions)
    return Response(
        content=body,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="question_bank.json"'},
    )


@router.post(
    "/import",
    summary="Bulk import questions from CSV, JSON, or structured Markdown with per-row validation",
)
async def import_questions(
    file: Optional[UploadFile] = File(default=None),
    format: Optional[str] = Form(default=None),
    content: Optional[str] = Form(default=None),
    target_review_status: str = Form(default="draft"),
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    raw_content = content or ""
    inferred_fmt = (format or "").strip().lower()

    if file is not None:
        file_bytes = await file.read()
        raw_content = file_bytes.decode("utf-8", errors="replace")
        if not inferred_fmt and file.filename:
            lower_name = file.filename.lower()
            if lower_name.endswith(".csv"):
                inferred_fmt = "csv"
            elif lower_name.endswith(".md") or lower_name.endswith(".markdown"):
                inferred_fmt = "markdown"
            elif lower_name.endswith(".json"):
                inferred_fmt = "json"

    if not raw_content.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No import content or file provided",
        )
    if not inferred_fmt:
        stripped = raw_content.strip()
        inferred_fmt = "json" if stripped.startswith(("[", "{")) else ("markdown" if "## " in stripped or "Question:" in stripped else "csv")

    try:
        return import_questions_from_text(
            db=db,
            creator_id=current_user.id,
            fmt=inferred_fmt,
            content=raw_content,
            target_review_status=target_review_status.strip().lower(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post(
    "/bulk-approve",
    summary="Bulk approve or change review status for generated/imported questions",
)
def bulk_approve_questions(
    payload: BulkApproveRequest,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    updated = bulk_update_review_status(
        db=db,
        question_ids=payload.question_ids,
        review_status=payload.review_status,
    )
    return {
        "updated_count": len(updated),
        "review_status": payload.review_status,
        "question_ids": [q.id for q in updated],
    }


@router.post(
    "/{id}/approve",
    response_model=QuestionResponse,
    summary="Approve a single draft/unverified question",
)
def approve_single_question(
    id: int,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> QuestionResponse:
    updated = bulk_update_review_status(db=db, question_ids=[id], review_status="approved")
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Question with ID {id} not found")
    return QuestionResponse.model_validate(updated[0])


@router.get(
    "/{id}",
    response_model=QuestionResponse,
    summary="Retrieve a question by ID",
)
def get_single_question(
    id: int,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> QuestionResponse:
    """Retrieve full details of a single question, including options and model answer."""
    question = get_question(db=db, question_id=id)
    return QuestionResponse.model_validate(question)


@router.put(
    "/{id}",
    response_model=QuestionResponse,
    summary="Update a question by ID",
)
def update_existing_question(
    id: int,
    question_in: QuestionUpdate,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> QuestionResponse:
    """Update question content, marks, difficulty, question type, or options."""
    question = update_question(db=db, question_id=id, question_in=question_in)
    return QuestionResponse.model_validate(question)


@router.delete(
    "/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a question from the question bank",
)
def delete_existing_question(
    id: int,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> None:
    """Delete a question and its associated options."""
    delete_question(db=db, question_id=id)

