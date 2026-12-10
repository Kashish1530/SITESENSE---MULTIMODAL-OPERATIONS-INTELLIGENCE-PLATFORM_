"""Authenticated agent execution trace endpoints (M7.3 / M7.4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager
from app.models.users_sites import User
from app.schemas.agent_runs import (
    AgentRunDetail,
    AgentRunStats,
    AgentRunSummary,
    AgentToolCallItem,
)
from app.schemas.common import PaginatedResponse
from app.services.agent_run_service import AgentRunService

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[AgentRunSummary],
    summary="List Agent Executions",
    description=(
        "Returns agent executions visible to the caller. Results are scoped by "
        "role: admins see all runs, managers/supervisors see all sites, reviewers "
        "see their own plus member-site runs, and field users see only their own."
    ),
)
def list_agent_runs(
    status_filter: Optional[str] = Query(None, alias="status", description="success | completed | failed | blocked"),
    route: Optional[str] = Query(None, description="vision | policy | database | multimodal | hybrid | general | blocked"),
    user_id: Optional[uuid.UUID] = Query(None, description="Filter by owning user"),
    session_id: Optional[uuid.UUID] = Query(None, description="Filter by chat session"),
    site_id: Optional[uuid.UUID] = Query(None, description="Filter by the chat session's site"),
    date_from: Optional[datetime] = Query(None, description="Inclusive lower bound on started_at"),
    date_to: Optional[datetime] = Query(None, description="Inclusive upper bound on started_at"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AgentRunSummary]:
    items, total = AgentRunService.list_runs(
        db,
        current_user,
        status=status_filter,
        route=route,
        user_id=user_id,
        session_id=session_id,
        site_id=site_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/stats",
    response_model=AgentRunStats,
    summary="Agent Execution Metrics",
    description=(
        "Aggregated execution metrics for the visible scope. Percentiles are only "
        "reported when at least 20 measured runs exist; cost is only reported when "
        "it was actually calculated."
    ),
)
def get_agent_run_stats(
    window_days: int = Query(30, ge=1, le=365),
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> AgentRunStats:
    return AgentRunService.get_stats(db, current_user, window_days=window_days)


@router.get(
    "/{run_id}",
    response_model=AgentRunDetail,
    summary="Read One Agent Execution",
)
def get_agent_run(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunDetail:
    return AgentRunService.get_run(db, run_id, current_user)


@router.get(
    "/{run_id}/tool-calls",
    response_model=List[AgentToolCallItem],
    summary="Read Ordered Tool-Call Trace",
    description=(
        "Returns each persisted tool invocation in execution order. Arguments and "
        "results are redacted and truncated before leaving the backend."
    ),
)
def get_agent_run_tool_calls(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AgentToolCallItem]:
    return AgentRunService.get_tool_calls(db, run_id, current_user)
