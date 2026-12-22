import contextvars
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
from typing import Callable, Dict, List, Optional, Tuple, Union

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
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[mK]")
_DEFAULT_LOG_DIR = Path(__file__).resolve().parents[3] / "logs"


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "")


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
    if low in {
        "agent invoke",
        "agent response",
        "tool call",
        "policy search",
        "citations",
        "media analysis",
        "database query run",
    }:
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


class FileStructuredFormatter(logging.Formatter):
    """Plain-text structured formatter for persisted `.log` files with full tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = self.formatTime(record, self.datefmt)
        corr_id = correlation_id_ctx.get()
        flow_action = getattr(record, "flow_action", None)
        flow_task = getattr(record, "flow_task", None)

        if flow_action is not None and flow_task is not None:
            msg = f"[{flow_action}] {_strip_ansi(str(flow_task))}"
        else:
            msg = _strip_ansi(record.getMessage())

        req_tag = f" [req={corr_id}]" if corr_id and f"req={corr_id}" not in msg else ""
        base_line = f"{timestamp} | {record.levelname:<8} | {record.name:<28} | {msg}{req_tag}"
        if record.exc_info:
            exc_text = _strip_ansi(self.formatException(record.exc_info)).strip()
            if exc_text:
                return f"{base_line}\n{exc_text}"
        return base_line


class TerminalFlowFilter(logging.Filter):
    """Keep terminal output focused on user actions, backend execution, agent traces, and errors."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "app.flow":
            return True
        if record.levelno >= logging.ERROR:
            return True
        return False


class CategoryLogFilter(logging.Filter):
    """Filter wrapper dispatching log records to a specialized `.log` file."""

    def __init__(self, predicate: Callable[[logging.LogRecord], bool]) -> None:
        super().__init__()
        self._predicate = predicate

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return bool(self._predicate(record))
        except Exception:
            return False


def _record_text_lower(record: logging.LogRecord) -> str:
    flow_action = getattr(record, "flow_action", None) or ""
    flow_task = getattr(record, "flow_task", None) or ""
    return f"{record.name} {flow_action} {flow_task} {record.getMessage()}".lower()


def _is_validation_record(record: logging.LogRecord) -> bool:
    name = record.name.lower()
    text = _record_text_lower(record)
    if name in {"app.quality_gate"} or name.startswith("agentic.guardrails"):
        return True
    return any(
        tok in text
        for tok in (
            "validation error",
            "input validation failed",
            "unprocessable",
            "422",
            "unsupported file format",
            "quality gate",
            "prompt injection",
            "guardrail",
            "blocked suspicious",
            "extraction validation",
            "flagged by quality",
        )
    )


def _is_llm_failure_record(record: logging.LogRecord) -> bool:
    name = record.name.lower()
    text = _record_text_lower(record)
    flow_action = str(getattr(record, "flow_action", "") or "").lower()
    if flow_action == "model failure timeout":
        return True
    if record.levelno >= logging.WARNING and (
        name.startswith("genai.")
        or name.startswith("agentic.")
        or name in {"app.chat_summary", "app.policies"}
        or name.startswith("app.services.chat")
    ):
        return True
    if record.levelno >= logging.WARNING and any(
        tok in text
        for tok in (
            "llm ",
            "llm_",
            "groq",
            "gemini",
            "ollama",
            "openai",
            "429",
            "rate limit",
            "rate_limit",
            "resource_exhausted",
            "quota",
            "model failure",
            "tool call failed",
            "fallback",
            "rerank",
        )
    ):
        return True
    return False


def _is_ocr_failure_record(record: logging.LogRecord) -> bool:
    name = record.name.lower()
    text = _record_text_lower(record)
    if record.levelno >= logging.WARNING and (
        name == "app.ocr"
        or name.startswith("ocr_module")
        or name in {"app.document_ingestion", "app.preprocessing"}
    ):
        return True
    if record.levelno >= logging.WARNING and any(
        tok in text
        for tok in ("ocr", "paddleocr", "rapidocr", "tesseract", "scanned pdf", "deep_translator")
    ):
        return True
    return False


def _is_vision_cv_record(record: logging.LogRecord) -> bool:
    name = record.name.lower()
    return (
        name.startswith("app.detection")
        or name.startswith("app.services.detection")
        or name.startswith("app.video")
        or name.startswith("app.workers.")
        or name in {"app.classification", "app.media", "app.preprocessing", "app.quality_gate"}
        or name.startswith("src.")
    )


def _is_auth_security_record(record: logging.LogRecord) -> bool:
    name = record.name.lower()
    text = _record_text_lower(record)
    flow_action = str(getattr(record, "flow_action", "") or "").lower()
    if name in {"app.services.auth", "app.auth.rate_limit", "app.services.audit"}:
        return True
    if "login" in flow_action or "logout" in flow_action:
        return True
    if record.levelno >= logging.WARNING and any(
        tok in text
        for tok in (
            "unauthorized",
            "forbidden",
            "401",
            "403",
            "login failed",
            "login rejected",
            "invalid email or password",
            "access denied",
            "rate limit",
        )
    ):
        return True
    return False


# Declarative category table: (filename, min_level, optional predicate filter)
LOG_CATEGORY_SPECS: Tuple[Tuple[str, int, Optional[Callable[[logging.LogRecord], bool]]], ...] = (
    ("all_events.log", logging.INFO, None),
    ("validation.log", logging.INFO, _is_validation_record),
    ("warnings.log", logging.WARNING, None),
    ("errors.log", logging.ERROR, None),
    ("llm_failures.log", logging.INFO, _is_llm_failure_record),
    ("ocr_failures.log", logging.INFO, _is_ocr_failure_record),
    ("vision_cv.log", logging.INFO, _is_vision_cv_record),
    ("auth_security.log", logging.INFO, _is_auth_security_record),
)


def _build_file_handlers(
    target_dir: Path,
    *,
    min_root_level: int,
    max_bytes: int,
    backup_count: int,
) -> List[logging.Handler]:
    target_dir.mkdir(parents=True, exist_ok=True)
    file_formatter = FileStructuredFormatter(datefmt="%Y-%m-%d %H:%M:%S")
    handlers: List[logging.Handler] = []
    for filename, cat_level, predicate in LOG_CATEGORY_SPECS:
        handler = RotatingFileHandler(
            filename=str(target_dir / filename),
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
            delay=True,
        )
        handler.setLevel(max(min_root_level, cat_level) if cat_level == logging.INFO else cat_level)
        handler.setFormatter(file_formatter)
        if predicate is not None:
            handler.addFilter(CategoryLogFilter(predicate))
        handlers.append(handler)
    return handlers


def get_log_directory() -> Path:
    """Resolve the active categorized `.log` output directory."""
    try:
        from app.config.settings import get_settings

        configured = getattr(get_settings(), "LOG_DIR", None)
        if configured:
            return Path(configured)
    except Exception:
        pass
    return _DEFAULT_LOG_DIR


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


def setup_logging(
    log_level: str = "INFO",
    *,
    log_dir: Optional[Union[Path, str]] = None,
    enable_file_logs: Optional[bool] = None,
    max_bytes: Optional[int] = None,
    backup_count: Optional[int] = None,
) -> Dict[str, Path]:
    """Configure console structured logging plus categorized rotating `.log` debug files."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    date_format = "%Y-%m-%d %H:%M:%S"

    formatter = StructuredFormatter(fmt="%(message)s", datefmt=date_format)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)
    console_handler.addFilter(TerminalFlowFilter())

    root_logger = logging.getLogger()
    for existing in list(root_logger.handlers):
        if isinstance(existing, RotatingFileHandler):
            try:
                existing.close()
            except Exception:
                pass

    active_handlers: List[logging.Handler] = [console_handler]
    created_paths: Dict[str, Path] = {}

    is_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
    cfg_enabled = True
    cfg_max_bytes = 5 * 1024 * 1024
    cfg_backups = 5
    try:
        from app.config.settings import get_settings

        active_settings = get_settings()
        cfg_enabled = bool(getattr(active_settings, "LOG_FILE_ENABLED", True))
        cfg_max_bytes = int(getattr(active_settings, "LOG_FILE_MAX_BYTES", cfg_max_bytes))
        cfg_backups = int(getattr(active_settings, "LOG_FILE_BACKUP_COUNT", cfg_backups))
    except Exception:
        pass

    should_enable_files = (
        enable_file_logs
        if enable_file_logs is not None
        else (cfg_enabled and (not is_pytest or log_dir is not None))
    )

    if should_enable_files:
        resolved_dir = Path(log_dir) if log_dir is not None else get_log_directory()
        file_handlers = _build_file_handlers(
            resolved_dir,
            min_root_level=level,
            max_bytes=int(max_bytes or cfg_max_bytes),
            backup_count=int(backup_count or cfg_backups),
        )
        active_handlers.extend(file_handlers)
        for spec_name, _, _ in LOG_CATEGORY_SPECS:
            created_paths[spec_name] = resolved_dir / spec_name

    root_logger.setLevel(level)
    root_logger.handlers = active_handlers

    # Forward library warnings/errors (without drowning INFO console chatter) to all active handlers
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
        noisy_logger.handlers = list(active_handlers)
        noisy_logger.setLevel(logging.WARNING)
        noisy_logger.propagate = False

    _print_terminal_header()
    return created_paths


def get_logger(name: str) -> logging.Logger:
    """Return a standard logger instance with given name."""
    return logging.getLogger(name)
