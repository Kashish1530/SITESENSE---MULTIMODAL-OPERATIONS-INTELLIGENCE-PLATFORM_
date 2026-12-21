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
from app.core.logging import StructuredFormatter, TerminalFlowFilter, highlight_links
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

