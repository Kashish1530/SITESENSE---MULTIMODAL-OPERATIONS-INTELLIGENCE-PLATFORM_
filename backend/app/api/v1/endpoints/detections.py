from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db, limit_report_requests, require_report_generator
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.detection_report import (
    DetectionAgentReportItem,
    DetectionAgentReportRunRequest,
    DetectionReportResponse,
)
from app.schemas.inspections import DetectionItem
from app.services.detection_report_service import DetectionReportService
from app.services.detection_service import DetectionService

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[DetectionItem],
    summary="List Site-Scoped Detections",
    description="Queries computer vision object detections filtered by site_id, inspection_id, media_id, or class_name with strict site isolation.",
)
def list_detections(
    site_id: Optional[uuid.UUID] = Query(None, description="Filter detections by site UUID"),
    inspection_id: Optional[uuid.UUID] = Query(None, description="Filter detections by inspection UUID"),
    media_id: Optional[uuid.UUID] = Query(None, description="Filter detections by media UUID"),
    class_name: Optional[str] = Query(None, description="Filter by detected object class"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[DetectionItem]:
    """List detections with site-scoped access control."""
    items, total = DetectionService.list_detections(
        db,
        current_user=current_user,
        site_id=site_id,
        inspection_id=inspection_id,
        media_id=media_id,
        class_name=class_name,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{detection_id}/report",
    response_model=DetectionReportResponse,
    summary="Get Per-Detection Report",
    description="Retrieves the persisted compliance report, evidence references, policy reference, generation status, and agent trace for a single detection.",
)
def get_detection_report_by_id(
    detection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DetectionReportResponse:
    """Retrieve a single detection's compliance report directly by detection_id."""
    return DetectionReportService.get_detection_report_by_id(
        db=db,
        detection_id=detection_id,
        current_user=current_user,
    )


@router.post(
    "/{detection_id}/report",
    response_model=DetectionAgentReportItem,
    status_code=status.HTTP_201_CREATED,
    summary="Generate or Retry Per-Detection Report",
    description="Triggers or retries the agent workflow to generate and persist a compliance report for a single detection.",
)
def generate_detection_report_by_id(
    detection_id: uuid.UUID,
    payload: DetectionAgentReportRunRequest = DetectionAgentReportRunRequest(),
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> DetectionAgentReportItem:
    """Generate or retry a per-detection report directly by detection_id."""
    return DetectionReportService.generate_agent_report_for_detection_by_id(
        db=db,
        detection_id=detection_id,
        current_user=current_user,
        payload=payload,
    )
