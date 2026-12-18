from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.enums import ExamSessionStatus, ReattemptReasonCode, ReattemptScoringPolicy, ReattemptStatus
from app.models.exam import Exam
from app.models.session import ExamSession, ReattemptRequest
from app.models.user import User
from app.services.audit_service import record_platform_audit


def get_student_sessions_for_exam(db: Session, exam_id: int, student_id: int) -> List[ExamSession]:
    return list(
        db.scalars(
            select(ExamSession)
            .where(ExamSession.exam_id == exam_id, ExamSession.student_id == student_id)
            .order_by(ExamSession.attempt_number.asc(), ExamSession.id.asc())
        ).all()
    )


def get_unconsumed_approved_reattempt(
    db: Session,
    exam_id: int,
    student_id: int,
) -> Optional[ReattemptRequest]:
    return db.scalar(
        select(ReattemptRequest)
        .where(
            ReattemptRequest.exam_id == exam_id,
            ReattemptRequest.student_id == student_id,
            ReattemptRequest.status.in_(
                [ReattemptStatus.APPROVED.value, ReattemptStatus.APPROVED_WITH_CONDITIONS.value]
            ),
            ReattemptRequest.consumed_session_id.is_(None),
        )
        .order_by(desc(ReattemptRequest.decided_at), desc(ReattemptRequest.id))
    )


def submit_reattempt_request(
    db: Session,
    *,
    exam_id: int,
    student: User,
    reason_code: str,
    notes: Optional[str] = None,
    session_id: Optional[int] = None,
) -> ReattemptRequest:
    exam = db.scalar(select(Exam).where(Exam.id == exam_id))
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Exam {exam_id} not found")

    try:
        validated_reason = ReattemptReasonCode(reason_code.strip().lower()).value
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Invalid reason_code. Allowed: technical_disruption, "
                "accidental_window_blur_or_fullscreen_exit, proctoring_false_positive, other"
            ),
        )

    if session_id is not None:
        session = db.scalar(
            select(ExamSession).where(
                ExamSession.id == session_id,
                ExamSession.exam_id == exam_id,
                ExamSession.student_id == student.id,
            )
        )
    else:
        session = db.scalar(
            select(ExamSession)
            .where(ExamSession.exam_id == exam_id, ExamSession.student_id == student.id)
            .order_by(desc(ExamSession.attempt_number), desc(ExamSession.id))
        )

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed or terminated examination session found to request a reattempt for",
        )

    is_ended = (
        session.submission_status == "submitted"
        or session.status in (ExamSessionStatus.COMPLETED, ExamSessionStatus.TIMED_OUT, ExamSessionStatus.TERMINATED)
    )
    if not is_ended:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reattempt requests can only be submitted after the session is submitted or auto-terminated",
        )

    existing_pending = db.scalar(
        select(ReattemptRequest).where(
            ReattemptRequest.session_id == session.id,
            ReattemptRequest.status == ReattemptStatus.PENDING.value,
        )
    )
    if existing_pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A pending reattempt request already exists for this session",
        )

    existing_approved = get_unconsumed_approved_reattempt(db, exam_id=exam_id, student_id=student.id)
    if existing_approved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You already have an approved reattempt waiting to be started for this examination",
        )

    req = ReattemptRequest(
        exam_id=exam_id,
        session_id=session.id,
        student_id=student.id,
        reason_code=validated_reason,
        notes=notes.strip() if notes else None,
        status=ReattemptStatus.PENDING.value,
        created_at=utc_now(),
    )
    db.add(req)
    db.flush()

    record_platform_audit(
        db,
        actor=student,
        action="reattempt_request_submitted",
        target_type="reattempt_request",
        target_id=req.id,
        details={
            "exam_id": exam_id,
            "session_id": session.id,
            "attempt_number": session.attempt_number,
            "session_status": session.status.value if hasattr(session.status, "value") else str(session.status),
            "reason_code": validated_reason,
        },
    )

    db.commit()
    db.refresh(req)
    return req


def decide_reattempt_request(
    db: Session,
    *,
    request_id: int,
    examiner: User,
    decision: str,
    decision_notes: Optional[str] = None,
    custom_window_start: Optional[datetime] = None,
    custom_window_end: Optional[datetime] = None,
    force_fresh_randomization: bool = False,
    reset_warning_counter: bool = True,
) -> ReattemptRequest:
    req = db.scalar(select(ReattemptRequest).where(ReattemptRequest.id == request_id))
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reattempt request not found")

    if req.status != ReattemptStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Reattempt request #{request_id} has already been resolved as '{req.status}'",
        )

    clean_decision = decision.strip().lower()
    if clean_decision not in ("approve", "approve_with_conditions", "reject"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Decision must be 'approve', 'approve_with_conditions', or 'reject'",
        )

    if custom_window_start and custom_window_end:
        ws = custom_window_start if custom_window_start.tzinfo else custom_window_start.replace(tzinfo=timezone.utc)
        we = custom_window_end if custom_window_end.tzinfo else custom_window_end.replace(tzinfo=timezone.utc)
        if ws >= we:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Custom reattempt window start must be strictly before end",
            )
        req.custom_window_start = ws
        req.custom_window_end = we
    else:
        req.custom_window_start = custom_window_start
        req.custom_window_end = custom_window_end

    if clean_decision == "approve":
        req.status = ReattemptStatus.APPROVED.value
        req.force_fresh_randomization = bool(force_fresh_randomization)
        req.reset_warning_counter = bool(reset_warning_counter)
    elif clean_decision == "approve_with_conditions":
        req.status = ReattemptStatus.APPROVED_WITH_CONDITIONS.value
        req.force_fresh_randomization = bool(force_fresh_randomization)
        req.reset_warning_counter = bool(reset_warning_counter)
    else:
        req.status = ReattemptStatus.REJECTED.value

    req.decision_notes = decision_notes.strip() if decision_notes else None
    req.decided_by = examiner.id
    req.decided_at = utc_now()

    record_platform_audit(
        db,
        actor=examiner,
        action=f"reattempt_request_{req.status}",
        target_type="reattempt_request",
        target_id=req.id,
        details={
            "exam_id": req.exam_id,
            "session_id": req.session_id,
            "student_id": req.student_id,
            "decision": req.status,
            "decision_notes": req.decision_notes,
            "custom_window_start": req.custom_window_start.isoformat() if req.custom_window_start else None,
            "custom_window_end": req.custom_window_end.isoformat() if req.custom_window_end else None,
            "force_fresh_randomization": req.force_fresh_randomization,
            "reset_warning_counter": req.reset_warning_counter,
        },
    )

    db.commit()
    db.refresh(req)
    return req


def compute_effective_exam_score(exam: Exam, sessions: List[ExamSession]) -> Optional[float]:
    submitted = [
        s for s in sorted(sessions, key=lambda x: (x.attempt_number, x.id))
        if s.submission_status == "submitted" and s.total_score is not None
    ]
    if not submitted:
        return None
    scores = [float(s.total_score) for s in submitted]
    policy = (exam.reattempt_scoring_policy or ReattemptScoringPolicy.LATEST_REATTEMPT_REPLACES.value).lower()
    if policy == ReattemptScoringPolicy.HIGHEST_SCORE.value:
        return round(max(scores), 2)
    if policy == ReattemptScoringPolicy.AVERAGE.value:
        return round(sum(scores) / len(scores), 2)
    return round(scores[-1], 2)


def serialize_reattempt_request(req: ReattemptRequest) -> Dict[str, Any]:
    sess = req.session
    ex = req.exam
    st = req.student
    return {
        "id": req.id,
        "exam_id": req.exam_id,
        "exam_title": ex.title if ex else f"Exam #{req.exam_id}",
        "session_id": req.session_id,
        "attempt_number": sess.attempt_number if sess else 1,
        "session_status": (sess.status.value if hasattr(sess.status, "value") else str(sess.status)) if sess else None,
        "submission_status": sess.submission_status if sess else None,
        "warning_counts": dict(sess.proctor_warning_counts or {}) if sess else {},
        "suspicion_score": sess.suspicion_score if sess else 0,
        "termination_reason": sess.termination_reason if sess else None,
        "terminated_activity": sess.terminated_activity if sess else None,
        "session_started_at": sess.start_time.isoformat() if (sess and sess.start_time) else None,
        "session_submitted_at": sess.submitted_at.isoformat() if (sess and sess.submitted_at) else None,
        "student_id": req.student_id,
        "student_name": st.name if st else f"Student #{req.student_id}",
        "student_email": st.email if st else "",
        "reason_code": req.reason_code,
        "notes": req.notes,
        "status": req.status,
        "decision_notes": req.decision_notes,
        "custom_window_start": req.custom_window_start.isoformat() if req.custom_window_start else None,
        "custom_window_end": req.custom_window_end.isoformat() if req.custom_window_end else None,
        "force_fresh_randomization": req.force_fresh_randomization,
        "reset_warning_counter": req.reset_warning_counter,
        "decided_by": req.decided_by,
        "decided_at": req.decided_at.isoformat() if req.decided_at else None,
        "consumed_session_id": req.consumed_session_id,
        "created_at": req.created_at.isoformat(),
    }
