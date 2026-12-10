"""SQLAlchemy ORM models for the normalized Site Text Intelligence (OCR) schema."""

import uuid
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base

ENTITY_TYPE_VALUES = (
    "equipment_id",
    "serial_number",
    "model_number",
    "pallet_tag",
    "sku_code",
    "rack_location",
    "quantity",
    "capacity_rating",
    "inspection_date",
    "expiry_date",
    "Safety_PPE",
    "machinery",
    "safety_signage",
    "certification",
    "barcode_data",
    "qr_data",
    "general_text",
)
ENTITY_TYPE_CHECK = (
    "entity_type IN ("
    + ", ".join(f"'{val}'" for val in ENTITY_TYPE_VALUES)
    + ")"
)
VERIFICATION_STATUS_CHECK = (
    "verification_status IN ('auto_approved', 'needs_review', 'rejected')"
)
CONFIDENCE_CHECK = "confidence >= 0.0 AND confidence <= 1.0"


class SiteTextReport(Base):
    """Normalized top-level OCR report (one row per uploaded media item)."""

    __tablename__ = "ocr_reports"

    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    site_id: Mapped[str] = mapped_column(
        String(255),
        default="SITE-DEFAULT",
        server_default="SITE-DEFAULT",
        nullable=False,
        index=True,
    )
    inspection_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True
    )
    media_name: Mapped[str] = mapped_column(String(512), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    full_text: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    translated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    entities: Mapped[List["SiteTextEntity"]] = relationship(
        "SiteTextEntity", back_populates="report", cascade="all, delete-orphan"
    )


class SiteTextEntity(Base):
    """Normalized extracted OCR entity row linked to ocr_reports."""

    __tablename__ = "ocr_entities"
    __table_args__ = (
        CheckConstraint(ENTITY_TYPE_CHECK, name="ck_ocr_entities_entity_type"),
        CheckConstraint(CONFIDENCE_CHECK, name="ck_ocr_entities_confidence"),
        CheckConstraint(
            VERIFICATION_STATUS_CHECK, name="ck_ocr_entities_verification_status"
        ),
    )

    entity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_value: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(50),
        default="needs_review",
        server_default="needs_review",
        nullable=False,
        index=True,
    )
    # Foreign key at end of table
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ocr_reports.report_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    report: Mapped["SiteTextReport"] = relationship(
        "SiteTextReport", back_populates="entities"
    )
