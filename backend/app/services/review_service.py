from datetime import datetime, timezone
import os
from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.core.exceptions import BadRequestError
from app.models.agent_review import Review
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding
from app.models.users_sites import Site, User
from app.schemas.reviews import ReviewCreate, ReviewQueueItem, ReviewResponse

VALID_REVIEW_ACTIONS = {"accepted", "corrected", "rejected"}
VALID_REVIEW_ITEM_TYPES = {"extraction", "detection", "finding"}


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
    def get_queue(
        cls,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        site_id: Optional[uuid.UUID] = None,
        item_type: Optional[str] = None,
    ) -> Tuple[List[ReviewQueueItem], int]:
        """Fetch all items awaiting human review across extractions, detections, and findings."""
        normalized_type = item_type.strip().lower() if item_type else None
        if normalized_type and normalized_type not in VALID_REVIEW_ITEM_TYPES:
            raise BadRequestError(
                message=f"Unsupported item_type '{item_type}'. Expected one of: extraction, detection, finding."
            )

        items: List[ReviewQueueItem] = []
        site_cache: Dict[uuid.UUID, str] = {}

        # 1. Low-confidence / pending-review document extractions
        if normalized_type in (None, "extraction"):
            extractions = (
                db.query(Extraction)
                .filter(Extraction.status == "pending_review")
                .order_by(Extraction.confidence.asc(), Extraction.created_at.desc())
                .all()
            )
            for ext in extractions:
                media_ctx = cls._build_media_context(db, ext.media, site_cache)
                if site_id and media_ctx.get("site_id") != site_id:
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

        # 2. Low-confidence vision detections (< 0.65) not yet reviewed
        if normalized_type in (None, "detection"):
            reviewed_detection_ids = {
                row[0]
                for row in db.query(Review.item_id)
                .filter(Review.item_type == "detection")
                .all()
            }
            det_query = db.query(Detection).filter(Detection.confidence < 0.65)
            if reviewed_detection_ids:
                det_query = det_query.filter(Detection.id.notin_(reviewed_detection_ids))
            detections = (
                det_query.order_by(Detection.confidence.asc(), Detection.created_at.desc())
                .limit(30)
                .all()
            )
            for det in detections:
                media_ctx = cls._build_media_context(db, det.media, site_cache)
                if site_id and media_ctx.get("site_id") != site_id:
                    continue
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
                        title=f"Low-Confidence Object: {det.class_name}",
                        description=f"Confidence {round(det.confidence * 100, 1)}% below auto-verification threshold",
                        confidence_score=det.confidence,
                        original_payload={
                            "bbox": det.bbox,
                            "class_name": det.class_name,
                            "zone": det.zone,
                            "media_id": str(det.media_id),
                        },
                        flagged_reason="Vision detection confidence score is low",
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
                insp = db.query(Inspection).filter(Inspection.id == f.inspection_id).first()
                resolved_media = cls._resolve_media_for_finding(db, f)
                media_ctx = cls._build_media_context(
                    db, resolved_media, site_cache, fallback_inspection=insp
                )
                if site_id and media_ctx.get("site_id") != site_id:
                    continue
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
                        title="Compliance Finding Pending Verification",
                        description=f.reasoning or "Rule evaluation flagged for human compliance verification",
                        severity=f.severity,
                        original_payload={
                            "status": f.status,
                            "rule_id": str(f.rule_id),
                            "evidence": f.evidence_ids,
                        },
                        flagged_reason="Evaluation outcome uncertain; requires human sign-off",
                        created_at=f.created_at,
                    )
                )

        total = len(items)
        paginated_items = items[offset : offset + limit]
        return paginated_items, total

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

        original_value = dict(payload.original_value or {})
        inspection_id = payload.inspection_id
        resolved_site_id: Optional[uuid.UUID] = None

        # Apply state changes to underlying item
        if item_type == "finding":
            finding = db.query(Finding).filter(Finding.id == payload.item_id).first()
            if finding:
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
        elif item_type == "extraction":
            ext = db.query(Extraction).filter(Extraction.id == payload.item_id).first()
            if ext:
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
            det = db.query(Detection).filter(Detection.id == payload.item_id).first()
            if det:
                if not original_value:
                    original_value = {
                        "class_name": det.class_name,
                        "confidence": det.confidence,
                        "bbox": det.bbox,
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
            action=f"review_{action}",
            entity_type=item_type,
            entity_id=payload.item_id,
            user_id=current_user.id,
            details={
                "review_id": str(review.id),
                "inspection_id": str(inspection_id) if inspection_id else None,
                "action": action,
                "original_value": original_value,
                "corrected_value": payload.corrected_value,
                "reviewer_notes": payload.reviewer_notes,
                "reviewer_name": current_user.full_name,
            },
        )
        db.commit()
        db.refresh(review)
        return cls._serialize_review(review, reviewer=current_user)

    @classmethod
    def list_history(
        cls,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        site_id: Optional[uuid.UUID] = None,
    ) -> Tuple[List[ReviewResponse], int]:
        """List review audit history, optionally filtered by site_id."""
        query = db.query(Review)
        if site_id is not None:
            from sqlalchemy import func

            query = query.outerjoin(Inspection, Review.inspection_id == Inspection.id).filter(
                func.coalesce(Review.site_id, Inspection.site_id) == site_id
            )
        total = query.count()
        reviews = query.order_by(Review.created_at.desc()).offset(offset).limit(limit).all()
        reviewer_ids = {r.reviewer_id for r in reviews if r.reviewer_id}
        user_map: Dict[uuid.UUID, User] = {}
        if reviewer_ids:
            users = db.query(User).filter(User.id.in_(reviewer_ids)).all()
            user_map = {u.id: u for u in users}
        return [cls._serialize_review(r, reviewer=user_map.get(r.reviewer_id)) for r in reviews], total
