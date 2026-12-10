from datetime import date
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker, get_db
from app.models.users_sites import User
from app.schemas.analytics import ManagementDashboardResponse
from app.services.analytics_service import get_management_dashboard

router = APIRouter()

require_dashboard_access = RoleChecker(["admin", "manager", "supervisor", "reviewer"])


@router.get(
    "/management-dashboard",
    response_model=ManagementDashboardResponse,
    summary="Get Management Dashboard Metrics",
    description="Returns cross-site inspection trends, pass/fail rates, failing rules, risk-ranked sites, and pending reviews computed from PostgreSQL.",
)
def read_management_dashboard(
    site_id: Optional[uuid.UUID] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    current_user: User = Depends(require_dashboard_access),
    db: Session = Depends(get_db),
) -> ManagementDashboardResponse:
    return get_management_dashboard(
        db=db,
        user=current_user,
        site_id=site_id,
        start_date=start_date,
        end_date=end_date,
    )
