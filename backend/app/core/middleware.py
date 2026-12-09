import time
import uuid
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from app.config.settings import get_settings
from app.core.exceptions import TooManyRequestsError
from app.core.logging import correlation_id_ctx, get_logger
from app.core.security import decode_token
from app.core.tracing import finish_trace, start_trace
from app.services.rate_limit_service import RateLimitService
from app.services.trace_service import TraceService

logger = get_logger("app.access")

_EXEMPT_RATE_LIMIT_PATHS = {"/", "/health", "/api/v1/health", "/docs", "/redoc", "/api/v1/openapi.json"}


def _resolve_rate_limit_identity(request: Request) -> str:
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            try:
                payload = decode_token(token)
                sub = payload.get("sub")
                if sub:
                    return f"user:{sub}"
            except Exception:
                pass
    client_host = request.client.host if request.client else "unknown"
    return f"ip:{client_host}"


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

        general_rl_headers = {}
        try:
            path_str = str(request.url.path or "")
            if path_str not in _EXEMPT_RATE_LIMIT_PATHS:
                active_settings = get_settings()
                general_rl_headers = RateLimitService.enforce(
                    user_key=_resolve_rate_limit_identity(request),
                    bucket="general",
                    limit=active_settings.RATE_LIMIT_GENERAL_PER_USER,
                    endpoint_label=f"{request.method} {path_str}",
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

            client_ip = request.client.host if request.client else "unknown"
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} "
                f"({process_time_ms:.2f}ms) [trace={trace.trace_id} client={client_ip}]"
            )
            return response
        except TooManyRequestsError as rl_exc:
            process_time_ms = (time.perf_counter() - start_time) * 1000.0
            finish_trace(trace, status_code=429, error=rl_exc.message)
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
            logger.error(
                f"{request.method} {request.url.path} -> FAILED ({process_time_ms:.2f}ms) [trace={trace.trace_id}]"
            )
            raise
        finally:
            from app.core.tracing import _active_trace_ctx, _span_stack_ctx

            _span_stack_ctx.reset(stack_token)
            _active_trace_ctx.reset(trace_token)
            correlation_id_ctx.reset(token)
