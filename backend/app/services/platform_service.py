"""Service managing Platform Super Admin authentication, DB persistence, and Admin portal sync."""

import html
import secrets
import string
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, inspect as sa_inspect, or_, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.logging import get_logger
from app.core.security import hash_password, verify_password
from app.models.account_setup import AccountSetupToken
from app.models.agent_review import AgentRun, AgentToolCall, ChatMessage, ChatSession, Review, Ticket
from app.models.computer_vision import Detection, ObstacleClassification, TrackingResult, ZoneConfig
from app.models.inspections_media import Inspection, Job, Media
from app.models.knowledge_compliance import Extraction, Finding, Policy, PolicyChunk, Rule
from app.models.platform import (
    PlatformCompanyRequest,
    PlatformSetting,
    default_platform_notifications,
)
from app.models.site_text_intelligence import (
    SiteTextComplianceCheck,
    SiteTextEntity,
    SiteTextGenAIContext,
    SiteTextReport,
    SiteTextReviewQueue,
)
from app.models.system import AuditLog, Notification, Report
from app.models.users_sites import Company, RefreshToken, Site, SiteMembership, User
from app.schemas.admin import (
    AdminCompanyResponse,
    AdminPlatformGovernanceSummary,
    AdminSettingsSyncResponse,
    OrganizationSettingsPayload,
)
from app.schemas.platform import (
    PlatformAdminCandidate,
    PlatformAdminSummary,
    PlatformAuditActorSchema,
    PlatformAuditEventResponse,
    PlatformBootstrapResponse,
    PlatformCompanyCreate,
    PlatformCompanyRequestResponse,
    PlatformCompanyResponse,
    PlatformCompanyUpdate,
    PlatformInvitationItemResponse,
    PlatformLoginResponse,
    PlatformNotificationPreferencesSchema,
    PlatformPublicConfigResponse,
    PlatformRequestTransitionInput,
    PlatformSettingsPayload,
    PlatformSuperAdminCreate,
    PlatformSuperAdminUpdate,
)
from app.config.settings import get_settings
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.email_service import EmailDeliveryResult, send_email

logger = get_logger("app.services.platform")

_INIT_LOCK = threading.Lock()
_INITIALIZED_BINDS: set[str] = set()

SEED_SUPER_ADMIN_EMAIL = "owner@sitesense.io"
SEED_SUPER_ADMIN_NAME = "Platform Owner"
SEED_SUPER_ADMIN_PASSWORD = "PlatformDemo@2026"

INITIAL_COMPANY_REQUESTS: List[Dict[str, Any]] = []

_PLATFORM_AUDIT_ENTITY_TYPES = {
    "authentication",
    "company",
    "company_request",
    "company_invitation",
    "super_admin",
    "platform_settings",
    "organization_settings",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_dt(value: Optional[datetime]) -> str:
    if value is None:
        return _utcnow().isoformat()
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.isoformat()


def _date_only(value: Optional[datetime]) -> str:
    return _iso_dt(value)[:10]


def _default_company_contact(company: Company) -> Tuple[str, str]:
    person = (company.contact_person or "").strip() or f"{company.code.title()} Operations Lead"
    email = (company.contact_email or "").strip() or f"admin.{company.code.lower()}@sitesense.io"
    return person, email


def _resolve_owner_user_id(db: Session) -> Optional[uuid.UUID]:
    """Identify the protected primary platform owner without overloading user.supervision."""
    seed_owner = (
        db.query(User.id)
        .filter(User.role == "super_admin", func.lower(User.email) == SEED_SUPER_ADMIN_EMAIL)
        .first()
    )
    if seed_owner is not None:
        return seed_owner[0]
    first_sa = (
        db.query(User.id)
        .filter(User.role == "super_admin")
        .order_by(User.created_at.asc(), User.serial_no.asc(), User.id.asc())
        .first()
    )
    return first_sa[0] if first_sa is not None else None


def _is_owner_user(
    user: User,
    *,
    db: Optional[Session] = None,
    owner_id: Optional[uuid.UUID] = None,
) -> bool:
    if (user.role or "").strip().lower() != "super_admin":
        return False
    if owner_id is not None:
        return user.id == owner_id
    if db is not None:
        return user.id == _resolve_owner_user_id(db)
    return (user.email or "").strip().lower() == SEED_SUPER_ADMIN_EMAIL


def _to_admin_summary(
    user: User,
    *,
    db: Optional[Session] = None,
    owner_id: Optional[uuid.UUID] = None,
) -> PlatformAdminSummary:
    return PlatformAdminSummary(
        id=str(user.id),
        name=user.name,
        email=user.email,
        role="super_admin",
        isActive=bool(user.password_hash),
        isOwner=_is_owner_user(user, db=db, owner_id=owner_id),
    )


def _to_admin_candidate(user: User) -> PlatformAdminCandidate:
    resolved_comp = getattr(user, "company_name", None) or (
        user.company.name if getattr(user, "company", None) else None
    )
    return PlatformAdminCandidate(
        id=str(user.id),
        serialNo=user.serial_no,
        firstName=user.first_name,
        lastName=user.last_name,
        name=user.name,
        email=user.email,
        country=user.country,
        state=user.state,
        city=user.city,
        pincode=user.pincode,
        companyId=str(user.company_id) if user.company_id else None,
        companyName=resolved_comp,
    )


def sync_company_and_admin_user(
    db: Session,
    company: Company,
    admin_user: User,
) -> None:
    """Link companies.user_id to the assigned admin user and match details across both tables."""
    company.user_id = admin_user.id
    admin_full_name = (
        f"{(admin_user.first_name or '').strip()} {(admin_user.last_name or '').strip()}".strip()
        or admin_user.name
    )
    if admin_full_name:
        company.contact_person = admin_full_name
    elif company.contact_person:
        parts = company.contact_person.strip().split(None, 1)
        admin_user.first_name = parts[0] if parts else admin_user.first_name
        admin_user.last_name = parts[1] if len(parts) > 1 else ""

    if admin_user.email:
        company.contact_email = admin_user.email

    for field in ("country", "state", "city", "pincode"):
        admin_val = (getattr(admin_user, field, None) or "").strip() or None
        comp_val = (getattr(company, field, None) or "").strip() or None
        if admin_val is not None:
            setattr(company, field, admin_val)
        elif comp_val is not None:
            setattr(admin_user, field, comp_val)

    admin_user.company_id = company.id
    admin_user.company_name = company.name
    db.flush()

    for c_site in db.query(Site).filter(Site.company_id == company.id).all():
        has_mem = (
            db.query(SiteMembership)
            .filter(SiteMembership.user_id == admin_user.id, SiteMembership.site_id == c_site.id)
            .first()
        )
        if not has_mem:
            db.add(SiteMembership(user_id=admin_user.id, site_id=c_site.id))


def _generate_temporary_password(length: int = 14) -> str:
    """Generate a cryptographically random temporary password meeting complexity rules."""
    rng = secrets.SystemRandom()
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    symbols = "@#$%!*-_"
    chars = [
        rng.choice(upper),
        rng.choice(lower),
        rng.choice(digits),
        rng.choice(symbols),
    ]
    pool = upper + lower + digits + symbols
    chars.extend(rng.choice(pool) for _ in range(max(length - len(chars), 4)))
    rng.shuffle(chars)
    return "".join(chars)


def _format_admin_employee_id(user: User) -> Optional[str]:
    if user.serial_no is not None:
        return f"ADM-{int(user.serial_no):03d}"
    return None


def _send_company_admin_credentials_email(
    *,
    company: Company,
    admin_user: User,
    raw_password: Optional[str],
) -> EmailDeliveryResult:
    """Send Company Admin User ID and password via SMTP to the company contact email."""
    settings = get_settings()
    recipient = (company.contact_email or admin_user.email or "").strip().lower()
    login_url = (settings.FRONTEND_BASE_URL or "http://localhost:5173").rstrip("/")
    employee_id = _format_admin_employee_id(admin_user)
    greeting_name = (company.contact_person or admin_user.name or "Company Administrator").strip()
    app_name = settings.PROJECT_NAME or "SiteSense"

    if raw_password:
        subject = f"[{app_name}] Your Company Admin Credentials for {company.name}"
        password_line_text = f"Password: {raw_password}"
        password_row_html = (
            f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Password</td>"
            f"<td style='padding:6px 12px;font-family:monospace;color:#0f172a;'>{html.escape(raw_password)}</td></tr>"
        )
        note_text = "Please sign in and update your password after your first login."
    else:
        subject = f"[{app_name}] Company Admin Access Linked for {company.name}"
        password_line_text = "Password: Use your existing account password"
        password_row_html = (
            "<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Password</td>"
            "<td style='padding:6px 12px;color:#0f172a;'>Use your existing account password</td></tr>"
        )
        note_text = "Your existing SiteSense account password remains active."

    employee_line_text = f"Employee ID: {employee_id}\n" if employee_id else ""
    employee_row_html = (
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Employee ID</td>"
        f"<td style='padding:6px 12px;font-family:monospace;color:#0f172a;'>{html.escape(employee_id)}</td></tr>"
        if employee_id
        else ""
    )

    text_body = (
        f"Hello {greeting_name},\n\n"
        f"Your company has been registered on {app_name}.\n\n"
        f"Company Name: {company.name}\n"
        f"Company Code: {company.code}\n"
        f"User ID (Email): {admin_user.email}\n"
        f"{employee_line_text}"
        f"Account UUID: {admin_user.id}\n"
        f"{password_line_text}\n"
        f"Sign In URL: {login_url}\n\n"
        f"{note_text}\n"
    )

    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#0f172a;'>"
        f"<h2 style='margin-bottom:8px;'>Welcome to {html.escape(app_name)}</h2>"
        f"<p>Hello {html.escape(greeting_name)},</p>"
        f"<p>Your company <strong>{html.escape(company.name)}</strong> "
        f"(<code>{html.escape(company.code)}</code>) has been added. "
        "Use the credentials below to access the portal:</p>"
        "<table style='border-collapse:collapse;width:100%;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;'>"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>User ID (Email)</td>"
        f"<td style='padding:6px 12px;color:#0f172a;'>{html.escape(admin_user.email)}</td></tr>"
        f"{employee_row_html}"
        f"{password_row_html}"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Account UUID</td>"
        f"<td style='padding:6px 12px;font-family:monospace;font-size:12px;color:#475569;'>{html.escape(str(admin_user.id))}</td></tr>"
        "</table>"
        f"<p style='margin-top:16px;'><a href='{html.escape(login_url)}' "
        "style='display:inline-block;background:#2563eb;color:#ffffff;padding:10px 18px;"
        "border-radius:8px;text-decoration:none;font-weight:600;'>Sign In to SiteSense</a></p>"
        f"<p style='font-size:13px;color:#475569;'>{html.escape(note_text)}</p>"
        "</div>"
    )

    return send_email(
        to_email=recipient,
        subject=subject,
        body=text_body,
        html_body=html_body,
        from_email=settings.SMTP_FROM_EMAIL,
        from_name=settings.SMTP_FROM_NAME,
    )


def _to_company_response(
    company: Company,
    site_count: int = 0,
    delivery: Optional[EmailDeliveryResult] = None,
) -> PlatformCompanyResponse:
    contact_person, contact_email = _default_company_contact(company)
    delivery_status: Optional[str] = None
    delivery_recipient: Optional[str] = None
    delivery_message: Optional[str] = None
    delivery_error: Optional[str] = None
    if delivery is not None:
        delivery_status = "sent" if delivery.success else "failed"
        delivery_recipient = delivery.recipient
        delivery_message = delivery.message
        delivery_error = delivery.error
    return PlatformCompanyResponse(
        id=str(company.id),
        companyId=str(company.id),
        serialNo=company.serial_no,
        name=company.name,
        code=company.code,
        contactPerson=contact_person,
        contactEmail=contact_email,
        country=company.country,
        state=company.state,
        city=company.city,
        pincode=company.pincode,
        userId=str(company.user_id) if getattr(company, "user_id", None) else None,
        industry=company.industry or "warehouse",
        createdDate=_date_only(company.created_at),
        siteCount=site_count,
        emailDeliveryStatus=delivery_status,
        emailDeliveryRecipient=delivery_recipient,
        emailDeliveryMessage=delivery_message,
        emailDeliveryError=delivery_error,
    )


def _to_request_response(req: PlatformCompanyRequest) -> PlatformCompanyRequestResponse:
    return PlatformCompanyRequestResponse(
        id=req.id,
        companyName=req.company_name,
        requesterName=req.requester_name,
        contactEmail=req.contact_email,
        phoneNumber=req.phone_number,
        message=req.message,
        submittedAt=req.submitted_at,
        status=req.status,
        lastInformationRequestDate=req.last_information_request_date,
        reminderHistory=list(req.reminder_history or []),
        history=list(req.history or []),
        internalReviewNotes=req.internal_review_notes,
    )


def _to_platform_settings_payload(row: PlatformSetting) -> PlatformSettingsPayload:
    notifs = row.notifications or default_platform_notifications()
    return PlatformSettingsPayload(
        platformName=row.platform_name or "SiteSense",
        companyAdminInvitationValidityDays=int(row.company_admin_invitation_validity_days or 7),
        dateFormat=(
            row.date_format
            if row.date_format in ("DD-MM-YYYY", "DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD")
            else "DD-MM-YYYY"
        ),
        dashboardDensity=(
            row.dashboard_density
            if row.dashboard_density in ("Comfortable", "Compact")
            else "Comfortable"
        ),
        notifications=PlatformNotificationPreferencesSchema(
            platformActivity=bool(notifs.get("platformActivity", True)),
            companyRequests=bool(notifs.get("companyRequests", True)),
            superAdminActivity=bool(notifs.get("superAdminActivity", True)),
        ),
    )


class PlatformService:
    """Backend service backing Super Admin governance & Admin visibility sync."""

    @classmethod
    def ensure_schema_and_seed(
        cls,
        target_engine: Engine,
        *,
        db_session: Optional[Session] = None,
    ) -> None:
        """Idempotently ensure platform tables, extended columns, and baseline seed rows."""
        bind_key = str(getattr(target_engine, "url", id(target_engine)))
        with _INIT_LOCK:
            if bind_key in _INITIALIZED_BINDS:
                return

            insp = sa_inspect(target_engine)
            existing_tables = set(insp.get_table_names())
            is_pg = "postgres" in target_engine.dialect.name.lower()

            with target_engine.begin() as conn:
                if "companies" in existing_tables:
                    company_cols = {c["name"] for c in insp.get_columns("companies")}
                    for col_name, col_type in (
                        ("contact_person", "VARCHAR(255)"),
                        ("contact_email", "VARCHAR(255)"),
                        ("country", "VARCHAR(100)"),
                        ("state", "VARCHAR(100)"),
                        ("city", "VARCHAR(100)"),
                        ("pincode", "VARCHAR(20)"),
                        ("user_id", "UUID" if is_pg else "CHAR(36)"),
                    ):
                        if col_name not in company_cols:
                            stmt = (
                                f"ALTER TABLE companies ADD COLUMN IF NOT EXISTS {col_name} {col_type}"
                                if is_pg
                                else f"ALTER TABLE companies ADD COLUMN {col_name} {col_type}"
                            )
                            conn.execute(text(stmt))

                if "account_setup_tokens" in existing_tables:
                    tok_cols = {c["name"] for c in insp.get_columns("account_setup_tokens")}
                    extra_tok_cols = (
                        ("company_id", "UUID" if is_pg else "CHAR(36)"),
                        ("company_name", "VARCHAR(255)"),
                        ("invitee_name", "VARCHAR(255)"),
                        ("delivery_status", "VARCHAR(50)"),
                        ("resend_count", "INTEGER NOT NULL DEFAULT 0"),
                        (
                            "last_resent_at",
                            "TIMESTAMPTZ" if is_pg else "DATETIME",
                        ),
                    )
                    for col_name, col_def in extra_tok_cols:
                        if col_name not in tok_cols:
                            stmt = (
                                f"ALTER TABLE account_setup_tokens ADD COLUMN IF NOT EXISTS {col_name} {col_def}"
                                if is_pg
                                else f"ALTER TABLE account_setup_tokens ADD COLUMN {col_name} {col_def}"
                            )
                            conn.execute(text(stmt))

            PlatformSetting.__table__.create(bind=target_engine, checkfirst=True)
            PlatformCompanyRequest.__table__.create(bind=target_engine, checkfirst=True)

            own_session = db_session is None
            sess = db_session or Session(bind=target_engine)
            try:
                cls._seed_defaults(sess)
                sess.commit()
            finally:
                if own_session:
                    sess.close()

            _INITIALIZED_BINDS.add(bind_key)

    @staticmethod
    def _seed_defaults(db: Session) -> None:
        setting_row = db.query(PlatformSetting).filter(PlatformSetting.key == "default").first()
        if setting_row is None:
            db.add(
                PlatformSetting(
                    key="default",
                    platform_name="SiteSense",
                    company_admin_invitation_validity_days=7,
                    date_format="DD-MM-YYYY",
                    dashboard_density="Comfortable",
                    notifications=default_platform_notifications(),
                    organization_name="SiteSense Operations",
                    default_review_threshold=70,
                    require_dual_approval_high_risk=True,
                    email_alerts_for_critical_hazards=True,
                    audit_retention_days=365,
                )
            )
            db.flush()

        existing_super_admin = db.query(User).filter(User.role == "super_admin").first()
        if existing_super_admin is None:
            owner = db.query(User).filter(User.email == SEED_SUPER_ADMIN_EMAIL).first()
            if owner is None:
                db.add(
                    User(
                        name=SEED_SUPER_ADMIN_NAME,
                        email=SEED_SUPER_ADMIN_EMAIL,
                        role="super_admin",
                        supervision=None,
                        password_hash=hash_password(SEED_SUPER_ADMIN_PASSWORD),
                    )
                )
            else:
                owner.role = "super_admin"
                owner.supervision = None
                if not owner.password_hash:
                    owner.password_hash = hash_password(SEED_SUPER_ADMIN_PASSWORD)
            db.flush()

        # Super-admin accounts sit at the top of platform governance and have NULL supervision
        db.query(User).filter(
            User.role == "super_admin",
            User.supervision.isnot(None),
        ).update({User.supervision: None}, synchronize_session=False)
        db.flush()

        if db.query(PlatformCompanyRequest).count() == 0:
            for item in INITIAL_COMPANY_REQUESTS:
                db.add(PlatformCompanyRequest(**item))
            db.flush()

    @classmethod
    def _ensure_ready(cls, db: Session) -> PlatformSetting:
        bind = db.get_bind()
        if isinstance(bind, Engine):
            cls.ensure_schema_and_seed(bind)
        else:
            cls.ensure_schema_and_seed(bind.engine)
        row = db.query(PlatformSetting).filter(PlatformSetting.key == "default").first()
        if row is None:
            cls._seed_defaults(db)
            db.commit()
            row = db.query(PlatformSetting).filter(PlatformSetting.key == "default").first()
        assert row is not None
        return row

    @staticmethod
    def _record_audit(
        db: Session,
        *,
        category: str,
        action: str,
        actor: User,
        target_type: str,
        target_id: str,
        target_name: str,
        entity_type: str,
        entity_uuid: Optional[uuid.UUID] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        merged_details: Dict[str, Any] = {
            "category": category,
            "actorId": str(actor.id),
            "actorName": actor.name,
            "actorEmail": actor.email,
            "targetType": target_type,
            "targetId": target_id,
            "targetName": target_name,
        }
        if details:
            merged_details.update(details)

        AuditService.record_event(
            db,
            action=action,
            entity_type=entity_type,
            entity_id=entity_uuid,
            user_id=actor.id,
            details=merged_details,
            commit=False,
        )

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    @classmethod
    def login(cls, db: Session, email: str, password: str) -> PlatformLoginResponse:
        setting_row = cls._ensure_ready(db)
        normalized = (email or "").strip().lower()
        user = db.query(User).filter(User.email == normalized, User.role == "super_admin").first()
        if (
            not user
            or not user.password_hash
            or not verify_password(password, user.password_hash)
        ):
            raise UnauthorizedError(message="Invalid platform admin email or password.")

        token_pair = AuthService.create_token_pair(db, user)
        cls._record_audit(
            db,
            category="authentication",
            action="platform_login",
            actor=user,
            target_type="Platform Workspace",
            target_id=str(user.id),
            target_name=setting_row.platform_name or "SiteSense",
            entity_type="authentication",
            entity_uuid=user.id,
        )
        db.commit()
        return PlatformLoginResponse(
            token=token_pair.token,
            access_token=token_pair.access_token,
            refresh_token=token_pair.refresh_token,
            admin=_to_admin_summary(user, db=db),
        )

    @classmethod
    def logout(cls, db: Session, actor: User, refresh_token: Optional[str] = None) -> None:
        setting_row = cls._ensure_ready(db)
        if refresh_token:
            try:
                AuthService.revoke_refresh_token(db, refresh_token)
            except Exception:
                pass
        cls._record_audit(
            db,
            category="authentication",
            action="platform_logout",
            actor=actor,
            target_type="Platform Workspace",
            target_id=str(actor.id),
            target_name=setting_row.platform_name or "SiteSense",
            entity_type="authentication",
            entity_uuid=actor.id,
        )
        db.commit()

    # ------------------------------------------------------------------
    # Companies
    # ------------------------------------------------------------------
    @classmethod
    def _site_counts_by_company(cls, db: Session) -> Dict[uuid.UUID, Tuple[int, int]]:
        rows = db.query(Site.company_id, Site.active).all()
        counts: Dict[uuid.UUID, Tuple[int, int]] = {}
        for comp_id, is_act in rows:
            if comp_id is None:
                continue
            tot, act = counts.get(comp_id, (0, 0))
            counts[comp_id] = (tot + 1, act + (1 if is_act else 0))
        return counts

    @classmethod
    def list_company_admin_candidates(cls, db: Session) -> List[PlatformAdminCandidate]:
        cls._ensure_ready(db)
        admins = (
            db.query(User)
            .options(joinedload(User.company))
            .filter(func.lower(User.role) == "admin")
            .order_by(User.serial_no.asc().nulls_last(), User.created_at.asc())
            .all()
        )
        return [_to_admin_candidate(u) for u in admins]

    @classmethod
    def list_companies(cls, db: Session) -> List[PlatformCompanyResponse]:
        cls._ensure_ready(db)
        companies = (
            db.query(Company)
            .order_by(Company.serial_no.asc().nulls_last(), Company.created_at.desc(), Company.name.asc())
            .all()
        )
        site_counts = cls._site_counts_by_company(db)
        return [
            _to_company_response(c, site_counts.get(c.id, (0, 0))[0])
            for c in companies
        ]

    @classmethod
    def list_admin_companies(
        cls, db: Session, current_user: Optional[User] = None
    ) -> List[AdminCompanyResponse]:
        cls._ensure_ready(db)
        query = db.query(Company)
        if current_user is not None and (current_user.role or "").strip().lower() != "super_admin":
            company_id = getattr(current_user, "company_id", None)
            if company_id is not None:
                query = query.filter(Company.id == company_id)
            elif getattr(current_user, "company_name", None):
                query = query.filter(
                    func.lower(Company.name) == current_user.company_name.strip().lower()
                )
            else:
                query = query.filter(Company.user_id == current_user.id)
        companies = query.order_by(
            Company.serial_no.asc().nulls_last(), Company.name.asc()
        ).all()
        site_counts = cls._site_counts_by_company(db)
        result: List[AdminCompanyResponse] = []
        for c in companies:
            tot, act = site_counts.get(c.id, (0, 0))
            person, email = _default_company_contact(c)
            result.append(
                AdminCompanyResponse(
                    id=c.id,
                    company_id=c.id,
                    serial_no=c.serial_no,
                    name=c.name,
                    code=c.code,
                    industry=c.industry or "warehouse",
                    contact_person=person,
                    contact_email=email,
                    country=c.country,
                    state=c.state,
                    city=c.city,
                    pincode=c.pincode,
                    user_id=getattr(c, "user_id", None),
                    site_count=tot,
                    active_site_count=act,
                    created_at=c.created_at,
                    updated_at=c.updated_at,
                )
            )
        return result

    @classmethod
    def _resolve_assigned_admin(
        cls,
        db: Session,
        *,
        user_id: Optional[uuid.UUID],
        contact_email: Optional[str],
    ) -> Optional[User]:
        if user_id is not None:
            admin_user = db.query(User).filter(User.id == user_id).first()
            if admin_user is None:
                raise NotFoundError(message="Assigned company administrator not found in users.")
            if (admin_user.role or "").strip().lower() != "admin":
                raise BadRequestError(
                    message="Assigned user must have the 'admin' role to manage a company."
                )
            return admin_user
        if contact_email:
            return (
                db.query(User)
                .filter(
                    func.lower(User.email) == contact_email.strip().lower(),
                    func.lower(User.role) == "admin",
                )
                .first()
            )
        return None

    @classmethod
    def create_company(
        cls, db: Session, payload: PlatformCompanyCreate, actor: User
    ) -> PlatformCompanyResponse:
        cls._ensure_ready(db)
        name = payload.name.strip()
        code = payload.code.strip().upper()
        assigned_admin = cls._resolve_assigned_admin(
            db,
            user_id=payload.userId,
            contact_email=str(payload.contactEmail) if payload.contactEmail else None,
        )

        if assigned_admin is not None:
            contact_person = assigned_admin.name
            contact_email = assigned_admin.email.strip().lower()
            country = assigned_admin.country or ((payload.country or "").strip() or None)
            state = assigned_admin.state or ((payload.state or "").strip() or None)
            city = assigned_admin.city or ((payload.city or "").strip() or None)
            pincode = assigned_admin.pincode or ((payload.pincode or "").strip() or None)
        else:
            contact_person = (payload.contactPerson or "").strip()
            contact_email = str(payload.contactEmail).strip().lower()
            country = (payload.country or "").strip() or None
            state = (payload.state or "").strip() or None
            city = (payload.city or "").strip() or None
            pincode = (payload.pincode or "").strip() or None

        if db.query(Company).filter(func.lower(Company.code) == code.lower()).first():
            raise ConflictError(message="A company with this code already exists.")
        if db.query(Company).filter(func.lower(Company.name) == name.lower()).first():
            raise ConflictError(message="A company with this name already exists.")
        if (
            db.query(Company)
            .filter(func.lower(Company.contact_email) == contact_email)
            .first()
        ):
            raise ConflictError(message="A company with this contact email already exists.")

        if assigned_admin is None:
            existing_non_admin = (
                db.query(User)
                .filter(func.lower(User.email) == contact_email)
                .first()
            )
            if existing_non_admin is not None:
                raise ConflictError(
                    message="A user with this contact email already exists with a non-admin role."
                )

        company = Company(
            name=name,
            code=code,
            industry=(payload.industry or "warehouse").strip().lower(),
            contact_person=contact_person,
            contact_email=contact_email,
            country=country,
            state=state,
            city=city,
            pincode=pincode,
            user_id=assigned_admin.id if assigned_admin is not None else None,
        )
        db.add(company)
        db.flush()

        raw_password_to_send: Optional[str] = None
        if assigned_admin is None:
            raw_password_to_send = payload.password or _generate_temporary_password()
            assigned_admin = User(
                name=contact_person or f"{name} Admin",
                email=contact_email,
                role="admin",
                password_hash=hash_password(raw_password_to_send),
                supervision=actor.name,
                country=country,
                state=state,
                city=city,
                pincode=pincode,
                company_id=company.id,
                company_name=company.name,
            )
            db.add(assigned_admin)
            db.flush()
        elif payload.password:
            raw_password_to_send = payload.password
            assigned_admin.password_hash = hash_password(raw_password_to_send)
            if not assigned_admin.supervision:
                assigned_admin.supervision = actor.name
            db.flush()
        elif not assigned_admin.password_hash:
            raw_password_to_send = _generate_temporary_password()
            assigned_admin.password_hash = hash_password(raw_password_to_send)
            db.flush()

        sync_company_and_admin_user(db, company, assigned_admin)

        cls._record_audit(
            db,
            category="companies",
            action="company_created",
            actor=actor,
            target_type="Company",
            target_id=str(company.id),
            target_name=company.name,
            entity_type="company",
            entity_uuid=company.id,
            details={
                "code": company.code,
                "contactEmail": company.contact_email,
                "userId": str(company.user_id) if company.user_id else None,
                "credentialsProvisioned": raw_password_to_send is not None,
            },
        )
        db.commit()
        db.refresh(company)
        db.refresh(assigned_admin)

        delivery = _send_company_admin_credentials_email(
            company=company,
            admin_user=assigned_admin,
            raw_password=raw_password_to_send,
        )
        if delivery.success:
            logger.info(
                f"Company admin credentials email sent for company '{company.code}' to '{delivery.recipient}'."
            )
        else:
            logger.warning(
                f"Company admin credentials email failed for company '{company.code}' to '{delivery.recipient}': {delivery.error}"
            )
        return _to_company_response(company, 0, delivery=delivery)

    @classmethod
    def update_company(
        cls,
        db: Session,
        company_id: uuid.UUID,
        payload: PlatformCompanyUpdate,
        actor: User,
    ) -> PlatformCompanyResponse:
        cls._ensure_ready(db)
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise NotFoundError(message="Company not found.")

        fields_set = getattr(payload, "model_fields_set", set())
        changed_fields: List[str] = []
        if payload.name is not None:
            new_name = payload.name.strip()
            if (
                db.query(Company)
                .filter(Company.id != company_id, func.lower(Company.name) == new_name.lower())
                .first()
            ):
                raise ConflictError(message="A company with this name already exists.")
            if new_name != company.name:
                changed_fields.append("name")
                company.name = new_name
                db.query(User).filter(User.company_id == company_id).update(
                    {User.company_name: new_name},
                    synchronize_session=False,
                )

        if payload.code is not None:
            new_code = payload.code.strip().upper()
            if (
                db.query(Company)
                .filter(Company.id != company_id, func.lower(Company.code) == new_code.lower())
                .first()
            ):
                raise ConflictError(message="A company with this code already exists.")
            if new_code != company.code:
                changed_fields.append("code")
                company.code = new_code

        if payload.industry is not None:
            new_ind = payload.industry.strip().lower()
            if new_ind and new_ind != company.industry:
                changed_fields.append("industry")
                company.industry = new_ind

        explicit_user_change = "userId" in fields_set
        if explicit_user_change and payload.userId is None:
            if company.user_id is not None:
                changed_fields.append("userId")
                company.user_id = None

        if payload.userId is not None:
            assigned_admin = cls._resolve_assigned_admin(
                db, user_id=payload.userId, contact_email=None
            )
            if assigned_admin is not None:
                if (
                    db.query(Company)
                    .filter(
                        Company.id != company_id,
                        func.lower(Company.contact_email) == assigned_admin.email.strip().lower(),
                    )
                    .first()
                ):
                    raise ConflictError(message="A company with this contact email already exists.")
                if company.user_id != assigned_admin.id:
                    changed_fields.append("userId")
                for key, val in (
                    ("country", payload.country),
                    ("state", payload.state),
                    ("city", payload.city),
                    ("pincode", payload.pincode),
                ):
                    if val is not None and not getattr(assigned_admin, key, None):
                        setattr(company, key, val.strip() or None)
                sync_company_and_admin_user(db, company, assigned_admin)
        else:
            if payload.contactPerson is not None:
                new_cp = payload.contactPerson.strip()
                if new_cp != (company.contact_person or ""):
                    changed_fields.append("contactPerson")
                    company.contact_person = new_cp

            if payload.contactEmail is not None:
                new_ce = str(payload.contactEmail).strip().lower()
                if (
                    db.query(Company)
                    .filter(Company.id != company_id, func.lower(Company.contact_email) == new_ce)
                    .first()
                ):
                    raise ConflictError(message="A company with this contact email already exists.")
                if new_ce != (company.contact_email or ""):
                    changed_fields.append("contactEmail")
                    company.contact_email = new_ce
                    if not explicit_user_change:
                        matched = cls._resolve_assigned_admin(db, user_id=None, contact_email=new_ce)
                        if matched is not None:
                            sync_company_and_admin_user(db, company, matched)

            for field in ("country", "state", "city", "pincode"):
                val = getattr(payload, field, None)
                if val is not None:
                    cleaned = val.strip() or None
                    if cleaned != getattr(company, field, None):
                        changed_fields.append(field)
                        setattr(company, field, cleaned)

            if company.user_id is not None:
                linked_admin = db.query(User).filter(User.id == company.user_id).first()
                if linked_admin is not None:
                    linked_admin.company_id = company.id
                    linked_admin.company_name = company.name
                    if company.contact_person:
                        parts = company.contact_person.strip().split(None, 1)
                        linked_admin.first_name = parts[0] if parts else linked_admin.first_name
                        linked_admin.last_name = parts[1] if len(parts) > 1 else ""
                    for field in ("country", "state", "city", "pincode"):
                        cval = getattr(company, field, None)
                        if cval is not None:
                            setattr(linked_admin, field, cval)

        if payload.password:
            target_admin = None
            if company.user_id is not None:
                target_admin = (
                    db.query(User)
                    .filter(User.id == company.user_id, func.lower(User.role) != "super_admin")
                    .first()
                )
            if target_admin is None and company.contact_email:
                target_admin = (
                    db.query(User)
                    .filter(
                        func.lower(User.email) == company.contact_email.lower(),
                        func.lower(User.role) != "super_admin",
                    )
                    .first()
                )
            if target_admin is not None:
                target_admin.password_hash = hash_password(payload.password)
                changed_fields.append("password")

        cls._record_audit(
            db,
            category="companies",
            action="company_edited",
            actor=actor,
            target_type="Company",
            target_id=str(company.id),
            target_name=company.name,
            entity_type="company",
            entity_uuid=company.id,
            details={"changedFields": ", ".join(changed_fields) or "No fields changed"},
        )
        db.commit()
        db.refresh(company)
        site_count = cls._site_counts_by_company(db).get(company.id, (0, 0))[0]
        return _to_company_response(company, site_count)

    @classmethod
    def delete_company(
        cls, db: Session, company_id: uuid.UUID, actor: User
    ) -> Dict[str, Any]:
        cls._ensure_ready(db)
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise NotFoundError(message="Company not found.")

        company_name = (company.name or "").strip()
        company_code = company.code
        contact_email = (company.contact_email or "").strip().lower()

        initial_site_ids = {
            r[0] for r in db.query(Site.id).filter(Site.company_id == company.id).all()
        }

        user_filters = [User.company_id == company.id]
        if company.user_id is not None:
            user_filters.append(User.id == company.user_id)
        if company_name:
            user_filters.append(
                func.lower(func.coalesce(User.company_name, "")) == company_name.lower()
            )
        if initial_site_ids:
            member_user_ids = [
                r[0]
                for r in db.query(SiteMembership.user_id)
                .filter(SiteMembership.site_id.in_(initial_site_ids))
                .distinct()
                .all()
            ]
            if member_user_ids:
                user_filters.append(User.id.in_(member_user_ids))

        user_ids = [
            r[0]
            for r in db.query(User.id)
            .filter(or_(*user_filters), func.lower(User.role) != "super_admin")
            .all()
        ]
        if user_ids:
            supervisor_names = [
                f"{(fn or '').strip()} {(ln or '').strip()}".strip().lower()
                for fn, ln in db.query(User.first_name, User.last_name)
                .filter(User.id.in_(user_ids))
                .all()
            ]
            supervisor_names = [n for n in supervisor_names if n]
            if supervisor_names:
                sub_user_ids = [
                    r[0]
                    for r in db.query(User.id)
                    .filter(
                        func.lower(func.coalesce(User.supervision, "")).in_(supervisor_names),
                        func.lower(User.role) != "super_admin",
                    )
                    .all()
                ]
                user_ids = list(set(user_ids) | set(sub_user_ids))

        site_id_set = set(initial_site_ids)
        if user_ids:
            site_id_set.update(
                r[0] for r in db.query(Site.id).filter(Site.user_id.in_(user_ids)).all()
            )
            site_id_set.update(
                r[0]
                for r in db.query(SiteMembership.site_id)
                .filter(SiteMembership.user_id.in_(user_ids))
                .distinct()
                .all()
            )
        site_ids = list(site_id_set)

        insp_filters = []
        if site_ids:
            insp_filters.append(Inspection.site_id.in_(site_ids))
        if user_ids:
            insp_filters.append(Inspection.user_id.in_(user_ids))
        inspection_ids = (
            [r[0] for r in db.query(Inspection.id).filter(or_(*insp_filters)).all()]
            if insp_filters
            else []
        )

        media_filters = []
        if site_ids:
            media_filters.append(Media.site_id.in_(site_ids))
        if inspection_ids:
            media_filters.append(Media.inspection_id.in_(inspection_ids))
        if user_ids:
            media_filters.append(Media.uploaded_by.in_(user_ids))
        media_ids = (
            [r[0] for r in db.query(Media.id).filter(or_(*media_filters)).all()]
            if media_filters
            else []
        )

        policy_ids = (
            [r[0] for r in db.query(Policy.id).filter(Policy.site_id.in_(site_ids)).all()]
            if site_ids
            else []
        )
        rule_ids = (
            [r[0] for r in db.query(Rule.id).filter(Rule.policy_id.in_(policy_ids)).all()]
            if policy_ids
            else []
        )

        finding_filters = []
        if site_ids:
            finding_filters.append(Finding.site_id.in_(site_ids))
        if inspection_ids:
            finding_filters.append(Finding.inspection_id.in_(inspection_ids))
        if media_ids:
            finding_filters.append(Finding.media_id.in_(media_ids))
        if rule_ids:
            finding_filters.append(Finding.rule_id.in_(rule_ids))
        finding_ids = (
            [r[0] for r in db.query(Finding.id).filter(or_(*finding_filters)).all()]
            if finding_filters
            else []
        )

        chat_filters = []
        if site_ids:
            chat_filters.append(ChatSession.site_id.in_(site_ids))
        if user_ids:
            chat_filters.append(ChatSession.user_id.in_(user_ids))
        chat_session_ids = (
            [r[0] for r in db.query(ChatSession.id).filter(or_(*chat_filters)).all()]
            if chat_filters
            else []
        )

        run_filters = []
        if user_ids:
            run_filters.append(AgentRun.user_id.in_(user_ids))
        if chat_session_ids:
            run_filters.append(AgentRun.session_id.in_(chat_session_ids))
        agent_run_ids = (
            [r[0] for r in db.query(AgentRun.id).filter(or_(*run_filters)).all()]
            if run_filters
            else []
        )

        ocr_filters = []
        if site_ids:
            ocr_filters.append(SiteTextReport.site_id.in_([str(s) for s in site_ids]))
        if inspection_ids:
            ocr_filters.append(SiteTextReport.inspection_id.in_([str(i) for i in inspection_ids]))
        if ocr_filters:
            ocr_report_ids = [
                r[0] for r in db.query(SiteTextReport.report_id).filter(or_(*ocr_filters)).all()
            ]
            if ocr_report_ids:
                db.query(SiteTextReviewQueue).filter(
                    SiteTextReviewQueue.report_id.in_(ocr_report_ids)
                ).delete(synchronize_session=False)
                db.query(SiteTextComplianceCheck).filter(
                    SiteTextComplianceCheck.report_id.in_(ocr_report_ids)
                ).delete(synchronize_session=False)
                db.query(SiteTextGenAIContext).filter(
                    SiteTextGenAIContext.report_id.in_(ocr_report_ids)
                ).delete(synchronize_session=False)
                db.query(SiteTextEntity).filter(
                    SiteTextEntity.report_id.in_(ocr_report_ids)
                ).delete(synchronize_session=False)
                db.query(SiteTextReport).filter(
                    SiteTextReport.report_id.in_(ocr_report_ids)
                ).delete(synchronize_session=False)

        ticket_filters = []
        if site_ids:
            ticket_filters.append(Ticket.site_id.in_(site_ids))
        if inspection_ids:
            ticket_filters.append(Ticket.inspection_id.in_(inspection_ids))
        if finding_ids:
            ticket_filters.append(Ticket.finding_id.in_(finding_ids))
        if user_ids:
            ticket_filters.extend([
                Ticket.created_by.in_(user_ids),
                Ticket.assigned_to.in_(user_ids),
                Ticket.approved_by.in_(user_ids),
            ])
        if ticket_filters:
            db.query(Ticket).filter(or_(*ticket_filters)).delete(synchronize_session=False)

        review_filters = []
        if site_ids:
            review_filters.append(Review.site_id.in_(site_ids))
        if inspection_ids:
            review_filters.append(Review.inspection_id.in_(inspection_ids))
        if user_ids:
            review_filters.append(Review.reviewer_id.in_(user_ids))
        if review_filters:
            db.query(Review).filter(or_(*review_filters)).delete(synchronize_session=False)

        if agent_run_ids:
            db.query(AgentToolCall).filter(
                AgentToolCall.agent_run_id.in_(agent_run_ids)
            ).delete(synchronize_session=False)
            db.query(AgentRun).filter(AgentRun.id.in_(agent_run_ids)).delete(
                synchronize_session=False
            )

        msg_filters = []
        if chat_session_ids:
            msg_filters.append(ChatMessage.session_id.in_(chat_session_ids))
        if site_ids:
            msg_filters.append(ChatMessage.site_id.in_(site_ids))
        if user_ids:
            msg_filters.append(ChatMessage.user_id.in_(user_ids))
        if media_ids:
            msg_filters.append(ChatMessage.attached_media_id.in_(media_ids))
        if msg_filters:
            db.query(ChatMessage).filter(or_(*msg_filters)).delete(synchronize_session=False)
        if chat_session_ids:
            db.query(ChatSession).filter(ChatSession.id.in_(chat_session_ids)).delete(
                synchronize_session=False
            )

        if finding_ids:
            db.query(Finding).filter(Finding.id.in_(finding_ids)).delete(synchronize_session=False)

        for cv_model in (ObstacleClassification, Detection, TrackingResult):
            f = ([cv_model.media_id.in_(media_ids)] if media_ids else []) + (
                [cv_model.site_id.in_(site_ids)] if site_ids else []
            )
            if cv_model is ObstacleClassification and inspection_ids:
                f.append(ObstacleClassification.inspection_id.in_(inspection_ids))
            if f:
                db.query(cv_model).filter(or_(*f)).delete(synchronize_session=False)

        ext_filters = []
        if media_ids:
            ext_filters.append(Extraction.media_id.in_(media_ids))
        if user_ids:
            ext_filters.append(Extraction.reviewed_by.in_(user_ids))
        if ext_filters:
            db.query(Extraction).filter(or_(*ext_filters)).delete(synchronize_session=False)

        if site_ids:
            db.query(ZoneConfig).filter(ZoneConfig.site_id.in_(site_ids)).delete(
                synchronize_session=False
            )
        if rule_ids:
            db.query(Rule).filter(Rule.id.in_(rule_ids)).delete(synchronize_session=False)
        if policy_ids:
            db.query(PolicyChunk).filter(PolicyChunk.policy_id.in_(policy_ids)).delete(
                synchronize_session=False
            )
            db.query(Policy).filter(Policy.id.in_(policy_ids)).delete(synchronize_session=False)

        if inspection_ids:
            db.query(Job).filter(Job.inspection_id.in_(inspection_ids)).delete(
                synchronize_session=False
            )
        if media_ids:
            db.query(Media).filter(Media.id.in_(media_ids)).delete(synchronize_session=False)
        if inspection_ids:
            db.query(Inspection).filter(Inspection.id.in_(inspection_ids)).delete(
                synchronize_session=False
            )

        report_filters = []
        if site_ids:
            report_filters.append(Report.site_id.in_(site_ids))
        if inspection_ids:
            report_filters.append(Report.inspection_id.in_(inspection_ids))
        if user_ids:
            report_filters.append(Report.generated_by.in_(user_ids))
        if report_filters:
            db.query(Report).filter(or_(*report_filters)).delete(synchronize_session=False)

        if user_ids:
            db.query(Notification).filter(Notification.user_id.in_(user_ids)).delete(
                synchronize_session=False
            )
            db.query(AccountSetupToken).filter(AccountSetupToken.user_id.in_(user_ids)).delete(
                synchronize_session=False
            )
            db.query(RefreshToken).filter(RefreshToken.user_id.in_(user_ids)).delete(
                synchronize_session=False
            )

        audit_filters = [and_(AuditLog.entity_type == "company", AuditLog.entity_id == company.id)]
        if user_ids:
            audit_filters.append(AuditLog.user_id.in_(user_ids))
        if site_ids:
            audit_filters.append(AuditLog.entity_id.in_(site_ids))
        db.query(AuditLog).filter(or_(*audit_filters)).delete(synchronize_session=False)

        mem_filters = []
        if site_ids:
            mem_filters.append(SiteMembership.site_id.in_(site_ids))
        if user_ids:
            mem_filters.append(SiteMembership.user_id.in_(user_ids))
        if mem_filters:
            db.query(SiteMembership).filter(or_(*mem_filters)).delete(synchronize_session=False)

        req_filters = []
        if company_name:
            req_filters.append(
                func.lower(PlatformCompanyRequest.company_name) == company_name.lower()
            )
        if contact_email:
            req_filters.append(
                func.lower(PlatformCompanyRequest.contact_email) == contact_email
            )
        if req_filters:
            db.query(PlatformCompanyRequest).filter(or_(*req_filters)).delete(
                synchronize_session=False
            )

        if site_ids:
            db.query(Site).filter(Site.id.in_(site_ids)).delete(synchronize_session=False)
        if user_ids:
            db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)

        db.delete(company)

        cls._record_audit(
            db,
            category="companies",
            action="company_deleted",
            actor=actor,
            target_type="Company",
            target_id=str(company_id),
            target_name=company_name,
            entity_type="company",
            entity_uuid=company_id,
            details={
                "code": company_code,
                "sitesDeleted": len(site_ids),
                "usersDeleted": len(user_ids),
            },
        )
        db.commit()
        return {
            "deleted": True,
            "id": str(company_id),
            "sitesDeleted": len(site_ids),
            "usersDeleted": len(user_ids),
        }

    # ------------------------------------------------------------------
    # Invitations (persisted via AccountSetupToken)
    # ------------------------------------------------------------------
    @classmethod
    def list_invitations(cls, db: Session) -> List[PlatformInvitationItemResponse]:
        cls._ensure_ready(db)
        tokens = (
            db.query(AccountSetupToken)
            .order_by(AccountSetupToken.created_at.desc())
            .all()
        )
        users_by_id = {u.id: u for u in db.query(User).all()}
        now = _utcnow()
        items: List[PlatformInvitationItemResponse] = []
        for tok in tokens:
            usr = users_by_id.get(tok.user_id)
            exp = tok.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if tok.used_at is not None:
                inv_status = "Accepted"
            elif exp < now:
                inv_status = "Expired"
            elif tok.delivery_status == "delivery_failed":
                inv_status = "DeliveryFailed"
            elif (tok.resend_count or 0) > 0:
                inv_status = "Resent"
            else:
                inv_status = "Sent"

            items.append(
                PlatformInvitationItemResponse(
                    id=str(tok.id),
                    companyId=str(tok.company_id) if tok.company_id else "",
                    companyName=tok.company_name or "Company Workspace",
                    inviteeName=tok.invitee_name or (usr.name if usr else "Invited Admin"),
                    inviteeEmail=usr.email if usr else "",
                    createdAt=_iso_dt(tok.created_at),
                    expiresAt=_iso_dt(exp),
                    lastResentAt=_iso_dt(tok.last_resent_at) if tok.last_resent_at else None,
                    resendCount=int(tok.resend_count or 0),
                    status=inv_status,  # type: ignore[arg-type]
                )
            )
        return items

    # ------------------------------------------------------------------
    # Company Requests
    # ------------------------------------------------------------------
    @classmethod
    def list_requests(cls, db: Session) -> List[PlatformCompanyRequestResponse]:
        cls._ensure_ready(db)
        rows = (
            db.query(PlatformCompanyRequest)
            .order_by(PlatformCompanyRequest.submitted_at.desc(), PlatformCompanyRequest.id.asc())
            .all()
        )
        return [_to_request_response(r) for r in rows]

    @classmethod
    def transition_request(
        cls,
        db: Session,
        request_id: str,
        payload: PlatformRequestTransitionInput,
        actor: User,
    ) -> PlatformCompanyRequestResponse:
        cls._ensure_ready(db)
        req = (
            db.query(PlatformCompanyRequest)
            .filter(PlatformCompanyRequest.id == request_id)
            .first()
        )
        if not req:
            raise NotFoundError(message="Company request not found.")

        prev_status = req.status
        today = _date_only(_utcnow())
        history = list(req.history or [])
        entry_id = f"{req.id}-{payload.status}-{today}-{uuid.uuid4().hex[:6]}"

        if payload.status == "more_information_required":
            msg = (payload.message or "").strip()
            if not msg:
                raise BadRequestError(message="An information request message is required.")
            req.last_information_request_date = today
            req.reminder_history = []
            history.append(
                {
                    "id": entry_id,
                    "date": today,
                    "type": "information_requested",
                    "fromStatus": prev_status,
                    "toStatus": payload.status,
                    "message": msg,
                }
            )
            audit_action = "request_more_information"
        else:
            if payload.status == "rejected" and not (payload.message or "").strip():
                raise BadRequestError(message="A rejection reason is required.")
            entry: Dict[str, Any] = {
                "id": entry_id,
                "date": today,
                "type": "rejection" if payload.status == "rejected" else "status_change",
                "fromStatus": prev_status,
                "toStatus": payload.status,
            }
            if payload.message and payload.message.strip():
                entry["message"] = payload.message.strip()
            history.append(entry)
            action_map = {
                "under_review": "request_marked_under_review",
                "approved": "request_approved",
                "rejected": "request_rejected",
                "closed": "request_closed",
            }
            audit_action = action_map.get(
                payload.status, f"request_status_changed_{payload.status}"
            )

        req.status = payload.status
        req.history = history
        if payload.internalReviewNotes is not None:
            req.internal_review_notes = payload.internalReviewNotes.strip() or None

        details: Dict[str, Any] = {"fromStatus": prev_status, "toStatus": payload.status}
        if payload.message and payload.message.strip():
            details["message"] = payload.message.strip()

        cls._record_audit(
            db,
            category="company_requests",
            action=audit_action,
            actor=actor,
            target_type="Company Request",
            target_id=req.id,
            target_name=req.company_name,
            entity_type="company_request",
            details=details,
        )
        db.commit()
        db.refresh(req)
        return _to_request_response(req)

    @classmethod
    def record_request_reminder(
        cls, db: Session, request_id: str, milestone_days: int, actor: User
    ) -> PlatformCompanyRequestResponse:
        cls._ensure_ready(db)
        req = (
            db.query(PlatformCompanyRequest)
            .filter(PlatformCompanyRequest.id == request_id)
            .first()
        )
        if not req:
            raise NotFoundError(message="Company request not found.")
        if req.status != "more_information_required":
            raise BadRequestError(
                message="Reminders can only be recorded while awaiting additional information."
            )

        reminders = list(req.reminder_history or [])
        if any(int(r.get("milestoneDays", 0)) == milestone_days for r in reminders):
            return _to_request_response(req)

        today = _date_only(_utcnow())
        reminders.append({"milestoneDays": milestone_days, "recordedAt": today})
        history = list(req.history or [])
        history.append(
            {
                "id": f"{req.id}-reminder-{milestone_days}-{uuid.uuid4().hex[:6]}",
                "date": today,
                "type": "reminder_recorded",
                "reminderDays": milestone_days,
                "message": f"Follow-up {milestone_days}-day reminder recorded.",
            }
        )
        req.reminder_history = reminders
        req.history = history

        cls._record_audit(
            db,
            category="company_requests",
            action="simulated_reminder_recorded",
            actor=actor,
            target_type="Company Request",
            target_id=req.id,
            target_name=req.company_name,
            entity_type="company_request",
            details={"milestoneDays": milestone_days},
        )
        db.commit()
        db.refresh(req)
        return _to_request_response(req)

    # ------------------------------------------------------------------
    # Super Admin Accounts
    # ------------------------------------------------------------------
    @classmethod
    def list_super_admins(cls, db: Session) -> List[PlatformAdminSummary]:
        cls._ensure_ready(db)
        admins = (
            db.query(User)
            .filter(User.role == "super_admin")
            .order_by(User.created_at.asc())
            .all()
        )
        owner_id = _resolve_owner_user_id(db)
        return [_to_admin_summary(u, owner_id=owner_id) for u in admins]

    @classmethod
    def create_super_admin(
        cls, db: Session, payload: PlatformSuperAdminCreate, actor: User
    ) -> PlatformAdminSummary:
        cls._ensure_ready(db)
        normalized_email = str(payload.email).strip().lower()
        if db.query(User).filter(func.lower(User.email) == normalized_email).first():
            raise ConflictError(message="A user or administrator with this email already exists.")

        new_admin = User(
            name=payload.name.strip(),
            email=normalized_email,
            role="super_admin",
            supervision=None,
            password_hash=hash_password(payload.password),
        )
        db.add(new_admin)
        db.flush()
        cls._record_audit(
            db,
            category="super_admins",
            action="administrator_added",
            actor=actor,
            target_type="Platform Administrator",
            target_id=str(new_admin.id),
            target_name=new_admin.name,
            entity_type="super_admin",
            entity_uuid=new_admin.id,
            details={"email": new_admin.email, "role": "super_admin"},
        )
        db.commit()
        db.refresh(new_admin)

        from app.services.email_service import send_user_credentials_email

        settings = get_settings()
        super_admin_url = (
            getattr(settings, "SUPER_ADMIN_FRONTEND_URL", None)
            or "http://localhost:5174/super-admin"
        )
        delivery = send_user_credentials_email(
            to_email=new_admin.email,
            user_name=new_admin.name,
            role="super_admin",
            raw_password=payload.password,
            user_id=str(new_admin.id),
            created_by_name=actor.name,
            login_url=super_admin_url,
        )
        if delivery.success:
            logger.info(f"Super Admin credentials email sent to '{delivery.recipient}'.")
        else:
            logger.warning(f"Super Admin credentials email not delivered to '{delivery.recipient}': {delivery.error}")

        return _to_admin_summary(new_admin, db=db)

    @classmethod
    def update_super_admin(
        cls,
        db: Session,
        admin_id: uuid.UUID,
        payload: PlatformSuperAdminUpdate,
        actor: User,
    ) -> PlatformAdminSummary:
        cls._ensure_ready(db)
        target = (
            db.query(User)
            .filter(User.id == admin_id, User.role == "super_admin")
            .first()
        )
        if not target:
            raise NotFoundError(message="Platform administrator not found.")

        changed: List[str] = []
        if payload.name is not None and payload.name.strip() != target.name:
            changed.append("name")
            target.name = payload.name.strip()
        if payload.email is not None:
            new_email = str(payload.email).strip().lower()
            if (
                db.query(User)
                .filter(User.id != admin_id, func.lower(User.email) == new_email)
                .first()
            ):
                raise ConflictError(message="A platform administrator with this email already exists.")
            if new_email != target.email:
                changed.append("email")
                target.email = new_email
        if payload.password:
            changed.append("password")
            target.password_hash = hash_password(payload.password)
        target.supervision = None

        cls._record_audit(
            db,
            category="super_admins",
            action="administrator_edited",
            actor=actor,
            target_type="Platform Administrator",
            target_id=str(target.id),
            target_name=target.name,
            entity_type="super_admin",
            entity_uuid=target.id,
            details={"changedFields": ", ".join(changed) or "No fields changed"},
        )
        db.commit()
        db.refresh(target)
        return _to_admin_summary(target, db=db)

    @classmethod
    def set_super_admin_status(
        cls, db: Session, admin_id: uuid.UUID, is_active: bool, actor: User
    ) -> PlatformAdminSummary:
        cls._ensure_ready(db)
        target = (
            db.query(User)
            .filter(User.id == admin_id, User.role == "super_admin")
            .first()
        )
        if not target:
            raise NotFoundError(message="Platform administrator not found.")

        if not is_active:
            if _is_owner_user(target, db=db):
                raise ForbiddenError(message="The platform owner cannot be deactivated.")
            active_others = (
                db.query(User)
                .filter(User.role == "super_admin", User.password_hash.isnot(None), User.id != admin_id)
                .count()
            )
            if active_others == 0:
                raise BadRequestError(
                    message="The last active platform administrator cannot be deactivated."
                )
            target.password_hash = None
            db.query(RefreshToken).filter(
                RefreshToken.user_id == target.id,
                RefreshToken.revoked.is_(False),
            ).update({"revoked": True})
        elif not target.password_hash:
            raise BadRequestError(
                message="Assign a replacement password in Edit Administrator before reactivating this account."
            )

        cls._record_audit(
            db,
            category="super_admins",
            action="administrator_reactivated" if is_active else "administrator_deactivated",
            actor=actor,
            target_type="Platform Administrator",
            target_id=str(target.id),
            target_name=target.name,
            entity_type="super_admin",
            entity_uuid=target.id,
            details={"status": "Active" if is_active else "Inactive"},
        )
        db.commit()
        db.refresh(target)
        return _to_admin_summary(target, db=db)

    @classmethod
    def delete_super_admin(
        cls, db: Session, admin_id: uuid.UUID, actor: User
    ) -> Dict[str, Any]:
        cls._ensure_ready(db)
        target = db.query(User).filter(User.id == admin_id, User.role == "super_admin").first()
        if not target:
            raise NotFoundError(message="Platform administrator not found.")

        owner_id = _resolve_owner_user_id(db)
        if owner_id is not None and target.id == owner_id:
            raise ForbiddenError(message="The platform owner cannot be deleted.")
        if target.id == actor.id:
            raise ForbiddenError(message="You cannot delete your own active Super Admin account.")

        if target.is_valid:
            active_count = (
                db.query(User)
                .filter(User.role == "super_admin", User.is_valid.is_(True))
                .count()
            )
            if active_count <= 1:
                raise ForbiddenError(
                    message="At least one active platform administrator is required."
                )

        target_name = target.name
        target_email = target.email
        db.query(RefreshToken).filter(RefreshToken.user_id == target.id).delete(
            synchronize_session=False
        )
        db.query(AccountSetupToken).filter(AccountSetupToken.user_id == target.id).delete(
            synchronize_session=False
        )
        db.query(AuditLog).filter(AuditLog.user_id == target.id).update(
            {AuditLog.user_id: None}, synchronize_session=False
        )
        cls._record_audit(
            db,
            category="super_admins",
            action="administrator_deleted",
            actor=actor,
            target_type="Platform Administrator",
            target_id=str(target.id),
            target_name=target_name,
            entity_type="super_admin",
            entity_uuid=target.id,
            details={"email": target_email},
        )
        db.delete(target)
        db.commit()
        return {"deleted": True, "id": str(admin_id)}

    # ------------------------------------------------------------------
    # Platform Settings & Admin Organization Settings Sync
    # ------------------------------------------------------------------
    @classmethod
    def get_public_config(cls, db: Session) -> PlatformPublicConfigResponse:
        row = cls._ensure_ready(db)
        payload = _to_platform_settings_payload(row)
        return PlatformPublicConfigResponse(
            platformName=payload.platformName,
            dateFormat=payload.dateFormat,
            dashboardDensity=payload.dashboardDensity,
        )

    @classmethod
    def get_platform_settings(cls, db: Session) -> PlatformSettingsPayload:
        row = cls._ensure_ready(db)
        return _to_platform_settings_payload(row)

    @classmethod
    def update_platform_settings(
        cls, db: Session, payload: PlatformSettingsPayload, actor: User
    ) -> PlatformSettingsPayload:
        row = cls._ensure_ready(db)
        prev = _to_platform_settings_payload(row)
        new_name = payload.platformName.strip()
        if not new_name:
            raise BadRequestError(message="Platform name is required.")

        changed_fields: List[str] = []
        details: Dict[str, Any] = {}
        if prev.platformName != new_name:
            changed_fields.append("platformName")
            details["platformName"] = f"{prev.platformName} -> {new_name}"
        if prev.companyAdminInvitationValidityDays != payload.companyAdminInvitationValidityDays:
            changed_fields.append("companyAdminInvitationValidityDays")
            details["companyAdminInvitationValidityDays"] = (
                f"{prev.companyAdminInvitationValidityDays} -> {payload.companyAdminInvitationValidityDays}"
            )
        if prev.dateFormat != payload.dateFormat:
            changed_fields.append("dateFormat")
            details["dateFormat"] = f"{prev.dateFormat} -> {payload.dateFormat}"
        if prev.dashboardDensity != payload.dashboardDensity:
            changed_fields.append("dashboardDensity")
            details["dashboardDensity"] = f"{prev.dashboardDensity} -> {payload.dashboardDensity}"
        if prev.notifications.platformActivity != payload.notifications.platformActivity:
            changed_fields.append("notifications.platformActivity")
            details["notifications.platformActivity"] = payload.notifications.platformActivity
        if prev.notifications.companyRequests != payload.notifications.companyRequests:
            changed_fields.append("notifications.companyRequests")
            details["notifications.companyRequests"] = payload.notifications.companyRequests
        if prev.notifications.superAdminActivity != payload.notifications.superAdminActivity:
            changed_fields.append("notifications.superAdminActivity")
            details["notifications.superAdminActivity"] = payload.notifications.superAdminActivity

        row.platform_name = new_name
        row.company_admin_invitation_validity_days = int(payload.companyAdminInvitationValidityDays)
        row.date_format = payload.dateFormat
        row.dashboard_density = payload.dashboardDensity
        row.notifications = {
            "platformActivity": bool(payload.notifications.platformActivity),
            "companyRequests": bool(payload.notifications.companyRequests),
            "superAdminActivity": bool(payload.notifications.superAdminActivity),
        }
        row.updated_by_user_id = actor.id

        details["changedFields"] = ", ".join(changed_fields)
        cls._record_audit(
            db,
            category="platform_settings",
            action="platform_settings_updated",
            actor=actor,
            target_type="Platform Settings",
            target_id="PLATFORM-SETTINGS",
            target_name=new_name,
            entity_type="platform_settings",
            details=details,
        )
        db.commit()
        db.refresh(row)
        return _to_platform_settings_payload(row)

    @classmethod
    def get_admin_settings_sync(cls, db: Session) -> AdminSettingsSyncResponse:
        row = cls._ensure_ready(db)
        notifs = row.notifications or default_platform_notifications()
        return AdminSettingsSyncResponse(
            platform_settings=AdminPlatformGovernanceSummary(
                platform_name=row.platform_name or "SiteSense",
                company_admin_invitation_validity_days=int(
                    row.company_admin_invitation_validity_days or 7
                ),
                date_format=row.date_format or "DD-MM-YYYY",
                dashboard_density=row.dashboard_density or "Comfortable",
                notifications={
                    "platformActivity": bool(notifs.get("platformActivity", True)),
                    "companyRequests": bool(notifs.get("companyRequests", True)),
                    "superAdminActivity": bool(notifs.get("superAdminActivity", True)),
                },
                updated_at=row.updated_at,
            ),
            organization_settings=OrganizationSettingsPayload(
                organization_name=row.organization_name or "SiteSense Operations",
                default_review_threshold=int(row.default_review_threshold or 70),
                require_dual_approval_high_risk=bool(row.require_dual_approval_high_risk),
                email_alerts_for_critical_hazards=bool(row.email_alerts_for_critical_hazards),
                audit_retention_days=int(row.audit_retention_days or 365),
            ),
        )

    @classmethod
    def update_organization_settings(
        cls, db: Session, payload: OrganizationSettingsPayload, actor: User
    ) -> AdminSettingsSyncResponse:
        row = cls._ensure_ready(db)
        row.organization_name = payload.organization_name.strip()
        row.default_review_threshold = int(payload.default_review_threshold)
        row.require_dual_approval_high_risk = bool(payload.require_dual_approval_high_risk)
        row.email_alerts_for_critical_hazards = bool(payload.email_alerts_for_critical_hazards)
        row.audit_retention_days = int(payload.audit_retention_days)
        row.updated_by_user_id = actor.id

        cls._record_audit(
            db,
            category="platform_settings",
            action="organization_settings_updated",
            actor=actor,
            target_type="Organization Settings",
            target_id="ORGANIZATION-SETTINGS",
            target_name=row.organization_name,
            entity_type="organization_settings",
            details={
                "organizationName": row.organization_name,
                "defaultReviewThreshold": row.default_review_threshold,
                "auditRetentionDays": row.audit_retention_days,
            },
        )
        db.commit()
        db.refresh(row)
        return cls.get_admin_settings_sync(db)

    # ------------------------------------------------------------------
    # Audit Logs & Bootstrap
    # ------------------------------------------------------------------
    @classmethod
    def list_audit_events(
        cls, db: Session, *, limit: int = 100
    ) -> List[PlatformAuditEventResponse]:
        cls._ensure_ready(db)
        logs = (
            db.query(AuditLog)
            .options(joinedload(AuditLog.user))
            .filter(AuditLog.entity_type.in_(_PLATFORM_AUDIT_ENTITY_TYPES))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .all()
        )
        events: List[PlatformAuditEventResponse] = []
        for log in logs:
            details = dict(log.details or {})
            category = str(details.get("category") or "")
            if not category:
                cat_map = {
                    "company": "companies",
                    "company_request": "company_requests",
                    "company_invitation": "company_invitations",
                    "super_admin": "super_admins",
                    "platform_settings": "platform_settings",
                    "organization_settings": "platform_settings",
                    "authentication": "authentication",
                }
                category = cat_map.get(log.entity_type, "platform_settings")

            actor_id = str(
                details.get("actorId")
                or (log.user.id if log.user else None)
                or log.user_id
                or "SYSTEM"
            )
            actor_name = str(
                details.get("actorName")
                or (log.user.name if log.user else None)
                or "Platform Administrator"
            )
            actor_email = str(
                details.get("actorEmail")
                or (log.user.email if log.user else None)
                or ""
            )
            target_type = str(
                details.get("targetType") or log.entity_type.replace("_", " ").title()
            )
            target_id = str(
                details.get("targetId")
                or (str(log.entity_id) if log.entity_id else None)
                or log.entity_type
            )
            target_name = str(
                details.get("targetName")
                or details.get("name")
                or details.get("email")
                or target_id
            )

            reserved = {"category", "actorId", "actorName", "actorEmail", "targetType", "targetId", "targetName"}
            clean_details = {k: v for k, v in details.items() if k not in reserved}

            events.append(
                PlatformAuditEventResponse(
                    id=str(log.id),
                    category=category,
                    action=log.action,
                    actor=PlatformAuditActorSchema(
                        id=actor_id, name=actor_name, email=actor_email
                    ),
                    targetType=target_type,
                    targetId=target_id,
                    targetName=target_name,
                    timestamp=_iso_dt(log.created_at),
                    details=clean_details,
                )
            )
        return events

    @classmethod
    def get_bootstrap(cls, db: Session, actor: User) -> PlatformBootstrapResponse:
        cls._ensure_ready(db)
        return PlatformBootstrapResponse(
            admin=_to_admin_summary(actor, db=db),
            settings=cls.get_platform_settings(db),
            companies=cls.list_companies(db),
            adminUsers=cls.list_company_admin_candidates(db),
            requests=cls.list_requests(db),
            invitations=cls.list_invitations(db),
            administrators=cls.list_super_admins(db),
            auditEvents=cls.list_audit_events(db),
        )
