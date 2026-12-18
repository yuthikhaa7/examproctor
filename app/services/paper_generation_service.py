import hashlib
import random
from typing import List, Tuple, Optional
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.exam import Exam
from app.models.session import ExamSession, SessionQuestion
from app.models.question import QuestionBank
from app.models.enums import DifficultyLevel, QuestionType, ExamSessionStatus, UserRole
from app.models.user import User
from app.database.config import settings
from app.schemas.question import StudentQuestionResponse, StudentOptionResponse
from app.schemas.exam import StudentPaperResponse


def derive_deterministic_seed(
    exam_id: int,
    student_id: int,
    attempt_number: int = 1,
    force_fresh: bool = False,
) -> int:
    """
    Derive a deterministic cryptographic pseudo-random seed using HMAC/SHA-256
    material combining the server-side JWT secret key, exam ID, and student ID
    (plus attempt_number when fresh randomization is requested for reattempts).
    """
    secret = settings.JWT_SECRET_KEY
    if force_fresh and attempt_number > 1:
        seed_material = f"{secret}:{exam_id}:{student_id}:attempt:{attempt_number}".encode("utf-8")
    else:
        seed_material = f"{secret}:{exam_id}:{student_id}".encode("utf-8")
    seed_hex = hashlib.sha256(seed_material).hexdigest()
    # Convert first 16 hex digits (64 bits) into an integer seed
    return int(seed_hex[:16], 16)


def generate_or_get_student_paper(
    db: Session,
    exam: Exam,
    student_id: int,
    attempt_number: Optional[int] = None,
    force_fresh: bool = False,
    create_new_attempt: bool = False,
) -> Tuple[ExamSession, List[SessionQuestion]]:
    """
    Generate or retrieve a student's question paper.
    - Deterministic per (exam_id, student_id) (or per attempt when force_fresh=True)
    - Idempotently returns existing paper across reconnections or refreshes
    - Persists selection and ordering to session_questions
    """
    session: Optional[ExamSession] = None
    if not create_new_attempt:
        stmt = select(ExamSession).where(
            ExamSession.exam_id == exam.id,
            ExamSession.student_id == student_id,
        )
        if attempt_number is not None:
            stmt = stmt.where(ExamSession.attempt_number == attempt_number)
        else:
            stmt = stmt.order_by(ExamSession.attempt_number.desc(), ExamSession.id.desc())
        session = db.scalar(stmt)

    if session is not None:
        # Check if session_questions exist
        existing_sq = (
            db.scalars(
                select(SessionQuestion)
                .where(SessionQuestion.session_id == session.id)
                .order_by(SessionQuestion.sequence.asc())
            )
            .all()
        )
        if existing_sq:
            return session, list(existing_sq)
        target_attempt = session.attempt_number
    else:
        target_attempt = attempt_number or 1
        session = ExamSession(
            exam_id=exam.id,
            student_id=student_id,
            attempt_number=target_attempt,
            status=ExamSessionStatus.IN_PROGRESS,
        )
        db.add(session)
        db.flush()

    # 2. Derive deterministic RNG for this exam and student (and attempt if fresh)
    seed_val = derive_deterministic_seed(
        exam.id,
        student_id,
        attempt_number=target_attempt,
        force_fresh=force_fresh,
    )
    rng = random.Random(seed_val)

    selected_questions: List[QuestionBank] = []
    q_dist = exam.question_distribution or {}
    diff_dist = q_dist.get("difficulty")
    type_dist = q_dist.get("type")

    if diff_dist:
        # Select questions strictly per difficulty distribution
        for diff_str in sorted(diff_dist.keys()):
            count = diff_dist[diff_str]
            if count <= 0:
                continue
            diff_level = DifficultyLevel(diff_str.lower())
            stmt = (
                select(QuestionBank)
                .where(
                    QuestionBank.subject.ilike(exam.subject.strip()),
                    QuestionBank.difficulty == diff_level,
                    QuestionBank.review_status == "approved",
                )
                .order_by(QuestionBank.id.asc())
            )
            available = list(db.scalars(stmt).unique().all())
            if len(available) < count:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Cannot generate paper: insufficient questions for difficulty '{diff_str}' "
                        f"(needed {count}, available {len(available)})"
                    ),
                )
            # Sample deterministically using student seed
            sampled = rng.sample(available, count)
            selected_questions.extend(sampled)

    elif type_dist:
        # Select questions strictly per question-type distribution
        for type_str in sorted(type_dist.keys()):
            count = type_dist[type_str]
            if count <= 0:
                continue
            q_type = QuestionType(type_str.lower())
            stmt = (
                select(QuestionBank)
                .where(
                    QuestionBank.subject.ilike(exam.subject.strip()),
                    QuestionBank.question_type == q_type,
                    QuestionBank.review_status == "approved",
                )
                .order_by(QuestionBank.id.asc())
            )
            available = list(db.scalars(stmt).unique().all())
            if len(available) < count:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Cannot generate paper: insufficient questions for type '{type_str}' "
                        f"(needed {count}, available {len(available)})"
                    ),
                )
            sampled = rng.sample(available, count)
            selected_questions.extend(sampled)

    elif exam.exam_questions:
        # Use explicitly linked exam questions as the candidate pool
        pool = [eq.question for eq in exam.exam_questions]
        if exam.total_questions > 0 and len(pool) > exam.total_questions:
            selected_questions = rng.sample(pool, exam.total_questions)
        else:
            selected_questions = list(pool)

    else:
        # Fallback to general question pool for the subject
        stmt = (
            select(QuestionBank)
            .where(
                QuestionBank.subject.ilike(exam.subject.strip()),
                QuestionBank.review_status == "approved",
            )
            .order_by(QuestionBank.id.asc())
        )
        available = list(db.scalars(stmt).unique().all())
        target_count = exam.total_questions if exam.total_questions > 0 else len(available)
        if len(available) < target_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Cannot generate paper: insufficient questions for subject '{exam.subject}' "
                    f"(needed {target_count}, available {len(available)})"
                ),
            )
        selected_questions = rng.sample(available, target_count)

    # 3. Apply randomization to question ordering if configured
    if exam.randomize_questions:
        rng.shuffle(selected_questions)

    # 4. Persist to session_questions
    created_sq: List[SessionQuestion] = []
    for seq, question in enumerate(selected_questions, start=1):
        sq = SessionQuestion(
            session_id=session.id,
            question_id=question.id,
            sequence=seq,
        )
        db.add(sq)
        created_sq.append(sq)

    db.commit()

    # Refresh items to load relationships
    for sq in created_sq:
        db.refresh(sq)
    db.refresh(session)

    return session, created_sq


def build_student_paper_response(
    exam: Exam,
    session: ExamSession,
    session_questions: List[SessionQuestion],
) -> StudentPaperResponse:
    """
    Format student-facing question paper response.
    STRICT SECURITY REQUIREMENT:
    - Never expose is_correct in options
    - Never expose model_answer in questions
    """
    student_questions: List[StudentQuestionResponse] = []

    for sq in session_questions:
        q = sq.question
        # Format options without is_correct
        student_opts = [
            StudentOptionResponse(
                id=opt.id,
                question_id=opt.question_id,
                option_text=opt.option_text,
            )
            for opt in q.options
        ]
        student_q = StudentQuestionResponse(
            id=q.id,
            subject=q.subject,
            question_text=q.question_text,
            question_type=q.question_type,
            difficulty=q.difficulty,
            marks=q.marks,
            negative_marks=q.negative_marks,
            sequence=sq.sequence,
            options=student_opts,
        )
        student_questions.append(student_q)

    return StudentPaperResponse(
        exam_id=exam.id,
        exam_title=exam.title,
        subject=exam.subject,
        duration=exam.duration,
        total_questions=len(student_questions),
        session_id=session.id,
        questions=student_questions,
    )


def verify_student_session_access(session: ExamSession, current_user: User) -> None:
    """Ensure student cannot view another student's generated examination paper."""
    if current_user.role == UserRole.STUDENT and session.student_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You are not authorized to access another candidate's examination paper"
        )

