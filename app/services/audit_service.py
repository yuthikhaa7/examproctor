from typing import Any, Dict, Optional
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.session import PlatformAuditLog
from app.models.user import User


def record_platform_audit(
    db: Session,
    *,
    actor: Optional[User],
    action: str,
    target_type: str,
    target_id: Optional[int] = None,
    details: Optional[Dict[str, Any]] = None,
) -> PlatformAuditLog:
    """Append an immutable entry to platform_audit_logs."""
    role_val = None
    if actor is not None:
        role_val = actor.role.value if hasattr(actor.role, "value") else str(actor.role)
    entry = PlatformAuditLog(
        actor_id=actor.id if actor else None,
        actor_role=role_val,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details or {},
        created_at=utc_now(),
    )
    db.add(entry)
    db.flush()
    return entry
