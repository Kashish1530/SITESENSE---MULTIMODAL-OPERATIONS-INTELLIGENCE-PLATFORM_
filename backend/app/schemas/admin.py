from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class AdminUserCreate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255, description="Full display name")
    first_name: Optional[str] = Field(default=None, max_length=100, description="Given name")
    last_name: Optional[str] = Field(default=None, max_length=100, description="Family name")
    email: EmailStr = Field(..., description="User unique login email")
    password: str = Field(..., min_length=6, description="Initial password")
    role: str = Field(default="field", description="User role: admin | manager | field | reviewer")
    company_id: Optional[uuid.UUID] = Field(default=None, description="Owning tenant company ID")
    site_id: Optional[uuid.UUID] = Field(default=None, description="Primary single site assignment (for manager/field; NULL for admin/supervisor)")
    site_ids: Optional[List[uuid.UUID]] = Field(default=None, description="Multi-site membership assignments via site_memberships")
    supervision: Optional[str] = Field(default=None, max_length=255, description="Manager/supervisor assignment")
    gender: Optional[str] = Field(default=None, max_length=20, description="Gender identity")
    is_active: bool = Field(default=True, description="User active state (False when soft-deleted)")
    address: Optional[Dict[str, Any]] = Field(default=None, description="Address object {country, state, city, pincode}")
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _ensure_display_name(self) -> "AdminUserCreate":
        combined = f"{(self.first_name or '').strip()} {(self.last_name or '').strip()}".strip()
        resolved = (self.name or "").strip() or combined
        if len(resolved) < 2:
            raise ValueError("Either 'name' or 'first_name' must be at least 2 characters.")
        self.name = resolved
        return self


class AdminUserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255, description="Updated full display name")
    first_name: Optional[str] = Field(default=None, max_length=100, description="Updated given name")
    last_name: Optional[str] = Field(default=None, max_length=100, description="Updated family name")
    email: Optional[EmailStr] = Field(default=None, description="Updated unique login email")
    password: Optional[str] = Field(default=None, min_length=6, description="Optional replacement password")
    role: Optional[str] = Field(default=None, description="Updated role: admin | manager | field | reviewer")
    is_active: Optional[bool] = Field(default=None, description="Updated user active flag (True/False)")
    company_id: Optional[uuid.UUID] = Field(default=None, description="Updated company ID")
    site_id: Optional[uuid.UUID] = Field(default=None, description="Assign or clear primary single site")
    site_ids: Optional[List[uuid.UUID]] = Field(default=None, description="Replace multi-site memberships")
    supervision: Optional[str] = Field(default=None, max_length=255, description="Manager/supervisor assignment")
    gender: Optional[str] = Field(default=None, max_length=20, description="Gender identity")
    address: Optional[Dict[str, Any]] = Field(default=None, description="Address object {country, state, city, pincode}")
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)


class AdminUserResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    serial_no: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    name: str
    email: str
    gender: Optional[str] = None
    role: str
    supervision: Optional[str] = None
    company_id: Optional[uuid.UUID] = None
    company_name: Optional[str] = None
    site_id: Optional[uuid.UUID] = None
    site_ids: List[uuid.UUID] = Field(default_factory=list, description="Assigned site IDs from site_memberships")
    site_names: List[str] = Field(default_factory=list, description="Assigned site names")
    country: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = None
    address: Optional[Dict[str, Any]] = None
    is_active: bool = Field(default=True, description="User active state (False when soft-deleted)")
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    email_delivery_status: Optional[str] = None
    email_delivery_recipient: Optional[str] = None
    email_delivery_error: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    user_name: Optional[str] = None
    action: str
    entity_type: str
    entity_id: Optional[uuid.UUID] = None
    details: Optional[Dict[str, Any]] = None
    ip_address: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AdminCompanyResponse(BaseModel):
    id: uuid.UUID
    company_id: Optional[uuid.UUID] = None
    serial_no: Optional[int] = None
    name: str
    code: str
    industry: str = "industrial"
    contact_person: Optional[str] = None
    contact_email: Optional[str] = None
    country: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    site_count: int = 0
    active_site_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class OrganizationSettingsPayload(BaseModel):
    organization_name: str = Field(..., min_length=1, max_length=255)
    default_review_threshold: int = Field(..., ge=40, le=95)
    require_dual_approval_high_risk: bool = True
    email_alerts_for_critical_hazards: bool = True
    audit_retention_days: int = Field(..., ge=30, le=3650)


class AdminPlatformGovernanceSummary(BaseModel):
    platform_name: str = "SiteSense"
    company_admin_invitation_validity_days: int = 7
    date_format: str = "DD-MM-YYYY"
    dashboard_density: str = "Comfortable"
    notifications: Dict[str, bool] = Field(default_factory=dict)
    updated_at: Optional[datetime] = None


class AdminSettingsSyncResponse(BaseModel):
    platform_settings: AdminPlatformGovernanceSummary
    organization_settings: OrganizationSettingsPayload


class AdminStatsResponse(BaseModel):
    total_users: int
    total_sites: int
    total_inspections: int
    total_findings: int
    total_tickets: int
    pass_rate: float


class DashboardTrendBucket(BaseModel):
    month: str
    label: str
    created: int
    completed: int
    passed: int = 0
    failed: int = 0


class DashboardFailingRule(BaseModel):
    rule_id: str
    rule_name: str
    policy_ref: Optional[str] = None
    severity: Optional[str] = "medium"
    count: int


class DashboardSiteRisk(BaseModel):
    site_id: str
    site_name: str
    total_inspections: int = 0
    failed_inspections: int
    failed_findings: int
    overdue_inspections: int
    pending_reviews: int
    open_tickets: int = 0
    pass_rate: float = 100.0
    score: int


class DashboardPendingReviewItem(BaseModel):
    id: str
    item_type: str
    title: str
    site_id: Optional[str] = None
    site_name: Optional[str] = None
    inspection_id: Optional[str] = None
    confidence_score: Optional[float] = None
    flagged_reason: Optional[str] = None
    created_at: Optional[datetime] = None


class ManagementDashboardResponse(BaseModel):
    total: int
    completed: int
    passed: int
    failed: int
    pass_rate: float
    failure_rate: float
    total_findings: int = 0
    passed_findings: int = 0
    failed_findings: int = 0
    pending_reviews: int
    overdue: int
    trend: List[DashboardTrendBucket] = Field(default_factory=list)
    failed_rules: List[DashboardFailingRule] = Field(default_factory=list)
    site_risks: List[DashboardSiteRisk] = Field(default_factory=list)
    pending_review_items: List[DashboardPendingReviewItem] = Field(default_factory=list)
