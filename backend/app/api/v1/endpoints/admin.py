from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db, require_admin, require_manager
from app.models.users_sites import User
from app.schemas.admin import (
    AdminCompanyResponse,
    AdminSettingsSyncResponse,
    AdminStatsResponse,
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
    AuditLogResponse,
    ManagementDashboardResponse,
    OrganizationSettingsPayload,
)
from app.schemas.common import PaginatedResponse
from app.services.admin_service import AdminService

router = APIRouter()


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
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AdminUserResponse]:
    """Authenticated read-only user directory backed by PostgreSQL."""
    items, total = AdminService.list_users(
        db, role=role, is_active=True, limit=limit, offset=offset
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/users",
    response_model=PaginatedResponse[AdminUserResponse],
    summary="List All Platform Users (Admin Only)",
    description="Returns all registered users with their assigned roles, active status, and site memberships.",
)
def list_users(
    role: Optional[str] = Query(None, description="Filter by role (admin, manager, field, reviewer)"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AdminUserResponse]:
    """Admin endpoint to list system users."""
    items, total = AdminService.list_users(
        db, role=role, is_active=is_active, limit=limit, offset=offset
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
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    """Admin endpoint to inspect a single system user."""
    return AdminService.get_user(db, user_id)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    summary="Update User Profile, Role, Site, or Status (Admin Only)",
    description="Updates user attributes (name, email, password, role, supervision, company_id, site_id, site_ids, gender, address, is_active). Automatically syncs site_memberships, normalized addresses, token_version, and audit trail.",
)
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdate,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserResponse:
    """Admin endpoint to update user settings."""
    return AdminService.update_user(db, user_id, payload, admin_user)


@router.get(
    "/audit-logs",
    response_model=PaginatedResponse[AuditLogResponse],
    summary="Query System Audit Logs (Admin Only)",
    description="Retrieves system audit log entries recording uploads, approvals, reviews, agent runs, and config changes.",
)
def list_audit_logs(
    user_id: Optional[uuid.UUID] = Query(None, description="Filter by user ID"),
    action: Optional[str] = Query(None, description="Filter by action type"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type (media, ticket, finding, extraction, agent_run, rule, zone_config, site, policy, user)"),
    entity_id: Optional[uuid.UUID] = Query(None, description="Filter by entity UUID"),
    since: Optional[datetime] = Query(None, description="Filter entries created at or after ISO timestamp"),
    until: Optional[datetime] = Query(None, description="Filter entries created at or before ISO timestamp"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AuditLogResponse]:
    """Admin endpoint to inspect system audit trail."""
    items, total = AdminService.list_audit_logs(
        db,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/audit-logs/reconstruct/{entity_type}/{entity_id}",
    response_model=List[AuditLogResponse],
    summary="Reconstruct Entity Audit History (Admin Only)",
    description="Returns chronological audit entries for an approval, review, upload, config change, or agent action.",
)
def reconstruct_entity_audit_history(
    entity_type: str,
    entity_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AuditLogResponse]:
    """Reconstruct complete timeline of an entity from the audit log."""
    from app.services.audit_service import AuditService

    return AuditService.reconstruct_entity_history(
        db, entity_type=entity_type, entity_id=entity_id
    )


@router.get(
    "/stats",
    response_model=AdminStatsResponse,
    summary="Platform Overview Metrics",
    description="Aggregates platform metrics (total users, sites, inspections, findings, tickets, and overall pass rate).",
)
def get_system_stats(
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> AdminStatsResponse:
    """Retrieve platform-wide operational statistics."""
    return AdminService.get_system_stats(db)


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
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> ManagementDashboardResponse:
    """Return DB-grounded Management Dashboard metrics for Managers and Admins."""
    return AdminService.get_management_dashboard(
        db,
        site_id=site_id,
        from_date=from_date,
        to_date=to_date,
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
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> List[AdminCompanyResponse]:
    """Return all registered organizations managed by Super Admins with site counts."""
    from app.services.platform_service import PlatformService

    return PlatformService.list_admin_companies(db)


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
    summary="Save Organization Governance Settings (Admin Only)",
)
def update_admin_settings(
    payload: OrganizationSettingsPayload,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminSettingsSyncResponse:
    """Persist Company Admin organization settings to PostgreSQL and record audit log."""
    from app.services.platform_service import PlatformService

    return PlatformService.update_organization_settings(db, payload, admin_user)
