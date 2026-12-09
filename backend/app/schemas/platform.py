"""Pydantic schemas for Platform Super Admin governance and database sync."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class PlatformAdminSummary(BaseModel):
    id: str
    name: str
    email: str
    role: Literal["super_admin"] = "super_admin"
    isActive: bool
    isOwner: bool


class PlatformLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class PlatformLoginResponse(BaseModel):
    token: str
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    admin: PlatformAdminSummary


class PlatformNotificationPreferencesSchema(BaseModel):
    platformActivity: bool = True
    companyRequests: bool = True
    superAdminActivity: bool = True


class PlatformSettingsPayload(BaseModel):
    platformName: str = Field(..., min_length=1, max_length=60)
    companyAdminInvitationValidityDays: int = Field(..., ge=1, le=30)
    dateFormat: Literal["DD-MM-YYYY", "DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"] = "DD-MM-YYYY"
    dashboardDensity: Literal["Comfortable", "Compact"] = "Comfortable"
    notifications: PlatformNotificationPreferencesSchema = Field(
        default_factory=PlatformNotificationPreferencesSchema
    )


class PlatformPublicConfigResponse(BaseModel):
    platformName: str = "SiteSense"
    dateFormat: Literal["DD-MM-YYYY", "DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"] = "DD-MM-YYYY"
    dashboardDensity: Literal["Comfortable", "Compact"] = "Comfortable"


class PlatformCompanyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    code: str = Field(..., min_length=1, max_length=50)
    contactPerson: str = Field(..., min_length=1, max_length=255)
    contactEmail: EmailStr
    contactPhone: Optional[str] = Field(default=None, max_length=100)
    address: Optional[str] = Field(default=None, max_length=500)
    industry: str = Field(default="warehouse", max_length=100)


class PlatformCompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    code: Optional[str] = Field(default=None, min_length=1, max_length=50)
    contactPerson: Optional[str] = Field(default=None, min_length=1, max_length=255)
    contactEmail: Optional[EmailStr] = None
    contactPhone: Optional[str] = Field(default=None, max_length=100)
    address: Optional[str] = Field(default=None, max_length=500)
    industry: Optional[str] = Field(default=None, max_length=100)


class PlatformCompanyStatusUpdate(BaseModel):
    status: Literal["Active", "Inactive"]


class PlatformCompanyResponse(BaseModel):
    id: str
    name: str
    code: str
    contactPerson: str
    contactEmail: str
    contactPhone: Optional[str] = None
    address: Optional[str] = None
    industry: str = "warehouse"
    status: Literal["Active", "Inactive"]
    createdDate: str
    siteCount: int = 0


class PlatformInvitationItemResponse(BaseModel):
    id: str
    companyId: str
    companyName: str
    inviteeName: str
    inviteeEmail: str
    createdAt: str
    expiresAt: str
    lastResentAt: Optional[str] = None
    resendCount: int = 0
    status: Literal["Sent", "Resent", "DeliveryFailed", "Accepted", "Expired", "Revoked"]


class PlatformRequestTransitionInput(BaseModel):
    status: Literal[
        "pending",
        "under_review",
        "more_information_required",
        "approved",
        "rejected",
        "closed",
    ]
    type: Literal["status_change", "information_requested", "rejection"] = "status_change"
    message: Optional[str] = None
    internalReviewNotes: Optional[str] = None


class PlatformRequestReminderInput(BaseModel):
    milestoneDays: Literal[7, 14, 21]


class PlatformCompanyRequestResponse(BaseModel):
    id: str
    companyName: str
    requesterName: str
    contactEmail: str
    phoneNumber: Optional[str] = None
    message: str
    submittedAt: str
    status: str
    lastInformationRequestDate: Optional[str] = None
    reminderHistory: List[Dict[str, Any]] = Field(default_factory=list)
    history: List[Dict[str, Any]] = Field(default_factory=list)
    internalReviewNotes: Optional[str] = None


class PlatformSuperAdminCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)


class PlatformSuperAdminUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class PlatformSuperAdminStatusUpdate(BaseModel):
    isActive: bool


class PlatformAuditActorSchema(BaseModel):
    id: str
    name: str
    email: str


class PlatformAuditEventResponse(BaseModel):
    id: str
    category: str
    action: str
    actor: PlatformAuditActorSchema
    targetType: str
    targetId: str
    targetName: str
    timestamp: str
    details: Dict[str, Any] = Field(default_factory=dict)


class PlatformBootstrapResponse(BaseModel):
    admin: PlatformAdminSummary
    settings: PlatformSettingsPayload
    companies: List[PlatformCompanyResponse]
    requests: List[PlatformCompanyRequestResponse]
    invitations: List[PlatformInvitationItemResponse]
    administrators: List[PlatformAdminSummary]
    auditEvents: List[PlatformAuditEventResponse]
