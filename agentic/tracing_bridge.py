"""
Bridge module allowing `agentic` and `genai` layers to emit hierarchical tracing
spans into the backend `app.core.tracing` collector with safe fallback when run standalone.
"""

from contextlib import contextmanager
from pathlib import Path
import sys
from typing import Any, Dict, Generator, Optional

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

try:
    from app.core.tracing import (  # type: ignore
        ensure_root_trace,
        get_current_trace,
        get_current_trace_id,
        link_agent_run,
        log_flow_step,
        trace_span,
    )
except Exception:
    @contextmanager
    def trace_span(
        service: str,
        name: str,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> Generator[None, None, None]:
        yield None

    @contextmanager
    def ensure_root_trace(
        root_name: str,
        *,
        service: str = "agent",
        attributes: Optional[Dict[str, Any]] = None,
    ) -> Generator[Any, None, None]:
        yield None, False

    def get_current_trace() -> Any:
        return None

    def get_current_trace_id() -> Optional[str]:
        return None

    def link_agent_run(agent_run_id: Optional[str]) -> None:
        return None

    def log_flow_step(
        stage: str,
        message: str,
        *,
        level: str = "info",
        trace_id: Optional[str] = None,
        action: Optional[str] = None,
        **fields: Any,
    ) -> None:
        return None
