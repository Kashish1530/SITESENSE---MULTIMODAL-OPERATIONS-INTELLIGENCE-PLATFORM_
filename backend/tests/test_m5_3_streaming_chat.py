from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[2]
_BACKEND = _ROOT / "backend"
for p in (str(_ROOT), str(_BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.agent_review import AgentRun
from app.models.users_sites import User
from app.schemas.chat import ChatSessionCreate
from app.services.chat_service import ChatService
from agentic.core import SiteSenseAgent
from agentic.tools import registry


class _FakeStreamAgentCompletions:
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            tc = SimpleNamespace(
                id="call_stream_1",
                function=SimpleNamespace(
                    name="analyse_media",
                    arguments=json.dumps({"site_id": "Site 7", "date_filter": "Tuesday"}),
                ),
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="Querying visual findings", tool_calls=[tc]))],
                usage=SimpleNamespace(total_tokens=30),
            )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Site 7 logged a forklift detection in Zone B.",
                        tool_calls=None,
                    )
                )
            ],
            usage=SimpleNamespace(total_tokens=45),
        )


class _FakeLLMClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeStreamAgentCompletions())


def _parse_sse_events(raw_text: str):
    events = []
    for block in raw_text.strip().split("\n\n"):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        data_lines = [l[5:].strip() for l in lines if l.startswith("data:")]
        if not data_lines:
            continue
        events.append(json.loads("\n".join(data_lines)))
    return events


def test_agent_run_emits_live_route_tool_and_progressive_token_events(monkeypatch):
    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(
        registry,
        "execute",
        lambda fn_name, fn_args: {
            "success": True,
            "result": {"found": True, "count": 1, "detections": [{"class_name": "forklift"}]},
        },
    )

    events = []
    agent = SiteSenseAgent(llm_client=_FakeLLMClient())
    result = agent.run(
        question="What was detected at Site 7 on Tuesday?",
        log_run=False,
        use_cache=False,
        event_callback=events.append,
    )

    types = [e.get("type") for e in events]
    assert "route" in types
    tool_events = [e for e in events if e.get("type") == "tool"]
    assert len(tool_events) >= 2
    assert tool_events[0]["phase"] == "start"
    assert tool_events[0]["tool"] == "analyse_media"
    assert tool_events[1]["phase"] == "complete"
    assert tool_events[1]["tool"] == "analyse_media"

    token_events = [e for e in events if e.get("type") == "token"]
    assert len(token_events) >= 2
    reconstructed = "".join(e["text"] for e in token_events)
    assert reconstructed == result["answer"]


def test_streaming_chat_endpoint_emits_sse_tools_tokens_and_persists_audit_run():
    db = SessionLocal()
    try:
        user = User(
            email=f"stream_user_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=hash_password("StreamPass123!"),
            role="admin",
            full_name="Stream Tester",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        session = ChatService.create_session(db, user, ChatSessionCreate(title="SSE Stream Session"))
        user_email = user.email
        session_id = str(session.id)
    finally:
        db.close()

    with TestClient(app) as client:
        tok = client.post(
            "/api/v1/auth/login",
            json={"email": user_email, "password": "StreamPass123!"},
        ).json()["access_token"]

        with client.stream(
            "POST",
            f"/api/v1/chat/sessions/{session_id}/messages/stream",
            headers={"Authorization": f"Bearer {tok}"},
            json={"content": "What does Clause 4.2 say about emergency walkways?"},
        ) as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            assert resp.headers.get("cache-control") == "no-cache"
            raw_sse = "".join(resp.iter_text())

        events = _parse_sse_events(raw_sse)
        event_types = [e["type"] for e in events]
        assert "status" in event_types
        assert "route" in event_types
        assert any(e["type"] == "tool" and e.get("phase") == "start" for e in events)
        assert any(e["type"] == "tool" and e.get("phase") == "complete" for e in events)

        token_chunks = [e["text"] for e in events if e["type"] == "token"]
        assert len(token_chunks) >= 3
        streamed_text = "".join(token_chunks)

        assert "citations" in event_types
        done_evt = next(e for e in events if e["type"] == "done")
        assert done_evt["assistant_message"]["content"] == streamed_text
        assert done_evt["audit_run_id"] is not None

        # Verify persisted AgentRun exists for audit reconstruction
        verify_db = SessionLocal()
        try:
            persisted = (
                verify_db.query(AgentRun)
                .filter(AgentRun.id == uuid.UUID(done_evt["audit_run_id"]))
                .first()
            )
            assert persisted is not None
            assert persisted.output == streamed_text
        finally:
            verify_db.close()
