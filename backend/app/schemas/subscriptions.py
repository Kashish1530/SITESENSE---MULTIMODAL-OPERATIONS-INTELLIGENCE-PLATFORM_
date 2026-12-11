"""Pydantic schemas for subscription plans, requests, and company subscriptions."""

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

BillingCycle = Literal["monthly", "yearly", "one_time"]


class SubscriptionPlanResponse(BaseModel):
    id: str
    name: str
    description: str = ""
    price: float = 0
    billingCycle: str = "yearly"
    maxUsers: Optional[int] = None
    maxSites: Optional[int] = None
    features: List[str] = Field(default_factory=list)
    durationMonths: int = 12
    isActive: bool = True


class SubscriptionPlanCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    price: float = Field(default=0, ge=0)
    billingCycle: BillingCycle = "yearly"
    maxUsers: Optional[int] = Field(default=None, ge=0)
    maxSites: Optional[int] = Field(default=None, ge=0)
    features: List[str] = Field(default_factory=list)
    durationMonths: int = Field(default=12, ge=1, le=120)
    isActive: bool = True


class SubscriptionPlanUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=2000)
    price: Optional[float] = Field(default=None, ge=0)
    billingCycle: Optional[BillingCycle] = None
    maxUsers: Optional[int] = Field(default=None, ge=0)
    maxSites: Optional[int] = Field(default=None, ge=0)
    features: Optional[List[str]] = None
    durationMonths: Optional[int] = Field(default=None, ge=1, le=120)
    isActive: Optional[bool] = None


class SubscriptionActorSummary(BaseModel):
    id: Optional[str] = None
    name: str = ""
    email: str = ""


class CompanySubscriptionResponse(BaseModel):
    id: str
    companyId: str
    planId: str
    planName: Optional[str] = None
    requestId: Optional[str] = None
    status: str
    billingCycle: str = "yearly"
    startDate: str
    endDate: str
    approvedBy: Optional[SubscriptionActorSummary] = None
    revokedAt: Optional[str] = None
    revokedBy: Optional[SubscriptionActorSummary] = None
    revocationReason: Optional[str] = None
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None


class SubscriptionRequestCreate(BaseModel):
    """Company Admin submission. Company/requester identity is derived server-side.

    Any company_id / requested_by values sent by a client are ignored.
    """

    model_config = ConfigDict(extra="ignore")

    planId: uuid.UUID
    billingCycle: Optional[BillingCycle] = None
    requestedDurationMonths: Optional[int] = Field(default=None, ge=1, le=120)
    comments: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionRequestResponse(BaseModel):
    id: str
    companyId: str
    companyName: str
    companyCode: Optional[str] = None
    requestedPlanId: str
    planName: str = ""
    plan: Optional[SubscriptionPlanResponse] = None
    billingCycle: str = "yearly"
    requestedDurationMonths: Optional[int] = None
    comments: Optional[str] = None
    status: str
    requestedBy: SubscriptionActorSummary = Field(
        default_factory=SubscriptionActorSummary
    )
    reviewedBy: Optional[SubscriptionActorSummary] = None
    reviewedAt: Optional[str] = None
    rejectionReason: Optional[str] = None
    internalReviewNote: Optional[str] = None
    history: List[Dict[str, Any]] = Field(default_factory=list)
    subscription: Optional[CompanySubscriptionResponse] = None
    previousSubscription: Optional[CompanySubscriptionResponse] = None
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None


class SubscriptionCurrentResponse(BaseModel):
    status: Literal["free", "pending", "active", "rejected", "expired", "revoked"]
    companyId: str
    companyName: str = ""
    subscription: Optional[CompanySubscriptionResponse] = None
    pendingRequest: Optional[SubscriptionRequestResponse] = None
    latestRequest: Optional[SubscriptionRequestResponse] = None


class SubscriptionDatesUpdateInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    startDate: date
    endDate: date
    reason: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionRevokeInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reason: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionApproveInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    planId: Optional[uuid.UUID] = None
    billingCycle: Optional[BillingCycle] = None
    startDate: date
    endDate: Optional[date] = None
    internalReviewNote: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionRejectInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rejectionReason: str = Field(..., min_length=1, max_length=2000)
    internalReviewNote: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("rejectionReason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A rejection reason is required.")
        return value.strip()
