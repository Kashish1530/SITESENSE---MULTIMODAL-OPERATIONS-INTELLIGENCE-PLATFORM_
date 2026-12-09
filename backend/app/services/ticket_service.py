from datetime import datetime, timezone
from typing import List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.models.agent_review import Ticket
from app.models.knowledge_compliance import Finding
from app.models.users_sites import User
from app.schemas.tickets import TicketCreate, TicketResponse

_FAILED_FINDING_STATUSES = {"fail", "failed", "non_compliant", "non-compliant", "violation"}
_APPROVER_ROLES = {"admin", "manager", "supervisor"}


class TicketService:
    """Service encapsulating database queries for Remediation Tickets."""

    @staticmethod
    def _to_response(ticket: Ticket) -> TicketResponse:
        resp = TicketResponse.model_validate(ticket)
        if ticket.approver is not None:
            resp.approver_name = getattr(ticket.approver, "full_name", None) or getattr(ticket.approver, "email", None)
        return resp

    @classmethod
    def list_tickets(
        cls,
        db: Session,
        *,
        finding_id: Optional[uuid.UUID] = None,
        inspection_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[TicketResponse], int]:
        """List tickets with optional status and finding filters."""
        query = db.query(Ticket)
        if finding_id:
            query = query.filter(Ticket.finding_id == finding_id)
        if inspection_id:
            query = query.filter(Ticket.inspection_id == inspection_id)
        if status:
            query = query.filter(Ticket.status == status.strip().lower())

        total = query.count()
        tickets = query.order_by(Ticket.created_at.desc()).offset(offset).limit(limit).all()
        return [cls._to_response(t) for t in tickets], total

    @classmethod
    def create_ticket(
        cls, db: Session, current_user: User, payload: TicketCreate
    ) -> TicketResponse:
        """Create a new ticket from a finding (proposed by agent or raised by human)."""
        finding = db.query(Finding).filter(Finding.id == payload.finding_id).first()
        if not finding:
            raise NotFoundError(message=f"Finding '{payload.finding_id}' not found.")

        is_agent_proposal = bool(payload.proposed_by_agent)
        if is_agent_proposal:
            finding_status = str(finding.status or "").strip().lower()
            if finding_status not in _FAILED_FINDING_STATUSES:
                raise BadRequestError(
                    message=(
                        f"Cannot propose ticket from finding '{finding.id}' with status '{finding_status}'. "
                        "Tickets can only be proposed from failed/non-compliant findings."
                    )
                )

        inspection_id = payload.inspection_id or finding.inspection_id

        ticket = Ticket(
            finding_id=payload.finding_id,
            inspection_id=inspection_id,
            title=payload.title,
            description=payload.description,
            priority=payload.priority or "medium",
            status="proposed" if is_agent_proposal else "approved",
            proposed_by_agent=is_agent_proposal,
            created_by=current_user.id,
            approved_by=current_user.id if not is_agent_proposal else None,
            approved_at=datetime.now(timezone.utc) if not is_agent_proposal else None,
        )
        db.add(ticket)
        db.flush()
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            action="propose_ticket" if ticket.proposed_by_agent else "create_ticket",
            entity_type="ticket",
            entity_id=ticket.id,
            user_id=current_user.id,
            details={
                "finding_id": str(ticket.finding_id),
                "inspection_id": str(ticket.inspection_id),
                "title": ticket.title,
                "priority": ticket.priority,
                "status": ticket.status,
                "proposed_by_agent": bool(ticket.proposed_by_agent),
            },
        )
        db.commit()
        db.refresh(ticket)

        if is_agent_proposal:
            try:
                from app.models.inspections_media import Inspection
                from app.services.notification_service import NotificationService

                site_id = None
                if ticket.inspection_id:
                    insp_row = db.query(Inspection).filter(Inspection.id == ticket.inspection_id).first()
                    site_id = insp_row.site_id if insp_row else None
                NotificationService.notify_approval_required(
                    db,
                    ticket_id=ticket.id,
                    title_summary=ticket.title or "Remediation Ticket",
                    inspection_id=ticket.inspection_id,
                    site_id=site_id,
                )
            except Exception:
                pass

        return cls._to_response(ticket)

    @classmethod
    def approve_or_reject_ticket(
        cls,
        db: Session,
        ticket_id: uuid.UUID,
        approver: User,
        *,
        approved: bool,
        resolution_notes: Optional[str] = None,
    ) -> TicketResponse:
        """Human manager approval gate for AI-proposed tickets."""
        approver_role = str(approver.role or "").strip().lower()
        if approver_role not in _APPROVER_ROLES:
            raise ForbiddenError(
                message=f"Role '{approver.role}' is not permitted to approve or reject tickets."
            )

        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket:
            raise NotFoundError(message=f"Ticket '{ticket_id}' not found.")

        previous_status = str(ticket.status or "").strip().lower()
        if previous_status not in ("proposed", "pending"):
            raise ConflictError(
                message=f"Ticket '{ticket_id}' is already '{previous_status}' and cannot be modified by the approval gate."
            )

        ticket.status = "approved" if approved else "rejected"
        ticket.approved_by = approver.id
        ticket.approved_at = datetime.now(timezone.utc)
        if resolution_notes:
            ticket.resolution_notes = resolution_notes
            ticket.description = f"{ticket.description}\n[Manager Notes]: {resolution_notes}"

        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            action="approve_ticket" if approved else "reject_ticket",
            entity_type="ticket",
            entity_id=ticket.id,
            user_id=approver.id,
            details={
                "previous_status": previous_status,
                "new_status": ticket.status,
                "finding_id": str(ticket.finding_id),
                "inspection_id": str(ticket.inspection_id),
                "title": ticket.title,
                "approver_id": str(approver.id),
                "approver_name": getattr(approver, "full_name", None) or approver.email,
                "approver_role": approver_role,
                "proposed_by_agent": bool(ticket.proposed_by_agent),
                "resolution_notes": resolution_notes,
            },
        )
        db.commit()
        db.refresh(ticket)
        return cls._to_response(ticket)
