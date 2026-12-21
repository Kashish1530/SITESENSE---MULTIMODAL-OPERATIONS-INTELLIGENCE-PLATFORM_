from typing import Any, Dict, List, Optional
import uuid
from sqlalchemy.orm import Session
from app.api.deps import verify_site_access
from app.core.exceptions import NotFoundError
from app.models.computer_vision import ZoneConfig
from app.models.users_sites import Site, User


def _resolve_actor(db: Session, actor_user, actor_user_id):
    if actor_user is not None:
        return actor_user
    if actor_user_id is not None:
        return db.query(User).filter(User.id == actor_user_id).first()
    return None
from app.schemas.zones import (
    SiteZonesSummary,
    ZoneConfigCreate,
    ZoneConfigDeleteResponse,
    ZoneConfigResponse,
    ZoneConfigUpdate,
)

# Canonical YOLO best_3.pt / best_2.pt class name -> integer ID map
_CANONICAL_CLASS_NAME_TO_ID: Dict[str, int] = {
    "person": 0,
    "safety_helmet": 1,
    "safety_vest": 2,
    "fire_extinguisher": 3,
    "fire_hose": 4,
    "pallet": 5,
    "fire": 6,
    "spill": 7,
    "safety_signage": 8,
    "exit_sign": 9,
    "empty_shelf": 10,
    "forklift": 11,
    "vehicle": 12,
    "obstacle": 13,
    "machinery": 14,
    "safety_cone": 15,
}
_CLASS_ID_TO_CANONICAL_NAME: Dict[int, str] = {v: k for k, v in _CANONICAL_CLASS_NAME_TO_ID.items()}
_CLASS_ALIASES: Dict[str, str] = {
    "helmet": "safety_helmet",
    "hardhat": "safety_helmet",
    "vest": "safety_vest",
    "debris": "obstacle",
    "truck": "vehicle",
}


class ZoneService:
    """Service encapsulating database queries and geometry/class normalization for Site Zones and Counting Lines."""

    @staticmethod
    def normalize_class_names(applicable_classes: Optional[List[Any]]) -> List[str]:
        """Normalize frontend class IDs/labels and numeric IDs to canonical pipeline class names."""
        normalized: List[str] = []
        for raw in applicable_classes or []:
            if isinstance(raw, int) and raw in _CLASS_ID_TO_CANONICAL_NAME:
                cname = _CLASS_ID_TO_CANONICAL_NAME[raw]
            else:
                text = str(raw).strip().lower()
                if not text:
                    continue
                if text.isdigit() and int(text) in _CLASS_ID_TO_CANONICAL_NAME:
                    cname = _CLASS_ID_TO_CANONICAL_NAME[int(text)]
                else:
                    if text.startswith("demo-"):
                        text = text[5:]
                    text = text.replace("-", "_").replace(" ", "_")
                    cname = _CLASS_ALIASES.get(text, text)
            if cname not in normalized:
                normalized.append(cname)
        return normalized

    @classmethod
    def class_names_to_ids(cls, applicable_classes: Optional[List[Any]]) -> List[int]:
        """Convert applicable_classes labels or IDs into sorted YOLO class IDs."""
        ids: List[int] = []
        for cname in cls.normalize_class_names(applicable_classes):
            cid = _CANONICAL_CLASS_NAME_TO_ID.get(cname)
            if cid is not None and cid not in ids:
                ids.append(cid)
        return ids

    @staticmethod
    def scale_coordinates_to_pixels(
        coordinates: Optional[List[Any]],
        width: int,
        height: int,
        rules_config: Optional[Dict[str, Any]] = None,
    ) -> List[List[float]]:
        """
        Parse zone/line coordinates ({x, y} or [x, y]) and scale normalized UI coordinates
        (either 0..100 percentage space or 0..1 unit space) into pixel space for (width, height).
        """
        raw_pts: List[List[float]] = []
        raw_has_fractional = False
        for pt in coordinates or []:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                x_val, y_val = float(pt["x"]), float(pt["y"])
            elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
                x_val, y_val = float(pt[0]), float(pt[1])
            else:
                continue
            if (x_val % 1.0) != 0.0 or (y_val % 1.0) != 0.0:
                raw_has_fractional = True
            raw_pts.append([x_val, y_val])

        if not raw_pts:
            return []

        cfg = rules_config if isinstance(rules_config, dict) else {}
        coord_space = str(cfg.get("coordinate_space") or "").strip().lower()
        max_coord = max(max(abs(px), abs(py)) for px, py in raw_pts)
        min_coord = min(min(px, py) for px, py in raw_pts)

        scale_x, scale_y = 1.0, 1.0
        if coord_space in ("normalized_100", "percentage", "pct"):
            scale_x, scale_y = float(width) / 100.0, float(height) / 100.0
        elif coord_space in ("normalized_1", "unit"):
            scale_x, scale_y = float(width), float(height)
        elif coord_space == "pixel":
            scale_x, scale_y = 1.0, 1.0
        elif min_coord >= 0.0:
            if max_coord <= 1.0 and max_coord > 0.0 and (width > 2 or height > 2):
                scale_x, scale_y = float(width), float(height)
            elif max_coord <= 100.0 and raw_has_fractional and (width > 100 or height > 100):
                scale_x, scale_y = float(width) / 100.0, float(height) / 100.0

        return [[round(px * scale_x, 2), round(py * scale_y, 2)] for px, py in raw_pts]

    @classmethod
    def get_active_zones_for_evaluation(
        cls,
        db: Session,
        site_id: uuid.UUID,
        camera_id: Optional[str] = None,
    ) -> List[ZoneConfig]:
        """Fetch active ZoneConfig rows for a site, honoring optional camera_id affinity."""
        zones = (
            db.query(ZoneConfig)
            .filter(ZoneConfig.site_id == site_id, ZoneConfig.is_active.is_(True))
            .all()
        )
        if not camera_id:
            return zones
        cam_norm = str(camera_id).strip()
        return [
            z for z in zones
            if not z.camera_id or str(z.camera_id).strip() == cam_norm
        ]

    @classmethod
    def get_zones_for_site(
        cls,
        db: Session,
        site_id: uuid.UUID,
        camera_id: Optional[str] = None,
    ) -> SiteZonesSummary:
        """Retrieve all spatial zones and counting lines for a given site."""
        site = db.query(Site).filter(Site.id == site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{site_id}' not found.")

        query = db.query(ZoneConfig).filter(
            ZoneConfig.site_id == site_id,
            ZoneConfig.is_active.is_(True),
        )
        if camera_id:
            query = query.filter(ZoneConfig.camera_id == camera_id)

        configs = query.all()
        zones = [ZoneConfigResponse.model_validate(z) for z in configs if z.zone_type == "polygon"]
        lines = [ZoneConfigResponse.model_validate(z) for z in configs if z.zone_type == "counting_line"]

        return SiteZonesSummary(site_id=site_id, zones=zones, lines=lines)

    @classmethod
    def save_zone(
        cls,
        db: Session,
        payload: ZoneConfigCreate,
        actor_user_id: Optional[uuid.UUID] = None,
        actor_user: Optional[User] = None,
    ) -> ZoneConfigResponse:
        """Save a new polygon zone or counting line (Admin only)."""
        site = db.query(Site).filter(Site.id == payload.site_id).first()
        if not site:
            raise NotFoundError(message=f"Site '{payload.site_id}' not found.")
        actor = _resolve_actor(db, actor_user, actor_user_id)
        if actor is not None:
            verify_site_access(payload.site_id, actor, db)

        zone = ZoneConfig(
            site_id=payload.site_id,
            camera_id=payload.camera_id,
            name=payload.name.strip(),
            zone_type=payload.zone_type.strip(),
            coordinates=payload.coordinates,
            applicable_classes=payload.applicable_classes,
            rules_config=payload.rules_config,
            is_active=payload.is_active,
        )
        db.add(zone)
        db.flush()
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "zone_created",
            actor=actor,
            site_id=zone.site_id,
            target_type="zone_config",
            target_id=zone.id,
            details={
                "name": zone.name,
                "zone_type": zone.zone_type,
                "camera_id": zone.camera_id,
                "is_active": zone.is_active,
            },
            commit=False,
        )
        db.commit()
        db.refresh(zone)
        return ZoneConfigResponse.model_validate(zone)

    @classmethod
    def update_zone(
        cls,
        db: Session,
        zone_id: uuid.UUID,
        payload: ZoneConfigUpdate,
        actor_user_id: Optional[uuid.UUID] = None,
        actor_user: Optional[User] = None,
    ) -> ZoneConfigResponse:
        """Update an existing polygon zone or counting line (Admin only)."""
        zone = db.query(ZoneConfig).filter(ZoneConfig.id == zone_id, ZoneConfig.is_active.is_(True)).first()
        if not zone:
            raise NotFoundError(message=f"Zone '{zone_id}' not found.")
        actor = _resolve_actor(db, actor_user, actor_user_id)
        if actor is not None:
            verify_site_access(zone.site_id, actor, db)

        updates = payload.model_dump(exclude_unset=True)
        for field_name, value in updates.items():
            if field_name in ("name", "zone_type") and isinstance(value, str):
                value = value.strip()
            setattr(zone, field_name, value)

        db.flush()
        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "zone_updated",
            actor=actor,
            site_id=zone.site_id,
            target_type="zone_config",
            target_id=zone.id,
            details={
                "name": zone.name,
                "zone_type": zone.zone_type,
                "camera_id": zone.camera_id,
                "is_active": zone.is_active,
                "updated_fields": sorted(updates.keys()),
            },
            commit=False,
        )
        db.commit()
        db.refresh(zone)
        return ZoneConfigResponse.model_validate(zone)

    @classmethod
    def delete_zone(
        cls,
        db: Session,
        zone_id: uuid.UUID,
        actor_user_id: Optional[uuid.UUID] = None,
        actor_user: Optional[User] = None,
    ) -> ZoneConfigDeleteResponse:
        """Delete an existing zone or counting line (Admin only)."""
        zone = db.query(ZoneConfig).filter(ZoneConfig.id == zone_id).first()
        if not zone:
            raise NotFoundError(message=f"Zone '{zone_id}' not found.")
        actor = _resolve_actor(db, actor_user, actor_user_id)
        if actor is not None:
            verify_site_access(zone.site_id, actor, db)

        site_id = str(zone.site_id)
        zone_name = zone.name
        camera_id = zone.camera_id
        zone.is_active = False

        from app.services.audit_service import AuditService

        AuditService.record_event(
            db,
            "zone_deleted",
            actor=actor,
            site_id=zone.site_id,
            target_type="zone_config",
            target_id=zone.id,
            details={
                "site_id": site_id,
                "name": zone_name,
                "camera_id": camera_id,
                "is_active": False,
            },
            commit=False,
        )
        db.commit()
        return ZoneConfigDeleteResponse(status="deleted", id=zone_id)
