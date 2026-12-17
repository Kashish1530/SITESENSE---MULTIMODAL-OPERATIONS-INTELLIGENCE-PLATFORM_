"""Persistence and access-scoped queries for durable system audit events."""

from datetime import datetime, timezone
from typing import Any, Optional
import uuid

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session
from app.core.logging import get_logger
from app.core.exceptions import ServiceUnavailableError

from app.models.system import AuditEvent
from app.models.users_sites import Site, User

logger = get_logger("app.services.audit")


class AuditService:
    @staticmethod
    def record_event(
        db: Session,
        action: str,
        *,
        actor: Optional[User] = None,
        site_id: Optional[uuid.UUID] = None,
        company_id: Optional[uuid.UUID] = None,
        target_type: Optional[str] = None,
        target_id: Optional[Any] = None,
        details: Optional[dict[str, Any]] = None,
        commit: bool = False,
    ) -> Optional[AuditEvent]:
        # Deployments may still be running before the audit_events migration.
        # Do not let an optional audit insert turn a completed chat/upload/review
        # into a user-visible 500 while the schema is being rolled out.
        try:
            if not sa_inspect(db.get_bind()).has_table("audit_events"):
                logger.error("Audit event not persisted: audit_events table is missing; apply the pending database migration.")
                return None
        except Exception as exc:
            logger.error("Audit event not persisted because schema availability could not be checked (%s).", type(exc).__name__)
            return None
        if site_id is not None and company_id is None:
            company_id = db.query(Site.company_id).filter(Site.id == site_id).scalar()
        if company_id is None and actor is not None:
            company_id = actor.company_id
        event = AuditEvent(
            action=action[:100],
            actor_id=actor.id if actor else None,
            actor_email=(actor.email or "")[:255] if actor else None,
            site_id=site_id,
            company_id=company_id,
            target_type=target_type[:100] if target_type else None,
            target_id=str(target_id)[:128] if target_id is not None else None,
            occurred_at=datetime.now(timezone.utc),
            details=details or {},
        )
        db.add(event)
        if commit:
            db.commit()
            db.refresh(event)
        return event

    @staticmethod
    def list_events(
        db: Session,
        current_user: User,
        *,
        action: Optional[str] = None,
        site_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditEvent], int]:
        from app.api.deps import get_accessible_site_ids

        if not sa_inspect(db.get_bind()).has_table("audit_events"):
            raise ServiceUnavailableError(
                message="Audit history is unavailable until the audit_events database migration is applied."
            )
        query = db.query(AuditEvent)
        role = str(current_user.role or "").lower()
        if site_id is not None:
            from app.api.deps import verify_site_access
            verify_site_access(site_id, current_user, db)
            query = query.filter(AuditEvent.site_id == site_id)
        elif role != "super_admin":
            ids = get_accessible_site_ids(db, current_user) or []
            company_id = current_user.company_id
            if company_id is None:
                query = query.filter(AuditEvent.site_id.in_(ids) if ids else False)
            else:
                query = query.filter(
                    (AuditEvent.company_id == company_id)
                    | (AuditEvent.site_id.in_(ids) if ids else False)
                )
        if action:
            query = query.filter(AuditEvent.action == action)
        total = query.count()
        rows = query.order_by(AuditEvent.occurred_at.desc()).offset(offset).limit(limit).all()
        return rows, total
