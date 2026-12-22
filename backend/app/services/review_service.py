from datetime import datetime, timezone
import os
from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session, joinedload
from app.api.deps import get_accessible_site_ids
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.models.agent_review import Review, Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding
from app.models.site_text_intelligence import SiteTextEntity, SiteTextReport
from app.models.users_sites import Site, User
from app.schemas.reviews import ReviewCreate, ReviewQueueItem, ReviewResponse

VALID_REVIEW_ACTIONS = {"accepted", "corrected", "rejected"}
VALID_REVIEW_ITEM_TYPES = {"extraction", "detection", "finding", "inspection"}


class ReviewService:
    """Service managing human-in-the-loop review queue for detections, extractions, and findings."""

    @staticmethod
    def _lookup_site_name(
        db: Session, site_id: Optional[uuid.UUID], site_cache: Dict[uuid.UUID, str]
    ) -> Optional[str]:
        if not site_id:
            return None
        if site_id not in site_cache:
            site = db.query(Site).filter(Site.id == site_id).first()
            site_cache[site_id] = site.name if site else ""
        return site_cache[site_id] or None

    @classmethod
    def _build_media_context(
        cls,
        db: Session,
        media: Optional[Media],
        site_cache: Dict[uuid.UUID, str],
        fallback_inspection: Optional[Inspection] = None,
    ) -> Dict[str, Any]:
        insp = media.inspection if (media and media.inspection) else fallback_inspection
        site_id = (
            (media.site_id if media else None)
            or (insp.site_id if insp else None)
        )
        site_name = cls._lookup_site_name(db, site_id, site_cache)
        if not media:
            return {
                "inspection_id": insp.id if insp else None,
                "site_id": site_id,
                "site_name": site_name,
            }

        filename = (
            media.filename
            or os.path.basename((media.path or "").replace("\\", "/"))
            or f"media-{str(media.id)[:8]}"
        )
        annotated_url = (
            f"/api/v1/media/{media.id}/annotated" if media.annotated_path else None
        )
        return {
            "inspection_id": media.inspection_id,
            "site_id": site_id,
            "site_name": site_name,
            "media_id": media.id,
            "media_filename": filename,
            "media_type": media.type,
            "media_url": f"/api/v1/media/{media.id}/download",
            "annotated_media_url": annotated_url,
        }

    @staticmethod
    def _resolve_media_for_finding(db: Session, finding: Finding) -> Optional[Media]:
        if finding.media_id:
            media = db.query(Media).filter(Media.id == finding.media_id).first()
            if media:
                return media

        for raw_ref in finding.evidence_ids or []:
            try:
                ref_uuid = uuid.UUID(str(raw_ref))
            except (ValueError, TypeError):
                continue
            media = db.query(Media).filter(Media.id == ref_uuid).first()
            if media:
                return media
            det = db.query(Detection).filter(Detection.id == ref_uuid).first()
            if det and det.media:
                return det.media

        return (
            db.query(Media)
            .filter(Media.inspection_id == finding.inspection_id)
            .order_by(Media.created_at.asc())
            .first()
        )

    @staticmethod
    def _serialize_review(
        review: Review, reviewer: Optional[User] = None
    ) -> ReviewResponse:
        res = ReviewResponse.model_validate(review)
        user_obj = reviewer or getattr(review, "reviewer", None)
        if user_obj is not None:
            res.reviewer_name = user_obj.full_name
            res.reviewer_email = user_obj.email
            res.reviewer_role = user_obj.role
        return res

    @classmethod
    def _permitted_site_ids(
        cls, db: Session, current_user: Optional[User]
    ) -> Optional[set]:
        """Site IDs the caller may see in review data.

        `None` means unrestricted: super admins, anonymous internal callers
        (legacy), and admin/manager/supervisor users with no company linkage
        (pre-provisioning accounts). Company-linked privileged users are
        scoped to their company's sites; everyone else to their memberships.
        """
        if current_user is None:
            return None
        site_ids = get_accessible_site_ids(db, current_user)
        return set(site_ids) if site_ids is not None else None

    @classmethod
    def get_queue(
        cls,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        site_id: Optional[uuid.UUID] = None,
        item_type: Optional[str] = None,
        current_user: Optional[User] = None,
    ) -> Tuple[List[ReviewQueueItem], int]:
        """Fetch all items awaiting human review across extractions, detections, and findings."""
        normalized_type = item_type.strip().lower() if item_type else None
        if normalized_type and normalized_type not in VALID_REVIEW_ITEM_TYPES:
            raise BadRequestError(
                message=f"Unsupported item_type '{item_type}'. Expected one of: extraction, detection, finding."
            )

        permitted_site_ids = cls._permitted_site_ids(db, current_user)
        caller_role = (
            str(getattr(current_user, "role", "") or "").strip().lower()
            if current_user is not None
            else ""
        )
        can_access_chat_human_review = (
            current_user is None or caller_role in {"reviewer", "manager"}
        )

        items: List[ReviewQueueItem] = []
        site_cache: Dict[uuid.UUID, str] = {
            s_id: (s_name or "")
            for s_id, s_name in db.query(Site.id, Site.name).all()
        }

        # 1. Low-confidence / pending-review document extractions
        if normalized_type in (None, "extraction"):
            extractions = (
                db.query(Extraction)
                .options(joinedload(Extraction.media).joinedload(Media.inspection))
                .filter(Extraction.status == "pending_review")
                .order_by(Extraction.confidence.asc(), Extraction.created_at.desc())
                .all()
            )
            for ext in extractions:
                media_ctx = cls._build_media_context(db, ext.media, site_cache)
                if site_id and media_ctx.get("site_id") != site_id:
                    continue
                if permitted_site_ids is not None and media_ctx.get("site_id") not in permitted_site_ids:
                    continue
                items.append(
                    ReviewQueueItem(
                        id=ext.id,
                        item_type="extraction",
                        inspection_id=media_ctx.get("inspection_id"),
                        site_id=media_ctx.get("site_id"),
                        site_name=media_ctx.get("site_name"),
                        media_id=media_ctx.get("media_id"),
                        media_filename=media_ctx.get("media_filename"),
                        media_type=media_ctx.get("media_type"),
                        media_url=media_ctx.get("media_url"),
                        annotated_media_url=media_ctx.get("annotated_media_url"),
                        field_label=ext.field_name,
                        proposed_value=ext.value,
                        title=f"Document Extraction: {ext.field_name}",
                        description=f"Field '{ext.field_name}' extracted with value '{ext.value}'",
                        confidence_score=ext.confidence,
                        original_payload={
                            "field_name": ext.field_name,
                            "value": ext.value,
                            "media_id": str(ext.media_id),
                        },
                        flagged_reason="OCR / Key-Value extraction awaiting field verification",
                        created_at=ext.created_at,
                    )
                )

            # 1b. Low-confidence / flagged OCR entities (ocr_entities.verification_status == 'needs_review')
            if permitted_site_ids is not None and not permitted_site_ids:
                ocr_rows = []
            else:
                reviewed_ocr_ids = {
                    row[0]
                    for row in db.query(Review.item_id)
                    .filter(Review.item_type == "extraction")
                    .all()
                }
                ocr_query = (
                    db.query(SiteTextEntity, SiteTextReport)
                    .join(SiteTextReport, SiteTextEntity.report_id == SiteTextReport.report_id)
                    .filter(SiteTextEntity.verification_status == "needs_review")
                )
                if reviewed_ocr_ids:
                    ocr_query = ocr_query.filter(SiteTextEntity.entity_id.notin_(reviewed_ocr_ids))
                if site_id is not None:
                    ocr_query = ocr_query.filter(SiteTextReport.site_id == str(site_id))
                elif permitted_site_ids is not None:
                    ocr_query = ocr_query.filter(
                        SiteTextReport.site_id.in_([str(s) for s in permitted_site_ids])
                    )
                ocr_rows = (
                    ocr_query.order_by(SiteTextReport.timestamp.desc(), SiteTextEntity.confidence.asc())
                    .limit(max(200, offset + limit))
                    .all()
                )

            ocr_insp_uuids: List[uuid.UUID] = []
            for _ent, rep in ocr_rows:
                if rep.inspection_id:
                    try:
                        ocr_insp_uuids.append(uuid.UUID(str(rep.inspection_id)))
                    except (ValueError, TypeError):
                        pass
            unique_ocr_insp_uuids = list(dict.fromkeys(ocr_insp_uuids))
            insp_by_id: Dict[uuid.UUID, Inspection] = {}
            media_by_insp_and_name: Dict[Tuple[uuid.UUID, str], Media] = {}
            first_media_by_insp: Dict[uuid.UUID, Media] = {}
            if unique_ocr_insp_uuids:
                for insp_obj in db.query(Inspection).filter(Inspection.id.in_(unique_ocr_insp_uuids)).all():
                    insp_by_id[insp_obj.id] = insp_obj
                for m_obj in (
                    db.query(Media)
                    .filter(Media.inspection_id.in_(unique_ocr_insp_uuids))
                    .order_by(Media.created_at.desc())
                    .all()
                ):
                    if m_obj.inspection_id is not None:
                        first_media_by_insp.setdefault(m_obj.inspection_id, m_obj)
                        if m_obj.filename:
                            media_by_insp_and_name.setdefault(
                                (m_obj.inspection_id, m_obj.filename), m_obj
                            )

            for ent, report in ocr_rows:
                insp_uuid: Optional[uuid.UUID] = None
                if report.inspection_id:
                    try:
                        insp_uuid = uuid.UUID(str(report.inspection_id))
                    except (ValueError, TypeError):
                        insp_uuid = None
                insp_obj = insp_by_id.get(insp_uuid) if insp_uuid is not None else None
                resolved_site_uuid: Optional[uuid.UUID] = insp_obj.site_id if insp_obj else None
                if resolved_site_uuid is None and report.site_id:
                    try:
                        resolved_site_uuid = uuid.UUID(str(report.site_id))
                    except (ValueError, TypeError):
                        resolved_site_uuid = None

                if site_id and resolved_site_uuid != site_id:
                    continue
                if permitted_site_ids is not None and resolved_site_uuid not in permitted_site_ids:
                    continue

                matched_media: Optional[Media] = None
                if insp_uuid is not None:
                    if report.media_name:
                        matched_media = media_by_insp_and_name.get((insp_uuid, report.media_name))
                    if matched_media is None:
                        matched_media = first_media_by_insp.get(insp_uuid)
                media_ctx = cls._build_media_context(
                    db, matched_media, site_cache, fallback_inspection=insp_obj
                )
                proposed_ocr = ent.normalized_value or ent.raw_text
                items.append(
                    ReviewQueueItem(
                        id=ent.entity_id,
                        item_type="extraction",
                        inspection_id=media_ctx.get("inspection_id") or insp_uuid,
                        site_id=media_ctx.get("site_id") or resolved_site_uuid,
                        site_name=media_ctx.get("site_name"),
                        media_id=media_ctx.get("media_id"),
                        media_filename=media_ctx.get("media_filename") or report.media_name,
                        media_type=media_ctx.get("media_type"),
                        media_url=media_ctx.get("media_url"),
                        annotated_media_url=media_ctx.get("annotated_media_url"),
                        field_label=ent.entity_type,
                        proposed_value=proposed_ocr,
                        title=f"OCR Verification: {ent.entity_type}",
                        description=f"OCR extracted '{ent.raw_text}' (normalized: '{proposed_ocr}')",
                        confidence_score=ent.confidence,
                        original_payload={
                            "field_name": ent.entity_type,
                            "entity_type": ent.entity_type,
                            "raw_text": ent.raw_text,
                            "normalized_value": ent.normalized_value,
                            "value": proposed_ocr,
                            "report_id": str(report.report_id),
                            "source": "ocr_entity",
                        },
                        flagged_reason="Low-confidence OCR extraction awaiting human verification",
                        created_at=report.timestamp,
                    )
                )

        # 2. Low-confidence vision detections (< 0.65 or below per-class threshold / flagged needs_review) not yet reviewed
        if normalized_type in (None, "detection"):
            from sqlalchemy import func as sa_func
            from app.services.class_thresholds import (
                get_class_conf_threshold,
                load_per_class_thresholds,
            )

            per_class_thresholds = load_per_class_thresholds()
            sql_conf_ceiling = max([0.65, *per_class_thresholds.values()]) if per_class_thresholds else 0.65

            reviewed_detection_ids = {
                row[0]
                for row in db.query(Review.item_id)
                .filter(Review.item_type == "detection")
                .all()
            }
            if permitted_site_ids is not None and not permitted_site_ids:
                detections = []
                chat_ticket_map: Dict[str, Ticket] = {}
            else:
                det_query = (
                    db.query(Detection)
                    .options(joinedload(Detection.media).joinedload(Media.inspection))
                    .outerjoin(Media, Detection.media_id == Media.id)
                    .outerjoin(Inspection, Media.inspection_id == Inspection.id)
                    .filter(Detection.confidence < sql_conf_ceiling)
                )
                site_col = sa_func.coalesce(
                    Detection.site_id, Media.site_id, Inspection.site_id
                )
                if site_id is not None:
                    det_query = det_query.filter(site_col == site_id)
                if permitted_site_ids is not None:
                    det_query = det_query.filter(site_col.in_(permitted_site_ids))
                if reviewed_detection_ids:
                    det_query = det_query.filter(Detection.id.notin_(reviewed_detection_ids))
                raw_detections = (
                    det_query.order_by(Detection.created_at.desc(), Detection.confidence.asc())
                    .limit(max(250, offset + limit))
                    .all()
                )
                approved_chat_dets = []
                standard_dets = []
                for det in raw_detections:
                    meta = det.metadata_json if isinstance(det.metadata_json, dict) else {}
                    gate_status = str(meta.get("chat_review_gate") or "").strip().lower()
                    if gate_status in ("pending_approval", "rejected"):
                        continue
                    if gate_status == "approved":
                        if can_access_chat_human_review:
                            approved_chat_dets.append(det)
                    else:
                        cls_thresh = get_class_conf_threshold(
                            det.class_name,
                            default_threshold=0.40,
                            thresholds=per_class_thresholds,
                        )
                        is_per_class_flagged = (
                            bool(meta.get("needs_review"))
                            or str(meta.get("review_status") or "").lower() == "pending_review"
                            or float(det.confidence or 0.0) < cls_thresh
                        )
                        if is_per_class_flagged or float(det.confidence or 0.0) < 0.65:
                            standard_dets.append(det)
                # Prioritize chat-approved human-review detections first, then lowest-confidence standard detections
                standard_dets.sort(
                    key=lambda d: (
                        float(d.confidence or 0.0),
                        -(d.created_at.timestamp() if d.created_at else 0.0),
                    )
                )
                detections = approved_chat_dets + standard_dets[:max(200, offset + limit)]

                chat_ticket_map = {}
                ticket_uuids: List[uuid.UUID] = []
                for det in detections:
                    meta = det.metadata_json if isinstance(det.metadata_json, dict) else {}
                    raw_tid = meta.get("chat_ticket_id")
                    if raw_tid:
                        try:
                            ticket_uuids.append(uuid.UUID(str(raw_tid)))
                        except (ValueError, TypeError):
                            pass
                if ticket_uuids:
                    for t_row in db.query(Ticket).filter(Ticket.id.in_(ticket_uuids)).all():
                        chat_ticket_map[str(t_row.id)] = t_row
            for det in detections:
                media_ctx = cls._build_media_context(db, det.media, site_cache)
                if site_id and media_ctx.get("site_id") != site_id:
                    continue
                if permitted_site_ids is not None and media_ctx.get("site_id") not in permitted_site_ids:
                    continue
                meta = det.metadata_json if isinstance(det.metadata_json, dict) else {}
                is_chat_approved = str(meta.get("chat_review_gate") or "").strip().lower() == "approved"
                payload_dict: Dict[str, Any] = {
                    "class_name": det.class_name,
                    "zone": det.zone,
                    "media_id": str(det.media_id),
                }
                det_bbox = meta.get("bbox")
                if det_bbox is None:
                    det_bbox = getattr(det, "bounding_box", None)
                if det_bbox is not None:
                    payload_dict["bbox"] = det_bbox
                chat_ticket_id_str = str(meta["chat_ticket_id"]) if meta.get("chat_ticket_id") else None
                linked_ticket = chat_ticket_map.get(chat_ticket_id_str) if chat_ticket_id_str else None
                tck_code = f"TCK-{chat_ticket_id_str[:8].upper()}" if chat_ticket_id_str else None
                if chat_ticket_id_str:
                    payload_dict["chat_ticket_id"] = chat_ticket_id_str
                    payload_dict["ticket_code"] = tck_code
                if meta.get("approved_for_review_by_name"):
                    payload_dict["approved_by"] = str(meta["approved_for_review_by_name"])
                if meta.get("approved_for_review_at"):
                    payload_dict["approved_at"] = str(meta["approved_for_review_at"])
                if linked_ticket is not None:
                    from app.services.ticket_service import TicketService

                    payload_dict["ticket_title"] = linked_ticket.title
                    payload_dict["ticket_description"] = linked_ticket.description
                    payload_dict["ticket_priority"] = linked_ticket.priority
                    dispatched_to, _, _ = TicketService.resolve_dispatched_recipients(
                        db, linked_ticket, True
                    )
                    payload_dict["dispatched_to"] = dispatched_to

                flagged_reason = (
                    "Approved from Intelligence Chat for human review verification"
                    if is_chat_approved
                    else "Vision detection confidence score is low"
                )
                item_title = (
                    f"[{tck_code}] Low-Confidence Object: {det.class_name}"
                    if is_chat_approved and tck_code
                    else f"Low-Confidence Object: {det.class_name}"
                )
                conf_pct = round(float(det.confidence or 0.0) * 100, 1)
                if is_chat_approved and linked_ticket is not None and linked_ticket.description:
                    item_desc = (
                        f"Confidence {conf_pct}% below auto-verification threshold. "
                        f"{linked_ticket.description}"
                    )
                else:
                    item_desc = f"Confidence {conf_pct}% below auto-verification threshold"
                items.append(
                    ReviewQueueItem(
                        id=det.id,
                        item_type="detection",
                        inspection_id=media_ctx.get("inspection_id"),
                        site_id=media_ctx.get("site_id"),
                        site_name=media_ctx.get("site_name"),
                        media_id=media_ctx.get("media_id"),
                        media_filename=media_ctx.get("media_filename"),
                        media_type=media_ctx.get("media_type"),
                        media_url=media_ctx.get("media_url"),
                        annotated_media_url=media_ctx.get("annotated_media_url"),
                        field_label="Detected Object",
                        proposed_value=det.class_name,
                        title=item_title,
                        description=item_desc,
                        severity=linked_ticket.priority if linked_ticket else None,
                        confidence_score=det.confidence,
                        original_payload=payload_dict,
                        flagged_reason=flagged_reason,
                        created_at=det.created_at,
                    )
                )

        # 3. Findings marked as "review"
        if normalized_type in (None, "finding"):
            findings = (
                db.query(Finding)
                .filter(Finding.status == "review")
                .order_by(Finding.created_at.desc())
                .all()
            )
            for f in findings:
                linked_ticket = (
                    db.query(Ticket)
                    .filter(Ticket.finding_id == f.id)
                    .order_by(Ticket.created_at.desc())
                    .first()
                )
                is_chat_hr_finding = False
                if linked_ticket is not None:
                    from app.services.ticket_service import TicketService

                    is_chat_hr_finding = TicketService.is_human_review_ticket(linked_ticket)
                if is_chat_hr_finding and not can_access_chat_human_review:
                    continue
                insp = db.query(Inspection).filter(Inspection.id == f.inspection_id).first()
                resolved_media = cls._resolve_media_for_finding(db, f)
                media_ctx = cls._build_media_context(
                    db, resolved_media, site_cache, fallback_inspection=insp
                )
                if site_id and media_ctx.get("site_id") != site_id:
                    continue
                if permitted_site_ids is not None and media_ctx.get("site_id") not in permitted_site_ids:
                    continue
                finding_payload: Dict[str, Any] = {
                    "status": f.status,
                    "rule_id": str(f.rule_id),
                    "evidence": f.evidence_ids,
                }
                if is_chat_hr_finding and linked_ticket is not None:
                    from app.services.ticket_service import TicketService

                    tck_code = f"TCK-{str(linked_ticket.id)[:8].upper()}"
                    finding_payload["chat_ticket_id"] = str(linked_ticket.id)
                    finding_payload["ticket_code"] = tck_code
                    finding_payload["ticket_title"] = linked_ticket.title
                    finding_payload["ticket_description"] = linked_ticket.description
                    finding_payload["ticket_priority"] = linked_ticket.priority
                    dispatched_to, _, _ = TicketService.resolve_dispatched_recipients(
                        db, linked_ticket, True
                    )
                    finding_payload["dispatched_to"] = dispatched_to
                    if linked_ticket.approver is not None:
                        finding_payload["approved_by"] = (
                            getattr(linked_ticket.approver, "full_name", None)
                            or getattr(linked_ticket.approver, "email", None)
                        )
                finding_title = (
                    f"[{finding_payload['ticket_code']}] Compliance Finding Pending Verification"
                    if is_chat_hr_finding and finding_payload.get("ticket_code")
                    else "Compliance Finding Pending Verification"
                )
                finding_reason = (
                    "Approved from Intelligence Chat for human review verification"
                    if is_chat_hr_finding
                    else "Evaluation outcome uncertain; requires human sign-off"
                )
                items.append(
                    ReviewQueueItem(
                        id=f.id,
                        item_type="finding",
                        inspection_id=f.inspection_id,
                        site_id=media_ctx.get("site_id"),
                        site_name=media_ctx.get("site_name"),
                        media_id=media_ctx.get("media_id"),
                        media_filename=media_ctx.get("media_filename"),
                        media_type=media_ctx.get("media_type"),
                        media_url=media_ctx.get("media_url"),
                        annotated_media_url=media_ctx.get("annotated_media_url"),
                        field_label="Compliance Status",
                        proposed_value=f.status,
                        title=finding_title,
                        description=f.reasoning or "Rule evaluation flagged for human compliance verification",
                        severity=f.severity,
                        original_payload=finding_payload,
                        flagged_reason=finding_reason,
                        created_at=f.created_at,
                    )
                )

        items.sort(
            key=lambda item: item.created_at.timestamp() if item.created_at else 0.0,
            reverse=True,
        )
        total = len(items)
        paginated_items = items[offset : offset + limit]
        return paginated_items, total

    @classmethod
    def _load_review_target(cls, db: Session, payload: ReviewCreate, item_type: str):
        """Load the review target and derive its inspection/site linkage."""
        if item_type == "finding":
            finding = db.query(Finding).filter(Finding.id == payload.item_id).first()
            if finding is not None:
                site_id = finding.site_id
                if site_id is None and finding.inspection_id is not None:
                    insp = db.query(Inspection).filter(Inspection.id == finding.inspection_id).first()
                    site_id = insp.site_id if insp else None
                return finding, finding.inspection_id, site_id
            # Inspection-level review fallback when UI submits inspection UUID
            insp = db.query(Inspection).filter(Inspection.id == payload.item_id).first()
            if insp is not None:
                return insp, insp.id, insp.site_id
            return None, None, None
        if item_type == "inspection":
            insp = db.query(Inspection).filter(Inspection.id == payload.item_id).first()
            if insp is None:
                return None, None, None
            return insp, insp.id, insp.site_id
        if item_type == "extraction":
            ext = db.query(Extraction).filter(Extraction.id == payload.item_id).first()
            if ext is not None:
                inspection_id = ext.media.inspection_id if ext.media else None
                site_id = ext.media.site_id if ext.media else None
                if site_id is None and inspection_id is not None:
                    insp = db.query(Inspection).filter(Inspection.id == inspection_id).first()
                    site_id = insp.site_id if insp else None
                return ext, inspection_id, site_id

            ocr_ent = (
                db.query(SiteTextEntity)
                .filter(SiteTextEntity.entity_id == payload.item_id)
                .first()
            )
            if ocr_ent is None:
                return None, None, None
            report = (
                db.query(SiteTextReport)
                .filter(SiteTextReport.report_id == ocr_ent.report_id)
                .first()
            )
            inspection_id = None
            site_id = None
            if report is not None:
                if report.inspection_id:
                    try:
                        inspection_id = uuid.UUID(str(report.inspection_id))
                    except (ValueError, TypeError):
                        inspection_id = None
                if inspection_id is not None:
                    insp = db.query(Inspection).filter(Inspection.id == inspection_id).first()
                    site_id = insp.site_id if insp else None
                if site_id is None and report.site_id:
                    try:
                        site_id = uuid.UUID(str(report.site_id))
                    except (ValueError, TypeError):
                        site_id = None
            return ocr_ent, inspection_id, site_id
        det = db.query(Detection).filter(Detection.id == payload.item_id).first()
        if det is None:
            return None, None, None
        inspection_id = det.media.inspection_id if det.media else None
        site_id = det.site_id or (det.media.site_id if det.media else None)
        if site_id is None and inspection_id is not None:
            insp = db.query(Inspection).filter(Inspection.id == inspection_id).first()
            site_id = insp.site_id if insp else None
        return det, inspection_id, site_id

    @classmethod
    def _apply_decision(cls, db: Session, current_user: User, payload: ReviewCreate, item_type: str, action: str, target):
        """Apply the reviewer's decision to the underlying entity.

        Returns `(original_value, inspection_id, resolved_site_id)`.
        Runs inside the caller's transaction: raising here must not leave
        partial updates behind (see `submit_review`).
        """
        original_value = dict(payload.original_value or {})
        inspection_id = payload.inspection_id
        resolved_site_id: Optional[uuid.UUID] = None

        if isinstance(target, Inspection):
            insp = target
            if not original_value:
                original_value = {
                    "status": insp.status,
                    "comments": insp.comments,
                }
            inspection_id = insp.id
            resolved_site_id = insp.site_id
            if action == "accepted":
                insp.status = "completed"
                if insp.pass_rate is None:
                    from app.services.inspection_service import InspectionService

                    InspectionService.recompute_pass_rate(db, insp, default_clean_rate=100.0)
            else:
                insp.status = "in_progress"
            if payload.reviewer_notes and payload.reviewer_notes.strip():
                insp.comments = payload.reviewer_notes.strip()
        elif item_type == "finding":
            finding = target
            if not original_value:
                original_value = {
                    "status": finding.status,
                    "severity": finding.severity,
                }
            if inspection_id is None:
                inspection_id = finding.inspection_id
            resolved_site_id = finding.site_id
            if action == "accepted":
                finding.status = "pass"
            elif action in ("corrected", "rejected"):
                requested_status = (
                    str((payload.corrected_value or {}).get("status") or "")
                    .strip()
                    .lower()
                )
                finding.status = (
                    requested_status
                    if requested_status in ("pass", "fail")
                    else "fail"
                )
                corrected = payload.corrected_value or {}
                severity = str(corrected.get("severity") or "").strip().lower()
                if severity in ("critical", "high", "medium", "low"):
                    finding.severity = severity
                if corrected.get("reasoning") is not None:
                    finding.reasoning = str(corrected["reasoning"])
            if inspection_id is not None:
                insp_row = db.query(Inspection).filter(Inspection.id == inspection_id).first()
                if insp_row is not None:
                    from app.services.inspection_service import InspectionService

                    InspectionService.recompute_pass_rate(db, insp_row, default_clean_rate=100.0)
        elif item_type == "extraction":
            if isinstance(target, SiteTextEntity):
                ent = target
                if not original_value:
                    original_value = {
                        "field_name": ent.entity_type,
                        "entity_type": ent.entity_type,
                        "raw_text": ent.raw_text,
                        "normalized_value": ent.normalized_value,
                        "value": ent.normalized_value or ent.raw_text,
                        "confidence": ent.confidence,
                        "report_id": str(ent.report_id),
                    }
                if action == "accepted":
                    ent.verification_status = "auto_approved"
                elif action == "rejected":
                    ent.verification_status = "rejected"
                else:
                    ent.verification_status = "auto_approved"
                    if payload.corrected_value:
                        corrected_text = payload.corrected_value.get("value")
                        if corrected_text is not None:
                            ent.normalized_value = str(corrected_text)
            else:
                ext = target
                if not original_value:
                    original_value = {
                        "field_name": ext.field_name,
                        "value": ext.value,
                        "confidence": ext.confidence,
                        "media_id": str(ext.media_id),
                    }
                if ext.media:
                    if inspection_id is None:
                        inspection_id = ext.media.inspection_id
                    resolved_site_id = ext.media.site_id
                ext.reviewed_by = current_user.id
                if action == "accepted":
                    ext.status = "approved"
                elif action == "rejected":
                    ext.status = "rejected"
                else:
                    ext.status = "corrected"
                    if payload.corrected_value:
                        corrected_text = payload.corrected_value.get("value")
                        if corrected_text is not None:
                            ext.value = str(corrected_text)
        elif item_type == "detection":
            det = target
            if not original_value:
                original_value = {
                    "class_name": det.class_name,
                    "confidence": det.confidence,
                    "zone": det.zone,
                    "media_id": str(det.media_id),
                }
            if det.media:
                if inspection_id is None:
                    inspection_id = det.media.inspection_id
                resolved_site_id = det.site_id or det.media.site_id
            else:
                resolved_site_id = det.site_id
            meta = dict(det.metadata_json or {})
            meta["review_status"] = action
            meta["reviewed_by"] = str(current_user.id)
            meta["reviewer_name"] = current_user.full_name
            meta["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            if payload.reviewer_notes:
                meta["reviewer_notes"] = payload.reviewer_notes
            if action == "corrected" and payload.corrected_value:
                new_class = (
                    payload.corrected_value.get("class_name")
                    or payload.corrected_value.get("value")
                )
                if new_class is not None and str(new_class).strip():
                    meta.setdefault("original_class_name", det.class_name)
                    det.class_name = str(new_class).strip()
                if "zone" in payload.corrected_value and payload.corrected_value["zone"] is not None:
                    det.zone = str(payload.corrected_value["zone"]).strip() or None
            det.metadata_json = meta
            cls._reconcile_detection_findings(
                db,
                det=det,
                inspection_id=inspection_id,
                action=action,
                reviewer=current_user,
                reviewer_notes=payload.reviewer_notes,
            )

        return original_value, inspection_id, resolved_site_id

    @staticmethod
    def _reconcile_detection_findings(
        db: Session,
        *,
        det: Detection,
        inspection_id: Optional[uuid.UUID],
        action: str,
        reviewer: User,
        reviewer_notes: Optional[str],
    ) -> None:
        """Reflect a human detection review decision on linked Findings and Inspection pass_rate."""
        if inspection_id is None:
            return
        insp = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if insp is None:
            return

        det_id_str = str(det.id)
        reviewer_label = getattr(reviewer, "full_name", None) or getattr(reviewer, "name", None) or reviewer.email
        note_suffix = f" ({reviewer_notes.strip()})" if reviewer_notes and reviewer_notes.strip() else ""
        findings = db.query(Finding).filter(Finding.inspection_id == inspection_id).all()
        if not findings:
            return
        if action == "accepted" and not any((f.status or "").lower() == "review" for f in findings):
            return
        sibling_dets = (
            db.query(Detection).filter(Detection.media_id == det.media_id).all()
            if det.media_id is not None
            else [det]
        )
        det_by_id = {str(d.id): d for d in sibling_dets}
        det_by_id[det_id_str] = det

        for finding in findings:
            ev_ids = [str(x) for x in (finding.evidence_ids or [])]
            matches_det = det_id_str in ev_ids or (
                finding.media_id is not None and finding.media_id == det.media_id
            )
            if not matches_det:
                continue

            if action == "rejected" and (finding.status or "").lower() in ("fail", "review"):
                referenced_dets = [det_by_id[eid] for eid in ev_ids if eid in det_by_id]
                if not referenced_dets:
                    referenced_dets = [d for d in sibling_dets if d.id == det.id or (d.class_name or "").lower() == (det.class_name or "").lower()]
                all_rejected = bool(referenced_dets) and all(
                    isinstance(d.metadata_json, dict) and d.metadata_json.get("review_status") == "rejected"
                    for d in referenced_dets
                )
                if all_rejected:
                    finding.status = "pass"
                    base_reason = (finding.reasoning or "").strip()
                    audit_tag = f"[Rejected by {reviewer_label}: false-positive low-confidence '{det.class_name}'{note_suffix}]"
                    if audit_tag not in base_reason:
                        finding.reasoning = f"{base_reason} {audit_tag}".strip()
            elif action == "accepted" and (finding.status or "").lower() == "review":
                cls_low = (det.class_name or "").strip().lower()
                is_hazard = any(tok in cls_low for tok in ("fire", "spill", "obstacle", "no_helmet", "no-helmet", "violation"))
                finding.status = "fail" if is_hazard else "pass"
                base_reason = (finding.reasoning or "").strip()
                audit_tag = f"[Approved by {reviewer_label}: verified '{det.class_name}'{note_suffix}]"
                if audit_tag not in base_reason:
                    finding.reasoning = f"{base_reason} {audit_tag}".strip()

        from app.services.inspection_service import InspectionService

        InspectionService.recompute_pass_rate(db, insp, default_clean_rate=100.0)

    @classmethod
    def submit_review(
        cls, db: Session, current_user: User, payload: ReviewCreate
    ) -> ReviewResponse:
        """Submit a human review action and update the underlying entity."""
        action = (payload.action or "accepted").strip().lower()
        if action not in VALID_REVIEW_ACTIONS:
            raise BadRequestError(
                message=f"Unsupported review action '{payload.action}'. Expected one of: accepted, corrected, rejected."
            )

        item_type = (payload.item_type or "").strip().lower()
        if item_type not in VALID_REVIEW_ITEM_TYPES:
            raise BadRequestError(
                message=f"Unsupported item_type '{payload.item_type}'. Expected one of: extraction, detection, finding."
            )

        target, target_inspection_id, resolved_site_id = cls._load_review_target(
            db, payload, item_type
        )
        if target is None:
            raise NotFoundError(
                message=f"Review target '{payload.item_id}' ({item_type}) was not found."
            )

        # Enforce Reviewer / Manager only for human-review items dispatched from Intelligence Chat
        reviewer_role = str(getattr(current_user, "role", "") or "").strip().lower()
        is_chat_dispatched_target = False
        if isinstance(target, Detection):
            t_meta = target.metadata_json if isinstance(target.metadata_json, dict) else {}
            if str(t_meta.get("chat_review_gate") or "").strip().lower() == "approved" or t_meta.get("chat_ticket_id"):
                is_chat_dispatched_target = True
        elif isinstance(target, Finding):
            linked_tck = db.query(Ticket).filter(Ticket.finding_id == target.id).first()
            if linked_tck is not None:
                from app.services.ticket_service import TicketService

                is_chat_dispatched_target = TicketService.is_human_review_ticket(linked_tck)
        if is_chat_dispatched_target and reviewer_role not in {"reviewer", "manager"}:
            raise ForbiddenError(
                message="Only Reviewer or Manager roles are permitted to approve or decide human review items dispatched from Intelligence Chat."
            )

        if (
            payload.inspection_id is not None
            and target_inspection_id is not None
            and payload.inspection_id != target_inspection_id
        ):
            raise BadRequestError(
                message="inspection_id does not match the review target's inspection."
            )

        if resolved_site_id is None:
            if (current_user.role or "").strip().lower() != "super_admin":
                raise ForbiddenError(
                    message="Access denied: review target is not associated with a site.",
                    detail={"item_id": str(payload.item_id), "user_id": str(current_user.id)},
                )
        else:
            from app.api.deps import verify_site_access

            verify_site_access(resolved_site_id, current_user, db)

        existing = (
            db.query(Review)
            .filter(
                Review.item_type == item_type,
                Review.item_id == payload.item_id,
            )
            .first()
        )
        if existing is not None:
            if existing.reviewer_id == current_user.id:
                raise ConflictError(
                    message="You have already submitted a decision for this item."
                )
            raise ConflictError(
                message="This item has already been reviewed by another reviewer."
            )

        try:
            original_value, inspection_id, resolved_site_id = cls._apply_decision(
                db, current_user, payload, item_type, action, target
            )

            if resolved_site_id is None and inspection_id is not None:
                insp_row = db.query(Inspection).filter(Inspection.id == inspection_id).first()
                if insp_row is not None:
                    resolved_site_id = insp_row.site_id

            review = Review(
                item_type=item_type,
                item_id=payload.item_id,
                inspection_id=inspection_id,
                site_id=resolved_site_id,
                original_value=original_value,
                corrected_value=payload.corrected_value,
                action=action,
                reviewer_id=current_user.id,
                reviewer_notes=payload.reviewer_notes,
            )
            db.add(review)
            db.flush()
            from app.services.audit_service import AuditService
            AuditService.record_event(
                db,
                "review_decision_submitted",
                actor=current_user,
                site_id=resolved_site_id,
                target_type=item_type,
                target_id=payload.item_id,
                details={"action": action, "review_id": str(review.id)},
            )

            resolved_hr_ticket = cls._resolve_linked_human_review_ticket(
                db,
                target=target,
                reviewer=current_user,
                action=action,
                notes=payload.reviewer_notes,
            )

            db.commit()
            db.refresh(review)

            if resolved_hr_ticket is not None and resolved_hr_ticket.created_by and resolved_hr_ticket.created_by != current_user.id:
                try:
                    from app.services.notification_service import NotificationService

                    requester = db.query(User).filter(User.id == resolved_hr_ticket.created_by).first()
                    if requester is not None:
                        tck_code = f"TCK-{str(resolved_hr_ticket.id)[:8].upper()}"
                        reviewer_label = getattr(current_user, "full_name", None) or current_user.email
                        NotificationService.emit_notification(
                            db,
                            recipients=[requester],
                            title=f"Human Review Resolved: {tck_code}",
                            message=(
                                f"{reviewer_label} marked {tck_code} as {action}."
                                + (f" Notes: {payload.reviewer_notes}" if payload.reviewer_notes else "")
                            ),
                            notification_type="review_completed",
                            metadata={
                                "ticket_id": str(resolved_hr_ticket.id),
                                "ticket_code": tck_code,
                                "review_id": str(review.id),
                                "action": action,
                                "inspection_id": str(inspection_id) if inspection_id else None,
                            },
                            commit=True,
                        )
                except Exception:
                    pass

            if isinstance(target, Inspection):
                try:
                    from app.services.notification_service import NotificationService

                    NotificationService.notify_task_review_decision(
                        db,
                        target,
                        reviewer=current_user,
                        action=action,
                        notes=payload.reviewer_notes,
                    )
                except Exception:
                    pass
            elif inspection_id is not None:
                try:
                    from app.services.notification_service import NotificationService

                    insp_row = db.query(Inspection).filter(Inspection.id == inspection_id).first()
                    if insp_row is not None:
                        item_label = (
                            getattr(target, "class_name", None)
                            or getattr(target, "field_name", None)
                            or getattr(target, "entity_type", None)
                            or getattr(target, "reasoning", None)
                            or str(payload.item_id)[:8]
                        )
                        NotificationService.notify_ai_item_review_decision(
                            db,
                            insp_row,
                            reviewer=current_user,
                            item_type=item_type,
                            item_label=str(item_label),
                            action=action,
                            notes=payload.reviewer_notes,
                        )
                except Exception:
                    pass
            return cls._serialize_review(review, reviewer=current_user)
        except Exception:
            db.rollback()
            raise

    @classmethod
    def _resolve_linked_human_review_ticket(
        cls,
        db: Session,
        *,
        target: Any,
        reviewer: User,
        action: str,
        notes: Optional[str] = None,
    ) -> Optional[Ticket]:
        """Auto-resolve the linked human-review Ticket once its reviewed items are completed."""
        from app.services.ticket_service import TicketService

        linked_ticket: Optional[Ticket] = None
        if isinstance(target, Detection):
            t_meta = target.metadata_json if isinstance(target.metadata_json, dict) else {}
            raw_tid = t_meta.get("chat_ticket_id")
            if raw_tid:
                try:
                    linked_ticket = db.query(Ticket).filter(Ticket.id == uuid.UUID(str(raw_tid))).first()
                except (ValueError, TypeError):
                    linked_ticket = None
        elif isinstance(target, Finding):
            linked_ticket = (
                db.query(Ticket)
                .filter(Ticket.finding_id == target.id)
                .order_by(Ticket.created_at.desc())
                .first()
            )

        if linked_ticket is None or not TicketService.is_human_review_ticket(linked_ticket):
            return None

        if str(linked_ticket.status or "").strip().lower() not in ("approved", "proposed", "pending"):
            return None

        # If this ticket covers multiple low-confidence detections, wait until all of them are reviewed.
        if isinstance(target, Detection) and linked_ticket.inspection_id is not None:
            ticket_id_str = str(linked_ticket.id)
            media_ids = [
                row[0]
                for row in db.query(Media.id)
                .filter(Media.inspection_id == linked_ticket.inspection_id)
                .all()
            ]
            if media_ids:
                reviewed_det_ids = {
                    row[0]
                    for row in db.query(Review.item_id)
                    .filter(Review.item_type == "detection")
                    .all()
                }
                sibling_dets = (
                    db.query(Detection)
                    .filter(Detection.media_id.in_(media_ids))
                    .all()
                )
                for sib in sibling_dets:
                    sib_meta = sib.metadata_json if isinstance(sib.metadata_json, dict) else {}
                    if str(sib_meta.get("chat_ticket_id") or "") == ticket_id_str:
                        if sib.id not in reviewed_det_ids:
                            return None

        reviewer_label = getattr(reviewer, "full_name", None) or reviewer.email
        summary_note = f"Reviewed ({action}) by {reviewer_label}"
        if notes:
            summary_note = f"{summary_note}: {notes}"
        existing_notes = (linked_ticket.resolution_notes or "").strip()
        linked_ticket.resolution_notes = (
            f"{existing_notes}\n{summary_note}" if existing_notes else summary_note
        )
        linked_ticket.status = "resolved"
        if linked_ticket.assigned_to is None:
            linked_ticket.assigned_to = reviewer.id
        db.flush()
        return linked_ticket

    @classmethod
    def list_history(
        cls,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        site_id: Optional[uuid.UUID] = None,
        current_user: Optional[User] = None,
    ) -> Tuple[List[ReviewResponse], int]:
        """List review audit history, optionally filtered by site_id and scoped to the caller."""
        from sqlalchemy import false as sql_false, func

        query = db.query(Review)
        permitted_site_ids = cls._permitted_site_ids(db, current_user)
        needs_join = site_id is not None or permitted_site_ids is not None
        if needs_join:
            query = query.outerjoin(Inspection, Review.inspection_id == Inspection.id)
        if site_id is not None:
            query = query.filter(
                func.coalesce(Review.site_id, Inspection.site_id) == site_id
            )
        if permitted_site_ids is not None:
            if not permitted_site_ids:
                query = query.filter(sql_false())
            else:
                query = query.filter(
                    func.coalesce(Review.site_id, Inspection.site_id).in_(permitted_site_ids)
                )
        total = query.count()
        reviews = query.order_by(Review.created_at.desc()).offset(offset).limit(limit).all()
        reviewer_ids = {r.reviewer_id for r in reviews if r.reviewer_id}
        user_map: Dict[uuid.UUID, User] = {}
        if reviewer_ids:
            users = db.query(User).filter(User.id.in_(reviewer_ids)).all()
            user_map = {u.id: u for u in users}
        return [cls._serialize_review(r, reviewer=user_map.get(r.reviewer_id)) for r in reviews], total
