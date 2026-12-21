from datetime import datetime
from typing import List, Optional, Tuple
import uuid
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from app.api.deps import (
    _resolve_user_company_id,
    get_accessible_site_ids,
    get_manager_team_user_ids,
    get_other_company_manager_ids,
    verify_inspection_access,
    verify_site_access,
)
from app.core.exceptions import ForbiddenError, NotFoundError, BadRequestError
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Site, User
from app.schemas.inspections import (
    DetectionItem,
    ExtractionItem,
    FindingItem,
    InspectionCreate,
    InspectionDetailResponse,
    InspectionListItem,
    InspectionUpdate,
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
        if site_id is not None and current_user is not None:
            verify_site_access(site_id, current_user, db)

        query = db.query(Inspection, Site.name.label("site_name")).join(Site, Site.id == Inspection.site_id).filter(Inspection.is_active.is_(True))
        # Intelligence Chat creates synthetic inspection rows to anchor chat
        # attachments and agent findings. Keep those out of the actual
        # inspection workflow and its report selector.
        query = query.filter(
            or_(
                Inspection.summary.is_(None),
                ~Inspection.summary.ilike("Chat Session %"),
            )
        )

        user_role = (current_user.role or "").lower()
        if user_role == "super_admin":
            pass  # global access
        elif user_role == "admin":
            user_company_id = _resolve_user_company_id(db, current_user)
            if user_company_id is not None:
                query = query.filter(Site.company_id == user_company_id)
            else:
                query = query.filter(False)  # fail closed, never unfiltered
        elif user_role == "manager":
            user_company_id = _resolve_user_company_id(db, current_user)
            if user_company_id is not None:
                query = query.filter(Site.company_id == user_company_id)
            else:
                query = query.filter(False)  # fail closed, never unfiltered
            accessible_ids = get_accessible_site_ids(db, current_user) or []
            team_ids = get_manager_team_user_ids(db, current_user)
            other_mgr_ids = get_other_company_manager_ids(db, current_user)
            site_clause = (
                and_(
                    Inspection.site_id.in_(accessible_ids),
                    Inspection.user_id.notin_(other_mgr_ids) if other_mgr_ids else True,
                    or_(
                        Inspection.assigned_by_user_id.is_(None),
                        Inspection.assigned_by_user_id.notin_(other_mgr_ids),
                    )
                    if other_mgr_ids
                    else True,
                )
                if accessible_ids
                else False
            )
            team_clause = (
                or_(
                    Inspection.user_id.in_(team_ids),
                    Inspection.assigned_to_user_id.in_(team_ids),
                    Inspection.assigned_by_user_id == current_user.id,
                )
                if team_ids
                else False
            )
            query = query.filter(or_(team_clause, site_clause))
        elif user_role in ("field", "employee"):
            user_company_id = _resolve_user_company_id(db, current_user)
            if user_company_id is not None:
                query = query.filter(Site.company_id == user_company_id)
            else:
                query = query.filter(False)
            accessible_ids = get_accessible_site_ids(db, current_user) or []
            # Field inspector sees ONLY tasks explicitly assigned to them, or unassigned records they created
            query = query.filter(
                or_(
                    Inspection.assigned_to_user_id == current_user.id,
                    and_(
                        Inspection.assigned_to_user_id.is_(None),
                        Inspection.user_id == current_user.id,
                        Inspection.site_id.in_(accessible_ids) if accessible_ids else False,
                    ),
                )
            )
        else:
            accessible_ids = get_accessible_site_ids(db, current_user)
            if accessible_ids is not None:
                query = query.filter(Inspection.site_id.in_(accessible_ids) if accessible_ids else False)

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

        page_inspection_ids = [insp.id for insp, _site_name in rows]
        insp_site_map = {insp.id: insp.site_id for insp, _site_name in rows}
        media_by_inspection: Dict[uuid.UUID, List[MediaItem]] = {}
        if page_inspection_ids:
            media_rows = (
                db.query(Media)
                .filter(Media.inspection_id.in_(page_inspection_ids), Media.is_active.is_(True))
                .order_by(Media.created_at.asc())
                .all()
            )
            for media in media_rows:
                m_meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
                media_by_inspection.setdefault(media.inspection_id, []).append(
                    MediaItem(
                        id=media.id,
                        inspection_id=media.inspection_id,
                        site_id=media.site_id or insp_site_map.get(media.inspection_id),
                        uploaded_by=media.uploaded_by,
                        type=media.type,
                        path=media.path,
                        filename=media.filename,
                        is_annotated=media.is_annotated,
                        annotated_path=media.annotated_path,
                        quality_flag=media.quality_flag,
                        quality_reason=media.quality_reason,
                        device_type=m_meta.get("device_type"),
                        captured_at=m_meta.get("captured_at") or (
                            media.created_at.isoformat() if media.created_at else None
                        ),
                        gps=m_meta.get("gps"),
                        created_at=media.created_at,
                    )
                )

        results: List[InspectionListItem] = []
        for insp, site_name in rows:
            results.append(
                cls._serialize_list_item(
                    insp, site_name=site_name, media=media_by_inspection.get(insp.id, [])
                )
            )

        return results, total

    @staticmethod
    def _serialize_list_item(
        insp: Inspection,
        *,
        site_name: Optional[str] = None,
        media: Optional[List[MediaItem]] = None,
    ) -> InspectionListItem:
        return InspectionListItem(
            id=insp.id,
            inspection_id=insp.id,
            serial_no=insp.serial_no,
            site_id=insp.site_id,
            site_name=site_name,
            user_id=insp.user_id,
            assigned_to_user_id=insp.assigned_to_user_id,
            assigned_by_user_id=insp.assigned_by_user_id,
            due_date=insp.due_date,
            status=insp.status,
            job_id=insp.job_id,
            pass_rate=insp.pass_rate,
            summary=insp.summary,
            comments=insp.comments,
            created_at=insp.created_at,
            updated_at=insp.updated_at,
            media=media or [],
        )

    @classmethod
    def get_inspection_detail(
        cls, db: Session, inspection_id: uuid.UUID, current_user: User
    ) -> InspectionDetailResponse:
        """Return complete inspection session with media, detections, extractions, and findings."""
        insp_row = (
            db.query(Inspection, Site.name.label("site_name"))
            .join(Site, Site.id == Inspection.site_id)
            .filter(Inspection.id == inspection_id, Inspection.is_active.is_(True))
            .first()
        )
        if not insp_row:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        insp, site_name = insp_row
        verify_inspection_access(db, insp, current_user)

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
        media_by_id = {m.id: m for m in media_records}
        from app.services.detection_service import DetectionService

        for m in media_records:
            meta = m.metadata_json if isinstance(m.metadata_json, dict) else {}
            obs_cls = meta.get("obstacle_classification") or obs_by_media.get(m.id)
            media_items.append(
                MediaItem(
                    id=m.id,
                    inspection_id=m.inspection_id,
                    site_id=m.site_id or insp.site_id,
                    uploaded_by=m.uploaded_by,
                    type=m.type,
                    path=m.path,
                    filename=m.filename,
                    is_annotated=m.is_annotated,
                    annotated_path=m.annotated_path,
                    quality_flag=m.quality_flag,
                    quality_reason=m.quality_reason,
                    device_type=meta.get("device_type"),
                    captured_at=meta.get("captured_at") or (
                        m.created_at.isoformat() if m.created_at else None
                    ),
                    gps=meta.get("gps"),
                    obstacle_classification=obs_cls,
                    detection_json_path=meta.get("detection_json_path"),
                    classification_json_path=meta.get("classification_json_path"),
                    created_at=m.created_at,
                )
            )

        # 2. Fetch Detections
        detections: List[DetectionItem] = []
        if media_ids:
            det_records = (
                db.query(Detection)
                .filter(Detection.media_id.in_(media_ids))
                .order_by(Detection.serial_no.asc(), Detection.created_at.asc())
                .all()
            )
            detections = []
            for d in det_records:
                d_meta = d.metadata_json if isinstance(d.metadata_json, dict) else {}
                detections.append(
                    DetectionItem(
                        id=d.id,
                        media_id=d.media_id,
                        site_id=d.site_id,
                        message_id=d.message_id,
                        user_id=d.user_id,
                        class_name=d.class_name,
                        bbox=d.bounding_box if (isinstance(d.bounding_box, list) and len(d.bounding_box) == 4) else None,
                        confidence=d.confidence,
                        zone=d.zone,
                        frame_no=int(d.frame_no) if d.frame_no is not None else 0,
                        track_id=int(d.track_id) if d.track_id is not None else 0,
                        timestamp_seconds=round(float(d.timestamp_seconds), 2) if d.timestamp_seconds is not None else 0.0,
                        created_at=d.created_at,
                        summary=d.summary,
                        review_status=d_meta.get("review_status"),
                        reviewer_name=d_meta.get("reviewer_name"),
                        reviewer_notes=d_meta.get("reviewer_notes"),
                        reviewed_at=d_meta.get("reviewed_at"),
                        media_metadata=DetectionService.build_media_provenance(
                            media_by_id[d.media_id], site_id=d.site_id or insp.site_id
                        )
                        if d.media_id in media_by_id
                        else None,
                    )
                )

        # 3. Fetch Extractions (KV extractions + SiteTextEntity OCR entities)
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
        try:
            from app.models.site_text_intelligence import SiteTextEntity, SiteTextReport

            media_by_name = {
                (m.filename or "").strip().lower(): m.id
                for m in media_records
                if getattr(m, "filename", None)
            }
            fallback_media_id = media_records[0].id if media_records else insp.id
            ocr_rows = (
                db.query(SiteTextEntity, SiteTextReport)
                .join(SiteTextReport, SiteTextEntity.report_id == SiteTextReport.report_id)
                .filter(SiteTextReport.inspection_id == str(inspection_id))
                .order_by(SiteTextReport.timestamp.desc(), SiteTextEntity.confidence.asc())
                .all()
            )
            ocr_status_map = {
                "auto_approved": "approved",
                "rejected": "rejected",
                "needs_review": "pending_review",
            }
            for ent, rep in ocr_rows:
                matched_mid = (
                    media_by_name.get((rep.media_name or "").strip().lower())
                    or fallback_media_id
                )
                extractions.append(
                    ExtractionItem(
                        id=ent.entity_id,
                        media_id=matched_mid,
                        field_name=ent.entity_type,
                        value=ent.normalized_value or ent.raw_text,
                        confidence=float(ent.confidence or 0.0),
                        status=ocr_status_map.get(ent.verification_status or "", ent.verification_status or "pending_review"),
                        reviewed_by=None,
                    )
                )
        except Exception:
            pass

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
                site_id=f.site_id or insp.site_id,
                media_id=f.media_id,
                rule_id=f.rule_id,
                rule_name=rule_name,
                status=f.status,
                evidence_ids=f.evidence_ids or [],
                reasoning=f.reasoning,
                severity=f.severity,
                media_metadata=DetectionService.build_media_provenance(
                    media_by_id[f.media_id], site_id=f.site_id or insp.site_id
                )
                if f.media_id and f.media_id in media_by_id
                else None,
            )
            for f, rule_name in finding_records
        ]

        inspection_summary = cls._serialize_list_item(
            insp, site_name=site_name, media=media_items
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
        """Create a new inspection session / assigned task and notify the assigned inspector."""
        site = db.query(Site).filter(Site.id == payload.site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{payload.site_id}' not found.")

        verify_site_access(payload.site_id, current_user, db)

        assignee: Optional[User] = None
        if payload.assigned_to_user_id is not None:
            assignee = (
                db.query(User)
                .filter(User.id == payload.assigned_to_user_id, User.is_active.is_(True))
                .first()
            )
            if assignee is None:
                raise NotFoundError(
                    message=f"Assigned user '{payload.assigned_to_user_id}' not found or inactive."
                )
            caller_comp = _resolve_user_company_id(db, current_user)
            assignee_comp = _resolve_user_company_id(db, assignee)
            if caller_comp is not None and assignee_comp is not None and assignee_comp != caller_comp:
                raise ForbiddenError(
                    message="Access denied: cannot assign task to a user from another company."
                )

        inspection = Inspection(
            site_id=payload.site_id,
            user_id=current_user.id,
            assigned_to_user_id=payload.assigned_to_user_id,
            assigned_by_user_id=current_user.id,
            due_date=payload.due_date,
            status="pending",
            summary=payload.summary,
        )
        db.add(inspection)
        db.commit()
        db.refresh(inspection)

        if assignee is not None and assignee.id != current_user.id:
            try:
                from app.services.notification_service import NotificationService

                NotificationService.notify_task_assigned(
                    db,
                    inspection,
                    assignee,
                    assigner=current_user,
                    site_name=site.name,
                )
            except Exception:
                pass

        return cls._serialize_list_item(inspection, site_name=site.name)

    @classmethod
    def update_inspection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
        payload: InspectionUpdate,
    ) -> InspectionListItem:
        """Update an inspection session within the manager's isolated scope."""
        insp_row = (
            db.query(Inspection, Site.name.label("site_name"))
            .join(Site, Site.id == Inspection.site_id)
            .filter(Inspection.id == inspection_id, Inspection.is_active.is_(True))
            .first()
        )
        if not insp_row:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        inspection, resolved_site_name = insp_row
        verify_inspection_access(db, inspection, current_user)

        fields_set = getattr(payload, "model_fields_set", set())

        if "site_id" in fields_set and payload.site_id is not None and payload.site_id != inspection.site_id:
            target_site = db.query(Site).filter(Site.id == payload.site_id).first()
            if not target_site:
                raise NotFoundError(message=f"Site '{payload.site_id}' not found.")
            verify_site_access(payload.site_id, current_user, db)
            inspection.site_id = payload.site_id
            resolved_site_name = target_site.name

        prev_assignee_id = getattr(inspection, "assigned_to_user_id", None)
        new_assignee: Optional[User] = None
        if "assigned_to_user_id" in fields_set:
            if payload.assigned_to_user_id is None:
                inspection.assigned_to_user_id = None
            else:
                new_assignee = (
                    db.query(User)
                    .filter(User.id == payload.assigned_to_user_id, User.is_active.is_(True))
                    .first()
                )
                if new_assignee is None:
                    raise NotFoundError(
                        message=f"Assigned user '{payload.assigned_to_user_id}' not found or inactive."
                    )
                caller_comp = _resolve_user_company_id(db, current_user)
                assignee_comp = _resolve_user_company_id(db, new_assignee)
                if caller_comp is not None and assignee_comp is not None and assignee_comp != caller_comp:
                    raise ForbiddenError(
                        message="Access denied: cannot assign task to a user from another company."
                    )
                inspection.assigned_to_user_id = payload.assigned_to_user_id
                if getattr(inspection, "assigned_by_user_id", None) is None:
                    inspection.assigned_by_user_id = current_user.id

        if "summary" in fields_set:
            inspection.summary = payload.summary

        if "due_date" in fields_set:
            inspection.due_date = payload.due_date

        if "comments" in fields_set:
            inspection.comments = payload.comments

        if "status" in fields_set and payload.status is not None:
            raw_st = payload.status.strip().lower().replace(" ", "_")
            status_aliases = {
                "scheduled": "pending",
                "pending": "pending",
                "in_progress": "in_progress",
                "processing": "in_progress",
                "under_review": "under_review",
                "submitted": "under_review",
                "review": "under_review",
                "completed": "completed",
            }
            if raw_st not in status_aliases:
                raise BadRequestError(
                    message=f"Unsupported status '{payload.status}'. Expected scheduled, in_progress, under_review, or completed."
                )
            inspection.status = status_aliases[raw_st]

        db.commit()
        db.refresh(inspection)

        if (
            new_assignee is not None
            and new_assignee.id != current_user.id
            and new_assignee.id != prev_assignee_id
        ):
            try:
                from app.services.notification_service import NotificationService

                NotificationService.notify_task_assigned(
                    db,
                    inspection,
                    new_assignee,
                    assigner=current_user,
                    site_name=resolved_site_name,
                )
            except Exception:
                pass

        return cls._serialize_list_item(inspection, site_name=resolved_site_name)

    @classmethod
    def submit_inspection_for_review(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
        *,
        notes: Optional[str] = None,
    ) -> InspectionListItem:
        """Mark an assigned inspection task as submitted for review and notify the assigner."""
        insp_row = (
            db.query(Inspection, Site.name.label("site_name"))
            .join(Site, Site.id == Inspection.site_id)
            .filter(Inspection.id == inspection_id, Inspection.is_active.is_(True))
            .first()
        )
        if not insp_row:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        inspection, site_name = insp_row
        verify_inspection_access(db, inspection, current_user)

        inspection.status = "under_review"
        if notes and notes.strip():
            inspection.comments = notes.strip()
        db.commit()
        db.refresh(inspection)

        try:
            from app.services.notification_service import NotificationService

            NotificationService.notify_task_submitted_for_review(
                db,
                inspection,
                actor=current_user,
                site_name=site_name,
                notes=notes,
            )
            NotificationService.notify_if_pending_review(db, inspection)
        except Exception:
            pass

        return cls._serialize_list_item(inspection, site_name=site_name)

    @classmethod
    def delete_inspection(
        cls, db: Session, inspection_id: uuid.UUID, current_user: Optional[User] = None
    ) -> dict:
        """Soft-delete an inspection while preserving its related records and files."""
        inspection = db.query(Inspection).filter(
            Inspection.id == inspection_id, Inspection.is_active.is_(True)
        ).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")
        if current_user is not None:
            verify_site_access(inspection.site_id, current_user, db)
        inspection.is_active = False
        media_ids = [str(row[0]) for row in db.query(Media.id).filter(Media.inspection_id == inspection_id).all()]
        db.query(Media).filter(Media.inspection_id == inspection_id).update(
            {Media.is_active: False}, synchronize_session=False
        )
        if media_ids:
            from sqlalchemy import text
            for media_id in media_ids:
                db.execute(text("UPDATE document SET is_active = false WHERE doc_id = :id"), {"id": media_id})
                db.execute(text("UPDATE document_chunks SET is_active = false WHERE doc_id = :id"), {"id": media_id})
        db.commit()
        return {
            "success": True,
            "deleted_id": str(inspection_id),
            "is_active": False,
            "soft_deleted": True,
            "message": f"Inspection '{inspection_id}' was archived; its records and files were preserved.",
        }

    @staticmethod
    def recompute_pass_rate(
        db: Session,
        inspection: Inspection,
        *,
        default_clean_rate: Optional[float] = None,
    ) -> Optional[float]:
        """Recompute inspection.pass_rate from all persisted Finding rows for the inspection."""
        db.flush()
        findings = db.query(Finding).filter(Finding.inspection_id == inspection.id).all()
        if findings:
            failed = sum(1 for f in findings if (f.status or "").lower() == "fail")
            inspection.pass_rate = round(((len(findings) - failed) / len(findings)) * 100.0, 1)
        elif default_clean_rate is not None:
            inspection.pass_rate = float(default_clean_rate)
        return inspection.pass_rate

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
        verify_inspection_access(db, inspection, current_user)

        if inspection.pass_rate is None:
            cls.recompute_pass_rate(db, inspection)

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

        if (current_user.role or "").strip().lower() in (
            "admin",
            "super_admin",
            "manager",
            "supervisor",
        ):
            try:
                has_dets = (
                    db.query(Detection.id)
                    .join(Media, Media.id == Detection.media_id)
                    .filter(Media.inspection_id == inspection.id)
                    .first()
                    is not None
                )
                if has_dets:
                    from app.schemas.detection_report import DetectionAgentReportRunRequest
                    from app.services.detection_report_service import DetectionReportService

                    DetectionReportService.generate_agent_reports_for_inspection(
                        db,
                        inspection.id,
                        current_user,
                        DetectionAgentReportRunRequest(export_pdf=True, force=False),
                    )
            except Exception:
                db.rollback()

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
