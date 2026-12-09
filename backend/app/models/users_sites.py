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
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False, doc="Unique email address"
    )
    password_hash: Mapped[Optional[str]] = mapped_column(
        "hashed_password", String(255), nullable=True, doc="Bcrypt / Argon2 hashed password"
    )
    gender: Mapped[Optional[str]] = mapped_column(
        String(20), default=None, nullable=True, doc="Gender identity"
    )
    role: Mapped[str] = mapped_column(
        String(50),
        default="field",
        nullable=False,
        doc="User role: admin | manager | field | reviewer | super_admin",
    )
    supervision: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Supervising admin or manager name"
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.company_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Owning parent company UUID",
    )
    company_name: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Owning company display name"
    )
    country: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="Country location"
    )
    state: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="State or province"
    )
    city: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="City location"
    )
    pincode: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, doc="Postal/PIN code"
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
        addr = kwargs.pop("address", None)
        if isinstance(addr, dict):
            for col in ("city", "state", "country", "pincode"):
                if col not in kwargs and addr.get(col):
                    kwargs[col] = str(addr[col]).strip()
        self._transient_site_id = kwargs.pop("site_id", None)
        self._transient_phone_number = kwargs.pop("phone_number", None)
        self._transient_is_valid = kwargs.pop("is_valid", None)
        self._transient_token_version = kwargs.pop("token_version", 0)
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

    @property
    def site_id(self) -> Optional[uuid.UUID]:
        explicit = getattr(self, "_transient_site_id", None)
        if explicit is not None:
            return explicit
        memberships = getattr(self, "site_memberships", None) or []
        return memberships[0].site_id if memberships else None

    @site_id.setter
    def site_id(self, value: Optional[uuid.UUID]) -> None:
        self._transient_site_id = value

    @property
    def phone_number(self) -> Optional[str]:
        return getattr(self, "_transient_phone_number", None)

    @phone_number.setter
    def phone_number(self, value: Optional[str]) -> None:
        self._transient_phone_number = value

    @property
    def is_valid(self) -> bool:
        explicit = getattr(self, "_transient_is_valid", None)
        if explicit is not None:
            return bool(explicit)
        return bool(self.is_active)

    @is_valid.setter
    def is_valid(self, value: Optional[bool]) -> None:
        self._transient_is_valid = bool(value) if value is not None else None

    @property
    def token_version(self) -> int:
        return int(getattr(self, "_transient_token_version", 0) or 0)

    @token_version.setter
    def token_version(self, value: int) -> None:
        self._transient_token_version = int(value or 0)

    @property
    def address(self) -> Optional[Dict[str, Any]]:
        parts = {
            k: v
            for k, v in (
                ("city", self.city),
                ("state", self.state),
                ("country", self.country),
                ("pincode", self.pincode),
            )
            if v
        }
        return parts or None

    @address.setter
    def address(self, value: Optional[Dict[str, Any]]) -> None:
        if isinstance(value, dict):
            self.city = str(value["city"]).strip() if value.get("city") else None
            self.state = str(value["state"]).strip() if value.get("state") else None
            self.country = str(value["country"]).strip() if value.get("country") else None
            self.pincode = str(value["pincode"]).strip() if value.get("pincode") else None
        elif value is None:
            self.city = None
            self.state = None
            self.country = None
            self.pincode = None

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


class Company(Base, TimestampMixin):
    """Multi-site organization / tenant grouping 1-to-many physical sites."""

    __tablename__ = "companies"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "company_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (company_id)",
    )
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
    country: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="Country location"
    )
    state: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="State or province"
    )
    city: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="City location"
    )
    pincode: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, doc="Postal/PIN code"
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), nullable=True, doc="Creating or owning admin user UUID"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )

    def __init__(self, **kwargs: Any) -> None:
        if "company_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("company_id")
        else:
            kwargs.pop("company_id", None)
        self._transient_contact_phone = kwargs.pop("contact_phone", None)
        addr = kwargs.pop("address", None)
        super().__init__(**kwargs)
        if addr and not any((self.city, self.state, self.country, self.pincode)):
            self.address = str(addr)

    @property
    def company_id(self) -> uuid.UUID:
        return self.id

    @property
    def contact_phone(self) -> Optional[str]:
        return getattr(self, "_transient_contact_phone", None)

    @contact_phone.setter
    def contact_phone(self, value: Optional[str]) -> None:
        self._transient_contact_phone = value

    @property
    def address(self) -> Optional[str]:
        parts = [p for p in (self.city, self.state, self.country, self.pincode) if p]
        return ", ".join(parts) if parts else None

    @address.setter
    def address(self, value: Optional[str]) -> None:
        if not value or not str(value).strip():
            self.city = None
            self.state = None
            self.country = None
            self.pincode = None
            return
        parts = [p.strip() for p in str(value).split(",") if p.strip()]
        if len(parts) == 1:
            self.city = parts[0][:100]
        elif len(parts) == 2:
            self.city = parts[0][:100]
            self.country = parts[1][:100]
        elif len(parts) == 3:
            self.city = parts[0][:100]
            self.state = parts[1][:100]
            self.country = parts[2][:100]
        else:
            self.city = parts[0][:100]
            self.state = parts[1][:100]
            self.country = parts[2][:100]
            self.pincode = parts[3][:20]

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
        ForeignKey("companies.company_id", ondelete="SET NULL"),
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
