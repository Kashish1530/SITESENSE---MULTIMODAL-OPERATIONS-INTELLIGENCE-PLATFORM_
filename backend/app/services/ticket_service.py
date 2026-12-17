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
_APPROVER_ROLES = {"admin", "super_admin", "manager", "supervisor"}
_HUMAN_REVIEW_APPROVER_ROLES = {"admin", "super_admin", "manager", "supervisor", "field", "employee"}
HUMAN_REVIEW_TICKET_MARKER = "[HUMAN_REVIEW_TICKET]"
LOW_CONFIDENCE_DETECTION_THRESHOLD = 0.65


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
    def is_human_review_ticket(ticket: Ticket) -> bool:
        desc = str(getattr(ticket, "description", "") or "")
        title = str(getattr(ticket, "title", "") or "").lower()
        return HUMAN_REVIEW_TICKET_MARKER in desc or "human review" in title

    @classmethod
    def resolve_dispatched_recipients(
        cls,
        db: Session,
        ticket: Ticket,
        is_human_review: bool,
    ) -> Tuple[str, str, List[User]]:
        """Resolve the exact site-assigned recipient(s) a ticket is dispatched to upon approval.

        Strict site isolation:
        - Human-review tickets go ONLY to active `reviewer` users assigned to that exact `site_id`.
          (Only if no reviewer is assigned to that site yet, falls back to that exact site's manager.)
        - Standard remediation tickets go ONLY to active `manager`/`supervisor` users assigned to that site.
        - Never broadcasts to reviewers or managers from other sites or companies.
        """
        from app.models.inspections_media import Inspection
        from app.models.users_sites import Site

        resolved_site_id = ticket.site_id
        if resolved_site_id is None and ticket.inspection_id is not None:
            insp_row = db.query(Inspection).filter(Inspection.id == ticket.inspection_id).first()
            resolved_site_id = insp_row.site_id if insp_row else None
        if resolved_site_id is None and ticket.created_by is not None:
            creator_row = db.query(User).filter(User.id == ticket.created_by).first()
            resolved_site_id = getattr(creator_row, "site_id", None) if creator_row else None

        target_roles = ["reviewer"] if is_human_review else ["manager", "supervisor"]
        recipients: List[User] = []

        if resolved_site_id is not None:
            site = db.query(Site).filter(Site.id == resolved_site_id).first()
            site_company_id = getattr(site, "company_id", None) if site is not None else None

            def _same_company(u: User) -> bool:
                u_comp = getattr(u, "company_id", None)
                return site_company_id is None or u_comp is None or u_comp == site_company_id

            if is_human_review:
                # Strictly reviewers assigned to this exact site
                site_reviewers = (
                    db.query(User)
                    .filter(
                        User.role == "reviewer",
                        User.site_id == resolved_site_id,
                        User.is_active.is_(True),
                    )
                    .order_by(User.created_at.asc())
                    .all()
                )
                recipients = [u for u in site_reviewers if _same_company(u)]

                # Only if NO reviewer is assigned to this exact site, fall back to THIS site's manager
                if not recipients:
                    site_managers = (
                        db.query(User)
                        .filter(
                            User.role == "manager",
                            User.is_active.is_(True),
                        )
                        .order_by(User.created_at.asc())
                        .all()
                    )
                    recipients = [
                        u
                        for u in site_managers
                        if _same_company(u)
                        and (
                            getattr(u, "site_id", None) == resolved_site_id
                            or (site is not None and site.user_id == u.id)
                        )
                    ]
            else:
                site_mgrs = (
                    db.query(User)
                    .filter(
                        User.role.in_(["manager", "supervisor"]),
                        User.is_active.is_(True),
                    )
                    .order_by(User.created_at.asc())
                    .all()
                )
                recipients = [
                    u
                    for u in site_mgrs
                    if _same_company(u)
                    and (
                        getattr(u, "site_id", None) == resolved_site_id
                        or (site is not None and site.user_id == u.id)
                    )
                ]

        if recipients:
            role_order = {r: idx for idx, r in enumerate(["reviewer", "manager", "supervisor"])}
            sorted_recipients = sorted(
                recipients,
                key=lambda u: (
                    role_order.get(str(getattr(u, "role", "") or "").lower(), 99),
                    str(getattr(u, "full_name", "") or getattr(u, "email", "") or ""),
                ),
            )
            labels = []
            seen_ids = set()
            unique_recipients: List[User] = []
            for u in sorted_recipients:
                if u.id in seen_ids:
                    continue
                seen_ids.add(u.id)
                unique_recipients.append(u)
                u_name = getattr(u, "full_name", None) or getattr(u, "email", None) or "Assigned User"
                u_role = str(getattr(u, "role", "") or "").strip().title()
                labels.append(f"{u_name} ({u_role})" if u_role else u_name)
            summary = ", ".join(labels[:3])
            if len(labels) > 3:
                summary += f" +{len(labels) - 3} more"
            roles_str = ", ".join(
                sorted({str(getattr(u, "role", "") or "").strip().lower() for u in unique_recipients if getattr(u, "role", None)})
            )
            return summary, roles_str or ", ".join(target_roles), unique_recipients

        fallback_label = "No Reviewer Assigned for This Site" if is_human_review else "Site Safety Manager"
        return fallback_label, ", ".join(target_roles), []

    @classmethod
    def _to_response(
        cls,
        ticket: Ticket,
        *,
        routed_to_review_queue: Optional[bool] = None,
        dispatched_to: Optional[str] = None,
        dispatched_to_role: Optional[str] = None,
    ) -> TicketResponse:
        resp = TicketResponse.model_validate(ticket)
        is_hr = cls.is_human_review_ticket(ticket)
        resp.ticket_type = "human_review" if is_hr else "remediation"
        if routed_to_review_queue is not None:
            resp.routed_to_review_queue = routed_to_review_queue
        else:
            resp.routed_to_review_queue = bool(
                is_hr and str(ticket.status or "").strip().lower() == "approved"
            )
        if ticket.approver is not None:
            resp.approver_name = getattr(ticket.approver, "full_name", None) or getattr(ticket.approver, "email", None)
        if dispatched_to is not None:
            resp.dispatched_to = dispatched_to
        if dispatched_to_role is not None:
            resp.dispatched_to_role = dispatched_to_role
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
        """Human approval gate for AI-proposed tickets.

        - Standard remediation tickets require manager/admin/supervisor role.
        - Low-confidence human-review tickets may be approved/rejected by field users
          (field/employee), managers, supervisors, or admins. Approving a human-review
          ticket routes the linked low-confidence detection(s) to the Reviewer Queue.
        """
        approver_role = str(approver.role or "").strip().lower()

        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
        if not ticket:
            if approver_role not in _HUMAN_REVIEW_APPROVER_ROLES:
                raise ForbiddenError(
                    message=f"Role '{approver.role}' is not permitted to approve or reject tickets."
                )
            raise NotFoundError(message=f"Ticket '{ticket_id}' not found.")

        if not _is_super_admin(approver):
            ticket_site_id = _ticket_site_id(db, ticket)
            if ticket_site_id is None:
                raise ForbiddenError(
                    message="Access denied: cannot resolve the site for this ticket."
                )
            _verify_ticket_site_access(db, ticket_site_id, approver)

        is_human_review = cls.is_human_review_ticket(ticket)
        allowed_roles = _HUMAN_REVIEW_APPROVER_ROLES if is_human_review else _APPROVER_ROLES
        if approver_role not in allowed_roles:
            raise ForbiddenError(
                message=f"Role '{approver.role}' is not permitted to approve or reject tickets."
            )

        previous_status = str(ticket.status or "").strip().lower()
        if previous_status not in ("proposed", "pending"):
            raise ConflictError(
                message=f"Ticket '{ticket_id}' is already '{previous_status}' and cannot be modified by the approval gate."
            )

        now_utc = datetime.now(timezone.utc)
        ticket.status = "approved" if approved else "rejected"
        ticket.approved_by = approver.id
        ticket.approved_at = now_utc
        if resolution_notes:
            ticket.resolution_notes = resolution_notes
            ticket.description = f"{ticket.description}\n[Review Gate Notes]: {resolution_notes}"

        linked_detection_ids: List[str] = []
        routed_to_review_queue = False
        if is_human_review:
            from app.models.computer_vision import Detection
            from app.models.inspections_media import Media

            finding = (
                db.query(Finding).filter(Finding.id == ticket.finding_id).first()
                if ticket.finding_id
                else None
            )
            evidence_id_set = {str(eid) for eid in (finding.evidence_ids or [])} if finding else set()

            candidate_dets: List[Detection] = []
            seen_det_ids = set()

            if ticket.inspection_id is not None:
                media_ids = [
                    row[0]
                    for row in db.query(Media.id)
                    .filter(Media.inspection_id == ticket.inspection_id)
                    .all()
                ]
                if media_ids:
                    for det in (
                        db.query(Detection)
                        .filter(
                            Detection.media_id.in_(media_ids),
                            Detection.confidence < LOW_CONFIDENCE_DETECTION_THRESHOLD,
                        )
                        .all()
                    ):
                        if det.id not in seen_det_ids:
                            seen_det_ids.add(det.id)
                            candidate_dets.append(det)

            if evidence_id_set:
                ev_uuids = []
                for raw_id in evidence_id_set:
                    try:
                        ev_uuids.append(uuid.UUID(raw_id))
                    except (ValueError, TypeError):
                        continue
                if ev_uuids:
                    for det in db.query(Detection).filter(Detection.id.in_(ev_uuids)).all():
                        if det.id not in seen_det_ids:
                            seen_det_ids.add(det.id)
                            candidate_dets.append(det)

            ticket_id_str = str(ticket.id)
            linked_dets: List[Detection] = []
            for det in candidate_dets:
                meta = dict(det.metadata_json or {}) if isinstance(det.metadata_json, dict) else {}
                det_ticket_id = str(meta.get("chat_ticket_id") or "")
                gate_val = str(meta.get("chat_review_gate") or "").lower()
                if (
                    det_ticket_id == ticket_id_str
                    or str(det.id) in evidence_id_set
                    or gate_val == "pending_approval"
                ):
                    linked_dets.append(det)

            for det in linked_dets:
                meta = dict(det.metadata_json or {}) if isinstance(det.metadata_json, dict) else {}
                meta["chat_ticket_id"] = ticket_id_str
                if approved:
                    meta["chat_review_gate"] = "approved"
                    meta["approved_for_review_by"] = str(approver.id)
                    meta["approved_for_review_by_name"] = getattr(approver, "full_name", None) or approver.email
                    meta["approved_for_review_at"] = now_utc.isoformat()
                else:
                    meta["chat_review_gate"] = "rejected"
                    meta["rejected_by"] = str(approver.id)
                    meta["rejected_at"] = now_utc.isoformat()
                det.metadata_json = meta
                linked_detection_ids.append(str(det.id))

            if finding is not None and str(finding.status or "").strip().lower() == "review_proposed":
                if approved:
                    # If linked low-confidence detections exist, they surface directly in Review Queue;
                    # otherwise route the finding itself so the reviewer still receives the item.
                    finding.status = "escalated" if linked_dets else "review"
                else:
                    finding.status = "dismissed"

            routed_to_review_queue = bool(approved)

        dispatched_to: Optional[str] = None
        dispatched_to_role: Optional[str] = None
        dispatched_recipients: List[User] = []
        if ticket.site_id is None and ticket.inspection_id is not None:
            from app.models.inspections_media import Inspection

            insp_row = db.query(Inspection).filter(Inspection.id == ticket.inspection_id).first()
            if insp_row is not None and insp_row.site_id is not None:
                ticket.site_id = insp_row.site_id
        if ticket.site_id is None and ticket.created_by is not None:
            creator_row = db.query(User).filter(User.id == ticket.created_by).first()
            if creator_row is not None and getattr(creator_row, "site_id", None) is not None:
                ticket.site_id = creator_row.site_id
        if approved:
            dispatched_to, dispatched_to_role, dispatched_recipients = cls.resolve_dispatched_recipients(
                db, ticket, is_human_review
            )
            if dispatched_recipients and ticket.assigned_to is None:
                ticket.assigned_to = dispatched_recipients[0].id

        from app.services.audit_service import AuditService
        AuditService.record_event(
            db,
            "ticket_approved" if approved else "ticket_rejected",
            actor=approver,
            site_id=ticket.site_id,
            target_type="ticket",
            target_id=ticket.id,
            details={"status": ticket.status, "inspection_id": str(ticket.inspection_id) if ticket.inspection_id else None},
        )
        db.commit()
        db.refresh(ticket)

        if is_human_review and approved:
            try:
                from app.services.notification_service import NotificationService

                if dispatched_recipients:
                    tck_code = f"TCK-{str(ticket.id)[:8].upper()}"
                    approver_label = getattr(approver, "full_name", None) or approver.email
                    NotificationService.emit_notification(
                        db,
                        recipients=dispatched_recipients,
                        title=f"Human Review Required: {tck_code}",
                        message=(
                            f"{approver_label} approved low-confidence detection ticket {tck_code} "
                            f"for human review verification in the Review Queue."
                        ),
                        notification_type="review_needed",
                        metadata={
                            "ticket_id": str(ticket.id),
                            "ticket_code": tck_code,
                            "inspection_id": str(ticket.inspection_id) if ticket.inspection_id else None,
                            "linked_detection_ids": linked_detection_ids,
                            "dispatched_to": dispatched_to,
                        },
                        commit=True,
                    )
            except Exception:
                pass

        return cls._to_response(
            ticket,
            routed_to_review_queue=routed_to_review_queue,
            dispatched_to=dispatched_to,
            dispatched_to_role=dispatched_to_role,
        )
