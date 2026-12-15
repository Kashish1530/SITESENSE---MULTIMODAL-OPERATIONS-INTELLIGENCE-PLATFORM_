from datetime import datetime
from typing import List, Optional
import uuid

from pydantic import BaseModel, Field


class DetectionReportCompliance(BaseModel):
    """Compliance interpretation linked to a single detection.

    ``None`` when no persisted finding references the detection. The absence is
    explicit through ``DetectionReportResponse.report_status`` so callers never
    have to invent an interpretation.
    """

    finding_id: Optional[uuid.UUID] = None
    status: Optional[str] = Field(default=None, description="pass | fail | review")
    severity: Optional[str] = None
    rule_id: Optional[uuid.UUID] = None
    rule_name: Optional[str] = None
    interpretation: Optional[str] = None
    policy_reference: Optional[str] = None


class DetectionReportEvidence(BaseModel):
    """Evidence media that can be rendered for the detection."""

    media_id: uuid.UUID
    media_type: str = Field(..., description="image | video | doc")
    filename: Optional[str] = None
    mime_type: Optional[str] = None
    is_annotated: bool = False
    annotated_available: bool = False
    original_available: bool = False
    frame_no: Optional[int] = None
    timestamp_sec: Optional[float] = None
    bbox: List[float] = Field(default_factory=list)


class DetectionReportResponse(BaseModel):
    """On-demand report for a single detection.

    The payload is derived from persisted Detection, Media, Finding, and Rule
    rows. No per-detection report table is involved.
    """

    detection_id: uuid.UUID
    inspection_id: uuid.UUID
    media_id: uuid.UUID
    class_name: str
    confidence: float
    zone: Optional[str] = None
    frame_no: Optional[int] = None
    track_id: Optional[int] = None
    timestamp_seconds: Optional[float] = None
    bbox: List[float] = Field(default_factory=list)
    model_version: Optional[str] = None
    created_at: datetime

    observation: str
    compliance: Optional[DetectionReportCompliance] = None
    recommendation: str
    recommendation_source: str = Field(
        ..., description="rule_parameters | system_default"
    )

    report_status: str = Field(
        ...,
        description="complete | missing_finding | missing_evidence",
    )
    message: Optional[str] = None

    evidence: Optional[DetectionReportEvidence] = None
    generated_at: datetime
