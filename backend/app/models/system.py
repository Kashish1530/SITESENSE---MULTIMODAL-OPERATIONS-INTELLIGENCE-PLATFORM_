import os
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    DateTime,
    FetchedValue,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base

JSONVariant = JSON().with_variant(JSONB(), "postgresql")

if TYPE_CHECKING:
    from app.models.computer_vision import Detection
    from app.models.users_sites import Site, User
    from app.models.inspections_media import Inspection


class Report(Base):
    """Generated inspection reports aligned strictly with Neon reports schema."""

    __tablename__ = "reports"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "reports_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (reports_id)",
    )
    format: Mapped[str] = mapped_column(
        "report_type", String(20), default="pdf", nullable=False, doc="Report format: pdf | html | json"
    )
    file_path: Mapped[str] = mapped_column(
        String(1024), nullable=False, doc="Storage path to the generated report file"
    )
    status: Mapped[str] = mapped_column(
        String(50), default="completed", server_default="completed", nullable=False
    )
    period: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, doc="Period window for multi-day consolidated reports: 1d | 7d | 15d | 30d | 90d"
    )
    summary: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Consolidated executive summary across findings, rules, detections, media, and tickets"
    )
    policy_reference: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Governing policy standard or clause citation linked to the report"
    )
    evidence: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=True, doc="Visual and operational evidence metadata linked to the detection/report"
    )
    agent_run_trace: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=True, doc="Agent run ID, trace ID, tools used, and sources cited during generation"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    # Foreign keys at end of table
    detection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("detections.detection_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Detection ownership for per-detection agent report generation (Feature 4.12)",
    )
    inspection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site reporting & access control",
    )
    generated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="User who triggered report generation",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "reports_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("reports_id")
        else:
            kwargs.pop("reports_id", None)
        if "report_type" in kwargs and "format" not in kwargs:
            kwargs["format"] = kwargs.pop("report_type")
        self._transient_size = kwargs.pop("file_size_bytes", None)
        kwargs.pop("updated_at", None)
        super().__init__(**kwargs)

    @property
    def reports_id(self) -> uuid.UUID:
        return self.id

    @property
    def report_type(self) -> str:
        return self.format

    @property
    def file_size_bytes(self) -> int:
        explicit = getattr(self, "_transient_size", None)
        if explicit is not None:
            return int(explicit)
        if self.file_path and os.path.exists(self.file_path):
            try:
                return int(os.path.getsize(self.file_path))
            except OSError:
                return 0
        return 0

    @property
    def updated_at(self) -> datetime:
        return self.created_at

    # Relationships
    detection: Mapped[Optional["Detection"]] = relationship("Detection", foreign_keys=[detection_id])
    inspection: Mapped[Optional["Inspection"]] = relationship("Inspection", back_populates="reports")
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="reports", foreign_keys=[site_id]
    )
    generator: Mapped[Optional["User"]] = relationship("User", foreign_keys=[generated_by])


class Notification(Base):
    """User notifications aligned strictly with Neon notifications schema."""

    __tablename__ = "notifications"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "notifications_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (notifications_id)",
    )
    title: Mapped[str] = mapped_column(
        String(200), nullable=False, doc="Notification title"
    )
    message: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Notification content body"
    )
    notification_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        doc="Type: review_needed | inspection_complete | ticket_approval | alert",
    )
    status: Mapped[str] = mapped_column(
        String(50), default="unread", server_default="unread", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    # Foreign key at end of table
    user_id: Mapped[uuid.UUID] = mapped_column(
        "recipient_user_id",
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "notifications_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("notifications_id")
        else:
            kwargs.pop("notifications_id", None)
        if "recipient_user_id" in kwargs and "user_id" not in kwargs:
            kwargs["user_id"] = kwargs.pop("recipient_user_id")
        is_r = kwargs.pop("is_read", None)
        if is_r is not None and "status" not in kwargs:
            kwargs["status"] = "read" if is_r else "unread"
        self._transient_link_url = kwargs.pop("link_url", None)
        super().__init__(**kwargs)

    @property
    def notifications_id(self) -> uuid.UUID:
        return self.id

    @property
    def recipient_user_id(self) -> uuid.UUID:
        return self.user_id

    @property
    def is_read(self) -> bool:
        return (self.status or "").lower() == "read"

    @property
    def link_url(self) -> Optional[str]:
        return getattr(self, "_transient_link_url", None)

    # Relationships
    user: Mapped["User"] = relationship("User")


class AuditEvent(Base):
    """Durable actor/action history for security and compliance review."""

    __tablename__ = "audit_events"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    target_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("sites.site_id", ondelete="SET NULL"), nullable=True, index=True)
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("companies.company_id", ondelete="SET NULL"), nullable=True, index=True)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True, index=True)
    actor_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True)
    details: Mapped[Dict[str, Any]] = mapped_column(JSONVariant, default=dict, nullable=False)


class RequestTraceRecord(Base):
    """Persisted end-to-end request traces across API, agent, tools, models, and storage."""

    __tablename__ = "request_traces"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "trace_record_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    trace_id: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    request_id: Mapped[Optional[str]] = mapped_column(
        String(64), index=True, nullable=True
    )
    agent_run_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), index=True, nullable=True
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), index=True, nullable=True
    )
    root_name: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    method: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    path: Mapped[Optional[str]] = mapped_column(String(512), index=True, nullable=True)
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="ok", nullable=False, index=True)
    total_duration_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    span_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    spans: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    started_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True
    )
