from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets
from typing import Any, Dict, List, Optional
import uuid
from sqlalchemy import Table, func
from sqlalchemy.orm import Session
from app.config.settings import get_settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.logging import get_logger
from app.core.tracing import log_flow_step
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.password_reset import PasswordResetRequest, PasswordResetToken
from app.models.system import Notification
from app.models.users_sites import Company, RefreshToken, User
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
    def _build_user_summary(
        cls,
        user: User,
        requires_onboarding: bool = False,
        db: Optional[Session] = None,
    ) -> UserSummary:
        ordered_sites: list[uuid.UUID] = []
        direct_site_id = getattr(user, "site_id", None)
        if direct_site_id is not None:
            ordered_sites.append(direct_site_id)
        if db is not None:
            from app.api.deps import get_accessible_site_ids, get_user_assigned_sites

            for site in get_user_assigned_sites(db, user):
                if site.id not in ordered_sites:
                    ordered_sites.append(site.id)
            if (user.role or "").strip().lower() in ("admin", "manager", "supervisor"):
                for sid in get_accessible_site_ids(db, user) or []:
                    if sid not in ordered_sites:
                        ordered_sites.append(sid)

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
    def _lookup_user_by_identifier(cls, db: Session, identifier: str) -> Optional[User]:
        """Find user by normalized email or employee serial identifier."""
        normalized = cls.normalize_login_identifier(identifier)
        if not normalized:
            return None
        user = db.query(User).filter(User.email == normalized).first()
        if not user and "@" not in normalized:
            match = re.match(r"^(?:emp|adm|mgr|sup|rev|usr)-?0*(\d+)$", normalized)
            if not match and normalized.isdigit():
                match = re.match(r"^0*(\d+)$", normalized)
            if match:
                user = db.query(User).filter(User.serial_no == int(match.group(1))).first()
        return user

    @classmethod
    def authenticate_user(cls, db: Session, email: str, password: str) -> User:
        """Authenticate user credentials (email or serial employee ID) and return the active valid User."""
        user = cls._lookup_user_by_identifier(db, email)

        if not user:
            logger.warning(f"Failed login attempt: email '{email}' not found")
            log_flow_step("ISSUE", f"Login failed for '{email}': user not found", level="warning")
            raise UnauthorizedError(
                message="Invalid email or password",
                detail={"field": "credentials"},
            )

        if (user.role or "").lower() == "super_admin":
            log_flow_step("ISSUE", f"Login rejected on standard portal for super_admin '{email}'", level="warning")
            raise UnauthorizedError(
                message="Invalid email or password",
                detail={"field": "credentials"},
            )

        if not user.is_active:
            logger.warning(f"Failed login attempt: inactive user '{email}'")
            log_flow_step("ISSUE", f"Login failed for '{email}': account inactive", level="warning")
            raise UnauthorizedError(
                message="Invalid email or password",
                detail={"field": "credentials"},
            )

        if not verify_password(password, user.password_hash):
            logger.warning(f"Failed login attempt: incorrect password for user '{email}'")
            log_flow_step("ISSUE", f"Login failed for '{email}': incorrect password", level="warning")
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
        # No db.refresh(user): all summary fields are already in memory, and
        # refreshing can force-load relationships (e.g. site_memberships)
        # whose absence would fail an otherwise successful login.

        portal_name = "super_admin" if (user.role or "").strip().lower() == "super_admin" else "standard"
        log_flow_step(
            "AUTH",
            f"User login through login page : {user.name}",
            email=user.email,
            role=user.role,
            portal=portal_name,
            onboarding=is_first_login,
        )

        return TokenResponse(
            token=access_token,
            access_token=access_token,
            refresh_token=refresh_token_str,
            token_type="bearer",
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            requires_onboarding=is_first_login,
            user=cls._build_user_summary(user, requires_onboarding=is_first_login, db=db),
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
            user=cls._build_user_summary(user, requires_onboarding=False, db=db),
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
        if not user.is_active or not user.password_hash:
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

    @staticmethod
    def _hash_reset_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _resolve_reset_base_url(origin_base_url: Optional[str]) -> str:
        fallback = (settings.FRONTEND_BASE_URL or "http://localhost:5173").rstrip("/")
        candidate = (origin_base_url or "").strip().rstrip("/")
        if not candidate:
            return fallback
        if candidate in {str(o).rstrip("/") for o in (settings.CORS_ORIGINS or [])}:
            return candidate
        if re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", candidate):
            return candidate
        return fallback

    @staticmethod
    def _ensure_password_reset_table(db: Session) -> None:
        for model in (PasswordResetToken, PasswordResetRequest):
            table = model.__table__
            if isinstance(table, Table):
                table.create(bind=db.get_bind(), checkfirst=True)

    @classmethod
    def _notify_password_reset_approvers(
        cls,
        db: Session,
        *,
        requester: User,
        requester_role: str,
        approver_role: str,
    ) -> None:
        """Create in-app notifications for Admins (or Super Admins) when a reset request is submitted."""
        if approver_role == "super_admin":
            approvers = (
                db.query(User)
                .filter(
                    func.lower(User.role) == "super_admin",
                    User.is_active.is_(True),
                )
                .all()
            )
            title = "Admin Password Reset Approval Request"
            message = (
                f"Admin {requester.name} ({requester.email}) requested a password reset. "
                "Review and approve or reject in Password Resets."
            )
        else:
            query = db.query(User).filter(
                func.lower(User.role) == "admin",
                User.is_active.is_(True),
            )
            if requester.company_id is not None:
                query = query.filter(User.company_id == requester.company_id)
            else:
                query = query.filter(User.company_id.is_(None))
            approvers = query.all()
            title = "Password Reset Approval Request"
            message = (
                f"{requester.name} ({requester.email}, role: {requester_role}) requested a password reset. "
                "Review and approve or reject in Password Resets."
            )

        for approver in approvers:
            db.add(
                Notification(
                    user_id=approver.id,
                    title=title,
                    message=message,
                    notification_type="password_reset_request",
                    status="unread",
                )
            )

    @classmethod
    def _serialize_password_reset_request(
        cls,
        db: Session,
        req: PasswordResetRequest,
    ) -> Dict[str, Any]:
        target_user = db.query(User).filter(User.id == req.user_id).first()
        reviewer = (
            db.query(User).filter(User.id == req.reviewed_by_user_id).first()
            if req.reviewed_by_user_id
            else None
        )
        company_name = target_user.company_name if target_user else None
        if not company_name and req.company_id:
            company = db.query(Company).filter(Company.id == req.company_id).first()
            company_name = company.name if company else None
        token_row = (
            db.query(PasswordResetToken).filter(PasswordResetToken.id == req.approved_token_id).first()
            if req.approved_token_id
            else None
        )
        return {
            "id": str(req.id),
            "user_id": str(req.user_id),
            "user_name": target_user.name if target_user else "Unknown User",
            "user_email": target_user.email if target_user else "",
            "requester_role": req.requester_role,
            "approver_role": req.approver_role,
            "company_id": str(req.company_id) if req.company_id else None,
            "company_name": company_name,
            "status": req.status,
            "rejection_reason": req.rejection_reason,
            "reviewed_by_user_id": str(req.reviewed_by_user_id) if req.reviewed_by_user_id else None,
            "reviewed_by_name": reviewer.name if reviewer else None,
            "reviewed_at": req.reviewed_at.isoformat() if req.reviewed_at else None,
            "created_at": req.created_at.isoformat() if req.created_at else "",
            "updated_at": req.updated_at.isoformat() if req.updated_at else None,
            "expires_at": token_row.expires_at.isoformat() if token_row and token_row.expires_at else None,
        }

    @classmethod
    def request_password_reset(
        cls,
        db: Session,
        identifier: str,
        *,
        portal: str = "app",
        origin_base_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Submit an approval-gated password reset request (or direct link for Super Admin portal)."""
        cls._ensure_password_reset_table(db)
        normalized_portal = "super_admin" if portal == "super_admin" else "app"

        clean_identifier = (identifier or "").strip()
        if not clean_identifier:
            raise BadRequestError(message="Please enter your email or Employee ID.")

        if normalized_portal == "super_admin":
            generic_message = (
                "If an account matches those details, password reset instructions have been sent."
            )
            normalized_email = cls.normalize_login_identifier(clean_identifier)
            user = db.query(User).filter(User.email == normalized_email).first()
            if (
                not user
                or not user.is_active
                or (user.role or "").strip().lower() != "super_admin"
            ):
                return {"success": True, "message": generic_message}

            # Supersede outstanding unused reset tokens for the same account & portal
            db.query(PasswordResetToken).filter(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.portal == normalized_portal,
                PasswordResetToken.used_at.is_(None),
            ).delete(synchronize_session=False)

            raw_token = secrets.token_urlsafe(32)
            token_hash = cls._hash_reset_token(raw_token)
            now_utc = datetime.now(timezone.utc)
            expires_at = now_utc + timedelta(minutes=60)

            db.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=token_hash,
                    portal=normalized_portal,
                    expires_at=expires_at,
                    used_at=None,
                )
            )

            base_url = cls._resolve_reset_base_url(origin_base_url)
            reset_url = f"{base_url}/auth/reset-password?token={raw_token}&portal=super_admin"

            from app.services.email_service import send_password_reset_email

            delivery = send_password_reset_email(
                to_email=user.email,
                user_name=user.name,
                reset_url=reset_url,
                expires_at_iso=expires_at.isoformat(),
                portal_label="Platform Super Admin",
            )
            db.commit()
            logger.info(
                f"Password reset requested for '{user.email}' (portal=super_admin): email_sent={delivery.success}"
            )
            return {"success": True, "message": generic_message}

        # Main app portal: approval-gated flow
        generic_app_message = (
            "If an account matches those details, a password reset approval request has been submitted."
        )
        user = cls._lookup_user_by_identifier(db, clean_identifier)
        if (
            not user
            or not user.is_active
            or (user.role or "").strip().lower() == "super_admin"
        ):
            return {"success": True, "message": generic_app_message}

        requester_role = (user.role or "field").strip().lower()
        approver_role = "super_admin" if requester_role == "admin" else "admin"

        # Cancel any prior pending approval requests and remove un-used tokens for this user
        db.query(PasswordResetRequest).filter(
            PasswordResetRequest.user_id == user.id,
            PasswordResetRequest.status == "pending",
        ).update({"status": "cancelled"}, synchronize_session=False)

        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.portal == "app",
            PasswordResetToken.used_at.is_(None),
        ).delete(synchronize_session=False)

        reset_request = PasswordResetRequest(
            user_id=user.id,
            company_id=user.company_id,
            requester_role=requester_role,
            approver_role=approver_role,
            portal="app",
            origin_base_url=cls._resolve_reset_base_url(origin_base_url),
            status="pending",
        )
        db.add(reset_request)
        cls._notify_password_reset_approvers(
            db,
            requester=user,
            requester_role=requester_role,
            approver_role=approver_role,
        )
        db.commit()
        logger.info(
            f"Password reset approval requested for '{user.email}' "
            f"(requester_role={requester_role}, approver_role={approver_role})"
        )
        return {"success": True, "message": generic_app_message}

    @classmethod
    def list_password_reset_requests(
        cls,
        db: Session,
        *,
        approver_role: str,
        company_id: Optional[uuid.UUID] = None,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List password reset approval requests scoped to Admin (company) or Super Admin."""
        cls._ensure_password_reset_table(db)
        query = db.query(PasswordResetRequest).filter(
            PasswordResetRequest.approver_role == approver_role
        )
        if approver_role == "admin":
            if company_id is not None:
                query = query.filter(PasswordResetRequest.company_id == company_id)
            else:
                query = query.filter(PasswordResetRequest.company_id.is_(None))
        if status_filter and status_filter.strip().lower() != "all":
            query = query.filter(PasswordResetRequest.status == status_filter.strip().lower())

        rows = query.order_by(PasswordResetRequest.created_at.desc()).all()
        return [cls._serialize_password_reset_request(db, row) for row in rows]

    @classmethod
    def approve_password_reset_request(
        cls,
        db: Session,
        request_id: uuid.UUID,
        *,
        reviewer: User,
        expected_approver_role: str,
    ) -> Dict[str, Any]:
        """Approve a pending password reset request, issue a single-use token, and email the user."""
        cls._ensure_password_reset_table(db)
        req = db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id).first()
        if not req:
            raise NotFoundError(message="Password reset request not found.")
        if req.approver_role != expected_approver_role:
            raise ForbiddenError(message="You are not authorized to review this password reset request.")
        if expected_approver_role == "admin" and req.company_id != reviewer.company_id:
            raise ForbiddenError(message="You can only review password reset requests for your own company.")
        if req.status != "pending":
            raise ConflictError(message=f"Password reset request is already {req.status}.")

        user = db.query(User).filter(User.id == req.user_id).first()
        if not user or not user.is_active:
            raise BadRequestError(message="Target user account is missing or inactive.")

        # Supersede any prior unused app tokens for this user
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.portal == "app",
            PasswordResetToken.used_at.is_(None),
        ).delete(synchronize_session=False)

        raw_token = secrets.token_urlsafe(32)
        token_hash = cls._hash_reset_token(raw_token)
        now_utc = datetime.now(timezone.utc)
        expires_at = now_utc + timedelta(minutes=60)

        token_row = PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            portal="app",
            expires_at=expires_at,
            used_at=None,
        )
        db.add(token_row)
        db.flush()

        req.status = "approved"
        req.reviewed_by_user_id = reviewer.id
        req.reviewed_at = now_utc
        req.approved_token_id = token_row.id

        base_url = cls._resolve_reset_base_url(req.origin_base_url)
        reset_url = f"{base_url}/auth/reset-password?token={raw_token}"

        from app.services.email_service import send_password_reset_email

        delivery = send_password_reset_email(
            to_email=user.email,
            user_name=user.name,
            reset_url=reset_url,
            expires_at_iso=expires_at.isoformat(),
            portal_label="SiteSense Workspace",
        )

        db.add(
            Notification(
                user_id=user.id,
                title="Password Reset Approved",
                message=(
                    f"Your password reset request was approved by {reviewer.name}. "
                    "Please check your email for the single-use reset link."
                ),
                notification_type="password_reset_approved",
                status="unread",
            )
        )

        db.commit()
        db.refresh(req)
        logger.info(
            f"Password reset request {req.id} approved by '{reviewer.email}' for '{user.email}': email_sent={delivery.success}"
        )
        return {
            "request": cls._serialize_password_reset_request(db, req),
            "email_sent": bool(delivery.success),
            "email_error": None if delivery.success else delivery.error,
            "reset_url": None,
            "message": (
                f"Password reset approved and reset link sent directly to {user.email}."
                if delivery.success
                else f"Password reset approved for {user.email}, but email delivery failed ({delivery.error or 'SMTP unavailable'})."
            ),
        }

    @classmethod
    def reject_password_reset_request(
        cls,
        db: Session,
        request_id: uuid.UUID,
        *,
        reviewer: User,
        expected_approver_role: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reject a pending password reset request."""
        cls._ensure_password_reset_table(db)
        req = db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id).first()
        if not req:
            raise NotFoundError(message="Password reset request not found.")
        if req.approver_role != expected_approver_role:
            raise ForbiddenError(message="You are not authorized to review this password reset request.")
        if expected_approver_role == "admin" and req.company_id != reviewer.company_id:
            raise ForbiddenError(message="You can only review password reset requests for your own company.")
        if req.status != "pending":
            raise ConflictError(message=f"Password reset request is already {req.status}.")

        req.status = "rejected"
        req.reviewed_by_user_id = reviewer.id
        req.reviewed_at = datetime.now(timezone.utc)
        req.rejection_reason = (reason or "").strip() or None
        db.commit()
        db.refresh(req)
        logger.info(f"Password reset request {req.id} rejected by '{reviewer.email}'")
        return cls._serialize_password_reset_request(db, req)

    @classmethod
    def get_password_reset_status(cls, db: Session, token_value: str) -> Dict[str, str]:
        """Return non-sensitive lifecycle status of a password reset token."""
        cls._ensure_password_reset_table(db)
        token_hash = cls._hash_reset_token((token_value or "").strip())
        token_row = (
            db.query(PasswordResetToken)
            .filter(PasswordResetToken.token_hash == token_hash)
            .first()
        )
        if not token_row:
            return {"status": "invalid", "portal": "app"}
        portal = token_row.portal or "app"
        if token_row.used_at is not None:
            return {"status": "used", "portal": portal}
        if portal == "app":
            linked_req = (
                db.query(PasswordResetRequest)
                .filter(PasswordResetRequest.approved_token_id == token_row.id)
                .first()
            )
            if linked_req and linked_req.status != "approved":
                return {
                    "status": "used" if linked_req.status == "completed" else "invalid",
                    "portal": portal,
                }
        expires_at = token_row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            return {"status": "expired", "portal": portal}
        return {"status": "pending", "portal": portal}

    @classmethod
    def confirm_password_reset(
        cls, db: Session, token_value: str, new_password: str
    ) -> Dict[str, Any]:
        """Validate a single-use reset token, update password hash, and revoke active sessions."""
        cls._ensure_password_reset_table(db)
        token_hash = cls._hash_reset_token((token_value or "").strip())
        token_row = (
            db.query(PasswordResetToken)
            .filter(PasswordResetToken.token_hash == token_hash)
            .first()
        )
        if not token_row:
            raise NotFoundError(message="Password reset link is invalid or has expired.")

        if token_row.used_at is not None:
            raise ConflictError(message="This password reset link has already been used.")

        linked_req = None
        if (token_row.portal or "app") == "app":
            linked_req = (
                db.query(PasswordResetRequest)
                .filter(PasswordResetRequest.approved_token_id == token_row.id)
                .first()
            )
            if linked_req and linked_req.status != "approved":
                raise ForbiddenError(
                    message="This password reset request has not been approved."
                )

        expires_at = token_row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        now_utc = datetime.now(timezone.utc)
        if expires_at < now_utc:
            raise BadRequestError(message="Password reset link has expired. Please request a new one.")

        password = new_password or ""
        if len(password) < 6 or len(password) > 128:
            raise BadRequestError(message="Password must be between 6 and 128 characters long.")

        user = db.query(User).filter(User.id == token_row.user_id).first()
        if not user:
            raise NotFoundError(message="User account could not be found.")
        if not user.is_active:
            raise UnauthorizedError(message="User account is inactive.")

        user.password_hash = hash_password(password)
        token_row.used_at = now_utc
        if linked_req:
            linked_req.status = "completed"

        db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id,
            RefreshToken.revoked.is_(False),
        ).update({"revoked": True})

        db.commit()
        logger.info(f"Password reset completed for '{user.email}' (portal={token_row.portal})")
        return {
            "success": True,
            "portal": token_row.portal or "app",
            "message": "Your password has been reset. You can now sign in with your new password.",
        }
