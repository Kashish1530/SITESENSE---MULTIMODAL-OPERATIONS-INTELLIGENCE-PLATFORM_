"""Company Admin invitation issuance and single-use acceptance service."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models.account_setup import AccountSetupToken
from app.models.users_sites import User
from app.services.email_service import EmailDeliveryResult, send_email

logger = get_logger("app.services.invitation")

settings = get_settings()


@dataclass(frozen=True)
class InvitationIssueResult:
    token_id: Optional[UUID]
    delivery: EmailDeliveryResult
    expires_at: Optional[datetime] = None


def generate_setup_token() -> str:
    """Generate a cryptographically secure, single-use setup token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest used for stored token hashes."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def build_invitation_url(token_value: str) -> str:
    """Build the recipient-facing invitation acceptance URL."""
    base = (settings.FRONTEND_BASE_URL or "http://localhost:5173").rstrip("/")
    return f"{base}/auth/setup?token={token_value}"


def _invitation_expiry(validity_days: Optional[int] = None) -> datetime:
    """Return the single-use token expiry instant.

    The platform-configured invitation validity (whole days, 1-30, as shown in
    the Company Admin invitation UI) drives the real token lifetime so the UI
    promise and the enforced expiry cannot drift apart. Callers that do not
    provide a validity window fall back to ``ACCOUNT_SETUP_TOKEN_EXPIRE_HOURS``.
    """
    now = datetime.now(timezone.utc)
    if validity_days is not None:
        days = min(30, max(1, int(validity_days)))
        return now + timedelta(days=days)
    return now + timedelta(
        hours=max(1, int(getattr(settings, "ACCOUNT_SETUP_TOKEN_EXPIRE_HOURS", 24) or 24))
    )


def _email_body(user: User, token_value: str, expires_at: datetime) -> tuple:
    from_addr = settings.SMTP_FROM_EMAIL or "noreply@sitesense.local"
    base = (settings.FRONTEND_BASE_URL or "http://localhost:5173").rstrip("/")
    url = f"{base}/auth/setup?token={token_value}"

    text_body = (
        "Hello,\n\n"
        f"{user.name} — you have been invited to administer a SiteSense company.\n\n"
        "To activate your Company Admin account, open the secure invitation link below "
        "and choose a password for your account:\n"
        f"{url}\n\n"
        f"This invitation expires at {expires_at.isoformat()}.\n"
        "If you did not expect this invitation, you can ignore this email.\n"
    )
    html_body = (
        "<p>Hello,</p>"
        f"<p>{user.name} — you have been invited to administer a SiteSense company.</p>"
        "<p>To activate your Company Admin account, open the secure invitation link "
        "below and choose a password for your account:</p>"
        f'<p><a href="{url}">{url}</a></p>'
        f"<p>This invitation expires at {expires_at.isoformat()}.</p>"
        "<p>If you did not expect this invitation, you can ignore this email.</p>"
    )
    return text_body, html_body


def send_invitation_email(
    user: User, token_value: str, expires_at: datetime
) -> EmailDeliveryResult:
    """Send the Company Admin invitation email through the SMTP service.

    ``expires_at`` must be the stored token expiry so the email always states
    the exact lifetime of the single-use token that was persisted.
    """
    text_body, html_body = _email_body(user, token_value, expires_at)
    return send_email(
        to_email=user.email,
        subject=f"[{settings.PROJECT_NAME}] Company Admin invitation",
        body=text_body,
        html_body=html_body,
        from_email=settings.SMTP_FROM_EMAIL,
        from_name=settings.SMTP_FROM_NAME,
    )


def create_company_admin_invitation(
    db: Session,
    *,
    email: str,
    name: str,
    created_by: User,
    site_id=None,
    company_id: Optional[UUID] = None,
    company_name: Optional[str] = None,
    validity_days: Optional[int] = None,
) -> InvitationIssueResult:
    """Create an inactive Company Admin account, bind a single-use token, and email it.

    ``validity_days`` (1-30) sets the stored token expiry to match the
    invitation validity configured in the platform UI; when omitted, the
    ``ACCOUNT_SETUP_TOKEN_EXPIRE_HOURS`` fallback applies.
    """
    from app.models.users_sites import Company, Site, SiteMembership
    from app.services.audit_service import AuditService
    from app.services.platform_service import PlatformService

    PlatformService._ensure_ready(db)
    normalized_email = (email or "").strip().lower()
    display_name = (name or "").strip()

    resolved_company_name = (company_name or "").strip() or None
    resolved_company_id = company_id
    if resolved_company_id is not None and not resolved_company_name:
        company_row = db.query(Company).filter(Company.id == resolved_company_id).first()
        if company_row:
            resolved_company_name = company_row.name

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user and existing_user.password_hash:
        raise ConflictError(
            message=f"User with email '{normalized_email}' already has a password; invitation cannot be issued."
        )

    user = existing_user
    granter_name = (
        f"{(created_by.first_name or '').strip()} {(created_by.last_name or '').strip()}".strip()
        if created_by is not None
        else ""
    ) or (created_by.name if created_by is not None else None)
    if user is None:
        user = User(
            name=display_name or normalized_email,
            email=normalized_email,
            role="admin",
            company_id=resolved_company_id,
            company_name=resolved_company_name,
            supervision=granter_name,
            password_hash=None,
        )
        db.add(user)
        db.flush()
        target_site_ids: list[UUID] = []
        if site_id is not None:
            target_site_ids.append(site_id)
        if resolved_company_id is not None:
            for c_site in db.query(Site).filter(Site.company_id == resolved_company_id).all():
                if c_site.id not in target_site_ids:
                    target_site_ids.append(c_site.id)
        for sid in target_site_ids:
            membership = (
                db.query(SiteMembership)
                .execution_options(include_inactive=True)
                .filter(SiteMembership.user_id == user.id, SiteMembership.site_id == sid)
                .first()
            )
            if membership is None:
                db.add(SiteMembership(user_id=user.id, site_id=sid))
            else:
                membership.is_active = True
        if target_site_ids:
            db.flush()
    else:
        if resolved_company_id is not None and user.company_id is None:
            user.company_id = resolved_company_id
            user.company_name = resolved_company_name
        if granter_name and user.role != "super_admin" and not (user.supervision or "").strip():
            user.supervision = granter_name
        db.flush()

    if resolved_company_id is not None:
        from app.services.platform_service import sync_company_and_admin_user

        comp_obj = db.query(Company).filter(Company.id == resolved_company_id).first()
        if comp_obj is not None and comp_obj.user_id is None:
            sync_company_and_admin_user(db, comp_obj, user)

    existing_unused = (
        db.query(AccountSetupToken)
        .filter(
            AccountSetupToken.user_id == user.id,
            AccountSetupToken.used_at.is_(None),
        )
        .all()
    )
    is_resend = len(existing_unused) > 0
    next_resend_count = (
        max(int(getattr(tok, "resend_count", 0) or 0) for tok in existing_unused) + 1
        if is_resend
        else 0
    )
    if is_resend and not resolved_company_id:
        prior_with_company = next(
            (tok for tok in existing_unused if getattr(tok, "company_id", None) is not None),
            None,
        )
        if prior_with_company is not None:
            resolved_company_id = prior_with_company.company_id
            resolved_company_name = resolved_company_name or prior_with_company.company_name

    # Supersede any outstanding invitation tokens for this account BEFORE
    # binding the new one; deleting afterwards would immediately remove the
    # token that was just created. Acceptance remains single-use through the
    # used_at flag on the selected token.
    db.query(AccountSetupToken).filter(
        AccountSetupToken.user_id == user.id,
        AccountSetupToken.used_at.is_(None),
    ).delete(synchronize_session=False)
    db.commit()

    now_utc = datetime.now(timezone.utc)
    token_value = generate_setup_token()
    token_hash = hash_token(token_value)
    expires_at = _invitation_expiry(validity_days)
    token = AccountSetupToken(
        user_id=user.id,
        company_id=resolved_company_id,
        company_name=resolved_company_name,
        invitee_name=display_name or user.name,
        resend_count=next_resend_count,
        last_resent_at=now_utc if is_resend else None,
        token_hash=token_hash,
        expires_at=expires_at,
        used_at=None,
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    token_id = token.id

    delivery = send_invitation_email(user, token_value, expires_at)
    token.delivery_status = "sent" if delivery.success else "delivery_failed"
    if created_by is not None:
        company_label = resolved_company_name or "Company Workspace"
        AuditService.record_event(
            db,
            action=(
                "company_admin_invitation_resent"
                if is_resend
                else "company_admin_invitation_created"
            ),
            entity_type="company_invitation",
            entity_id=token_id,
            user_id=created_by.id,
            details={
                "category": "company_invitations",
                "actorId": str(created_by.id),
                "actorName": created_by.name,
                "actorEmail": created_by.email,
                "targetType": "Company Admin Invitation",
                "targetId": str(token_id),
                "targetName": f"{company_label} — {display_name or user.name}",
                "companyId": str(resolved_company_id or ""),
                "companyName": company_label,
                "inviteeName": display_name or user.name,
                "inviteeEmail": normalized_email,
                "expiresAt": expires_at.isoformat(),
                "delivery": "Sent" if delivery.success else "Failed",
                "deliveryError": delivery.error,
            },
            commit=False,
        )
    db.commit()
    logger.info(
        f"Company Admin invitation processed for '{normalized_email}' by user "
        f"'{created_by.email if created_by else 'unknown'}': success={delivery.success}"
    )
    return InvitationIssueResult(
        token_id=token_id,
        delivery=delivery,
        expires_at=expires_at,
    )


def get_invitation_status(db: Session, token_value: str) -> str:
    """Return the current invitation lifecycle status for a token."""
    token_hash = hash_token(token_value)
    token = (
        db.query(AccountSetupToken)
        .filter(AccountSetupToken.token_hash == token_hash)
        .first()
    )
    if not token:
        return "revoked"
    if token.used_at is not None:
        return "accepted"
    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        return "expired"
    return "pending"


def revoke_company_admin_invitation(db: Session, token_value: str) -> bool:
    """Invalidate an outstanding invitation token."""
    token_hash = hash_token(token_value)
    token = (
        db.query(AccountSetupToken)
        .filter(AccountSetupToken.token_hash == token_hash)
        .first()
    )
    if not token:
        return False
    db.delete(token)
    db.commit()
    return True


def accept_company_admin_invitation(
    db: Session,
    *,
    token_value: str,
    new_password: str,
) -> User:
    """Validate an invitation token, set the account password and activate the user.

    The token must be unexpired and unused; acceptance marks it used so it can
    never be replayed against the same account.
    """
    token_hash = hash_token(token_value)
    token = (
        db.query(AccountSetupToken)
        .filter(AccountSetupToken.token_hash == token_hash)
        .first()
    )
    if not token:
        raise NotFoundError(message="Invitation token is invalid or has been revoked.")

    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise BadRequestError(message="Invitation has expired.")

    if token.used_at is not None:
        raise ConflictError(message="Invitation has already been accepted.")

    user = db.query(User).filter(User.id == token.user_id).first()
    if not user:
        raise NotFoundError(message="Invited account could not be found.")

    password = new_password or ""
    if len(password) < 6:
        raise BadRequestError(message="Password must be at least 6 characters long.")

    user.password_hash = hash_password(password)
    token.used_at = datetime.now(timezone.utc)
    from app.models.users_sites import Company, Site, SiteMembership
    from app.services.platform_service import sync_company_and_admin_user

    if (user.role or "").lower() == "admin" and getattr(user, "company_id", None) is not None:
        comp_obj = db.query(Company).filter(Company.id == user.company_id).first()
        if comp_obj is not None and (comp_obj.user_id is None or comp_obj.user_id == user.id):
            sync_company_and_admin_user(db, comp_obj, user)

    sync_sites: list[UUID] = []
    if user.role == "admin" and getattr(user, "company_id", None) is not None:
        for c_site in db.query(Site).filter(Site.company_id == user.company_id).all():
            if c_site.id not in sync_sites:
                sync_sites.append(c_site.id)
    for sid in sync_sites:
        has_mem = (
            db.query(SiteMembership)
            .execution_options(include_inactive=True)
            .filter(SiteMembership.user_id == user.id, SiteMembership.site_id == sid)
            .first()
        )
        if not has_mem:
            db.add(SiteMembership(user_id=user.id, site_id=sid))
        elif not has_mem.is_active:
            has_mem.is_active = True
    from app.services.audit_service import AuditService

    AuditService.record_event(
        db,
        action="accept_invitation",
        entity_type="company_invitation",
        entity_id=token.id,
        user_id=user.id,
        details={
            "category": "company_invitations",
            "actorId": str(user.id),
            "actorName": user.name,
            "actorEmail": user.email,
            "targetType": "Company Admin Invitation",
            "targetId": str(token.id),
            "targetName": f"{getattr(token, 'company_name', None) or 'Company Workspace'} — {user.name}",
            "email": user.email,
        },
        commit=False,
    )
    db.commit()
    db.refresh(user)
    return user
