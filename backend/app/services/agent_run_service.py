"""Agent audit queries backed by the consolidated chat_messages table."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import case
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_site_ids
from app.core.exceptions import NotFoundError
from app.models.agent_review import ChatMessage, ChatSession
from app.models.users_sites import Site, User
from app.schemas.agent_runs import AgentRunDetail, AgentRunStats, AgentRunSummary, AgentToolCallItem

_ALL_SITES_ROLES = {"admin", "super_admin", "manager", "supervisor"}
_SENSITIVE_KEY_FRAGMENTS = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization", "credential", "database_url", "dsn")
_SECRET_IN_TEXT = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*\S+")
_DSN_CREDENTIALS = re.compile(r"://[^/\s@]+@")


def _scrub_text(value: str) -> str:
    value = _SECRET_IN_TEXT.sub(lambda m: f"{m.group(1)}=<redacted>", value)
    value = _DSN_CREDENTIALS.sub("://<redacted>@", value)
    return value if len(value) <= 2000 else f"{value[:2000]}…<truncated>"


def redact(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return "<truncated: depth>"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, dict):
        return {
            str(key): "<redacted>" if any(part in str(key).lower() for part in _SENSITIVE_KEY_FRAGMENTS) else redact(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        values = [redact(item, depth + 1) for item in list(value)[:50]]
        if len(value) > 50:
            values.append(f"<truncated: {len(value) - 50} more items>")
        return values
    return _scrub_text(str(value))


def _calls(row: ChatMessage) -> List[Dict[str, Any]]:
    raw = row.tool_calls or []
    return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


def _call_item(run_id: uuid.UUID, call: Dict[str, Any], index: int) -> AgentToolCallItem:
    raw_id = call.get("id")
    try:
        call_id = uuid.UUID(str(raw_id)) if raw_id else uuid.uuid5(run_id, str(index))
    except (ValueError, TypeError, AttributeError):
        call_id = uuid.uuid5(run_id, str(index))
    raw_created = call.get("created_at")
    if isinstance(raw_created, str):
        try:
            raw_created = datetime.fromisoformat(raw_created.replace("Z", "+00:00"))
        except ValueError:
            raw_created = None
    return AgentToolCallItem(
        id=call_id,
        step_index=int(call.get("step_index") or index),
        tool_name=str(call.get("tool_name") or "agent_tool"),
        status=str(call.get("status") or "success"),
        arguments=redact(call.get("arguments") or {}),
        result=redact(call.get("result")),
        latency_ms=float(call["latency_ms"]) if call.get("latency_ms") is not None else None,
        created_at=raw_created if isinstance(raw_created, datetime) else None,
    )


class AgentRunService:
    """Query audit runs and tool traces directly from chat_messages."""

    @classmethod
    def _query(cls, db: Session, user: User):
        from sqlalchemy import or_
        from app.api.deps import _resolve_user_company_id, get_accessible_site_ids

        query = db.query(ChatMessage).outerjoin(ChatSession, ChatMessage.session_id == ChatSession.id)
        role = (user.role or "").lower()
        if role == "super_admin":
            return query
        if role in _ALL_SITES_ROLES:
            company_id = _resolve_user_company_id(db, user)
            site_ids = get_accessible_site_ids(db, user) or []
            if company_id is not None:
                author_subq = db.query(User.id).filter(User.company_id == company_id)
                conditions = [ChatMessage.user_id.in_(author_subq)]
                if site_ids:
                    conditions.append(ChatSession.site_id.in_(site_ids))
                return query.filter(or_(*conditions))
            if site_ids:
                return query.filter(or_(ChatMessage.user_id == user.id, ChatSession.site_id.in_(site_ids)))
            return query.filter(ChatMessage.user_id == user.id)
        if role == "reviewer":
            site_ids = get_accessible_site_ids(db, user) or []
            conditions = [ChatMessage.user_id == user.id]
            if site_ids:
                conditions.append(ChatSession.site_id.in_(site_ids))
            return query.filter(or_(*conditions))
        return query.filter(ChatMessage.user_id == user.id)

    @classmethod
    def _get(cls, db: Session, run_id: uuid.UUID, user: User) -> ChatMessage:
        row = cls._query(db, user).filter(ChatMessage.id == run_id).first()
        if row is None:
            raise NotFoundError(message=f"Agent run '{run_id}' not found.")
        return row

    @classmethod
    def _summary(cls, db: Session, row: ChatMessage) -> AgentRunSummary:
        user = db.query(User).filter(User.id == row.user_id).first() if row.user_id else None
        site_id = row.site_id
        if row.session_id:
            session_site = db.query(ChatSession.site_id).filter(ChatSession.id == row.session_id).scalar()
            site_id = session_site or site_id
        site = db.query(Site).filter(Site.id == site_id).first() if site_id else None
        return AgentRunSummary(
            id=row.id,
            status=row.status,
            route=row.route,
            user_id=row.user_id,
            user_name=user.name if user else None,
            session_id=row.session_id,
            site_id=site_id,
            site_name=site.name if site else None,
            started_at=row.started_at,
            completed_at=row.completed_at,
            latency_ms=row.total_latency_ms or row.agent_run_latency_ms,
            total_tokens=row.total_tokens,
            token_source=row.token_source,
            cost_usd=row.cost_usd if row.cost_source == "calculated" else None,
            cost_source=row.cost_source,
            memory_used=bool(row.memory_used),
            memory_type=row.memory_type,
            tool_call_count=len(_calls(row)),
            error=None,
        )

    @classmethod
    def list_runs(cls, db: Session, user: User, *, status: Optional[str] = None,
                  route: Optional[str] = None, user_id: Optional[uuid.UUID] = None,
                  session_id: Optional[uuid.UUID] = None, site_id: Optional[uuid.UUID] = None,
                  date_from: Optional[datetime] = None, date_to: Optional[datetime] = None,
                  limit: int = 50, offset: int = 0) -> Tuple[List[AgentRunSummary], int]:
        from sqlalchemy import func
        query = cls._query(db, user)
        if status:
            status_expr = case(
                (ChatMessage.route == "blocked", "blocked"),
                else_="completed",
            )
            query = query.filter(status_expr == status.strip().lower())
        if route:
            query = query.filter(ChatMessage.route == route.strip().lower())
        if user_id:
            query = query.filter(ChatMessage.user_id == user_id)
        if session_id:
            query = query.filter(ChatMessage.session_id == session_id)
        if site_id:
            query = query.filter(ChatSession.site_id == site_id)
        if date_from:
            query = query.filter(ChatMessage.started_at >= date_from)
        if date_to:
            query = query.filter(ChatMessage.started_at <= date_to)
        total = query.with_entities(func.count(ChatMessage.id)).scalar() or 0
        rows = query.order_by(ChatMessage.started_at.desc(), ChatMessage.id.desc()).offset(offset).limit(limit).all()
        return [cls._summary(db, row) for row in rows], total

    @classmethod
    def get_run(cls, db: Session, run_id: uuid.UUID, user: User) -> AgentRunDetail:
        row = cls._get(db, run_id, user)
        return AgentRunDetail(**cls._summary(db, row).model_dump(), input=row.user_message or "",
                              output=row.assistant_response, error_code=None)

    @classmethod
    def get_tool_calls(cls, db: Session, run_id: uuid.UUID, user: User) -> List[AgentToolCallItem]:
        row = cls._get(db, run_id, user)
        calls = _calls(row)
        calls.sort(key=lambda c: (int(c.get("step_index") or 0), str(c.get("created_at") or "")))
        return [_call_item(run_id, call, index) for index, call in enumerate(calls, 1)]

    @classmethod
    def get_stats(cls, db: Session, user: User, *, window_days: int = 30) -> AgentRunStats:
        since = datetime.now(timezone.utc) - timedelta(days=window_days)
        rows = cls._query(db, user).filter(ChatMessage.started_at >= since).all()
        statuses = [(row.status or "").lower() for row in rows]
        latencies = sorted(float(row.total_latency_ms or row.agent_run_latency_ms) for row in rows
                           if row.total_latency_ms is not None or row.agent_run_latency_ms is not None)
        costs = [float(row.cost_usd) for row in rows if row.cost_source == "calculated" and row.cost_usd is not None]
        tokens = [int(row.total_tokens) for row in rows if row.total_tokens is not None]
        def percentile(fraction: float) -> Optional[float]:
            if not latencies:
                return None
            return round(latencies[min(len(latencies)-1, max(0, int(round(fraction*(len(latencies)-1)))))], 2)
        total = len(rows)
        completed = sum(s in {"completed", "success"} for s in statuses)
        return AgentRunStats(
            window_days=window_days, total_runs=total, completed_runs=completed,
            failed_runs=sum(s in {"failed", "failure", "error"} for s in statuses),
            blocked_runs=sum(s == "blocked" for s in statuses),
            success_rate=(completed / total) if total else None,
            latency_sample_size=len(latencies), avg_latency_ms=round(sum(latencies)/len(latencies), 2) if latencies else None,
            p50_latency_ms=percentile(.50) if len(latencies) >= 20 else None,
            p95_latency_ms=percentile(.95) if len(latencies) >= 20 else None,
            latency_percentiles_available=len(latencies) >= 20,
            tokens_total=sum(tokens) if tokens else None, token_reported_runs=len(tokens),
            cost_total=round(sum(costs), 6) if costs else None, cost_available=bool(costs),
            notes=([f"Percentiles require at least 20 measured runs; {len(latencies)} available."] if len(latencies) < 20 else []) +
                  ([] if costs else ["No run has a calculated cost; cost is unavailable."]),
        )
