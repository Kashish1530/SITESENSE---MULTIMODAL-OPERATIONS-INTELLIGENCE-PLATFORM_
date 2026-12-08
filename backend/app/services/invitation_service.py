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
    validity_days: Optional[int] = None,
) -> InvitationIssueResult:
    """Create an inactive Company Admin account, bind a single-use token, and email it.

    ``validity_days`` (1-30) sets the stored token expiry to match the
    invitation validity configured in the platform UI; when omitted, the
    ``ACCOUNT_SETUP_TOKEN_EXPIRE_HOURS`` fallback applies.
    """
    normalized_email = (email or "").strip().lower()
    display_name = (name or "").strip()

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user and existing_user.password_hash:
        raise ConflictError(
            message=f"User with email '{normalized_email}' already has a password; invitation cannot be issued."
        )

    user = existing_user
    if user is None:
        user = User(
            name=display_name or normalized_email,
            email=normalized_email,
            role="admin",
            password_hash=None,
            is_active=False,
        )
        db.add(user)
        db.flush()

    # Supersede any outstanding invitation tokens for this account BEFORE
    # binding the new one; deleting afterwards would immediately remove the
    # token that was just created. Acceptance remains single-use through the
    # used_at flag on the selected token.
    db.query(AccountSetupToken).filter(
        AccountSetupToken.user_id == user.id,
        AccountSetupToken.used_at.is_(None),
    ).delete(synchronize_session=False)
    db.commit()

    token_value = generate_setup_token()
    token_hash = hash_token(token_value)
    expires_at = _invitation_expiry(validity_days)
    token = AccountSetupToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=expires_at,
        used_at=None,
    )
    db.add(token)
    db.commit()
    token_id = token.id

    delivery = send_invitation_email(user, token_value, expires_at)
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
    user.is_active = True
    token.used_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return user
