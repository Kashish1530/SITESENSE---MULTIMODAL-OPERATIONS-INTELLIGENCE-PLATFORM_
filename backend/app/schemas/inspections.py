from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class DetectionItem(BaseModel):
    id: uuid.UUID
    media_id: uuid.UUID
    site_id: Optional[uuid.UUID] = None
    class_name: str
    bbox: Optional[List[float]] = Field(default=None, description="Optional [x1, y1, x2, y2] pixel coordinates (None when unavailable)")
    confidence: float
    zone: Optional[str] = None
    frame_no: int = 0
    track_id: int = 0
    timestamp_seconds: float = 0.0
    created_at: Optional[datetime] = None
    message_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    summary: Optional[str] = None
    review_status: Optional[str] = None
    reviewer_name: Optional[str] = None
    reviewer_notes: Optional[str] = None
    reviewed_at: Optional[str] = None
    media_metadata: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class ExtractionItem(BaseModel):
    id: uuid.UUID
    media_id: uuid.UUID
    field_name: str
    value: str
    confidence: float
    status: Optional[str] = "pending_review"
    reviewed_by: Optional[uuid.UUID] = None

    model_config = ConfigDict(from_attributes=True)


class MediaItem(BaseModel):
    id: uuid.UUID
    inspection_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
    uploaded_by: Optional[uuid.UUID] = None
    type: str
    path: str
    filename: Optional[str] = None
    is_annotated: bool = False
    annotated_path: Optional[str] = None
    quality_flag: Optional[str] = None
    quality_reason: Optional[str] = None
    device_type: Optional[str] = None
    captured_at: Optional[str] = None
    gps: Optional[Dict[str, Any]] = None
    obstacle_classification: Optional[Dict[str, Any]] = None
    detection_json_path: Optional[str] = None
    classification_json_path: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FindingItem(BaseModel):
    id: uuid.UUID
    inspection_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
    media_id: Optional[uuid.UUID] = None
    rule_id: uuid.UUID
    rule_name: Optional[str] = None
    status: str = Field(..., description="pass | fail | review")
    evidence_ids: List[str] = Field(default_factory=list)
    reasoning: Optional[str] = None
    severity: Optional[str] = "medium"
    media_metadata: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class InspectionCreate(BaseModel):
    site_id: uuid.UUID = Field(..., description="Target site ID")
    summary: Optional[str] = Field(default=None, description="Optional field note or summary")
    assigned_to_user_id: Optional[uuid.UUID] = Field(
        default=None, description="Assigned field inspector user UUID"
    )
    due_date: Optional[datetime] = Field(
        default=None, description="Optional task due date in ISO-8601 format"
    )


class InspectionUpdate(BaseModel):
    site_id: Optional[uuid.UUID] = Field(default=None, description="Target site ID")
    summary: Optional[str] = Field(default=None, description="Updated inspection title/summary")
    assigned_to_user_id: Optional[uuid.UUID] = Field(
        default=None, description="Assigned field inspector user UUID"
    )
    due_date: Optional[datetime] = Field(
        default=None, description="Updated task due date in ISO-8601 format"
    )
    status: Optional[str] = Field(
        default=None, description="Updated status: pending | in_progress | under_review | completed"
    )
    comments: Optional[str] = Field(default=None, description="Optional manager notes")


class InspectionSubmitRequest(BaseModel):
    notes: Optional[str] = Field(default=None, description="Optional completion notes from the field inspector")


class InspectionListItem(BaseModel):
    id: uuid.UUID
    inspection_id: Optional[uuid.UUID] = None
    serial_no: Optional[int] = None
    site_id: uuid.UUID
    site_name: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    assigned_to_user_id: Optional[uuid.UUID] = None
    assigned_by_user_id: Optional[uuid.UUID] = None
    due_date: Optional[datetime] = None
    status: str
    job_id: Optional[str] = None
    pass_rate: Optional[float] = None
    summary: Optional[str] = None
    comments: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    media: List[MediaItem] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class InspectionDetailResponse(BaseModel):
    """Full inspection view matching Week 1 API contract:
    { inspection, media[], detections[], extractions[], findings[] }
    """
    inspection: InspectionListItem
    media: List[MediaItem] = Field(default_factory=list)
    detections: List[DetectionItem] = Field(default_factory=list)
    extractions: List[ExtractionItem] = Field(default_factory=list)
    findings: List[FindingItem] = Field(default_factory=list)
