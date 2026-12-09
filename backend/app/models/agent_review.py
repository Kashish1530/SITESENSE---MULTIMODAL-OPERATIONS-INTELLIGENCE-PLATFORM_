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
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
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
    agent_runs: Mapped[List["AgentRun"]] = relationship(
        "AgentRun", back_populates="session"
    )


class ChatMessage(Base):
    """Conversational turns aligned strictly with Neon chat_messages schema."""

    __tablename__ = "chat_messages"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "message_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (message_id)",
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
    rag_used: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    confidence_score: Mapped[Optional[float]] = mapped_column(
        Float, default=0.90, nullable=True
    )
    final_agent_reply: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Final synthesized agent answer"
    )
    intent_label: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )
    risk_level: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )
    safety_action: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    citations: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        doc="Grounded citations JSON with file_type (safety_handbook, company_policy, notes, etc.)",
    )
    # Foreign keys at end of table
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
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
        if "message_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("message_id")
        else:
            kwargs.pop("message_id", None)
        role_arg = kwargs.pop("role", None)
        content_arg = kwargs.pop("content", None)
        self._transient_role = role_arg
        self._transient_content = content_arg
        self._transient_attachment_metadata = kwargs.pop("attachment_metadata", None)
        if role_arg == "user" and content_arg and "user_message" not in kwargs:
            kwargs["user_message"] = content_arg
        elif role_arg in ("assistant", "system") and content_arg and "assistant_response" not in kwargs:
            kwargs["assistant_response"] = content_arg
            kwargs.setdefault("final_agent_reply", content_arg)
        super().__init__(**kwargs)

    @property
    def message_id(self) -> uuid.UUID:
        return self.id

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
        return self.assistant_response or self.final_agent_reply or self.user_message or ""

    @property
    def attachment_metadata(self) -> Optional[List[Dict[str, Any]]]:
        return getattr(self, "_transient_attachment_metadata", None)

    @attachment_metadata.setter
    def attachment_metadata(self, value: Optional[List[Dict[str, Any]]]) -> None:
        self._transient_attachment_metadata = value

    # Relationships
    session: Mapped["ChatSession"] = relationship("ChatSession", back_populates="messages")
    attached_media: Mapped[Optional["Media"]] = relationship("Media")


class AgentRun(Base):
    """Audit log and execution metrics aligned strictly with Neon agent_runs schema."""

    __tablename__ = "agent_runs"

    serial_no: Mapped[Optional[int]] = mapped_column(
        Integer, server_default=FetchedValue(), nullable=True, doc="Sequential display serial number"
    )
    id: Mapped[uuid.UUID] = mapped_column(
        "agent_runs_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (agent_runs_id)",
    )
    status: Mapped[str] = mapped_column(
        String(50), default="completed", server_default="completed", nullable=False
    )
    question: Mapped[str] = mapped_column(
        "input", Text, nullable=False, doc="User prompt or run input"
    )
    route: Mapped[Optional[str]] = mapped_column(
        String(50), default="multimodal", server_default="multimodal", nullable=True, doc="Query router classification"
    )
    total_tokens: Mapped[Optional[int]] = mapped_column(
        Integer, default=0, server_default="0", nullable=True, doc="Total LLM tokens consumed"
    )
    estimated_cost_usd: Mapped[Optional[float]] = mapped_column(
        Float, default=0.0, server_default="0.0", nullable=True, doc="Estimated USD run cost"
    )
    latency_ms: Mapped[Optional[float]] = mapped_column(
        Float, default=0.0, server_default="0.0", nullable=True, doc="End-to-end execution latency in milliseconds"
    )
    output: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Agent response or run output summary"
    )
    created_at: Mapped[datetime] = mapped_column(
        "started_at", DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    # Foreign keys at end of table
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "agent_runs_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("agent_runs_id")
        else:
            kwargs.pop("agent_runs_id", None)
        if "input" in kwargs and "question" not in kwargs:
            kwargs["question"] = kwargs.pop("input")
        if "started_at" in kwargs and "created_at" not in kwargs:
            kwargs["created_at"] = kwargs.pop("started_at")
        if "tokens" in kwargs and "total_tokens" not in kwargs:
            kwargs["total_tokens"] = kwargs.pop("tokens")
        else:
            kwargs.pop("tokens", None)
        if "cost" in kwargs and "estimated_cost_usd" not in kwargs:
            kwargs["estimated_cost_usd"] = kwargs.pop("cost")
        else:
            kwargs.pop("cost", None)
        if "latency" in kwargs and "latency_ms" not in kwargs:
            lat_val = float(kwargs.pop("latency") or 0.0)
            kwargs["latency_ms"] = round(lat_val * 1000.0, 2) if lat_val < 120.0 else round(lat_val, 2)
        else:
            kwargs.pop("latency", None)
        kwargs.setdefault("route", "multimodal")
        kwargs.setdefault("total_tokens", 0)
        kwargs.setdefault("estimated_cost_usd", 0.0)
        kwargs.setdefault("latency_ms", 0.0)
        self._transient_tools_called = kwargs.pop("tools_called", None)
        if "completed_at" not in kwargs:
            kwargs["completed_at"] = datetime.utcnow()
        super().__init__(**kwargs)

    @property
    def agent_runs_id(self) -> uuid.UUID:
        return self.id

    @property
    def input(self) -> str:
        return self.question

    @property
    def started_at(self) -> datetime:
        return self.created_at

    @property
    def tools_called(self) -> List[Dict[str, Any]]:
        explicit = getattr(self, "_transient_tools_called", None)
        if explicit is not None:
            return explicit
        return [
            {
                "tool": tc.tool_name,
                "name": tc.tool_name,
                "arguments": tc.tool_args,
                "result": tc.tool_result,
                "status": tc.status,
                "latency_ms": tc.latency_ms,
                "created_at": tc.created_at.isoformat() if tc.created_at else None,
            }
            for tc in (self.tool_calls or [])
        ]

    @property
    def tokens(self) -> int:
        if self.total_tokens is not None:
            return int(self.total_tokens)
        return (len(self.question or "") + len(self.output or "")) // 4

    @property
    def cost(self) -> float:
        if self.estimated_cost_usd is not None:
            return float(self.estimated_cost_usd)
        return 0.0

    @property
    def latency(self) -> float:
        if self.latency_ms is not None and self.latency_ms > 0:
            return float(self.latency_ms)
        if self.completed_at and self.created_at:
            return round(max(0.0, (self.completed_at - self.created_at).total_seconds() * 1000.0), 1)
        return 0.0

    # Relationships
    session: Mapped[Optional["ChatSession"]] = relationship("ChatSession", back_populates="agent_runs")
    tool_calls: Mapped[List["AgentToolCall"]] = relationship(
        "AgentToolCall", back_populates="agent_run", cascade="all, delete-orphan"
    )


class AgentToolCall(Base):
    """Step-by-step trace of tool invocations aligned strictly with Neon agent_tool_calls schema."""

    __tablename__ = "agent_tool_calls"

    id: Mapped[uuid.UUID] = mapped_column(
        "agent_tool_calls_id",
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Primary UUID identifier (agent_tool_calls_id)",
    )
    tool_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        doc="Invoked tool (e.g. search_policies, analyse_media, query_database, raise_ticket)",
    )
    tool_args: Mapped[Dict[str, Any]] = mapped_column(
        "arguments", JSON, nullable=False, doc="Arguments supplied to the tool"
    )
    tool_result: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        "result", JSON, nullable=True, doc="Structured result returned by the tool"
    )
    status: Mapped[str] = mapped_column(
        String(50), default="success", server_default="success", nullable=False
    )
    latency_ms: Mapped[Optional[float]] = mapped_column(
        Float, default=0.0, server_default="0.0", nullable=True, doc="Tool call duration in milliseconds"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    # Foreign key at end of table
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_runs.agent_runs_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    def __init__(self, **kwargs: Any) -> None:
        if "agent_tool_calls_id" in kwargs and "id" not in kwargs:
            kwargs["id"] = kwargs.pop("agent_tool_calls_id")
        else:
            kwargs.pop("agent_tool_calls_id", None)
        if "arguments" in kwargs and "tool_args" not in kwargs:
            kwargs["tool_args"] = kwargs.pop("arguments")
        if "result" in kwargs and "tool_result" not in kwargs:
            kwargs["tool_result"] = kwargs.pop("result")
        is_err = kwargs.pop("is_error", None)
        if is_err is not None and "status" not in kwargs:
            kwargs["status"] = "failure" if is_err else "success"
        kwargs.setdefault("latency_ms", 0.0)
        super().__init__(**kwargs)

    @property
    def agent_tool_calls_id(self) -> uuid.UUID:
        return self.id

    @property
    def arguments(self) -> Dict[str, Any]:
        return self.tool_args

    @property
    def result(self) -> Optional[Dict[str, Any]]:
        return self.tool_result

    @property
    def is_error(self) -> bool:
        return (self.status or "").lower() in ("error", "failure", "failed")

    # Relationships
    agent_run: Mapped["AgentRun"] = relationship("AgentRun", back_populates="tool_calls")


class Review(Base):
    """Human review actions over low-confidence extractions, detections, or findings."""

    __tablename__ = "reviews"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
        doc="Unique UUID primary key",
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
