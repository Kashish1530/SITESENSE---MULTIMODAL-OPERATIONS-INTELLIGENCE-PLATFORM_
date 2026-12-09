from datetime import datetime
from typing import Optional
import uuid
from pydantic import BaseModel, EmailStr, Field


class InvitationCreate(BaseModel):
    email: EmailStr = Field(..., description="Company Admin invitee email address")
    name: str = Field(..., min_length=2, max_length=255, description="Company Admin invitee display name")
    site_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional initial site assignment for the invited Company Admin",
    )
    company_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Optional owning company UUID from Platform Companies",
    )
    company_name: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Optional owning company display name",
    )
    validity_days: Optional[int] = Field(
        default=None,
        ge=1,
        le=30,
        description=(
            "Invitation validity window in whole days (1-30) matching the "
            "platform setting; drives the single-use token expiry"
        ),
    )


class InvitationResponse(BaseModel):
    email: str = Field(..., description="Invited recipient email address")
    status: str = Field(..., description="Invitation lifecycle status: sent | delivery_failed")
    sent: bool = Field(..., description="Whether the invitation email was accepted by the SMTP layer")
    success: bool = Field(..., description="Whether the invitation email delivery succeeded")
    error: Optional[str] = Field(default=None, description="Safe delivery error code when unsuccessful")
    invitation_id: Optional[uuid.UUID] = Field(
        default=None,
        description="Identifier of the bound account setup token, when persisted",
    )
    expires_at: Optional[datetime] = Field(
        default=None,
        description=(
            "Expiry of the newly issued single-use token (UTC ISO-8601); "
            "callers must display this value as the invitation expiry"
        ),
    )


class InvitationAccept(BaseModel):
    new_password: str = Field(..., min_length=6, max_length=128, description="Password chosen by the recipient")


class InvitationAcceptResponse(BaseModel):
    status: str
    user_id: Optional[uuid.UUID] = None
    email: Optional[str] = None


class InvitationStatusResponse(BaseModel):
    status: str = Field(
        ...,
        description="Invitation lifecycle status: pending | expired | accepted | revoked",
    )
