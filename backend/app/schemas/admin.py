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
    role: str = Field(
        default="field",
        description="User role: manager | reviewer | field (field inspector) | admin",
    )
    site_id: Optional[uuid.UUID] = Field(default=None, description="Initial site assignment")
    supervision: Optional[str] = Field(
        default=None, max_length=255, description="Supervising admin name"
    )
    company_id: Optional[uuid.UUID] = Field(default=None, description="Owning company UUID")
    company_name: Optional[str] = Field(default=None, max_length=255, description="Owning company name")
    gender: Optional[str] = Field(default=None, max_length=20)
    phone_number: Optional[str] = Field(default=None, max_length=50)
    is_valid: bool = Field(default=True)
    is_active: bool = Field(default=True)
    address: Optional[Dict[str, Any]] = Field(
        default=None, description="Address object { city, state, country, pincode }"
    )
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _validate_name(self) -> "AdminUserCreate":
        full = (
            self.name.strip()
            if self.name
            else f"{self.first_name or ''} {self.last_name or ''}".strip()
        )
        if len(full) < 2:
            raise ValueError("User name or first_name must contain at least 2 characters.")
        return self


class AdminUserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, description="Updated full display name")
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    role: Optional[str] = Field(
        default=None, description="Updated role: admin | manager | field | reviewer"
    )
    supervision: Optional[str] = Field(default=None, max_length=255)
    company_id: Optional[uuid.UUID] = None
    company_name: Optional[str] = Field(default=None, max_length=255)
    gender: Optional[str] = Field(default=None, max_length=20)
    phone_number: Optional[str] = Field(default=None, max_length=50)
    address: Optional[Dict[str, Any]] = None
    city: Optional[str] = Field(default=None, max_length=100)
    state: Optional[str] = Field(default=None, max_length=100)
    country: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, max_length=20)
    is_valid: Optional[bool] = None
    is_active: Optional[bool] = Field(default=None, description="Active status flag")
    site_id: Optional[uuid.UUID] = Field(default=None, description="Assign site membership")


class AdminUserResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    serial_no: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    name: str
    email: str
    role: str
    supervision: Optional[str] = None
    company_id: Optional[uuid.UUID] = None
    company_name: Optional[str] = None
    site_id: Optional[uuid.UUID] = None
    gender: Optional[str] = None
    phone_number: Optional[str] = None
    is_valid: Optional[bool] = True
    address: Optional[Dict[str, Any]] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    pincode: Optional[str] = None
    is_active: bool
    site_ids: List[uuid.UUID] = Field(default_factory=list, description="Assigned site IDs")
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    action: str
    entity_type: str
    entity_id: Optional[uuid.UUID] = None
    details: Optional[Dict[str, Any]] = None
    ip_address: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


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
