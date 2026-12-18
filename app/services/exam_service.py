from typing import List, Optional, Dict, Any
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import select, func

from app.models.exam import Exam, ExamQuestion
from app.models.question import QuestionBank
from app.models.enums import DifficultyLevel, QuestionType
from app.schemas.exam import ExamCreate, ExamUpdate, QuestionSelectionConfig, BlueprintRule
from app.services.question_service import count_available_questions


DEFAULT_PROCTORING_SETTINGS = {
    "gaze_sensitivity": 0.5,
    "tab_switch_warning_threshold": 3,
    "webcam_required": True,
}


def validate_question_availability(
    db: Session,
    subject: str,
    total_questions: int,
    difficulty_distribution: Optional[Dict[str, int]] = None,
    type_distribution: Optional[Dict[str, int]] = None,
) -> None:
    """
    Ensure sufficient eligible questions exist in QuestionBank for the exam subject
    and requested distributions.
    """
    # 1. Check difficulty distribution availability
    if difficulty_distribution:
        for diff_str, requested_count in difficulty_distribution.items():
            if requested_count <= 0:
                continue
            try:
                diff_level = DifficultyLevel(diff_str.lower())
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid difficulty level: '{diff_str}'"
                )
            available = count_available_questions(db, subject=subject, difficulty=diff_level)
            if available < requested_count:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient questions available for difficulty '{diff_str}': "
                        f"requested {requested_count}, but only {available} available in subject '{subject}'"
                    )
                )

    # 2. Check question type distribution availability
    if type_distribution:
        for type_str, requested_count in type_distribution.items():
            if requested_count <= 0:
                continue
            try:
                q_type = QuestionType(type_str.lower())
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid question type: '{type_str}'"
                )
            available = count_available_questions(db, subject=subject, question_type=q_type)
            if available < requested_count:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient questions available for question type '{type_str}': "
                        f"requested {requested_count}, but only {available} available in subject '{subject}'"
                    )
                )

    # 3. Check overall question count for the subject
    if total_questions > 0:
        total_available = count_available_questions(db, subject=subject)
        if total_available < total_questions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Insufficient total questions available for subject '{subject}': "
                    f"requested {total_questions}, but only {total_available} available in question bank"
                )
            )


def create_exam(db: Session, exam_in: ExamCreate, creator_id: int) -> Exam:
    """Create a new examination after validating timings and question pool availability."""
    diff_dist = None
    type_dist = None
    if exam_in.question_distribution:
        diff_dist = exam_in.question_distribution.get("difficulty")
        type_dist = exam_in.question_distribution.get("type")

    # Validate availability of eligible questions if total_questions > 0 or distribution provided
    if exam_in.total_questions > 0 or diff_dist or type_dist:
        validate_question_availability(
            db,
            subject=exam_in.subject,
            total_questions=exam_in.total_questions,
            difficulty_distribution=diff_dist,
            type_distribution=type_dist,
        )

    # Merge proctoring settings with defaults
    proctoring = dict(DEFAULT_PROCTORING_SETTINGS)
    if exam_in.proctoring_settings:
        proctoring.update(exam_in.proctoring_settings)

    blueprint_data = (
        [r.model_dump() for r in exam_in.blueprint_rules]
        if exam_in.blueprint_rules is not None
        else None
    )
    if blueprint_data:
        preview = preview_blueprint_rules(db, default_subject=exam_in.subject, rules=exam_in.blueprint_rules or [])
        if not preview["valid"]:
            shortfalls = [
                f"{r['label']}: requested {r['requested']}, available {r['available']}"
                for r in preview["rules"]
                if not r["ok"]
            ]
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Insufficient questions for exam blueprint: " + "; ".join(shortfalls),
            )

    exam = Exam(
        created_by=creator_id,
        title=exam_in.title.strip(),
        subject=exam_in.subject.strip(),
        duration=exam_in.duration,
        total_questions=exam_in.total_questions,
        start_time=exam_in.start_time,
        end_time=exam_in.end_time,
        randomize_questions=exam_in.randomize_questions,
        enable_negative_marking=exam_in.enable_negative_marking,
        enable_partial_marking=exam_in.enable_partial_marking,
        max_attempts=exam_in.max_attempts,
        reattempt_scoring_policy=exam_in.reattempt_scoring_policy,
        blueprint_rules=blueprint_data,
        proctoring_settings=proctoring,
        question_distribution=exam_in.question_distribution or {},
        is_published=exam_in.is_published,
        results_published=exam_in.results_published,
    )
    db.add(exam)
    db.commit()
    db.refresh(exam)

    if exam_in.blueprint_rules:
        assemble_exam_blueprint(db=db, exam_id=exam.id, rules=exam_in.blueprint_rules, replace_existing=True)
        db.refresh(exam)

    return exam


def list_exams(
    db: Session,
    subject: Optional[str] = None,
    is_published: Optional[bool] = None,
    skip: int = 0,
    limit: int = 50,
) -> List[Exam]:
    """List exams with optional subject and publication status filtering."""
    stmt = select(Exam)
    if subject:
        stmt = stmt.where(Exam.subject.ilike(f"%{subject.strip()}%"))
    if is_published is not None:
        stmt = stmt.where(Exam.is_published == is_published)
    stmt = stmt.offset(skip).limit(limit)
    return list(db.scalars(stmt).unique().all())


def get_exam(db: Session, exam_id: int) -> Exam:
    """Retrieve an exam by ID or raise 404."""
    stmt = select(Exam).where(Exam.id == exam_id)
    exam = db.scalar(stmt)
    if not exam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Exam with ID {exam_id} not found"
        )
    return exam


def update_exam(db: Session, exam_id: int, exam_in: ExamUpdate) -> Exam:
    """Update exam configuration and validate questions if updated."""
    exam = get_exam(db, exam_id)
    update_data = exam_in.model_dump(exclude_unset=True)

    subject = update_data.get("subject", exam.subject)
    total_q = update_data.get("total_questions", exam.total_questions)
    q_dist = update_data.get("question_distribution", exam.question_distribution) or {}

    diff_dist = q_dist.get("difficulty")
    type_dist = q_dist.get("type")

    # If distribution or total questions or subject changed, revalidate availability
    if "question_distribution" in update_data or "total_questions" in update_data or "subject" in update_data:
        if total_q > 0 or diff_dist or type_dist:
            validate_question_availability(
                db,
                subject=subject,
                total_questions=total_q,
                difficulty_distribution=diff_dist,
                type_distribution=type_dist,
            )

    # Handle proctoring settings merging
    if "proctoring_settings" in update_data and update_data["proctoring_settings"]:
        current_proc = dict(exam.proctoring_settings or DEFAULT_PROCTORING_SETTINGS)
        current_proc.update(update_data["proctoring_settings"])
        exam.proctoring_settings = current_proc
        del update_data["proctoring_settings"]

    # Handle blueprint_rules serialization if passed
    if "blueprint_rules" in update_data and update_data["blueprint_rules"] is not None:
        update_data["blueprint_rules"] = [
            r.model_dump() if hasattr(r, "model_dump") else r
            for r in update_data["blueprint_rules"]
        ]

    for field, val in update_data.items():
        if val is not None:
            setattr(exam, field, val)

    db.commit()
    db.refresh(exam)
    return exam


def configure_exam_questions(
    db: Session,
    exam_id: int,
    config: QuestionSelectionConfig
) -> Exam:
    """Configure question selection distributions and/or explicit question links for an exam."""
    exam = get_exam(db, exam_id)

    total_q = config.total_questions
    if total_q is None:
        if config.difficulty_distribution:
            total_q = sum(config.difficulty_distribution.values())
        elif config.type_distribution:
            total_q = sum(config.type_distribution.values())
        elif config.question_ids:
            total_q = len(config.question_ids)
        else:
            total_q = exam.total_questions

    # Validate availability in question bank
    validate_question_availability(
        db,
        subject=exam.subject,
        total_questions=total_q,
        difficulty_distribution=config.difficulty_distribution,
        type_distribution=config.type_distribution,
    )

    # Store question distribution
    dist_data = dict(exam.question_distribution or {})
    if config.difficulty_distribution is not None:
        dist_data["difficulty"] = config.difficulty_distribution
    if config.type_distribution is not None:
        dist_data["type"] = config.type_distribution

    exam.question_distribution = dist_data
    exam.total_questions = total_q

    # If explicit question_ids are provided, link them to ExamQuestion
    if config.question_ids is not None:
        # Validate all questions exist and belong to the exam's subject
        for qid in config.question_ids:
            q = db.scalar(select(QuestionBank).where(QuestionBank.id == qid))
            if not q:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Question ID {qid} does not exist in QuestionBank"
                )
            if q.subject.strip().lower() != exam.subject.strip().lower():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Question ID {qid} subject '{q.subject}' does not match exam subject '{exam.subject}'"
                )

        # Clear existing exam_questions and repopulate
        exam.exam_questions.clear()
        db.flush()

        for idx, qid in enumerate(config.question_ids, start=1):
            eq = ExamQuestion(exam_id=exam.id, question_id=qid, sequence=idx)
            db.add(eq)

    db.commit()
    db.refresh(exam)
    return exam


def preview_blueprint_rules(
    db: Session,
    default_subject: str,
    rules: List[BlueprintRule],
) -> Dict[str, Any]:
    """Validate and preview matching QuestionBank items for a list of blueprint rules."""
    used_ids: set[int] = set()
    rule_results: List[Dict[str, Any]] = []
    selected_all: List[int] = []
    warnings: List[str] = []

    for idx, rule in enumerate(rules, start=1):
        target_subj = (rule.subject or default_subject).strip()
        stmt = select(QuestionBank).where(QuestionBank.subject.ilike(target_subj))
        if rule.approved_only:
            stmt = stmt.where(QuestionBank.review_status == "approved")
        if rule.question_type:
            try:
                qt = QuestionType(rule.question_type.strip().lower())
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid question_type '{rule.question_type}' in blueprint rule #{idx}",
                )
            stmt = stmt.where(QuestionBank.question_type == qt)
        if rule.difficulty:
            try:
                dl = DifficultyLevel(rule.difficulty.strip().lower())
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid difficulty '{rule.difficulty}' in blueprint rule #{idx}",
                )
            stmt = stmt.where(QuestionBank.difficulty == dl)

        candidates = list(db.scalars(stmt.order_by(QuestionBank.id.asc())).unique().all())
        unused_candidates = [q for q in candidates if q.id not in used_ids]
        available_count = len(unused_candidates)
        chosen = unused_candidates[: rule.count]
        for q in chosen:
            used_ids.add(q.id)
            selected_all.append(q.id)

        shortfall = max(0, rule.count - available_count)
        label_parts = [target_subj]
        if rule.question_type:
            label_parts.append(rule.question_type)
        if rule.difficulty:
            label_parts.append(rule.difficulty)
        label = " / ".join(label_parts)
        if shortfall > 0:
            warnings.append(
                f"Rule #{idx} ({label}): requested {rule.count}, only {available_count} unique matching question(s) available (shortfall: {shortfall})."
            )

        rule_results.append(
            {
                "rule_index": idx,
                "label": label,
                "subject": target_subj,
                "question_type": rule.question_type,
                "difficulty": rule.difficulty,
                "approved_only": rule.approved_only,
                "requested": rule.count,
                "available": available_count,
                "shortfall": shortfall,
                "ok": shortfall == 0,
                "matched_question_ids": [q.id for q in chosen],
            }
        )

    total_requested = sum(r.count for r in rules)
    return {
        "valid": all(r["ok"] for r in rule_results),
        "total_requested": total_requested,
        "total_available": len(selected_all),
        "selected_question_ids": selected_all,
        "rules": rule_results,
        "warnings": warnings,
    }


def assemble_exam_blueprint(
    db: Session,
    exam_id: int,
    rules: List[BlueprintRule],
    replace_existing: bool = True,
) -> Dict[str, Any]:
    """Assemble matching questions from QuestionBank into ExamQuestion using blueprint rules."""
    exam = get_exam(db, exam_id)
    preview = preview_blueprint_rules(db=db, default_subject=exam.subject, rules=rules)
    if not preview["valid"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot assemble exam blueprint due to insufficient questions: " + "; ".join(preview["warnings"]),
        )

    selected_ids: List[int] = preview["selected_question_ids"]
    if replace_existing:
        exam.exam_questions.clear()
        db.flush()
        existing_ids: set[int] = set()
        next_seq = 1
    else:
        existing_ids = {eq.question_id for eq in exam.exam_questions}
        next_seq = max((eq.sequence for eq in exam.exam_questions), default=0) + 1

    added_ids: List[int] = []
    for qid in selected_ids:
        if qid in existing_ids:
            continue
        db.add(ExamQuestion(exam_id=exam.id, question_id=qid, sequence=next_seq))
        next_seq += 1
        added_ids.append(qid)

    exam.blueprint_rules = [r.model_dump() for r in rules]
    exam.total_questions = len(existing_ids) + len(added_ids) if not replace_existing else len(added_ids)
    db.commit()
    db.refresh(exam)

    return {
        "exam_id": exam.id,
        "total_questions": exam.total_questions,
        "assembled_question_ids": [eq.question_id for eq in exam.exam_questions],
        "preview": preview,
    }

