import time
from typing import Optional
import uuid
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from app.config.settings import get_settings
from app.core.exceptions import TooManyRequestsError
from app.core.logging import correlation_id_ctx, get_logger
from app.core.security import decode_token
from app.core.tracing import finish_trace, log_flow_step, start_trace
from app.services.rate_limit_service import RateLimitService
from app.services.trace_service import TraceService

logger = get_logger("app.access")

_EXEMPT_RATE_LIMIT_PATHS = {"/", "/health", "/api/v1/health", "/docs", "/redoc", "/api/v1/openapi.json"}
_QUIET_FLOW_PATHS = {
    "/",
    "/health",
    "/api/v1/health",
    "/api/v1/traces/ui-event",
    "/docs",
    "/redoc",
    "/api/v1/openapi.json",
    "/favicon.ico",
}


def _resolve_request_actor(request: Request) -> tuple[str, Optional[str], Optional[str]]:
    """Return `(rate_limit_key, user_email_or_id, role)` from Bearer JWT or client IP."""
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            try:
                payload = decode_token(token)
                sub = payload.get("sub")
                email = payload.get("email")
                role = payload.get("role")
                if sub:
                    return f"user:{sub}", (str(email) if email else str(sub)), (str(role) if role else None)
            except Exception:
                pass
    client_host = request.client.host if request.client else "unknown"
    return f"ip:{client_host}", None, None


def _resolve_endpoint_label(request: Request) -> str:
    endpoint = request.scope.get("endpoint")
    if endpoint is not None:
        mod = str(getattr(endpoint, "__module__", "") or "")
        fn = str(getattr(endpoint, "__name__", "") or "")
        short_mod = mod.rsplit(".", 1)[-1] if mod else ""
        if short_mod and fn:
            return f"{short_mod}.{fn}"
        if fn:
            return fn
    return f"{request.method} {request.url.path}"


def _format_request_link(request: Request) -> str:
    base = str(request.base_url or "").rstrip("/")
    path = str(request.url.path or "/")
    query = str(request.url.query or "").strip()
    full = f"{base}{path}" if base.startswith("http") else path
    if query:
        return f"{full}?{query[:120]}"
    return full


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to assign correlation/trace IDs, enforce general per-user rate limits, and log timings."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        start_time = time.perf_counter()

        # Extract or generate X-Request-ID and X-Trace-ID
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        incoming_trace_id = request.headers.get("X-Trace-ID") or request_id.replace("-", "")
        token = correlation_id_ctx.set(request_id)

        TraceService.ensure_initialized()
        trace, _root_span, trace_token, stack_token = start_trace(
            f"http.{request.method} {request.url.path}",
            trace_id=incoming_trace_id,
            request_id=request_id,
            method=request.method,
            path=str(request.url.path),
        )

        path_str = str(request.url.path or "")
        ui_page = (request.headers.get("X-UI-Page") or "").strip()[:80] or None
        ui_action = (request.headers.get("X-UI-Action") or "").strip()[:80] or None
        rl_identity, actor_label, actor_role = _resolve_request_actor(request)
        should_emit_flow = (
            request.method.upper() != "OPTIONS"
            and path_str not in _QUIET_FLOW_PATHS
        )
        observed_link = _format_request_link(request)

        general_rl_headers = {}
        try:
            if path_str not in _EXEMPT_RATE_LIMIT_PATHS:
                active_settings = get_settings()
                general_rl_headers = RateLimitService.enforce(
                    user_key=rl_identity,
                    bucket="general",
                    limit=active_settings.RATE_LIMIT_GENERAL_PER_USER,
                    endpoint_label=f"{request.method} {path_str}",
                )

            if should_emit_flow:
                handler_label = _resolve_endpoint_label(request)
                log_flow_step(
                    "BACKEND",
                    f"Running {request.method} {observed_link} -> {handler_label}",
                    ui_page=ui_page,
                    ui_action=ui_action,
                    user=actor_label,
                    role=actor_role,
                )

            response = await call_next(request)
            process_time_ms = (time.perf_counter() - start_time) * 1000.0

            # Attach correlation, trace & rate-limit headers to outgoing response
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Trace-ID"] = trace.trace_id
            response.headers["X-Process-Time-Ms"] = f"{process_time_ms:.2f}"
            endpoint_rl_headers = getattr(request.state, "rate_limit_headers", None)
            for k, v in (endpoint_rl_headers or general_rl_headers or {}).items():
                response.headers[k] = v

            if not trace.deferred:
                finish_trace(trace, status_code=response.status_code)

            handler_label = _resolve_endpoint_label(request)
            if should_emit_flow:
                if response.status_code >= 500:
                    log_flow_step(
                        "ISSUE",
                        f"Failed {request.method} {observed_link} ({handler_label}) -> HTTP {response.status_code}",
                        level="error",
                        latency_ms=round(process_time_ms, 1),
                        ui_action=ui_action,
                    )
                elif response.status_code >= 400:
                    log_flow_step(
                        "ISSUE",
                        f"Rejected {request.method} {observed_link} ({handler_label}) -> HTTP {response.status_code}",
                        level="warning",
                        latency_ms=round(process_time_ms, 1),
                        ui_action=ui_action,
                    )
                else:
                    log_flow_step(
                        "BACKEND_OK",
                        f"Completed {handler_label} -> HTTP {response.status_code} | {observed_link}",
                        latency_ms=round(process_time_ms, 1),
                        ui_action=ui_action,
                    )

            client_ip = request.client.host if request.client else "unknown"
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} "
                f"({process_time_ms:.2f}ms) [trace={trace.trace_id} client={client_ip}]"
            )
            return response
        except TooManyRequestsError as rl_exc:
            process_time_ms = (time.perf_counter() - start_time) * 1000.0
            finish_trace(trace, status_code=429, error=rl_exc.message)
            if should_emit_flow:
                log_flow_step(
                    "ISSUE",
                    f"Rate limited {request.method} {observed_link} -> HTTP 429",
                    level="warning",
                    latency_ms=round(process_time_ms, 1),
                )
            resp = JSONResponse(
                status_code=429,
                headers=rl_exc.headers,
                content={
                    "error": {
                        "code": rl_exc.code,
                        "message": rl_exc.message,
                        "detail": rl_exc.detail,
                    }
                },
            )
            resp.headers["X-Request-ID"] = request_id
            resp.headers["X-Trace-ID"] = trace.trace_id
            resp.headers["X-Process-Time-Ms"] = f"{process_time_ms:.2f}"
            return resp
        except Exception as exc:
            process_time_ms = (time.perf_counter() - start_time) * 1000.0
            finish_trace(trace, status_code=500, error=f"{type(exc).__name__}: {exc}")
            if should_emit_flow:
                log_flow_step(
                    "ISSUE",
                    f"Error {request.method} {observed_link} -> {type(exc).__name__}: {exc}",
                    level="error",
                    latency_ms=round(process_time_ms, 1),
                )
            logger.error(
                f"{request.method} {request.url.path} -> FAILED ({process_time_ms:.2f}ms) [trace={trace.trace_id}]"
            )
            raise
        finally:
            from app.core.tracing import _active_trace_ctx, _span_stack_ctx

            _span_stack_ctx.reset(stack_token)
            _active_trace_ctx.reset(trace_token)
            correlation_id_ctx.reset(token)
