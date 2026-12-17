import uuid
from datetime import datetime, timedelta, timezone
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
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, ist_now

if TYPE_CHECKING:
    from app.models.users_sites import Site, User
    from app.models.inspections_media import Inspection, Media
    from app.models.knowledge_compliance import Finding


class ChatSession(Base):
    """Conversational sessions between users and the agentic system."""

    __tablename__ = "chat_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        "session_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key (session_id)",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False,
        doc="Soft-delete flag; inactive sessions are excluded from active views",
    )
    title: Mapped[str] = mapped_column(
        String(255), default="New Conversation", nullable=False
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
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    summary_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", nullable=False
    )
    # Foreign keys at end of table
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Optional site context for the session",
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="chat_sessions")
    messages: Mapped[List["ChatMessage"]] = relationship(
        "ChatMessage", back_populates="session", cascade="all, delete-orphan"
    )

    def __init__(self, **kwargs: Any) -> None:
        if "session_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("session_id")
        else:
            kwargs.pop("session_id", None)
        super().__init__(**kwargs)

    @property
    def session_id(self) -> uuid.UUID:
        return self.id


class ChatMessage(Base):
    """Conversational turns aligned with the actual chat_messages schema
    (chat_message_id PK, started_at timestamp; see DB information_schema)."""

    __tablename__ = "chat_messages"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "chat_message_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (chat_message_id)",
    )
    user_message: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="User query prompt text"
    )
    assistant_response: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Assistant grounded reply text"
    )
    memory_used: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    memory_type: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        doc="Memory tier used: long_term_memory | short_term_memory | long_term_memory,short_term_memory",
    )
    rag_used: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    confidence_score: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
        doc="Average normalized RAG document retrieval score (NULL when RAG is not used)",
    )
    intent_label: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )
    risk_level: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )
    risk_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    safety_action: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), default=ist_now, server_default="CURRENT_TIMESTAMP", nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    route: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    tool_name: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    result: Mapped[Optional[List[Any]]] = mapped_column(JSON, nullable=True)
    total_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    agent_tool_calls_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    token_source: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    cost_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cost_source: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    citations: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        doc="Grounded citations JSON with file_type (safety_handbook, company_policy, notes, etc.)",
    )
    # Foreign keys at end of table
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_sessions.session_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    attached_media_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media.media_id", ondelete="SET NULL"),
        nullable=True,
        doc="Optional attached image/video/doc media_id",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "chat_message_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("chat_message_id")
        else:
            kwargs.pop("chat_message_id", None)
        if "created_at" in kwargs:
            created_arg = kwargs.pop("created_at")
            if "started_at" not in kwargs and created_arg is not None:
                kwargs["started_at"] = created_arg
        if "estimated_cost_usd" in kwargs:
            est_cost = kwargs.pop("estimated_cost_usd")
            if "cost_usd" not in kwargs and est_cost is not None:
                kwargs["cost_usd"] = est_cost
        if "agent_run_latency_ms" in kwargs:
            run_lat = kwargs.pop("agent_run_latency_ms")
            if "total_latency_ms" not in kwargs and run_lat is not None:
                kwargs["total_latency_ms"] = run_lat
        kwargs.pop("error", None)
        kwargs.pop("is_active", None)
        role_arg = kwargs.pop("role", None)
        content_arg = kwargs.pop("content", None)
        self._transient_role = role_arg
        self._transient_content = content_arg
        self._transient_attachment_metadata = kwargs.pop("attachment_metadata", None)
        if role_arg == "user" and content_arg and "user_message" not in kwargs:
            kwargs["user_message"] = content_arg
        elif role_arg in ("assistant", "system") and content_arg and "assistant_response" not in kwargs:
            kwargs["assistant_response"] = content_arg
        super().__init__(**kwargs)

    @property
    def chat_message_id(self) -> uuid.UUID:
        return self.id

    @property
    def created_at(self) -> Optional[datetime]:
        return self.started_at

    @property
    def estimated_cost_usd(self) -> Optional[float]:
        return self.cost_usd

    @estimated_cost_usd.setter
    def estimated_cost_usd(self, value: Optional[float]) -> None:
        self.cost_usd = value

    @property
    def agent_run_latency_ms(self) -> Optional[float]:
        return self.total_latency_ms

    @agent_run_latency_ms.setter
    def agent_run_latency_ms(self, value: Optional[float]) -> None:
        self.total_latency_ms = value

    @property
    def status(self) -> str:
        if (self.route or "").lower() == "blocked":
            return "blocked"
        return "completed"

    @property
    def role(self) -> str:
        explicit = getattr(self, "_transient_role", None)
        if explicit:
            return explicit
        if self.assistant_response and not self.user_message:
            return "assistant"
        if self.user_message and not self.assistant_response:
            return "user"
        return "assistant" if self.assistant_response else "user"

    @property
    def content(self) -> str:
        explicit = getattr(self, "_transient_content", None)
        if explicit is not None:
            return explicit
        if self.role == "user":
            return self.user_message or ""
        return self.assistant_response or self.user_message or ""

    @property
    def attachment_metadata(self) -> Optional[List[Dict[str, Any]]]:
        return getattr(self, "_transient_attachment_metadata", None)

    @attachment_metadata.setter
    def attachment_metadata(self, value: Optional[List[Dict[str, Any]]]) -> None:
        self._transient_attachment_metadata = value

    def iter_tool_calls(self) -> List[Dict[str, Any]]:
        """Reconstruct detailed calls, supporting both legacy and structured audit rows."""
        names = self.tool_name if isinstance(self.tool_name, list) else []
        results = self.result if isinstance(self.result, list) else []
        count = max(len(names), len(results))
        calls: List[Dict[str, Any]] = []
        for idx in range(count):
            raw_name = names[idx] if idx < len(names) else None
            t_res = results[idx] if idx < len(results) else None
            if isinstance(t_res, dict) and {
                "tool_name", "arguments", "result"
            }.issubset(t_res):
                call = dict(t_res)
                call.setdefault("id", str(uuid.uuid5(self.id, str(idx + 1))))
                call.setdefault("step_index", idx + 1)
                call.setdefault("tool_name", str(raw_name or "agent_tool"))
                call.setdefault("arguments", {})
                call.setdefault("status", "success")
                call.setdefault("latency_ms", 0.0)
                call.setdefault("created_at", self.completed_at)
                calls.append(call)
                continue

            # Legacy rows stored only tool names and raw results.
            calls.append(
                {
                    "id": str(uuid.uuid5(self.id, str(idx + 1))),
                    "step_index": idx + 1,
                    "tool_name": str(raw_name) if raw_name else "agent_tool",
                    "arguments": {},
                    "result": t_res,
                    "status": "success",
                    "latency_ms": 0.0,
                    "created_at": self.completed_at,
                }
            )
        return calls

    # Relationships
    session: Mapped[Optional["ChatSession"]] = relationship("ChatSession", back_populates="messages")
    attached_media: Mapped[Optional["Media"]] = relationship("Media", foreign_keys=[attached_media_id])


class Review(Base):
    """Human review actions over low-confidence extractions, detections, or findings."""

    __tablename__ = "reviews"

    id: Mapped[uuid.UUID] = mapped_column(
        "id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key (id)",
    )
    item_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
        doc="Target entity type: extraction | detection | finding",
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
        doc="UUID of the reviewed row",
    )
    original_value: Mapped[Dict[str, Any]] = mapped_column(
        JSON, nullable=False, doc="Original model output"
    )
    corrected_value: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="Human corrected value"
    )
    action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        doc="Review action: accepted | corrected | rejected",
    )
    reviewer_notes: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Optional feedback or notes from reviewer"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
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
        doc="Site ownership for multi-site review isolation",
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        doc="ID of human reviewer who made the decision",
    )

    # Relationships
    reviewer: Mapped["User"] = relationship("User", back_populates="reviews")
    inspection: Mapped[Optional["Inspection"]] = relationship(
        "Inspection", foreign_keys=[inspection_id]
    )
    site: Mapped[Optional["Site"]] = relationship(
        "Site", back_populates="reviews", foreign_keys=[site_id]
    )


class Ticket(Base):
    """Remediation tickets aligned strictly with Neon ticket schema."""

    __tablename__ = "ticket"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "ticket_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (ticket_id)",
    )
    title: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, default="", doc="Ticket title"
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, default="", doc="Remediation description"
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="proposed",
        nullable=False,
        index=True,
        doc="Status: proposed | approved | rejected | resolved",
    )
    due_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, doc="Approval timestamp in UTC"
    )
    resolution_notes: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )
    # Foreign keys at end of table
    finding_id: Mapped[uuid.UUID] = mapped_column(
        "findings_id",
        Uuid(as_uuid=True),
        ForeignKey("findings.findings_id", ondelete="CASCADE"),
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
        ForeignKey("sites.site_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
        doc="Site ownership for multi-site review isolation",
    )
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="User who created or triggered ticket creation",
    )
    assigned_to: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="Assigned operations user",
    )
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        doc="Human manager/admin who approved the proposed ticket",
    )

    def __init__(self, **kwargs: Any) -> None:
        if "ticket_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("ticket_id")
        else:
            kwargs.pop("ticket_id", None)
        if "findings_id" in kwargs and "finding_id" not in kwargs:
            kwargs["finding_id"] = kwargs.pop("findings_id")
        self._transient_priority = kwargs.pop("priority", "medium")
        self._transient_proposed_by_agent = kwargs.pop("proposed_by_agent", None)
        if "due_date" not in kwargs:
            kwargs["due_date"] = datetime.now(timezone.utc) + timedelta(days=7)
        super().__init__(**kwargs)

    @property
    def ticket_id(self) -> uuid.UUID:
        return self.id

    @property
    def findings_id(self) -> uuid.UUID:
        return self.finding_id

    @property
    def priority(self) -> str:
        explicit = getattr(self, "_transient_priority", None)
        if explicit:
            return explicit
        txt = f"{self.title or ''} {self.description or ''}".lower()
        return "high" if any(k in txt for k in ("critical", "high", "ppe", "fire")) else "medium"

    @property
    def proposed_by_agent(self) -> bool:
        explicit = getattr(self, "_transient_proposed_by_agent", None)
        if explicit is not None:
            return bool(explicit)
        return self.status == "proposed" or "automated" in (self.description or "").lower()

    # Relationships
    finding: Mapped["Finding"] = relationship("Finding", back_populates="tickets")
    creator: Mapped[Optional["User"]] = relationship("User", foreign_keys=[created_by])
    approver: Mapped[Optional["User"]] = relationship("User", foreign_keys=[approved_by])


class ChatAnalysis(Base):
    """Long-term user conversation summary generated after every 5 active sessions."""

    __tablename__ = "chat_analysis"
    __table_args__ = (
        UniqueConstraint("user_id", "batch_index", name="uq_chat_analysis_user_batch"),
    )

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "analysis_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    batch_index: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False,
        doc="1-based 5-session batch number per user (1=sessions 1..5, 2=sessions 6..10, etc.)",
    )
    session_count: Mapped[int] = mapped_column(
        Integer, default=5, server_default="5", nullable=False,
        doc="Number of user chat sessions aggregated into this row",
    )
    session_ids: Mapped[List[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
        doc="Ordered list of the 5 chat_session UUIDs summarized in this batch",
    )
    site_ids: Mapped[List[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
        doc="Distinct site UUIDs referenced across the sessions in this batch",
    )
    hazard_classes: Mapped[List[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
        doc="Recurring hazard categories and compliance topics discussed in this batch",
    )
    unresolved_topics: Mapped[List[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
        doc="Open or pending follow-up topics requiring verification across sessions",
    )
    user_facts: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        default=dict,
        nullable=False,
        doc="Structured JSON generated solely from sessions data: preferred_language, communication_style, primary_focus, key_user_context",
    )
    user_summary: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Friendly cross-session long-term user memory summary"
    )
    risk_level: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    safety_action: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ist_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ist_now, onupdate=ist_now, nullable=False
    )
    company_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.company_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Tenant company scope for multi-tenant isolation",
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_sessions.session_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Primary/latest chat session linked to this summary batch",
    )
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sites.site_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Primary site linked to this summary batch for Neon/DB inspection",
    )

    session: Mapped[Optional["ChatSession"]] = relationship(
        "ChatSession", foreign_keys=[session_id]
    )
    site: Mapped[Optional["Site"]] = relationship(
        "Site", foreign_keys=[site_id]
    )

    @property
    def summary(self) -> Optional[str]:
        return self.user_summary

    @summary.setter
    def summary(self, value: Optional[str]) -> None:
        self.user_summary = value
