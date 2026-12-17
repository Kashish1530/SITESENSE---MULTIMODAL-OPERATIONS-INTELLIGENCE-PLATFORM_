"""M4.11 complete audit persistence and reconstruction tests.

Structured per-tool records and run-level usage are stored in one chat row.
Legacy rows remain readable with defaults for fields they never stored.
"""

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

from app.core.security import hash_password as get_password_hash
from app.db.session import SessionLocal
from app.main import app
from app.models.agent_review import ChatMessage
from app.models.users_sites import Company, User
from app.schemas.chat import ChatSessionCreate
from app.services.chat_service import ChatService
from agentic.core import SiteSenseAgent


def test_chat_message_reconstructs_legacy_and_detailed_tool_records():
    legacy = ChatMessage(
        id=uuid.uuid4(),
        tool_name=["search_policies"],
        result=[{"found": True}],
    ).iter_tool_calls()
    assert legacy[0]["tool_name"] == "search_policies"
    assert legacy[0]["arguments"] == {}
    assert legacy[0]["result"] == {"found": True}

    detailed = ChatMessage(
        id=uuid.uuid4(),
        tool_name=["analyse_media"],
        result=[
            {
                "id": "call-1",
                "step_index": 1,
                "tool_name": "analyse_media",
                "arguments": {"site_id": "Site 7"},
                "result": {"count": 2},
                "status": "success",
                "latency_ms": 25.5,
            }
        ],
    ).iter_tool_calls()
    assert detailed[0]["arguments"] == {"site_id": "Site 7"}
    assert detailed[0]["result"] == {"count": 2}
    assert detailed[0]["status"] == "success"
    assert detailed[0]["latency_ms"] == 25.5


class _FakeSqlCursor:
    def __init__(self, return_run_id: str):
        self.return_run_id = return_run_id
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, tuple(params or ())))

    def fetchone(self):
        return (self.return_run_id,)


class _FakeSqlConn:
    def __init__(self, cursor: _FakeSqlCursor):
        self._cursor = cursor
        self.autocommit = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self._cursor


class _FakeReActCompletions:
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            tc = SimpleNamespace(
                id="call_tool_1",
                function=SimpleNamespace(
                    name="analyse_media",
                    arguments=json.dumps({"site_id": "Site 7", "date_filter": "Tuesday"}),
                ),
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="Checking Site 7 detections", tool_calls=[tc]))],
                usage=SimpleNamespace(total_tokens=42),
            )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Site 7 logged 1 forklift detection in Zone B.",
                        tool_calls=None,
                    )
                )
            ],
            usage=SimpleNamespace(total_tokens=58),
        )


class _FakeLLMClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeReActCompletions())


def test_log_agent_run_persists_route_metrics_and_ordered_tool_calls(monkeypatch):
    fake_cur = _FakeSqlCursor(return_run_id="11111111-1111-1111-1111-111111111111")
    monkeypatch.setattr("agentic.core.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.core.psycopg2.connect", lambda url: _FakeSqlConn(fake_cur))
    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    from agentic.tools import registry
    monkeypatch.setattr(
        registry,
        "execute",
        lambda fn_name, fn_args: {
            "success": True,
            "result": {"found": True, "count": 1, "detections": [{"class_name": "forklift"}]},
        },
    )

    agent = SiteSenseAgent(llm_client=_FakeLLMClient(), cost_per_1k_tokens=0.002)
    res = agent.run(
        question="What was detected at Site 7 on Tuesday?",
        user_id=None,
        log_run=True,
        use_cache=False,
    )

    assert res["audit_run_id"] == "11111111-1111-1111-1111-111111111111"
    # One consolidated chat_messages insert (no separate tool-call inserts,
    # and no session UPDATE for the non-UUID default session).
    assert len(fake_cur.executed) == 1

    run_sql, run_params = fake_cur.executed[0]
    assert "INSERT INTO public.chat_messages" in run_sql
    assert "route" in run_sql and "total_tokens" in run_sql and "cost_usd" in run_sql and "total_latency_ms" in run_sql
    assert "tool_name" in run_sql and "result" in run_sql
    assert "What was detected at Site 7 on Tuesday?" in run_params
    assert "vision" in run_params
    assert 100 in run_params  # 42 + 58 tokens

    json_params = [p for p in run_params if isinstance(p, str) and p.startswith("[")]
    assert json.dumps(["analyse_media"]) in json_params
    tool_records = [json.loads(p) for p in json_params if p != json.dumps(["analyse_media"])]
    assert tool_records and tool_records[0][0]["tool_name"] == "analyse_media"
    assert tool_records[0][0]["arguments"] == {"site_id": "Site 7", "date_filter": "Tuesday"}
    assert tool_records[0][0]["result"]["detections"][0]["class_name"] == "forklift"
    assert tool_records[0][0]["status"] == "success"
    assert isinstance(tool_records[0][0]["latency_ms"], float)


def test_agent_audit_trail_api_reconstructs_past_run_and_enforces_rbac(monkeypatch):
    db = SessionLocal()
    try:
        company = Company(name=f"Audit Co {uuid.uuid4().hex[:6]}", code=f"AU{uuid.uuid4().hex[:4].upper()}")
        db.add(company)
        db.flush()

        admin = User(
            email=f"audit_admin_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=get_password_hash("AdminPass123!"),
            role="admin",
            full_name="Audit Admin",
            company_id=company.id,
        )
        field_user = User(
            email=f"audit_field_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=get_password_hash("FieldPass123!"),
            role="employee",
            full_name="Audit Field User",
            company_id=company.id,
        )
        other_user = User(
            email=f"audit_other_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=get_password_hash("OtherPass123!"),
            role="employee",
            full_name="Other Employee",
            company_id=company.id,
        )
        db.add_all([admin, field_user, other_user])
        db.commit()
        db.refresh(admin)
        db.refresh(field_user)
        db.refresh(other_user)

        session = ChatService.create_session(db, field_user, ChatSessionCreate(title="Audit Reconstruction Test"))

        # Persist one consolidated chat turn carrying the audit payload.
        run = ChatMessage(
            session_id=session.id,
            user_id=field_user.id,
            user_message="Compare forklift policy with detections at Site 7.",
            assistant_response="Forklifts must park safely [Forklift_Policy.pdf, Page 10]. Site 7 has 1 detection.",
            route="hybrid",
            total_tokens=485,
            cost_usd=0.0014,
            cost_source="estimated",
            total_latency_ms=1320.5,
            tool_name=["search_policies", "analyse_media"],
            result=[
                {
                    "id": str(uuid.uuid4()),
                    "step_index": 1,
                    "tool_name": "search_policies",
                    "arguments": {"query": "forklift parking policy"},
                    "result": {"found": True, "count": 1, "results": [{"source_file": "Forklift_Policy.pdf", "page_number": 10}]},
                    "status": "success",
                    "latency_ms": 80.5,
                },
                {
                    "id": str(uuid.uuid4()),
                    "step_index": 2,
                    "tool_name": "analyse_media",
                    "arguments": {"site_id": "Site 7", "class_name": "forklift"},
                    "result": {"success": True, "found": True, "count": 1, "detections": [{"class_name": "forklift"}]},
                    "status": "success",
                    "latency_ms": 120.0,
                },
            ],
        )
        db.add(run)
        db.commit()
        session_id_str = str(session.id)
        admin_email = admin.email
        field_email = field_user.email
        other_email = other_user.email
        admin_id = admin.id
        field_id = field_user.id
        other_id = other_user.id
        run_id_str = str(run.id)
    finally:
        db.close()

    with TestClient(app) as client:
        # Direct tokens (the conftest `client` fixture's login rate-limiter
        # override does not apply to this locally-constructed TestClient).
        from app.core.security import create_access_token

        tok_owner = create_access_token(field_id, field_email, "employee")
        tok_other = create_access_token(other_id, other_email, "employee")
        tok_admin = create_access_token(admin_id, admin_email, "admin")

        # Owner lists runs
        list_res = client.get(
            "/api/v1/chat/agent-runs",
            headers={"Authorization": f"Bearer {tok_owner}"},
        )
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["total"] >= 1
        matching = [item for item in body["items"] if item["id"] == run_id_str]
        assert len(matching) == 1

        # Reconstruct single run
        detail_res = client.get(
            f"/api/v1/chat/agent-runs/{run_id_str}",
            headers={"Authorization": f"Bearer {tok_owner}"},
        )
        assert detail_res.status_code == 200
        rec = detail_res.json()
        assert rec["question"] == "Compare forklift policy with detections at Site 7."
        assert rec["route"] == "hybrid"
        assert rec["total_tokens"] == 485
        assert rec["estimated_cost_usd"] == 0.0014
        assert rec["latency_ms"] == 1320.5
        assert "Forklift_Policy.pdf" in rec["output"]
        assert rec["tool_count"] == 2
        assert [t["tool_name"] for t in rec["tool_calls"]] == ["search_policies", "analyse_media"]
        assert rec["tool_calls"][0]["arguments"] == {"query": "forklift parking policy"}
        assert rec["tool_calls"][0]["latency_ms"] == 80.5
        assert rec["tool_calls"][0]["status"] == "success"
        assert rec["tool_calls"][1]["arguments"] == {"site_id": "Site 7", "class_name": "forklift"}
        assert rec["tool_calls"][1]["result"]["detections"][0]["class_name"] == "forklift"

        # Other employee is forbidden from inspecting field_user's audit run
        forbidden_res = client.get(
            f"/api/v1/chat/agent-runs/{run_id_str}",
            headers={"Authorization": f"Bearer {tok_other}"},
        )
        assert forbidden_res.status_code == 403

        # Company admin can inspect a run from the same company
        admin_res = client.get(
            f"/api/v1/chat/agent-runs/{run_id_str}",
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert admin_res.status_code == 200
        assert admin_res.json()["id"] == run_id_str

        # Chat history messages include route, tool trace, cost, and latency for expandable UI trace viewer
        hist_res = client.get(
            f"/api/v1/chat/sessions/{session_id_str}/messages",
            headers={"Authorization": f"Bearer {tok_owner}"},
        )
        assert hist_res.status_code == 200
        hist_assistant = [m for m in hist_res.json()["items"] if m["role"] == "assistant"][0]
        assert hist_assistant["audit_run_id"] == run_id_str
        assert hist_assistant["route"] == "hybrid"
        assert hist_assistant["estimated_cost_usd"] == 0.0014
        assert hist_assistant["latency_ms"] == 1320.5
        assert [t["tool"] for t in hist_assistant["tools_called"]] == ["search_policies", "analyse_media"]
