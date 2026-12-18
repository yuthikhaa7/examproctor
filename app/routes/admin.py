from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_admin
from app.database.session import get_db
from app.models.enums import ExamSessionStatus, ReattemptStatus, UserRole
from app.models.exam import Exam
from app.models.question import QuestionBank
from app.models.session import ExamSession, PlatformAuditLog, ReattemptRequest, SystemPolicy
from app.models.user import User
from app.services.audit_service import record_platform_audit

router = APIRouter(prefix="/admin", tags=["System Administration & Governance"])


class UserStatusUpdatePayload(BaseModel):
    is_active: bool
    reason: Optional[str] = Field(default=None, max_length=500)


class SystemPolicyPayload(BaseModel):
    policy_value: Dict[str, Any] = Field(default_factory=dict)


@router.get(
    "/users",
    summary="List and filter registered users by role, status, or search query (Admin only)",
)
def list_users(
    role: Optional[UserRole] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    search: Optional[str] = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    stmt = select(User).order_by(User.id.desc())
    if role is not None:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(or_(User.name.ilike(q), User.email.ilike(q)))

    users = list(db.scalars(stmt.offset(skip).limit(limit)).all())
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "is_active": bool(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.patch(
    "/users/{user_id}/status",
    summary="Activate or suspend a user account (Admin only)",
)
def toggle_user_status(
    user_id: int,
    payload: UserStatusUpdatePayload,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = db.scalar(select(User).where(User.id == user_id))
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == current_user.id and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Administrators cannot suspend their own active account",
        )

    old_status = bool(target.is_active)
    target.is_active = bool(payload.is_active)
    record_platform_audit(
        db,
        actor=current_user,
        action="user_status_updated",
        target_type="user",
        target_id=target.id,
        details={
            "email": target.email,
            "old_is_active": old_status,
            "new_is_active": target.is_active,
            "reason": payload.reason,
        },
    )
    db.commit()
    db.refresh(target)

    return {
        "id": target.id,
        "name": target.name,
        "email": target.email,
        "role": target.role.value if hasattr(target.role, "value") else str(target.role),
        "is_active": bool(target.is_active),
    }


@router.get(
    "/overview",
    summary="System-wide exam, session, user, and audit summary (Admin only)",
)
def get_admin_overview(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    role_counts = {
        "student": db.scalar(select(func.count(User.id)).where(User.role == UserRole.STUDENT)) or 0,
        "examiner": db.scalar(select(func.count(User.id)).where(User.role == UserRole.EXAMINER)) or 0,
        "admin": db.scalar(select(func.count(User.id)).where(User.role == UserRole.ADMIN)) or 0,
    }
    suspended_users = db.scalar(select(func.count(User.id)).where(User.is_active == False)) or 0

    total_exams = db.scalar(select(func.count(Exam.id))) or 0
    published_exams = db.scalar(select(func.count(Exam.id)).where(Exam.is_published == True)) or 0
    total_questions = db.scalar(select(func.count(QuestionBank.id))) or 0
    draft_questions = db.scalar(select(func.count(QuestionBank.id)).where(QuestionBank.review_status != "approved")) or 0

    total_sessions = db.scalar(select(func.count(ExamSession.id))) or 0
    active_sessions = db.scalar(select(func.count(ExamSession.id)).where(ExamSession.status == ExamSessionStatus.IN_PROGRESS)) or 0
    terminated_sessions = db.scalar(select(func.count(ExamSession.id)).where(ExamSession.status == ExamSessionStatus.TERMINATED)) or 0
    pending_reattempts = db.scalar(select(func.count(ReattemptRequest.id)).where(ReattemptRequest.status == ReattemptStatus.PENDING.value)) or 0

    audit_logs = list(
        db.scalars(
            select(PlatformAuditLog).order_by(desc(PlatformAuditLog.created_at), desc(PlatformAuditLog.id)).limit(30)
        ).all()
    )

    return {
        "users": {
            "total": sum(role_counts.values()),
            "by_role": role_counts,
            "suspended": suspended_users,
        },
        "exams": {
            "total": total_exams,
            "published": published_exams,
            "total_questions": total_questions,
            "draft_questions": draft_questions,
        },
        "sessions": {
            "total": total_sessions,
            "active_in_progress": active_sessions,
            "terminated": terminated_sessions,
            "pending_reattempts": pending_reattempts,
        },
        "recent_audit_logs": [
            {
                "id": log.id,
                "actor_id": log.actor_id,
                "actor_name": log.actor.name if log.actor else "System",
                "actor_role": log.actor_role,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "details": log.details or {},
                "created_at": log.created_at.isoformat(),
            }
            for log in audit_logs
        ],
    }


@router.get(
    "/policies",
    summary="Get global platform governance policies (Admin only)",
)
def list_system_policies(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    policies = list(db.scalars(select(SystemPolicy).order_by(SystemPolicy.policy_key.asc())).all())
    return [
        {
            "id": p.id,
            "policy_key": p.policy_key,
            "policy_value": p.policy_value,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }
        for p in policies
    ]


@router.put(
    "/policies/{policy_key}",
    summary="Update or create a global governance policy (Admin only)",
)
def upsert_system_policy(
    policy_key: str,
    payload: SystemPolicyPayload,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    clean_key = policy_key.strip().lower()
    policy = db.scalar(select(SystemPolicy).where(SystemPolicy.policy_key == clean_key))
    if policy is None:
        policy = SystemPolicy(policy_key=clean_key, policy_value=payload.policy_value, updated_by=current_user.id)
        db.add(policy)
    else:
        policy.policy_value = payload.policy_value
        policy.updated_by = current_user.id
    record_platform_audit(
        db,
        actor=current_user,
        action="system_policy_updated",
        target_type="system_policy",
        details={"policy_key": clean_key, "policy_value": payload.policy_value},
    )
    db.commit()
    db.refresh(policy)
    return {
        "id": policy.id,
        "policy_key": policy.policy_key,
        "policy_value": policy.policy_value,
        "updated_at": policy.updated_at.isoformat() if policy.updated_at else None,
    }
