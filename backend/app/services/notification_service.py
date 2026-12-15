"""
Notification Service (Feature 5.5).

Dispatches notifications on key operational events:
  - ``inspection_complete``: when an inspection completes
  - ``review_needed``: when low-confidence extractions / pending detections / findings await human review
  - ``ticket_approval``: when an agent-proposed remediation ticket requires manager approval

Supports in-app persistence (``notifications`` table), outbound email (SMTP),
and outbound HTTP webhook JSON POST delivery.
"""

from datetime import datetime, timezone
from email.message import EmailMessage
import json
import logging
import smtplib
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
    """Central notification orchestration across DB, Email (SMTP), and Webhook channels."""

    @staticmethod
    def _send_email(to_email: str, subject: str, body: str) -> bool:
        settings = get_settings()
        if not getattr(settings, "SMTP_ENABLED", True):
            return False
        if not settings.SMTP_HOST or not to_email:
            return False

        smtp_user = settings.SMTP_USER or settings.SMTP_USERNAME
        use_tls = bool(getattr(settings, "SMTP_USE_TLS", True) and getattr(settings, "SMTP_STARTTLS", True))
        from_email = settings.SMTP_FROM_EMAIL or smtp_user

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_email
        msg["To"] = to_email
        msg.set_content(body)

        try:
            with smtplib.SMTP(settings.SMTP_HOST, int(settings.SMTP_PORT), timeout=float(getattr(settings, "SMTP_TIMEOUT", 5) or 5)) as client:
                if use_tls:
                    client.starttls()
                if smtp_user and settings.SMTP_PASSWORD:
                    client.login(smtp_user, settings.SMTP_PASSWORD)
                client.send_message(msg)
            return True
        except Exception as exc:
            logger.warning("Email notification delivery failed for %s: %s", to_email, exc)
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
            scoped = [
                u
                for u in matching
                if getattr(u, "site_id", None) == site_id
                or (site is not None and site.user_id == u.id)
                or (
                    sup_norm
                    and " ".join((getattr(u, "supervision", None) or "").strip().lower().split()) == sup_norm
                    and (
                        site is None
                        or site.company_id is None
                        or u.company_id is None
                        or u.company_id == site.company_id
                    )
                )
                or (
                    (u.role or "").strip().lower() in ("admin", "manager", "supervisor", "reviewer")
                    and (
                        site is None
                        or site.company_id is None
                        or u.company_id is None
                        or u.company_id == site.company_id
                    )
                )
            ]
            if scoped:
                return scoped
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
        emails_sent = 0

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
            if cls._send_email(user.email, title, message):
                emails_sent += 1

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
            "emails_sent": emails_sent,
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
        review_res: Dict[str, Any] = {"notifications_created": 0}
        if review_summary["total"] > 0:
            detail_parts = review_summary["sample_fields"] or []
            if review_summary["ocr_review_items"]:
                detail_parts.append(f"{review_summary['ocr_review_items']} OCR item(s)")
            if review_summary["low_conf_detections"]:
                detail_parts.append(f"{review_summary['low_conf_detections']} detection(s)")
            review_res = cls.notify_item_awaiting_review(
                db,
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                items_count=review_summary["total"],
                low_conf_extractions=review_summary["low_conf_extractions"] + review_summary["ocr_review_items"],
                detail_note=", ".join(detail_parts),
                commit=commit,
            )

        return {
            "inspection_notifications": comp_res,
            "review_notifications": review_res,
            "review_summary": review_summary,
        }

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
