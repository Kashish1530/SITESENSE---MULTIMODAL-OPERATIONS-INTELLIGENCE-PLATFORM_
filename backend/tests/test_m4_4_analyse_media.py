from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agentic.core import SiteSenseAgent
from agentic.security import ToolContext, reset_tool_context, set_tool_context
from agentic.tools.analyse_media import analyse_media
from agentic.tools.registry import registry


def _set_authenticated_context(role="admin"):
    """Merged tools are fail-closed without an authenticated caller context."""
    return set_tool_context(ToolContext.create(user_id="user-1", role=role))


class _FakeCursor:
    def __init__(self, responses):
        self._responses = list(responses)
        self.executed_queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.executed_queries.append((query, list(params or [])))

    def fetchall(self):
        return self._responses.pop(0) if self._responses else []

    def fetchone(self):
        rows = self.fetchall()
        return rows[0] if rows else None


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self, *args, **kwargs):
        return self._cursor


class _FakeCompletions:
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            tc = SimpleNamespace(
                id="call_analyse_media_1",
                function=SimpleNamespace(
                    name="analyse_media",
                    arguments=json.dumps({"site_id": "Site 7", "date_filter": "Tuesday"}),
                ),
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
                usage=SimpleNamespace(total_tokens=48),
            )

        # Final answer or synthesis response citing the tool observations
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            "At Site 7 on Tuesday, vision analysis detected a `forklift` (94% confidence) "
                            "and a `pallet` (91% confidence) in Zone B.\n\n"
                            "- **Zone Evaluation:** `Clear Walkway Rule` failed (blocked aisle).\n"
                            "- **Tracking:** Track #12 (`forklift`) dwell time 18.4s (frames 10-290).\n"
                            "- **Annotated Evidence:** `uploads/site7/annotated_med-777.jpg` "
                            "(`/api/v1/media/med-777/annotated`)."
                        ),
                        tool_calls=None,
                    )
                )
            ],
            usage=SimpleNamespace(total_tokens=72),
        )


class _FakeLLMClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeCompletions())


def test_analyse_media_retrieves_detections_zone_evaluations_tracking_and_annotated_paths(monkeypatch):
    ts_tuesday = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)
    det_rows = [
        {
            "site_id": "site-7-uuid",
            "site_name": "Site 7",
            "inspection_id": "insp-701",
            "inspection_status": "completed",
            "inspection_created_at": ts_tuesday,
            "media_id": "med-777",
            "media_type": "image",
            "media_path": "uploads/site7/frame_tuesday.jpg",
            "media_created_at": ts_tuesday,
            "detection_id": "det-101",
            "class_name": "forklift",
            "bbox": [120, 80, 340, 290],
            "confidence": 0.94,
            "zone": "Zone B",
            "frame_no": 10,
            "track_id": 12,
            "detected_at": ts_tuesday,
        }
    ]
    finding_rows = [
        {
            "finding_id": "find-501",
            "inspection_id": "insp-701",
            "site_name": "Site 7",
            "rule_name": "Clear Walkway Rule",
            "rule_type": "clear_zone",
            "policy_ref": "Clause 3.1",
            "status": "fail",
            "severity": "high",
            "reasoning": "Forklift detected inside Zone B walkway.",
            "evidence_ids": ["med-777"],
            "created_at": ts_tuesday,
        }
    ]
    tracking_rows = [
        {
            "tracking_id": "trk-901",
            "media_id": "med-777",
            "track_id": 12,
            "class_name": "forklift",
            "start_frame": 10,
            "end_frame": 290,
            "dwell_time_seconds": 18.4,
            "counting_line_crossed": True,
            "created_at": ts_tuesday,
            "media_path": "uploads/site7/frame_tuesday.jpg",
            "media_type": "image",
            "site_name": "Site 7",
            "inspection_id": "insp-701",
        }
    ]

    fake_cur = _FakeCursor([det_rows, finding_rows, tracking_rows])
    monkeypatch.setattr("agentic.tools.analyse_media.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.tools.analyse_media.psycopg2.connect", lambda url: _FakeConnection(fake_cur))

    _ctx_token = _set_authenticated_context()
    try:
        res = analyse_media(site_id="Site 7", date_filter="Tuesday")
    finally:
        reset_tool_context(_ctx_token)

    assert res["success"] is True
    assert res["found"] is True
    assert res["count"] == 1
    assert res["detections"][0]["class_name"] == "forklift"
    assert res["detections"][0]["annotated_output_path"] == "uploads/site7/annotated_med-777.jpg"
    assert res["detections"][0]["annotated_evidence_url"] == "/api/v1/media/med-777/annotated"
    assert len(res["zone_evaluations"]) >= 2
    assert res["zone_evaluations"][0]["rule_name"] == "Clear Walkway Rule"
    assert res["tracking_results"][0]["track_id"] == 12
    assert res["tracking_results"][0]["dwell_time_seconds"] == 18.4
    assert res["annotated_output_paths"][0]["annotated_output_path"] == "uploads/site7/annotated_med-777.jpg"
    # Verify Tuesday (PG DOW=2) was applied in SQL
    assert any(2 in params for _, params in fake_cur.executed_queries)


def test_analyse_media_runs_direct_image_analysis_and_saves_annotated_output(tmp_path):
    img_path = tmp_path / "site7_sample.jpg"
    Image.new("RGB", (320, 240), color=(220, 220, 220)).save(img_path)

    mock_dets = [
        {
            "class_name": "pallet",
            "confidence": 0.92,
            "bbox": [30.0, 40.0, 180.0, 190.0],
            "zone": "Loading Dock",
        }
    ]

    _ctx_token = _set_authenticated_context()
    try:
        with patch(
            "app.services.detection_service.DetectionService.run_inference_on_file",
            return_value=(mock_dets, 14.5),
        ):
            res = analyse_media(image_path=str(img_path))
    finally:
        reset_tool_context(_ctx_token)

    assert res["success"] is True
    assert res["found"] is True
    assert res["analysis_source"] == "executed"
    assert res["count"] == 1
    assert res["detections"][0]["class_name"] == "pallet"
    expected_annotated = tmp_path / "annotated_site7_sample.jpg"
    assert expected_annotated.exists()
    assert res["annotated_output_paths"][0]["annotated_output_path"] == str(expected_annotated)


def test_agent_answers_site_7_tuesday_using_analyse_media_and_cites_annotated_image(monkeypatch):
    ts_tuesday = datetime(2026, 12, 1, 14, 30, tzinfo=timezone.utc)
    det_rows = [
        {
            "site_id": "site-7-uuid",
            "site_name": "Site 7",
            "inspection_id": "insp-701",
            "inspection_status": "completed",
            "inspection_created_at": ts_tuesday,
            "media_id": "med-777",
            "media_type": "image",
            "media_path": "uploads/site7/frame_tuesday.jpg",
            "media_created_at": ts_tuesday,
            "detection_id": "det-101",
            "class_name": "forklift",
            "bbox": [120, 80, 340, 290],
            "confidence": 0.94,
            "zone": "Zone B",
            "frame_no": 10,
            "track_id": 12,
            "detected_at": ts_tuesday,
        }
    ]
    fake_cur = _FakeCursor([det_rows, [], []])
    monkeypatch.setattr("agentic.tools.analyse_media.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.tools.analyse_media.psycopg2.connect", lambda url: _FakeConnection(fake_cur))
    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)

    agent = SiteSenseAgent(llm_client=_FakeLLMClient())
    result = agent.run(
        question="What was detected at Site 7 on Tuesday?",
        user_id="user-1",
        user_role="admin",
        log_run=False,
    )

    assert result["route"] == "vision"
    assert any(t["tool"] == "analyse_media" for t in result["tools_called"])
    assert "forklift" in result["answer"].lower()
    assert "annotated_med-777.jpg" in result["answer"]
    assert "analyse_media" in [s["function"]["name"] for s in registry.get_all_schemas()]
