from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload
from app.api.deps import get_accessible_site_ids, get_user_assigned_sites, verify_site_access
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models.agent_review import ChatSession
from app.models.inspections_media import Inspection, Media
from app.models.computer_vision import ZoneConfig
from app.models.users_sites import Company, Site, User
from app.schemas.sites import SiteCreate, SiteDetailResponse, SiteResponse, SiteUpdate


class SiteService:
    """Service encapsulating database queries for Sites."""

    @staticmethod
    def _resolve_user_company_id(db: Session, user: Optional[User]) -> Optional[uuid.UUID]:
        if user is None or (user.role or "").strip().lower() == "super_admin":
            return None
        if getattr(user, "company_id", None) is not None:
            return user.company_id
        comp_name = (getattr(user, "company_name", None) or "").strip()
        if comp_name:
            row = (
                db.query(Company.id)
                .filter(func.lower(Company.name) == comp_name.lower(), Company.is_active.is_(True))
                .first()
            )
            if row:
                return row[0]
        return None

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
        """List sites available to the user based on company ownership and RBAC clearance."""
        query = db.query(Site).options(joinedload(Site.company))
        if active_only:
            query = query.filter(Site.active.is_(True))

        user_role = (current_user.role or "").lower()
        company_id = cls._resolve_user_company_id(db, current_user)

        if user_role == "admin":
            if company_id is not None:
                query = query.filter(
                    Site.company_id == company_id,
                    or_(Site.user_id == current_user.id, Site.user_id.is_(None)),
                )
            else:
                query = query.filter(Site.user_id == current_user.id)
        elif user_role == "manager":
            accessible_ids = get_accessible_site_ids(db, current_user)
            if accessible_ids is not None:
                query = query.filter(Site.id.in_(accessible_ids) if accessible_ids else False)
            if company_id is not None:
                query = query.filter(Site.company_id == company_id)
            else:
                assigned_ids = [s.id for s in get_user_assigned_sites(db, current_user)]
                query = query.filter(
                    or_(Site.user_id == current_user.id, Site.id.in_(assigned_ids) if assigned_ids else False)
                )
        else:
            accessible_ids = get_accessible_site_ids(db, current_user)
            if accessible_ids is not None:
                query = query.filter(Site.id.in_(accessible_ids) if accessible_ids else False)
            if company_id is not None:
                query = query.filter(Site.company_id == company_id)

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
            supervisor_name=site.supervisor_name,
            active=site.active,
            metadata_json=site.metadata_json,
            created_at=site.created_at,
            updated_at=site.updated_at,
            total_inspections=total_inspections,
            active_zones_count=active_zones,
        )

    @classmethod
    def list_companies(
        cls, db: Session, current_user: Optional[User] = None
    ) -> List[Dict[str, Any]]:
        """List parent companies visible to the authenticated user.

        Fail closed: a non-super_admin caller whose company cannot be
        resolved sees no companies (previously all companies leaked).
        """
        if current_user is not None and (current_user.role or "").strip().lower() != "super_admin":
            company_id = cls._resolve_user_company_id(db, current_user)
            if company_id is None:
                # Fall back to deps resolution (site/supervision-derived company).
                try:
                    from app.api.deps import _resolve_user_company_id as _deps_resolve

                    company_id = _deps_resolve(db, current_user)
                except Exception:
                    company_id = None
            if company_id is None:
                return []
        query = db.query(Company).filter(Company.is_active.is_(True))
        company_id = cls._resolve_user_company_id(db, current_user)
        if company_id is not None:
            query = query.filter(Company.id == company_id)
        rows = query.order_by(
            Company.serial_no.asc().nulls_last(), Company.name.asc()
        ).all()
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
        actor_user: Optional[User] = None,
    ) -> SiteResponse:
        """Create a new physical site (Admin only), scoped to the admin's company."""
        existing = db.query(Site).filter(Site.name == payload.name.strip()).first()
        if existing:
            raise ConflictError(message=f"Site with name '{payload.name}' already exists.")

        resolved_actor = actor_user
        if resolved_actor is None and actor_user_id is not None:
            resolved_actor = db.query(User).filter(User.id == actor_user_id).first()

        actor_company_id = cls._resolve_user_company_id(db, resolved_actor)
        if resolved_actor is not None and (resolved_actor.role or "").strip().lower() == "super_admin":
            effective_company_id = payload.company_id
        elif actor_company_id is not None:
            effective_company_id = actor_company_id
        elif resolved_actor is not None:
            # Fail closed: payload company_id honored only by super_admin.
            effective_company_id = None
        else:
            effective_company_id = payload.company_id
        effective_user_id = (
            resolved_actor.id
            if resolved_actor is not None
            and (payload.user_id is None or (resolved_actor.role or "").lower() == "admin")
            else payload.user_id
        )

        if effective_company_id is not None:
            company = db.query(Company).filter(Company.id == effective_company_id, Company.is_active.is_(True)).first()
            if not company:
                raise NotFoundError(message=f"Company '{effective_company_id}' not found.")

        assigned_user: Optional[User] = None
        if effective_user_id is not None:
            assigned_user = db.query(User).filter(User.id == effective_user_id).first()
            if not assigned_user:
                raise NotFoundError(message=f"User '{effective_user_id}' not found.")

        supervisor_name_val = (getattr(payload, "supervisor_name", None) or "").strip() or None
        if supervisor_name_val is None:
            if assigned_user is not None:
                supervisor_name_val = assigned_user.name
            elif resolved_actor is not None:
                supervisor_name_val = resolved_actor.name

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
            supervisor_name=supervisor_name_val,
            company_id=effective_company_id,
            user_id=effective_user_id,
            active=active_val,
            metadata_json=payload.metadata_json,
        )
        db.add(site)
        db.flush()
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "site_created",
            actor=resolved_actor,
            site_id=site.id,
            company_id=site.company_id,
            target_type="site",
            target_id=site.id,
            details={
                "name": site.name,
                "type": site.type,
                "active": site.active,
            },
            commit=False,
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
        actor_user: Optional[User] = None,
    ) -> SiteResponse:
        """Update existing site details."""
        site = db.query(Site).filter(Site.id == site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{site_id}' not found.")

        resolved_actor = actor_user
        if resolved_actor is None and actor_user_id is not None:
            resolved_actor = db.query(User).filter(User.id == actor_user_id).first()
        if resolved_actor is not None:
            verify_site_access(site_id, resolved_actor, db)
            is_super = (resolved_actor.role or "").strip().lower() == "super_admin"
            if not is_super:
                fields_set = payload.model_fields_set
                if "company_id" in fields_set and payload.company_id != site.company_id:
                    raise ForbiddenError(
                        message="Only a super admin may change a site's company."
                    )
                if "user_id" in fields_set and payload.user_id != site.user_id:
                    raise ForbiddenError(
                        message="Only a super admin may change a site's assigned user."
                    )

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
        if "supervisor_name" in payload.model_fields_set:
            site.supervisor_name = (payload.supervisor_name or "").strip() or None
        if payload.active is not None:
            site.active = payload.active
        elif payload.is_active is not None:
            site.active = payload.is_active
        if payload.metadata_json is not None:
            site.metadata_json = payload.metadata_json

        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "site_updated",
            actor=resolved_actor,
            site_id=site.id,
            company_id=site.company_id,
            target_type="site",
            target_id=site.id,
            details={
                "name": site.name,
                "active": site.active,
                "updated_fields": sorted(payload.model_fields_set),
            },
            commit=False,
        )
        db.commit()
        db.refresh(site)
        return SiteResponse.model_validate(site)

    @classmethod
    def delete_site(
        cls,
        db: Session,
        site_id: uuid.UUID,
        current_user: User,
    ) -> dict:
        """Soft-delete a site by marking active=False while preserving historical records."""
        site = db.query(Site).filter(Site.id == site_id).first()
        if not site or not site.active:
            raise NotFoundError(message=f"Site '{site_id}' not found.")

        verify_site_access(site_id, current_user, db)
        site.active = False
        inspection_ids = [row[0] for row in db.query(Inspection.id).filter(Inspection.site_id == site_id).all()]
        media_ids = [row[0] for row in db.query(Media.id).filter(Media.site_id == site_id).all()]
        db.query(Inspection).filter(Inspection.site_id == site_id).update(
            {Inspection.is_active: False}, synchronize_session=False
        )
        db.query(Media).filter(Media.site_id == site_id).update(
            {Media.is_active: False}, synchronize_session=False
        )
        if inspection_ids:
            db.query(Media).filter(Media.inspection_id.in_(inspection_ids)).update(
                {Media.is_active: False}, synchronize_session=False
            )
        db.query(ChatSession).filter(ChatSession.site_id == site_id).update(
            {ChatSession.is_active: False}, synchronize_session=False
        )
        if media_ids:
            from sqlalchemy import text
            doc_ids = [str(value) for value in media_ids]
            db.execute(text("UPDATE document SET is_active = false WHERE doc_id::text = ANY(:ids)"), {"ids": doc_ids})
            db.execute(text("UPDATE document_chunks SET is_active = false WHERE doc_id::text = ANY(:ids)"), {"ids": doc_ids})
        db.query(ZoneConfig).filter(ZoneConfig.site_id == site_id).update(
            {ZoneConfig.is_active: False}, synchronize_session=False
        )
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "site_deleted",
            actor=current_user,
            site_id=site.id,
            company_id=site.company_id,
            target_type="site",
            target_id=site.id,
            details={
                "name": site.name,
                "active": False,
            },
            commit=False,
        )
        db.commit()
        return {
            "success": True,
            "is_active": False,
            "active": False,
            "message": f"Site '{site.name}' was deactivated.",
            "deleted_id": str(site.id),
        }
