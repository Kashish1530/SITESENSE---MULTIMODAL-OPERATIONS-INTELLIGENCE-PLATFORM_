from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.tracing import (
    get_memory_trace,
    list_memory_traces,
    register_trace_persister,
)
from app.db.session import SessionLocal, engine
from app.models.system import RequestTraceRecord
from app.models.users_sites import User
from app.schemas.traces import RequestTraceDetail, RequestTraceSummary, TraceSpanItem

_table_ensured = False


def _ensure_trace_table(bind: Any = None) -> None:
    global _table_ensured
    target_bind = bind or engine
    if _table_ensured and bind is None:
        return
    try:
        RequestTraceRecord.__table__.create(bind=target_bind, checkfirst=True)
        if bind is None:
            _table_ensured = True
    except Exception:
        pass


def _parse_optional_uuid(val: Optional[str]) -> Optional[uuid.UUID]:
    if not val:
        return None
    try:
        return uuid.UUID(str(val))
    except (ValueError, TypeError):
        return None


class TraceService:
    """Persistence and query service for end-to-end distributed traces."""

    @classmethod
    def ensure_initialized(cls) -> None:
        _ensure_trace_table()
        register_trace_persister(cls.persist_trace)

    @classmethod
    def persist_trace(cls, trace_dict: Dict[str, Any]) -> None:
        """Persist finalized trace snapshot cleanly in an isolated DB session."""
        _ensure_trace_table()
        db = SessionLocal()
        try:
            trace_id = str(trace_dict["trace_id"])
            existing = (
                db.query(RequestTraceRecord)
                .filter(RequestTraceRecord.trace_id == trace_id)
                .first()
            )
            agent_run_uuid = _parse_optional_uuid(trace_dict.get("agent_run_id"))
            user_uuid = _parse_optional_uuid(trace_dict.get("user_id"))
            spans_payload = list(trace_dict.get("spans") or [])

            if existing:
                existing.agent_run_id = agent_run_uuid or existing.agent_run_id
                existing.user_id = user_uuid or existing.user_id
                existing.status_code = trace_dict.get("status_code")
                existing.status = str(trace_dict.get("status") or "ok")[:32]
                existing.total_duration_ms = float(trace_dict.get("total_duration_ms") or 0.0)
                existing.span_count = len(spans_payload)
                existing.error = trace_dict.get("error")
                existing.spans = spans_payload
                existing.completed_at = trace_dict.get("completed_at")
            else:
                db.add(
                    RequestTraceRecord(
                        trace_id=trace_id[:64],
                        request_id=(str(trace_dict.get("request_id"))[:64] if trace_dict.get("request_id") else None),
                        agent_run_id=agent_run_uuid,
                        user_id=user_uuid,
                        root_name=str(trace_dict.get("root_name") or "request")[:255],
                        method=(str(trace_dict.get("method"))[:16] if trace_dict.get("method") else None),
                        path=(str(trace_dict.get("path"))[:512] if trace_dict.get("path") else None),
                        status_code=trace_dict.get("status_code"),
                        status=str(trace_dict.get("status") or "ok")[:32],
                        total_duration_ms=float(trace_dict.get("total_duration_ms") or 0.0),
                        span_count=len(spans_payload),
                        error=trace_dict.get("error"),
                        spans=spans_payload,
                        started_at=trace_dict.get("started_at"),
                        completed_at=trace_dict.get("completed_at"),
                        created_at=datetime.utcnow(),
                    )
                )
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            db.close()

    @staticmethod
    def _is_super_admin(user: User) -> bool:
        return (user.role or "").lower() == "super_admin"

    @staticmethod
    def _is_privileged(user: User) -> bool:
        return (user.role or "").lower() in ("admin", "super_admin", "supervisor", "manager")

    @classmethod
    def _company_user_ids(cls, db: Session, user: User) -> Optional[set[uuid.UUID]]:
        if cls._is_super_admin(user):
            return None
        if not cls._is_privileged(user):
            return {user.id}
        from app.api.deps import _resolve_user_company_id

        company_id = _resolve_user_company_id(db, user)
        if company_id is None:
            return {user.id}
        rows = db.query(User.id).filter(User.company_id == company_id).all()
        ids = {row[0] for row in rows}
        ids.add(user.id)
        return ids

    @staticmethod
    def _to_summary(row: RequestTraceRecord) -> RequestTraceSummary:
        return RequestTraceSummary(
            trace_id=row.trace_id,
            request_id=row.request_id,
            agent_run_id=row.agent_run_id,
            user_id=row.user_id,
            root_name=row.root_name,
            method=row.method,
            path=row.path,
            status_code=row.status_code,
            status=row.status,
            total_duration_ms=float(row.total_duration_ms or 0.0),
            span_count=int(row.span_count or len(row.spans or [])),
            error=row.error,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )

    @staticmethod
    def _dict_to_detail(d: Dict[str, Any]) -> RequestTraceDetail:
        spans = [TraceSpanItem(**s) for s in (d.get("spans") or [])]
        return RequestTraceDetail(
            trace_id=str(d["trace_id"]),
            request_id=d.get("request_id"),
            agent_run_id=_parse_optional_uuid(d.get("agent_run_id")),
            user_id=_parse_optional_uuid(d.get("user_id")),
            root_name=str(d.get("root_name") or "request"),
            method=d.get("method"),
            path=d.get("path"),
            status_code=d.get("status_code"),
            status=str(d.get("status") or "ok"),
            total_duration_ms=float(d.get("total_duration_ms") or 0.0),
            span_count=int(d.get("span_count") or len(spans)),
            error=d.get("error"),
            started_at=d.get("started_at"),
            completed_at=d.get("completed_at"),
            spans=spans,
        )

    @classmethod
    def _row_to_detail(cls, row: RequestTraceRecord) -> RequestTraceDetail:
        spans = [TraceSpanItem(**s) for s in (row.spans or [])]
        return RequestTraceDetail(
            trace_id=row.trace_id,
            request_id=row.request_id,
            agent_run_id=row.agent_run_id,
            user_id=row.user_id,
            root_name=row.root_name,
            method=row.method,
            path=row.path,
            status_code=row.status_code,
            status=row.status,
            total_duration_ms=float(row.total_duration_ms or 0.0),
            span_count=int(row.span_count or len(spans)),
            error=row.error,
            started_at=row.started_at,
            completed_at=row.completed_at,
            spans=spans,
        )

    @classmethod
    def list_traces(
        cls,
        db: Session,
        current_user: User,
        *,
        status: Optional[str] = None,
        path_contains: Optional[str] = None,
        min_duration_ms: Optional[float] = None,
        slow_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[RequestTraceSummary], int]:
        _ensure_trace_table(db.get_bind())
        query = db.query(RequestTraceRecord)
        allowed_user_ids = cls._company_user_ids(db, current_user)
        if allowed_user_ids is not None:
            query = query.filter(RequestTraceRecord.user_id.in_(allowed_user_ids))
        if status:
            query = query.filter(RequestTraceRecord.status == status.strip().lower())
        if path_contains:
            query = query.filter(RequestTraceRecord.path.ilike(f"%{path_contains.strip()}%"))
        eff_min = 1000.0 if (slow_only and min_duration_ms is None) else min_duration_ms
        if eff_min is not None:
            query = query.filter(RequestTraceRecord.total_duration_ms >= float(eff_min))

        total = query.count()
        rows = (
            query.order_by(RequestTraceRecord.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        if rows or total > 0:
            return [cls._to_summary(r) for r in rows], total

        # Fallback to in-memory buffer if DB has not flushed yet
        allowed_str_ids = {str(uid) for uid in allowed_user_ids} if allowed_user_ids is not None else None
        mem = list_memory_traces()
        filtered = []
        for item in mem:
            if allowed_str_ids is not None and item.get("user_id") not in allowed_str_ids:
                continue
            if status and item.get("status") != status.strip().lower():
                continue
            if path_contains and path_contains.strip().lower() not in str(item.get("path") or "").lower():
                continue
            if eff_min is not None and float(item.get("total_duration_ms") or 0.0) < float(eff_min):
                continue
            filtered.append(cls._dict_to_detail(item))
        return [RequestTraceSummary(**d.model_dump(exclude={"spans"})) for d in filtered[offset : offset + limit]], len(filtered)

    @classmethod
    def get_trace(
        cls,
        db: Session,
        trace_id: str,
        current_user: User,
    ) -> RequestTraceDetail:
        _ensure_trace_table(db.get_bind())
        row = (
            db.query(RequestTraceRecord)
            .filter(RequestTraceRecord.trace_id == trace_id.strip())
            .first()
        )
        allowed_user_ids = cls._company_user_ids(db, current_user)
        if row:
            if allowed_user_ids is not None and (
                row.user_id is None or row.user_id not in allowed_user_ids
            ):
                raise ForbiddenError(message="You do not have permission to view this trace.")
            return cls._row_to_detail(row)

        mem_item = get_memory_trace(trace_id.strip())
        if mem_item:
            allowed_str_ids = {str(uid) for uid in allowed_user_ids} if allowed_user_ids is not None else None
            if allowed_str_ids is not None and (
                not mem_item.get("user_id") or mem_item.get("user_id") not in allowed_str_ids
            ):
                raise ForbiddenError(message="You do not have permission to view this trace.")
            return cls._dict_to_detail(mem_item)

        raise NotFoundError(message=f"Trace '{trace_id}' not found.")

    @classmethod
    def get_trace_by_agent_run(
        cls,
        db: Session,
        agent_run_id: uuid.UUID,
        current_user: User,
    ) -> Optional[RequestTraceDetail]:
        _ensure_trace_table(db.get_bind())
        row = (
            db.query(RequestTraceRecord)
            .filter(RequestTraceRecord.agent_run_id == agent_run_id)
            .order_by(RequestTraceRecord.created_at.desc())
            .first()
        )
        allowed_user_ids = cls._company_user_ids(db, current_user)
        if row:
            if allowed_user_ids is not None and (
                row.user_id is None or row.user_id not in allowed_user_ids
            ):
                raise ForbiddenError(message="You do not have permission to view this trace.")
            return cls._row_to_detail(row)

        target_id = str(agent_run_id)
        allowed_str_ids = {str(uid) for uid in allowed_user_ids} if allowed_user_ids is not None else None
        for item in list_memory_traces():
            if item.get("agent_run_id") == target_id:
                if allowed_str_ids is not None and (
                    not item.get("user_id") or item.get("user_id") not in allowed_str_ids
                ):
                    raise ForbiddenError(message="You do not have permission to view this trace.")
                return cls._dict_to_detail(item)
        return None


TraceService.ensure_initialized()
