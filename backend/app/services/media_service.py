import base64
from datetime import datetime, time as dt_time, timezone
import inspect
import logging
from pathlib import Path
import socket
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
import uuid
from fastapi import UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.api.deps import _resolve_user_company_id, get_accessible_site_ids, verify_site_access
from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.inspections_media import Inspection, Job, Media
from app.models.users_sites import Site, User
from app.schemas.media import MediaBatchUploadResponse, MediaResponse
from app.services.quality_gate_service import FLAGGED_QUALITY_STATES, QualityGateService
from app.services.storage_service import storage_service

settings = get_settings()
logger = logging.getLogger("app.media")

_LOCAL_MEDIA_RUN_LOCK = threading.Lock()
_LOCAL_MEDIA_THREADS_LOCK = threading.Lock()
_LOCAL_MEDIA_THREADS: Set[Any] = set()


def wait_for_local_media_jobs(timeout: float = 120.0) -> None:
    """Wait for any in-flight local fallback media worker threads to finish."""
    deadline = time.monotonic() + max(0.1, timeout)
    while True:
        with _LOCAL_MEDIA_THREADS_LOCK:
            pending = [t for t in _LOCAL_MEDIA_THREADS if hasattr(t, "is_alive") and t.is_alive()]
        if not pending:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        for thread_obj in pending:
            if hasattr(thread_obj, "join"):
                thread_obj.join(timeout=max(0.05, min(remaining, 5.0)))


class MediaService:
    """Business service orchestrating media uploads, metadata storage in PostgreSQL, file serving, and deletions."""

    @staticmethod
    def _resolve_company_id(db: Session, site_id, current_user) -> Optional[uuid.UUID]:
        """Company owning the upload: the caller's company, else the site's company."""
        company_id = getattr(current_user, "company_id", None)
        if company_id is not None:
            return company_id
        if site_id is not None:
            return db.query(Site.company_id).filter(Site.id == site_id).scalar()
        return None

    @staticmethod
    def _build_media_response(
        media: Media,
        detection_summary: Optional[Dict[str, Any]] = None,
        ocr_summary: Optional[Dict[str, Any]] = None,
        check_annotated: bool = True,
        fallback_site_id: Optional[uuid.UUID] = None,
    ) -> MediaResponse:
        """Helper to construct MediaResponse with full download URL and traceability fields."""
        download_url = f"{settings.API_V1_PREFIX}/media/{media.id}/download"
        metadata_dict = media.metadata_json if isinstance(media.metadata_json, dict) else {}
        is_annotated = media.is_annotated if check_annotated else False
        annotated_path = media.annotated_path if check_annotated else None
        site_val = media.site_id
        if site_val is None and metadata_dict.get("site_id"):
            try:
                site_val = uuid.UUID(str(metadata_dict["site_id"]))
            except ValueError:
                site_val = None
        if site_val is None:
            site_val = fallback_site_id
        return MediaResponse(
            id=media.id,
            inspection_id=media.inspection_id,
            chat_message_id=getattr(media, "chat_message_id", None),
            source=getattr(media, "source", None) or "inspections",
            site_id=site_val,
            uploaded_by=media.uploaded_by,
            type=media.type,
            path=media.path,
            filename=media.filename,
            mime_type=media.mime_type,
            file_size_bytes=media.file_size_bytes or 0,
            metadata=metadata_dict,
            quality_flag=str(metadata_dict.get("quality_flag") or getattr(media, "quality_flag", None) or "passed"),
            quality_reason=metadata_dict.get("quality_reason") or getattr(media, "quality_reason", None),
            is_annotated=is_annotated,
            annotated_path=annotated_path,
            annotated_url=(
                f"{settings.API_V1_PREFIX}/media/{media.id}/annotated"
                if is_annotated and annotated_path
                else None
            ),
            download_url=download_url,
            created_at=media.created_at,
            detection_summary=detection_summary,
            ocr_summary=ocr_summary,
        )

    @staticmethod
    def _is_redis_reachable(broker_url: str, timeout: float = 0.1) -> bool:
        """Fast TCP check so offline Redis never stalls Kombu/Celery inspection."""
        try:
            parsed = urlparse(broker_url or "")
            host = parsed.hostname or "localhost"
            port = parsed.port or 6379
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    @classmethod
    def _enqueue_image_job(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        media_ids: List[str],
        user_id: str,
    ) -> Optional[Job]:
        """Create a Neon Job record and dispatch the image batch to Redis/Celery."""
        if not media_ids:
            return None

        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        job_id = uuid.uuid4()
        try:
            parsed_user_id = uuid.UUID(str(user_id)) if user_id else None
        except Exception:
            parsed_user_id = None
        job = Job(
            id=job_id,
            inspection_id=inspection_id,
            site_id=inspection.site_id if inspection else None,
            user_id=parsed_user_id,
            job_type="vision_ocr_batch",
            status="queued",
            progress=0,
            current_stage=f"queued_{len(media_ids)}_images_for_celery",
        )
        setattr(job, "_cached_id", str(job_id))
        setattr(job, "_cached_status", "queued")
        db.add(job)
        if inspection:
            inspection.job_id = str(job_id)
        db.commit()

        try:
            from app.workers.celery_app import celery_app
            from app.workers.image_tasks import process_image_batch_task

            if not cls._is_redis_reachable(getattr(settings, "CELERY_BROKER_URL", "redis://localhost:6379/0")):
                raise RuntimeError("Redis broker unreachable")

            active_workers = celery_app.control.inspect(timeout=0.5).ping()
            if not active_workers:
                raise RuntimeError("No active Celery workers connected to Redis")

            process_image_batch_task.delay(str(job_id), media_ids, user_id)
        except Exception as exc:
            import logging
            import threading as _threading
            from app.workers.image_tasks import process_image_batch_task

            logging.getLogger("app.media").warning(
                f"Celery/Redis dispatch unavailable ({exc}); running batch job {job_id} in background thread."
            )

            def _run_after_http_flush() -> None:
                # Yield briefly so FastAPI flushes the 201 response before worker imports contend for the GIL.
                try:
                    time.sleep(0.02)
                    with _LOCAL_MEDIA_RUN_LOCK:
                        process_image_batch_task.run(str(job_id), media_ids, user_id)
                finally:
                    current = _threading.current_thread()
                    with _LOCAL_MEDIA_THREADS_LOCK:
                        _LOCAL_MEDIA_THREADS.discard(current)

            worker_thread = _threading.Thread(
                target=_run_after_http_flush,
                daemon=True,
            )
            if isinstance(worker_thread, _threading.Thread):
                with _LOCAL_MEDIA_THREADS_LOCK:
                    _LOCAL_MEDIA_THREADS.add(worker_thread)
            worker_thread.start()

        return job

    @classmethod
    def upload_media(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        file: UploadFile,
        current_user: User,
        auto_process: bool = True,
        enqueue_async: bool = False,
        capture_metadata: Optional[Dict[str, Any]] = None,
    ) -> MediaResponse:
        """Validate site access, stream file to storage, persist media record with metadata, and process."""
        # 1. Verify inspection existence
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(
                message=f"Inspection {inspection_id} not found.",
                detail={"inspection_id": str(inspection_id)},
            )

        # 2. Enforce site access boundary
        verify_site_access(inspection.site_id, current_user, db)

        merged_capture = dict(capture_metadata or {})
        merged_capture["site_id"] = str(inspection.site_id)
        merged_capture["uploaded_by"] = str(current_user.id)
        _company_id = cls._resolve_company_id(db, inspection.site_id, current_user)
        if _company_id is not None:
            merged_capture["company_id"] = str(_company_id)

        # 3. Stream file to storage (local + MinIO) with EXIF/capture metadata
        saved_file = storage_service.save_file_stream(
            file, inspection_id, capture_metadata=merged_capture
        )

        # 3b. Run M1.5 Quality Gate (corrupt, blurry, too_dark, duplicate)
        abs_saved_path = storage_service.get_absolute_path(saved_file["relative_path"])
        quality_res = QualityGateService.evaluate_uploaded_file(
            db,
            file_path=abs_saved_path,
            media_type=saved_file["media_type"],
            file_size_bytes=saved_file["file_size_bytes"] or 0,
            sha256=saved_file["metadata"].get("sha256"),
            inspection_id=inspection_id,
            site_id=inspection.site_id,
        )
        saved_file["metadata"]["quality_flag"] = quality_res["quality_flag"]
        if quality_res["quality_reason"]:
            saved_file["metadata"]["quality_reason"] = quality_res["quality_reason"]
        if quality_res.get("quality_metrics"):
            saved_file["metadata"]["quality_metrics"] = quality_res["quality_metrics"]
        if quality_res.get("duplicate_of_media_id"):
            saved_file["metadata"]["duplicate_of_media_id"] = quality_res["duplicate_of_media_id"]
        inline_preview_b64 = storage_service.build_inline_preview_b64(
            abs_saved_path, saved_file["media_type"]
        )
        if inline_preview_b64:
            saved_file["metadata"]["inline_preview_jpeg_b64"] = inline_preview_b64

        # 4. Save Media + Job in ONE database commit when enqueue_async=True (returns <2s)
        media_id = uuid.uuid4()
        now_utc = datetime.now(timezone.utc)
        saved_file["metadata"]["source"] = "inspections"
        media = Media(
            id=media_id,
            inspection_id=inspection_id,
            site_id=inspection.site_id,
            source="inspections",
            type=saved_file["media_type"],
            path=saved_file["relative_path"],
            filename=saved_file["filename"],
            mime_type=saved_file["mime_type"],
            file_size_bytes=saved_file["file_size_bytes"],
            uploaded_by=current_user.id,
            metadata_json=saved_file["metadata"],
            quality_flag=quality_res["quality_flag"],
            created_at=now_utc,
        )
        db.add(media)
        from app.services.audit_service import AuditService
        AuditService.record_event(
            db,
            "media_uploaded",
            actor=current_user,
            site_id=inspection.site_id,
            target_type="media",
            target_id=media_id,
            details={
                "media_type": saved_file["media_type"],
                "filename": saved_file["filename"],
                "file_size_bytes": saved_file["file_size_bytes"] or 0,
            },
        )
        detection_summary: Optional[Dict[str, Any]] = None
        ocr_summary: Optional[Dict[str, Any]] = None

        if quality_res["is_flagged"]:
            db.commit()
            return MediaResponse(
                id=media_id,
                inspection_id=inspection_id,
                site_id=inspection.site_id,
                uploaded_by=current_user.id,
                type=saved_file["media_type"],
                path=saved_file["relative_path"],
                filename=saved_file["filename"],
                mime_type=saved_file["mime_type"],
                file_size_bytes=saved_file["file_size_bytes"] or 0,
                metadata=dict(saved_file["metadata"]),
                quality_flag=quality_res["quality_flag"],
                quality_reason=quality_res["quality_reason"],
                is_annotated=False,
                annotated_path=None,
                download_url=f"{settings.API_V1_PREFIX}/media/{media_id}/download",
                created_at=now_utc,
                detection_summary=None,
                ocr_summary=None,
            )

        if auto_process and enqueue_async:
            job = cls._enqueue_image_job(
                db=db,
                inspection_id=inspection_id,
                media_ids=[str(media_id)],
                user_id=str(current_user.id),
            )
            if job:
                job_id_str = getattr(job, "_cached_id", None) or str(job.id)
                job_status = getattr(job, "_cached_status", None) or job.status
                ocr_summary = {"job_id": job_id_str, "status": job_status}
            else:
                db.commit()

            return MediaResponse(
                id=media_id,
                inspection_id=inspection_id,
                site_id=inspection.site_id,
                uploaded_by=current_user.id,
                type=saved_file["media_type"],
                path=saved_file["relative_path"],
                filename=saved_file["filename"],
                mime_type=saved_file["mime_type"],
                file_size_bytes=saved_file["file_size_bytes"] or 0,
                metadata=dict(saved_file["metadata"]),
                quality_flag=quality_res["quality_flag"],
                quality_reason=quality_res["quality_reason"],
                is_annotated=False,
                annotated_path=None,
                download_url=f"{settings.API_V1_PREFIX}/media/{media_id}/download",
                created_at=now_utc,
                detection_summary=None,
                ocr_summary=ocr_summary,
            )

        db.commit()
        db.refresh(media)

        # 5. Inline processing when enqueue_async=False
        if auto_process and media.type == "doc":
            try:
                from app.services.document_ingestion_service import DocumentIngestionService

                doc_res = DocumentIngestionService.ingest_media_document(
                    db=db,
                    media=media,
                    site_id=inspection.site_id,
                )
                db.refresh(media)
                ocr_summary = doc_res
            except Exception as exc:
                import logging
                logging.getLogger("app.media").error(
                    f"Auto document ingestion failed for media {media.id}: {exc}", exc_info=True
                )
        elif auto_process and media.type in ("image", "video"):
            try:
                from app.workers.image_tasks import run_single_media_pipeline

                res = run_single_media_pipeline(db=db, media_id=media.id, current_user=current_user)
                db.refresh(media)
                detection_summary = res.get("detection_summary") or (
                    {
                        "model_version": "yolo_sitesense_best2",
                        "total_detections": res.get("total_detections", 0),
                        "class_counts": res.get("class_counts", {}),
                        "violations_detected": res.get("violations_detected", 0),
                        "annotated_media_url": res.get("annotated_media_url"),
                    }
                    if media.type == "video"
                    else None
                )
                ocr_summary = res.get("ocr_summary") or (
                    {"ocr_reports_count": res.get("ocr_reports_count", 0)}
                    if media.type == "video"
                    else None
                )
            except Exception as exc:
                import logging
                logging.getLogger("app.media").error(
                    f"Auto YOLO+OCR pipeline failed for media {media.id}: {exc}", exc_info=True
                )

        return cls._build_media_response(
            media,
            detection_summary=detection_summary,
            ocr_summary=ocr_summary,
            check_annotated=auto_process and media.type in ("image", "video"),
        )

    @classmethod
    def upload_batch(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        files: List[UploadFile],
        current_user: User,
        capture_metadata: Optional[Dict[str, Any]] = None,
    ) -> MediaBatchUploadResponse:
        """Batch upload up to 15-20+ media files using a single batch DB commit and background processing."""
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(
                message=f"Inspection {inspection_id} not found.",
                detail={"inspection_id": str(inspection_id)},
            )

        site_id = inspection.site_id
        verify_site_access(site_id, current_user, db)

        active_settings = get_settings()
        max_batch = int(getattr(active_settings, "MAX_BATCH_UPLOAD_FILES", 25))
        if len(files) > max_batch:
            from app.core.exceptions import TooManyRequestsError

            raise TooManyRequestsError(
                message=(
                    f"Batch upload limit exceeded: maximum {max_batch} files allowed per request "
                    f"(received {len(files)})."
                ),
                detail={
                    "limit_type": "batch_size",
                    "max_files": max_batch,
                    "received_files": len(files),
                },
                headers={"Retry-After": "60", "X-Batch-Limit": str(max_batch)},
            )

        if len(files) > 1:
            from app.services.rate_limit_service import RateLimitService

            RateLimitService.consume_extra_daily_quota(
                user_key=f"user:{current_user.id}",
                quota_bucket="upload",
                daily_quota=int(active_settings.QUOTA_DAILY_UPLOAD_FILES_PER_USER),
                units=len(files) - 1,
                endpoint_label="POST /media/batch-upload",
            )

        merged_capture = dict(capture_metadata or {})
        merged_capture["site_id"] = str(site_id)
        merged_capture["uploaded_by"] = str(current_user.id)
        _company_id = cls._resolve_company_id(db, site_id, current_user)
        if _company_id is not None:
            merged_capture["company_id"] = str(_company_id)

        uploaded: List[MediaResponse] = []
        image_media_ids: List[str] = []
        doc_ids: List[uuid.UUID] = []
        errors: List[Dict[str, Any]] = []
        flagged: List[Dict[str, Any]] = []
        media_objs: List[Media] = []
        eligible_media_ids: List[str] = []
        site_hash_map = QualityGateService.load_site_hash_map(
            db, site_id=site_id, inspection_id=inspection_id
        )
        batch_seen_hashes: Dict[str, Tuple[str, str]] = {}
        now_utc = datetime.now(timezone.utc)

        # 1. Stream, validate, and run quality gate on every file before queuing AI processing
        for file in files:
            try:
                saved_file = storage_service.save_file_stream(
                    file, inspection_id, capture_metadata=merged_capture
                )
                abs_saved_path = storage_service.get_absolute_path(saved_file["relative_path"])
                file_sha256 = saved_file["metadata"].get("sha256")
                quality_res = QualityGateService.evaluate_uploaded_file(
                    db,
                    file_path=abs_saved_path,
                    media_type=saved_file["media_type"],
                    file_size_bytes=saved_file["file_size_bytes"] or 0,
                    sha256=file_sha256,
                    inspection_id=inspection_id,
                    site_id=site_id,
                    batch_seen_hashes=batch_seen_hashes,
                    preloaded_hash_map=site_hash_map,
                )
                saved_file["metadata"]["quality_flag"] = quality_res["quality_flag"]
                if quality_res["quality_reason"]:
                    saved_file["metadata"]["quality_reason"] = quality_res["quality_reason"]
                if quality_res.get("quality_metrics"):
                    saved_file["metadata"]["quality_metrics"] = quality_res["quality_metrics"]
                if quality_res.get("duplicate_of_media_id"):
                    saved_file["metadata"]["duplicate_of_media_id"] = quality_res["duplicate_of_media_id"]
                inline_preview_b64 = storage_service.build_inline_preview_b64(
                    abs_saved_path, saved_file["media_type"]
                )
                if inline_preview_b64:
                    saved_file["metadata"]["inline_preview_jpeg_b64"] = inline_preview_b64

                media_id = uuid.uuid4()
                if (
                    not quality_res["is_flagged"]
                    and file_sha256
                    and file_sha256 not in batch_seen_hashes
                ):
                    batch_seen_hashes[file_sha256] = (str(media_id), str(saved_file["filename"] or media_id))

                saved_file["metadata"]["source"] = "inspections"
                media = Media(
                    id=media_id,
                    inspection_id=inspection_id,
                    site_id=site_id,
                    source="inspections",
                    type=saved_file["media_type"],
                    path=saved_file["relative_path"],
                    filename=saved_file["filename"],
                    mime_type=saved_file["mime_type"],
                    file_size_bytes=saved_file["file_size_bytes"],
                    uploaded_by=current_user.id,
                    metadata_json=saved_file["metadata"],
                    quality_flag=quality_res["quality_flag"],
                    created_at=now_utc,
                )
                media_objs.append(media)
                uploaded.append(
                    MediaResponse(
                        id=media_id,
                        inspection_id=inspection_id,
                        site_id=site_id,
                        uploaded_by=current_user.id,
                        type=saved_file["media_type"],
                        path=saved_file["relative_path"],
                        filename=saved_file["filename"],
                        mime_type=saved_file["mime_type"],
                        file_size_bytes=saved_file["file_size_bytes"] or 0,
                        metadata=dict(saved_file["metadata"]),
                        quality_flag=quality_res["quality_flag"],
                        quality_reason=quality_res["quality_reason"],
                        is_annotated=False,
                        annotated_path=None,
                        download_url=f"{settings.API_V1_PREFIX}/media/{media_id}/download",
                        created_at=now_utc,
                        detection_summary=None,
                        ocr_summary=None,
                    )
                )
                if quality_res["is_flagged"]:
                    flagged.append({
                        "media_id": str(media_id),
                        "filename": saved_file["filename"],
                        "media_type": saved_file["media_type"],
                        "quality_flag": quality_res["quality_flag"],
                        "quality_reason": quality_res["quality_reason"],
                    })
                else:
                    eligible_media_ids.append(str(media_id))
                    if saved_file["media_type"] in ("image", "video"):
                        image_media_ids.append(str(media_id))
                    elif saved_file["media_type"] == "doc":
                        doc_ids.append(media_id)
            except Exception as e:
                errors.append({
                    "filename": file.filename,
                    "error": str(e),
                })

        # 2. Single atomic transaction for all Media rows + single background Job for non-flagged media
        job = None
        if media_objs:
            db.add_all(media_objs)
            from app.services.audit_service import AuditService
            for media_obj in media_objs:
                AuditService.record_event(
                    db,
                    "media_uploaded",
                    actor=current_user,
                    site_id=site_id,
                    target_type="media",
                    target_id=media_obj.id,
                    details={"media_type": media_obj.type, "filename": media_obj.filename, "file_size_bytes": media_obj.file_size_bytes or 0},
                )
            if eligible_media_ids:
                job = cls._enqueue_image_job(
                    db=db,
                    inspection_id=inspection_id,
                    media_ids=eligible_media_ids,
                    user_id=str(current_user.id),
                )
            if job is None:
                # Commit media rows cleanly when all items are flagged or _enqueue_image_job is mocked
                db.commit()

        job_id_str = (
            getattr(job, "_cached_id", None) or str(job.id)
            if job
            else None
        )
        job_status = (
            (getattr(job, "_cached_status", None) or job.status)
            if job
            else ("flagged" if flagged and not eligible_media_ids else ("completed" if uploaded else "failed"))
        )

        return MediaBatchUploadResponse(
            uploaded=uploaded,
            total_uploaded=len(uploaded),
            errors=errors,
            flagged_count=len(flagged),
            flagged=flagged,
            job_id=job_id_str,
            status=job_status,
        )

    @staticmethod
    def verify_media_access(db: Session, media: Media, current_user: User) -> Optional[uuid.UUID]:
        """Enforce site-scoped RBAC on any media item via its inspection or fallback media.site_id."""
        inspection = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        target_site_id = inspection.site_id if inspection else media.site_id
        if target_site_id is None:
            from app.models.computer_vision import Detection
            from app.models.knowledge_compliance import Finding

            det_site = (
                db.query(Detection.site_id)
                .filter(Detection.media_id == media.id, Detection.site_id.isnot(None))
                .first()
            )
            if det_site and det_site[0]:
                target_site_id = det_site[0]
            else:
                finding_site = (
                    db.query(Finding.site_id)
                    .filter(Finding.media_id == media.id, Finding.site_id.isnot(None))
                    .first()
                )
                if finding_site and finding_site[0]:
                    target_site_id = finding_site[0]
        if target_site_id is not None:
            verify_site_access(target_site_id, current_user, db)
            return target_site_id
        if media.uploaded_by == current_user.id:
            return None
        if (current_user.role or "").lower() == "super_admin":
            return None
        # Orphan media (no resolvable site) is owner-only, plus super_admin.
        raise ForbiddenError(
            message="Access denied: you are not authorized to access this media record.",
            detail={"media_id": str(media.id), "user_id": str(current_user.id)},
        )

    @classmethod
    def get_media(
        cls,
        db: Session,
        media_id: uuid.UUID,
        current_user: User,
    ) -> MediaResponse:
        """Retrieve media metadata by ID, checking access permissions."""
        media = db.query(Media).filter(Media.id == media_id, Media.is_active.is_(True)).first()
        if not media:
            raise NotFoundError(
                message=f"Media {media_id} not found.",
                detail={"media_id": str(media_id)},
            )

        site_val = cls.verify_media_access(db, media, current_user)
        return cls._build_media_response(media, fallback_site_id=site_val)

    @classmethod
    def get_file_response(
        cls,
        db: Session,
        media_id: uuid.UUID,
        current_user: User,
        annotated: bool = False,
    ) -> Response:
        """Stream original or annotated binary media from storage (with cross-host DB preview fallback)."""
        media = db.query(Media).filter(Media.id == media_id, Media.is_active.is_(True)).first()
        if not media:
            raise NotFoundError(
                message=f"Media {media_id} not found.",
                detail={"media_id": str(media_id)},
            )

        cls.verify_media_access(db, media, current_user)

        if annotated:
            annotated_rel = media.annotated_path
            if not annotated_rel:
                raise NotFoundError(
                    message=f"Annotated media is not available yet for media '{media_id}'.",
                    detail={"media_id": str(media_id)},
                )
            target_path_str = annotated_rel
            ext = Path(annotated_rel).suffix.lower() or ".jpg"
            stem = Path(media.filename or str(media_id)).stem
            filename = f"annotated_{stem}{ext}"
            media_type = (
                "video/mp4"
                if ext == ".mp4"
                else ("image/png" if ext == ".png" else "image/jpeg")
            )
        else:
            target_path_str = media.path
            filename = media.filename or "media_file"
            media_type = media.mime_type or "application/octet-stream"

        abs_path: Optional[Path] = None
        last_missing_err: Optional[BadRequestError] = None
        try:
            abs_path = storage_service.get_absolute_path(target_path_str)
        except BadRequestError as exc:
            last_missing_err = exc
            # Fallback if process CWD differed between repo root and backend/
            repo_root = Path(__file__).resolve().parents[4]
            backend_storage = (repo_root / "backend" / "media_storage").resolve()
            root_storage = (repo_root / "media_storage").resolve()
            if storage_service.base_dir in (root_storage, backend_storage):
                alt_root = backend_storage if storage_service.base_dir == root_storage else root_storage
                try:
                    clean_rel = str(target_path_str or "").replace("\\", "/").lstrip("/")
                    candidate = (alt_root / clean_rel).resolve()
                    candidate.relative_to(alt_root)
                    if candidate.exists() and candidate.is_file():
                        abs_path = candidate
                except Exception:
                    abs_path = None

        if abs_path is None:
            meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
            b64_key = "annotated_preview_jpeg_b64" if annotated else "inline_preview_jpeg_b64"
            raw_b64 = meta.get(b64_key)
            if isinstance(raw_b64, str) and raw_b64.strip():
                try:
                    raw_bytes = base64.b64decode(raw_b64)
                    stem = Path(media.filename or str(media_id)).stem
                    dl_name = f"{'annotated_' if annotated else ''}{stem}.jpg"
                    return Response(
                        content=raw_bytes,
                        media_type="image/jpeg",
                        headers={"Content-Disposition": f'inline; filename="{dl_name}"'},
                    )
                except Exception:
                    pass
            if last_missing_err is not None:
                raise last_missing_err
            raise BadRequestError(
                message="Target media file does not exist on storage.",
                detail={"path": target_path_str},
            )

        if annotated and media_type == "video/mp4":
            try:
                from app.services.video_service import VideoService

                VideoService.ensure_browser_playable_mp4(abs_path, relative_path=target_path_str)
            except Exception as exc:
                logger.warning(f"Annotated MP4 compatibility check failed for media '{media_id}': {exc}")

        return FileResponse(
            path=str(abs_path),
            media_type=media_type,
            filename=filename,
        )

    @classmethod
    def list_media_for_inspection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
        media_type: Optional[str] = None,
    ) -> List[MediaResponse]:
        """List all media records for an inspection."""
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id, Inspection.is_active.is_(True)).first()
        if not inspection:
            raise NotFoundError(
                message=f"Inspection {inspection_id} not found.",
                detail={"inspection_id": str(inspection_id)},
            )

        verify_site_access(inspection.site_id, current_user, db)

        query = db.query(Media).filter(Media.inspection_id == inspection_id, Media.is_active.is_(True))
        if media_type:
            query = query.filter(Media.type == media_type.lower())

        records = query.order_by(Media.created_at.asc()).all()
        return [cls._build_media_response(m, fallback_site_id=inspection.site_id) for m in records]

    @staticmethod
    def _parse_date_bound(value: str, is_end: bool = False) -> datetime:
        """Parse an ISO date (YYYY-MM-DD) or full ISO datetime string into a UTC-aware datetime."""
        raw = (value or "").strip()
        try:
            if len(raw) == 10 and "T" not in raw and " " not in raw:
                d = datetime.strptime(raw, "%Y-%m-%d").date()
                t = dt_time.max if is_end else dt_time.min
                return datetime.combine(d, t).replace(tzinfo=timezone.utc)
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            raise BadRequestError(
                message=f"Invalid date/datetime filter '{value}'. Expected ISO format (e.g. YYYY-MM-DD).",
                detail={"value": value},
            )

    @classmethod
    def list_media(
        cls,
        db: Session,
        current_user: User,
        site_id: Optional[uuid.UUID] = None,
        inspection_id: Optional[uuid.UUID] = None,
        uploaded_by: Optional[uuid.UUID] = None,
        media_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[MediaResponse], int]:
        """Query media records filtered by site, date range, user, inspection, or type with RBAC."""
        query = db.query(Media).outerjoin(Inspection, Media.inspection_id == Inspection.id).filter(
            Media.is_active.is_(True), or_(Inspection.id.is_(None), Inspection.is_active.is_(True))
        )

        user_role = (current_user.role or "").lower()
        if site_id is not None:
            verify_site_access(site_id, current_user, db)
            query = query.filter(or_(Media.site_id == site_id, Inspection.site_id == site_id))
        elif user_role != "super_admin":
            # Scope every non-super_admin role (incl. admin/manager/supervisor)
            # to caller-accessible sites; unresolved privileged company fails closed.
            allowed_site_ids = get_accessible_site_ids(db, current_user) or []
            if user_role in ("admin", "manager", "supervisor") and _resolve_user_company_id(db, current_user) is None:
                allowed_site_ids = []
            own_chat_media = (Media.source == "chat_messages") & (Media.uploaded_by == current_user.id)
            if not allowed_site_ids:
                query = query.filter(own_chat_media)
            else:
                query = query.filter(
                    or_(
                        Media.site_id.in_(allowed_site_ids),
                        Inspection.site_id.in_(allowed_site_ids),
                        own_chat_media,
                    )
                )

        if inspection_id is not None:
            query = query.filter(Media.inspection_id == inspection_id)
        if uploaded_by is not None:
            query = query.filter(Media.uploaded_by == uploaded_by)
        if media_type:
            query = query.filter(Media.type == media_type.strip().lower())
        if start_date:
            query = query.filter(Media.created_at >= cls._parse_date_bound(start_date, is_end=False))
        if end_date:
            query = query.filter(Media.created_at <= cls._parse_date_bound(end_date, is_end=True))

        total = query.count()
        rows = (
            query.with_entities(Media, Inspection.site_id)
            .order_by(Media.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [
            cls._build_media_response(m, check_annotated=False, fallback_site_id=insp_site_id)
            for m, insp_site_id in rows
        ], total

    @classmethod
    def delete_media(
        cls,
        db: Session,
        media_id: uuid.UUID,
        current_user: User,
    ) -> bool:
        """Soft-delete media while preserving its database row and stored files."""
        media = db.query(Media).filter(Media.id == media_id, Media.is_active.is_(True)).first()
        if not media:
            raise NotFoundError(
                message=f"Media {media_id} not found.",
                detail={"media_id": str(media_id)},
            )

        user_role = (current_user.role or "").lower()
        # Always enforce site/owner access (incl. orphan media, which is
        # owner-or-super_admin only) — no blanket privileged cross-company delete.
        cls.verify_media_access(db, media, current_user)

        is_document = (media.type or "").lower() == "doc" or str(media.filename or "").lower().endswith(
            (".pdf", ".txt", ".md", ".csv", ".json")
        )
        if is_document and user_role not in ("admin", "super_admin"):
            raise ForbiddenError(
                message="Only Administrators can delete uploaded documents and their indexed chunks.",
                detail={"user_role": current_user.role, "media_id": str(media_id)},
            )

        inspection = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        if inspection:
            is_owner = inspection.user_id == current_user.id or media.uploaded_by == current_user.id
            if user_role not in ("admin", "manager", "super_admin") and not is_owner:
                raise ForbiddenError(
                    message="Only managers, admins, or the inspection author can delete media.",
                    detail={"user_role": current_user.role, "media_id": str(media_id)},
                )

        media.is_active = False
        if is_document:
            # Document ingestion uses the media UUID as doc_id. Archive its indexed
            # rows with the media row so it cannot keep appearing in policy search.
            from sqlalchemy import text

            media_doc_id = str(media.id)
            db.execute(
                text("UPDATE document SET is_active = false WHERE doc_id = :doc_id AND is_active = true"),
                {"doc_id": media_doc_id},
            )
            db.execute(
                text("UPDATE document_chunks SET is_active = false WHERE doc_id = :doc_id AND is_active = true"),
                {"doc_id": media_doc_id},
            )
        db.commit()
        if is_document:
            from app.services.document_ingestion_service import DocumentIngestionService

            DocumentIngestionService._clear_retrieval_cache()
        return True
