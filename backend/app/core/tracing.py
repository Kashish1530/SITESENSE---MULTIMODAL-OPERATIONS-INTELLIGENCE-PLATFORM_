"""
End-to-end distributed tracing core for SiteSense (Feature 7.4).

Propagates a `trace_id` and hierarchical parent/child spans across layers:
  api -> service -> agent -> guardrail / router -> tool -> model / retrieval / database / cv
"""

from collections import OrderedDict
from contextlib import contextmanager
import contextvars
from datetime import datetime, timezone
import threading
import time
from typing import Any, Callable, Dict, Generator, List, Optional, Tuple
import uuid

MAX_MEMORY_TRACES = 500
_SECRET_KEY_PARTS = ("password", "token", "secret", "api_key", "authorization", "cookie")
_NON_SECRET_KEY_ALLOWLIST = frozenset(
    {"tokens", "total_tokens", "prompt_tokens", "completion_tokens", "token_source", "max_tokens"}
)


def _is_secret_key(key_str: str) -> bool:
    key_low = str(key_str).lower()
    if key_low in _NON_SECRET_KEY_ALLOWLIST:
        return False
    return any(part in key_low for part in _SECRET_KEY_PARTS)

_active_trace_ctx: contextvars.ContextVar[Optional["RequestTrace"]] = contextvars.ContextVar(
    "active_request_trace", default=None
)
_span_stack_ctx: contextvars.ContextVar[Tuple[str, ...]] = contextvars.ContextVar(
    "active_span_stack", default=()
)

_trace_store_lock = threading.Lock()
_trace_store: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_trace_persist_callback: Optional[Callable[[Dict[str, Any]], None]] = None


def register_trace_persister(callback: Callable[[Dict[str, Any]], None]) -> None:
    """Register callback invoked when a trace completes to persist to database."""
    global _trace_persist_callback
    _trace_persist_callback = callback


def _sanitize_value(value: Any, depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 300 else f"{value[:297]}..."
    if depth >= 2:
        text = str(value)
        return text if len(text) <= 200 else f"{text[:197]}..."
    if isinstance(value, dict):
        cleaned: Dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 15:
                cleaned["_truncated"] = True
                break
            key_str = str(k)
            if _is_secret_key(key_str):
                cleaned[key_str] = "***"
            else:
                cleaned[key_str] = _sanitize_value(v, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item, depth + 1) for item in list(value)[:10]]
    text = str(value)
    return text if len(text) <= 200 else f"{text[:197]}..."


class SpanRecord:
    """Mutable handle representing one active span inside a RequestTrace."""

    def __init__(
        self,
        *,
        span_id: str,
        parent_span_id: Optional[str],
        trace_id: str,
        service: str,
        name: str,
        start_offset_ms: float,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.span_id = span_id
        self.parent_span_id = parent_span_id
        self.trace_id = trace_id
        self.service = service
        self.name = name
        self.start_offset_ms = round(max(0.0, start_offset_ms), 2)
        self.duration_ms: float = 0.0
        self.status: str = "ok"
        self.error: Optional[str] = None
        self.attributes: Dict[str, Any] = _sanitize_value(attributes or {}) if attributes else {}

    def set_attribute(self, key: str, value: Any) -> None:
        key_str = str(key)
        if _is_secret_key(key_str):
            self.attributes[key_str] = "***"
        else:
            self.attributes[key_str] = _sanitize_value(value)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "trace_id": self.trace_id,
            "service": self.service,
            "name": self.name,
            "start_offset_ms": self.start_offset_ms,
            "duration_ms": round(self.duration_ms, 2),
            "status": self.status,
            "error": self.error,
            "attributes": dict(self.attributes),
        }


class RequestTrace:
    """End-to-end trace container holding root metadata and ordered child spans."""

    def __init__(
        self,
        *,
        trace_id: str,
        request_id: str,
        root_name: str,
        method: Optional[str] = None,
        path: Optional[str] = None,
    ) -> None:
        self.trace_id = trace_id
        self.request_id = request_id
        self.root_name = root_name
        self.method = method
        self.path = path
        self.status_code: Optional[int] = None
        self.status: str = "ok"
        self.error: Optional[str] = None
        self.user_id: Optional[str] = None
        self.agent_run_id: Optional[str] = None
        self.deferred: bool = False
        self.finished: bool = False
        self.started_at: str = datetime.now(timezone.utc).isoformat()
        self.completed_at: Optional[str] = None
        self._t0: float = time.perf_counter()
        self.total_duration_ms: float = 0.0
        self._lock = threading.RLock()
        self._spans: List[SpanRecord] = []

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self._t0) * 1000.0

    def add_span(self, span: SpanRecord) -> None:
        with self._lock:
            self._spans.append(span)

    def get_spans(self) -> List[Dict[str, Any]]:
        with self._lock:
            ordered = sorted(self._spans, key=lambda s: s.start_offset_ms)
            return [s.to_dict() for s in ordered]

    def finalize(
        self, *, status_code: Optional[int] = None, error: Optional[str] = None
    ) -> Dict[str, Any]:
        with self._lock:
            if status_code is not None:
                self.status_code = status_code
            if error:
                self.error = str(error)[:1000]
                self.status = "error"
            elif self.status_code is not None and self.status_code >= 400:
                self.status = "error"
            elif any(s.status == "error" for s in self._spans):
                # Mark trace degraded only if root span failed; sub-span fallbacks still report per span
                if self._spans and self._spans[0].status == "error":
                    self.status = "error"

            self.total_duration_ms = round(max(0.0, self.elapsed_ms()), 2)
            self.completed_at = datetime.now(timezone.utc).isoformat()
            if self._spans:
                root_span = self._spans[0]
                if root_span.duration_ms <= 0.0:
                    root_span.duration_ms = self.total_duration_ms
                if self.status_code is not None:
                    root_span.set_attribute("http.status_code", self.status_code)
                if self.status == "error":
                    root_span.status = "error"
                    if self.error and not root_span.error:
                        root_span.error = self.error
            self.finished = True
        return self.to_dict()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            ordered_spans = sorted(self._spans, key=lambda s: s.start_offset_ms)
            spans_out = [s.to_dict() for s in ordered_spans]
        return {
            "trace_id": self.trace_id,
            "request_id": self.request_id,
            "root_name": self.root_name,
            "method": self.method,
            "path": self.path,
            "status_code": self.status_code,
            "status": self.status,
            "error": self.error,
            "user_id": self.user_id,
            "agent_run_id": self.agent_run_id,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "total_duration_ms": round(self.total_duration_ms or self.elapsed_ms(), 2),
            "span_count": len(spans_out),
            "spans": spans_out,
        }


def get_current_trace() -> Optional[RequestTrace]:
    return _active_trace_ctx.get()


def get_current_trace_id() -> Optional[str]:
    tr = _active_trace_ctx.get()
    return tr.trace_id if tr else None


def get_current_span_id() -> Optional[str]:
    stack = _span_stack_ctx.get()
    return stack[-1] if stack else None


def set_trace_user(user_id: Optional[str]) -> None:
    tr = _active_trace_ctx.get()
    if tr and user_id:
        tr.user_id = str(user_id)


def link_agent_run(agent_run_id: Optional[str]) -> None:
    tr = _active_trace_ctx.get()
    if tr and agent_run_id:
        tr.agent_run_id = str(agent_run_id)


def defer_trace_finish() -> None:
    tr = _active_trace_ctx.get()
    if tr:
        tr.deferred = True


def _cache_trace(trace_dict: Dict[str, Any]) -> None:
    trace_id = trace_dict["trace_id"]
    with _trace_store_lock:
        _trace_store[trace_id] = trace_dict
        _trace_store.move_to_end(trace_id)
        while len(_trace_store) > MAX_MEMORY_TRACES:
            _trace_store.popitem(last=False)


def get_memory_trace(trace_id: str) -> Optional[Dict[str, Any]]:
    with _trace_store_lock:
        return _trace_store.get(trace_id)


def list_memory_traces() -> List[Dict[str, Any]]:
    with _trace_store_lock:
        return list(reversed(_trace_store.values()))


def start_trace(
    root_name: str,
    *,
    trace_id: Optional[str] = None,
    request_id: Optional[str] = None,
    method: Optional[str] = None,
    path: Optional[str] = None,
    attributes: Optional[Dict[str, Any]] = None,
) -> Tuple[RequestTrace, SpanRecord, contextvars.Token, contextvars.Token]:
    """Create and bind a new RequestTrace and its root SpanRecord to current context."""
    clean_trace_id = (trace_id or "").strip() or uuid.uuid4().hex
    clean_req_id = (request_id or "").strip() or str(uuid.uuid4())
    trace = RequestTrace(
        trace_id=clean_trace_id,
        request_id=clean_req_id,
        root_name=root_name,
        method=method,
        path=path,
    )
    root_span = SpanRecord(
        span_id=uuid.uuid4().hex[:16],
        parent_span_id=None,
        trace_id=trace.trace_id,
        service="api" if method else "agent",
        name=root_name,
        start_offset_ms=0.0,
        attributes=attributes,
    )
    trace.add_span(root_span)
    trace_token = _active_trace_ctx.set(trace)
    stack_token = _span_stack_ctx.set((root_span.span_id,))
    return trace, root_span, trace_token, stack_token


def finish_trace(
    trace: RequestTrace,
    *,
    status_code: Optional[int] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """Finalize trace, store in bounded memory buffer, and persist to DB."""
    trace_dict = trace.finalize(status_code=status_code, error=error)
    _cache_trace(trace_dict)
    if _trace_persist_callback is not None:
        try:
            _trace_persist_callback(trace_dict)
        except Exception:
            pass
    return trace_dict


def finish_active_trace(
    *, status_code: Optional[int] = None, error: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Finalize whichever RequestTrace is active in the current context."""
    trace = _active_trace_ctx.get()
    if trace is None:
        return None
    return finish_trace(trace, status_code=status_code, error=error)


@contextmanager
def trace_span(
    service: str,
    name: str,
    attributes: Optional[Dict[str, Any]] = None,
) -> Generator[Optional[SpanRecord], None, None]:
    """Record a timed child span under the active RequestTrace (no-op if no active trace)."""
    trace = _active_trace_ctx.get()
    if trace is None:
        yield None
        return

    parent_stack = _span_stack_ctx.get()
    parent_span_id = parent_stack[-1] if parent_stack else None
    span = SpanRecord(
        span_id=uuid.uuid4().hex[:16],
        parent_span_id=parent_span_id,
        trace_id=trace.trace_id,
        service=service,
        name=name,
        start_offset_ms=trace.elapsed_ms(),
        attributes=attributes,
    )
    trace.add_span(span)
    stack_token = _span_stack_ctx.set(parent_stack + (span.span_id,))
    t0 = time.perf_counter()
    try:
        yield span
    except Exception as exc:
        span.status = "error"
        span.error = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        span.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _span_stack_ctx.reset(stack_token)


@contextmanager
def ensure_root_trace(
    root_name: str,
    *,
    service: str = "agent",
    attributes: Optional[Dict[str, Any]] = None,
) -> Generator[Tuple[RequestTrace, bool], None, None]:
    """Attach to existing HTTP trace if present, otherwise start a standalone trace."""
    existing = _active_trace_ctx.get()
    if existing is not None:
        yield existing, False
        return

    trace, root_span, trace_token, stack_token = start_trace(
        root_name, attributes=attributes
    )
    root_span.service = service
    try:
        yield trace, True
    except Exception as exc:
        finish_trace(trace, status_code=500, error=f"{type(exc).__name__}: {exc}")
        raise
    else:
        finish_trace(trace, status_code=200)
    finally:
        _span_stack_ctx.reset(stack_token)
        _active_trace_ctx.reset(trace_token)


_flow_logger = None

_STAGE_ACTION_MAP = {
    "AUTH": "user login",
    "LOGOUT": "user logout",
    "UI_NAV": "user click button",
    "UI_CLICK": "user click button",
    "UI_SUBMIT": "user submit form",
    "UI_CHANGE": "user select/change",
    "CHAT": "user query send",
    "BACKEND": "backend run",
    "BACKEND_OK": "backend done",
    "JOB_START": "job start",
    "JOB_DONE": "job done",
    "JOB_FAIL": "job failed",
    "AGENT": "agent invoke",
    "TOOL": "tool call",
    "DB_QUERY": "database query run",
    "POLICY": "policy search",
    "LLM": "agent response",
    "CITATIONS": "citations",
    "MODEL_FAIL": "model failure timeout",
    "CV_MEDIA": "media analysis",
    "DB_SAVE": "database save",
    "REPORT": "report generated",
    "TICKET": "ticket action",
    "SYSTEM": "system",
}


def _resolve_flow_action(stage_tag: str, message: str, level: str, explicit_action: Optional[str]) -> str:
    if explicit_action and explicit_action.strip():
        return explicit_action.strip().lower()
    if stage_tag == "ISSUE":
        low = (message or "").lower()
        if "login failed" in low or "login rejected" in low:
            return "user login failed"
        if any(
            tok in low
            for tok in ("llm", "model", "timeout", "timed out", "rate limit", "429", "fallback", "vlm")
        ):
            return "model failure timeout"
        if "database query" in low or "sql" in low:
            return "database query failed"
        if "tool call" in low:
            return "tool call failed"
        return "warning" if (level or "").lower() == "warning" else "error"
    return _STAGE_ACTION_MAP.get(stage_tag, stage_tag.lower().replace("_", " ") or "system")


def log_flow_step(
    stage: str,
    message: str,
    *,
    level: str = "info",
    trace_id: Optional[str] = None,
    action: Optional[str] = None,
    **fields: Any,
) -> None:
    """Emit a clean, structured end-to-end terminal trace line under logger `app.flow`."""
    global _flow_logger
    if _flow_logger is None:
        import logging

        _flow_logger = logging.getLogger("app.flow")

    stage_tag = (stage or "FLOW").strip().upper()[:11]
    resolved_trace = trace_id or get_current_trace_id()
    extras: List[str] = []
    for k, v in fields.items():
        if v is None or v == "":
            continue
        safe_v = _sanitize_value(v)
        if _is_secret_key(str(k)):
            safe_v = "***"
        extras.append(f"{k}={safe_v}")

    detail_suffix = f" ({', '.join(extras)})" if extras else ""
    trace_suffix = f" [trace={resolved_trace}]" if resolved_trace else ""
    single_line_msg = " ".join(str(message).splitlines()).strip()
    clean_msg = single_line_msg.encode("ascii", "replace").decode("ascii")
    clean_task = f"{clean_msg}{detail_suffix}{trace_suffix}".encode("ascii", "replace").decode("ascii")
    clean_line = f"[{stage_tag:<11}] {clean_msg}{detail_suffix}{trace_suffix}"
    flow_action = _resolve_flow_action(stage_tag, clean_msg, level, action)

    log_fn = getattr(_flow_logger, (level or "info").lower(), _flow_logger.info)
    log_fn(
        clean_line,
        extra={
            "flow_action": flow_action,
            "flow_task": clean_task,
        },
    )
