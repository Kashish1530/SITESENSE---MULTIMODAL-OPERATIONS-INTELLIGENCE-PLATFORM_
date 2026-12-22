"""Tests for `time | action | task performed` terminal logging and UI interaction traces."""

import logging
import sys
from pathlib import Path
from types import SimpleNamespace
import uuid

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _PROJECT_ROOT / "backend"
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.api.v1.endpoints.traces import UiEventTracePayload, record_ui_event
from app.core.logging import (
    StructuredFormatter,
    TerminalFlowFilter,
    correlation_id_ctx,
    highlight_links,
    setup_logging,
)
from app.core.tracing import log_flow_step


def _format_flow_record(record: logging.LogRecord) -> str:
    fmt = StructuredFormatter(fmt="%(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    return fmt.format(record)


def test_terminal_flow_formatter_outputs_time_action_task_columns(caplog):
    with caplog.at_level("INFO", logger="app.flow"):
        log_flow_step("AUTH", "User login through login page : Admin", role="admin")
        log_flow_step("UI_CLICK", "User clicked button : Approve Tickets", page="Dashboard")
        log_flow_step("CHAT", "User sends query : 'List PPE rules'")
        log_flow_step("POLICY", "Policy search 'PPE' -> 2 hit(s)", matches="PPE.pdf p.2")
        log_flow_step("DB_QUERY", "Database query run : SELECT * FROM sites", rows=3, latency_ms=12.5)
        log_flow_step("TOOL", "Tool call : query_database", output="rows=3", latency_ms=15.0)
        log_flow_step("MODEL_FAIL", "LLM fallback triggered on groq/gpt-oss-20b: RateLimitError", level="warning")
        log_flow_step("LLM", "Response generated (completed): 'Wear helmets in Zone A.'", model="gemini-3.5-flash-lite")
        log_flow_step("CITATIONS", "Citations (1) : PPE.pdf (p.2)")

    flow_records = [r for r in caplog.records if r.name == "app.flow"]
    formatted = [_format_flow_record(r) for r in flow_records]

    expected_actions = [
        "user login",
        "user click button",
        "user query send",
        "policy search",
        "database query run",
        "tool call",
        "model failure timeout",
        "agent response",
        "citations",
    ]
    assert len(formatted) == len(expected_actions)
    for line, expected_action in zip(formatted, expected_actions):
        parts = [p.strip() for p in line.split("|")]
        assert len(parts) == 3
        assert len(parts[0]) == 19  # YYYY-MM-DD HH:MM:SS
        assert parts[1] == expected_action
        assert len(parts[2]) > 0


def test_terminal_flow_filter_suppresses_http_chatter_but_allows_flow_and_errors():
    filt = TerminalFlowFilter()
    flow_rec = logging.LogRecord("app.flow", logging.INFO, __file__, 1, "flow msg", (), None)
    access_rec = logging.LogRecord("app.access", logging.INFO, __file__, 1, "GET /health -> 200", (), None)
    uvicorn_rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "GET /api -> 200", (), None)
    error_rec = logging.LogRecord("app.main", logging.ERROR, __file__, 1, "DB connection failed", (), None)

    assert filt.filter(flow_rec) is True
    assert filt.filter(access_rec) is False
    assert filt.filter(uvicorn_rec) is False
    assert filt.filter(error_rec) is True


def test_record_ui_event_handles_button_clicks_and_logout(caplog):
    user = SimpleNamespace(id=uuid.uuid4(), name="Kashish Admin", role="admin")
    with caplog.at_level("INFO", logger="app.flow"):
        record_ui_event(
            UiEventTracePayload(
                event_type="button_click",
                tab_name="Export PDF",
                portal="standard",
                details={"page": "Report Viewer"},
            ),
            current_user=user,
        )
        record_ui_event(
            UiEventTracePayload(event_type="logout", tab_name="Logout", portal="standard"),
            current_user=user,
        )

    flow_records = [r for r in caplog.records if r.name == "app.flow"]
    lines = [_format_flow_record(r) for r in flow_records]
    assert any("| user click button     | User clicked button : Export PDF" in ln for ln in lines)
    assert any("| user logout           | User logged out : Kashish Admin" in ln for ln in lines)


def test_record_ui_event_supports_anonymous_submit_and_file_change(caplog):
    with caplog.at_level("INFO", logger="app.flow"):
        record_ui_event(
            UiEventTracePayload(
                event_type="form_submit",
                tab_name="Sign In",
                portal="standard",
                details={"page": "Login"},
            ),
            current_user=None,
        )
        record_ui_event(
            UiEventTracePayload(
                event_type="file_select",
                tab_name="Selected file(s): site.jpg",
                portal="standard",
                details={"page": "Upload", "count": 1},
            ),
            current_user=None,
        )

    lines = [_format_flow_record(r) for r in caplog.records if r.name == "app.flow"]
    assert any("| user submit form      | User submitted : Sign In" in ln for ln in lines)
    assert any("| user select/change    | User changed : Selected file(s): site.jpg" in ln for ln in lines)


def test_highlight_links_highlights_urls_when_enabled():
    text = "Open http://localhost:5173 or call /api/v1/inspections now"
    plain = highlight_links(text, use_color=False)
    colored = highlight_links(text, use_color=True)
    assert plain == text
    assert "\x1b[1;4;96mhttp://localhost:5173\x1b[0m" in colored
    assert "\x1b[1;4;96m/api/v1/inspections\x1b[0m" in colored


def test_categorized_rotating_log_files_capture_all_event_types(tmp_path):
    """Verify validation, warning, error, LLM failure, OCR failure, CV, and auth logs persist separately."""
    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    saved_level = root_logger.level
    req_token = correlation_id_ctx.set("req-test-42")
    try:
        log_paths = setup_logging("INFO", log_dir=tmp_path, enable_file_logs=True)
        assert set(log_paths.keys()) == {
            "all_events.log",
            "validation.log",
            "warnings.log",
            "errors.log",
            "llm_failures.log",
            "ocr_failures.log",
            "vision_cv.log",
            "auth_security.log",
        }

        logging.getLogger("app.handlers").info("Validation error on POST /api/v1/rules: missing field")
        logging.getLogger("app.quality_gate").warning("Media flagged by quality gate: blurry image")
        logging.getLogger("genai.llm_client").warning(
            "LLM recoverable error on groq/gpt-oss-20b (RateLimitError): 429 quota exceeded; trying next fallback target."
        )
        logging.getLogger("app.ocr").error("OCR extraction failed on scanned permit PDF")
        logging.getLogger("app.detection_service").warning("YOLO fallback to secondary model best_2.pt")
        logging.getLogger("app.services.auth").warning("Failed login attempt: incorrect password")
        try:
            raise RuntimeError("Synthetic pipeline crash")
        except RuntimeError:
            logging.getLogger("app.workers.image_tasks").exception("Unhandled worker error")

        for h in root_logger.handlers:
            h.flush()

        all_txt = (tmp_path / "all_events.log").read_text(encoding="utf-8")
        val_txt = (tmp_path / "validation.log").read_text(encoding="utf-8")
        warn_txt = (tmp_path / "warnings.log").read_text(encoding="utf-8")
        err_txt = (tmp_path / "errors.log").read_text(encoding="utf-8")
        llm_txt = (tmp_path / "llm_failures.log").read_text(encoding="utf-8")
        ocr_txt = (tmp_path / "ocr_failures.log").read_text(encoding="utf-8")
        cv_txt = (tmp_path / "vision_cv.log").read_text(encoding="utf-8")
        auth_txt = (tmp_path / "auth_security.log").read_text(encoding="utf-8")

        assert "[req=req-test-42]" in all_txt
        assert "\x1b[" not in all_txt  # ANSI escapes must never pollute .log files

        assert "Validation error on POST /api/v1/rules" in val_txt
        assert "Media flagged by quality gate" in val_txt

        assert "RateLimitError" in warn_txt
        assert "YOLO fallback" in warn_txt
        assert "Validation error" not in warn_txt

        assert "OCR extraction failed" in err_txt
        assert "RuntimeError: Synthetic pipeline crash" in err_txt
        assert "RateLimitError" not in err_txt

        assert "groq/gpt-oss-20b" in llm_txt
        assert "OCR extraction failed" not in llm_txt

        assert "OCR extraction failed" in ocr_txt
        assert "groq/gpt-oss-20b" not in ocr_txt

        assert "YOLO fallback" in cv_txt
        assert "Unhandled worker error" in cv_txt

        assert "Failed login attempt" in auth_txt
        assert "OCR extraction failed" not in auth_txt
    finally:
        correlation_id_ctx.reset(req_token)
        for h in list(root_logger.handlers):
            if h not in saved_handlers:
                try:
                    h.close()
                except Exception:
                    pass
        root_logger.handlers = saved_handlers
        root_logger.setLevel(saved_level)


