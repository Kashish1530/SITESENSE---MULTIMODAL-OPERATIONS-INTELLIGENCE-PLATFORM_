from typing import Generator, List, Optional
import uuid
from fastapi import Depends, Header, Query, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from app.config.settings import get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_token
from app.core.tracing import set_trace_user
from app.db.session import get_db
from app.models.users_sites import Site, User

settings = get_settings()

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_PREFIX}/auth/login", auto_error=False
)


def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Dependency that extracts and validates the Bearer token, returning the authenticated User."""
    if not token:
        raise UnauthorizedError(
            message="Authentication required. Please provide a Bearer token in the Authorization header.",
            detail={"header": "Authorization"},
        )

    payload = decode_token(token)
    if payload.get("type") != "access":
        raise UnauthorizedError(
            message="Invalid token type. Access token expected.",
            detail={"expected": "access", "received": payload.get("type")},
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise UnauthorizedError(message="Token payload is missing subject.")

    try:
        user_uuid = uuid.UUID(user_id_str)
    except ValueError:
        raise UnauthorizedError(message="Malformed user ID in token.")

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user:
        raise UnauthorizedError(message="User not found or account removed.")
    if not user.is_active or not user.password_hash:
        raise UnauthorizedError(message="User account is inactive or pending activation.")

    set_trace_user(str(user.id))
    return user


def get_download_user(
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(
        None, description="Optional access token for browser link downloads"
    ),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate file downloads supplied via Bearer header or query token."""
    raw_token = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization.split(" ", 1)[1].strip()
    elif token:
        raw_token = token.strip()

    if not raw_token:
        raise UnauthorizedError(
            message="Authentication required to download this file.",
            detail={"header": "Authorization"},
        )

    return get_current_user(token=raw_token, db=db)


class RoleChecker:
    """Callable dependency to enforce Role-Based Access Control (RBAC)."""

    def __init__(self, allowed_roles: List[str], *, allow_admin_override: bool = True):
        self.allowed_roles = [r.lower() for r in allowed_roles]
        self.allow_admin_override = allow_admin_override

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        user_role = (current_user.role or "").lower()

        if user_role in self.allowed_roles:
            return current_user
        if self.allow_admin_override and user_role in ("admin", "super_admin"):
            return current_user

        raise ForbiddenError(
            message=f"Access forbidden: role '{current_user.role}' lacks permission for this action.",
            detail={
                "user_role": current_user.role,
                "required_roles": self.allowed_roles,
            },
        )


# Role-specific dependency shortcuts
require_super_admin = RoleChecker(["super_admin"], allow_admin_override=False)
require_admin = RoleChecker(["admin"])
require_manager = RoleChecker(["admin", "manager"])
require_report_generator = RoleChecker(["admin", "manager", "supervisor"])
require_policy_uploader = RoleChecker(["admin", "manager", "reviewer", "supervisor"])
require_reviewer = RoleChecker(["admin", "reviewer", "supervisor"])
require_field = RoleChecker(["admin", "manager", "field", "reviewer", "supervisor", "employee"])


def _normalized_person_name(value: Optional[str]) -> str:
    return " ".join((value or "").strip().lower().split())


def get_user_assigned_sites(db: Session, user: User) -> List[Site]:
    """Resolve active sites assigned to a user via User.site_id, Site.user_id, or supervision/supervisor_name."""
    conditions = [Site.user_id == user.id]
    direct_site_id = getattr(user, "site_id", None)
    if direct_site_id is not None:
        conditions.append(Site.id == direct_site_id)

    user_name_norm = _normalized_person_name(getattr(user, "name", None))
    supervision_norm = _normalized_person_name(getattr(user, "supervision", None))
    user_company_id = getattr(user, "company_id", None)
    user_role = (getattr(user, "role", None) or "").strip().lower()

    name_matches = []
    if user_name_norm:
        name_matches.append(func.lower(func.trim(Site.supervisor_name)) == user_name_norm)
    if supervision_norm and direct_site_id is None and user_role not in ("admin", "super_admin"):
        name_matches.append(func.lower(func.trim(Site.supervisor_name)) == supervision_norm)

    if name_matches:
        sup_expr = or_(*name_matches)
        if user_company_id is not None:
            conditions.append((Site.company_id == user_company_id) & sup_expr)
        else:
            conditions.append(Site.company_id.is_(None) & sup_expr)

    rows = (
        db.query(Site)
        .filter(Site.active.is_(True), or_(*conditions))
        .order_by(Site.created_at.asc())
        .all()
    )

    if direct_site_id is not None and len(rows) > 1:
        rows.sort(key=lambda s: (0 if s.id == direct_site_id else 1))
    return rows


def _resolve_user_company_id(db: Session, user: User) -> Optional[uuid.UUID]:
    """Resolve the tenant company UUID for a non-super_admin user."""
    direct_company_id = getattr(user, "company_id", None)
    if direct_company_id is not None:
        return direct_company_id

    direct_site_id = getattr(user, "site_id", None)
    if direct_site_id is not None:
        comp_id = db.query(Site.company_id).filter(Site.id == direct_site_id).scalar()
        if comp_id is not None:
            return comp_id

    owned_comp = (
        db.query(Site.company_id)
        .filter(Site.user_id == user.id, Site.company_id.is_not(None))
        .scalar()
    )
    if owned_comp is not None:
        return owned_comp

    sup_name = (getattr(user, "supervision", None) or "").strip()
    if sup_name:
        sup_comp = (
            db.query(Site.company_id)
            .filter(func.lower(Site.supervisor_name) == sup_name.lower(), Site.company_id.is_not(None))
            .scalar()
        )
        if sup_comp is not None:
            return sup_comp

    return None


def get_accessible_site_ids(db: Session, user: User) -> Optional[List[uuid.UUID]]:
    """Return accessible site UUIDs for a user, or None when access is unrestricted (global super_admin)."""
    user_role = (user.role or "").strip().lower()
    if user_role == "super_admin":
        return None

    if user_role in ("admin", "manager", "supervisor"):
        user_company_id = _resolve_user_company_id(db, user)
        if user_company_id is not None:
            return [
                row[0]
                for row in db.query(Site.id)
                .filter(Site.active.is_(True), Site.company_id == user_company_id)
                .all()
            ]
        return [
            row[0]
            for row in db.query(Site.id)
            .filter(Site.active.is_(True), Site.company_id.is_(None))
            .all()
        ]

    return [site.id for site in get_user_assigned_sites(db, user)]


def verify_site_access(site_id: uuid.UUID, user: User, db: Session) -> bool:
    """Verify that user is authorized to view or modify resources for a given site.
    Super admins (`super_admin` role) have global access. Admins, managers, and
    supervisors have access only within their own company (and never to
    company-owned sites when the caller has no company); other users are
    verified via direct site assignment (`users.site_id`), `sites.user_id`, or
    `users.supervision` matching `sites.supervisor_name`.
    """
    user_role = (user.role or "").lower()
    if user_role == "super_admin":
        return True

    if user_role in ("admin", "manager", "supervisor"):
        user_company_id = _resolve_user_company_id(db, user)
        site_company_id = (
            db.query(Site.company_id).filter(Site.id == site_id).scalar()
        )
        if user_company_id is not None:
            if site_company_id != user_company_id:
                raise ForbiddenError(
                    message="Access denied: site belongs to another company.",
                    detail={"site_id": str(site_id), "user_id": str(user.id)},
                )
            return True
        if site_company_id is not None:
            raise ForbiddenError(
                message="Access denied: site belongs to a company outside your scope.",
                detail={"site_id": str(site_id), "user_id": str(user.id)},
            )
        return True

    assigned_site_ids = {site.id for site in get_user_assigned_sites(db, user)}
    if site_id not in assigned_site_ids:
        raise ForbiddenError(
            message="Access denied: you are not assigned to this site.",
            detail={"site_id": str(site_id), "user_id": str(user.id)},
        )

    return True


def rate_limit_dependency(
    bucket: str,
    limit_setting_attr: str,
    quota_setting_attr: Optional[str] = None,
):
    """FastAPI dependency factory enforcing per-user, per-endpoint limits and daily quotas."""

    def _dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
    ) -> User:
        from app.services.rate_limit_service import RateLimitService

        active_settings = get_settings()
        limit_val = int(getattr(active_settings, limit_setting_attr))
        quota_val = (
            int(getattr(active_settings, quota_setting_attr))
            if quota_setting_attr
            else None
        )
        headers = RateLimitService.enforce(
            user_key=f"user:{current_user.id}",
            bucket=bucket,
            limit=limit_val,
            daily_quota=quota_val,
            quota_bucket=bucket,
            endpoint_label=f"{request.method} {request.url.path}",
        )
        request.state.rate_limit_headers = headers
        return current_user

    return _dependency


limit_agent_requests = rate_limit_dependency(
    "agent", "RATE_LIMIT_AGENT_PER_USER", "QUOTA_DAILY_AGENT_REQUESTS_PER_USER"
)
limit_upload_requests = rate_limit_dependency(
    "upload", "RATE_LIMIT_UPLOAD_PER_USER", "QUOTA_DAILY_UPLOAD_FILES_PER_USER"
)
limit_report_requests = rate_limit_dependency(
    "report", "RATE_LIMIT_REPORT_PER_USER"
)
