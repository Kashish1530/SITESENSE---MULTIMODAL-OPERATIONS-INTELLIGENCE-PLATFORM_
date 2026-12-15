from datetime import datetime, timezone
from typing import List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.api.deps import _resolve_user_company_id as _deps_resolve_company_id
from app.api.deps import get_accessible_site_ids, get_user_assigned_sites, verify_site_access
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.models.agent_review import Ticket
from app.models.knowledge_compliance import Finding
from app.models.users_sites import Company, Site, User
from app.schemas.tickets import TicketCreate, TicketResponse
from sqlalchemy import and_, func, or_

_FAILED_FINDING_STATUSES = {"fail", "failed", "non_compliant", "non-compliant", "violation"}
_APPROVER_ROLES = {"admin", "manager", "supervisor", "super_admin"}


def _is_super_admin(user: Optional[User]) -> bool:
    return user is not None and (user.role or "").strip().lower() == "super_admin"


def _resolve_caller_company_id(db: Session, user: Optional[User]) -> Optional[uuid.UUID]:
    if user is None or _is_super_admin(user):
        return None
    if getattr(user, "company_id", None) is not None:
        return user.company_id
    try:
        resolved = _deps_resolve_company_id(db, user)
    except Exception:
        resolved = None
    if resolved is not None:
        return resolved
    comp_name = (getattr(user, "company_name", None) or "").strip()
    if comp_name:
        row = (
            db.query(Company.id)
            .filter(func.lower(Company.name) == comp_name.lower(), Company.is_active.is_(True))
            .first()
        )
        if row:
            return row[0]
    return None


def _allowed_site_ids(db: Session, current_user: Optional[User]) -> Optional[List[uuid.UUID]]:
    """None = unrestricted (super_admin / no caller); otherwise explicit site list."""
    if current_user is None or _is_super_admin(current_user):
        return None
    company_id = _resolve_caller_company_id(db, current_user)
    role = (current_user.role or "").strip().lower()
    if company_id is not None:
        return [r[0] for r in db.query(Site.id).filter(Site.company_id == company_id).all()]
    if role in ("admin", "manager", "supervisor"):
        # Mirror verify_site_access: NULL-company privileged callers only reach NULL-company sites.
        accessible = get_accessible_site_ids(db, current_user)
        return list(accessible) if accessible is not None else []
    return [s.id for s in get_user_assigned_sites(db, current_user)]


def _verify_ticket_site_access(db: Session, site_id: uuid.UUID, user: User) -> None:
    if _is_super_admin(user):
        return
    caller_company_id = _resolve_caller_company_id(db, user)
    if caller_company_id is not None:
        site_company_id = db.query(Site.company_id).filter(Site.id == site_id).scalar()
        if site_company_id != caller_company_id:
            raise ForbiddenError(message="Access denied: site belongs to another company.")
        return
    verify_site_access(site_id, user, db)


def _ticket_site_id(db: Session, ticket: Ticket) -> Optional[uuid.UUID]:
    if getattr(ticket, "site_id", None) is not None:
        return ticket.site_id
    if getattr(ticket, "inspection_id", None) is not None:
        from app.models.inspections_media import Inspection

        row = db.query(Inspection.site_id).filter(Inspection.id == ticket.inspection_id).first()
        if row and row[0] is not None:
            return row[0]
    if getattr(ticket, "finding_id", None) is not None:
        finding = db.query(Finding).filter(Finding.id == ticket.finding_id).first()
        if finding is not None:
            if getattr(finding, "site_id", None) is not None:
                return finding.site_id
            if getattr(finding, "inspection_id", None) is not None:
                from app.models.inspections_media import Inspection

                row = (
                    db.query(Inspection.site_id)
                    .filter(Inspection.id == finding.inspection_id)
                    .first()
                )
                if row and row[0] is not None:
                    return row[0]
    return None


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
        current_user: Optional[User] = None,
    ) -> Tuple[List[TicketResponse], int]:
        """List tickets with optional status and finding filters, scoped to caller's company."""
        query = db.query(Ticket)
        allowed_site_ids = _allowed_site_ids(db, current_user)
        if allowed_site_ids is not None:
            if not allowed_site_ids:
                query = query.filter(False)  # noqa: E712 - fail closed
            else:
                from app.models.inspections_media import Inspection

                inspection_subq = (
                    db.query(Inspection.id)
                    .filter(Inspection.site_id.in_(allowed_site_ids))
                    .subquery()
                )
                finding_subq = (
                    db.query(Finding.id).filter(Finding.site_id.in_(allowed_site_ids)).subquery()
                )
                query = query.filter(
                    or_(
                        Ticket.site_id.in_(allowed_site_ids),
                        and_(
                            Ticket.site_id.is_(None),
                            Ticket.inspection_id.in_(inspection_subq),
                        ),
                        and_(
                            Ticket.site_id.is_(None),
                            Ticket.inspection_id.is_(None),
                            Ticket.finding_id.in_(finding_subq),
                        ),
                    )
                )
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

        # Derive inspection/site from the finding; never trust payload blindly.
        from app.models.inspections_media import Inspection

        derived_inspection_id = finding.inspection_id
        derived_site_id = getattr(finding, "site_id", None)
        if derived_inspection_id is not None:
            insp_row = (
                db.query(Inspection).filter(Inspection.id == derived_inspection_id).first()
            )
            if insp_row is not None and insp_row.site_id is not None:
                derived_site_id = insp_row.site_id

        if derived_site_id is None:
            raise ForbiddenError(
                message="Access denied: cannot resolve the site for this finding."
            )
        _verify_ticket_site_access(db, derived_site_id, current_user)

        inspection_id = derived_inspection_id
        site_id = derived_site_id
        if payload.inspection_id is not None:
            supplied = (
                db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
            )
            if not supplied:
                raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")
            if supplied.site_id is not None:
                _verify_ticket_site_access(db, supplied.site_id, current_user)
            inspection_id = payload.inspection_id
            # Prefer the finding-derived site for ownership; supplied inspection
            # site is only a fallback when the finding has none (handled above).
            site_id = derived_site_id or supplied.site_id

        ticket = Ticket(
            finding_id=payload.finding_id,
            inspection_id=inspection_id,
            site_id=site_id,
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

        if not _is_super_admin(approver):
            ticket_site_id = _ticket_site_id(db, ticket)
            if ticket_site_id is None:
                raise ForbiddenError(
                    message="Access denied: cannot resolve the site for this ticket."
                )
            _verify_ticket_site_access(db, ticket_site_id, approver)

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

        db.commit()
        db.refresh(ticket)
        return cls._to_response(ticket)
