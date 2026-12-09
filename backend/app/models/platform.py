"""Database models for Platform Super Admin governance, requests, and synced settings."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def default_platform_notifications() -> Dict[str, bool]:
    return {
        "platformActivity": True,
        "companyRequests": True,
        "superAdminActivity": True,
    }


class PlatformSetting(Base):
    """Singleton database record syncing Super Admin platform preferences & Org Admin governance settings."""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True, default="default")

    # Super Admin controlled platform governance
    platform_name: Mapped[str] = mapped_column(String(100), default="SiteSense", nullable=False)
    company_admin_invitation_validity_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    date_format: Mapped[str] = mapped_column(String(20), default="DD-MM-YYYY", nullable=False)
    dashboard_density: Mapped[str] = mapped_column(String(30), default="Comfortable", nullable=False)
    notifications: Mapped[Dict[str, Any]] = mapped_column(
        JSON, default=default_platform_notifications, nullable=False
    )

    # Company Admin organization governance settings synced in the same DB store
    organization_name: Mapped[str] = mapped_column(
        String(255), default="SiteSense Operations", nullable=False
    )
    default_review_threshold: Mapped[int] = mapped_column(Integer, default=70, nullable=False)
    require_dual_approval_high_risk: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    email_alerts_for_critical_hazards: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    audit_retention_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    updated_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )


class PlatformCompanyRequest(Base):
    """Persisted organization onboarding requests reviewed by Platform Super Admins."""

    __tablename__ = "platform_company_requests"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    requester_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    phone_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False, index=True)
    last_information_request_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    reminder_history: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    history: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    internal_review_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
