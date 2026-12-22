import logging
import uuid
from typing import Any, Dict, List

from fastapi.encoders import jsonable_encoder

from app.config.settings import get_settings
from app.core.tracing import log_flow_step
from app.db.session import SessionLocal
from app.models.base import ist_now
from app.models.inspections_media import Inspection, Job, Media
from app.models.users_sites import User
from app.api.deps import verify_site_access
from app.services.detection_service import DetectionService
from app.services.ocr_service import OCRService
from app.services.storage_service import storage_service
from app.workers.celery_app import celery_app

logger = logging.getLogger("app.workers.image_tasks")


def _validate_media_batch_scope(db, job: Job, user: User, media_ids: List[str]) -> None:
    """Reject malformed or cross-site batches before a worker touches any media."""
    if not media_ids:
        return

    if not job.inspection_id:
        raise ValueError("Media batch job must be linked to an inspection.")

    inspection = db.query(Inspection).filter(Inspection.id == job.inspection_id).first()
    if not inspection:
        raise ValueError(f"Inspection {job.inspection_id} for job {job.id} not found.")
    if job.site_id is not None and job.site_id != inspection.site_id:
        raise ValueError(
            f"Job {job.id} site does not match its inspection site."
        )

    try:
        requested_ids = [uuid.UUID(media_id) for media_id in media_ids]
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Media batch contains an invalid media ID.") from exc
    if len(requested_ids) != len(set(requested_ids)):
        raise ValueError("Media batch contains duplicate media IDs.")

    rows = db.query(Media).filter(Media.id.in_(requested_ids)).all()
    media_by_id = {media.id: media for media in rows}
    missing_ids = [media_id for media_id in requested_ids if media_id not in media_by_id]
    if missing_ids:
        raise ValueError(f"Media batch contains unknown media ID {missing_ids[0]}.")

    for media_id in requested_ids:
        media = media_by_id[media_id]
        if media.inspection_id != inspection.id:
            raise ValueError(
                f"Media {media.id} does not belong to job inspection {inspection.id}."
            )
        if media.site_id is not None and media.site_id != inspection.site_id:
            raise ValueError(
                f"Media {media.id} site does not match its inspection site."
            )

    # The worker uses the initiating caller's identity for downstream CV and
    # document operations, so enforce the same site boundary at the queue edge.
    verify_site_access(inspection.site_id, user, db)


def run_single_media_pipeline(
    db,
    media_id: uuid.UUID,
    current_user: User,
    progress_callback=None,
) -> Dict[str, Any]:
    """
    Execute the full pipeline for one uploaded image, video, or document:
    - Image: YOLO (best_3.pt + best_2.pt) -> annotated image -> MinIO + Neon -> OCR JSON -> 5 Neon OCR tables
    - Video: YOLO + Tracking + ZoneEngine -> annotated video + snapshots -> OCR JSON -> 5 Neon OCR tables
    - Doc: Text extraction + chunking + all-MiniLM-L6-v2 embeddings -> document & document_chunks
    """
    media = db.query(Media).filter(Media.id == media_id).first()
    if not media:
        raise ValueError(f"Media {media_id} not found")

    if current_user is not None:
        insp = (
            db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
            if media.inspection_id is not None
            else None
        )
        scoped_site_id = media.site_id or (insp.site_id if insp is not None else None)
        if scoped_site_id is not None:
            verify_site_access(scoped_site_id, current_user, db)

    from app.services.quality_gate_service import FLAGGED_QUALITY_STATES

    if (media.quality_flag or "passed") in FLAGGED_QUALITY_STATES:
        log_flow_step(
            "PIPELINE",
            "skipping AI analysis for quality-flagged media",
            level="warning",
            media_id=str(media.id),
            media_type=media.type,
            quality_flag=media.quality_flag,
        )
        logger.warning(
            f"Skipping AI analysis for quality-flagged media {media.id} ({media.quality_flag}): {media.quality_reason}"
        )
        return {
            "media_id": str(media.id),
            "filename": media.filename,
            "media_type": media.type,
            "skipped": True,
            "quality_flag": media.quality_flag,
            "quality_reason": media.quality_reason,
            "total_detections": 0,
            "ocr_reports_count": 0,
        }

    log_flow_step(
        "PIPELINE",
        "dispatching media pipeline",
        media_id=str(media.id),
        filename=media.filename,
        media_type=media.type,
    )
    if media.type == "video":
        from app.services.video_service import VideoService

        return VideoService.process_video(
            db=db,
            media_id=media.id,
            current_user=current_user,
            progress_callback=progress_callback,
        )

    if media.type == "doc":
        from app.services.document_ingestion_service import DocumentIngestionService

        resolved_site_id = media.site_id
        if resolved_site_id is None:
            insp = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
            resolved_site_id = insp.site_id if insp else None
        doc_res = DocumentIngestionService.ingest_media_document(
            db=db,
            media=media,
            site_id=resolved_site_id,
            run_cleanup=False,
            defer_refresh=True,
            is_new_media=True,
        )
        return {
            "media_id": str(media.id),
            "filename": media.filename,
            "media_type": "doc",
            "ocr_summary": doc_res,
        }

    return run_single_image_pipeline(db, media_id, current_user)


def run_single_image_pipeline(db, media_id: uuid.UUID, current_user: User) -> Dict[str, Any]:
    """
    Execute the full image pipeline for one uploaded image:
    1. YOLO detection (best_3.pt + best_2.pt) -> annotated image -> MinIO + Neon
    2. OCR extraction on annotated image -> JSON -> MinIO + 5 Neon OCR tables
    """
    media = db.query(Media).filter(Media.id == media_id).first()
    if not media:
        raise ValueError(f"Media {media_id} not found")

    if current_user is not None:
        insp = (
            db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
            if media.inspection_id is not None
            else None
        )
        scoped_site_id = media.site_id or (insp.site_id if insp is not None else None)
        if scoped_site_id is not None:
            verify_site_access(scoped_site_id, current_user, db)

    from app.services.quality_gate_service import FLAGGED_QUALITY_STATES

    if (media.quality_flag or "passed") in FLAGGED_QUALITY_STATES:
        log_flow_step(
            "PIPELINE",
            "skipping AI analysis for quality-flagged media",
            level="warning",
            media_id=str(media.id),
            media_type=media.type,
            quality_flag=media.quality_flag,
        )
        logger.warning(
            f"Skipping AI analysis for quality-flagged media {media.id} ({media.quality_flag}): {media.quality_reason}"
        )
        return {
            "media_id": str(media.id),
            "filename": media.filename,
            "media_type": media.type,
            "skipped": True,
            "quality_flag": media.quality_flag,
            "quality_reason": media.quality_reason,
            "total_detections": 0,
            "ocr_reports_count": 0,
        }

    active_settings = get_settings()
    det_res = DetectionService.detect_media(
        db=db,
        media_id=media.id,
        current_user=current_user,
        conf_threshold=active_settings.YOLO_CONFIDENCE_THRESHOLD,
        iou_threshold=active_settings.YOLO_IOU_THRESHOLD,
        save_annotated=True,
    )
    db.refresh(media)

    raw_dets = det_res.get("detections") or []
    serialized_dets = [
        jsonable_encoder(d.model_dump(mode="json") if hasattr(d, "model_dump") else dict(d))
        for d in raw_dets
    ]
    detection_summary = {
        "model_version": det_res.get("model_version"),
        "total_detections": det_res.get("total_detections", 0),
        "class_counts": det_res.get("class_counts", {}),
        "detections": serialized_dets,
        "violations_detected": det_res.get("violations_detected", 0),
        "annotated_media_url": det_res.get("annotated_media_url"),
        "inference_time_ms": det_res.get("inference_time_ms", 0.0),
        "obstacle_classification": det_res.get("obstacle_classification"),
        "detection_json_path": det_res.get("detection_json_path"),
        "classification_json_path": det_res.get("classification_json_path"),
    }

    annotated_abs_path = det_res.get("annotated_abs_path")
    if not annotated_abs_path and media.annotated_path:
        annotated_abs_path = str(storage_service.get_absolute_path(media.annotated_path))

    ocr_summary: Dict[str, Any] = {}
    if annotated_abs_path:
        inspection = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        resolved_site_uuid = media.site_id or (inspection.site_id if inspection else None)
        site_id_str = str(resolved_site_uuid) if resolved_site_uuid else "SITE-DEFAULT"
        ocr_res = OCRService.process_annotated_image(
            db=db,
            media=media,
            annotated_image_path=annotated_abs_path,
            site_id=site_id_str,
        )
        db.refresh(media)
        ocr_summary = {
            "report_id": ocr_res.get("report_id"),
            "json_path": ocr_res.get("json_path"),
            "full_text": ocr_res.get("full_text", ""),
            "entities_count": ocr_res.get("entities_count", 0),
            "review_queue_count": ocr_res.get("review_queue_count", 0),
            "compliance_checks_count": ocr_res.get("compliance_checks_count", 0),
        }

    return {
        "media_id": str(media.id),
        "filename": media.filename,
        "annotated_path": media.annotated_path,
        "detection_summary": detection_summary,
        "ocr_summary": ocr_summary,
    }


@celery_app.task(name="sitesense.process_image_batch", bind=True)
def process_image_batch_task(self, job_id: str, media_ids: List[str], user_id: str) -> Dict[str, Any]:
    """
    Celery background task to process a batch of uploaded images (e.g., 15-20 images):
    YOLO (best_3.pt + best_2.pt) -> Image Annotation -> MinIO -> OCR -> JSON -> Neon.
    Updates Job progress and status in Neon after each image.
    """
    db = SessionLocal()
    active_job_token = None
    try:
        from app.services.job_service import JobService

        job_uuid = uuid.UUID(job_id)
        user_uuid = uuid.UUID(user_id)
        active_job_token = JobService.set_active_job_id(job_uuid)

        job = db.query(Job).filter(Job.id == job_uuid).first()
        user = db.query(User).filter(User.id == user_uuid).first()
        if not job or not user:
            raise ValueError(f"Job ({job_id}) or User ({user_id}) not found")

        # Validate the entire batch before processing any item. This prevents a
        # malformed queue message from mixing media belonging to other sites.
        _validate_media_batch_scope(db, job, user, media_ids)

        total = len(media_ids)
        job.status = "processing"
        job.started_at = ist_now()
        job.progress = 5 if total > 0 else 100
        job.current_stage = f"ai_inference_0_of_{total}"
        db.commit()

        results: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        total_detections = 0
        total_ocr_reports = 0
        total_doc_chunks = 0
        any_doc_ingested = False

        if media_ids:
            media_uuids = [uuid.UUID(m) for m in media_ids]
            has_docs = (
                db.query(Media.id)
                .filter(Media.id.in_(media_uuids), Media.type == "doc")
                .first()
                is not None
            )
            if has_docs:
                from app.services.document_ingestion_service import DocumentIngestionService

                DocumentIngestionService.cleanup_expired_document_chunks(db)

        def _update_job_progress(pct: int, stage: str) -> None:
            j = db.query(Job).filter(Job.id == job_uuid).first()
            if j:
                j.progress = pct
                j.current_stage = stage
                db.commit()

        for idx, mid_str in enumerate(media_ids, start=1):
            try:
                cb = _update_job_progress if total == 1 else None
                item_res = run_single_media_pipeline(db, uuid.UUID(mid_str), user, progress_callback=cb)
                results.append(item_res)
                if item_res.get("media_type") == "video":
                    total_detections += item_res.get("total_detections", 0)
                    total_ocr_reports += item_res.get("ocr_reports_count", 0)
                elif item_res.get("media_type") == "doc":
                    doc_ocr = item_res.get("ocr_summary") or {}
                    total_doc_chunks += int(doc_ocr.get("chunks_created", 0) or 0)
                    if doc_ocr.get("ingested"):
                        any_doc_ingested = True
                else:
                    total_detections += item_res.get("detection_summary", {}).get("total_detections", 0)
                    if item_res.get("ocr_summary", {}).get("report_id"):
                        total_ocr_reports += 1
            except Exception as exc:
                logger.error(f"Batch item {mid_str} failed: {exc}", exc_info=True)
                db.rollback()
                errors.append({
                    "media_id": mid_str,
                    "error": str(exc),
                    "reason": getattr(exc, "reason", str(exc)),
                    "stage": getattr(exc, "stage", None),
                })

            job = db.query(Job).filter(Job.id == job_uuid).first()
            if job:
                job.progress = min(99, max(5, int((idx / max(1, total)) * 100)))
                job.current_stage = f"processed_{idx}_of_{total}"
                db.commit()

        if any_doc_ingested:
            try:
                from agentic.tools.search_policies import refresh_hybrid_search

                refresh_hybrid_search()
            except Exception:
                pass

        is_total_failure = len(results) == 0 and total > 0
        final_stage = "failed" if is_total_failure else (
            "completed_with_errors" if errors else "completed"
        )
        payload = {
            "stage": final_stage,
            "total_images": total,
            "processed_count": len(results),
            "failed_count": len(errors),
            "total_detections": total_detections,
            "total_ocr_reports": total_ocr_reports,
            "total_doc_chunks": total_doc_chunks,
            "items": results,
            "errors": errors,
        }
        payload = jsonable_encoder(payload)

        job = db.query(Job).filter(Job.id == job_uuid).first()
        if job:
            job.status = "failed" if is_total_failure else "completed"
            if not is_total_failure:
                job.progress = 100
            job.completed_at = ist_now()
            job.result_payload = payload
            job.current_stage = final_stage
            if errors:
                if len(errors) == 1 and is_total_failure:
                    job.error_message = errors[0]["error"]
                elif is_total_failure:
                    job.error_message = f"{len(errors)} of {total} items failed: {errors[0]['error']}"
                else:
                    job.error_message = f"{len(errors)} of {total} items failed: {errors[0]['error']}"
            db.commit()

        return payload
    except Exception as exc:
        logger.error(f"Celery batch task failed for job {job_id}: {exc}", exc_info=True)
        try:
            db.rollback()
            job = db.query(Job).filter(Job.id == uuid.UUID(job_id)).first()
            if job:
                job.status = "failed"
                job.current_stage = getattr(exc, "stage", None) or "failed"
                job.error_message = getattr(exc, "reason", None) or str(exc)
                job.completed_at = ist_now()
                db.commit()
        except Exception:
            pass
        raise
    finally:
        if active_job_token is not None:
            from app.services.job_service import JobService

            JobService.reset_active_job_id(active_job_token)
        db.close()
