import uuid
from datetime import datetime, date
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
    Date,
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
from pgvector.sqlalchemy import Vector
from app.models.base import Base, UUIDMixin

if TYPE_CHECKING:
    from app.models.inspections_media import Inspection, Media
    from app.models.users_sites import Company, Site, User
    from app.models.agent_review import Ticket


class Policy(Base):
    """Company policies aligned strictly with Neon policies schema."""

    __tablename__ = "policies"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "policy_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (policy_id)",
    )
    title: Mapped[str] = mapped_column(
        String(255), index=True, nullable=False, doc="Policy document title"
    )
    version: Mapped[str] = mapped_column(
        String(50), nullable=False, doc="Document version (e.g., 'v2026.1')"
    )
    source_file: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Original document filename or path"
    )
    file_path: Mapped[Optional[str]] = mapped_column(
        String(1024), nullable=True, doc="Storage path to external policy document"
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    effective_date: Mapped[Optional[date]] = mapped_column(
        Date, nullable=True, doc="Date the policy became effective"
    )
    status: Mapped[str] = mapped_column(
        String(50), default="active", server_default="active", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
        doc="Soft-delete flag; False excludes policy from listings and AI retrieval",
    )
    admin_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        doc="Display name of the administrator who uploaded this policy",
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
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.company_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Owning tenant company UUID; NULL means unassigned/global policy",
    )
    admin_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
        doc="Name of the admin who uploaded this policy document",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "policy_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("policy_id")
        else:
            kwargs.pop("policy_id", None)
        super().__init__(**kwargs)

    @property
    def policy_id(self) -> uuid.UUID:
        return self.id

    # Relationships
    company: Mapped[Optional["Company"]] = relationship("Company")
    chunks: Mapped[List["PolicyChunk"]] = relationship(
        "PolicyChunk", back_populates="policy", cascade="all, delete-orphan"
    )
    rules: Mapped[List["Rule"]] = relationship(
        "Rule", back_populates="policy"
    )


class PolicyChunk(Base):
    """Chunked passages aligned strictly with Neon policy_chunks schema."""

    __tablename__ = "policy_chunks"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "policy_chunk_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (policy_chunk_id)",
    )
    chunk_index: Mapped[int] = mapped_column(
        Integer, nullable=False, doc="Zero-indexed chunk sequence order"
    )
    retrieval_score: Mapped[Optional[float]] = mapped_column(
        Float, default=1.0, nullable=True, doc="Baseline retrieval relevance score"
    )
    content: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Extracted chunk text passage"
    )
    page_number: Mapped[int] = mapped_column(
        Integer, nullable=False, doc="Source page number in policy document"
    )
    section_heading: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Section heading hierarchy"
    )
    embedding: Mapped[Optional[List[float]]] = mapped_column(
        "embeddings",
        Vector(384),
        nullable=True,
        doc="Normalized 384-dimensional sentence-transformer embedding",
    )
    embedding_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True, doc="Vector store reference ID"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    # Foreign key at end of table
    policy_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("policies.policy_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "policy_chunk_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("policy_chunk_id")
        else:
            kwargs.pop("policy_chunk_id", None)
        if "embeddings" in kwargs and "embedding" not in kwargs:
            kwargs["embedding"] = kwargs.pop("embeddings")
        self._transient_metadata = kwargs.pop("metadata_json", None)
        super().__init__(**kwargs)

    @property
    def policy_chunk_id(self) -> uuid.UUID:
        return self.id

    @property
    def metadata_json(self) -> Optional[Dict[str, Any]]:
        if getattr(self, "_transient_metadata", None) is not None:
            return self._transient_metadata
        return {
            "page_number": self.page_number,
            "section_heading": self.section_heading,
            "retrieval_score": self.retrieval_score,
        }

    @metadata_json.setter
    def metadata_json(self, value: Optional[Dict[str, Any]]) -> None:
        self._transient_metadata = value

    # Relationships
    policy: Mapped["Policy"] = relationship("Policy", back_populates="chunks")


class Extraction(Base):
    """Structured fields extracted from documents (delivery notes, permits, invoices)."""

    __tablename__ = "extractions"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
    )
    field_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
        doc="Extracted field name (e.g. delivery_note_no, permit_expiry, vendor)",
    )
    value: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Extracted string/serialized value"
    )
    value_type: Mapped[str] = mapped_column(
        String(50), default="string", server_default="string", nullable=True
    )
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Extraction confidence score (0.0 - 1.0)"
    )
    status: Mapped[str] = mapped_column(
        String(50), default="pending_review", server_default="pending_review", nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        doc="Creation timestamp in UTC",
    )
    # Foreign keys at end of table
    media_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="Reviewer user ID if manually verified or corrected",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "extracted_value" in kwargs and "value" not in kwargs:
            kwargs["value"] = kwargs.pop("extracted_value")
        super().__init__(**kwargs)

    @property
    def extracted_value(self) -> str:
        return self.value

    @extracted_value.setter
    def extracted_value(self, val: str) -> None:
        self.value = val

    # Relationships
    media: Mapped["Media"] = relationship("Media", back_populates="extractions")
    reviewer: Mapped[Optional["User"]] = relationship("User", foreign_keys=[reviewed_by])


class Rule(Base):
    """Machine-readable compliance rules aligned strictly with Neon rules schema."""

    __tablename__ = "rules"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "rules_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (rules_id)",
    )
    name: Mapped[str] = mapped_column(
        "rule_name", String(255), unique=True, nullable=False, doc="Rule identifier name"
    )
    description: Mapped[str] = mapped_column(
        Text, nullable=False, doc="Human-readable rule explanation"
    )
    rule_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        doc="Type: required_object | forbidden_object | count_threshold | clear_zone | dwell_time | document_match",
    )
    parameters: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        doc="Rule parameters (JSONB in Postgres)",
    )
    policy_ref: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Authoritative policy clause reference",
    )
    severity: Mapped[str] = mapped_column(
        String(50), default="high", server_default="high", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    # Foreign key at end of table
    policy_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("policies.policy_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "rules_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("rules_id")
        else:
            kwargs.pop("rules_id", None)
        if "rule_name" in kwargs and "name" not in kwargs:
            kwargs["name"] = kwargs.pop("rule_name")
        super().__init__(**kwargs)

    @property
    def rules_id(self) -> uuid.UUID:
        return self.id

    @property
    def rule_name(self) -> str:
        return self.name

    # Relationships
    policy: Mapped[Optional["Policy"]] = relationship("Policy", back_populates="rules")
    findings: Mapped[List["Finding"]] = relationship(
        "Finding", back_populates="rule"
    )


class Finding(Base):
    """Compliance evaluation findings aligned strictly with Neon findings schema."""

    __tablename__ = "findings"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "findings_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (findings_id)",
    )
    title: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, doc="Finding headline summary"
    )
    reasoning: Mapped[Optional[str]] = mapped_column(
        "description", Text, nullable=True, doc="Explanation for the pass/fail determination"
    )
    severity: Mapped[str] = mapped_column(
        String(50), default="medium", server_default="medium", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Compliance outcome: pass | fail | review",
    )
    evidence_ids: Mapped[List[str]] = mapped_column(
        "evidence_reference",
        JSON,
        nullable=False,
        doc="List of UUID strings pointing to detection, media, or extraction evidence",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    # Foreign keys at end of table
    inspection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("inspections.inspection_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site reporting & access control",
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("rules.rules_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    media_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "findings_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("findings_id")
        else:
            kwargs.pop("findings_id", None)
        if "description" in kwargs and "reasoning" not in kwargs:
            kwargs["reasoning"] = kwargs.pop("description")
        if "evidence_reference" in kwargs and "evidence_ids" not in kwargs:
            kwargs["evidence_ids"] = kwargs.pop("evidence_reference")
        if "title" not in kwargs:
            sev = str(kwargs.get("severity") or "medium").title()
            kwargs["title"] = f"Safety Compliance Finding ({sev})"
        super().__init__(**kwargs)

    @property
    def findings_id(self) -> uuid.UUID:
        return self.id

    @property
    def description(self) -> Optional[str]:
        return self.reasoning

    # Relationships
    inspection: Mapped["Inspection"] = relationship("Inspection", back_populates="findings")
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="findings", foreign_keys=[site_id]
    )
    rule: Mapped["Rule"] = relationship("Rule", back_populates="findings")
    tickets: Mapped[List["Ticket"]] = relationship(
        "Ticket", back_populates="finding"
    )
