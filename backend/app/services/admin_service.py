from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, joinedload
from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.models.agent_review import Ticket
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding
from app.models.system import AuditLog
from app.models.users_sites import Company, RefreshToken, Site, SiteMembership, User
from app.schemas.admin import (
    AdminStatsResponse,
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
    AuditLogResponse,
)

_ALLOWED_MANAGED_ROLES = {"admin", "manager", "field", "reviewer"}
_MULTI_SITE_ROLES = {"admin", "reviewer", "supervisor", "super_admin"}
_ROLE_ALIASES = {"employee": "field", "supervisor": "reviewer"}


def _normalize_managed_role(raw_role: str) -> str:
    normalized = (raw_role or "").strip().lower()
    normalized = _ROLE_ALIASES.get(normalized, normalized)
    if normalized not in _ALLOWED_MANAGED_ROLES:
        raise BadRequestError(
            message=f"Unsupported role '{raw_role}'. Must be one of: admin, manager, field, reviewer."
        )
    return normalized


def _normalize_address(
    existing: Optional[Dict[str, Any]],
    payload_address: Optional[Dict[str, Any]],
    *,
    address_provided: bool,
    city: Optional[str],
    city_provided: bool,
    state: Optional[str],
    state_provided: bool,
    country: Optional[str],
    country_provided: bool,
    pincode: Optional[str],
    pincode_provided: bool,
) -> Optional[Dict[str, str]]:
    if address_provided:
        base: Dict[str, Any] = dict(payload_address or {})
    else:
        base = dict(existing or {})

    field_updates = (
        ("city", city, city_provided),
        ("state", state, state_provided),
        ("country", country, country_provided),
        ("pincode", pincode, pincode_provided),
    )
    for key, val, provided in field_updates:
        if provided:
            cleaned = (val or "").strip()
            if cleaned:
                base[key] = cleaned
            else:
                base.pop(key, None)

    cleaned_addr: Dict[str, str] = {}
    for key in ("city", "state", "country", "pincode"):
        val = base.get(key)
        if val is not None and str(val).strip():
            cleaned_addr[key] = str(val).strip()
    return cleaned_addr or None


def _apply_user_address_columns(
    user: User,
    addr_dict: Optional[Dict[str, str]],
) -> None:
    """Persist country, state, city, pincode directly onto User columns."""
    clean = addr_dict or {}
    user.country = clean.get("country")
    user.state = clean.get("state")
    user.city = clean.get("city")
    user.pincode = clean.get("pincode")


def _derive_primary_site_id(user: User, ordered_ids: List[uuid.UUID]) -> Optional[uuid.UUID]:
    role_low = (user.role or "").strip().lower()
    if role_low in _MULTI_SITE_ROLES:
        return None
    return ordered_ids[0] if ordered_ids else None


def _sync_supervisor_memberships_for_manager_impl(
    db: Session,
    manager_user: User,
    *,
    site_id: Optional[uuid.UUID] = None,
) -> None:
    """Ensure the supervising user holds SiteMembership access to their manager's assigned site."""
    target_site_id = site_id or (_ordered_site_ids(manager_user)[0] if _ordered_site_ids(manager_user) else None)
    if (manager_user.role or "").lower() != "manager" or target_site_id is None:
        return
    sup_text = (manager_user.supervision or "").strip()
    if not sup_text:
        return
    sup_lower = sup_text.lower()
    candidates = db.query(User).filter(User.role.in_(("reviewer", "supervisor"))).all()
    for cand in candidates:
        if _format_user_full_name(cand).lower() == sup_lower or (cand.email or "").lower() == sup_lower:
            exists = (
                db.query(SiteMembership)
                .filter(
                    SiteMembership.user_id == cand.id,
                    SiteMembership.site_id == target_site_id,
                )
                .first()
            )
            if not exists:
                db.add(SiteMembership(user_id=cand.id, site_id=target_site_id))
            break


def _sync_site_membership_impl(
    db: Session,
    user: User,
    *,
    site_id: Optional[uuid.UUID] = None,
    site_ids: Optional[List[uuid.UUID]] = None,
    site_id_provided: bool = False,
    site_ids_provided: bool = False,
) -> None:
    role_low = (user.role or "").strip().lower()
    is_multi_site = role_low in _MULTI_SITE_ROLES

    # Store every user's site access cleanly in site_memberships (no users.site_id column)
    if is_multi_site and not site_ids_provided and not (site_id_provided and site_id is not None):
        if role_low == "admin" and user.company_id is not None:
            existing_count = (
                db.query(SiteMembership)
                .filter(SiteMembership.user_id == user.id)
                .count()
            )
            if existing_count == 0:
                company_sites = (
                    db.query(Site)
                    .filter(Site.company_id == user.company_id, Site.active.is_(True))
                    .all()
                )
                for c_site in company_sites:
                    db.add(SiteMembership(user_id=user.id, site_id=c_site.id))
                db.flush()
                db.expire(user, ["site_memberships"])
        return

    desired_ids: List[uuid.UUID] = []
    if site_ids_provided:
        for sid in site_ids or []:
            if sid not in desired_ids:
                desired_ids.append(sid)
        if site_id_provided and site_id is not None and site_id not in desired_ids:
            desired_ids.insert(0, site_id)
    elif site_id_provided:
        if is_multi_site and site_id is not None:
            for mem in (
                db.query(SiteMembership).filter(SiteMembership.user_id == user.id).all()
            ):
                if mem.site_id not in desired_ids:
                    desired_ids.append(mem.site_id)
            if site_id not in desired_ids:
                desired_ids.append(site_id)
        elif site_id is not None:
            desired_ids = [site_id]
    else:
        return

    site_rows: List[Site] = []
    for sid in desired_ids:
        site_obj = db.query(Site).filter(Site.id == sid).first()
        if not site_obj:
            raise NotFoundError(message=f"Site '{sid}' not found.")
        site_rows.append(site_obj)

    if user.company_id is None:
        for site_obj in site_rows:
            if site_obj.company_id is not None:
                user.company_id = site_obj.company_id
                comp_row = db.query(Company).filter(Company.id == site_obj.company_id).first()
                if comp_row is not None:
                    user.company_name = comp_row.name
                break

    existing_rows = (
        db.query(SiteMembership).filter(SiteMembership.user_id == user.id).all()
    )
    existing_ids = {row.site_id for row in existing_rows}
    desired_set = set(desired_ids)

    for row in existing_rows:
        if row.site_id not in desired_set:
            db.delete(row)
    for sid in desired_ids:
        if sid not in existing_ids:
            db.add(SiteMembership(user_id=user.id, site_id=sid))

    db.flush()
    db.expire(user, ["site_memberships"])

    primary_site_id = desired_ids[0] if desired_ids else None
    if role_low == "manager" and primary_site_id is not None:
        primary_site = next((s for s in site_rows if s.id == primary_site_id), None)
        if primary_site is not None and primary_site.user_id is None:
            primary_site.user_id = user.id
        _sync_supervisor_memberships_for_manager(db, user, site_id=primary_site_id)
        db.flush()
        db.expire(user, ["site_memberships"])


def _sync_site_membership(
    db: Session,
    user: User,
    *,
    site_id: Optional[uuid.UUID] = None,
    site_ids: Optional[List[uuid.UUID]] = None,
    site_id_provided: bool = False,
    site_ids_provided: bool = False,
) -> None:
    """Membership sync with fallback: if site_memberships is unavailable
    (missing table), roll back only the sync (SAVEPOINT) and persist the
    primary site on the legacy users.site_id column (raw SQL; the column is
    present in some DBs and intentionally unmapped) instead of failing the
    whole user write."""
    try:
        with db.begin_nested():
            _sync_site_membership_impl(
                db, user,
                site_id=site_id, site_ids=site_ids,
                site_id_provided=site_id_provided,
                site_ids_provided=site_ids_provided,
            )
    except Exception:
        primary = site_id or (site_ids[0] if site_ids else None)
        if primary is not None:
            try:
                with db.begin_nested():
                    from sqlalchemy import text

                    db.execute(
                        text("UPDATE users SET site_id = :sid WHERE user_id = :uid"),
                        {"sid": primary, "uid": user.id},
                    )
            except Exception:
                pass


def _sync_supervisor_memberships_for_manager(
    db: Session,
    manager_user: User,
    *,
    site_id: Optional[uuid.UUID] = None,
) -> None:
    try:
        with db.begin_nested():
            _sync_supervisor_memberships_for_manager_impl(db, manager_user, site_id=site_id)
    except Exception:
        pass


def _ordered_site_ids(user: User) -> List[uuid.UUID]:
    from sqlalchemy.orm import object_session

    from app.services.site_access import resolve_user_site_ids

    return resolve_user_site_ids(object_session(user), user)


def _ordered_site_names(user: User) -> List[str]:
    from sqlalchemy.orm import object_session

    db = object_session(user)
    ids = _ordered_site_ids(user)
    if db is None or not ids:
        return []
    try:
        rows = db.query(Site.id, Site.name).filter(Site.id.in_(ids)).all()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return []
    names_by_id = {sid: name for sid, name in rows if name}
    return [names_by_id[sid] for sid in ids if sid in names_by_id]


def _format_user_full_name(user: User) -> str:
    combined = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return combined or user.name


def _resolve_supervision_value(
    db: Session,
    raw_supervision: Optional[str],
    default_actor: Optional[User] = None,
) -> Optional[str]:
    text_val = (raw_supervision or "").strip()
    if not text_val:
        return _format_user_full_name(default_actor) if default_actor is not None else None

    if "@" in text_val:
        matched = db.query(User).filter(User.email == text_val.lower()).first()
        if matched is not None:
            return _format_user_full_name(matched)
    else:
        try:
            sup_uuid = uuid.UUID(text_val)
            matched = db.query(User).filter(User.id == sup_uuid).first()
            if matched is not None:
                return _format_user_full_name(matched)
        except ValueError:
            pass
    return text_val


def _to_admin_user_response(user: User) -> AdminUserResponse:
    addr = user.address
    comp = getattr(user, "company", None)
    resolved_comp_name = getattr(user, "company_name", None) or (
        comp.name if comp is not None else None
    )
    ordered_ids = _ordered_site_ids(user)
    return AdminUserResponse(
        id=user.id,
        user_id=user.id,
        serial_no=user.serial_no,
        first_name=user.first_name,
        last_name=user.last_name,
        name=user.name,
        email=user.email,
        gender=user.gender,
        role=user.role,
        supervision=user.supervision,
        company_id=getattr(user, "company_id", None),
        company_name=resolved_comp_name,
        site_id=_derive_primary_site_id(user, ordered_ids),
        site_ids=ordered_ids,
        site_names=_ordered_site_names(user),
        country=user.country,
        state=user.state,
        city=user.city,
        pincode=user.pincode,
        address=addr,
        is_active=bool(user.password_hash),
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


class AdminService:
    """Service managing administration, user provisioning, system audits, and metrics."""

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
                .filter(func.lower(Company.name) == comp_name.lower())
                .first()
            )
            if row:
                return row[0]
        return None

    @classmethod
    def _company_user_filter(cls, db: Session, current_user: Optional[User]):
        if current_user is None or (current_user.role or "").strip().lower() == "super_admin":
            return None
        company_id = cls._resolve_user_company_id(db, current_user)
        comp_name = (getattr(current_user, "company_name", None) or "").strip()
        if company_id is not None:
            if comp_name:
                return or_(
                    User.company_id == company_id,
                    and_(
                        User.company_id.is_(None),
                        func.lower(func.coalesce(User.company_name, "")) == comp_name.lower(),
                    ),
                )
            return User.company_id == company_id
        if comp_name:
            return func.lower(func.coalesce(User.company_name, "")) == comp_name.lower()
        actor_name = (current_user.name or "").strip().lower()
        if actor_name:
            return or_(
                User.id == current_user.id,
                func.lower(func.coalesce(User.supervision, "")) == actor_name,
            )
        return User.id == current_user.id

    @classmethod
    def list_users(
        cls,
        db: Session,
        *,
        role: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        current_user: Optional[User] = None,
    ) -> Tuple[List[AdminUserResponse], int]:
        """List organization users scoped to the caller's company."""
        query = db.query(User).options(
            joinedload(User.company),
            joinedload(User.site_memberships).joinedload(SiteMembership.site),
        )
        if role:
            normalized_role = _ROLE_ALIASES.get(role.strip().lower(), role.strip().lower())
            query = query.filter(User.role == normalized_role)
        else:
            query = query.filter(User.role != "super_admin")

        company_filter = cls._company_user_filter(db, current_user)
        if company_filter is not None:
            query = query.filter(company_filter)

        if current_user is not None and (current_user.role or "").strip().lower() == "manager":
            manager_name = (current_user.name or "").strip().lower()
            query = query.filter(
                User.role.in_(("reviewer", "field")),
                func.lower(func.coalesce(User.supervision, "")) == manager_name,
            )

        total = query.count()
        users = (
            query.order_by(User.serial_no.asc().nulls_last(), User.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        return [_to_admin_user_response(u) for u in users], total

    @classmethod
    def get_user(
        cls,
        db: Session,
        user_id: uuid.UUID,
        current_user: Optional[User] = None,
    ) -> AdminUserResponse:
        """Fetch a single organization user record scoped to the caller's company."""
        query = (
            db.query(User)
            .options(
                joinedload(User.company),
                joinedload(User.site_memberships).joinedload(SiteMembership.site),
            )
            .filter(User.id == user_id, User.role != "super_admin")
        )
        company_filter = cls._company_user_filter(db, current_user)
        if company_filter is not None:
            query = query.filter(company_filter)

        if current_user is not None and (current_user.role or "").strip().lower() == "manager":
            manager_name = (current_user.name or "").strip().lower()
            query = query.filter(
                User.role.in_(("reviewer", "field")),
                func.lower(func.coalesce(User.supervision, "")) == manager_name,
            )
        user = query.first()
        if not user:
            raise NotFoundError(message=f"User '{user_id}' not found.")
        return _to_admin_user_response(user)

    @classmethod
    def create_user(
        cls,
        db: Session,
        payload: AdminUserCreate,
        admin_user: User,
        *,
        enforce_manager_roles: bool = False,
    ) -> AdminUserResponse:
        """Provision a new user with all columns synchronized and assign site membership."""
        normalized_email = payload.email.strip().lower()
        existing = db.query(User).filter(User.email == normalized_email).first()
        if existing:
            raise ConflictError(message=f"User with email '{payload.email}' already exists.")

        normalized_role = _normalize_managed_role(payload.role)
        actor_role = (admin_user.role or "").strip().lower()
        if enforce_manager_roles and actor_role == "manager" and normalized_role not in ("reviewer", "field"):
            raise ForbiddenError(
                message="Managers can only add Reviewer or Field Inspector accounts."
            )
        hashed_pw = hash_password(payload.password)

        first_name = (payload.first_name or "").strip()
        last_name = (payload.last_name or "").strip()
        if not first_name and payload.name:
            parts = payload.name.strip().split(None, 1)
            first_name = parts[0] if parts else "User"
            last_name = parts[1] if len(parts) > 1 else ""

        address_dict = _normalize_address(
            None,
            payload.address,
            address_provided=payload.address is not None,
            city=payload.city,
            city_provided=payload.city is not None,
            state=payload.state,
            state_provided=payload.state is not None,
            country=payload.country,
            country_provided=payload.country is not None,
            pincode=payload.pincode,
            pincode_provided=payload.pincode is not None,
        )

        if actor_role == "manager":
            resolved_supervision = admin_user.name
        else:
            resolved_supervision = _resolve_supervision_value(
                db, payload.supervision, default_actor=admin_user
            )

        actor_company_id = cls._resolve_user_company_id(db, admin_user)
        resolved_company_id = actor_company_id if actor_company_id is not None else payload.company_id
        resolved_company_name: Optional[str] = None
        if resolved_company_id is not None:
            comp_obj = db.query(Company).filter(Company.id == resolved_company_id).first()
            if comp_obj is None:
                raise NotFoundError(message=f"Company '{resolved_company_id}' not found.")
            resolved_company_name = comp_obj.name
        elif getattr(admin_user, "company_name", None):
            resolved_company_name = admin_user.company_name

        new_user = User(
            first_name=first_name or None,
            last_name=last_name,
            email=normalized_email,
            role=normalized_role,
            company_id=resolved_company_id,
            company_name=resolved_company_name,
            supervision=resolved_supervision,
            gender=(payload.gender or "").strip() or None,
            password_hash=hashed_pw,
        )
        _apply_user_address_columns(new_user, address_dict)
        db.add(new_user)
        db.flush()

        if normalized_role == "admin" and resolved_company_id is not None:
            comp_obj = db.query(Company).filter(Company.id == resolved_company_id).first()
            if comp_obj is not None and comp_obj.user_id is None:
                from app.services.platform_service import sync_company_and_admin_user

                sync_company_and_admin_user(db, comp_obj, new_user)

        _sync_site_membership(
            db,
            new_user,
            site_id=payload.site_id,
            site_ids=payload.site_ids,
            site_id_provided=payload.site_id is not None,
            site_ids_provided=payload.site_ids is not None,
        )

        created_site_ids = _ordered_site_ids(new_user)
        primary_site_id = _derive_primary_site_id(new_user, created_site_ids)
        audit = AuditLog(
            user_id=admin_user.id,
            action="create_user",
            entity_type="user",
            entity_id=new_user.id,
            details={
                "email": new_user.email,
                "role": new_user.role,
                "company_id": str(new_user.company_id) if new_user.company_id else None,
                "company_name": new_user.company_name,
                "site_id": str(primary_site_id) if primary_site_id else None,
                "site_ids": [str(sid) for sid in created_site_ids],
                "country": new_user.country,
                "state": new_user.state,
                "city": new_user.city,
                "pincode": new_user.pincode,
                "supervision": new_user.supervision,
            },
        )
        db.add(audit)

        db.commit()
        created_resp = cls.get_user(db, new_user.id)

        from app.services.email_service import send_user_credentials_email

        role_prefix = {
            "admin": "ADM",
            "manager": "MGR",
            "reviewer": "REV",
            "field": "EMP",
        }.get((created_resp.role or "").lower(), "USR")
        emp_id = (
            f"{role_prefix}-{int(created_resp.serial_no):03d}"
            if created_resp.serial_no is not None
            else None
        )
        delivery = send_user_credentials_email(
            to_email=created_resp.email,
            user_name=created_resp.name,
            role=created_resp.role,
            raw_password=payload.password,
            user_id=str(created_resp.id),
            company_name=created_resp.company_name,
            employee_id=emp_id,
            created_by_name=admin_user.name,
        )
        created_resp.email_delivery_status = (
            "sent" if delivery.success else ("failed" if delivery.smtp_enabled else "skipped")
        )
        created_resp.email_delivery_recipient = delivery.recipient
        created_resp.email_delivery_error = delivery.error
        return created_resp

    @classmethod
    def update_user(
        cls, db: Session, user_id: uuid.UUID, payload: AdminUserUpdate, admin_user: User
    ) -> AdminUserResponse:
        """Update any organization user column, keeping site_id, SiteMembership, company_name, and audit trail synced."""
        user = (
            db.query(User)
            .options(
                joinedload(User.company),
                joinedload(User.site_memberships).joinedload(SiteMembership.site),
            )
            .filter(User.id == user_id)
            .first()
        )
        if not user:
            raise NotFoundError(message=f"User '{user_id}' not found.")

        actor_company_id = cls._resolve_user_company_id(db, admin_user)
        if actor_company_id is not None and (user.role or "").lower() != "super_admin":
            target_company_id = cls._resolve_user_company_id(db, user)
            if target_company_id is not None and target_company_id != actor_company_id:
                raise ForbiddenError(message="Cannot modify a user belonging to another company.")
        if (admin_user.role or "").strip().lower() == "manager":
            if (user.role or "").lower() not in ("reviewer", "field"):
                raise ForbiddenError(message="Managers can only update Reviewer or Field Inspector accounts.")
            if (user.supervision or "").strip().lower() != (admin_user.name or "").strip().lower():
                raise ForbiddenError(message="Managers can only update users they added.")

        fields_set = payload.model_fields_set
        changes: Dict[str, Any] = {}
        invalidate_sessions = False

        if "first_name" in fields_set or "last_name" in fields_set:
            if "first_name" in fields_set:
                new_fn = (payload.first_name or "").strip()
                if not new_fn:
                    raise BadRequestError(message="First name cannot be blank.")
                if new_fn != user.first_name:
                    changes["first_name"] = {"old": user.first_name, "new": new_fn}
                    user.first_name = new_fn
            if "last_name" in fields_set:
                new_ln = (payload.last_name or "").strip()
                if new_ln != (user.last_name or ""):
                    changes["last_name"] = {"old": user.last_name, "new": new_ln}
                    user.last_name = new_ln
        elif payload.name is not None:
            new_name = payload.name.strip()
            if not new_name:
                raise BadRequestError(message="Name cannot be blank.")
            if new_name != user.name:
                changes["name"] = {"old": user.name, "new": new_name}
                user.name = new_name

        if payload.email is not None:
            new_email = payload.email.strip().lower()
            if new_email != user.email:
                dup = db.query(User).filter(User.email == new_email, User.id != user.id).first()
                if dup:
                    raise ConflictError(message=f"Email '{new_email}' is already in use.")
                changes["email"] = {"old": user.email, "new": new_email}
                user.email = new_email

        if payload.password is not None:
            user.password_hash = hash_password(payload.password)
            changes["password"] = "reset"
            invalidate_sessions = True

        if payload.role is not None:
            new_role = _normalize_managed_role(payload.role)
            if new_role != user.role:
                changes["role"] = {"old": user.role, "new": new_role}
                user.role = new_role
                invalidate_sessions = True

        if "company_id" in fields_set:
            new_comp_name: Optional[str] = None
            if payload.company_id is not None:
                comp_obj = db.query(Company).filter(Company.id == payload.company_id).first()
                if comp_obj is None:
                    raise NotFoundError(message=f"Company '{payload.company_id}' not found.")
                new_comp_name = comp_obj.name
            if payload.company_id != user.company_id or new_comp_name != getattr(user, "company_name", None):
                changes["company_id"] = {
                    "old": str(user.company_id) if user.company_id else None,
                    "new": str(payload.company_id) if payload.company_id else None,
                }
                user.company_id = payload.company_id
                user.company_name = new_comp_name

        if "supervision" in fields_set:
            new_sup = _resolve_supervision_value(db, payload.supervision, default_actor=None)
            if new_sup != user.supervision:
                changes["supervision"] = {"old": user.supervision, "new": new_sup}
                user.supervision = new_sup
                if (user.role or "").lower() == "manager":
                    mgr_sites = _ordered_site_ids(user)
                    if mgr_sites:
                        _sync_supervisor_memberships_for_manager(db, user, site_id=mgr_sites[0])

        if "gender" in fields_set:
            new_gender = (payload.gender or "").strip() or None
            if new_gender != user.gender:
                changes["gender"] = {"old": user.gender, "new": new_gender}
                user.gender = new_gender

        if any(
            k in fields_set
            for k in ("address", "city", "state", "country", "pincode")
        ):
            old_addr = user.address
            new_addr = _normalize_address(
                old_addr,
                payload.address,
                address_provided="address" in fields_set,
                city=payload.city,
                city_provided="city" in fields_set,
                state=payload.state,
                state_provided="state" in fields_set,
                country=payload.country,
                country_provided="country" in fields_set,
                pincode=payload.pincode,
                pincode_provided="pincode" in fields_set,
            )
            if new_addr != old_addr:
                _apply_user_address_columns(user, new_addr)
                changes["address"] = {"old": old_addr, "new": new_addr}

        if "site_id" in fields_set or "site_ids" in fields_set:
            old_ids_uuid = _ordered_site_ids(user)
            old_site_id = _derive_primary_site_id(user, old_ids_uuid)
            old_site_ids = [str(sid) for sid in old_ids_uuid]
            _sync_site_membership(
                db,
                user,
                site_id=payload.site_id,
                site_ids=payload.site_ids,
                site_id_provided="site_id" in fields_set,
                site_ids_provided="site_ids" in fields_set,
            )
            new_ids_uuid = _ordered_site_ids(user)
            new_primary_id = _derive_primary_site_id(user, new_ids_uuid)
            new_site_ids = [str(sid) for sid in new_ids_uuid]
            if new_primary_id != old_site_id:
                changes["site_id"] = {
                    "old": str(old_site_id) if old_site_id else None,
                    "new": str(new_primary_id) if new_primary_id else None,
                }
            if new_site_ids != old_site_ids:
                changes["site_ids"] = {"old": old_site_ids, "new": new_site_ids}

        if invalidate_sessions:
            db.query(RefreshToken).filter(
                RefreshToken.user_id == user.id,
                RefreshToken.revoked.is_(False),
            ).update({"revoked": True})

        if changes:
            if (user.role or "").strip().lower() == "admin":
                from app.services.platform_service import sync_company_and_admin_user

                linked_companies = db.query(Company).filter(Company.user_id == user.id).all()
                for linked_comp in linked_companies:
                    sync_company_and_admin_user(db, linked_comp, user)
            audit = AuditLog(
                user_id=admin_user.id,
                action="update_user",
                entity_type="user",
                entity_id=user.id,
                details=changes,
            )
            db.add(audit)

        db.commit()
        return cls.get_user(db, user.id)

    @classmethod
    def delete_user(
        cls,
        db: Session,
        user_id: uuid.UUID,
        admin_user: User,
    ) -> Dict[str, Any]:
        """Permanently delete a user account scoped to the caller's company/supervision."""
        if user_id == admin_user.id:
            raise BadRequestError(message="You cannot delete your own account.")

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise NotFoundError(message=f"User '{user_id}' not found.")

        target_role = (user.role or "").strip().lower()
        if target_role == "super_admin":
            raise ForbiddenError(message="Super Admin accounts cannot be deleted from this portal.")

        actor_company_id = cls._resolve_user_company_id(db, admin_user)
        if actor_company_id is not None:
            target_company_id = cls._resolve_user_company_id(db, user)
            if target_company_id != actor_company_id:
                raise ForbiddenError(message="You can only delete users within your own company.")

        caller_role = (admin_user.role or "").strip().lower()
        if caller_role == "manager":
            if target_role not in ("field", "reviewer"):
                raise ForbiddenError(
                    message="Managers can only delete Reviewer or Field Inspector accounts."
                )
            actor_name = cls._format_user_display_name(admin_user).lower()
            target_sup = (user.supervision or "").strip().lower()
            if actor_name and target_sup != actor_name:
                raise ForbiddenError(
                    message="Managers can only delete team members they supervise."
                )

        from app.models.agent_review import AgentRun, ChatMessage, ChatSession, Review
        from app.models.inspections_media import Media
        from app.models.password_reset import PasswordResetToken
        from app.models.system import Notification
        from app.models.users_sites import AccountSetupToken

        deleted_email = user.email
        deleted_name = cls._format_user_display_name(user)

        db.query(SiteMembership).filter(SiteMembership.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(RefreshToken).filter(RefreshToken.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(AccountSetupToken).filter(AccountSetupToken.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(PasswordResetToken).filter(PasswordResetToken.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(Notification).filter(Notification.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(ChatMessage).filter(ChatMessage.user_id == user_id).update(
            {ChatMessage.user_id: None}, synchronize_session=False
        )
        db.query(ChatSession).filter(ChatSession.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(AgentRun).filter(AgentRun.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(Site).filter(Site.user_id == user_id).update(
            {Site.user_id: None}, synchronize_session=False
        )
        db.query(Company).filter(Company.user_id == user_id).update(
            {Company.user_id: None}, synchronize_session=False
        )
        db.query(Inspection).filter(Inspection.created_by == user_id).update(
            {Inspection.created_by: None}, synchronize_session=False
        )
        db.query(Media).filter(Media.uploaded_by == user_id).update(
            {Media.uploaded_by: None}, synchronize_session=False
        )
        db.query(Review).filter(Review.reviewer_id == user_id).update(
            {Review.reviewer_id: None}, synchronize_session=False
        )
        db.query(Ticket).filter(Ticket.assigned_to == user_id).update(
            {Ticket.assigned_to: None}, synchronize_session=False
        )
        db.query(Ticket).filter(Ticket.approved_by == user_id).update(
            {Ticket.approved_by: None}, synchronize_session=False
        )
        db.query(AuditLog).filter(AuditLog.user_id == user_id).update(
            {AuditLog.user_id: None}, synchronize_session=False
        )

        db.delete(user)
        db.add(
            AuditLog(
                user_id=admin_user.id,
                action="delete_user",
                entity_type="user",
                entity_id=user_id,
                details={"email": deleted_email, "name": deleted_name, "role": target_role},
            )
        )
        db.commit()
        return {"deleted": True, "id": str(user_id), "email": deleted_email}

    @classmethod
    def list_audit_logs(
        cls,
        db: Session,
        *,
        user_id: Optional[uuid.UUID] = None,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[uuid.UUID] = None,
        since=None,
        until=None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AuditLogResponse], int]:
        """Retrieve system audit logs."""
        from app.services.audit_service import AuditService

        return AuditService.list_logs(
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

    @classmethod
    def get_system_stats(
        cls, db: Session, current_user: Optional[User] = None
    ) -> AdminStatsResponse:
        """Calculate platform statistics scoped to the caller's company."""
        company_id = cls._resolve_user_company_id(db, current_user)
        company_filter = cls._company_user_filter(db, current_user)

        users_q = db.query(User).filter(User.role != "super_admin")
        if company_filter is not None:
            users_q = users_q.filter(company_filter)
        total_users = users_q.count()

        caller_role = (getattr(current_user, "role", None) or "").strip().lower()
        if caller_role == "admin" and current_user is not None:
            site_q = db.query(Site.id)
            if company_id is not None:
                site_q = site_q.filter(
                    Site.company_id == company_id,
                    or_(Site.user_id == current_user.id, Site.user_id.is_(None)),
                )
            else:
                site_q = site_q.filter(Site.user_id == current_user.id)
            site_ids = [r[0] for r in site_q.all()]
            total_sites = len(site_ids)
        elif company_id is not None:
            site_ids = [r[0] for r in db.query(Site.id).filter(Site.company_id == company_id).all()]
            total_sites = len(site_ids)
        else:
            site_ids = None
            total_sites = db.query(Site).count()

        if site_ids is not None:
            if site_ids:
                total_inspections = db.query(Inspection).filter(Inspection.site_id.in_(site_ids)).count()
                total_findings = db.query(Finding).filter(Finding.site_id.in_(site_ids)).count()
                total_tickets = db.query(Ticket).filter(Ticket.site_id.in_(site_ids)).count()
                inspections = (
                    db.query(Inspection.pass_rate)
                    .filter(Inspection.site_id.in_(site_ids), Inspection.pass_rate != None)  # noqa: E711
                    .all()
                )
            else:
                total_inspections = 0
                total_findings = 0
                total_tickets = 0
                inspections = []
        else:
            total_inspections = db.query(Inspection).count()
            total_findings = db.query(Finding).count()
            total_tickets = db.query(Ticket).count()
            inspections = db.query(Inspection.pass_rate).filter(Inspection.pass_rate != None).all()  # noqa: E711

        # Compute average pass rate
        if inspections:
            rates = [r[0] for r in inspections if r[0] is not None]
            pass_rate = round(sum(rates) / len(rates), 2) if rates else 100.0
        else:
            pass_rate = 100.0

        return AdminStatsResponse(
            total_users=total_users,
            total_sites=total_sites,
            total_inspections=total_inspections,
            total_findings=total_findings,
            total_tickets=total_tickets,
            pass_rate=pass_rate,
        )

    @staticmethod
    def _parse_date_filter(raw: Optional[str], *, is_end: bool = False):
        from datetime import datetime

        if not raw or not str(raw).strip():
            return None
        val = str(raw).strip()
        try:
            if len(val) == 10:
                dt = datetime.strptime(val, "%Y-%m-%d")
                if is_end:
                    return dt.replace(hour=23, minute=59, second=59, microsecond=999999)
                return dt.replace(hour=0, minute=0, second=0, microsecond=0)
            parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=None)
        except Exception:
            return None

    @classmethod
    def get_management_dashboard(
        cls,
        db: Session,
        *,
        site_id: Optional[uuid.UUID] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        current_user: Optional[User] = None,
    ):
        """Compute cross-site Management Dashboard metrics scoped to the caller's company."""
        from collections import defaultdict
        from datetime import datetime, timedelta
        from app.models.knowledge_compliance import Rule
        from app.schemas.admin import (
            DashboardFailingRule,
            DashboardPendingReviewItem,
            DashboardSiteRisk,
            DashboardTrendBucket,
            ManagementDashboardResponse,
        )
        from app.services.review_service import ReviewService

        start_dt = cls._parse_date_filter(from_date, is_end=False)
        end_dt = cls._parse_date_filter(to_date, is_end=True)
        company_id = cls._resolve_user_company_id(db, current_user)

        # 1. Filtered inspections from DB
        insp_q = db.query(Inspection, Site.name.label("site_name")).join(
            Site, Site.id == Inspection.site_id
        )
        if company_id is not None:
            insp_q = insp_q.filter(Site.company_id == company_id)
        if site_id:
            insp_q = insp_q.filter(Inspection.site_id == site_id)
        if start_dt:
            insp_q = insp_q.filter(Inspection.created_at >= start_dt)
        if end_dt:
            insp_q = insp_q.filter(Inspection.created_at <= end_dt)

        insp_rows = insp_q.order_by(Inspection.created_at.asc()).all()
        inspections_list = [row[0] for row in insp_rows]
        site_names: Dict[uuid.UUID, str] = {row[0].site_id: row[1] for row in insp_rows}
        insp_ids = [i.id for i in inspections_list]

        # Ensure filtered site(s) also have names resolved even if zero inspections
        if site_id and site_id not in site_names:
            s_q = db.query(Site).filter(Site.id == site_id)
            if company_id is not None:
                s_q = s_q.filter(Site.company_id == company_id)
            s_obj = s_q.first()
            if s_obj:
                site_names[s_obj.id] = s_obj.name
        elif not site_id:
            s_q = db.query(Site)
            if company_id is not None:
                s_q = s_q.filter(Site.company_id == company_id)
            for s_obj in s_q.all():
                site_names.setdefault(s_obj.id, s_obj.name)

        # 2. Filtered findings joined with rules & tickets
        findings_by_insp: Dict[uuid.UUID, List[Tuple[Finding, Optional[Rule]]]] = defaultdict(list)
        all_findings: List[Tuple[Finding, Optional[Rule]]] = []
        open_tickets_by_site: Dict[uuid.UUID, int] = defaultdict(int)

        if insp_ids:
            f_rows = (
                db.query(Finding, Rule)
                .outerjoin(Rule, Rule.id == Finding.rule_id)
                .filter(Finding.inspection_id.in_(insp_ids))
                .all()
            )
            for f_obj, r_obj in f_rows:
                findings_by_insp[f_obj.inspection_id].append((f_obj, r_obj))
                all_findings.append((f_obj, r_obj))

            t_rows = (
                db.query(Ticket, Inspection.site_id)
                .join(Inspection, Inspection.id == Ticket.inspection_id)
                .filter(
                    Ticket.inspection_id.in_(insp_ids),
                    Ticket.status.in_(["proposed", "approved"]),
                )
                .all()
            )
            for _t, sid in t_rows:
                if sid:
                    open_tickets_by_site[sid] += 1

        # 3. Review Queue items filtered by site_id and date window
        raw_queue, _ = ReviewService.get_queue(
            db, limit=250, offset=0, site_id=site_id, current_user=current_user
        )
        filtered_queue = []
        for q_item in raw_queue:
            q_dt = q_item.created_at.replace(tzinfo=None) if q_item.created_at else None
            if start_dt and (q_dt is None or q_dt < start_dt):
                continue
            if end_dt and (q_dt is None or q_dt > end_dt):
                continue
            filtered_queue.append(q_item)

        pending_by_site: Dict[str, int] = defaultdict(int)
        for q_item in filtered_queue:
            if q_item.site_id:
                pending_by_site[str(q_item.site_id)] += 1

        # 4. Classify inspections (pass/fail, overdue, monthly trend)
        now_naive = datetime.utcnow()
        overdue_cutoff = now_naive - timedelta(days=7)

        completed_count = 0
        passed_inspections = 0
        failed_inspections = 0
        overdue_count = 0

        insp_outcome: Dict[uuid.UUID, str] = {}
        trend_buckets: Dict[str, Dict[str, Any]] = {}

        for insp in inspections_list:
            st_low = str(insp.status or "").strip().lower()
            is_comp = st_low == "completed"
            if is_comp:
                completed_count += 1

            insp_findings = findings_by_insp.get(insp.id, [])
            has_fail_finding = any((f.status or "").lower() == "fail" for f, _ in insp_findings)
            has_pass_finding = any((f.status or "").lower() == "pass" for f, _ in insp_findings)

            outcome = "active"
            if is_comp:
                if has_fail_finding or (insp.pass_rate is not None and float(insp.pass_rate) < 100.0):
                    outcome = "failed"
                    failed_inspections += 1
                elif has_pass_finding or (insp.pass_rate is not None and float(insp.pass_rate) >= 100.0):
                    outcome = "passed"
                    passed_inspections += 1
            insp_outcome[insp.id] = outcome

            c_dt = insp.created_at.replace(tzinfo=None) if insp.created_at else None
            if not is_comp and c_dt is not None and c_dt < overdue_cutoff:
                overdue_count += 1

            if c_dt is not None:
                m_key = c_dt.strftime("%Y-%m")
                bucket = trend_buckets.setdefault(
                    m_key,
                    {
                        "month": m_key,
                        "label": c_dt.strftime("%b %Y"),
                        "created": 0,
                        "completed": 0,
                        "passed": 0,
                        "failed": 0,
                    },
                )
                bucket["created"] += 1
                if is_comp:
                    bucket["completed"] += 1
                    if outcome == "passed":
                        bucket["passed"] += 1
                    elif outcome == "failed":
                        bucket["failed"] += 1

        reviewed_insp = passed_inspections + failed_inspections
        pass_rate = round((passed_inspections / reviewed_insp) * 100.0, 1) if reviewed_insp > 0 else 0.0
        failure_rate = round((failed_inspections / reviewed_insp) * 100.0, 1) if reviewed_insp > 0 else 0.0

        # 5. Most frequently failing rules from DB findings
        failed_findings_total = 0
        passed_findings_total = 0
        rule_counts: Dict[uuid.UUID, Dict[str, Any]] = {}
        for f_obj, r_obj in all_findings:
            fst = (f_obj.status or "").lower()
            if fst == "fail":
                failed_findings_total += 1
                rid = f_obj.rule_id
                entry = rule_counts.setdefault(
                    rid,
                    {
                        "rule_id": str(rid),
                        "rule_name": (r_obj.name if r_obj else None) or f"Rule {str(rid)[:8]}",
                        "policy_ref": r_obj.policy_ref if r_obj else None,
                        "severity": (r_obj.severity if r_obj else None) or f_obj.severity or "medium",
                        "count": 0,
                    },
                )
                entry["count"] += 1
            elif fst == "pass":
                passed_findings_total += 1

        failed_rules_list = [
            DashboardFailingRule(**item)
            for item in sorted(
                rule_counts.values(),
                key=lambda x: (-x["count"], x["rule_name"]),
            )
        ]

        # 6. Sites ranked by risk (failed inspections, failed findings, pending review, overdue)
        candidate_site_ids = set(insp.site_id for insp in inspections_list)
        if site_id:
            candidate_site_ids.add(site_id)
        for sid_str in pending_by_site.keys():
            try:
                candidate_site_ids.add(uuid.UUID(sid_str))
            except Exception:
                pass

        site_risks: List[DashboardSiteRisk] = []
        for sid in candidate_site_ids:
            s_insps = [i for i in inspections_list if i.site_id == sid]
            s_failed_insp = sum(1 for i in s_insps if insp_outcome.get(i.id) == "failed")
            s_passed_insp = sum(1 for i in s_insps if insp_outcome.get(i.id) == "passed")
            s_reviewed = s_failed_insp + s_passed_insp
            s_pass_rate = round((s_passed_insp / s_reviewed) * 100.0, 1) if s_reviewed > 0 else 100.0
            s_overdue = sum(
                1
                for i in s_insps
                if str(i.status or "").lower() != "completed"
                and i.created_at is not None
                and i.created_at.replace(tzinfo=None) < overdue_cutoff
            )
            s_failed_findings = sum(
                1
                for i in s_insps
                for f_obj, _ in findings_by_insp.get(i.id, [])
                if (f_obj.status or "").lower() == "fail"
            )
            s_pending = pending_by_site.get(str(sid), 0)
            s_open_tickets = open_tickets_by_site.get(sid, 0)
            risk_score = (s_failed_insp * 3) + (s_failed_findings * 2) + (s_overdue * 2) + s_pending

            site_risks.append(
                DashboardSiteRisk(
                    site_id=str(sid),
                    site_name=site_names.get(sid) or str(sid),
                    total_inspections=len(s_insps),
                    failed_inspections=s_failed_insp,
                    failed_findings=s_failed_findings,
                    overdue_inspections=s_overdue,
                    pending_reviews=s_pending,
                    open_tickets=s_open_tickets,
                    pass_rate=s_pass_rate,
                    score=risk_score,
                )
            )

        site_risks.sort(key=lambda r: (-r.score, -r.failed_findings, r.site_name))

        pending_items_out = [
            DashboardPendingReviewItem(
                id=str(q.id),
                item_type=q.item_type,
                title=q.title,
                site_id=str(q.site_id) if q.site_id else None,
                site_name=q.site_name,
                inspection_id=str(q.inspection_id) if q.inspection_id else None,
                confidence_score=q.confidence_score,
                flagged_reason=q.flagged_reason,
                created_at=q.created_at,
            )
            for q in filtered_queue[:50]
        ]

        return ManagementDashboardResponse(
            total=len(inspections_list),
            completed=completed_count,
            passed=passed_inspections,
            failed=failed_inspections,
            pass_rate=pass_rate,
            failure_rate=failure_rate,
            total_findings=len(all_findings),
            passed_findings=passed_findings_total,
            failed_findings=failed_findings_total,
            pending_reviews=len(filtered_queue),
            overdue=overdue_count,
            trend=[DashboardTrendBucket(**trend_buckets[k]) for k in sorted(trend_buckets.keys())],
            failed_rules=failed_rules_list,
            site_risks=site_risks,
            pending_review_items=pending_items_out,
        )
