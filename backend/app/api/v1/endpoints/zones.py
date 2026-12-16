from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db, require_admin, verify_site_access
from app.schemas.zones import (
    SiteZonesSummary,
    ZoneConfigCreate,
    ZoneConfigDeleteResponse,
    ZoneConfigResponse,
    ZoneConfigUpdate,
)
from app.services.zone_service import ZoneService

router = APIRouter()


@router.get(
    "",
    response_model=SiteZonesSummary,
    summary="Get Spatial Zones and Counting Lines for a Site",
    description="Returns polygon clear zones and counting lines configured for a site or camera angle.",
)
def get_zones(
    site_id: uuid.UUID = Query(..., description="Target site ID"),
    camera_id: Optional[str] = Query(default=None, description="Optional camera filter"),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SiteZonesSummary:
    """Retrieve spatial zones for site after verifying site access."""
    verify_site_access(site_id, current_user, db)
    return ZoneService.get_zones_for_site(db, site_id, camera_id=camera_id)


@router.post(
    "",
    response_model=ZoneConfigResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save Zone Configuration (Admin Only)",
    description="Saves a new polygon zone or counting line for a site with target classes and rules.",
)
def save_zone(
    payload: ZoneConfigCreate,
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
) -> ZoneConfigResponse:
    """Save zone or line geometry."""
    verify_site_access(payload.site_id, current_user, db)
    return ZoneService.save_zone(db, payload, actor_user_id=current_user.id, actor_user=current_user)


@router.put(
    "/{zone_id}",
    response_model=ZoneConfigResponse,
    summary="Update Zone Configuration (Admin Only)",
    description="Updates an existing polygon zone or counting line configuration (name, geometry, applicable classes, or active state).",
)
def update_zone(
    zone_id: uuid.UUID,
    payload: ZoneConfigUpdate,
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
) -> ZoneConfigResponse:
    """Update zone or line configuration."""
    return ZoneService.update_zone(db, zone_id, payload, actor_user_id=current_user.id, actor_user=current_user)


@router.delete(
    "/{zone_id}",
    response_model=ZoneConfigDeleteResponse,
    summary="Delete Zone Configuration (Admin Only)",
    description="Deletes an existing polygon zone or counting line configuration.",
)
def delete_zone(
    zone_id: uuid.UUID,
    current_user=Depends(require_admin),
    db: Session = Depends(get_db),
) -> ZoneConfigDeleteResponse:
    """Delete zone or line configuration."""
    return ZoneService.delete_zone(db, zone_id, actor_user_id=current_user.id, actor_user=current_user)
