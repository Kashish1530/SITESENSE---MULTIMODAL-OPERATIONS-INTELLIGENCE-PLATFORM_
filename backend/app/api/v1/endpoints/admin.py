from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db, require_admin, require_manager, require_super_admin
from app.models.users_sites import User
from app.schemas.admin import (
    AdminCompanyResponse,
    AdminSettingsSyncResponse,
    AdminStatsResponse,
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
    ManagementDashboardResponse,
    OrganizationSettingsPayload,
)
from app.schemas.auth import (
    PasswordResetRequestApproveResponse,
    PasswordResetRequestRejectInput,
    PasswordResetRequestResponse,
)
from app.schemas.common import PaginatedResponse
from app.schemas.audit import AuditEventResponse
from app.services.admin_service import AdminService
from app.services.auth_service import AuthService

router = APIRouter()


@router.get("/audit-events", response_model=PaginatedResponse[AuditEventResponse], summary="Query System Audit Events")
def list_audit_events(
    action: Optional[str] = Query(None, max_length=100),
    site_id: Optional[uuid.UUID] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AuditEventResponse]:
    from app.services.audit_service import AuditService

    items, total = AuditService.list_events(
        db, current_user, action=action, site_id=site_id, limit=limit, offset=offset
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("/privacy/purge", summary="Enforce PII & Document Retention Purge (Admin Only)")
def purge_expired_pii(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, int]:
    """Run retention & deletion sweep across expired uploaded documents and PII-bearing media metadata."""
    from app.services.audit_service import AuditService
    from app.services.pii_service import PIIService

    result = PIIService.purge_expired_records(db)
    AuditService.record_event(
        db,
        "pii_retention_purge_executed",
        actor=current_user,
        target_type="privacy_policy",
        details=result,
        commit=True,
    )
    return result


@router.get(
    "/directory",
    response_model=PaginatedResponse[AdminUserResponse],
    summary="List Organization User Directory",
    description="Returns active platform users and site memberships for authenticated workspace views.",
)
def list_user_directory(
    role: Optional[str] = Query(None, description="Filter by role (admin, manager, field, reviewer)"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AdminUserResponse]:
    """Authenticated read-only user directory backed by PostgreSQL, scoped to caller's company."""
    items, total = AdminService.list_users(
        db, role=role, limit=limit, offset=offset, current_user=current_user
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/team",
    response_model=PaginatedResponse[AdminUserResponse],
    summary="List Organization Team Users (Manager & Admin)",
    description="Returns company-scoped users for Manager and Admin team management.",
)
def list_team_users(
    role: Optional[str] = Query(None, description="Filter by role (manager, field, reviewer)"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AdminUserResponse]:
    items, total = AdminService.list_users(
        db, role=role, limit=limit, offset=offset, current_user=manager_user
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/team",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Reviewer or Field Inspector (Manager & Admin)",
    description="Allows Managers to provision Reviewer or Field Inspector accounts within their company.",
)
def create_team_user(
    payload: AdminUserCreate,
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    return AdminService.create_user(db, payload, manager_user, enforce_manager_roles=True)


@router.patch(
    "/team/{user_id}",
    response_model=AdminUserResponse,
    summary="Update Reviewer or Field Inspector (Manager & Admin)",
)
def update_team_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    return AdminService.update_user(db, user_id, payload, manager_user)


@router.delete(
    "/team/{user_id}",
    summary="Delete Reviewer or Field Inspector (Manager & Admin)",
)
def delete_team_user(
    user_id: uuid.UUID,
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> dict:
    return AdminService.delete_user(db, user_id, manager_user)


@router.get(
    "/users",
    response_model=PaginatedResponse[AdminUserResponse],
    summary="List All Platform Users (Admin Only)",
    description="Returns all registered users with their assigned roles, location columns, and site memberships.",
)
def list_users(
    role: Optional[str] = Query(None, description="Filter by role (admin, manager, field, reviewer)"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AdminUserResponse]:
    """Admin endpoint to list organization users scoped to the admin's company."""
    items, total = AdminService.list_users(
        db, role=role, limit=limit, offset=offset, current_user=admin_user
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/users",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Provision New User (Admin Only)",
    description="Creates a new user account with hashed password and optional site membership assignment.",
)
def create_user(
    payload: AdminUserCreate,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    """Admin endpoint to provision a new user."""
    return AdminService.create_user(db, payload, admin_user)


@router.get(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    summary="Get Single User Details (Admin Only)",
    description="Returns complete user profile and all database columns for a given user ID.",
)
def get_user(
    user_id: uuid.UUID,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    """Admin endpoint to inspect a single system user."""
    return AdminService.get_user(db, user_id, current_user=admin_user)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    summary="Update User Profile, Role, or Sites (Admin Only)",
    description="Updates user attributes (first_name, last_name, email, password, role, supervision, company_id, site_id, site_ids, gender, country, state, city, pincode). Automatically syncs site supervision links, linked companies, and audit trail.",
)
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    """Admin endpoint to update user settings."""
    return AdminService.update_user(db, user_id, payload, admin_user)


@router.delete(
    "/users/{user_id}",
    summary="Delete User Account (Admin Only)",
)
def delete_user(
    user_id: uuid.UUID,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Admin endpoint to soft-delete a user account within the admin's company."""
    return AdminService.delete_user(db, user_id, admin_user)


@router.get(
    "/stats",
    response_model=AdminStatsResponse,
    summary="Platform Overview Metrics",
    description="Aggregates platform metrics (total users, sites, inspections, findings, tickets, and overall pass rate).",
)
def get_system_stats(
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> AdminStatsResponse:
    """Retrieve platform-wide operational statistics scoped to caller's company."""
    return AdminService.get_system_stats(db, current_user=manager_user)


@router.get(
    "/dashboard",
    response_model=ManagementDashboardResponse,
    summary="Cross-Site Management Dashboard Metrics (Feature 6.7)",
    description=(
        "Computes inspections over time, pass and fail rates, most frequently failing rules, "
        "sites ranked by risk, and items pending review directly from database records with "
        "optional site and date range filters."
    ),
)
def get_management_dashboard(
    site_id: Optional[uuid.UUID] = Query(None, description="Filter dashboard metrics by site UUID"),
    from_date: Optional[str] = Query(None, description="Inclusive start date (YYYY-MM-DD or ISO-8601)"),
    to_date: Optional[str] = Query(None, description="Inclusive end date (YYYY-MM-DD or ISO-8601)"),
    manager_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> ManagementDashboardResponse:
    """Return DB-grounded Management Dashboard metrics for Managers and Admins."""
    return AdminService.get_management_dashboard(
        db,
        site_id=site_id,
        from_date=from_date,
        to_date=to_date,
        current_user=manager_user,
    )


@router.get(
    "/cache-metrics",
    response_model=Dict[str, Any],
    summary="Semantic & Document Cache Cost/Latency Metrics",
    description="Returns before/after cost and latency savings from exact, semantic, and document caching (Feature 3.10).",
)
def get_cache_metrics(
    _manager: User = Depends(require_manager),
) -> Dict[str, Any]:
    """Retrieve measured cost and latency reduction percentages from caching."""
    from genai.caching.cache_manager import cache_manager

    return cache_manager.get_metrics_report()


@router.post(
    "/cache-clear",
    response_model=Dict[str, Any],
    summary="Clear Request & Document Cache (Admin Only)",
    description="Clears in-memory exact, semantic, and document caches.",
)
def clear_cache_entries(
    _admin: User = Depends(require_admin),
) -> Dict[str, Any]:
    """Flush cached responses while retaining cumulative telemetry or resetting."""
    from genai.caching.cache_manager import cache_manager

    cache_manager.clear()
    return {"cleared": True, "metrics": cache_manager.get_metrics_report()}


@router.get(
    "/companies",
    response_model=List[AdminCompanyResponse],
    summary="List Registered Companies (Synced from Platform Super Admin)",
)
def list_admin_companies(
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AdminCompanyResponse]:
    """Return the authenticated admin's registered organization with site counts."""
    from app.services.platform_service import PlatformService

    return PlatformService.list_admin_companies(db, current_user=admin_user)


@router.get(
    "/settings",
    response_model=AdminSettingsSyncResponse,
    summary="Get Synced Platform Governance & Organization Settings (Admin Only)",
)
def get_admin_settings(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminSettingsSyncResponse:
    """Return both Super Admin platform settings and persisted organization settings."""
    from app.services.platform_service import PlatformService

    return PlatformService.get_admin_settings_sync(db)


@router.put(
    "/settings",
    response_model=AdminSettingsSyncResponse,
    summary="Save Organization Governance Settings (Super Admin Only)",
)
def update_admin_settings(
    payload: OrganizationSettingsPayload,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> AdminSettingsSyncResponse:
    """Persist Company Admin organization settings to PostgreSQL and record audit log."""
    from app.services.platform_service import PlatformService

    return PlatformService.update_organization_settings(db, payload, admin_user)


@router.get(
    "/password-reset-requests",
    response_model=List[PasswordResetRequestResponse],
    summary="List Role Password Reset Approval Requests (Admin Only)",
    description="Returns password reset requests submitted by non-admin organization roles for Admin approval.",
)
def list_admin_password_reset_requests(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status (pending, approved, rejected, completed, all)"),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[PasswordResetRequestResponse]:
    rows = AuthService.list_password_reset_requests(
        db,
        approver_role="admin",
        company_id=admin_user.company_id,
        status_filter=status_filter,
    )
    return [PasswordResetRequestResponse(**row) for row in rows]


@router.post(
    "/password-reset-requests/{request_id}/approve",
    response_model=PasswordResetRequestApproveResponse,
    summary="Approve Role Password Reset Request (Admin Only)",
)
def approve_admin_password_reset_request(
    request_id: uuid.UUID,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PasswordResetRequestApproveResponse:
    result = AuthService.approve_password_reset_request(
        db,
        request_id,
        reviewer=admin_user,
        expected_approver_role="admin",
    )
    return PasswordResetRequestApproveResponse(**result)


@router.post(
    "/password-reset-requests/{request_id}/reject",
    response_model=PasswordResetRequestResponse,
    summary="Reject Role Password Reset Request (Admin Only)",
)
def reject_admin_password_reset_request(
    request_id: uuid.UUID,
    payload: Optional[PasswordResetRequestRejectInput] = None,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PasswordResetRequestResponse:
    result = AuthService.reject_password_reset_request(
        db,
        request_id,
        reviewer=admin_user,
        expected_approver_role="admin",
        reason=payload.reason if payload else None,
    )
    return PasswordResetRequestResponse(**result)
