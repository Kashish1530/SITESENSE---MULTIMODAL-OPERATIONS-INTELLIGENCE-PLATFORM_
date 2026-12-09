import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import Boolean, DateTime, FetchedValue, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.inspections_media import Inspection, Media
    from app.models.computer_vision import Detection, ZoneConfig
    from app.models.knowledge_compliance import Finding
    from app.models.agent_review import ChatSession, Review
    from app.models.system import AuditLog, Report


class User(Base, TimestampMixin):
    """User accounts aligned strictly with Neon users schema."""

    __tablename__ = "users"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "user_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (user_id)",
    )
    first_name: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="User given name"
    )
    last_name: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="User family/surname"
    )
    supervision: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Supervisory role or manager title"
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="SET NULL"),
        nullable=True,
        doc="Assigned primary site ID",
    )
    gender: Mapped[Optional[str]] = mapped_column(
        String(20), default=None, nullable=True, doc="Gender identity"
    )
    phone_number: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Contact telephone number"
    )
    is_valid: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False, doc="Identity validity check"
    )
    address: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="Address object [city, state, country, pincode]"
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False, doc="Unique email address"
    )
    password_hash: Mapped[Optional[str]] = mapped_column(
        "hashed_password", String(255), nullable=True, doc="Bcrypt / Argon2 hashed password"
    )
    token_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    role: Mapped[str] = mapped_column(
        String(50),
        default="field",
        nullable=False,
        doc="User role: admin | manager | field | reviewer",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False, doc="Active status flag"
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, doc="Timestamp of latest login"
    )

    def __init__(self, **kwargs: Any) -> None:
        if "user_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("user_id")
        else:
            kwargs.pop("user_id", None)
        if "full_name" in kwargs and "name" not in kwargs:
            kwargs["name"] = kwargs.pop("full_name")
        if "hashed_password" in kwargs and "password_hash" not in kwargs:
            kwargs["password_hash"] = kwargs.pop("hashed_password")
        else:
            kwargs.pop("hashed_password", None)
        display_name = kwargs.pop("name", None)
        if display_name and "first_name" not in kwargs:
            parts = str(display_name).strip().split(None, 1)
            kwargs["first_name"] = parts[0] if parts else "User"
            kwargs.setdefault("last_name", parts[1] if len(parts) > 1 else "SiteSense")
        super().__init__(**kwargs)

    @property
    def user_id(self) -> uuid.UUID:
        return self.id

    @property
    def name(self) -> str:
        full = f"{self.first_name or ''} {self.last_name or ''}".strip()
        if full:
            return full
        return (self.email or "").split("@")[0]

    @name.setter
    def name(self, value: str) -> None:
        parts = (value or "").strip().split(None, 1)
        self.first_name = parts[0] if parts else "User"
        self.last_name = parts[1] if len(parts) > 1 else ""

    @property
    def full_name(self) -> str:
        return self.name

    @full_name.setter
    def full_name(self, value: str) -> None:
        self.name = value

    @property
    def hashed_password(self) -> Optional[str]:
        return self.password_hash

    @hashed_password.setter
    def hashed_password(self, value: Optional[str]) -> None:
        self.password_hash = value

    # Relationships
    site_memberships: Mapped[List["SiteMembership"]] = relationship(
        "SiteMembership", back_populates="user", cascade="all, delete-orphan"
    )
    inspections: Mapped[List["Inspection"]] = relationship(
        "Inspection", back_populates="inspector", foreign_keys="Inspection.user_id"
    )
    refresh_tokens: Mapped[List["RefreshToken"]] = relationship(
        "RefreshToken", back_populates="user", cascade="all, delete-orphan"
    )
    chat_sessions: Mapped[List["ChatSession"]] = relationship(
        "ChatSession", back_populates="user"
    )
    reviews: Mapped[List["Review"]] = relationship(
        "Review", back_populates="reviewer"
    )
    audit_logs: Mapped[List["AuditLog"]] = relationship(
        "AuditLog", back_populates="user"
    )


class Company(Base, UUIDMixin, TimestampMixin):
    """Multi-site organization / tenant grouping 1-to-many physical sites."""

    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False, doc="Company or organization name"
    )
    code: Mapped[str] = mapped_column(
        String(50), unique=True, index=True, nullable=False, doc="Short company code (e.g. APEX, SKYLINE)"
    )
    industry: Mapped[str] = mapped_column(
        String(100), default="warehouse", server_default="warehouse", nullable=False
    )
    contact_person: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Primary company contact name"
    )
    contact_email: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Primary company contact email"
    )
    contact_phone: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Primary company contact phone"
    )
    address: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, doc="Headquarters or primary mailing address"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )

    sites: Mapped[List["Site"]] = relationship(
        "Site", back_populates="company", foreign_keys="Site.company_id"
    )


class PlatformCompanyRequest(Base, TimestampMixin):
    """Onboarding / access requests reviewed by Platform Super Admins."""

    __tablename__ = "platform_company_requests"

    id: Mapped[str] = mapped_column(
        String(100), primary_key=True, default=lambda: str(uuid.uuid4()), nullable=False
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requester_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    phone_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), default="pending", server_default="pending", nullable=False
    )
    internal_review_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_information_request_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    reminder_history: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    history: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)


class Site(Base, TimestampMixin):
    """Physical locations aligned strictly with Neon sites schema."""

    __tablename__ = "sites"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "site_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (site_id)",
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Owning parent company UUID",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="Assigned site manager or lead user",
    )
    name: Mapped[str] = mapped_column(
        String(255), index=True, nullable=False, doc="Site name or identifier"
    )
    type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        doc="Site type (warehouse, construction)",
    )
    city: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="City where site is situated"
    )
    state: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="State or province"
    )
    country: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="Country location"
    )
    pincode: Mapped[Optional[str]] = mapped_column(
        String(20), default=None, nullable=True, doc="Postal/PIN code"
    )
    active: Mapped[bool] = mapped_column(
        "is_active",
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
        doc="Active status of the site",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "site_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("site_id")
        else:
            kwargs.pop("site_id", None)
        if "is_active" in kwargs and "active" not in kwargs:
            kwargs["active"] = kwargs.pop("is_active")
        else:
            kwargs.pop("is_active", None)
        loc = kwargs.pop("location", None)
        if loc and "city" not in kwargs:
            kwargs["city"] = str(loc)[:100]
        self._transient_metadata = kwargs.pop("metadata_json", None)
        super().__init__(**kwargs)

    @property
    def site_id(self) -> uuid.UUID:
        return self.id

    @property
    def company_name(self) -> Optional[str]:
        return self.company.name if getattr(self, "company", None) else None

    @property
    def location(self) -> str:
        parts = [p for p in (self.city, self.state, self.country) if p]
        return ", ".join(parts) if parts else "Operational Zone"

    @location.setter
    def location(self, value: str) -> None:
        if value:
            self.city = value.strip()[:100]

    @property
    def is_active(self) -> bool:
        return self.active

    @is_active.setter
    def is_active(self, value: bool) -> None:
        self.active = value

    @property
    def metadata_json(self) -> Optional[Dict[str, Any]]:
        return getattr(self, "_transient_metadata", None)

    @metadata_json.setter
    def metadata_json(self, value: Optional[Dict[str, Any]]) -> None:
        self._transient_metadata = value

    # Relationships
    company: Mapped[Optional["Company"]] = relationship(
        "Company", back_populates="sites", foreign_keys=[company_id]
    )
    memberships: Mapped[List["SiteMembership"]] = relationship(
        "SiteMembership", back_populates="site", cascade="all, delete-orphan"
    )
    inspections: Mapped[List["Inspection"]] = relationship(
        "Inspection", back_populates="site"
    )
    media_items: Mapped[List["Media"]] = relationship(
        "Media", back_populates="site"
    )
    detections: Mapped[List["Detection"]] = relationship(
        "Detection", back_populates="site"
    )
    findings: Mapped[List["Finding"]] = relationship(
        "Finding", back_populates="site"
    )
    reports: Mapped[List["Report"]] = relationship(
        "Report", back_populates="site"
    )
    reviews: Mapped[List["Review"]] = relationship(
        "Review", back_populates="site"
    )
    zone_configs: Mapped[List["ZoneConfig"]] = relationship(
        "ZoneConfig", back_populates="site", cascade="all, delete-orphan"
    )


class SiteMembership(Base, UUIDMixin):
    """Associates users with sites and defines site-scoped access control."""

    __tablename__ = "site_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "site_id", name="uq_user_site_membership"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role_override: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Optional site-level role override"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Membership assignment date in UTC",
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="site_memberships")
    site: Mapped["Site"] = relationship("Site", back_populates="memberships")


class RefreshToken(Base, UUIDMixin):
    """Stores active JWT refresh tokens with revocation support."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token: Mapped[str] = mapped_column(
        String(500), unique=True, index=True, nullable=False, doc="Cryptographic token string"
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, doc="Token expiry timestamp in UTC"
    )
    revoked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, doc="Revocation flag"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="refresh_tokens")
