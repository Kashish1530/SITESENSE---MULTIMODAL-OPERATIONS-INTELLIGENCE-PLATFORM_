from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field


class TraceSpanItem(BaseModel):
    span_id: str
    parent_span_id: Optional[str] = None
    trace_id: str
    service: str
    name: str
    start_offset_ms: float = 0.0
    duration_ms: float = 0.0
    status: str = "ok"
    error: Optional[str] = None
    attributes: Dict[str, Any] = Field(default_factory=dict)


class RequestTraceSummary(BaseModel):
    trace_id: str
    request_id: Optional[str] = None
    agent_run_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    root_name: str
    method: Optional[str] = None
    path: Optional[str] = None
    status_code: Optional[int] = None
    status: str = "ok"
    total_duration_ms: float = 0.0
    span_count: int = 0
    error: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class RequestTraceDetail(RequestTraceSummary):
    spans: List[TraceSpanItem] = Field(default_factory=list)
