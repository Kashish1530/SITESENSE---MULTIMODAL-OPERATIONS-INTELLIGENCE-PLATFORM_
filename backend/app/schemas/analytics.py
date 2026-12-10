from typing import List, Optional
from pydantic import BaseModel


class TrendPoint(BaseModel):
    label: str
    created: int
    completed: int


class FailedRuleMetric(BaseModel):
    rule_id: str
    label: str
    count: int


class SiteRiskMetric(BaseModel):
    site_id: str
    site_name: str
    failed_inspections: int
    overdue_inspections: Optional[int] = None
    pending_reviews: int
    score: int


class ManagementDashboardResponse(BaseModel):
    total: int
    completed: int
    passed: int
    failed: int
    pass_rate: int
    failure_rate: int
    pending_reviews: int
    overdue: Optional[int] = None
    overdue_available: bool = False
    trend: List[TrendPoint]
    failed_rules: List[FailedRuleMetric]
    site_risks: List[SiteRiskMetric]
