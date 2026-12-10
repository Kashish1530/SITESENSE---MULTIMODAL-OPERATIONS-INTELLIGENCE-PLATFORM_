from datetime import datetime
from typing import List, Optional, Tuple
import uuid
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.api.deps import verify_site_access
from app.core.exceptions import NotFoundError
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Site, SiteMembership, User
from app.schemas.inspections import (
    DetectionItem,
    ExtractionItem,
    FindingItem,
    InspectionCreate,
    InspectionDetailResponse,
    InspectionListItem,
    MediaItem,
)


class InspectionService:
    """Service encapsulating database queries for Inspections."""

    @classmethod
    def list_inspections(
        cls,
        db: Session,
        current_user: User,
        *,
        site_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[InspectionListItem], int]:
        """List inspections with optional filters, scoped to user role permissions."""
        query = db.query(Inspection, Site.name.label("site_name")).join(Site, Site.id == Inspection.site_id)

        user_role = (current_user.role or "").lower()
        if user_role == "super_admin":
            pass  # global access
        elif user_role in ("admin", "manager"):
            user_company_id = getattr(current_user, "company_id", None)
            if user_company_id is not None:
                query = query.filter(Site.company_id == user_company_id)
        else:
            member_site_subquery = db.query(SiteMembership.site_id).filter(
                SiteMembership.user_id == current_user.id
            )
            query = query.filter(Inspection.site_id.in_(member_site_subquery))

        if site_id:
            query = query.filter(Inspection.site_id == site_id)
        if status:
            query = query.filter(Inspection.status == status.strip().lower())
        if from_date:
            query = query.filter(Inspection.created_at >= from_date)
        if to_date:
            query = query.filter(Inspection.created_at <= to_date)

        total = query.count()
        rows = query.order_by(Inspection.created_at.desc()).offset(offset).limit(limit).all()

        results: List[InspectionListItem] = []
        for insp, site_name in rows:
            results.append(
                InspectionListItem(
                    id=insp.id,
                    site_id=insp.site_id,
                    site_name=site_name,
                    user_id=insp.user_id,
                    status=insp.status,
                    job_id=insp.job_id,
                    pass_rate=insp.pass_rate,
                    created_at=insp.created_at,
                )
            )

        return results, total

    @classmethod
    def get_inspection_detail(
        cls, db: Session, inspection_id: uuid.UUID, current_user: User
    ) -> InspectionDetailResponse:
        """Return complete inspection session with media, detections, extractions, and findings."""
        insp_row = (
            db.query(Inspection, Site.name.label("site_name"))
            .join(Site, Site.id == Inspection.site_id)
            .filter(Inspection.id == inspection_id)
            .first()
        )
        if not insp_row:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        insp, site_name = insp_row
        verify_site_access(insp.site_id, current_user, db)

        # 1. Fetch Media items (with obstacle classification metadata or persisted table fallback)
        media_records = db.query(Media).filter(Media.inspection_id == inspection_id).all()
        media_ids = [m.id for m in media_records]
        obs_by_media: Dict[uuid.UUID, Dict[str, Any]] = {}
        if media_ids:
            try:
                from app.models.computer_vision import ObstacleClassification
                cls_rows = (
                    db.query(ObstacleClassification)
                    .filter(ObstacleClassification.media_id.in_(media_ids))
                    .order_by(ObstacleClassification.created_at.desc())
                    .all()
                )
                for r in cls_rows:
                    if r.media_id not in obs_by_media:
                        obs_by_media[r.media_id] = {
                            "available": True,
                            "predicted_class": r.predicted_class,
                            "is_obstacle": bool(r.is_obstacle),
                            "confidence": float(r.confidence or 0.0),
                            "probabilities": r.probabilities or {},
                            "model_version": r.model_version,
                            "json_path": r.json_path,
                        }
            except Exception:
                pass

        media_items = []
        for m in media_records:
            meta = m.metadata_json if isinstance(m.metadata_json, dict) else {}
            obs_cls = meta.get("obstacle_classification") or obs_by_media.get(m.id)
            media_items.append(
                MediaItem(
                    id=m.id,
                    inspection_id=m.inspection_id,
                    type=m.type,
                    path=m.path,
                    filename=m.filename,
                    is_annotated=m.is_annotated,
                    annotated_path=m.annotated_path,
                    obstacle_classification=obs_cls,
                    detection_json_path=meta.get("detection_json_path"),
                    classification_json_path=meta.get("classification_json_path"),
                    created_at=m.created_at,
                )
            )

        # 2. Fetch Detections
        detections: List[DetectionItem] = []
        if media_ids:
            det_records = db.query(Detection).filter(Detection.media_id.in_(media_ids)).all()
            detections = [
                DetectionItem(
                    id=d.id,
                    media_id=d.media_id,
                    class_name=d.class_name,
                    bbox=d.bbox,
                    confidence=d.confidence,
                    zone=d.zone,
                    frame_no=d.frame_no,
                )
                for d in det_records
            ]

        # 3. Fetch Extractions
        extractions: List[ExtractionItem] = []
        if media_ids:
            ext_records = db.query(Extraction).filter(Extraction.media_id.in_(media_ids)).all()
            extractions = [
                ExtractionItem(
                    id=e.id,
                    media_id=e.media_id,
                    field_name=e.field_name,
                    value=e.value,
                    confidence=e.confidence,
                    status=e.status,
                    reviewed_by=e.reviewed_by,
                )
                for e in ext_records
            ]

        # 4. Fetch Findings with rule names
        finding_records = (
            db.query(Finding, Rule.name.label("rule_name"))
            .join(Rule, Rule.id == Finding.rule_id)
            .filter(Finding.inspection_id == inspection_id)
            .all()
        )
        findings = [
            FindingItem(
                id=f.id,
                inspection_id=f.inspection_id,
                rule_id=f.rule_id,
                rule_name=rule_name,
                status=f.status,
                evidence_ids=f.evidence_ids or [],
                reasoning=f.reasoning,
                severity=f.severity,
            )
            for f, rule_name in finding_records
        ]

        inspection_summary = InspectionListItem(
            id=insp.id,
            site_id=insp.site_id,
            site_name=site_name,
            user_id=insp.user_id,
            status=insp.status,
            job_id=insp.job_id,
            pass_rate=insp.pass_rate,
            created_at=insp.created_at,
        )

        return InspectionDetailResponse(
            inspection=inspection_summary,
            media=media_items,
            detections=detections,
            extractions=extractions,
            findings=findings,
        )

    @classmethod
    def create_inspection(
        cls, db: Session, current_user: User, payload: InspectionCreate
    ) -> InspectionListItem:
        """Create a new inspection session record."""
        site = db.query(Site).filter(Site.id == payload.site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{payload.site_id}' not found.")

        verify_site_access(payload.site_id, current_user, db)

        inspection = Inspection(
            site_id=payload.site_id,
            user_id=current_user.id,
            status="pending",
            summary=payload.summary,
        )
        db.add(inspection)
        db.commit()
        db.refresh(inspection)

        return InspectionListItem(
            id=inspection.id,
            site_id=inspection.site_id,
            site_name=site.name,
            user_id=inspection.user_id,
            status=inspection.status,
            job_id=inspection.job_id,
            pass_rate=inspection.pass_rate,
            created_at=inspection.created_at,
        )

    @classmethod
    def delete_inspection(cls, db: Session, inspection_id: uuid.UUID) -> dict:
        """Permanently delete an inspection, its media, document chunks, storage/MinIO files, and caches."""
        from sqlalchemy import inspect, text
        from app.models.agent_review import Ticket
        from app.services.storage_service import storage_service

        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        media_rows = db.query(Media).filter(Media.inspection_id == inspection_id).all()
        paths_to_delete: List[str] = []
        doc_ids: List[str] = []
        for m in media_rows:
            if m.path:
                paths_to_delete.append(m.path)
            if m.annotated_path:
                paths_to_delete.append(m.annotated_path)
            doc_ids.append(str(m.id))

        # Remove uploaded document chunks & document rows linked to this inspection's media
        cleared_doc_chunks = False
        bind = db.get_bind()
        inspector = inspect(bind)
        if doc_ids and inspector.has_table("document_chunks"):
            for did in doc_ids:
                res = db.execute(text("DELETE FROM document_chunks WHERE doc_id = :d"), {"d": did})
                if res.rowcount:
                    cleared_doc_chunks = True
        if doc_ids and inspector.has_table("document"):
            for did in doc_ids:
                db.execute(text("DELETE FROM document WHERE doc_id = :d"), {"d": did})

        # Clean up dependent tickets referencing this inspection
        db.query(Ticket).filter(Ticket.inspection_id == inspection_id).delete(synchronize_session=False)

        db.delete(inspection)
        db.commit()

        for rel in set(p for p in paths_to_delete if p):
            try:
                storage_service.delete_file(rel)
            except Exception:
                pass

        if cleared_doc_chunks:
            try:
                from agentic.tools.search_policies import clear_retrieval_and_cache

                clear_retrieval_and_cache()
            except Exception:
                pass

        return {
            "success": True,
            "deleted_id": str(inspection_id),
            "message": f"Inspection '{inspection_id}' and all associated media/records were permanently deleted.",
        }

    @classmethod
    def complete_inspection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
    ) -> InspectionListItem:
        """Mark an inspection completed and dispatch completion & reviewer notifications."""
        insp_row = (
            db.query(Inspection, Site.name.label("site_name"))
            .join(Site, Site.id == Inspection.site_id)
            .filter(Inspection.id == inspection_id)
            .first()
        )
        if not insp_row:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        inspection, site_name = insp_row
        verify_site_access(inspection.site_id, current_user, db)

        if inspection.pass_rate is None:
            findings = db.query(Finding).filter(Finding.inspection_id == inspection_id).all()
            if findings:
                failed = sum(1 for f in findings if (f.status or "").lower() == "fail")
                inspection.pass_rate = round(((len(findings) - failed) / len(findings)) * 100.0, 1)

        inspection.status = "completed"
        db.commit()
        db.refresh(inspection)

        try:
            from app.services.notification_service import NotificationService

            NotificationService.notify_inspection_completed(
                db, inspection, actor=current_user
            )
        except Exception:
            pass

        return InspectionListItem(
            id=inspection.id,
            site_id=inspection.site_id,
            site_name=site_name,
            user_id=inspection.user_id,
            status=inspection.status,
            job_id=inspection.job_id,
            pass_rate=inspection.pass_rate,
            created_at=inspection.created_at,
        )
