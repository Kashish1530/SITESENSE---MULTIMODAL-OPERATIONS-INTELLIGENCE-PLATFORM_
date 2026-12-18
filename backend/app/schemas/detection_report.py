from datetime import datetime
from typing import Any, Dict, List, Optional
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
    conflicting_findings: List[Dict[str, str]] = Field(default_factory=list)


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
    site_id: Optional[uuid.UUID] = None
    media_id: uuid.UUID
    report_id: Optional[uuid.UUID] = None
    generation_status: str = Field(
        default="not_generated",
        description="not_generated | completed | failed | uncertain",
    )
    generation_error: Optional[str] = None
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
        description="complete | uncertain | missing_finding | missing_evidence",
    )
    message: Optional[str] = None

    evidence: Optional[DetectionReportEvidence] = None
    policy_reference: Optional[str] = None
    agent_run_id: Optional[str] = None
    trace_id: Optional[str] = None
    tools_used: List[str] = Field(default_factory=list)
    sources_used: List[str] = Field(default_factory=list)
    download_url: Optional[str] = None
    stored_summary: Optional[str] = None
    agent_run_trace: Optional[Dict[str, Any]] = None
    generated_at: datetime


class DetectionAgentReportRunRequest(BaseModel):
    """Optional overrides when triggering per-detection agent report generation (Feature 4.12)."""

    export_pdf: bool = Field(default=True, description="Render and store detection-level PDF artifact")
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Minimum confidence threshold for eligibility")
    only_violations: bool = Field(default=False, description="When true, generate reports only for detections linked to fail/review findings")
    force: bool = Field(default=True, description="Generate a fresh agent report even if one already exists")


class DetectionAgentReportItem(BaseModel):
    """Result for one detection processed by the Feature 4.12 agent workflow."""

    detection_id: uuid.UUID
    inspection_id: uuid.UUID
    site_id: Optional[uuid.UUID] = None
    eligible: bool
    reason: Optional[str] = None
    status: str = Field(..., description="generated | skipped_ineligible | skipped_existing | uncertain | failed")
    report_id: Optional[uuid.UUID] = None
    policy_reference: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None
    download_url: Optional[str] = None
    summary: Optional[str] = None
    agent_run_id: Optional[str] = None
    trace_id: Optional[str] = None
    tools_used: List[str] = Field(default_factory=list)
    sources_used: List[str] = Field(default_factory=list)
    report: Optional[DetectionReportResponse] = None


class InspectionDetectionAgentReportBatchResponse(BaseModel):
    """Summary of per-detection agent report generation across an inspection (Feature 4.12)."""

    inspection_id: uuid.UUID
    site_id: Optional[uuid.UUID] = None
    total_detections: int
    eligible_count: int
    generated_count: int
    skipped_count: int
    uncertain_count: int = 0
    failed_count: int
    items: List[DetectionAgentReportItem] = Field(default_factory=list)
