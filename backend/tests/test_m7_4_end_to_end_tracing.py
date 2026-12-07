import json
import types
import uuid

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.users_sites import Site, User


def _build_two_step_fake_groq_client():
    """Fake Groq client triggering search_policies + query_database tool calls, then synthesizing answer."""
    turn = {"idx": 0}

    def _create(**_kwargs):
        turn["idx"] += 1
        step = turn["idx"]
        usage = types.SimpleNamespace(total_tokens=110)

        if step == 1:
            tc = types.SimpleNamespace(
                id="call_policy_1",
                function=types.SimpleNamespace(
                    name="search_policies",
                    arguments=json.dumps({"query": "emergency walkways"}),
                ),
            )
            msg = types.SimpleNamespace(content="", tool_calls=[tc])
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage)

        if step == 2:
            tc = types.SimpleNamespace(
                id="call_db_1",
                function=types.SimpleNamespace(
                    name="query_database",
                    arguments=json.dumps({"sql": "SELECT 1 AS ok"}),
                ),
            )
            msg = types.SimpleNamespace(content="", tool_calls=[tc])
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage)

        msg = types.SimpleNamespace(
            content="Emergency walkways must stay clear per Warehouse_Traffic_Management_and_Pedestrian_Segregation_Policy.pdf [Page 3], and database count confirmed.",
            tool_calls=None,
        )
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage)

    completions = types.SimpleNamespace(create=_create)
    chat = types.SimpleNamespace(completions=completions)
    return types.SimpleNamespace(chat=chat)


def test_end_to_end_request_trace_api_agent_tool_model_and_diagnosis(client, monkeypatch):
    """7.4: Single trace captures full API -> Service -> Agent -> Router -> Model -> Tool spans with timings & errors."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        admin = User(
            email=f"trace_admin_{suffix}@sitesense.io",
            full_name="Trace Admin",
            role="admin",
            password_hash=hash_password("AdminPass@2026"),
        )
        field_user = User(
            email=f"trace_field_{suffix}@sitesense.io",
            full_name="Trace Field",
            role="field",
            password_hash=hash_password("FieldPass@2026"),
        )
        site = Site(name=f"Trace Site {suffix}", type="warehouse", city="Chicago")
        db.add_all([admin, field_user, site])
        db.commit()
        db.refresh(admin)
        db.refresh(field_user)
        db.refresh(site)

        admin_hdrs = {
            "Authorization": f"Bearer {create_access_token(str(admin.id), admin.email, 'admin')}"
        }
        field_hdrs = {
            "Authorization": f"Bearer {create_access_token(str(field_user.id), field_user.email, 'field')}"
        }
    finally:
        db.close()

    # Force live SiteSenseAgent execution using deterministic fake Groq + tool mocks
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    import agentic.core as agent_core
    import agentic.tools.search_policies as sp_mod
    import agentic.tools.query_database as qd_mod

    fake_client = _build_two_step_fake_groq_client()
    monkeypatch.setattr(agent_core, "has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(agent_core, "route_query", lambda *_a, **_kw: {"route": "hybrid", "confidence": 0.95})

    orig_init = agent_core.SiteSenseAgent.__init__

    def _patched_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        self.api_key = "test-key"
        self.llm_client = fake_client

    monkeypatch.setattr(agent_core.SiteSenseAgent, "__init__", _patched_init)

    # Register clean deterministic underlying behavior on search_policies and query_database
    monkeypatch.setattr(sp_mod, "has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(
        sp_mod,
        "get_hybrid_search",
        lambda: types.SimpleNamespace(
            search=lambda query, top_k=5: [
                {
                    "document_id": str(uuid.uuid4()),
                    "source_file": "Warehouse_Traffic_Management_and_Pedestrian_Segregation_Policy.pdf",
                    "page_number": 3,
                    "section_heading": "2. Pedestrian walkways",
                    "text": "Walkways must remain unobstructed at all times.",
                    "rerank_score": 1.2,
                }
            ]
        ),
    )

    class _FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, _sql):
            return None

        def fetchall(self):
            return [{"ok": 1}]

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def set_session(self, **_kw):
            return None

        def cursor(self, **_kw):
            return _FakeCursor()

    monkeypatch.setattr(qd_mod.psycopg2, "connect", lambda *_a, **_kw: _FakeConn())

    # 1. Create chat session and run multi-tool message with custom client trace ID
    sess_res = client.post("/api/v1/chat/sessions", headers=admin_hdrs, json={"title": "Trace E2E"})
    assert sess_res.status_code == 201
    session_id = sess_res.json()["id"]

    custom_trace_id = uuid.uuid4().hex
    msg_res = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers={**admin_hdrs, "X-Trace-ID": custom_trace_id},
        json={"content": "Check emergency walkway policy and run DB verification."},
    )
    assert msg_res.status_code == 201
    assert msg_res.headers.get("X-Trace-ID") == custom_trace_id
    assert float(msg_res.headers.get("X-Process-Time-Ms", "0")) >= 0.0

    body = msg_res.json()
    assert body["trace_id"] == custom_trace_id
    agent_run_id = body["audit_run_id"]
    assert agent_run_id is not None

    # 2. Fetch full end-to-end trace via /api/v1/traces/{trace_id}
    tr_res = client.get(f"/api/v1/traces/{custom_trace_id}", headers=admin_hdrs)
    assert tr_res.status_code == 200
    trace = tr_res.json()
    assert trace["trace_id"] == custom_trace_id
    assert trace["status"] == "ok"
    assert trace["total_duration_ms"] >= 0.0
    assert str(trace["agent_run_id"]) == str(agent_run_id)

    span_names = [sp["name"] for sp in trace["spans"]]
    span_services = {sp["service"] for sp in trace["spans"]}
    assert any(name.startswith("http.POST") for name in span_names)
    assert "chat.send_message" in span_names
    assert "agent.orchestrator" in span_names
    assert "agent.input_guardrail" in span_names
    assert "agent.query_router" in span_names
    assert any(name.startswith("model.groq.") for name in span_names)
    assert "tool.search_policies" in span_names
    assert "tool.query_database" in span_names
    assert "database.execute_readonly_sql" in span_names
    assert {"api", "service", "agent", "guardrail", "router", "model", "tool", "database"} <= span_services

    # Every child span references a parent_span_id inside the same trace and carries timings
    all_ids = {sp["span_id"] for sp in trace["spans"]}
    root_spans = [sp for sp in trace["spans"] if sp["parent_span_id"] is None]
    assert len(root_spans) == 1
    for sp in trace["spans"]:
        assert sp["trace_id"] == custom_trace_id
        assert sp["duration_ms"] >= 0.0
        if sp["parent_span_id"] is not None:
            assert sp["parent_span_id"] in all_ids

    # 3. Query trace via agent_run_id and via agent-runs detail endpoint
    by_run_res = client.get(f"/api/v1/traces/by-agent-run/{agent_run_id}", headers=admin_hdrs)
    assert by_run_res.status_code == 200
    assert by_run_res.json()["trace_id"] == custom_trace_id

    run_detail = client.get(f"/api/v1/chat/agent-runs/{agent_run_id}", headers=admin_hdrs)
    assert run_detail.status_code == 200
    assert run_detail.json()["trace_id"] == custom_trace_id
    assert len(run_detail.json()["trace_spans"]) >= len(trace["spans"])

    # 4. Field user cannot access admin's trace (RBAC enforced)
    forbidden_res = client.get(f"/api/v1/traces/{custom_trace_id}", headers=field_hdrs)
    assert forbidden_res.status_code == 403

    # 5. Failing request creates an error trace showing status_code + error span
    err_trace_id = uuid.uuid4().hex
    err_res = client.get(
        f"/api/v1/traces/{uuid.uuid4().hex}",
        headers={**admin_hdrs, "X-Trace-ID": err_trace_id},
    )
    assert err_res.status_code == 404
    err_trace = client.get(f"/api/v1/traces/{err_trace_id}", headers=admin_hdrs)
    assert err_trace.status_code == 200
    assert err_trace.json()["status"] == "error"
    assert err_trace.json()["status_code"] == 404


def test_streaming_chat_propagates_trace_across_worker_thread(client, monkeypatch):
    """Verify SSE /messages/stream propagates trace_id and persists spans from the worker thread."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        admin = User(
            email=f"stream_trace_{suffix}@sitesense.io",
            full_name="Stream Trace Admin",
            role="admin",
            password_hash=hash_password("AdminPass@2026"),
        )
        db.add(admin)
        db.commit()
        db.refresh(admin)
        headers = {
            "Authorization": f"Bearer {create_access_token(str(admin.id), admin.email, 'admin')}"
        }
    finally:
        db.close()

    sess_res = client.post("/api/v1/chat/sessions", headers=headers, json={"title": "Stream Trace"})
    assert sess_res.status_code == 201
    session_id = sess_res.json()["id"]

    stream_trace_id = uuid.uuid4().hex
    stream_res = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        headers={**headers, "X-Trace-ID": stream_trace_id},
        json={"content": "What does Clause 4.2 say about walkways?"},
    )
    assert stream_res.status_code == 200
    assert stream_res.headers.get("X-Trace-ID") == stream_trace_id

    # Verify done event payload carries trace_id & spans
    assert f'"trace_id": "{stream_trace_id}"' in stream_res.text

    fetched = client.get(f"/api/v1/traces/{stream_trace_id}", headers=headers)
    assert fetched.status_code == 200
    fetched_data = fetched.json()
    names = [s["name"] for s in fetched_data["spans"]]
    assert "chat.send_message" in names
    assert any(n.startswith("http.POST") for n in names)
