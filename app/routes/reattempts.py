from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_examiner_or_admin, require_student
from app.database.session import get_db
from app.models.exam import Exam
from app.models.session import ExamSession, ReattemptRequest
from app.models.user import User
from app.services.reattempt_service import (
    compute_effective_exam_score,
    decide_reattempt_request,
    serialize_reattempt_request,
    submit_reattempt_request,
)

router = APIRouter(tags=["Reattempt Requests & Attempt Governance"])


class ReattemptCreatePayload(BaseModel):
    reason_code: str = Field(
        ...,
        pattern="^(technical_disruption|accidental_window_blur_or_fullscreen_exit|proctoring_false_positive|other)$",
    )
    notes: Optional[str] = Field(default=None, max_length=2000)
    session_id: Optional[int] = None


class ReattemptDecisionPayload(BaseModel):
    decision: str = Field(..., pattern="^(approve|approve_with_conditions|reject)$")
    decision_notes: Optional[str] = Field(default=None, max_length=2000)
    custom_window_start: Optional[datetime] = None
    custom_window_end: Optional[datetime] = None
    force_fresh_randomization: bool = False
    reset_warning_counter: bool = True


@router.post(
    "/exams/{id}/reattempt-requests",
    status_code=status.HTTP_201_CREATED,
    summary="Student submits a reattempt request for a submitted or auto-terminated exam session",
)
def create_reattempt_request(
    id: int,
    payload: ReattemptCreatePayload,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    req = submit_reattempt_request(
        db=db,
        exam_id=id,
        student=current_user,
        reason_code=payload.reason_code,
        notes=payload.notes,
        session_id=payload.session_id,
    )
    return serialize_reattempt_request(req)


@router.get(
    "/exams/{id}/reattempt-requests/mine",
    summary="List current student's reattempt requests for an examination",
)
def get_my_exam_reattempt_requests(
    id: int,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    reqs = list(
        db.scalars(
            select(ReattemptRequest)
            .where(ReattemptRequest.exam_id == id, ReattemptRequest.student_id == current_user.id)
            .order_by(desc(ReattemptRequest.created_at), desc(ReattemptRequest.id))
        ).all()
    )
    return [serialize_reattempt_request(r) for r in reqs]


@router.get(
    "/exams/my-sessions",
    summary="List all exam sessions and reattempt eligibility for the authenticated student",
)
def list_my_exam_sessions(
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    sessions = list(
        db.scalars(
            select(ExamSession)
            .where(ExamSession.student_id == current_user.id)
            .order_by(desc(ExamSession.id))
        ).all()
    )
    reqs = list(
        db.scalars(
            select(ReattemptRequest)
            .where(ReattemptRequest.student_id == current_user.id)
            .order_by(desc(ReattemptRequest.id))
        ).all()
    )
    reqs_by_exam: Dict[int, List[ReattemptRequest]] = {}
    for r in reqs:
        reqs_by_exam.setdefault(r.exam_id, []).append(r)

    sessions_by_exam: Dict[int, List[ExamSession]] = {}
    for s in sessions:
        sessions_by_exam.setdefault(s.exam_id, []).append(s)

    out: List[Dict[str, Any]] = []
    for s in sessions:
        ex: Exam = s.exam
        exam_sessions = sessions_by_exam.get(s.exam_id, [s])
        latest_req = reqs_by_exam.get(s.exam_id, [None])[0]
        eff_score = compute_effective_exam_score(ex, exam_sessions) if ex else s.total_score
        out.append(
            {
                "session_id": s.id,
                "exam_id": s.exam_id,
                "exam_title": ex.title if ex else f"Exam #{s.exam_id}",
                "subject": ex.subject if ex else "",
                "attempt_number": s.attempt_number,
                "max_attempts": ex.max_attempts if ex else 1,
                "reattempt_scoring_policy": ex.reattempt_scoring_policy if ex else "latest_reattempt_replaces",
                "status": s.status.value if hasattr(s.status, "value") else str(s.status),
                "submission_status": s.submission_status,
                "started_at": s.start_time.isoformat() if s.start_time else None,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
                "termination_reason": s.termination_reason,
                "terminated_activity": s.terminated_activity,
                "total_score": s.total_score,
                "effective_score": eff_score,
                "results_published": bool(ex.results_published) if ex else False,
                "latest_reattempt_request": serialize_reattempt_request(latest_req) if latest_req else None,
            }
        )
    return out


@router.get(
    "/reattempt-requests",
    summary="Examiner / Admin view of pending and resolved student reattempt requests",
)
def list_reattempt_requests(
    exam_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    stmt = select(ReattemptRequest).order_by(desc(ReattemptRequest.created_at), desc(ReattemptRequest.id))
    if exam_id is not None:
        stmt = stmt.where(ReattemptRequest.exam_id == exam_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(ReattemptRequest.status == status_filter)
    reqs = list(db.scalars(stmt).all())
    return [serialize_reattempt_request(r) for r in reqs]


@router.post(
    "/reattempt-requests/{request_id}/decide",
    summary="Examiner / Admin approves, conditionally approves, or rejects a reattempt request",
)
def resolve_reattempt_request(
    request_id: int,
    payload: ReattemptDecisionPayload,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    req = decide_reattempt_request(
        db=db,
        request_id=request_id,
        examiner=current_user,
        decision=payload.decision,
        decision_notes=payload.decision_notes,
        custom_window_start=payload.custom_window_start,
        custom_window_end=payload.custom_window_end,
        force_fresh_randomization=payload.force_fresh_randomization,
        reset_warning_counter=payload.reset_warning_counter,
    )
    return serialize_reattempt_request(req)
