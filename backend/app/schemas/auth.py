import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    """Payload for user authentication."""
    email: EmailStr = Field(..., description="Registered user email", example="manager@sitesense.io")
    password: str = Field(..., min_length=4, description="User password", example="SiteSense@2026")


class UserSummary(BaseModel):
    """User representation returned in auth responses."""
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    serial_no: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    name: str
    email: str
    role: str
    company_id: Optional[uuid.UUID] = None
    company_name: Optional[str] = None
    site_id: Optional[uuid.UUID] = None
    site_ids: List[uuid.UUID] = Field(default_factory=list)
    supervision: Optional[str] = None
    gender: Optional[str] = None
    country: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = None
    is_active: bool = True
    address: Optional[Dict[str, Any]] = None
    last_login_at: Optional[datetime] = None
    requires_onboarding: bool = False

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    """OAuth2 / JWT token response matching SiteSense API contract:
    { token: access_token, user: { id, name, role } }
    """
    token: str = Field(..., description="JWT Bearer access token")
    access_token: str = Field(..., description="Standard access token field")
    refresh_token: str = Field(..., description="Long-lived refresh token")
    token_type: str = Field(default="bearer", description="Token type")
    expires_in_minutes: int = Field(..., description="Token lifespan in minutes")
    requires_onboarding: bool = False
    user: UserSummary = Field(..., description="Authenticated user summary")


class RefreshTokenRequest(BaseModel):
    """Request payload to rotate refresh tokens."""
    refresh_token: str = Field(..., description="Valid active refresh token string")


class TokenRefreshResponse(BaseModel):
    """Rotated access and refresh tokens."""
    token: str
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_minutes: int


class ChangePasswordRequest(BaseModel):
    """Payload to change user password."""
    current_password: str = Field(..., description="Current plain password")
    new_password: str = Field(..., min_length=8, description="New password (minimum 8 characters)")


class FirstLoginSetupRequest(BaseModel):
    """Payload for first-time login password reset and user profile completion."""
    new_password: str = Field(..., min_length=6, max_length=128)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    gender: str = Field(..., min_length=1, max_length=20)
    country: str = Field(..., min_length=1, max_length=100)
    state: str = Field(..., min_length=1, max_length=100)
    city: str = Field(..., min_length=1, max_length=100)
    pincode: str = Field(..., min_length=1, max_length=20)
    address: Optional[str] = Field(default=None, max_length=255)


class LogoutResponse(BaseModel):
    """Confirmation of successful logout and session revocation."""
    success: bool = True
    message: str = "Successfully logged out and revoked refresh token."


class ForgotPasswordRequest(BaseModel):
    """Payload to request a self-service password reset link."""
    identifier: str = Field(..., min_length=1, max_length=255, description="Registered email or Employee ID")


class PlatformForgotPasswordRequest(BaseModel):
    """Payload to request a Platform Super Admin password reset link."""
    email: EmailStr = Field(..., description="Registered Super Admin email")


class ForgotPasswordResponse(BaseModel):
    """Non-enumerating response for forgot-password requests."""
    success: bool = True
    message: str


class ResetPasswordStatusResponse(BaseModel):
    """Lifecycle status of a single-use password reset token."""
    status: str
    portal: str = "app"


class ResetPasswordRequest(BaseModel):
    """Payload to confirm a password reset using a single-use token."""
    token: str = Field(..., min_length=10, max_length=256)
    new_password: str = Field(..., min_length=6, max_length=128)


class PasswordResetRequestResponse(BaseModel):
    """Serialized approval-gated password reset request for Admin / Super Admin review."""
    id: str
    user_id: str
    user_name: str
    user_email: str
    requester_role: str
    approver_role: str
    company_id: Optional[str] = None
    company_name: Optional[str] = None
    status: str
    rejection_reason: Optional[str] = None
    reviewed_by_user_id: Optional[str] = None
    reviewed_by_name: Optional[str] = None
    reviewed_at: Optional[str] = None
    created_at: str
    updated_at: Optional[str] = None
    expires_at: Optional[str] = None


class PasswordResetRequestRejectInput(BaseModel):
    """Optional rejection reason when denying a password reset request."""
    reason: Optional[str] = Field(default=None, max_length=500)


class PasswordResetRequestApproveResponse(BaseModel):
    """Result of approving a password reset request."""
    request: PasswordResetRequestResponse
    email_sent: bool = False
    email_error: Optional[str] = None
    reset_url: Optional[str] = None
    message: str
