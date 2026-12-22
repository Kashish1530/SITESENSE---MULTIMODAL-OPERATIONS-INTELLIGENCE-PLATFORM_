import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, FetchedValue, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, ist_now


class PasswordResetToken(Base):
    """Single-use password reset token; only its SHA-256 hash is persisted."""

    __tablename__ = "password_reset_tokens"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )
    portal: Mapped[str] = mapped_column(
        String(32),
        default="app",
        server_default="app",
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        nullable=False,
    )
    # Foreign key placed at end of table
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class PasswordResetRequest(Base):
    """Approval-gated password reset request routed to Admin (for org roles) or Super Admin (for Admins)."""

    __tablename__ = "password_reset_requests"
    __table_args__ = (
        Index("ix_password_reset_requests_approver_role", "approver_role"),
        Index("ix_password_reset_requests_company_id", "company_id"),
        Index("ix_password_reset_requests_status", "status"),
        Index("ix_password_reset_requests_user_id", "user_id"),
    )

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False)
    requester_role: Mapped[str] = mapped_column(String(50), nullable=False)
    approver_role: Mapped[str] = mapped_column(String(50), nullable=False)
    portal: Mapped[str] = mapped_column(String(32), default="app", server_default="app", nullable=False)
    origin_base_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", server_default="pending", nullable=False)
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ist_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=ist_now,
        onupdate=ist_now,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.company_id", ondelete="SET NULL"), nullable=True
    )
    reviewed_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    approved_token_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("password_reset_tokens.id", ondelete="SET NULL"),
        nullable=True,
    )
