import io
import os
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, status, Query, HTTPException, UploadFile, File, Body
from PIL import Image
from sqlalchemy.orm import Session
from sqlalchemy import select, desc
from sqlalchemy.exc import IntegrityError

from app.database.session import get_db
from app.models.base import utc_now
from app.models.user import User
from app.models.enums import UserRole, ExamSessionStatus, QuestionType
from app.models.session import ExamSession, SessionQuestion, Answer, Result, ReattemptRequest
from app.schemas.exam import (
    ExamCreate,
    ExamUpdate,
    ExamResponse,
    QuestionSelectionConfig,
    StudentPaperResponse,
    BlueprintPreviewRequest,
    BlueprintAssembleRequest,
)
from app.schemas.session import (
    ExamSessionStartResponse,
    ExamSessionStatusResponse,
    SubmitAnswerRequest,
    AnswerDetailResponse,
    ExamSubmitResponse,
    StartExamRequest,
    PrecheckStatusResponse,
    ExamSubmitRequest,
)
from app.auth.dependencies import (
    get_current_active_user,
    require_student,
    require_examiner_or_admin,
    get_exam_session_context,
)
from app.auth.jwt import create_exam_session_token
from app.services.exam_service import (
    create_exam,
    list_exams,
    get_exam,
    update_exam,
    configure_exam_questions,
    preview_blueprint_rules,
    assemble_exam_blueprint,
)
from app.services.paper_generation_service import (
    generate_or_get_student_paper,
    build_student_paper_response,
    verify_student_session_access,
)
from app.services.scheduler_service import schedule_session_auto_submission
from app.services.submission_service import submit_exam_session, build_submission_response
from app.services.reattempt_service import (
    get_unconsumed_approved_reattempt,
    serialize_reattempt_request,
)
from app.services.audit_service import record_platform_audit

router = APIRouter(prefix="/exams", tags=["Examinations Management"])


@router.post(
    "",
    response_model=ExamResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new examination",
)
def create_new_exam(
    exam_in: ExamCreate,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> ExamResponse:
    """
    Create examination configuration including subject, duration, proctoring settings,
    and question distribution rules.
    Restricted to authorized Examiners and Administrators.
    """
    exam = create_exam(db=db, exam_in=exam_in, creator_id=current_user.id)
    return ExamResponse.model_validate(exam)


@router.post(
    "/blueprint/preview",
    summary="Preview question availability and shortfalls for rule-based exam blueprint assembly",
)
def preview_exam_blueprint(
    payload: BlueprintPreviewRequest,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return preview_blueprint_rules(
        db=db,
        default_subject=payload.subject,
        rules=payload.rules,
    )


@router.post(
    "/{id}/assemble-blueprint",
    summary="Assemble matching questions from Question Bank into an exam using blueprint rules",
)
def assemble_exam_from_blueprint(
    id: int,
    payload: BlueprintAssembleRequest,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return assemble_exam_blueprint(
        db=db,
        exam_id=id,
        rules=payload.rules,
        replace_existing=payload.replace_existing,
    )


@router.get(
    "",
    response_model=List[ExamResponse],
    summary="List examinations",
)
def get_exams_list(
    subject: Optional[str] = Query(default=None, description="Filter by subject"),
    is_published: Optional[bool] = Query(default=None, description="Filter by publication status"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> List[ExamResponse]:
    """
    List examinations.
    Examiners and Admins see all exams; Students only see published exams.
    """
    effective_published = is_published
    if current_user.role == UserRole.STUDENT:
        effective_published = True

    exams = list_exams(
        db=db,
        subject=subject,
        is_published=effective_published,
        skip=skip,
        limit=limit,
    )
    return [ExamResponse.model_validate(e) for e in exams]


@router.get(
    "/{id}",
    response_model=ExamResponse,
    summary="Retrieve an examination by ID",
)
def get_single_exam(
    id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> ExamResponse:
    """Retrieve full details of an examination."""
    exam = get_exam(db=db, exam_id=id)
    return ExamResponse.model_validate(exam)


@router.put(
    "/{id}",
    response_model=ExamResponse,
    summary="Update an examination configuration",
)
def update_existing_exam(
    id: int,
    exam_in: ExamUpdate,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> ExamResponse:
    """
    Update examination configuration, durations, or proctoring settings.
    Restricted to authorized Examiners and Administrators.
    Students attempting this endpoint receive 403 Forbidden.
    """
    exam = update_exam(db=db, exam_id=id, exam_in=exam_in)
    return ExamResponse.model_validate(exam)


@router.post(
    "/{id}/questions",
    response_model=ExamResponse,
    summary="Configure question selection rules for an examination",
)
def configure_questions_for_exam(
    id: int,
    config: QuestionSelectionConfig,
    current_user: User = Depends(require_examiner_or_admin),
    db: Session = Depends(get_db),
) -> ExamResponse:
    """
    Configure question selection distribution (difficulty and type) or explicit question IDs.
    Validates question availability in the database.
    Restricted to authorized Examiners and Administrators.
    """
    exam = configure_exam_questions(db=db, exam_id=id, config=config)
    return ExamResponse.model_validate(exam)


@router.get(
    "/{id}/paper",
    response_model=StudentPaperResponse,
    summary="Retrieve or deterministically generate student question paper",
)
def get_student_paper(
    id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> StudentPaperResponse:
    """
    Retrieve or generate candidate's deterministic question paper.
    - Uses deterministic pseudo-random seed derived from (exam_id, student_id)
    - Idempotently returns the exact same paper on refresh/reconnection
    - Excludes correct options and model answers from candidate response
    """
    exam = get_exam(db=db, exam_id=id)
    session, session_questions = generate_or_get_student_paper(
        db=db, exam=exam, student_id=current_user.id
    )
    return build_student_paper_response(exam, session, session_questions)


@router.post(
    "/{id}/paper",
    response_model=StudentPaperResponse,
    summary="Generate or start student examination paper",
)
def start_or_generate_paper(
    id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> StudentPaperResponse:
    """POST alias to initialize and retrieve candidate question paper."""
    return get_student_paper(id=id, current_user=current_user, db=db)


@router.get(
    "/{id}/sessions/{session_id}/paper",
    response_model=StudentPaperResponse,
    summary="Retrieve paper for a specific session with authorization check",
)
def get_session_paper(
    id: int,
    session_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> StudentPaperResponse:
    """
    Retrieve questions for a specific exam session.
    Strictly verifies that candidates can only access their own session paper.
    """
    exam = get_exam(db=db, exam_id=id)
    session = db.scalar(select(ExamSession).where(ExamSession.id == session_id))
    if not session or session.exam_id != exam.id:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exam session with ID {session_id} not found for exam {id}"
        )

    verify_student_session_access(session, current_user)

    session_questions = list(
        db.scalars(
            select(SessionQuestion)
            .where(SessionQuestion.session_id == session.id)
            .order_by(SessionQuestion.sequence.asc())
        ).all()
    )
    return build_student_paper_response(exam, session, session_questions)


@router.get(
    "/{id}/precheck-status",
    response_model=PrecheckStatusResponse,
    summary="Check candidate readiness, consent, and existing session status before starting",
)
def get_precheck_status(
    id: int,
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
) -> PrecheckStatusResponse:
    """Return whether the candidate already has a session, consent acceptance, or approved reattempt status."""
    exam = get_exam(db=db, exam_id=id)
    sessions = list(
        db.scalars(
            select(ExamSession)
            .where(ExamSession.exam_id == id, ExamSession.student_id == current_user.id)
            .order_by(desc(ExamSession.attempt_number), desc(ExamSession.id))
        ).all()
    )
    latest_req = db.scalar(
        select(ReattemptRequest)
        .where(ReattemptRequest.exam_id == id, ReattemptRequest.student_id == current_user.id)
        .order_by(desc(ReattemptRequest.created_at), desc(ReattemptRequest.id))
    )
    approved_unconsumed = get_unconsumed_approved_reattempt(db, exam_id=id, student_id=current_user.id)

    if not sessions:
        return PrecheckStatusResponse(
            has_session=False,
            exam_id=id,
            max_attempts=exam.max_attempts,
            can_start_new_attempt=True,
            latest_reattempt_request=serialize_reattempt_request(latest_req) if latest_req else None,
        )

    session = sessions[0]
    is_ended = (
        session.submission_status == "submitted"
        or session.status in (ExamSessionStatus.COMPLETED, ExamSessionStatus.TIMED_OUT, ExamSessionStatus.TERMINATED)
    )
    can_start_new = (not is_ended) or (approved_unconsumed is not None) or (len(sessions) < exam.max_attempts)
    return PrecheckStatusResponse(
        has_session=True,
        session_id=session.id,
        exam_id=id,
        attempt_number=session.attempt_number,
        attempts_used=len(sessions),
        max_attempts=exam.max_attempts,
        can_start_new_attempt=can_start_new,
        session_status=session.status,
        submission_status=session.submission_status,
        consent_accepted=session.consent_accepted_at is not None,
        consent_accepted_at=session.consent_accepted_at,
        proctor_warning_counts=dict(session.proctor_warning_counts or {}),
        termination_reason=session.termination_reason,
        terminated_activity=session.terminated_activity,
        latest_reattempt_request=serialize_reattempt_request(latest_req) if latest_req else None,
    )


@router.post(
    "/{id}/start",
    response_model=ExamSessionStartResponse,
    status_code=status.HTTP_200_OK,
    summary="Start a timed examination session",
)
def start_examination_session(
    id: int,
    start_in: Optional[StartExamRequest] = Body(default=None),
    current_user: User = Depends(require_student),
    db: Session = Depends(get_db),
) -> ExamSessionStartResponse:
    """
    Start candidate's timed examination session:
    - Verifies exam publication status, active window (or approved reattempt custom window), and eligibility.
    - Deterministically generates or retrieves candidate's assigned randomized paper.
    - Establishes started_at and expires_at using server time.
    - Thread-safe and concurrency-safe: repeated start requests return existing active session
      WITHOUT resetting timer.
    - Supports starting a new attempt when exam.max_attempts allows or an approved ReattemptRequest exists.
    - Issues a short-lived exam session JWT and schedules APScheduler auto-submission.
    """
    exam = get_exam(db=db, exam_id=id)

    # 1. Verify publication status
    if not exam.is_published:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Examination is not published"
        )

    # 2. Check existing sessions and any approved unconsumed reattempt
    existing_sessions = list(
        db.scalars(
            select(ExamSession)
            .where(ExamSession.exam_id == exam.id, ExamSession.student_id == current_user.id)
            .order_by(desc(ExamSession.attempt_number), desc(ExamSession.id))
        ).all()
    )
    approved_reattempt = get_unconsumed_approved_reattempt(db, exam_id=exam.id, student_id=current_user.id)

    # 3. Verify availability window (UTC, honoring custom window from approved reattempt if provided)
    now = datetime.now(timezone.utc)
    start_window = (
        approved_reattempt.custom_window_start
        if (approved_reattempt and approved_reattempt.custom_window_start)
        else exam.start_time
    )
    end_window = (
        approved_reattempt.custom_window_end
        if (approved_reattempt and approved_reattempt.custom_window_end)
        else exam.end_time
    )
    if start_window.tzinfo is None:
        start_window = start_window.replace(tzinfo=timezone.utc)
    if end_window.tzinfo is None:
        end_window = end_window.replace(tzinfo=timezone.utc)

    latest_session = existing_sessions[0] if existing_sessions else None
    latest_is_ended = bool(
        latest_session
        and (
            latest_session.submission_status == "submitted"
            or latest_session.status in (ExamSessionStatus.COMPLETED, ExamSessionStatus.TIMED_OUT, ExamSessionStatus.TERMINATED)
        )
    )

    if not latest_session or (latest_is_ended and (approved_reattempt is not None or len(existing_sessions) < exam.max_attempts)):
        if now < start_window:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Examination window has not started yet"
            )
        if now > end_window:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Examination window has already closed"
            )
    elif latest_session.status == ExamSessionStatus.IN_PROGRESS:
        # Allow resuming active session within original/extended window check
        if now < start_window:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Examination window has not started yet"
            )
        sess_exp = latest_session.expires_at
        if sess_exp and sess_exp.tzinfo is None:
            sess_exp = sess_exp.replace(tzinfo=timezone.utc)
        if now > end_window and not (sess_exp and now < sess_exp):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Examination window has already closed"
            )

    # 4. Retrieve or create session safely
    session: Optional[ExamSession] = None
    session_questions: List[SessionQuestion] = []

    if latest_session is not None and not (
        latest_is_ended and (approved_reattempt is not None or len(existing_sessions) < exam.max_attempts)
    ):
        session = latest_session
        session_questions = list(
            db.scalars(
                select(SessionQuestion)
                .where(SessionQuestion.session_id == session.id)
                .order_by(SessionQuestion.sequence.asc())
            ).all()
        )
        if not session_questions:
            _, session_questions = generate_or_get_student_paper(
                db=db,
                exam=exam,
                student_id=current_user.id,
                attempt_number=session.attempt_number,
            )
            db.refresh(session)
    else:
        next_attempt = (latest_session.attempt_number + 1) if latest_session else 1
        force_fresh = bool(approved_reattempt.force_fresh_randomization) if approved_reattempt else (next_attempt > 1)
        try:
            session, session_questions = generate_or_get_student_paper(
                db=db,
                exam=exam,
                student_id=current_user.id,
                attempt_number=next_attempt,
                force_fresh=force_fresh,
                create_new_attempt=True,
            )
            session.start_time = now
            session.expires_at = min(now + timedelta(minutes=exam.duration), end_window)
            session.submission_status = "not_submitted"
            session.status = ExamSessionStatus.IN_PROGRESS
            session.proctor_warning_counts = {}
            if approved_reattempt is not None:
                approved_reattempt.consumed_session_id = session.id
                record_platform_audit(
                    db,
                    actor=current_user,
                    action="reattempt_session_started",
                    target_type="exam_session",
                    target_id=session.id,
                    details={
                        "exam_id": exam.id,
                        "reattempt_request_id": approved_reattempt.id,
                        "attempt_number": next_attempt,
                        "force_fresh_randomization": force_fresh,
                    },
                )
            db.commit()
            db.refresh(session)
            schedule_session_auto_submission(session.id, session.expires_at)
        except IntegrityError:
            db.rollback()
            session = db.scalar(
                select(ExamSession)
                .where(ExamSession.exam_id == exam.id, ExamSession.student_id == current_user.id)
                .order_by(desc(ExamSession.attempt_number), desc(ExamSession.id))
            )
            session_questions = list(
                db.scalars(
                    select(SessionQuestion)
                    .where(SessionQuestion.session_id == session.id)
                    .order_by(SessionQuestion.sequence.asc())
                ).all()
            )

    # Persist consent and precheck metadata if supplied
    if start_in:
        updated_precheck = False
        if start_in.consent_accepted and session.consent_accepted_at is None:
            session.consent_accepted_at = now
            updated_precheck = True
        if start_in.precheck_metadata is not None:
            session.precheck_metadata = start_in.precheck_metadata
            updated_precheck = True
        if updated_precheck:
            db.commit()
            db.refresh(session)

    # Ensure expires_at is set
    if not session.expires_at:
        session.expires_at = min(session.start_time + timedelta(minutes=exam.duration), end_window)
        db.commit()
        db.refresh(session)

    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    # Check if session has already expired
    if session.status == ExamSessionStatus.IN_PROGRESS and now >= expires_at:
        session = submit_exam_session(db=db, session_id=session.id, is_auto=True)
        db.refresh(session)

    remaining_seconds = 0
    if session.status == ExamSessionStatus.IN_PROGRESS:
        remaining_seconds = max(0, int((expires_at - now).total_seconds()))

    # Issue secure exam-session JWT
    session_jwt = create_exam_session_token(
        student_id=current_user.id,
        exam_id=exam.id,
        session_id=session.id,
        expires_at=expires_at
    )

    paper_response = build_student_paper_response(exam, session, session_questions)

    return ExamSessionStartResponse(
        session_id=session.id,
        exam_id=exam.id,
        student_id=current_user.id,
        attempt_number=session.attempt_number,
        started_at=session.start_time,
        expires_at=expires_at,
        server_time=now,
        remaining_seconds=remaining_seconds,
        session_status=session.status,
        submission_status=session.submission_status or "not_submitted",
        session_token=session_jwt,
        consent_accepted_at=session.consent_accepted_at,
        proctor_warning_counts=dict(session.proctor_warning_counts or {}),
        grace_adjustments_used=session.grace_adjustments_used or 0,
        proctor_notice=session.proctor_notice,
        proctor_notice_at=session.proctor_notice_at,
        termination_reason=session.termination_reason,
        terminated_activity=session.terminated_activity,
        paper=paper_response.model_dump(),
    )


@router.get(
    "/{id}/session/status",
    response_model=ExamSessionStatusResponse,
    summary="Get current session status and server-calculated timer",
)
def get_session_status(
    id: int,
    session_context: tuple[ExamSession, User] = Depends(get_exam_session_context),
    db: Session = Depends(get_db),
) -> ExamSessionStatusResponse:
    """
    Retrieve real-time examination status:
    - Calculates remaining time using server clock only (never trusts client clock).
    - Enforces expiry independently of scheduler execution.
    """
    session, student = session_context
    now = datetime.now(timezone.utc)

    expires_at = session.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    # Independent expiry enforcement
    if session.status == ExamSessionStatus.IN_PROGRESS and expires_at and now >= expires_at:
        session = submit_exam_session(db=db, session_id=session.id, is_auto=True)
        db.refresh(session)

    remaining_seconds = 0
    if session.status == ExamSessionStatus.IN_PROGRESS and expires_at:
        remaining_seconds = max(0, int((expires_at - now).total_seconds()))

    started_at = session.start_time
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)

    return ExamSessionStatusResponse(
        session_id=session.id,
        exam_id=session.exam_id,
        attempt_number=session.attempt_number,
        started_at=started_at,
        expires_at=expires_at or (started_at + timedelta(minutes=60)),
        server_time=now,
        remaining_seconds=remaining_seconds,
        session_status=session.status,
        submission_status=session.submission_status or "not_submitted",
        proctor_warning_counts=dict(session.proctor_warning_counts or {}),
        grace_adjustments_used=session.grace_adjustments_used or 0,
        proctor_notice=session.proctor_notice,
        proctor_notice_at=session.proctor_notice_at,
        termination_reason=session.termination_reason,
        terminated_activity=session.terminated_activity,
    )


@router.post(
    "/{id}/answers",
    response_model=AnswerDetailResponse,
    summary="Save or update candidate answer",
)
def submit_answer(
    id: int,
    answer_in: SubmitAnswerRequest,
    session_context: tuple[ExamSession, User] = Depends(get_exam_session_context),
    db: Session = Depends(get_db),
) -> AnswerDetailResponse:
    """
    Save or update an answer for a specific question:
    - Validates candidate ownership and paper assignment.
    - Validates option IDs against real question options without leaking correct answer.
    - Validates word-count limits on text answers.
    - Rejects answers submitted after session expiry or final submission.
    """
    session, student = session_context
    now = datetime.now(timezone.utc)

    # 1. Enforce session state and independent expiry
    if session.status != ExamSessionStatus.IN_PROGRESS or session.submission_status == "submitted":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Examination session is already submitted or closed"
        )

    expires_at = session.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at and now >= expires_at:
        submit_exam_session(db=db, session_id=session.id, is_auto=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Examination session has expired. No further answers are accepted."
        )

    # 2. Verify question belongs to student's assigned paper
    sq = db.scalar(
        select(SessionQuestion).where(
            SessionQuestion.session_id == session.id,
            SessionQuestion.question_id == answer_in.question_id,
        )
    )
    if not sq:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question does not belong to candidate's assigned examination paper"
        )

    question = sq.question

    # 3. Validate options for MCQ and Multi-select
    if question.question_type in (QuestionType.MCQ, QuestionType.MCQ_SINGLE):
        if not answer_in.selected_options or len(answer_in.selected_options) != 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Single-choice MCQ accepts exactly one selected option"
            )
        opt_id = answer_in.selected_options[0]
        valid_opt_ids = {opt.id for opt in question.options}
        if opt_id not in valid_opt_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Selected option ID {opt_id} does not belong to question"
            )

    elif question.question_type in (QuestionType.MULTI_SELECT, QuestionType.MCQ_MULTIPLE):
        if answer_in.selected_options is not None:
            valid_opt_ids = {opt.id for opt in question.options}
            for opt_id in answer_in.selected_options:
                if opt_id not in valid_opt_ids:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Selected option ID {opt_id} does not belong to question"
                    )

    # 4. Validate word count on text / short / long answers
    if answer_in.answer_text is not None and answer_in.answer_text.strip():
        word_count = len(answer_in.answer_text.strip().split())
        if question.question_type in (QuestionType.SHORT_ANSWER, QuestionType.TEXT):
            max_limit = 100
            if word_count > max_limit:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Short answer word count ({word_count}) exceeds limit of {max_limit} words"
                )
        elif question.question_type in (QuestionType.LONG_ANSWER, QuestionType.SUBJECTIVE):
            max_limit = 500
            if word_count > max_limit:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Long answer word count ({word_count}) exceeds limit of {max_limit} words"
                )

    # 5. Persist answer (upsert)
    ans = db.scalar(
        select(Answer).where(
            Answer.session_id == session.id,
            Answer.question_id == answer_in.question_id,
        )
    )
    if ans is None:
        ans = Answer(
            session_id=session.id,
            question_id=answer_in.question_id,
            selected_options=answer_in.selected_options,
            answer_text=answer_in.answer_text,
            submitted_at=utc_now(),
        )
        db.add(ans)
    else:
        if answer_in.selected_options is not None:
            ans.selected_options = answer_in.selected_options
        if answer_in.answer_text is not None:
            ans.answer_text = answer_in.answer_text
        ans.submitted_at = utc_now()

    if isinstance(answer_in.time_spent_seconds, int) and answer_in.time_spent_seconds >= 0:
        sq.time_spent_seconds = max(sq.time_spent_seconds or 0, answer_in.time_spent_seconds)

    db.commit()
    db.refresh(ans)
    return AnswerDetailResponse.model_validate(ans)


@router.get(
    "/{id}/answers",
    response_model=List[AnswerDetailResponse],
    summary="Retrieve candidate saved answers",
)
def get_student_answers(
    id: int,
    session_context: tuple[ExamSession, User] = Depends(get_exam_session_context),
    db: Session = Depends(get_db),
) -> List[AnswerDetailResponse]:
    """Retrieve all saved answers for the authenticated candidate's active session."""
    session, student = session_context
    answers = list(
        db.scalars(
            select(Answer)
            .where(Answer.session_id == session.id)
            .order_by(Answer.id.asc())
        ).all()
    )
    return [AnswerDetailResponse.model_validate(a) for a in answers]


@router.post(
    "/{id}/answers/{question_id}/image",
    response_model=AnswerDetailResponse,
    summary="Upload image answer with thumbnail generation",
)
async def upload_image_answer(
    id: int,
    question_id: int,
    file: UploadFile = File(...),
    session_context: tuple[ExamSession, User] = Depends(get_exam_session_context),
    db: Session = Depends(get_db),
) -> AnswerDetailResponse:
    """
    Upload image answer:
    - Validates image MIME type and file size (max 5MB).
    - Uses safe server-generated filenames and secure path storage.
    - Generates 200x200 thumbnail.
    - Rejects uploads after session expiry or final submission.
    """
    session, student = session_context
    now = datetime.now(timezone.utc)

    # 1. Enforce session state and expiry
    if session.status != ExamSessionStatus.IN_PROGRESS or session.submission_status == "submitted":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Examination session is already submitted or closed"
        )

    expires_at = session.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at and now >= expires_at:
        submit_exam_session(db=db, session_id=session.id, is_auto=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Examination session has expired. No further answers are accepted."
        )

    # 2. Validate question belongs to assigned paper
    sq = db.scalar(
        select(SessionQuestion).where(
            SessionQuestion.session_id == session.id,
            SessionQuestion.question_id == question_id,
        )
    )
    if not sq:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question does not belong to candidate's assigned examination paper"
        )

    # 3. Validate MIME type
    allowed_mimes = {"image/jpeg", "image/png", "image/webp"}
    content_type = file.content_type or ""
    if content_type.lower() not in allowed_mimes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid image format '{content_type}'. Allowed formats: image/jpeg, image/png, image/webp"
        )

    # 4. Read contents and validate file size (max 5MB)
    contents = await file.read()
    max_size = 5 * 1024 * 1024
    if len(contents) > max_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image file size exceeds maximum limit of 5MB"
        )
    if len(contents) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty"
        )

    # 5. Validate image data with Pillow
    try:
        img = Image.open(io.BytesIO(contents))
        img.verify()
        # Reopen after verify()
        img = Image.open(io.BytesIO(contents))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is not a valid image"
        )

    # 6. Save image and generate thumbnail in secure paths
    upload_dir = os.path.join(os.getcwd(), "uploads", "answers")
    thumb_dir = os.path.join(os.getcwd(), "uploads", "thumbnails")
    os.makedirs(upload_dir, exist_ok=True)
    os.makedirs(thumb_dir, exist_ok=True)

    img_format = (img.format or "JPEG").lower()
    ext = ".png" if img_format == "png" else (".webp" if img_format == "webp" else ".jpg")
    file_id = uuid.uuid4().hex
    filename = f"ans_s{session.id}_q{question_id}_{file_id}{ext}"
    thumb_name = f"thumb_{filename}"

    file_path = os.path.join(upload_dir, filename)
    thumb_path = os.path.join(thumb_dir, thumb_name)

    with open(file_path, "wb") as f:
        f.write(contents)

    thumb_img = img.copy()
    thumb_img.thumbnail((200, 200))
    if thumb_img.mode in ("RGBA", "P") and ext in (".jpg", ".jpeg"):
        thumb_img = thumb_img.convert("RGB")
    thumb_img.save(thumb_path)

    # 7. Persist Answer
    ans = db.scalar(
        select(Answer).where(
            Answer.session_id == session.id,
            Answer.question_id == question_id,
        )
    )
    if ans is None:
        ans = Answer(
            session_id=session.id,
            question_id=question_id,
            image_path=file_path,
            thumbnail_path=thumb_path,
            submitted_at=utc_now(),
        )
        db.add(ans)
    else:
        ans.image_path = file_path
        ans.thumbnail_path = thumb_path
        ans.submitted_at = utc_now()

    db.commit()
    db.refresh(ans)
    return AnswerDetailResponse.model_validate(ans)


@router.post(
    "/{id}/submit",
    response_model=ExamSubmitResponse,
    summary="Submit examination and trigger objective evaluation",
)
def submit_examination(
    id: int,
    submit_in: Optional[ExamSubmitRequest] = Body(default=None),
    session_context: tuple[ExamSession, User] = Depends(get_exam_session_context),
    db: Session = Depends(get_db),
) -> ExamSubmitResponse:
    """
    Finalize examination submission:
    - Reconciles any locally buffered answers and server-side timestamps.
    - Marks session as submitted (preventing further answer edits).
    - Triggers objective evaluation (MCQ & Multi-select).
    - Preserves subjective and image answers for grading pipeline.
    - Idempotent: repeated submissions return existing finalized results safely.
    """
    session, student = session_context
    submitted_session = submit_exam_session(
        db=db,
        session_id=session.id,
        is_auto=False,
        buffered_answers=submit_in.buffered_answers if submit_in else None,
        client_submitted_at=submit_in.client_submitted_at if submit_in else None,
    )
    return build_submission_response(db=db, session=submitted_session)


