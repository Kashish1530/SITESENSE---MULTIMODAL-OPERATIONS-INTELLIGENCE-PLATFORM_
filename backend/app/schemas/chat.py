from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field


class CitationItem(BaseModel):
    source_file: Optional[str] = Field(default=None, description="Source policy or manual filename")
    page: Optional[int] = Field(default=None, description="Page number")
    clause: Optional[str] = Field(default=None, description="Policy clause reference")
    excerpt: Optional[str] = Field(default=None, description="Quoted policy text")


class ChatSessionCreate(BaseModel):
    title: Optional[str] = Field(default="New Conversation", description="Session title")
    site_id: Optional[uuid.UUID] = Field(default=None, description="Optional site context")


class ChatSessionResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    site_id: Optional[uuid.UUID] = None
    title: str
    message_count: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    summary: Optional[str] = None
    summary_status: str = "pending"

    model_config = ConfigDict(from_attributes=True)


class ChatAttachmentItem(BaseModel):
    id: Optional[str] = None
    name: str
    type: str = Field(..., description="image | video | pdf | excel | doc")
    size: Optional[int] = None
    preview_url: Optional[str] = None
    storage_path: Optional[str] = None
    mime_type: Optional[str] = None


class ChatAttachmentUploadResponse(BaseModel):
    id: str
    name: str
    type: str
    mime_type: str
    size: int
    path: str
    download_url: str


class ChatMessageCreate(BaseModel):
    content: Optional[str] = Field(default="", description="Message prompt content")
    attached_media_id: Optional[uuid.UUID] = Field(default=None, description="Optional single media attachment")
    attached_media_ids: Optional[List[uuid.UUID]] = Field(default=None, description="Optional list of media attachment IDs")
    attachments: Optional[List[ChatAttachmentItem]] = Field(default=None, description="Multimodal attachments (photos, videos, PDFs, Excel sheets)")


class ChatMessageResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    role: str = Field(..., description="Message author role: user | assistant | system")
    content: str
    attached_media_id: Optional[uuid.UUID] = None
    attachment_metadata: Optional[List[Dict[str, Any]]] = None
    citations: Optional[List[Dict[str, Any]]] = None
    created_at: Optional[datetime] = None
    audit_run_id: Optional[uuid.UUID] = None
    route: Optional[str] = None
    total_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    latency_ms: Optional[float] = None
    memory_used: bool = False
    memory_type: Optional[str] = None
    tools_called: Optional[List[Dict[str, Any]]] = None
    trace_id: Optional[str] = None
    trace_spans: List[Dict[str, Any]] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class AgentToolCallAuditItem(BaseModel):
    id: uuid.UUID
    tool_name: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[Dict[str, Any]] = None
    status: str = "success"
    latency_ms: float = 0.0
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class AgentRunAuditResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    session_id: Optional[uuid.UUID] = None
    question: str
    route: str = "multimodal"
    status: str = "completed"
    output: Optional[str] = None
    total_tokens: int = 0
    estimated_cost_usd: Optional[float] = None
    latency_ms: float = 0.0
    memory_used: bool = False
    memory_type: Optional[str] = None
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    tool_count: int = 0
    tool_calls: List[AgentToolCallAuditItem] = Field(default_factory=list)
    trace_id: Optional[str] = None
    trace_spans: List[Dict[str, Any]] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ChatQueryResponse(BaseModel):
    session_id: uuid.UUID
    user_message: ChatMessageResponse
    assistant_message: ChatMessageResponse
    route: str = Field(default="multimodal", description="Routing decision: vision | policy | database | multimodal | direct")
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    audit_run_id: Optional[uuid.UUID] = None
    total_tokens: int = 0
    estimated_cost_usd: Optional[float] = None
    latency_ms: float = 0.0
    tools_called: List[Dict[str, Any]] = Field(default_factory=list)
    trace_id: Optional[str] = None
    trace_spans: List[Dict[str, Any]] = Field(default_factory=list)


class MultimodalVQAResponse(BaseModel):
    question: str
    answer: str
    vlm_used: bool
    vision_provider: str
    compliance_verdict: str = Field(default="INFO", description="ACCEPTABLE | VIOLATION | NEEDS_POLICY | INFO")
    image_metadata: Dict[str, Any] = Field(default_factory=dict)
    visual_detections: List[Dict[str, Any]] = Field(default_factory=list)
    obstacle_classification: Optional[Dict[str, Any]] = None
    policy_citations: List[Dict[str, Any]] = Field(default_factory=list)
    trace_id: Optional[str] = None
