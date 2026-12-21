from typing import Any, Dict, Optional
import uuid
from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api.deps import get_current_user, get_db, get_optional_current_user, require_manager
from app.core.exceptions import NotFoundError
from app.core.tracing import log_flow_step, trace_span
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.observability import CostLatencyOverviewResponse, DriftMonitoringResponse
from app.schemas.traces import RequestTraceDetail, RequestTraceSummary
from app.services.observability_service import ObservabilityService
from app.services.trace_service import TraceService

router = APIRouter()


class UiEventTracePayload(BaseModel):
    event_type: str = Field(default="nav_click", max_length=64)
    tab_name: str = Field(..., min_length=1, max_length=120)
    portal: str = Field(default="standard", max_length=40)
    details: Optional[Dict[str, Any]] = None


@router.post(
    "/ui-event",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Record UI Navigation / Interaction Trace",
    description="Logs navbar tab clicks and user interaction checkpoints into the terminal flow and request trace.",
)
def record_ui_event(
    payload: UiEventTracePayload,
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> None:
    """Emit structured UI navigation/interaction trace in terminal and active trace span."""
    tab_clean = " ".join(payload.tab_name.strip().split())[:120]
    event_clean = (payload.event_type or "nav_click").strip().lower()
    details = payload.details if isinstance(payload.details, dict) else {}
    page_ctx = str(details.get("page") or "").strip() or None
    actor_name = getattr(current_user, "name", None) or "Guest"
    actor_role = getattr(current_user, "role", None) or "anonymous"
    actor_id = str(current_user.id) if current_user is not None else "anonymous"
    extra_ctx = {
        k: v
        for k, v in details.items()
        if k not in ("page",) and v is not None and str(v).strip() != ""
    }
    with trace_span(
        "ui",
        f"ui.{event_clean}.{tab_clean.lower().replace(' ', '_')[:48]}",
        {"tab_name": tab_clean, "portal": payload.portal, "user_id": actor_id, **details},
    ):
        if event_clean == "logout":
            log_flow_step(
                "LOGOUT",
                f"User logged out : {actor_name}",
                user=actor_name,
                role=actor_role,
                portal=payload.portal,
            )
        elif event_clean == "nav_click":
            if "intelligence chat" in tab_clean.lower():
                log_flow_step(
                    "UI_NAV",
                    f"User clicked : {tab_clean}",
                    user=actor_name,
                    role=actor_role,
                    portal=payload.portal,
                )
            else:
                log_flow_step(
                    "UI_NAV",
                    f"User clicked on tab in nav bar : {tab_clean}",
                    user=actor_name,
                    role=actor_role,
                    portal=payload.portal,
                )
        elif event_clean == "form_submit":
            log_flow_step(
                "UI_SUBMIT",
                f"User submitted : {tab_clean}",
                page=page_ctx,
                user=actor_name,
                role=actor_role,
                portal=payload.portal,
                **extra_ctx,
            )
        elif event_clean in {"input_change", "file_select"}:
            log_flow_step(
                "UI_CHANGE",
                f"User changed : {tab_clean}",
                page=page_ctx,
                user=actor_name,
                role=actor_role,
                portal=payload.portal,
                **extra_ctx,
            )
        else:
            log_flow_step(
                "UI_CLICK",
                f"User clicked button : {tab_clean}",
                page=page_ctx,
                user=actor_name,
                role=actor_role,
                portal=payload.portal,
                **extra_ctx,
            )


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
    "/observability/cost-latency",
    response_model=CostLatencyOverviewResponse,
    summary="Cost & Endpoint Latency Overview (Feature 7.5)",
    description="Returns per-endpoint p50/p95 latencies, daily spend, cost per inspection & agent question, and 1x/10x projected monthly cost.",
)
def get_cost_latency_overview(
    site_id: Optional[uuid.UUID] = Query(None, description="Optional site filter"),
    window_days: int = Query(30, ge=1, le=365),
    stated_daily_questions: Optional[float] = Query(None, ge=0.0, description="Stated daily agent questions for monthly projection"),
    stated_daily_inspections: Optional[float] = Query(None, ge=0.0, description="Stated daily inspections for monthly projection"),
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> CostLatencyOverviewResponse:
    return ObservabilityService.get_cost_and_latency(
        db=db,
        current_user=current_user,
        site_id=site_id,
        window_days=window_days,
        stated_daily_questions=stated_daily_questions,
        stated_daily_inspections=stated_daily_inspections,
    )


@router.get(
    "/observability/drift",
    response_model=DriftMonitoringResponse,
    summary="Input/Output Drift Monitoring (Feature 7.6)",
    description="Tracks daily detection counts, confidence distributions, and refusal rates and flags anomalous days for review.",
)
def get_drift_monitoring(
    site_id: Optional[uuid.UUID] = Query(None, description="Optional site filter"),
    window_days: int = Query(30, ge=1, le=365),
    z_threshold: float = Query(2.5, ge=1.0, le=6.0),
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> DriftMonitoringResponse:
    return ObservabilityService.get_drift_report(
        db=db,
        current_user=current_user,
        site_id=site_id,
        window_days=window_days,
        z_threshold=z_threshold,
    )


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
