from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class MediaResponse(BaseModel):
    """Schema representing an uploaded media record."""

    id: uuid.UUID
    inspection_id: Optional[uuid.UUID] = Field(default=None, description="Inspection UUID when uploaded via inspection")
    chat_message_id: Optional[uuid.UUID] = Field(default=None, description="Linked chat_messages turn UUID")
    source: str = Field(default="inspections", description="Media origin: inspections | chat_messages")
    site_id: Optional[uuid.UUID] = Field(default=None, description="Site identifier")
    uploaded_by: Optional[uuid.UUID] = Field(default=None, description="Uploading user UUID")
    type: str = Field(..., description="Media type: image | video | doc")
    path: str = Field(..., description="Relative storage path")
    filename: Optional[str] = Field(default=None, description="Original uploaded filename")
    mime_type: Optional[str] = Field(default=None, description="MIME type")
    file_size_bytes: Optional[int] = Field(default=0, description="File size in bytes")
    metadata: Optional[Dict[str, Any]] = Field(
        default=None, description="Device, EXIF, dimensions, video FPS, or SHA256 checksum"
    )
    quality_flag: str = Field(
        default="passed",
        description="Quality gate result: passed | blurry | too_dark | corrupt | duplicate",
    )
    quality_reason: Optional[str] = Field(
        default=None,
        description="Human-readable reason when flagged by quality gate",
    )
    is_annotated: bool = Field(default=False, description="Whether visual bounding boxes are rendered")
    annotated_path: Optional[str] = Field(default=None, description="Storage path for annotated image")
    annotated_url: Optional[str] = Field(default=None, description="Direct API annotated download link when annotated")
    download_url: str = Field(..., description="Direct API download link")
    created_at: datetime
    detection_summary: Optional[Dict[str, Any]] = Field(
        default=None, description="Summary of YOLO best_3+best_2 detections if auto-processed"
    )
    ocr_summary: Optional[Dict[str, Any]] = Field(
        default=None, description="Summary of OCR JSON report persisted to Neon OCR tables"
    )

    model_config = ConfigDict(from_attributes=True)


class MediaUploadResponse(BaseModel):
    """Response returned upon successful single file upload."""

    media: MediaResponse
    message: str = "Media uploaded successfully"
    job_id: Optional[str] = Field(default=None, description="ID of queued background analysis job")


class MediaBatchUploadResponse(BaseModel):
    """Response returned upon batch media upload."""

    uploaded: List[MediaResponse]
    total_uploaded: int
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    flagged_count: int = Field(
        default=0,
        description="Number of files flagged by the quality gate and excluded from AI inference",
    )
    flagged: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Details of quality-flagged media (media_id, filename, quality_flag, quality_reason)",
    )
    job_id: Optional[str] = Field(default=None, description="ID of queued Celery/Redis batch processing job")
    status: str = Field(default="queued", description="Initial job status: queued | completed | flagged")
