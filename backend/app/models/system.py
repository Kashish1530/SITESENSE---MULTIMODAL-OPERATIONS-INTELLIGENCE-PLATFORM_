import os
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, Optional
from sqlalchemy import (
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.users_sites import User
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
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    generated_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="User who triggered report generation",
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )

    def __init__(self, **kwargs: Any) -> None:
        if "reports_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("reports_id")
        else:
            kwargs.pop("reports_id", None)
        if "report_type" in kwargs and "format" not in kwargs:
            kwargs["format"] = kwargs.pop("report_type")
        self._transient_size = kwargs.pop("file_size_bytes", None)
        self._transient_summary = kwargs.pop("summary", None)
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
    def summary(self) -> Optional[str]:
        explicit = getattr(self, "_transient_summary", None)
        if explicit is not None:
            return explicit
        return f"SiteSense {str(self.format or 'pdf').upper()} compliance report"

    @property
    def updated_at(self) -> datetime:
        return self.created_at

    # Relationships
    inspection: Mapped["Inspection"] = relationship("Inspection", back_populates="reports")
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
    user_id: Mapped[uuid.UUID] = mapped_column(
        "recipient_user_id",
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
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


class AuditLog(Base):
    """System-wide audit trail aligned strictly with Neon audit_logs schema."""

    __tablename__ = "audit_logs"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "audit_logs_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (audit_logs_id)",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="User who initiated the action",
    )
    action: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Action identifier: upload_media | approve_ticket | correct_review | update_rule | agent_run",
    )
    entity_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        doc="Target domain entity: inspection | ticket | review | rule | media | policy",
    )
    entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
        doc="Primary key of the affected entity",
    )
    details: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="Structured payload of the change / action"
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Client IP address"
    )
    user_agent: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Client browser / agent user string"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False, index=True
    )

    def __init__(self, **kwargs: Any) -> None:
        if "audit_logs_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("audit_logs_id")
        else:
            kwargs.pop("audit_logs_id", None)
        super().__init__(**kwargs)

    @property
    def audit_logs_id(self) -> uuid.UUID:
        return self.id

    # Relationships
    user: Mapped[Optional["User"]] = relationship("User", back_populates="audit_logs")
