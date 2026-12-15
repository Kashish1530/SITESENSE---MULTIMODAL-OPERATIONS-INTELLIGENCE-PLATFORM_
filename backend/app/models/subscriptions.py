"""The single subscription table: request, approval, activation, revocation.

One row per subscription lifecycle:
pending -> approved/active -> expired | superseded | revoked
                        -> rejected (request only, terminal)

There is exactly one subscription on offer ("SiteSense Subscription");
companies either have an approved (active) row and can use the app, or not.
"""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, ist_now

# Lifecycle statuses stored on the row.
SUBSCRIPTION_STATUSES = (
    "pending",
    "rejected",
    "active",
    "expired",
    "superseded",
    "revoked",
)
# Statuses where the request was approved (its subscription exists).
APPROVED_STATUSES = ("active", "expired", "superseded", "revoked")
BILLING_CYCLES = ("monthly", "yearly", "one_time")

# The one and only subscription configuration (no paid plans).
SINGLE_SUBSCRIPTION_PLAN_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SINGLE_SUBSCRIPTION_NAME = "SiteSense Subscription"
SINGLE_SUBSCRIPTION_DESCRIPTION = (
    "Access to the SiteSense platform. Activated by a Super Admin after approval. "
    "No payment is required."
)
SINGLE_SUBSCRIPTION_FEATURES = ["Full SiteSense access"]
SINGLE_SUBSCRIPTION_DURATION_MONTHS = 12


class Subscription(Base):
    """One company's subscription lifecycle, from request to activation/revocation."""

    __tablename__ = "subscription"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'rejected', 'active', 'expired', 'superseded', 'revoked')",
            name="ck_subscription_status",
        ),
        CheckConstraint(
            "billing_cycle IN ('monthly', 'yearly', 'one_time')",
            name="ck_subscription_billing_cycle",
        ),
        CheckConstraint(
            "requested_duration_months IS NULL OR requested_duration_months > 0",
            name="ck_subscription_duration_positive",
        ),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date",
            name="ck_subscription_date_range",
        ),
        # At most one pending request per company.
        Index(
            "uq_subscription_one_pending_per_company",
            "company_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        # At most one active subscription per company.
        Index(
            "uq_subscription_one_active_per_company",
            "company_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4, nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.company_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Snapshot of the (single) subscription name at request time.
    plan_name: Mapped[str] = mapped_column(
        String(100), default=SINGLE_SUBSCRIPTION_NAME, nullable=False
    )
    requested_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    billing_cycle: Mapped[str] = mapped_column(
        String(20), default="yearly", nullable=False
    )
    requested_duration_months: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", nullable=False, index=True
    )
    # Review (approval/rejection) fields
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    internal_review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    history: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    # Activation fields (set on approval, editable by Super Admins)
    start_date: Mapped[Any] = mapped_column(Date, nullable=True)
    end_date: Mapped[Any] = mapped_column(Date, nullable=True)
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    # Revocation fields
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    revocation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ist_now, nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ist_now, onupdate=ist_now, nullable=False
    )

    company: Mapped["Company"] = relationship(  # noqa: F821
        "Company", foreign_keys=[company_id]
    )
    requester: Mapped[Optional["User"]] = relationship(  # noqa: F821
        "User", foreign_keys=[requested_by]
    )
    reviewer: Mapped[Optional["User"]] = relationship(  # noqa: F821
        "User", foreign_keys=[reviewed_by]
    )
    approver: Mapped[Optional["User"]] = relationship(  # noqa: F821
        "User", foreign_keys=[approved_by]
    )
    revoker: Mapped[Optional["User"]] = relationship(  # noqa: F821
        "User", foreign_keys=[revoked_by]
    )
