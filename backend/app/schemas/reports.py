from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class ReportGenerateRequest(BaseModel):
    inspection_id: uuid.UUID = Field(..., description="Inspection ID to generate report for")
    format: str = Field(default="pdf", description="Target format: pdf | html | json")
    summary: Optional[str] = Field(default=None, description="Optional executive summary override")


class ReportResponse(BaseModel):
    id: uuid.UUID
    inspection_id: uuid.UUID
    site_id: Optional[uuid.UUID] = None
    format: str
    file_path: str
    file_size_bytes: int
    summary: Optional[str] = None
    generated_by: Optional[uuid.UUID] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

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
