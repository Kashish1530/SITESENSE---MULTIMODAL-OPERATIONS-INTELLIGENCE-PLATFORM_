import contextvars
import logging
import os
import re
import sys
from typing import Optional

# Context variable to propagate request correlation ID through async calls
correlation_id_ctx: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "correlation_id", default=None
)

_HEADER_PRINTED = False
_ANSI_INITIALIZED = False

_RESET = "\x1b[0m"
_DIM = "\x1b[2m"
_BOLD = "\x1b[1m"
_URL_STYLE = "\x1b[1;4;96m"  # Bold bright cyan underlined for observed links

_URL_PATTERN = re.compile(
    r"(https?://[^\s\])\"',>]+|(?<![\w.])(?:/api/v1/[^\s\])\"',>]+|/reports/[^\s\])\"',>]+))"
)


def _enable_windows_ansi() -> None:
    global _ANSI_INITIALIZED
    if _ANSI_INITIALIZED:
        return
    _ANSI_INITIALIZED = True
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def is_color_enabled() -> bool:
    """Return True when terminal ANSI colors/link highlights should be emitted."""
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("NO_COLOR"):
        return False
    _enable_windows_ansi()
    if os.getenv("SITESENSE_COLOR_LOGS") == "1" or os.getenv("FORCE_COLOR") == "1":
        return True
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


def highlight_links(text: str, *, use_color: Optional[bool] = None) -> str:
    """Highlight HTTP URLs and API/report links cleanly in terminal output."""
    if not text:
        return text
    enabled = is_color_enabled() if use_color is None else use_color
    if not enabled:
        return text
    return _URL_PATTERN.sub(lambda m: f"{_URL_STYLE}{m.group(0)}{_RESET}", text)


def _action_color(action: str) -> str:
    low = (action or "").lower()
    if "fail" in low or "error" in low:
        return "\x1b[1;91m"  # Bold bright red
    if "warn" in low or "timeout" in low or "fallback" in low:
        return "\x1b[1;93m"  # Bold yellow
    if low.startswith("user "):
        return "\x1b[1;96m"  # Bold bright cyan
    if low.startswith("backend done") or low.startswith("job done") or low == "database save":
        return "\x1b[1;92m"  # Bold bright green
    if low.startswith("backend") or low.startswith("job"):
        return "\x1b[92m"  # Green
    if low in {"agent invoke", "agent response", "tool call", "policy search", "citations", "media analysis", "database query run"}:
        return "\x1b[1;95m"  # Bold magenta
    if low in {"system", "report generated", "ticket action"}:
        return "\x1b[1;94m"  # Bold blue
    return "\x1b[97m"


class StructuredFormatter(logging.Formatter):
    """Formats terminal output as `time | action | task performed`."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = self.formatTime(record, self.datefmt)
        flow_action = getattr(record, "flow_action", None)
        flow_task = getattr(record, "flow_task", None)
        if flow_action is not None and flow_task is not None:
            action = str(flow_action)
            task = str(flow_task)
        else:
            corr_id = correlation_id_ctx.get()
            corr_suffix = f" [req={corr_id}]" if corr_id else ""
            raw_msg = " ".join(record.getMessage().splitlines()).strip()
            if record.exc_info and not raw_msg:
                raw_msg = self.formatException(record.exc_info)
            action = record.levelname.lower()
            task = f"{record.name}: {raw_msg}{corr_suffix}" if raw_msg else record.name

        if not is_color_enabled():
            return f"{timestamp} | {action:<21} | {task}"

        ts_styled = f"{_DIM}{timestamp}{_RESET}"
        act_styled = f"{_action_color(action)}{action:<21}{_RESET}"
        task_styled = highlight_links(task, use_color=True)
        return f"{ts_styled} | {act_styled} | {task_styled}"


class TerminalFlowFilter(logging.Filter):
    """Keep terminal output focused on user actions, backend execution, agent traces, and errors."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "app.flow":
            return True
        if record.levelno >= logging.ERROR:
            return True
        return False


def _print_terminal_header() -> None:
    global _HEADER_PRINTED
    if _HEADER_PRINTED or os.getenv("PYTEST_CURRENT_TEST"):
        return
    _HEADER_PRINTED = True
    try:
        if is_color_enabled():
            sys.stdout.write(
                f"{_BOLD}{'time':<19} | {'action':<21} | task performed{_RESET}\n"
                f"{_DIM}{'-' * 19}-+-{'-' * 21}-+-{'-' * 62}{_RESET}\n"
            )
        else:
            sys.stdout.write(
                "time                | action                | task performed\n"
                "--------------------+-----------------------+--------------------------------------------------------------\n"
            )
        sys.stdout.flush()
    except Exception:
        pass


def setup_logging(log_level: str = "INFO") -> None:
    """Configure root and application loggers for structured `time | action | task performed` console output."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    date_format = "%Y-%m-%d %H:%M:%S"

    formatter = StructuredFormatter(fmt="%(message)s", datefmt=date_format)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)
    console_handler.addFilter(TerminalFlowFilter())

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers = [console_handler]

    # Silence noisy HTTP/transport/model library chatter on the terminal
    for noisy in (
        "uvicorn.access",
        "uvicorn.error",
        "watchfiles",
        "httpx",
        "httpcore",
        "urllib3",
        "sqlalchemy.engine",
        "sentence_transformers",
        "huggingface_hub",
        "transformers",
        "torch",
    ):
        noisy_logger = logging.getLogger(noisy)
        noisy_logger.handlers = [console_handler]
        noisy_logger.setLevel(logging.WARNING)
        noisy_logger.propagate = False

    _print_terminal_header()


def get_logger(name: str) -> logging.Logger:
    """Return a standard logger instance with given name."""
    return logging.getLogger(name)
