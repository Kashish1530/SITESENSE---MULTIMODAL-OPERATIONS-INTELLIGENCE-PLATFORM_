import uuid
from datetime import datetime, timezone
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from app.models.base import Base, ist_now

JSONVariant = JSON().with_variant(JSONB(), "postgresql")

if TYPE_CHECKING:
    from app.models.agent_review import ChatMessage
    from app.models.inspections_media import Media
    from app.models.users_sites import Site, User


class Detection(Base):
    """Object detection result produced by Computer Vision YOLO models."""

    __tablename__ = "detections"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "detection_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (detection_id)",
    )
    class_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Detected object class (person, safety_helmet, fire_extinguisher, pallet, etc.)",
    )
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Detector model confidence score (0.0 - 1.0)"
    )
    bounding_box: Mapped[Optional[List[float]]] = mapped_column(
        JSONVariant,
        nullable=True,
        doc="Bounding box [x1, y1, x2, y2] coordinates (NULL when unavailable; never [])",
    )
    timestamp_seconds: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0.0",
        nullable=False,
        doc="Media timestamp in seconds (0.0 for static images, elapsed seconds for video frames)",
    )
    zone: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="Name of the spatial zone this detection falls within"
    )
    frame_no: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
        doc="Frame index (0 for images, >=0 for video media)",
    )
    track_id: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
        doc="Per-object track index (1..N for images/videos, 0 fallback)",
    )
    model_version: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Model version string"
    )
    summary: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Single consolidated summary of all detections for this media/message"
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "metadata", JSON, nullable=True, doc="OCR text or extra detection metadata"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
        doc="Timestamp in UTC",
    )
    # Foreign keys at end of table
    media_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site query & isolation",
    )
    message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_messages.chat_message_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Originating chat_messages.chat_message_id when detected from a chat upload",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="User who uploaded the media for detection",
    )

    # Relationships
    media: Mapped["Media"] = relationship("Media", back_populates="detections")
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="detections", foreign_keys=[site_id]
    )
    chat_message: Mapped[Optional["ChatMessage"]] = relationship(
        "ChatMessage", foreign_keys=[message_id]
    )
    user: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys=[user_id]
    )

    _REDUNDANT_META_KEYS = frozenset({
        "bbox",
        "frame_no",
        "track_id",
        "timestamp_sec",
        "timestamp_seconds",
        "zone_matched",
    })

    @classmethod
    def _clean_metadata(cls, value: Any) -> Optional[Dict[str, Any]]:
        """Remove fields already stored as first-class columns on detections."""
        if not isinstance(value, dict):
            return value
        return {k: v for k, v in value.items() if k not in cls._REDUNDANT_META_KEYS}

    @staticmethod
    def _normalize_bbox_value(value: Any) -> Optional[List[float]]:
        """Accept only valid 4-element [x1, y1, x2, y2] boxes; convert [] or invalid values to None."""
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            return [round(float(v), 2) for v in value]
        except (TypeError, ValueError):
            return None

    def __init__(self, **kwargs: Any) -> None:
        if "detection_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("detection_id")
        else:
            kwargs.pop("detection_id", None)
        if "detections_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("detections_id")
        else:
            kwargs.pop("detections_id", None)
        if "bbox" in kwargs and "bounding_box" not in kwargs:
            kwargs["bounding_box"] = kwargs.pop("bbox")
        else:
            kwargs.pop("bbox", None)
        if "timestamp_sec" in kwargs and "timestamp_seconds" not in kwargs:
            kwargs["timestamp_seconds"] = kwargs.pop("timestamp_sec")
        else:
            kwargs.pop("timestamp_sec", None)

        if "bounding_box" not in kwargs and isinstance(kwargs.get("metadata_json"), dict):
            meta_bbox = kwargs["metadata_json"].get("bbox")
            if meta_bbox is not None:
                kwargs["bounding_box"] = meta_bbox
        if "bounding_box" in kwargs:
            kwargs["bounding_box"] = self._normalize_bbox_value(kwargs["bounding_box"])
        kwargs["frame_no"] = int(kwargs["frame_no"]) if kwargs.get("frame_no") is not None else 0
        kwargs["track_id"] = int(kwargs["track_id"]) if kwargs.get("track_id") is not None else 0
        raw_ts = kwargs.get("timestamp_seconds")
        if raw_ts is None and isinstance(kwargs.get("metadata_json"), dict):
            meta_in = kwargs["metadata_json"]
            raw_ts = meta_in.get("timestamp_seconds")
            if raw_ts is None:
                raw_ts = meta_in.get("timestamp_sec")
        kwargs["timestamp_seconds"] = round(float(raw_ts), 2) if raw_ts is not None else 0.0
        if "metadata_json" in kwargs:
            kwargs["metadata_json"] = self._clean_metadata(kwargs["metadata_json"])
        super().__init__(**kwargs)

    @validates("bounding_box")
    def _validate_bounding_box(self, _key: str, value: Any) -> Optional[List[float]]:
        return self._normalize_bbox_value(value)

    @validates("frame_no", "track_id")
    def _validate_non_null_int(self, _key: str, value: Any) -> int:
        return int(value) if value is not None else 0

    @validates("timestamp_seconds")
    def _validate_timestamp_seconds(self, _key: str, value: Any) -> float:
        return round(float(value), 2) if value is not None else 0.0

    @validates("metadata_json")
    def _validate_metadata_json(self, _key: str, value: Any) -> Optional[Dict[str, Any]]:
        return self._clean_metadata(value)

    @property
    def detection_id(self) -> uuid.UUID:
        return self.id

    @property
    def bbox(self) -> Optional[List[float]]:
        return self.bounding_box

    @bbox.setter
    def bbox(self, value: Optional[List[float]]) -> None:
        self.bounding_box = self._normalize_bbox_value(value)


class TrackingResult(Base):
    """Temporal tracking metrics for video objects across frames."""

    __tablename__ = "tracking_results"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
    )
    track_id: Mapped[int] = mapped_column(
        Integer, nullable=False, index=True, doc="Unique track ID in the video"
    )
    class_name: Mapped[str] = mapped_column(
        String(100), nullable=False, doc="Object class tracked"
    )
    start_frame: Mapped[int] = mapped_column(
        Integer, nullable=False, doc="Initial frame where track appeared"
    )
    end_frame: Mapped[int] = mapped_column(
        Integer, nullable=False, doc="Last frame where track appeared"
    )
    dwell_time_seconds: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Total duration object spent in camera view or zone"
    )
    trajectory: Mapped[Optional[List[Any]]] = mapped_column(
        JSON, nullable=True, doc="Centroid coordinates [[x, y, frame], ...] over time"
    )
    counting_line_crossed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, doc="Flag whether counting line was crossed"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    # Foreign keys at end of table
    media_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site query & isolation",
    )

    # Relationships
    media: Mapped["Media"] = relationship("Media", back_populates="tracking_results")


class ZoneConfig(Base):
    """Spatial zones and counting lines defined per site or camera for compliance evaluation."""

    __tablename__ = "zone_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
    )
    camera_id: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="Optional camera identifier"
    )
    name: Mapped[str] = mapped_column(
        String(150), nullable=False, doc="Zone name (e.g., 'Emergency Exit Walkway A')"
    )
    zone_type: Mapped[str] = mapped_column(
        String(50),
        default="polygon",
        nullable=False,
        doc="Zone shape type: polygon | counting_line",
    )
    coordinates: Mapped[List[Any]] = mapped_column(
        JSON,
        nullable=False,
        doc="Array of points [[x, y], ...] defining the polygon or line vertices",
    )
    applicable_classes: Mapped[List[str]] = mapped_column(
        JSON,
        nullable=False,
        doc="List of classes this zone evaluates (e.g. ['pallet', 'spill', 'person'])",
    )
    rules_config: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        doc="Zone parameters: clear_required, max_dwell_time_seconds, directional crossing",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, doc="Active status"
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
    # Foreign key at end of table
    site_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Relationships
    site: Mapped["Site"] = relationship("Site", back_populates="zone_configs")


class ObstacleClassification(Base):
    """Scene-level binary obstacle classification result produced by ResNet-50 (obstacles vs no_obstacles)."""

    __tablename__ = "obstacle_classifications"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
    )
    predicted_class: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Predicted class: obstacles | no_obstacles",
    )
    is_obstacle: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        index=True,
        doc="True when predicted_class == 'obstacles'",
    )
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Predicted class probability (0.0 - 1.0)"
    )
    probabilities: Mapped[Dict[str, float]] = mapped_column(
        JSONVariant,
        nullable=False,
        doc="Per-class probability map {'no_obstacles': p0, 'obstacles': p1}",
    )
    frame_no: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, doc="Frame index if classified from sampled video frames"
    )
    model_version: Mapped[str] = mapped_column(
        String(100), nullable=False, default="resnet50_obstacle_v1", doc="Classifier model version"
    )
    json_path: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Relative storage/MinIO path to saved classification JSON"
    )
    inference_time_ms: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Classifier inference latency in milliseconds"
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "metadata", JSONVariant, nullable=True, doc="Additional classification context"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Timestamp in UTC",
    )
    # Foreign keys at end of table
    media_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    inspection_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Relationships
    media: Mapped["Media"] = relationship("Media", back_populates="classifications")
