import os
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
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
    from app.models.users_sites import Site, User
    from app.models.computer_vision import Detection, ObstacleClassification, TrackingResult
    from app.models.knowledge_compliance import Extraction, Finding
    from app.models.system import Report


class Inspection(Base):
    """An inspection session aligned strictly with Neon inspections schema."""

    __tablename__ = "inspections"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "inspection_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (inspection_id)",
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="pending",
        nullable=False,
        index=True,
        doc="Status: pending | processing | completed | failed | under_review",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False,
        doc="Soft-delete flag; inactive inspections are excluded from active views",
    )
    job_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
        doc="Associated background ingestion job ID",
    )
    pass_rate: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Overall percentage of compliance checks passed"
    )
    summary: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Executive summary of findings"
    )
    comments: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Auditor or supervisor compliance comments"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Record creation timestamp in UTC",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
        doc="Record last update timestamp in UTC",
    )
    # Foreign keys at end of table
    site_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        doc="Inspected site ID",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Uploading field user / inspector",
    )
    assigned_to_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Field inspector explicitly assigned to perform this inspection task",
    )
    assigned_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Manager or Admin who assigned this inspection task",
    )
    due_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="Optional due timestamp for the assigned inspection task",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "inspection_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("inspection_id")
        else:
            kwargs.pop("inspection_id", None)
        super().__init__(**kwargs)

    @property
    def inspection_id(self) -> uuid.UUID:
        return self.id

    # Relationships
    site: Mapped["Site"] = relationship("Site", back_populates="inspections")
    inspector: Mapped[Optional["User"]] = relationship(
        "User", back_populates="inspections", foreign_keys=[user_id]
    )
    media_items: Mapped[List["Media"]] = relationship(
        "Media", back_populates="inspection", cascade="all, delete-orphan"
    )
    findings: Mapped[List["Finding"]] = relationship(
        "Finding", back_populates="inspection", cascade="all, delete-orphan"
    )
    jobs: Mapped[List["Job"]] = relationship(
        "Job", back_populates="inspection", cascade="all, delete-orphan"
    )
    reports: Mapped[List["Report"]] = relationship(
        "Report", back_populates="inspection", cascade="all, delete-orphan"
    )


class Media(Base):
    """Uploaded files aligned strictly with Neon media schema."""

    __tablename__ = "media"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "media_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (media_id)",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False,
        doc="Soft-delete flag; inactive media is excluded from active views",
    )
    filename: Mapped[Optional[str]] = mapped_column(
        "file_name", String(255), nullable=True, default="", doc="Original uploaded filename"
    )
    path: Mapped[str] = mapped_column(
        "file_path", Text, nullable=False, doc="Storage path / key for the file"
    )
    type: Mapped[str] = mapped_column(
        "media_type",
        String(50),
        nullable=False,
        index=True,
        doc="Media type: image | video | doc",
    )
    source: Mapped[str] = mapped_column(
        String(50),
        default="inspections",
        server_default="inspections",
        nullable=False,
        index=True,
        doc="Upload origin: inspections | chat_messages",
    )
    mime_type: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, default="image/jpeg", doc="MIME type"
    )
    file_size_bytes: Mapped[Optional[int]] = mapped_column(
        "file_size", Integer, nullable=True, default=0, doc="File size in bytes"
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "metadata",
        JSONVariant,
        default=dict,
        nullable=True,
        doc="Upload & storage metadata (sha256, dimensions, storage_backend, minio keys)",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Upload timestamp in UTC",
    )
    # Foreign keys at end of table
    inspection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    chat_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_messages.chat_message_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Originating chat_messages turn UUID when uploaded via chat",
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site identifier associated with this media asset",
    )
    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="User who uploaded this media item",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "media_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("media_id")
        else:
            kwargs.pop("media_id", None)
        if "storage_path" in kwargs and "path" not in kwargs:
            kwargs["path"] = kwargs.pop("storage_path")
        if "file_path" in kwargs and "path" not in kwargs:
            kwargs["path"] = kwargs.pop("file_path")
        if "file_name" in kwargs and "filename" not in kwargs:
            kwargs["filename"] = kwargs.pop("file_name")
        if "media_type" in kwargs and "type" not in kwargs:
            kwargs["type"] = kwargs.pop("media_type")
        if "file_size" in kwargs and "file_size_bytes" not in kwargs:
            kwargs["file_size_bytes"] = kwargs.pop("file_size")
        if "metadata" in kwargs and "metadata_json" not in kwargs:
            kwargs["metadata_json"] = kwargs.pop("metadata")
        if "source" not in kwargs or not kwargs.get("source"):
            meta_obj = kwargs.get("metadata_json") if isinstance(kwargs.get("metadata_json"), dict) else {}
            meta_src = str(meta_obj.get("source") or "").strip().lower()
            path_str = str(kwargs.get("path") or "").replace("\\", "/").lower()
            if kwargs.get("chat_message_id") is not None or meta_src in ("chat_messages", "intelligence_chat") or path_str.startswith("chat/"):
                kwargs["source"] = "chat_messages"
            else:
                kwargs["source"] = "inspections"
        self._transient_annotated_path = kwargs.pop("annotated_path", None)
        self._transient_is_annotated = kwargs.pop("is_annotated", None)
        self._transient_quality_flag = kwargs.pop("quality_flag", None)
        super().__init__(**kwargs)

    @property
    def media_id(self) -> uuid.UUID:
        return self.id

    @property
    def storage_path(self) -> str:
        return self.path

    @storage_path.setter
    def storage_path(self, value: str) -> None:
        self.path = value

    @property
    def annotated_path(self) -> Optional[str]:
        explicit = getattr(self, "_transient_annotated_path", None)
        if explicit:
            return explicit
        if not self.path or not self.id:
            return None
        from app.services.storage_service import storage_service

        rel_dir = os.path.dirname(self.path).replace("\\", "/")
        ext = ".mp4" if (self.type or "").lower() == "video" else ".jpg"
        candidate = f"{rel_dir}/annotated_{self.id}{ext}" if rel_dir else f"annotated_{self.id}{ext}"
        if isinstance(self.metadata_json, dict) and self.metadata_json.get("annotated_preview_jpeg_b64"):
            stored_ann = self.metadata_json.get("annotated_path")
            return str(stored_ann) if stored_ann else candidate
        try:
            abs_p = storage_service.resolve_safe_path(candidate)
            if abs_p.exists() and abs_p.is_file():
                return candidate
            if storage_service.file_exists(candidate):
                return candidate
        except Exception:
            pass
        return None

    @annotated_path.setter
    def annotated_path(self, value: Optional[str]) -> None:
        self._transient_annotated_path = value

    @property
    def is_annotated(self) -> bool:
        explicit = getattr(self, "_transient_is_annotated", None)
        if explicit is not None:
            return bool(explicit)
        return self.annotated_path is not None

    @is_annotated.setter
    def is_annotated(self, value: bool) -> None:
        self._transient_is_annotated = bool(value)

    @property
    def quality_flag(self) -> Optional[str]:
        explicit = getattr(self, "_transient_quality_flag", None)
        if explicit is not None:
            return explicit
        if isinstance(self.metadata_json, dict) and self.metadata_json.get("quality_flag"):
            return str(self.metadata_json["quality_flag"])
        return "passed"

    @quality_flag.setter
    def quality_flag(self, value: Optional[str]) -> None:
        self._transient_quality_flag = value
        if value is not None:
            meta = dict(self.metadata_json) if isinstance(self.metadata_json, dict) else {}
            meta["quality_flag"] = str(value)
            self.metadata_json = meta

    @property
    def quality_reason(self) -> Optional[str]:
        if isinstance(self.metadata_json, dict):
            return self.metadata_json.get("quality_reason")
        return None

    @quality_reason.setter
    def quality_reason(self, value: Optional[str]) -> None:
        meta = dict(self.metadata_json) if isinstance(self.metadata_json, dict) else {}
        if value is None:
            meta.pop("quality_reason", None)
        else:
            meta["quality_reason"] = str(value)
        self.metadata_json = meta

    # Relationships
    inspection: Mapped[Optional["Inspection"]] = relationship("Inspection", back_populates="media_items")
    chat_message: Mapped[Optional["ChatMessage"]] = relationship(
        "ChatMessage", foreign_keys=[chat_message_id]
    )
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="media_items", foreign_keys=[site_id]
    )
    detections: Mapped[List["Detection"]] = relationship(
        "Detection", back_populates="media", cascade="all, delete-orphan"
    )
    extractions: Mapped[List["Extraction"]] = relationship(
        "Extraction", back_populates="media", cascade="all, delete-orphan"
    )
    tracking_results: Mapped[List["TrackingResult"]] = relationship(
        "TrackingResult", back_populates="media", cascade="all, delete-orphan"
    )
    classifications: Mapped[List["ObstacleClassification"]] = relationship(
        "ObstacleClassification", back_populates="media", cascade="all, delete-orphan"
    )


class Job(Base):
    """Asynchronous background jobs aligned strictly with Neon jobs schema."""

    __tablename__ = "jobs"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "job_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (job_id)",
    )
    job_type: Mapped[str] = mapped_column(
        String(50),
        default="inspection_ingestion",
        nullable=False,
        doc="Job type (inspection_ingestion, document_extraction, report_generation)",
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="queued",
        nullable=False,
        index=True,
        doc="Job status: queued | processing | completed | failed",
    )
    progress: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, doc="Progress indicator percentage (0 - 100)"
    )
    result_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "result", JSON, nullable=True, doc="Structured result payload on completion"
    )
    error_message: Mapped[Optional[str]] = mapped_column(
        "error", Text, nullable=True, doc="Error message on job failure"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, doc="Job processing start timestamp"
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, doc="Job completion timestamp"
    )
    # Foreign keys at end of table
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
        doc="Optional site associated with this job (CV, Inspection, Site Report, Agent chat)",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="User who initiated or owns this job",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "job_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("job_id")
        else:
            kwargs.pop("job_id", None)
        if "result" in kwargs and "result_payload" not in kwargs:
            kwargs["result_payload"] = kwargs.pop("result")
        if "error" in kwargs and "error_message" not in kwargs:
            kwargs["error_message"] = kwargs.pop("error")
        stage_val = kwargs.pop("current_stage", None)
        if stage_val is not None:
            payload = dict(kwargs.get("result_payload") or {})
            payload["stage"] = str(stage_val)
            kwargs["result_payload"] = payload
        self._transient_stage = stage_val
        kwargs.pop("updated_at", None)
        super().__init__(**kwargs)

    @property
    def job_id(self) -> uuid.UUID:
        return self.id

    @property
    def updated_at(self) -> Optional[datetime]:
        return self.completed_at or self.started_at or self.created_at

    @property
    def current_stage(self) -> Optional[str]:
        if getattr(self, "_transient_stage", None):
            return self._transient_stage
        if isinstance(self.result_payload, dict) and self.result_payload.get("stage"):
            return str(self.result_payload["stage"])
        return self.status

    @current_stage.setter
    def current_stage(self, value: Optional[str]) -> None:
        self._transient_stage = value
        if value is not None:
            payload = dict(self.result_payload) if isinstance(self.result_payload, dict) else {}
            payload["stage"] = str(value)
            self.result_payload = payload

    # Relationships
    inspection: Mapped[Optional["Inspection"]] = relationship("Inspection", back_populates="jobs")
