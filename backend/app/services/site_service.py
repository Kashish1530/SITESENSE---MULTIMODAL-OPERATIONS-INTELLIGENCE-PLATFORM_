from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload
from app.api.deps import verify_site_access
from app.core.exceptions import ConflictError, NotFoundError
from app.models.inspections_media import Inspection
from app.models.computer_vision import ZoneConfig
from app.models.users_sites import Company, Site, SiteMembership, User
from app.schemas.sites import SiteCreate, SiteDetailResponse, SiteResponse, SiteUpdate


class SiteService:
    """Service encapsulating database queries for Sites."""

    @classmethod
    def list_sites(
        cls,
        db: Session,
        current_user: User,
        *,
        limit: int = 50,
        offset: int = 0,
        active_only: bool = True,
    ) -> Tuple[List[SiteResponse], int]:
        """List sites available to the user based on RBAC clearance."""
        query = db.query(Site).options(joinedload(Site.company))
        if active_only:
            query = query.filter(Site.active.is_(True))

        user_role = (current_user.role or "").lower()
        # Field and Reviewer users are filtered to sites via SiteMembership
        if user_role not in ("admin", "manager"):
            member_site_subquery = db.query(SiteMembership.site_id).filter(
                SiteMembership.user_id == current_user.id
            )
            query = query.filter(Site.id.in_(member_site_subquery))

        total = query.count()
        sites = query.order_by(Site.name).offset(offset).limit(limit).all()

        responses = [SiteResponse.model_validate(s) for s in sites]
        return responses, total

    @classmethod
    def get_site(cls, db: Session, site_id: uuid.UUID, current_user: User) -> SiteDetailResponse:
        """Fetch single site detail and verify user has clearance."""
        site = db.query(Site).filter(Site.id == site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{site_id}' not found.")

        verify_site_access(site_id, current_user, db)

        total_inspections = db.query(Inspection).filter(Inspection.site_id == site_id).count()
        active_zones = db.query(ZoneConfig).filter(ZoneConfig.site_id == site_id, ZoneConfig.is_active.is_(True)).count()

        return SiteDetailResponse(
            id=site.id,
            name=site.name,
            type=site.type,
            location=site.location,
            active=site.active,
            metadata_json=site.metadata_json,
            created_at=site.created_at,
            updated_at=site.updated_at,
            total_inspections=total_inspections,
            active_zones_count=active_zones,
        )

    @classmethod
    def list_companies(cls, db: Session) -> List[Dict[str, Any]]:
        """List parent companies for site assignment."""
        rows = (
            db.query(Company)
            .order_by(Company.serial_no.asc().nulls_last(), Company.name.asc())
            .all()
        )
        return [
            {
                "id": str(c.id),
                "serial_no": c.serial_no,
                "name": c.name,
                "code": c.code,
                "industry": c.industry,
            }
            for c in rows
        ]

    @classmethod
    def create_site(
        cls,
        db: Session,
        payload: SiteCreate,
        actor_user_id: Optional[uuid.UUID] = None,
    ) -> SiteResponse:
        """Create a new physical site (Admin only)."""
        existing = db.query(Site).filter(Site.name == payload.name.strip()).first()
        if existing:
            raise ConflictError(message=f"Site with name '{payload.name}' already exists.")

        if payload.company_id is not None:
            company = db.query(Company).filter(Company.id == payload.company_id).first()
            if not company:
                raise NotFoundError(message=f"Company '{payload.company_id}' not found.")

        if payload.user_id is not None:
            assigned_user = db.query(User).filter(User.id == payload.user_id).first()
            if not assigned_user:
                raise NotFoundError(message=f"User '{payload.user_id}' not found.")

        city_val = (payload.city or "").strip() or (
            (payload.location or "").strip()
            if payload.location and payload.location != "Operational Zone"
            else ""
        )
        state_val = (payload.state or "").strip() or None
        country_val = (payload.country or "").strip() or None
        pincode_val = (payload.pincode or "").strip() or None
        active_val = bool(payload.active and payload.is_active)

        site = Site(
            name=payload.name.strip(),
            type=payload.type.strip(),
            city=city_val[:100] if city_val else None,
            state=state_val[:100] if state_val else None,
            country=country_val[:100] if country_val else None,
            pincode=pincode_val[:20] if pincode_val else None,
            company_id=payload.company_id,
            user_id=payload.user_id,
            active=active_val,
            metadata_json=payload.metadata_json,
        )
        db.add(site)
        db.flush()

        # Link company-level admins automatically via SiteMembership
        if site.company_id is not None:
            company_admins = (
                db.query(User)
                .filter(User.company_id == site.company_id, User.role == "admin")
                .all()
            )
            for adm in company_admins:
                db.add(SiteMembership(user_id=adm.id, site_id=site.id))
        if site.user_id is not None:
            has_lead = (
                db.query(SiteMembership)
                .filter(SiteMembership.user_id == site.user_id, SiteMembership.site_id == site.id)
                .first()
            )
            if not has_lead:
                db.add(SiteMembership(user_id=site.user_id, site_id=site.id))
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            action="create_site",
            entity_type="site",
            entity_id=site.id,
            user_id=actor_user_id,
            details={
                "name": site.name,
                "type": site.type,
                "city": site.city,
                "state": site.state,
                "country": site.country,
                "pincode": site.pincode,
                "company_id": str(site.company_id) if site.company_id else None,
                "user_id": str(site.user_id) if site.user_id else None,
                "active": site.active,
            },
        )
        db.commit()
        db.refresh(site)
        return SiteResponse.model_validate(site)

    @classmethod
    def update_site(
        cls,
        db: Session,
        site_id: uuid.UUID,
        payload: SiteUpdate,
        actor_user_id: Optional[uuid.UUID] = None,
    ) -> SiteResponse:
        """Update existing site details."""
        site = db.query(Site).filter(Site.id == site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{site_id}' not found.")

        if payload.name is not None:
            site.name = payload.name.strip()
        if payload.type is not None:
            site.type = payload.type.strip()
        if payload.city is not None:
            site.city = payload.city.strip()[:100] or None
        elif payload.location is not None:
            site.location = payload.location.strip()
        if payload.state is not None:
            site.state = payload.state.strip()[:100] or None
        if payload.country is not None:
            site.country = payload.country.strip()[:100] or None
        if payload.pincode is not None:
            site.pincode = payload.pincode.strip()[:20] or None
        if payload.company_id is not None:
            site.company_id = payload.company_id
        if payload.user_id is not None:
            site.user_id = payload.user_id
        if payload.active is not None:
            site.active = payload.active
        elif payload.is_active is not None:
            site.active = payload.is_active
        if payload.metadata_json is not None:
            site.metadata_json = payload.metadata_json

        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            action="update_site",
            entity_type="site",
            entity_id=site.id,
            user_id=actor_user_id,
            details={
                "name": site.name,
                "updated_fields": payload.model_dump(exclude_unset=True, mode="json"),
            },
        )
        db.commit()
        db.refresh(site)
        return SiteResponse.model_validate(site)
