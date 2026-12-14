import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import Boolean, DateTime, FetchedValue, ForeignKey, Integer, JSON, String, UniqueConstraint, Uuid, inspect as sa_inspect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, ist_now

if TYPE_CHECKING:
    from app.models.inspections_media import Inspection, Media
    from app.models.computer_vision import Detection, ZoneConfig
    from app.models.knowledge_compliance import Finding
    from app.models.agent_review import ChatSession, Review
    from app.models.system import AuditLog, Report


class User(Base):
    """User accounts aligned with normalized Neon users, companies, and site_memberships."""

    __tablename__ = "users"

    # 1. Identity & credentials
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

    # 2. Role, supervision & company display name
    role: Mapped[str] = mapped_column(
        String(50),
        default="field",
        nullable=False,
        doc="User role: super_admin | admin | manager | field | reviewer",
    )
    supervision: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Reporting supervisor name (NULL for super_admin)"
    )
    company_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        default=None,
        nullable=True,
        doc="Company name synced with companies.name (NULL for platform super_admin)",
    )

    # 3. Location columns
    country: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="Country name"
    )
    state: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="State, province, or region"
    )
    city: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="City or locality"
    )
    pincode: Mapped[Optional[str]] = mapped_column(
        String(20), default=None, nullable=True, doc="Postal or ZIP code"
    )

    # 4. Activity timestamps
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, doc="Timestamp of latest login"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        nullable=False,
        doc="Record creation timestamp in IST (UTC+05:30)",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        onupdate=ist_now,
        nullable=False,
        doc="Record last update timestamp in IST (UTC+05:30)",
    )

    # 5. Foreign keys at end of table
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.company_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Owning tenant company UUID (NULL for platform super_admin)",
    )
    # NOTE: some existing DBs still carry a legacy users.site_id column. It is
    # intentionally NOT mapped here (target schema keeps site assignment in
    # site_memberships); site_access reads it via raw SQL only as a fallback
    # when site_memberships is unavailable.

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
        kwargs.pop("site_id", None)
        kwargs.pop("is_active", None)
        display_name = kwargs.pop("name", None)
        if display_name and "first_name" not in kwargs:
            parts = str(display_name).strip().split(None, 1)
            kwargs["first_name"] = parts[0] if parts else "User"
            if "last_name" not in kwargs:
                kwargs["last_name"] = parts[1] if len(parts) > 1 else ""
        raw_addr = kwargs.pop("address", None)
        if isinstance(raw_addr, dict):
            for key in ("country", "state", "city", "pincode"):
                val = raw_addr.get(key)
                if key not in kwargs and val is not None and str(val).strip():
                    kwargs[key] = str(val).strip()
        super().__init__(**kwargs)

    def _legacy_site_id_via_sql(self) -> Optional[uuid.UUID]:
        """Read the legacy users.site_id column via raw SQL when present.
        Runs in a SAVEPOINT so a missing column rolls back only the probe,
        never the caller's outer transaction."""
        try:
            session = sa_inspect(self).session
            if session is None:
                return None
            from sqlalchemy import text

            with session.begin_nested():
                row = session.execute(
                    text("SELECT site_id FROM users WHERE user_id = :uid"),
                    {"uid": self.id},
                ).first()
            return row[0] if row else None
        except Exception:
            return None

    @property
    def site_id(self) -> Optional[uuid.UUID]:
        """Derived primary site UUID from site_memberships for single-site roles only.

        Falls back to the legacy users.site_id column (raw SQL; the column is
        not mapped) when memberships cannot be loaded, rolling the session
        back so a failed query does not poison subsequent statements.
        """
        role_low = (self.role or "").strip().lower()
        if role_low in ("admin", "super_admin", "supervisor", "reviewer"):
            return None
        try:
            state = sa_inspect(self)
            if state.session is None:
                return None
            if "site_memberships" in state.unloaded:
                with state.session.begin_nested():
                    memberships = list(self.site_memberships or [])
            else:
                memberships = list(self.site_memberships or [])
            return memberships[0].site_id if memberships else self._legacy_site_id_via_sql()
        except Exception:
            return self._legacy_site_id_via_sql()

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
    def address(self) -> Optional[Dict[str, str]]:
        data: Dict[str, str] = {}
        for key in ("country", "state", "city", "pincode"):
            val = getattr(self, key, None)
            if val is not None and str(val).strip():
                data[key] = str(val).strip()
        return data or None

    @property
    def is_active(self) -> bool:
        """Derived activation state (true once password_hash is configured)."""
        return bool(self.password_hash)

    # Relationships
    company: Mapped[Optional["Company"]] = relationship(
        "Company", back_populates="users", foreign_keys=[company_id]
    )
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


class Company(Base):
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
        String(100), default="industrial", server_default="industrial", nullable=False
    )
    contact_person: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Assigned company admin / primary contact name"
    )
    contact_email: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Assigned company admin / primary contact email"
    )
    country: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="Country name"
    )
    state: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="State, province, or region"
    )
    city: Mapped[Optional[str]] = mapped_column(
        String(100), default=None, nullable=True, doc="City or locality"
    )
    pincode: Mapped[Optional[str]] = mapped_column(
        String(20), default=None, nullable=True, doc="Postal or ZIP code"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        nullable=False,
        doc="Record creation timestamp in IST (UTC+05:30)",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        onupdate=ist_now,
        nullable=False,
        doc="Record last update timestamp in IST (UTC+05:30)",
    )
    # Foreign key placed at end of table
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL", use_alter=True, name="fk_companies_user_id"),
        nullable=True,
        index=True,
        doc="Assigned company admin user UUID (linked to users.user_id)",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "company_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("company_id")
        else:
            kwargs.pop("company_id", None)
        kwargs.pop("is_active", None)
        kwargs.pop("contact_phone", None)
        raw_addr = kwargs.pop("address", None)
        if isinstance(raw_addr, dict):
            for key in ("country", "state", "city", "pincode"):
                val = raw_addr.get(key)
                if key not in kwargs and val is not None and str(val).strip():
                    kwargs[key] = str(val).strip()
        elif isinstance(raw_addr, str) and raw_addr.strip() and "city" not in kwargs:
            kwargs["city"] = raw_addr.strip()[:100]
        super().__init__(**kwargs)

    @property
    def company_id(self) -> uuid.UUID:
        return self.id

    @property
    def address(self) -> Optional[str]:
        parts = [p for p in (self.city, self.state, self.country, self.pincode) if p]
        return ", ".join(parts) if parts else None

    @property
    def is_active(self) -> bool:
        return True

    admin_user: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys=[user_id]
    )
    sites: Mapped[List["Site"]] = relationship(
        "Site", back_populates="company", foreign_keys="Site.company_id"
    )
    users: Mapped[List["User"]] = relationship(
        "User", back_populates="company", foreign_keys="User.company_id"
    )


class Site(Base):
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        nullable=False,
        doc="Record creation timestamp in IST (UTC+05:30)",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        onupdate=ist_now,
        nullable=False,
        doc="Record last update timestamp in IST (UTC+05:30)",
    )
    # Foreign keys at end of table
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


class SiteMembership(Base):
    """Associates users with sites and defines site-scoped access control."""

    __tablename__ = "site_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "site_id", name="uq_user_site_membership"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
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
    # Foreign keys at end of table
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

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="site_memberships")
    site: Mapped["Site"] = relationship("Site", back_populates="memberships")


class RefreshToken(Base):
    """Stores active JWT refresh tokens with revocation support."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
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
    # Foreign key at end of table
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="refresh_tokens")
