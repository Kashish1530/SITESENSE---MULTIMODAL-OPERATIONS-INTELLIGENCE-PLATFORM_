import contextvars
import logging
import os
import sys
from typing import Optional

# Context variable to propagate request correlation ID through async calls
correlation_id_ctx: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "correlation_id", default=None
)

_HEADER_PRINTED = False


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
        return f"{timestamp} | {action:<21} | {task}"


class TerminalFlowFilter(logging.Filter):
    """Keep terminal output focused on user actions, agent traces, and errors."""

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
    ):
        noisy_logger = logging.getLogger(noisy)
        noisy_logger.handlers = [console_handler]
        noisy_logger.setLevel(logging.WARNING)
        noisy_logger.propagate = False

    _print_terminal_header()


def get_logger(name: str) -> logging.Logger:
    """Return a standard logger instance with given name."""
    return logging.getLogger(name)
