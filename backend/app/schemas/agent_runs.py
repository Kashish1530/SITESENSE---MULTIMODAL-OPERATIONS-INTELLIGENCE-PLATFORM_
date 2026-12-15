"""Pydantic contracts for agent execution traces (M7.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field


class AgentToolCallItem(BaseModel):
    id: uuid.UUID
    step_index: Optional[int] = Field(default=None, description="Execution order within the run")
    tool_name: str
    status: str = Field(description="success | failure | blocked")
    arguments: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[Any] = None
    latency_ms: Optional[float] = None
    created_at: Optional[datetime] = None


class AgentRunSummary(BaseModel):
    id: uuid.UUID
    status: str
    route: Optional[str] = None
    user_id: Optional[uuid.UUID] = None
    user_name: Optional[str] = None
    session_id: Optional[uuid.UUID] = None
    site_id: Optional[uuid.UUID] = None
    site_name: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None
    latency_ms: Optional[float] = None
    total_tokens: Optional[int] = None
    token_source: Optional[str] = Field(default=None, description="provider | estimated | unavailable")
    cost_usd: Optional[float] = None
    cost_source: Optional[str] = Field(default=None, description="calculated | unavailable")
    memory_used: bool = False
    memory_type: Optional[str] = None
    tool_call_count: int = 0
    error: Optional[str] = None


class AgentRunDetail(AgentRunSummary):
    input: str
    output: Optional[str] = None
    error_code: Optional[str] = None


class AgentRunStats(BaseModel):
    window_days: int
    total_runs: int
    completed_runs: int
    failed_runs: int
    blocked_runs: int
    success_rate: Optional[float] = Field(
        default=None, description="completed / total; null when no runs exist"
    )
    latency_sample_size: int
    avg_latency_ms: Optional[float] = None
    p50_latency_ms: Optional[float] = None
    p95_latency_ms: Optional[float] = None
    latency_percentiles_available: bool = False
    tokens_total: Optional[int] = None
    token_reported_runs: int = 0
    cost_total: Optional[float] = None
    cost_available: bool = False
    notes: List[str] = Field(default_factory=list)
