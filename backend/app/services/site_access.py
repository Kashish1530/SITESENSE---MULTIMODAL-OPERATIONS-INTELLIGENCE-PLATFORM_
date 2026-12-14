"""Resolve a user's accessible sites without requiring the site_memberships table.

Primary source is the site_memberships link table when present. When it is
unavailable (e.g. missing in an older/restored database), fall back to data
that exists on other tables: the legacy users.site_id column, plus — for
company-privileged roles (admin/super_admin/manager/supervisor) — every site
belonging to the user's company. No schema changes are involved.
"""
from __future__ import annotations

import uuid
from typing import List, Optional

from sqlalchemy.orm import Session

from app.models.users_sites import Site, SiteMembership, User

COMPANY_PRIVILEGED_ROLES = {"admin", "super_admin", "manager", "supervisor"}


def _legacy_site_id(db: Session, user: User):
    """users.site_id exists in some DBs but is intentionally unmapped on the
    User model; read it via raw SQL and tolerate its absence. The probe runs
    in a SAVEPOINT so a failure (missing column/table) rolls back only itself,
    never the caller's outer transaction."""
    try:
        from sqlalchemy import text

        with db.begin_nested():
            row = db.execute(
                text("SELECT site_id FROM users WHERE user_id = :uid"),
                {"uid": user.id},
            ).first()
        return row[0] if row else None
    except Exception:
        return None


def _fallback_site_ids(db: Session, user: User) -> List[uuid.UUID]:
    ids: List[uuid.UUID] = []
    legacy = _legacy_site_id(db, user)
    if legacy is not None and legacy not in ids:
        ids.append(legacy)
    role = (user.role or "").strip().lower()
    company_id = getattr(user, "company_id", None)
    if role in COMPANY_PRIVILEGED_ROLES and company_id is not None:
        try:
            with db.begin_nested():
                company_site_ids = [
                    row[0]
                    for row in db.query(Site.id).filter(Site.company_id == company_id).all()
                ]
        except Exception:
            company_site_ids = []
        for sid in company_site_ids:
            if sid not in ids:
                ids.append(sid)
    return ids


def resolve_user_site_ids(db: Optional[Session], user: User) -> List[uuid.UUID]:
    """Ordered unique site IDs accessible to the user (primary site first
    when derived from legacy/membership order)."""
    if db is None:
        # Detached/unit-test users: use any already-loaded memberships in memory.
        try:
            memberships = list(getattr(user, "site_memberships", None) or [])
        except Exception:
            memberships = []
        ids: List[uuid.UUID] = []
        for mem in memberships:
            sid = getattr(mem, "site_id", None)
            if sid is not None and sid not in ids:
                ids.append(sid)
        if ids:
            return ids
        return []

    try:
        with db.begin_nested():
            rows = (
                db.query(SiteMembership.site_id)
                .filter(SiteMembership.user_id == user.id)
                .order_by(SiteMembership.created_at.asc())
                .all()
            )
    except Exception:
        # Table unavailable (e.g. missing in an older/restored DB): fall back
        # to legacy users.site_id + company derivation. The savepoint has
        # already rolled back, leaving the outer transaction intact.
        return _fallback_site_ids(db, user)
    ids = []
    for row in rows:
        if row[0] is not None and row[0] not in ids:
            ids.append(row[0])
    if ids:
        return ids
    # Memberships table exists but user has none: only the legacy single
    # site (when that column exists) applies — never company expansion,
    # which would resurrect a deliberately cleared assignment.
    legacy = _legacy_site_id(db, user)
    return [legacy] if legacy is not None else []


def permitted_site_ids(db: Session, user: Optional[User]) -> Optional[set]:
    """Site IDs the caller may see, mirroring review_service semantics:
    None = unrestricted (super_admin / unlinked privileged), otherwise the
    resolved set (possibly empty)."""
    if user is None:
        return None
    role = (user.role or "").strip().lower()
    if role == "super_admin":
        return None
    if role in COMPANY_PRIVILEGED_ROLES:
        company_id = getattr(user, "company_id", None)
        if company_id is None:
            return None
        try:
            with db.begin_nested():
                return {
                    row[0]
                    for row in db.query(Site.id).filter(Site.company_id == company_id).all()
                }
        except Exception:
            return set(resolve_user_site_ids(db, user))
    return set(resolve_user_site_ids(db, user))
