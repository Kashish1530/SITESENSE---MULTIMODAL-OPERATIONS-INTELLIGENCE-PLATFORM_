from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session, joinedload
from app.models.system import AuditLog
from app.schemas.admin import AuditLogResponse


def _to_audit_response(log: AuditLog) -> AuditLogResponse:
    base = AuditLogResponse.model_validate(log)
    user_name: Optional[str] = None
    if getattr(log, "user", None) is not None:
        role_label = " (Super Admin)" if (log.user.role or "").lower() == "super_admin" else ""
        user_name = f"{log.user.name}{role_label}"
    elif isinstance(log.details, dict):
        user_name = log.details.get("actorName") or log.details.get("actor_name")
    base.user_name = user_name
    return base


class AuditService:
    """Centralized service for recording and querying immutable system audit logs."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        action: str,
        entity_type: str,
        entity_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        commit: bool = False,
    ) -> AuditLog:
        """Append an immutable 'who did what and when' record into audit_logs."""
        entry = AuditLog(
            user_id=user_id,
            action=action.strip().lower()[:100],
            entity_type=entity_type.strip().lower()[:100],
            entity_id=entity_id,
            details=details or {},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        db.add(entry)
        if commit:
            db.commit()
            db.refresh(entry)
        else:
            db.flush()
        return entry

    @classmethod
    def list_logs(
        cls,
        db: Session,
        *,
        user_id: Optional[uuid.UUID] = None,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[uuid.UUID] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AuditLogResponse], int]:
        """Query system audit logs with optional actor, action, entity, and time filters."""
        query = db.query(AuditLog)
        if user_id:
            query = query.filter(AuditLog.user_id == user_id)
        if action:
            query = query.filter(AuditLog.action == action.strip().lower())
        if entity_type:
            query = query.filter(AuditLog.entity_type == entity_type.strip().lower())
        if entity_id:
            query = query.filter(AuditLog.entity_id == entity_id)
        if since:
            query = query.filter(AuditLog.created_at >= since)
        if until:
            query = query.filter(AuditLog.created_at <= until)

        total = query.count()
        logs = (
            query.options(joinedload(AuditLog.user))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [_to_audit_response(log) for log in logs], total

    @classmethod
    def reconstruct_entity_history(
        cls,
        db: Session,
        *,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> List[AuditLogResponse]:
        """Return chronological audit trail entries reconstructing an entity's full lifecycle."""
        logs = (
            db.query(AuditLog)
            .options(joinedload(AuditLog.user))
            .filter(
                AuditLog.entity_type == entity_type.strip().lower(),
                AuditLog.entity_id == entity_id,
            )
            .order_by(AuditLog.created_at.asc())
            .all()
        )
        return [_to_audit_response(log) for log in logs]
