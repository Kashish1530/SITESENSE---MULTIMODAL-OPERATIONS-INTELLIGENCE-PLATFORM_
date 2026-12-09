from typing import Optional
import uuid
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db
from app.core.exceptions import NotFoundError
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.traces import RequestTraceDetail, RequestTraceSummary
from app.services.trace_service import TraceService

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[RequestTraceSummary],
    summary="List End-to-End Request Traces",
    description="Lists persisted request traces with total duration, span count, HTTP status, and error metadata.",
)
def list_request_traces(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status: ok | error"),
    path_contains: Optional[str] = Query(None, description="Filter by URL path substring"),
    min_duration_ms: Optional[float] = Query(None, ge=0.0, description="Minimum request latency filter in ms"),
    slow_only: bool = Query(False, description="Shortcut for slow requests (>= 1000 ms)"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[RequestTraceSummary]:
    """List end-to-end distributed request traces."""
    items, total = TraceService.list_traces(
        db=db,
        current_user=current_user,
        status=status_filter,
        path_contains=path_contains,
        min_duration_ms=min_duration_ms,
        slow_only=slow_only,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/by-agent-run/{agent_run_id}",
    response_model=RequestTraceDetail,
    summary="Get Trace for Agent Run",
    description="Returns the complete API -> Service -> Agent -> Tool -> Model span trace linked to an agent_run_id.",
)
def get_trace_by_agent_run(
    agent_run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RequestTraceDetail:
    """Get end-to-end trace associated with an AgentRun ID."""
    trace = TraceService.get_trace_by_agent_run(db=db, agent_run_id=agent_run_id, current_user=current_user)
    if trace is None:
        raise NotFoundError(message=f"No request trace found for agent run '{agent_run_id}'.")
    return trace


@router.get(
    "/{trace_id}",
    response_model=RequestTraceDetail,
    summary="Get End-to-End Request Trace",
    description="Returns the full hierarchical span breakdown across API, agent, tools, models, retrieval, and database.",
)
def get_request_trace(
    trace_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RequestTraceDetail:
    """Inspect a single end-to-end trace by trace_id."""
    return TraceService.get_trace(db=db, trace_id=trace_id, current_user=current_user)
