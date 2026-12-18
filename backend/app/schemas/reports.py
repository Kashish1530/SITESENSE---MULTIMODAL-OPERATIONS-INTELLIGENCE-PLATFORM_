from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator


PERIOD_WINDOW_MAP: Dict[str, tuple[int, str]] = {
    "1d": (1, "Last 24 Hours (1 Day)"),
    "1_day": (1, "Last 24 Hours (1 Day)"),
    "1 day": (1, "Last 24 Hours (1 Day)"),
    "7d": (7, "Last 7 Days (1 Week)"),
    "1w": (7, "Last 7 Days (1 Week)"),
    "1_week": (7, "Last 7 Days (1 Week)"),
    "1 week": (7, "Last 7 Days (1 Week)"),
    "15d": (15, "Last 15 Days"),
    "15_days": (15, "Last 15 Days"),
    "15 days": (15, "Last 15 Days"),
    "30d": (30, "Last 30 Days (1 Month)"),
    "1m": (30, "Last 30 Days (1 Month)"),
    "1_month": (30, "Last 30 Days (1 Month)"),
    "1 month": (30, "Last 30 Days (1 Month)"),
    "90d": (90, "Last 90 Days (3 Months)"),
    "3m": (90, "Last 90 Days (3 Months)"),
    "3_months": (90, "Last 90 Days (3 Months)"),
    "3 months": (90, "Last 90 Days (3 Months)"),
}

CANONICAL_PERIOD_CODES: Dict[int, str] = {
    1: "1d",
    7: "7d",
    15: "15d",
    30: "30d",
    90: "90d",
}


class ReportGenerateRequest(BaseModel):
    inspection_id: uuid.UUID = Field(..., description="Inspection ID to generate report for")
    format: str = Field(default="pdf", description="Target format: pdf | html | json")
    summary: Optional[str] = Field(default=None, description="Optional executive summary override")


class PeriodReportGenerateRequest(BaseModel):
    period: str = Field(
        default="7d",
        description="Reporting window: 1d | 7d | 15d | 30d | 90d (also accepts 1 week, 15 days, 1 month, 3 months)",
    )
    site_id: Optional[uuid.UUID] = Field(
        default=None, description="Optional site filter; omit for all accessible sites in company"
    )
    user_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional field inspector/user UUID filter to compile reports for one user",
    )
    format: str = Field(default="pdf", description="Target format: pdf | json")
    summary: Optional[str] = Field(default=None, description="Optional narrative summary override")

    @field_validator("period")
    @classmethod
    def _validate_period(cls, v: str) -> str:
        key = " ".join((v or "").strip().lower().split())
        if key not in PERIOD_WINDOW_MAP:
            raise ValueError(
                "Invalid period. Supported periods: 1d (1 day), 7d (1 week), 15d (15 days), 30d (1 month), 90d (3 months)."
            )
        days, _ = PERIOD_WINDOW_MAP[key]
        return CANONICAL_PERIOD_CODES[days]


class ReportResponse(BaseModel):
    id: uuid.UUID
    status: str = "completed"
    detection_id: Optional[uuid.UUID] = None
    inspection_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
    period: Optional[str] = None
    format: str
    report_kind: Optional[str] = None
    scope: Optional[str] = None
    reporting_period: Optional[str] = None
    inspections_count: Optional[int] = None
    job_id: Optional[uuid.UUID] = None
    file_name: Optional[str] = None
    site_name: Optional[str] = None
    company_name: Optional[str] = None
    generated_by_name: Optional[str] = None
    file_path: str
    file_size_bytes: int
    summary: Optional[str] = None
    policy_reference: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None
    agent_run_trace: Optional[Dict[str, Any]] = None
    generated_by: Optional[uuid.UUID] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    metrics: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


REPORT_KINDS = {
    "comprehensive",
    "inspection",
    "detection_evidence",
    "compliance_findings",
    "storage_manifest",
}

REPORT_SCOPES = {
    "current_upload",
    "filtered_recent",
    "inspection",
    "site",
    "company",
}

ADVANCED_EXPORT_FORMATS = {"pdf", "xlsx", "json"}


class AdvancedReportGenerateRequest(BaseModel):
    report_kind: str = Field(
        default="comprehensive",
        description="comprehensive | inspection | detection_evidence | compliance_findings | storage_manifest",
    )
    format: str = Field(default="pdf", description="Target export format: pdf | xlsx | json")
    scope: str = Field(
        default="inspection",
        description="current_upload | filtered_recent | inspection | site | company",
    )
    company_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
    site_ids: Optional[List[uuid.UUID]] = None
    inspection_id: Optional[uuid.UUID] = None
    inspection_ids: Optional[List[uuid.UUID]] = None
    zone: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    severity: Optional[str] = None
    category: Optional[str] = None
    compliance_status: Optional[str] = None
    ticket_status: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    summary: Optional[str] = None
    include_appendix: bool = False
    confidence_high_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    confidence_medium_threshold: float = Field(default=0.50, ge=0.0, le=1.0)
    detail_limit: int = Field(default=50, ge=1, le=500)
    detail_offset: int = Field(default=0, ge=0)
    async_mode: bool = False
    client_request_id: Optional[str] = None

    @field_validator("report_kind")
    @classmethod
    def _validate_report_kind(cls, v: str) -> str:
        val = (v or "comprehensive").strip().lower()
        if val not in REPORT_KINDS:
            raise ValueError(f"Unsupported report_kind '{val}'. Supported: {sorted(REPORT_KINDS)}")
        return val

    @field_validator("format")
    @classmethod
    def _validate_format(cls, v: str) -> str:
        val = (v or "pdf").strip().lower()
        if val == "excel":
            val = "xlsx"
        if val not in ADVANCED_EXPORT_FORMATS:
            raise ValueError(f"Unsupported format '{val}'. Supported: {sorted(ADVANCED_EXPORT_FORMATS)}")
        return val

    @field_validator("scope")
    @classmethod
    def _validate_scope(cls, v: str) -> str:
        val = (v or "inspection").strip().lower()
        if val not in REPORT_SCOPES:
            raise ValueError(f"Unsupported scope '{val}'. Supported: {sorted(REPORT_SCOPES)}")
        return val


class AdvancedReportPreviewResponse(BaseModel):
    report_kind: str
    format: str
    scope: str
    company_name: str
    site_name: str
    included_sites_count: int = 0
    included_site_names: List[str] = Field(default_factory=list)
    date_range_label: str
    approval_status: str
    compliance_percentage: Optional[float] = None
    compliance_percentage_display: str = "N/A"
    inspections_count: int = 0
    media_count: int = 0
    images_count: int = 0
    videos_count: int = 0
    documents_count: int = 0
    detections_count: int = 0
    findings_count: int = 0
    confirmed_violations_count: int = 0
    unverified_potential_violations_count: int = 0
    review_findings_count: int = 0
    policies_count: int = 0
    rules_count: int = 0
    corrective_actions_count: int = 0
    evidence_count: int = 0
    pending_processing_count: int = 0
    failed_processing_count: int = 0
    warnings: List[str] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)


class CrossSiteSummaryResponse(BaseModel):
    success: bool
    inspections_analyzed: int = 0
    total_checks: int = 0
    total_passed: int = 0
    total_failed: int = 0
    total_review: int = 0
    overall_pass_rate: str = "100.0%"
    worst_trending_site: str = "None"
    top_failing_rule: str = "None"
    trending_worse_sites: List[Dict[str, Any]] = Field(default_factory=list)
    recurring_failures: List[Dict[str, Any]] = Field(default_factory=list)
    site_breakdown: Dict[str, Any] = Field(default_factory=dict)
    rule_breakdown: Dict[str, int] = Field(default_factory=dict)
    summary_markdown: str = ""
    error: Optional[str] = None


class ReportChartValue(BaseModel):
    label: str
    value: int


class SiteReportAnalyticsResponse(BaseModel):
    site_id: uuid.UUID
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    total_detections: int
    total_findings: int
    detections_by_category: List[ReportChartValue]
    findings_by_outcome: List[ReportChartValue]
    findings_by_severity: List[ReportChartValue]
    detections_by_confidence: List[ReportChartValue]
