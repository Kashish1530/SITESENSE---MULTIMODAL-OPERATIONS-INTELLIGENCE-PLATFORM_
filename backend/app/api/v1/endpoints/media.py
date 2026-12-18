from typing import List, Optional
import uuid
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.api.deps import (
    get_current_user,
    get_db,
    limit_upload_requests,
    require_field,
)
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.media import (
    MediaBatchUploadResponse,
    MediaResponse,
    MediaUploadResponse,
)
from app.services.media_service import MediaService
from app.schemas.detection import DetectionRunRequest, DetectionRunResponse
from app.services.detection_service import DetectionService

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[MediaResponse],
    summary="List & Filter Media by Site and Date Range",
    description="Queries uploaded media records filtered by site_id, date range (start_date..end_date), inspection_id, uploaded_by, and media_type.",
)
def list_media_files(
    site_id: Optional[uuid.UUID] = Query(None, description="Filter media by site UUID"),
    inspection_id: Optional[uuid.UUID] = Query(None, description="Filter media by inspection UUID"),
    uploaded_by: Optional[uuid.UUID] = Query(None, description="Filter media by uploader user UUID"),
    media_type: Optional[str] = Query(None, description="Filter by type: image | video | doc"),
    start_date: Optional[str] = Query(None, description="Inclusive start date/datetime (YYYY-MM-DD or ISO-8601)"),
    end_date: Optional[str] = Query(None, description="Inclusive end date/datetime (YYYY-MM-DD or ISO-8601)"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[MediaResponse]:
    """List media items filtered by site and date range."""
    items, total = MediaService.list_media(
        db=db,
        current_user=current_user,
        site_id=site_id,
        inspection_id=inspection_id,
        uploaded_by=uploaded_by,
        media_type=media_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/upload",
    response_model=MediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload Inspection Media File",
    description="Uploads a single photo, video, or document to an inspection session. Captures site, user, timestamp, device type, and EXIF/GPS coordinates.",
)
def upload_media_file(
    request: Request,
    inspection_id: uuid.UUID = Form(..., description="ID of the inspection session"),
    file: UploadFile = File(..., description="Binary media file (jpg, png, mp4, mov, pdf, docx, xlsx, txt)"),
    device_type: Optional[str] = Form(None, description="Capture device type (e.g. Mobile Field Device, Drone, Desktop)"),
    camera_id: Optional[str] = Form(None, description="Optional camera ID for zone configuration matching"),
    gps_latitude: Optional[float] = Form(None, description="Optional capture GPS latitude"),
    gps_longitude: Optional[float] = Form(None, description="Optional capture GPS longitude"),
    captured_at: Optional[str] = Form(None, description="Optional ISO-8601 capture timestamp"),
    current_user: User = Depends(require_field),
    _rate_limit: User = Depends(limit_upload_requests),
    db: Session = Depends(get_db),
) -> MediaUploadResponse:
    """Upload media file to inspection session and enqueue YOLO + OCR job."""
    capture_meta = {
        "device_type": device_type,
        "camera_id": camera_id.strip() if camera_id and camera_id.strip() else None,
        "gps_latitude": gps_latitude,
        "gps_longitude": gps_longitude,
        "captured_at": captured_at,
        "user_agent": request.headers.get("user-agent"),
    }
    media_res = MediaService.upload_media(
        db=db,
        inspection_id=inspection_id,
        file=file,
        current_user=current_user,
        auto_process=True,
        enqueue_async=True,
        capture_metadata=capture_meta,
    )
    job_id = (media_res.ocr_summary or {}).get("job_id")
    if media_res.quality_flag and media_res.quality_flag != "passed":
        msg = f"File '{media_res.filename}' flagged by quality gate ({media_res.quality_flag}): {media_res.quality_reason}"
    else:
        msg = f"File '{media_res.filename}' uploaded and queued for YOLO + OCR processing."
    return MediaUploadResponse(
        media=media_res,
        message=msg,
        job_id=job_id,
    )


@router.post(
    "/batch-upload",
    response_model=MediaBatchUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Batch Upload Multiple Media Files",
    description="Uploads multiple photos, videos, or documents in a single multipart request with site, user, timestamp, device, and GPS metadata capture.",
)
def batch_upload_media_files(
    request: Request,
    inspection_id: uuid.UUID = Form(..., description="ID of the inspection session"),
    files: List[UploadFile] = File(..., description="List of binary files to upload"),
    device_type: Optional[str] = Form(None, description="Optional capture device type"),
    camera_id: Optional[str] = Form(None, description="Optional camera ID for zone configuration matching"),
    gps_latitude: Optional[float] = Form(None, description="Optional capture GPS latitude"),
    gps_longitude: Optional[float] = Form(None, description="Optional capture GPS longitude"),
    captured_at: Optional[str] = Form(None, description="Optional ISO-8601 capture timestamp"),
    current_user: User = Depends(require_field),
    _rate_limit: User = Depends(limit_upload_requests),
    db: Session = Depends(get_db),
) -> MediaBatchUploadResponse:
    """Batch upload multiple media files."""
    capture_meta = {
        "device_type": device_type,
        "camera_id": camera_id.strip() if camera_id and camera_id.strip() else None,
        "gps_latitude": gps_latitude,
        "gps_longitude": gps_longitude,
        "captured_at": captured_at,
        "user_agent": request.headers.get("user-agent"),
    }
    return MediaService.upload_batch(
        db=db,
        inspection_id=inspection_id,
        files=files,
        current_user=current_user,
        capture_metadata=capture_meta,
    )


@router.get(
    "/{media_id}",
    response_model=MediaResponse,
    summary="Get Media Record Metadata",
    description="Retrieves metadata, storage path, dimensions, and download URL for an uploaded file.",
)
def get_media_metadata(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MediaResponse:
    """Retrieve media metadata."""
    return MediaService.get_media(db=db, media_id=media_id, current_user=current_user)


@router.get(
    "/{media_id}/download",
    response_class=FileResponse,
    summary="Download or Stream Media File",
    description="Streams original raw image, video, or document binary content from secure storage with appropriate Content-Type headers.",
)
def download_media_file(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Stream raw media file."""
    return MediaService.get_file_response(
        db=db,
        media_id=media_id,
        current_user=current_user,
        annotated=False,
    )


@router.get(
    "/{media_id}/file",
    response_class=FileResponse,
    include_in_schema=False,
)
def view_media_file_alias(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Alias for /download."""
    return MediaService.get_file_response(
        db=db,
        media_id=media_id,
        current_user=current_user,
        annotated=False,
    )


@router.get(
    "/{media_id}/annotated",
    response_class=FileResponse,
    summary="Download Annotated Media File",
    description="Streams the annotated image with rendered YOLO bounding boxes and clear-zone overlays, if available.",
)
def download_annotated_media(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Stream annotated media with bounding boxes."""
    return MediaService.get_file_response(
        db=db,
        media_id=media_id,
        current_user=current_user,
        annotated=True,
    )


@router.post(
    "/detect-direct",
    summary="Direct YOLO11s Detection on Uploaded Image File",
    description="Uploads an image, runs YOLO11s (best_3.pt) detection immediately, and returns real bounding boxes, counts, dimensions, and base64 annotated image.",
)
async def detect_direct_image(
    file: UploadFile = File(..., description="Image to analyze"),
    conf_threshold: Optional[float] = Query(None, ge=0.05, le=0.95),
    _current_user: User = Depends(require_field),
):
    """Direct inference on uploaded image file returning real bounding boxes and base64 annotated image."""
    content = await file.read()
    return DetectionService.detect_direct_file(
        file_bytes=content,
        filename=file.filename or "image.jpg",
        conf_threshold=conf_threshold,
    )


@router.post(
    "/{media_id}/detect",
    response_model=DetectionRunResponse,
    summary="Run YOLO Detection (best_3.pt + best_2.pt) on Media",
    description="Executes best_3.pt + best_2.pt safety object detection on the media file, renders bounding boxes, uploads annotated image to MinIO/local, and persists detections.",
)
def run_media_detection(
    media_id: uuid.UUID,
    payload: DetectionRunRequest = DetectionRunRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetectionRunResponse:
    """Run YOLO detection on this media asset."""
    result = DetectionService.detect_media(
        db=db,
        media_id=media_id,
        current_user=current_user,
        conf_threshold=payload.confidence_threshold,
        iou_threshold=payload.iou_threshold,
        save_annotated=payload.save_annotated,
    )
    return DetectionRunResponse(**result)


@router.post(
    "/{media_id}/ocr",
    summary="Run OCR Extraction on Annotated Media",
    description="Runs PaddleOCR + SiteIntelligenceExtractor on the YOLO-annotated image, saves JSON output, and persists to the 5 Neon OCR tables.",
)
def run_media_ocr(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Run OCR on the annotated image for this media record."""
    from app.models.inspections_media import Media
    from app.core.exceptions import NotFoundError
    from app.services.ocr_service import OCRService
    from app.services.storage_service import storage_service

    media = db.query(Media).filter(Media.id == media_id).first()
    if not media:
        raise NotFoundError(message=f"Media {media_id} not found.")
    MediaService.verify_media_access(db, media, current_user)

    target_rel = media.annotated_path or media.path
    abs_path = str(storage_service.get_absolute_path(target_rel))
    return OCRService.process_annotated_image(db=db, media=media, annotated_image_path=abs_path)


@router.get(
    "/{media_id}/ocr",
    summary="Get OCR JSON Report for Media",
    description="Retrieves the persisted OCR JSON report and table counts for a media item.",
)
def get_media_ocr(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Retrieve stored OCR JSON report for this media item."""
    import json as _json

    from app.models.inspections_media import Media
    from app.models.site_text_intelligence import SiteTextReport
    from app.core.exceptions import NotFoundError
    from app.services.storage_service import storage_service

    media = db.query(Media).filter(Media.id == media_id).first()
    if not media:
        raise NotFoundError(message=f"Media {media_id} not found.")
    MediaService.verify_media_access(db, media, current_user)

    meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
    report_id = meta.get("ocr_report_id")
    report = None
    if report_id:
        report = db.query(SiteTextReport).filter(SiteTextReport.report_id == uuid.UUID(str(report_id))).first()
    if not report:
        q = db.query(SiteTextReport).filter(SiteTextReport.inspection_id == str(media.inspection_id))
        if media.filename:
            by_name = q.filter(SiteTextReport.media_name.ilike(f"%{media.filename}%")).order_by(SiteTextReport.timestamp.desc()).first()
            report = by_name or q.order_by(SiteTextReport.timestamp.desc()).first()
        else:
            report = q.order_by(SiteTextReport.timestamp.desc()).first()
    if not report:
        raise NotFoundError(message=f"No OCR report found for media {media_id}.")

    # Merged OCR schema normalized to ocr_reports/ocr_entities only (the
    # SiteTextGenAIContext table was dropped); the full OCR JSON document is
    # stored as a file referenced by media metadata instead.
    ocr_json = None
    rel_json_path = meta.get("ocr_json_path")
    if rel_json_path:
        try:
            abs_json_path = storage_service.get_absolute_path(str(rel_json_path))
            with open(abs_json_path, "r", encoding="utf-8") as fh:
                ocr_json = _json.load(fh)
        except Exception:
            ocr_json = None
    return {
        "report_id": str(report.report_id),
        "media_id": str(media.id),
        "full_text": report.full_text,
        "processing_time_ms": getattr(report, "processing_time_ms", None),
        "ocr_json": ocr_json,
    }


@router.get(
    "/{media_id}/classification",
    summary="Get Obstacle Classification Result for Media",
    description="Retrieves persisted ResNet-50 obstacle vs no_obstacles classification records and JSON artifact path for a media item.",
)
def get_media_classification(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Retrieve stored obstacle classification records for this media item."""
    from app.models.computer_vision import ObstacleClassification
    from app.models.inspections_media import Media
    from app.core.exceptions import NotFoundError

    media = db.query(Media).filter(Media.id == media_id).first()
    if not media:
        raise NotFoundError(message=f"Media {media_id} not found.")
    MediaService.verify_media_access(db, media, current_user)

    rows = (
        db.query(ObstacleClassification)
        .filter(ObstacleClassification.media_id == media.id)
        .order_by(ObstacleClassification.frame_no.asc(), ObstacleClassification.created_at.desc())
        .all()
    )
    meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
    return {
        "media_id": str(media.id),
        "inspection_id": str(media.inspection_id),
        "classification_json_path": meta.get("classification_json_path"),
        "detection_json_path": meta.get("detection_json_path"),
        "summary": meta.get("obstacle_classification"),
        "records": [
            {
                "id": str(r.id),
                "predicted_class": r.predicted_class,
                "is_obstacle": r.is_obstacle,
                "confidence": r.confidence,
                "probabilities": r.probabilities,
                "frame_no": r.frame_no,
                "model_version": r.model_version,
                "json_path": r.json_path,
                "inference_time_ms": r.inference_time_ms,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.delete(
    "/{media_id}",
    summary="Delete Media File",
    description="Archives the media record by marking it inactive while preserving its row and stored files.",
)
def delete_media_file(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete media file and record."""
    MediaService.delete_media(db=db, media_id=media_id, current_user=current_user)
    return {
        "message": "Media archived successfully; its database row and stored files were preserved.",
        "media_id": str(media_id),
    }
