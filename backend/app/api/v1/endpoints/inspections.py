from datetime import datetime
from typing import List, Optional
import uuid
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy.orm import Session
from app.api.deps import (
    RoleChecker,
    get_current_user,
    get_db,
    limit_report_requests,
    limit_upload_requests,
    require_admin,
    require_field,
    require_report_generator,
)
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.inspections import (
    InspectionCreate,
    InspectionDetailResponse,
    InspectionListItem,
    InspectionSubmitRequest,
    InspectionUpdate,
)
from app.schemas.media import MediaResponse, MediaUploadResponse
from app.services.inspection_service import InspectionService
from app.services.media_service import MediaService
from app.schemas.detection import DetectionRunRequest, InspectionDetectionRunResponse
from app.schemas.detection_report import (
    DetectionAgentReportItem,
    DetectionAgentReportRunRequest,
    DetectionReportResponse,
    InspectionDetectionAgentReportBatchResponse,
)
from app.services.detection_report_service import DetectionReportService
from app.services.detection_service import DetectionService

router = APIRouter()
require_manager_only = RoleChecker(["manager"], allow_admin_override=False)


@router.get(
    "",
    response_model=PaginatedResponse[InspectionListItem],
    summary="List and Filter Inspections",
    description="Lists inspection sessions with optional filtering by site_id, status, and date range.",
)
def list_inspections(
    site_id: Optional[uuid.UUID] = Query(None, description="Filter by site ID"),
    status: Optional[str] = Query(None, description="Filter by status (pending, processing, completed, failed)"),
    from_date: Optional[datetime] = Query(None, description="Start date filter (UTC)"),
    to_date: Optional[datetime] = Query(None, description="End date filter (UTC)"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[InspectionListItem]:
    """List inspection records with pagination and filters."""
    items, total = InspectionService.list_inspections(
        db,
        current_user,
        site_id=site_id,
        status=status,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{inspection_id}",
    response_model=InspectionDetailResponse,
    summary="Get Full Inspection with Evidence & Detections",
    description="Returns the inspection session together with all associated media, YOLO detections, document extractions, and compliance rule findings.",
)
def get_inspection(
    inspection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InspectionDetailResponse:
    """Retrieve full inspection details."""
    return InspectionService.get_inspection_detail(db, inspection_id, current_user)


@router.get(
    "/{inspection_id}/detections/{detection_id}/report",
    response_model=DetectionReportResponse,
    summary="Get Per-Detection Report",
    description="Returns the generated report for a single detection: observation, compliance interpretation, policy reference, recommendation, and linked evidence.",
)
def get_detection_report(
    inspection_id: uuid.UUID,
    detection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetectionReportResponse:
    """Retrieve the per-detection report (6.12)."""
    return DetectionReportService.get_detection_report(
        db, inspection_id, detection_id, current_user
    )


@router.post(
    "",
    response_model=InspectionListItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create New Inspection Session",
    description="Initializes a new inspection session for a site. Field users and Admins may create inspections.",
)
def create_inspection(
    payload: InspectionCreate,
    current_user: User = Depends(require_field),
    db: Session = Depends(get_db),
) -> InspectionListItem:
    """Create an inspection session."""
    return InspectionService.create_inspection(db, current_user, payload)


@router.patch(
    "/{inspection_id}",
    response_model=InspectionListItem,
    summary="Update Inspection Session (Manager Only)",
    description="Updates inspection metadata, site, assignee, due date, or status. Restricted to Managers within their company/team scope.",
)
def update_inspection(
    inspection_id: uuid.UUID,
    payload: InspectionUpdate,
    current_user: User = Depends(require_manager_only),
    db: Session = Depends(get_db),
) -> InspectionListItem:
    """Update an inspection session (Manager only)."""
    return InspectionService.update_inspection(db, inspection_id, current_user, payload)


@router.post(
    "/{inspection_id}/media",
    response_model=MediaUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload Media Directly to Inspection",
    description="Uploads photo, video, or PDF directly attached to this inspection session.",
)
def upload_inspection_media(
    request: Request,
    inspection_id: uuid.UUID,
    file: UploadFile = File(..., description="File to upload"),
    device_type: Optional[str] = Form(None, description="Capture device type"),
    camera_id: Optional[str] = Form(None, description="Optional camera ID for zone configuration matching"),
    gps_latitude: Optional[float] = Form(None, description="Optional capture GPS latitude"),
    gps_longitude: Optional[float] = Form(None, description="Optional capture GPS longitude"),
    captured_at: Optional[str] = Form(None, description="Optional ISO-8601 capture timestamp"),
    current_user: User = Depends(require_field),
    _rate_limit: User = Depends(limit_upload_requests),
    db: Session = Depends(get_db),
) -> MediaUploadResponse:
    """Upload media file to this inspection session."""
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
    msg = (
        f"File '{media_res.filename}' flagged by quality gate ({media_res.quality_flag}): {media_res.quality_reason}"
        if media_res.quality_flag and media_res.quality_flag != "passed"
        else f"File '{media_res.filename}' successfully uploaded and stored."
    )
    return MediaUploadResponse(
        media=media_res,
        message=msg,
        job_id=job_id,
    )


@router.get(
    "/{inspection_id}/media",
    response_model=List[MediaResponse],
    summary="List Media Attached to Inspection",
    description="Returns all media files and metadata for this inspection session.",
)
def list_inspection_media(
    inspection_id: uuid.UUID,
    type: Optional[str] = Query(None, description="Filter by type (image, video, doc)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[MediaResponse]:
    """List media items for this inspection."""
    return MediaService.list_media_for_inspection(
        db=db,
        inspection_id=inspection_id,
        current_user=current_user,
        media_type=type,
    )


@router.post(
    "/{inspection_id}/detect",
    response_model=InspectionDetectionRunResponse,
    summary="Run YOLO11s Detection on Entire Inspection Session",
    description="Batch runs YOLO11s (best_3.pt) safety detection across all media frames in this inspection, updates compliance pass rate, and logs findings.",
)
def run_inspection_detection(
    inspection_id: uuid.UUID,
    payload: DetectionRunRequest = DetectionRunRequest(),
    current_user: User = Depends(get_current_user),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> InspectionDetectionRunResponse:
    """Run YOLO detection across all media in this inspection session."""
    result = DetectionService.detect_inspection(
        db=db,
        inspection_id=inspection_id,
        current_user=current_user,
        conf_threshold=payload.confidence_threshold,
        iou_threshold=payload.iou_threshold,
    )
    return InspectionDetectionRunResponse(**result)


@router.post(
    "/{inspection_id}/submit",
    response_model=InspectionListItem,
    summary="Submit Assigned Inspection Task for Review",
    description="Marks an inspection task as under review and notifies the assigning manager/admin.",
)
def submit_inspection_for_review(
    inspection_id: uuid.UUID,
    payload: InspectionSubmitRequest = InspectionSubmitRequest(),
    current_user: User = Depends(require_field),
    db: Session = Depends(get_db),
) -> InspectionListItem:
    """Submit an assigned inspection task back to the assigner for review."""
    return InspectionService.submit_inspection_for_review(
        db,
        inspection_id=inspection_id,
        current_user=current_user,
        notes=payload.notes,
    )


@router.post(
    "/{inspection_id}/complete",
    response_model=InspectionListItem,
    summary="Complete Inspection & Notify Stakeholders",
    description="Marks an inspection session as completed and notifies owners/managers plus reviewers if low-confidence items await review.",
)
def complete_inspection(
    inspection_id: uuid.UUID,
    current_user: User = Depends(require_field),
    db: Session = Depends(get_db),
) -> InspectionListItem:
    """Complete an inspection session and dispatch Feature 5.5 notifications."""
    return InspectionService.complete_inspection(
        db=db,
        inspection_id=inspection_id,
        current_user=current_user,
    )


@router.post(
    "/{inspection_id}/detections/{detection_id}/report",
    response_model=DetectionAgentReportItem,
    status_code=status.HTTP_201_CREATED,
    summary="Generate Per-Detection Agent Report (Feature 4.12)",
    description="Triggers an agent run for an eligible detection, retrieves visual evidence and policy context, generates a detection report, and stores it linked to detection_id, inspection_id, and site_id.",
)
def generate_detection_agent_report(
    inspection_id: uuid.UUID,
    detection_id: uuid.UUID,
    payload: DetectionAgentReportRunRequest = DetectionAgentReportRunRequest(),
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> DetectionAgentReportItem:
    """Run the Feature 4.12 agent workflow for a single detection."""
    return DetectionReportService.generate_agent_report_for_detection(
        db=db,
        inspection_id=inspection_id,
        detection_id=detection_id,
        current_user=current_user,
        payload=payload,
    )


@router.post(
    "/{inspection_id}/detections/reports/generate",
    response_model=InspectionDetectionAgentReportBatchResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate Agent Reports For All Eligible Detections (Feature 4.12)",
    description="Triggers one dedicated agent run for every eligible detection in the inspection and stores each report linked to its detection_id, inspection_id, site_id, evidence, and policy reference.",
)
def generate_inspection_detection_reports(
    inspection_id: uuid.UUID,
    payload: DetectionAgentReportRunRequest = DetectionAgentReportRunRequest(),
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> InspectionDetectionAgentReportBatchResponse:
    """Run the Feature 4.12 per-detection agent workflow across all eligible detections in an inspection."""
    return DetectionReportService.generate_agent_reports_for_inspection(
        db=db,
        inspection_id=inspection_id,
        current_user=current_user,
        payload=payload,
    )


@router.delete(
    "/{inspection_id}",
    summary="Delete Inspection Session",
    description="Archives an inspection by marking it inactive while preserving its records and stored files. Restricted to Administrators.",
)
def delete_inspection(
    inspection_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Soft-delete an inspection and hide it from active records (Admin only)."""
    return InspectionService.delete_inspection(db=db, inspection_id=inspection_id, current_user=current_user)



