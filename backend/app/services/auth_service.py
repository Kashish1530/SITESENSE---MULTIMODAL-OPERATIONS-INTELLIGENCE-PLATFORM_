from datetime import datetime, timezone
import re
from typing import List, Optional
import uuid
from sqlalchemy.orm import Session
from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.users_sites import RefreshToken, SiteMembership, User
from app.schemas.auth import (
    TokenRefreshResponse,
    TokenResponse,
    UserSummary,
)

logger = get_logger("app.services.auth")
settings = get_settings()


class AuthService:
    """Authentication and Role-Based Access Control Service."""

    @staticmethod
    def normalize_login_identifier(identifier: str) -> str:
        """Normalize account identifiers consistently for lookup and rate limiting."""
        return identifier.strip().lower()

    @classmethod
    def _build_user_summary(cls, user: User, requires_onboarding: bool = False) -> UserSummary:
        ordered_sites: list[uuid.UUID] = []
        for mem in getattr(user, "site_memberships", None) or []:
            if mem.site_id not in ordered_sites:
                ordered_sites.append(mem.site_id)

        role_low = (user.role or "").strip().lower()
        multi_site = role_low in ("admin", "super_admin", "supervisor", "reviewer")
        primary_site_id = None if multi_site else (ordered_sites[0] if ordered_sites else None)

        return UserSummary(
            id=user.id,
            user_id=user.id,
            serial_no=user.serial_no,
            first_name=user.first_name,
            last_name=user.last_name,
            name=user.name,
            email=user.email,
            role=user.role,
            company_id=getattr(user, "company_id", None),
            company_name=getattr(user, "company_name", None)
            or (user.company.name if getattr(user, "company", None) else None),
            site_id=primary_site_id,
            site_ids=ordered_sites,
            supervision=user.supervision,
            gender=user.gender,
            country=user.country,
            state=user.state,
            city=user.city,
            pincode=user.pincode,
            is_active=bool(user.is_active),
            address=user.address if isinstance(user.address, dict) else None,
            last_login_at=user.last_login_at,
            requires_onboarding=requires_onboarding,
        )

    @classmethod
    def authenticate_user(cls, db: Session, email: str, password: str) -> User:
        """Authenticate user credentials (email or serial employee ID) and return the active valid User."""
        normalized = cls.normalize_login_identifier(email)
        user = db.query(User).filter(User.email == normalized).first()
        if not user and "@" not in normalized:
            match = re.match(r"^(?:emp|adm|mgr|sup|rev|usr)-?0*(\d+)$", normalized)
            if not match and normalized.isdigit():
                match = re.match(r"^0*(\d+)$", normalized)
            if match:
                user = db.query(User).filter(User.serial_no == int(match.group(1))).first()

        if not user:
            logger.warning(f"Failed login attempt: email '{email}' not found")
            raise UnauthorizedError(
                message="Invalid email or password",
                detail={"field": "credentials"},
            )

        if (user.role or "").lower() == "super_admin":
            raise UnauthorizedError(
                message="Use the Platform Super Admin portal to sign in with this account.",
                detail={"field": "credentials"},
            )

        if not verify_password(password, user.password_hash):
            logger.warning(f"Failed login attempt: incorrect password for user '{email}'")
            raise UnauthorizedError(
                message="Invalid email or password",
                detail={"field": "credentials"},
            )

        return user

    @classmethod
    def create_token_pair(cls, db: Session, user: User) -> TokenResponse:
        """Issue access and refresh tokens, recording the refresh token and stamping last_login_at."""
        is_first_login = user.last_login_at is None
        now_utc = datetime.now(timezone.utc)
        user.last_login_at = now_utc

        access_token = create_access_token(
            subject=user.id,
            email=user.email,
            role=user.role,
        )
        refresh_token_str = create_refresh_token(subject=user.id)

        # Decode refresh token to extract exact expiration timestamp
        payload = decode_token(refresh_token_str)
        expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)

        # Store refresh token in database
        db_refresh_token = RefreshToken(
            user_id=user.id,
            token=refresh_token_str,
            expires_at=expires_at,
            revoked=False,
        )
        db.add(db_refresh_token)
        db.commit()
        db.refresh(user)

        return TokenResponse(
            token=access_token,
            access_token=access_token,
            refresh_token=refresh_token_str,
            token_type="bearer",
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            requires_onboarding=is_first_login,
            user=cls._build_user_summary(user, requires_onboarding=is_first_login),
        )

    @classmethod
    def complete_first_login_setup(
        cls,
        db: Session,
        user: User,
        *,
        new_password: str,
        gender: str,
        country: str,
        state: str,
        city: str,
        pincode: str,
        address: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
    ) -> TokenResponse:
        """Reset initial password and save required profile/location columns on first login."""
        if first_name is not None and first_name.strip():
            user.first_name = first_name.strip()
        if last_name is not None:
            user.last_name = last_name.strip() or None
        user.password_hash = hash_password(new_password)
        user.gender = gender.strip()
        user.country = country.strip()
        user.state = state.strip()
        clean_city = city.strip()
        clean_addr = (address or "").strip()
        user.city = (
            f"{clean_addr}, {clean_city}"
            if clean_addr and clean_addr.lower() not in clean_city.lower()
            else clean_city
        )
        user.pincode = pincode.strip()
        user.last_login_at = datetime.now(timezone.utc)

        db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked.is_(False),
        ).update({"revoked": True})

        access_token = create_access_token(
            subject=user.id,
            email=user.email,
            role=user.role,
        )
        refresh_token_str = create_refresh_token(subject=user.id)
        payload = decode_token(refresh_token_str)
        expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
        db.add(
            RefreshToken(
                user_id=user.id,
                token=refresh_token_str,
                expires_at=expires_at,
                revoked=False,
            )
        )
        db.commit()
        db.refresh(user)

        return TokenResponse(
            token=access_token,
            access_token=access_token,
            refresh_token=refresh_token_str,
            token_type="bearer",
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            requires_onboarding=False,
            user=cls._build_user_summary(user, requires_onboarding=False),
        )

    @classmethod
    def refresh_access_token(cls, db: Session, refresh_token_str: str) -> TokenRefreshResponse:
        """Rotate refresh token: validate existing token, revoke it, and issue a fresh pair."""
        payload = decode_token(refresh_token_str)
        if payload.get("type") != "refresh":
            raise UnauthorizedError(message="Invalid token type. Refresh token required.")

        user_id = payload.get("sub")
        if not user_id:
            raise UnauthorizedError(message="Malformed refresh token payload.")

        # Lookup token in database
        db_token = (
            db.query(RefreshToken)
            .filter(RefreshToken.token == refresh_token_str)
            .with_for_update()
            .first()
        )
        if not db_token:
            raise UnauthorizedError(message="Refresh token not recognized or already revoked.")

        if db_token.revoked:
            logger.warning(f"Attempt to reuse revoked refresh token for user {user_id}")
            db.query(RefreshToken).filter(
                RefreshToken.user_id == db_token.user_id,
                RefreshToken.revoked.is_(False),
            ).update({"revoked": True})
            db.commit()
            raise UnauthorizedError(message="Refresh token has been revoked. Please log in again.")

        # Normalize datetime for offset-naive (SQLite) and offset-aware (PostgreSQL)
        token_expires_at = db_token.expires_at
        if token_expires_at.tzinfo is None:
            token_expires_at = token_expires_at.replace(tzinfo=timezone.utc)

        if token_expires_at < datetime.now(timezone.utc):
            raise UnauthorizedError(message="Refresh token has expired. Please log in again.")

        user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
        if not user:
            raise UnauthorizedError(message="User associated with token no longer exists.")
        if not user.password_hash:
            raise UnauthorizedError(message="User account is inactive.")

        # Revoke the used refresh token (Token Rotation Security)
        db_token.revoked = True

        # Generate new token pair
        new_access_token = create_access_token(
            subject=user.id,
            email=user.email,
            role=user.role,
        )
        new_refresh_token = create_refresh_token(subject=user.id)
        new_payload = decode_token(new_refresh_token)
        new_expires_at = datetime.fromtimestamp(new_payload["exp"], tz=timezone.utc)

        db_new_token = RefreshToken(
            user_id=user.id,
            token=new_refresh_token,
            expires_at=new_expires_at,
            revoked=False,
        )
        db.add(db_new_token)
        db.commit()

        return TokenRefreshResponse(
            token=new_access_token,
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            token_type="bearer",
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        )

    @classmethod
    def revoke_refresh_token(cls, db: Session, refresh_token_str: str) -> bool:
        """Mark refresh token as revoked upon user logout."""
        db_token = (
            db.query(RefreshToken)
            .filter(RefreshToken.token == refresh_token_str)
            .with_for_update()
            .first()
        )
        if db_token:
            db_token.revoked = True
            db.commit()
            return True
        return False

    @classmethod
    def change_password(
        cls, db: Session, user: User, current_password: str, new_password: str
    ) -> None:
        """Verify current password, update password hash, and revoke all active refresh tokens."""
        if not verify_password(current_password, user.password_hash):
            raise BadRequestError(message="Current password does not match.")

        user.password_hash = hash_password(new_password)

        # Revoke all active refresh tokens for this user
        db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False)
        ).update({"revoked": True})

        db.commit()
        logger.info(f"Password changed and sessions revoked for user: {user.email}")
