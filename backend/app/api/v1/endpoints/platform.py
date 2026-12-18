"""Platform Super Admin API endpoints synced with PostgreSQL and Company Admin workspace."""

from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_super_admin
from app.models.users_sites import User
from app.schemas.auth import (
    ForgotPasswordResponse,
    PasswordResetRequestApproveResponse,
    PasswordResetRequestRejectInput,
    PasswordResetRequestResponse,
    PlatformForgotPasswordRequest,
)
from app.schemas.platform import (
    PlatformAdminCandidate,
    PlatformAdminSummary,
    PlatformBootstrapResponse,
    PlatformCompanyCreate,
    PlatformCompanyRequestResponse,
    PlatformCompanyResponse,
    PlatformCompanyUpdate,
    PlatformInvitationItemResponse,
    PlatformLoginRequest,
    PlatformLoginResponse,
    PlatformPublicConfigResponse,
    PlatformRequestReminderInput,
    PlatformRequestTransitionInput,
    PlatformSettingsPayload,
    PlatformSuperAdminCreate,
    PlatformSuperAdminStatusUpdate,
    PlatformSuperAdminUpdate,
)
from app.schemas.subscriptions import (
    SubscriptionApproveInput,
    SubscriptionDatesUpdateInput,
    SubscriptionPlanResponse,
    SubscriptionRejectInput,
    SubscriptionRequestResponse,
    SubscriptionRevokeInput,
)
from app.services.auth_service import AuthService
from app.services.platform_service import PlatformService
from app.services.subscription_service import SubscriptionService

router = APIRouter()


class PlatformLogoutInput(BaseModel):
    refresh_token: Optional[str] = None


@router.get(
    "/public-config",
    response_model=PlatformPublicConfigResponse,
    summary="Get Public Platform Branding & Formatting Config",
)
def get_public_config(db: Session = Depends(get_db)) -> PlatformPublicConfigResponse:
    """Return non-sensitive platform preferences saved by Super Admin."""
    return PlatformService.get_public_config(db)


@router.post(
    "/auth/login",
    response_model=PlatformLoginResponse,
    summary="Platform Super Admin Login",
)
def platform_login(
    payload: PlatformLoginRequest,
    db: Session = Depends(get_db),
) -> PlatformLoginResponse:
    """Authenticate a persisted Super Admin account and return JWT credentials."""
    return PlatformService.login(db, str(payload.email), payload.password)


@router.post(
    "/auth/forgot-password",
    response_model=ForgotPasswordResponse,
    summary="Request Platform Super Admin Password Reset Link",
)
def platform_forgot_password(
    payload: PlatformForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> ForgotPasswordResponse:
    """Send a single-use password reset email when the address matches a Super Admin account."""
    result = AuthService.request_password_reset(
        db,
        str(payload.email),
        portal="super_admin",
        origin_base_url=request.headers.get("origin"),
    )
    return ForgotPasswordResponse(**result)


@router.post(
    "/auth/logout",
    summary="Platform Super Admin Logout",
)
def platform_logout(
    payload: Optional[PlatformLogoutInput] = None,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Record platform logout audit trail and revoke refresh token if supplied."""
    PlatformService.logout(
        db,
        admin_user,
        refresh_token=payload.refresh_token if payload else None,
    )
    return {"success": True}


@router.get(
    "/bootstrap",
    response_model=PlatformBootstrapResponse,
    summary="Load Synchronized Platform Super Admin Workspace",
)
def get_platform_bootstrap(
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformBootstrapResponse:
    """Return live companies, requests, invitations, super admins, settings, and audit logs."""
    return PlatformService.get_bootstrap(db, admin_user)


@router.get(
    "/admin-users",
    response_model=List[PlatformAdminCandidate],
    summary="List Assignable Organization Admin Users",
)
def list_company_admin_candidates(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PlatformAdminCandidate]:
    return PlatformService.list_company_admin_candidates(db)


@router.get(
    "/companies",
    response_model=List[PlatformCompanyResponse],
    summary="List Registered Companies",
)
def list_companies(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PlatformCompanyResponse]:
    return PlatformService.list_companies(db)


@router.post(
    "/companies",
    response_model=PlatformCompanyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Company",
)
def create_company(
    payload: PlatformCompanyCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyResponse:
    return PlatformService.create_company(db, payload, admin_user)


@router.patch(
    "/companies/{company_id}",
    response_model=PlatformCompanyResponse,
    summary="Update Company",
)
def update_company(
    company_id: uuid.UUID,
    payload: PlatformCompanyUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyResponse:
    return PlatformService.update_company(db, company_id, payload, admin_user)


@router.delete(
    "/companies/{company_id}",
    summary="Delete Company and All Related Data",
)
def delete_company(
    company_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict:
    return PlatformService.delete_company(db, company_id, admin_user)


@router.get(
    "/invitations",
    response_model=List[PlatformInvitationItemResponse],
    summary="List Issued Company Admin Invitations",
)
def list_invitations(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PlatformInvitationItemResponse]:
    return PlatformService.list_invitations(db)


@router.get(
    "/requests",
    response_model=List[PlatformCompanyRequestResponse],
    summary="List Company Onboarding Requests",
)
def list_requests(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PlatformCompanyRequestResponse]:
    return PlatformService.list_requests(db)


@router.post(
    "/requests/{request_id}/transition",
    response_model=PlatformCompanyRequestResponse,
    summary="Transition Company Request Status",
)
def transition_request(
    request_id: str,
    payload: PlatformRequestTransitionInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyRequestResponse:
    return PlatformService.transition_request(db, request_id, payload, admin_user)


@router.post(
    "/requests/{request_id}/reminder",
    response_model=PlatformCompanyRequestResponse,
    summary="Record Follow-Up Reminder Milestone on Company Request",
)
def record_request_reminder(
    request_id: str,
    payload: PlatformRequestReminderInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyRequestResponse:
    return PlatformService.record_request_reminder(
        db, request_id, payload.milestoneDays, admin_user
    )


@router.get(
    "/subscription-plans",
    response_model=List[SubscriptionPlanResponse],
    summary="List Subscription Plans (including inactive)",
)
def list_subscription_plans(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[SubscriptionPlanResponse]:
    return SubscriptionService.list_plans(db, active_only=False)


@router.get(
    "/subscription-requests",
    response_model=List[SubscriptionRequestResponse],
    summary="List Subscription Requests Across Companies",
)
def list_subscription_requests(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[SubscriptionRequestResponse]:
    return SubscriptionService.list_platform_requests(db, status=status_filter)


@router.get(
    "/subscription-requests/{request_id}",
    response_model=SubscriptionRequestResponse,
    summary="Get Subscription Request Details",
)
def get_subscription_request(
    request_id: uuid.UUID,
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.get_platform_request(db, request_id)


@router.post(
    "/subscription-requests/{request_id}/approve",
    response_model=SubscriptionRequestResponse,
    summary="Approve Subscription Request and Activate Subscription",
)
def approve_subscription_request(
    request_id: uuid.UUID,
    payload: SubscriptionApproveInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.approve_request(db, admin_user, request_id, payload)


@router.post(
    "/subscription-requests/{request_id}/reject",
    response_model=SubscriptionRequestResponse,
    summary="Reject Subscription Request",
)
def reject_subscription_request(
    request_id: uuid.UUID,
    payload: SubscriptionRejectInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.reject_request(db, admin_user, request_id, payload)


@router.patch(
    "/company-subscriptions/{subscription_id}",
    response_model=SubscriptionRequestResponse,
    summary="Change a Company Subscription's Start/End Dates (Super Admin)",
)
def update_company_subscription_dates(
    subscription_id: uuid.UUID,
    payload: SubscriptionDatesUpdateInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.update_subscription_dates(db, admin_user, subscription_id, payload)


@router.post(
    "/company-subscriptions/{subscription_id}/revoke",
    response_model=SubscriptionRequestResponse,
    summary="Revoke a Company Subscription (Super Admin)",
)
def revoke_company_subscription(
    subscription_id: uuid.UUID,
    payload: SubscriptionRevokeInput,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.revoke_subscription(db, admin_user, subscription_id, payload)


@router.get(
    "/super-admins",
    response_model=List[PlatformAdminSummary],
    summary="List Platform Super Administrators",
)
def list_super_admins(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PlatformAdminSummary]:
    return PlatformService.list_super_admins(db)


@router.post(
    "/super-admins",
    response_model=PlatformAdminSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create Platform Super Administrator",
)
def create_super_admin(
    payload: PlatformSuperAdminCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformAdminSummary:
    return PlatformService.create_super_admin(db, payload, admin_user)


@router.patch(
    "/super-admins/{admin_id}",
    response_model=PlatformAdminSummary,
    summary="Edit Platform Super Administrator",
)
def update_super_admin(
    admin_id: uuid.UUID,
    payload: PlatformSuperAdminUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformAdminSummary:
    return PlatformService.update_super_admin(db, admin_id, payload, admin_user)


@router.post(
    "/super-admins/{admin_id}/status",
    response_model=PlatformAdminSummary,
    summary="Activate or Deactivate Platform Super Administrator",
)
def update_super_admin_status(
    admin_id: uuid.UUID,
    payload: PlatformSuperAdminStatusUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformAdminSummary:
    return PlatformService.set_super_admin_status(
        db, admin_id, payload.isActive, admin_user
    )


@router.delete(
    "/super-admins/{admin_id}",
    summary="Delete Platform Super Administrator",
)
def delete_super_admin(
    admin_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict:
    return PlatformService.delete_super_admin(db, admin_id, admin_user)


@router.get(
    "/settings",
    response_model=PlatformSettingsPayload,
    summary="Get Platform Governance Settings",
)
def get_platform_settings(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformSettingsPayload:
    return PlatformService.get_platform_settings(db)


@router.put(
    "/settings",
    response_model=PlatformSettingsPayload,
    summary="Update Platform Governance Settings",
)
def update_platform_settings(
    payload: PlatformSettingsPayload,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformSettingsPayload:
    return PlatformService.update_platform_settings(db, payload, admin_user)


@router.get(
    "/password-reset-requests",
    response_model=List[PasswordResetRequestResponse],
    summary="List Admin Password Reset Approval Requests (Super Admin Only)",
    description="Returns password reset requests submitted by Company Admins for Super Admin approval.",
)
def list_platform_password_reset_requests(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status (pending, approved, rejected, completed, all)"),
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> List[PasswordResetRequestResponse]:
    rows = AuthService.list_password_reset_requests(
        db,
        approver_role="super_admin",
        status_filter=status_filter,
    )
    return [PasswordResetRequestResponse(**row) for row in rows]


@router.post(
    "/password-reset-requests/{request_id}/approve",
    response_model=PasswordResetRequestApproveResponse,
    summary="Approve Admin Password Reset Request (Super Admin Only)",
)
def approve_platform_password_reset_request(
    request_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PasswordResetRequestApproveResponse:
    result = AuthService.approve_password_reset_request(
        db,
        request_id,
        reviewer=admin_user,
        expected_approver_role="super_admin",
    )
    return PasswordResetRequestApproveResponse(**result)


@router.post(
    "/password-reset-requests/{request_id}/reject",
    response_model=PasswordResetRequestResponse,
    summary="Reject Admin Password Reset Request (Super Admin Only)",
)
def reject_platform_password_reset_request(
    request_id: uuid.UUID,
    payload: Optional[PasswordResetRequestRejectInput] = None,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PasswordResetRequestResponse:
    result = AuthService.reject_password_reset_request(
        db,
        request_id,
        reviewer=admin_user,
        expected_approver_role="super_admin",
        reason=payload.reason if payload else None,
    )
    return PasswordResetRequestResponse(**result)
