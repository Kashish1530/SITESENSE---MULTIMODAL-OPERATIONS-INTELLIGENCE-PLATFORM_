"""Agent execution trace service (M7.3 / M7.4).

Authorization follows the existing project conventions:

* ``admin`` / ``super_admin`` see every run.
* ``manager`` / ``supervisor`` have unrestricted site scope (the same rule as
  :func:`app.api.deps.verify_site_access`).
* ``reviewer`` sees their own runs plus runs whose chat session belongs to a
  site they are a member of.
* ``field`` / ``employee`` see only their own runs.

Runs with no chat session are never exposed to another user.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.agent_review import AgentRun, AgentToolCall, ChatSession
from app.models.users_sites import Site, SiteMembership, User
from app.schemas.agent_runs import (
    AgentRunDetail,
    AgentRunStats,
    AgentRunSummary,
    AgentToolCallItem,
)

_ALL_SITES_ROLES = {"admin", "super_admin", "manager", "supervisor"}
_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "database_url",
    "dsn",
)
_SECRET_IN_TEXT = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*\S+"
)
_DSN_CREDENTIALS = re.compile(r"://[^/\s@]+@")
_MAX_STRING = 2000
_MAX_ITEMS = 50
_MAX_DEPTH = 6


def _is_all_sites(user: User) -> bool:
    return (user.role or "").lower() in _ALL_SITES_ROLES


def _is_admin(user: User) -> bool:
    return (user.role or "").lower() in {"admin", "super_admin"}


def _scrub_text(value: str) -> str:
    text = _SECRET_IN_TEXT.sub(lambda m: f"{m.group(1)}=<redacted>", value)
    text = _DSN_CREDENTIALS.sub("://<redacted>@", text)
    if len(text) > _MAX_STRING:
        text = f"{text[:_MAX_STRING]}…<truncated>"
    return text


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively redact secrets and bound the size of trace payloads."""
    if _depth > _MAX_DEPTH:
        return "<truncated: depth>"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        cleaned: Dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if any(fragment in key_text.lower() for fragment in _SENSITIVE_KEY_FRAGMENTS):
                cleaned[key_text] = "<redacted>"
            else:
                cleaned[key_text] = redact(item, _depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        items = [redact(item, _depth + 1) for item in list(value)[:_MAX_ITEMS]]
        if len(value) > _MAX_ITEMS:
            items.append(f"<truncated: {len(value) - _MAX_ITEMS} more items>")
        return items
    return _scrub_text(str(value))


class AgentRunService:
    """Query, authorize, and serialise persisted agent executions."""

    # -- authorization --------------------------------------------------
    @classmethod
    def _scope_query(cls, db: Session, query, user: User):
        if _is_admin(user):
            return query
        if _is_all_sites(user):
            return query
        role = (user.role or "").lower()
        if role == "reviewer":
            site_ids = [
                membership.site_id
                for membership in db.query(SiteMembership)
                .filter(SiteMembership.user_id == user.id)
                .all()
            ]
            conditions = [AgentRun.user_id == user.id]
            if site_ids:
                conditions.append(ChatSession.site_id.in_(site_ids))
            return query.filter(or_(*conditions))
        return query.filter(AgentRun.user_id == user.id)

    @classmethod
    def _scoped_runs(cls, db: Session, user: User):
        query = (
            db.query(AgentRun)
            .outerjoin(ChatSession, AgentRun.session_id == ChatSession.id)
        )
        return cls._scope_query(db, query, user)

    @classmethod
    def _get_scoped_run(cls, db: Session, run_id: uuid.UUID, user: User) -> AgentRun:
        run = cls._scoped_runs(db, user).filter(AgentRun.id == run_id).first()
        if run is None:
            # 404 rather than 403: do not confirm that another user's run exists.
            raise NotFoundError(message=f"Agent run '{run_id}' not found.")
        return run

    # -- serialisation --------------------------------------------------
    @staticmethod
    def _summary(
        run: AgentRun,
        user_name: Optional[str],
        site_id: Optional[uuid.UUID],
        site_name: Optional[str],
        tool_call_count: int,
    ) -> AgentRunSummary:
        # AgentRun persists route/latency_ms/total_tokens/estimated_cost_usd;
        # a positive estimated cost is a calculated cost, zero means unavailable.
        estimated_cost = run.estimated_cost_usd
        cost_source = (
            "calculated"
            if estimated_cost is not None and float(estimated_cost) > 0
            else None
        )
        return AgentRunSummary(
            id=run.id,
            status=run.status,
            route=run.route,
            user_id=run.user_id,
            user_name=user_name,
            session_id=run.session_id,
            site_id=site_id,
            site_name=site_name,
            started_at=run.created_at,
            completed_at=run.completed_at,
            latency_ms=run.latency_ms,
            total_tokens=run.total_tokens,
            token_source="provider" if run.total_tokens else None,
            cost_usd=float(estimated_cost) if cost_source == "calculated" else None,
            cost_source=cost_source,
            tool_call_count=tool_call_count,
            error=run.error,
        )

    @classmethod
    def _decorate(
        cls, db: Session, runs: Sequence[AgentRun]
    ) -> List[AgentRunSummary]:
        if not runs:
            return []
        run_ids = [run.id for run in runs]
        user_ids = {run.user_id for run in runs if run.user_id}
        session_ids = {run.session_id for run in runs if run.session_id}

        user_names = {
            user_row.id: user_row.name
            for user_row in db.query(User).filter(User.id.in_(user_ids)).all()
        } if user_ids else {}

        session_sites: Dict[uuid.UUID, Optional[uuid.UUID]] = {}
        if session_ids:
            session_sites = {
                row[0]: row[1]
                for row in db.query(ChatSession.id, ChatSession.site_id)
                .filter(ChatSession.id.in_(session_ids))
                .all()
            }
        site_ids = {sid for sid in session_sites.values() if sid}
        site_names = {
            row[0]: row[1]
            for row in db.query(Site.id, Site.name).filter(Site.id.in_(site_ids)).all()
        } if site_ids else {}

        counts = {
            row[0]: int(row[1])
            for row in db.query(
                AgentToolCall.agent_run_id, func.count(AgentToolCall.id)
            )
            .filter(AgentToolCall.agent_run_id.in_(run_ids))
            .group_by(AgentToolCall.agent_run_id)
            .all()
        }

        summaries: List[AgentRunSummary] = []
        for run in runs:
            site_id = session_sites.get(run.session_id) if run.session_id else None
            summaries.append(
                cls._summary(
                    run,
                    user_names.get(run.user_id),
                    site_id,
                    site_names.get(site_id) if site_id else None,
                    counts.get(run.id, 0),
                )
            )
        return summaries

    # -- public API -----------------------------------------------------
    @classmethod
    def list_runs(
        cls,
        db: Session,
        user: User,
        *,
        status: Optional[str] = None,
        route: Optional[str] = None,
        user_id: Optional[uuid.UUID] = None,
        session_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AgentRunSummary], int]:
        query = cls._scoped_runs(db, user)
        if status:
            query = query.filter(AgentRun.status == status.strip().lower())
        if route:
            query = query.filter(AgentRun.route == route.strip().lower())
        if user_id:
            query = query.filter(AgentRun.user_id == user_id)
        if session_id:
            query = query.filter(AgentRun.session_id == session_id)
        if site_id:
            query = query.filter(ChatSession.site_id == site_id)
        if date_from:
            query = query.filter(AgentRun.created_at >= date_from)
        if date_to:
            query = query.filter(AgentRun.created_at <= date_to)

        total = query.count()
        runs = (
            query.order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return cls._decorate(db, runs), total

    @classmethod
    def get_run(cls, db: Session, run_id: uuid.UUID, user: User) -> AgentRunDetail:
        run = cls._get_scoped_run(db, run_id, user)
        summary = cls._decorate(db, [run])[0]
        return AgentRunDetail(
            **summary.model_dump(),
            input=run.question,
            output=run.output,
            error_code=None,
        )

    @classmethod
    def get_tool_calls(
        cls, db: Session, run_id: uuid.UUID, user: User
    ) -> List[AgentToolCallItem]:
        cls._get_scoped_run(db, run_id, user)
        calls = (
            db.query(AgentToolCall)
            .filter(AgentToolCall.agent_run_id == run_id)
            .order_by(
                AgentToolCall.created_at.asc(),
                AgentToolCall.id.asc(),
            )
            .all()
        )
        return [
            AgentToolCallItem(
                id=call.id,
                step_index=None,
                tool_name=call.tool_name,
                status=call.status,
                arguments=redact(call.tool_args or {}),
                result=redact(call.tool_result),
                latency_ms=call.latency_ms,
                created_at=call.created_at,
            )
            for call in calls
        ]

    @classmethod
    def get_stats(
        cls, db: Session, user: User, *, window_days: int = 30
    ) -> AgentRunStats:
        since = datetime.now(timezone.utc) - timedelta(days=window_days)
        runs = (
            cls._scoped_runs(db, user)
            .filter(AgentRun.created_at >= since)
            .all()
        )

        total = len(runs)
        completed = sum(
            1 for run in runs if (run.status or "").lower() in {"completed", "success"}
        )
        failed = sum(
            1 for run in runs if (run.status or "").lower() in {"failed", "failure", "error"}
        )
        blocked = sum(1 for run in runs if (run.status or "").lower() == "blocked")

        latencies = sorted(
            float(run.latency_ms)
            for run in runs
            if run.latency_ms is not None
        )
        latency_available = len(latencies) >= 20

        def percentile(values: List[float], fraction: float) -> Optional[float]:
            if not values:
                return None
            index = min(len(values) - 1, max(0, int(round(fraction * (len(values) - 1)))))
            return round(values[index], 2)

        token_values = [run.total_tokens for run in runs if run.total_tokens]
        cost_values = [
            float(run.estimated_cost_usd)
            for run in runs
            if run.estimated_cost_usd is not None and float(run.estimated_cost_usd) > 0
        ]

        notes: List[str] = []
        if not latency_available:
            notes.append(
                f"Percentiles require at least 20 measured runs; {len(latencies)} available."
            )
        if not cost_values:
            notes.append("No run has a calculated cost; cost is unavailable.")

        return AgentRunStats(
            window_days=window_days,
            total_runs=total,
            completed_runs=completed,
            failed_runs=failed,
            blocked_runs=blocked,
            success_rate=(completed / total) if total else None,
            latency_sample_size=len(latencies),
            avg_latency_ms=round(sum(latencies) / len(latencies), 2) if latencies else None,
            p50_latency_ms=percentile(latencies, 0.50) if latency_available else None,
            p95_latency_ms=percentile(latencies, 0.95) if latency_available else None,
            latency_percentiles_available=latency_available,
            tokens_total=sum(token_values) if token_values else None,
            token_reported_runs=len(token_values),
            cost_total=round(sum(cost_values), 6) if cost_values else None,
            cost_available=bool(cost_values),
            notes=notes,
        )
