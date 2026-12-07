import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from app.core.logging import correlation_id_ctx, get_logger
from app.core.tracing import finish_trace, start_trace
from app.services.trace_service import TraceService

logger = get_logger("app.access")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to assign correlation/trace IDs, record root HTTP spans, and log timings."""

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

        try:
            response = await call_next(request)
            process_time_ms = (time.perf_counter() - start_time) * 1000.0

            # Attach correlation & trace headers to outgoing response
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Trace-ID"] = trace.trace_id
            response.headers["X-Process-Time-Ms"] = f"{process_time_ms:.2f}"

            if not trace.deferred:
                finish_trace(trace, status_code=response.status_code)

            client_ip = request.client.host if request.client else "unknown"
            logger.info(
                f"{request.method} {request.url.path} -> {response.status_code} "
                f"({process_time_ms:.2f}ms) [trace={trace.trace_id} client={client_ip}]"
            )
            return response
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
