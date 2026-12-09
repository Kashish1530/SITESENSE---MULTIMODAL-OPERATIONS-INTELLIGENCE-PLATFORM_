import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
    DateTime,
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
from app.models.base import Base, ist_now

JSONVariant = JSON().with_variant(JSONB(), "postgresql")

if TYPE_CHECKING:
    from app.models.inspections_media import Media
    from app.models.users_sites import Site


class Detection(Base):
    """Object detection result produced by Computer Vision YOLO models.
    Coordinates are stored strictly as [x1, y1, x2, y2] in absolute pixel coordinates.
    """

    __tablename__ = "detections"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
    )
    class_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Detected object class (person, safety_helmet, fire_extinguisher, pallet, etc.)",
    )
    bbox: Mapped[List[float]] = mapped_column(
        JSON,
        nullable=False,
        doc="Bounding box [x1, y1, x2, y2] in absolute pixel coordinates of original image",
    )
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Detector model confidence score (0.0 - 1.0)"
    )
    zone: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, doc="Name of the spatial zone this detection falls within"
    )
    frame_no: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, doc="Frame index if detected from video media"
    )
    track_id: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, doc="Track ID if tracking is active"
    )
    model_version: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, doc="Model version string"
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "metadata", JSON, nullable=True, doc="OCR text or extra detection metadata"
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
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site query & isolation",
    )

    # Relationships
    media: Mapped["Media"] = relationship("Media", back_populates="detections")
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="detections", foreign_keys=[site_id]
    )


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
