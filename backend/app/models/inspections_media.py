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
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB

if TYPE_CHECKING:
    from app.models.users_sites import Site, User
    from app.models.computer_vision import Detection, TrackingResult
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
    status: Mapped[str] = mapped_column(
        String(50),
        default="pending",
        nullable=False,
        index=True,
        doc="Status: pending | processing | completed | failed | under_review",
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
    """Uploaded files aligned with the deployed Neon media schema."""

    __tablename__ = "media"

    # Neon uses serial_no as the physical primary key.
    serial_no: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        server_default=FetchedValue(),
        doc="Sequential database primary key",
    )

    # Keep the application-facing UUID attribute and all existing references.
    # This is unique, but it is not the physical primary key.
    id: Mapped[uuid.UUID] = mapped_column(
        "media_id",
        Uuid(as_uuid=True),
        unique=True,
        nullable=False,
        default=uuid.uuid4,
        doc="Unique UUID identifier (media_id)",
    )

    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    filename: Mapped[Optional[str]] = mapped_column(
        "file_name",
        String(255),
        nullable=True,
        default="",
        doc="Original uploaded filename",
    )

    path: Mapped[str] = mapped_column(
        "file_path",
        Text,
        nullable=False,
        doc="Storage path / key for the file",
    )

    type: Mapped[str] = mapped_column(
        "media_type",
        String(50),
        nullable=False,
        index=True,
        doc="Media type: image | video | doc",
    )

    mime_type: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        default="image/jpeg",
        doc="MIME type",
    )

    file_size_bytes: Mapped[Optional[int]] = mapped_column(
        "file_size",
        Integer,
        nullable=True,
        default=0,
        doc="File size in bytes",
    )

    uploaded_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="User who uploaded this media item",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Upload timestamp in UTC",
    )

    # Physical Neon column: metadata JSONB.
    # SQLite receives generic JSON for isolated tests.
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "metadata",
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
        default=dict,
        server_default=text("'{}'"),
        doc="Persistent media metadata",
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
        candidate = (
            f"{rel_dir}/annotated_{self.id}{ext}"
            if rel_dir
            else f"annotated_{self.id}{ext}"
        )

        try:
            abs_p = storage_service.get_absolute_path(candidate)
            if abs_p.exists():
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
        return getattr(self, "_transient_quality_flag", None)

    @quality_flag.setter
    def quality_flag(self, value: Optional[str]) -> None:
        self._transient_quality_flag = value

    # Relationships
    inspection: Mapped["Inspection"] = relationship(
        "Inspection",
        back_populates="media_items",
    )
    detections: Mapped[List["Detection"]] = relationship(
        "Detection",
        back_populates="media",
        cascade="all, delete-orphan",
    )
    extractions: Mapped[List["Extraction"]] = relationship(
        "Extraction",
        back_populates="media",
        cascade="all, delete-orphan",
    )
    tracking_results: Mapped[List["TrackingResult"]] = relationship(
        "TrackingResult",
        back_populates="media",
        cascade="all, delete-orphan",
    )




class Job(Base):
    """Asynchronous background jobs aligned strictly with Neon jobs schema."""

    __tablename__ = "jobs"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer,
        server_default=FetchedValue(),
        nullable=True,
        doc="Sequential display serial number",
    )

    id: Mapped[uuid.UUID] = mapped_column(
        "job_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (job_id)",
    )

    inspection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    job_type: Mapped[str] = mapped_column(
        String(50),
        default="inspection_ingestion",
        nullable=False,
        doc="Job type",
    )

    status: Mapped[str] = mapped_column(
        String(50),
        default="queued",
        nullable=False,
        index=True,
        doc="Job status: queued | processing | completed | failed",
    )

    progress: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        doc="Progress indicator percentage (0 - 100)",
    )

    result_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "result",
        JSON,
        nullable=True,
        doc="Structured result payload and current stage",
    )

    error_message: Mapped[Optional[str]] = mapped_column(
        "error",
        Text,
        nullable=True,
        doc="Error message on job failure",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="Job processing start timestamp",
    )

    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        doc="Job completion timestamp",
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

        initial_stage = kwargs.pop("current_stage", None)

        super().__init__(**kwargs)

        if initial_stage is not None:
            self.current_stage = initial_stage

    @property
    def job_id(self) -> uuid.UUID:
        return self.id

    @property
    def current_stage(self) -> Optional[str]:
        if isinstance(self.result_payload, dict):
            stage = self.result_payload.get("stage")
            if stage is not None:
                return str(stage)

        return self.status

    @current_stage.setter
    def current_stage(self, value: Optional[str]) -> None:
        payload = dict(self.result_payload or {})

        if value is None:
            payload.pop("stage", None)
        else:
            payload["stage"] = str(value)

        self.result_payload = payload

    inspection: Mapped[Optional["Inspection"]] = relationship(
        "Inspection",
        back_populates="jobs",
    )
