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
