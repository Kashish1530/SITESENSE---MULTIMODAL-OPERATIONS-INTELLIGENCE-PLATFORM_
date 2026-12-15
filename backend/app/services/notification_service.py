"""
Notification Service (Feature 5.5).

Dispatches notifications on key operational events:
  - ``inspection_complete``: when an inspection completes
  - ``review_needed``: when low-confidence extractions / pending detections / findings await human review
  - ``ticket_approval``: when an agent-proposed remediation ticket requires manager approval

Supports in-app persistence (``notifications`` table) for dashboard delivery
and optional outbound HTTP webhook JSON POST delivery. SMTP email is reserved
exclusively for user credential/password creation and password-reset flows.
"""

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence
import urllib.request
import uuid

from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding
from app.models.site_text_intelligence import SiteTextEntity, SiteTextReport
from app.models.system import Notification
from app.models.users_sites import Site, User

logger = logging.getLogger("app.services.notification")


class NotificationService:
    """Central notification orchestration across DB dashboard notifications and optional Webhook channels."""

    @staticmethod
    def _send_email(to_email: str, subject: str, body: str) -> bool:
        """Operational notifications use DB dashboard alerts only; SMTP is restricted to password emails."""
        return False

    @staticmethod
    def _send_webhook(payload: Dict[str, Any]) -> bool:
        settings = get_settings()
        webhook_url = (settings.NOTIFICATION_WEBHOOK_URL or "").strip()
        if not webhook_url:
            return False

        try:
            data = json.dumps(payload, default=str).encode("utf-8")
            req = urllib.request.Request(
                webhook_url,
                data=data,
                headers={"Content-Type": "application/json", "User-Agent": "SiteSense-Notifier/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=float(settings.NOTIFICATION_WEBHOOK_TIMEOUT)) as resp:
                return 200 <= int(getattr(resp, "status", 200)) < 300
        except Exception as exc:
            logger.warning("Webhook notification delivery failed (%s): %s", webhook_url, exc)
            return False

    @staticmethod
    def _resolve_recipients_by_roles(
        db: Session,
        roles: Sequence[str],
        *,
        site_id: Optional[uuid.UUID] = None,
    ) -> List[User]:
        role_set = {r.strip().lower() for r in roles if r}
        users = (
            db.query(User)
            .filter(User.password_hash.isnot(None))
            .all()
        )
        matching = [u for u in users if (u.role or "").strip().lower() in role_set]
        if not matching:
            return []

        if site_id is not None:
            site = db.query(Site).filter(Site.id == site_id).first()
            sup_norm = (
                " ".join((site.supervisor_name or "").strip().lower().split())
                if site is not None
                else ""
            )

            def _same_company(user_obj: User) -> bool:
                return (
                    site is None
                    or site.company_id is None
                    or user_obj.company_id is None
                    or user_obj.company_id == site.company_id
                )

            direct_site_matches: List[User] = []
            company_unpinned_matches: List[User] = []
            for u in matching:
                if not _same_company(u):
                    continue
                u_site_id = getattr(u, "site_id", None)
                u_name_norm = " ".join((getattr(u, "name", None) or "").strip().lower().split())
                u_sup_norm = " ".join((getattr(u, "supervision", None) or "").strip().lower().split())
                is_direct = (
                    u_site_id == site_id
                    or (site is not None and site.user_id == u.id)
                    or (sup_norm and (u_sup_norm == sup_norm or u_name_norm == sup_norm))
                )
                if is_direct:
                    direct_site_matches.append(u)
                elif u_site_id is None and (u.role or "").strip().lower() in (
                    "admin",
                    "manager",
                    "supervisor",
                ):
                    # Only include company-level privileged/unpinned users when no site-pinned match exists
                    company_unpinned_matches.append(u)

            if direct_site_matches:
                return direct_site_matches
            if company_unpinned_matches:
                return company_unpinned_matches
            return []
        return matching

    @classmethod
    def emit_notification(
        cls,
        db: Session,
        *,
        recipients: Iterable[User],
        title: str,
        message: str,
        notification_type: str,
        metadata: Optional[Dict[str, Any]] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Persist in-app notifications and dispatch optional email/webhook deliveries."""
        seen_ids = set()
        unique_recipients: List[User] = []
        for user in recipients:
            if user is not None and user.id not in seen_ids:
                seen_ids.add(user.id)
                unique_recipients.append(user)

        created_ids: List[str] = []

        for user in unique_recipients:
            notif = Notification(
                user_id=user.id,
                title=title[:200],
                message=message,
                notification_type=notification_type[:50],
                status="unread",
            )
            db.add(notif)
            db.flush()
            created_ids.append(str(notif.id))

        if commit and created_ids:
            db.commit()

        webhook_sent = False
        settings = get_settings()
        if settings.NOTIFICATION_WEBHOOK_URL:
            webhook_sent = cls._send_webhook(
                {
                    "event_type": notification_type,
                    "title": title,
                    "message": message,
                    "recipient_ids": [str(u.id) for u in unique_recipients],
                    "recipient_emails": [u.email for u in unique_recipients if u.email],
                    "metadata": metadata or {},
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            )

        return {
            "notifications_created": len(created_ids),
            "notification_ids": created_ids,
            "recipient_ids": [str(u.id) for u in unique_recipients],
            "emails_sent": 0,
            "webhooks_sent": 1 if webhook_sent else 0,
        }

    @classmethod
    def _collect_pending_review_summary(cls, db: Session, inspection_id: uuid.UUID) -> Dict[str, Any]:
        threshold = float(get_settings().EXTRACTION_REVIEW_THRESHOLD)
        media_ids = [
            row[0]
            for row in db.query(Media.id).filter(Media.inspection_id == inspection_id).all()
        ]

        low_conf_extractions = 0
        sample_fields: List[str] = []
        ocr_review_items = 0
        low_conf_detections = 0

        if media_ids:
            ext_rows = (
                db.query(Extraction)
                .filter(
                    Extraction.media_id.in_(media_ids),
                    (Extraction.confidence < threshold) | (Extraction.status == "pending_review"),
                )
                .all()
            )
            low_conf_extractions = len(ext_rows)
            sample_fields = [
                f"{e.field_name} ({round(float(e.confidence) * 100)}%)"
                for e in ext_rows[:3]
            ]

            ocr_review_items = (
                db.query(SiteTextEntity)
                .join(SiteTextReport, SiteTextEntity.report_id == SiteTextReport.report_id)
                .filter(
                    SiteTextReport.inspection_id == str(inspection_id),
                    SiteTextEntity.verification_status == "needs_review",
                )
                .count()
            )

            low_conf_detections = (
                db.query(Detection)
                .filter(Detection.media_id.in_(media_ids), Detection.confidence < 0.65)
                .count()
            )

        review_findings = (
            db.query(Finding)
            .filter(Finding.inspection_id == inspection_id, Finding.status == "review")
            .count()
        )

        total_review_items = low_conf_extractions + ocr_review_items + low_conf_detections + review_findings
        return {
            "total": total_review_items,
            "low_conf_extractions": low_conf_extractions,
            "ocr_review_items": ocr_review_items,
            "low_conf_detections": low_conf_detections,
            "review_findings": review_findings,
            "sample_fields": sample_fields,
        }

    @classmethod
    def notify_item_awaiting_review(
        cls,
        db: Session,
        *,
        inspection_id: uuid.UUID,
        site_id: Optional[uuid.UUID] = None,
        items_count: int = 1,
        low_conf_extractions: int = 0,
        detail_note: str = "",
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify reviewers (and fallback supervisors/managers) that items await review."""
        reviewers = cls._resolve_recipients_by_roles(db, ["reviewer"], site_id=site_id)
        if not reviewers:
            reviewers = cls._resolve_recipients_by_roles(
                db, ["reviewer", "supervisor", "manager", "admin"], site_id=site_id
            )

        title = "Review Queue: Item Awaiting Verification"
        ext_txt = (
            f" including {low_conf_extractions} low-confidence extraction(s)"
            if low_conf_extractions > 0
            else ""
        )
        note_txt = f" ({detail_note})" if detail_note else ""
        message = (
            f"Inspection {str(inspection_id)[:8]} completed with {items_count} item(s) awaiting human review"
            f"{ext_txt}{note_txt}. Please review in Review Queue."
        )
        return cls.emit_notification(
            db,
            recipients=reviewers,
            title=title,
            message=message,
            notification_type="review_needed",
            metadata={
                "inspection_id": str(inspection_id),
                "site_id": str(site_id) if site_id else None,
                "items_count": items_count,
                "low_conf_extractions": low_conf_extractions,
            },
            commit=commit,
        )

    @classmethod
    def notify_inspection_completed(
        cls,
        db: Session,
        inspection: Inspection,
        *,
        actor: Optional[User] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify owner/managers that an inspection finished and alert reviewers if items need review."""
        recipients: List[User] = []
        if inspection.user_id:
            owner = db.query(User).filter(User.id == inspection.user_id, User.password_hash.isnot(None)).first()
            if owner:
                recipients.append(owner)
        if actor is not None:
            recipients.append(actor)
        recipients.extend(cls._resolve_recipients_by_roles(db, ["manager", "admin"], site_id=inspection.site_id))

        pass_rate_txt = (
            f" (Pass rate: {inspection.pass_rate:.1f}%)"
            if inspection.pass_rate is not None
            else ""
        )
        comp_res = cls.emit_notification(
            db,
            recipients=recipients,
            title="Inspection Completed",
            message=f"Inspection {str(inspection.id)[:8]} completed{pass_rate_txt}.",
            notification_type="inspection_complete",
            metadata={
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "pass_rate": inspection.pass_rate,
            },
            commit=commit,
        )

        review_summary = cls._collect_pending_review_summary(db, inspection.id)
        review_res = cls.notify_if_pending_review(
            db,
            inspection,
            review_summary=review_summary,
            commit=commit,
        )

        return {
            "inspection_notifications": comp_res,
            "review_notifications": review_res,
            "review_summary": review_summary,
        }

    @classmethod
    def notify_if_pending_review(
        cls,
        db: Session,
        inspection: Inspection,
        *,
        review_summary: Optional[Dict[str, Any]] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify site-assigned reviewers via dashboard notifications when low-confidence or flagged items need review."""
        summary = review_summary or cls._collect_pending_review_summary(db, inspection.id)
        if summary["total"] <= 0:
            return {"notifications_created": 0}
        detail_parts = list(summary["sample_fields"] or [])
        if summary["ocr_review_items"]:
            detail_parts.append(f"{summary['ocr_review_items']} OCR item(s)")
        if summary["low_conf_detections"]:
            detail_parts.append(f"{summary['low_conf_detections']} detection(s)")
        return cls.notify_item_awaiting_review(
            db,
            inspection_id=inspection.id,
            site_id=inspection.site_id,
            items_count=summary["total"],
            low_conf_extractions=summary["low_conf_extractions"] + summary["ocr_review_items"],
            detail_note=", ".join(detail_parts),
            commit=commit,
        )

    @classmethod
    def notify_approval_required(
        cls,
        db: Session,
        *,
        ticket_id: uuid.UUID,
        title_summary: str,
        inspection_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify managers/admins/supervisors that an AI-proposed ticket requires human approval."""
        approvers = cls._resolve_recipients_by_roles(
            db, ["manager", "admin", "supervisor"], site_id=site_id
        )
        tck_code = f"TCK-{str(ticket_id)[:8].upper()}"
        return cls.emit_notification(
            db,
            recipients=approvers,
            title=f"Approval Required: {tck_code}",
            message=(
                f"AI Agent proposed remediation ticket '{title_summary}' ({tck_code}). "
                "Manager review and explicit approval required before activation."
            ),
            notification_type="ticket_approval",
            metadata={
                "ticket_id": str(ticket_id),
                "ticket_code": tck_code,
                "inspection_id": str(inspection_id) if inspection_id else None,
            },
            commit=commit,
        )

    @classmethod
    def notify_task_assigned(
        cls,
        db: Session,
        inspection: Inspection,
        assignee: User,
        *,
        assigner: Optional[User] = None,
        site_name: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify the assigned field inspector when an inspection task is created for them."""
        assigner_label = (
            getattr(assigner, "name", None)
            or getattr(assigner, "full_name", None)
            or getattr(assigner, "email", None)
            or "Your manager"
        )
        site_label = site_name or f"Site {str(inspection.site_id)[:8]}"
        task_label = (inspection.summary or f"Inspection {str(inspection.id)[:8]}").strip()
        due_txt = (
            f" (Due: {inspection.due_date.strftime('%d-%m-%Y')})"
            if getattr(inspection, "due_date", None)
            else ""
        )
        return cls.emit_notification(
            db,
            recipients=[assignee],
            title="New Inspection Task Assigned",
            message=f"{assigner_label} assigned you an inspection task at {site_label}: {task_label}{due_txt}.",
            notification_type="task_assigned",
            metadata={
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "assigned_to_user_id": str(assignee.id),
                "assigned_by_user_id": str(assigner.id) if assigner else None,
            },
            commit=commit,
        )

    @classmethod
    def notify_task_submitted_for_review(
        cls,
        db: Session,
        inspection: Inspection,
        *,
        actor: User,
        site_name: Optional[str] = None,
        notes: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify the task assigner (and owner fallback) that the inspector submitted work for review."""
        recipients: List[User] = []
        assigner_id = getattr(inspection, "assigned_by_user_id", None) or inspection.user_id
        if assigner_id:
            assigner_user = (
                db.query(User)
                .filter(User.id == assigner_id, User.is_active.is_(True))
                .first()
            )
            if assigner_user is not None:
                recipients.append(assigner_user)
        if not recipients:
            recipients.extend(
                cls._resolve_recipients_by_roles(db, ["manager", "admin"], site_id=inspection.site_id)
            )

        actor_label = (
            getattr(actor, "name", None)
            or getattr(actor, "full_name", None)
            or getattr(actor, "email", None)
            or "Field Inspector"
        )
        site_label = site_name or f"Site {str(inspection.site_id)[:8]}"
        task_label = (inspection.summary or f"Inspection {str(inspection.id)[:8]}").strip()
        note_txt = f" Note: {notes.strip()}" if notes and notes.strip() else ""
        return cls.emit_notification(
            db,
            recipients=recipients,
            title="Inspection Task Completed · Review Required",
            message=f"{actor_label} completed and submitted '{task_label}' ({site_label}) for your review.{note_txt}",
            notification_type="task_submitted_review",
            metadata={
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "submitted_by_user_id": str(actor.id),
            },
            commit=commit,
        )

    @classmethod
    def notify_task_review_decision(
        cls,
        db: Session,
        inspection: Inspection,
        *,
        reviewer: User,
        action: str,
        notes: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify the assigned inspector when their submitted inspection is approved or needs changes."""
        target_id = getattr(inspection, "assigned_to_user_id", None) or inspection.user_id
        if not target_id or target_id == reviewer.id:
            return {"notifications_created": 0, "notification_ids": [], "recipient_ids": [], "emails_sent": 0, "webhooks_sent": 0}
        assignee = db.query(User).filter(User.id == target_id, User.is_active.is_(True)).first()
        if assignee is None:
            return {"notifications_created": 0, "notification_ids": [], "recipient_ids": [], "emails_sent": 0, "webhooks_sent": 0}

        reviewer_label = getattr(reviewer, "name", None) or getattr(reviewer, "email", None) or "Reviewer"
        task_label = (inspection.summary or f"Inspection {str(inspection.id)[:8]}").strip()
        approved = action == "accepted"
        title = "Inspection Task Approved" if approved else "Inspection Changes Requested"
        note_txt = f" Feedback: {notes.strip()}" if notes and notes.strip() else ""
        message = (
            f"{reviewer_label} approved '{task_label}'."
            if approved
            else f"{reviewer_label} requested changes on '{task_label}'.{note_txt}"
        )
        return cls.emit_notification(
            db,
            recipients=[assignee],
            title=title,
            message=message,
            notification_type="task_assigned" if not approved else "inspection_complete",
            metadata={
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "action": action,
            },
            commit=commit,
        )

    @classmethod
    def notify_ai_item_review_decision(
        cls,
        db: Session,
        inspection: Inspection,
        *,
        reviewer: User,
        item_type: str,
        item_label: str,
        action: str,
        notes: Optional[str] = None,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """Notify the assigned inspector and assigner via dashboard notifications when a reviewer decides on a flagged AI item."""
        recipient_ids = [
            uid
            for uid in (
                getattr(inspection, "assigned_to_user_id", None),
                inspection.user_id,
                getattr(inspection, "assigned_by_user_id", None),
            )
            if uid is not None and uid != reviewer.id
        ]
        recipients: List[User] = []
        if recipient_ids:
            recipients = (
                db.query(User)
                .filter(User.id.in_(recipient_ids), User.is_active.is_(True))
                .all()
            )
        if not recipients:
            return {
                "notifications_created": 0,
                "notification_ids": [],
                "recipient_ids": [],
                "emails_sent": 0,
                "webhooks_sent": 0,
            }

        reviewer_label = getattr(reviewer, "name", None) or getattr(reviewer, "email", None) or "Site Reviewer"
        task_label = (inspection.summary or f"Inspection {str(inspection.id)[:8]}").strip()
        verb = (
            "approved"
            if action == "accepted"
            else "rejected"
            if action == "rejected"
            else "corrected"
        )
        note_txt = f" Note: {notes.strip()}" if notes and notes.strip() else ""
        title = f"Human Review {verb.title()}: {item_label}"
        message = (
            f"{reviewer_label} {verb} low-confidence {item_type} '{item_label}' on '{task_label}'.{note_txt}"
        )
        return cls.emit_notification(
            db,
            recipients=recipients,
            title=title,
            message=message,
            notification_type="review_decision",
            metadata={
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "item_type": item_type,
                "action": action,
            },
            commit=commit,
        )
