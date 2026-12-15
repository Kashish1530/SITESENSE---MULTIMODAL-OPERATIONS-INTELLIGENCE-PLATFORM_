"""Tests for Feature 4.9: Short-term session memory & persistent per-user / per-site memory."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.core import SiteSenseAgent
from agentic.memory import ConversationMemory
from agentic.router import route_query
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.users_sites import Company, Site, User


def _build_persistent_memory_pg_fake(*, site_id: str, site_name: str, user_id: str, session_id: str):
    """Simulates PostgreSQL persistence across ConversationMemory restarts."""
    chat_messages_rows = [
        {
            "session_id": session_id,
            "user_message": f"How many PPE violations happened this month at {site_name}?",
            "assistant_response": f"{site_name} had 2 PPE violations this month in Loading Bay A.",
        }
    ]
    inspections_rows = [
        {
            "id": str(uuid.uuid4()),
            "site_id": site_id,
            "status": "completed",
            "summary": "Monthly forklift lane and PPE audit",
        }
    ]
    failed_findings_rows = [
        {
            "finding_id": str(uuid.uuid4()),
            "rule_name": "Mandatory High-Vis & Helmet",
            "severity": "high",
            "description": "Worker without safety helmet observed in Bay A.",
        }
    ]

    class _FakeCursor:
        def __init__(self):
            self._one = None
            self._all = []
            self.rowcount = 0

        def execute(self, sql, params=None):
            s = " ".join(str(sql).split()).lower()
            params = params or ()
            self._one = None
            self._all = []
            self.rowcount = 0

            if "from sites" in s and "site_id::text" in s:
                ident = str(params[0]).lower()
                like_pat = str(params[1]).strip("%").lower()
                if ident == site_id.lower() or like_pat in site_name.lower() or site_name.lower() in ident:
                    row = {"site_id": site_id, "name": site_name}
                    self._one = row
                return
            if "from inspections" in s:
                sid = str(params[0]).lower()
                self._all = [dict(r) for r in inspections_rows if r["site_id"].lower() == sid]
                return
            if "from findings f" in s:
                self._all = [dict(r) for r in failed_findings_rows]
                return
            if "from chat_messages" in s:
                sid = str(params[0]).lower()
                self._all = [dict(r) for r in chat_messages_rows if r["session_id"].lower() == sid]
                return
            if "from chat_analysis" in s:
                self._all = [{"summary": f"{site_name}: prior walkway clearance review", "risk_level": "high"}]
                return

        def fetchone(self):
            return self._one

        def fetchall(self):
            return list(self._all)

        def close(self):
            pass

    class _FakeConn:
        autocommit = False

        def cursor(self, cursor_factory=None):
            return _FakeCursor()

        def close(self):
            pass

    return _FakeConn, chat_messages_rows


def test_followup_routing_and_agent_short_term_memory_resolution(monkeypatch):
    """Follow-up like 'and what about last month?' resolves using prior session turns & bypasses flat cache."""
    # 1. Router inherits prior turn topic when follow-up has no standalone domain keywords
    prior_hybrid = [
        {"role": "user", "content": "How many PPE violations happened this month at Site 12?"},
        {"role": "assistant", "content": "Site 12 had 2 PPE violations this month."},
    ]
    prior_vision = [
        {"role": "user", "content": "What detections were captured on the Zone A camera this week?"},
        {"role": "assistant", "content": "Zone A camera detected 1 pallet obstruction."},
    ]
    r_hybrid = route_query("and what about last month?", history=prior_hybrid)
    assert r_hybrid["route"] == "hybrid"

    r_vision = route_query("and what about last month?", history=prior_vision)
    assert r_vision["route"] == "vision"

    # 2. Agent passes Turn 1 context into Turn 2 LLM call and bypasses global flat cache on follow-up
    from agentic import core as ac

    monkeypatch.setattr("agentic.memory.get_db_url", lambda: None)
    local_mem = ConversationMemory(max_turns=10)
    monkeypatch.setattr(ac, "memory", local_mem)
    monkeypatch.setattr(ac, "has_indexed_knowledge_pdfs", lambda: True)

    cache_gets = []

    class _MockCache:
        def embed_text(self, text):
            return [0.1, 0.2]

        def get(self, q, query_embedding=None):
            cache_gets.append(q)
            if "last month" in q.lower():
                return True, {"answer": "STALE CACHE ANSWER", "route": "database"}, "exact"
            return False, None, None

        def put(self, *args, **kwargs):
            pass

    monkeypatch.setattr(ac, "cache_manager", _MockCache())

    seen_messages = []

    class _MockCompletions:
        def create(self, **kwargs):
            msgs = kwargs.get("messages", [])
            seen_messages.append(msgs)
            last_user = msgs[-1]["content"]
            has_prior = any("Site 12 had 2 PPE violations this month" in str(m.get("content", "")) for m in msgs)
            if "last month" in last_user.lower() and has_prior:
                reply = "Last month, Site 12 recorded 4 PPE violations (up from 2 this month)."
            else:
                reply = "Site 12 had 2 PPE violations this month."
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=reply, tool_calls=None))],
                usage=SimpleNamespace(total_tokens=120),
            )

    fake_llm = SimpleNamespace(chat=SimpleNamespace(completions=_MockCompletions()))
    agent = SiteSenseAgent(llm_client=fake_llm)
    sid = f"sess-{uuid.uuid4().hex[:8]}"

    t1 = agent.run(
        question="How many PPE violations happened this month at Site 12?",
        session_id=sid,
        log_run=False,
    )
    assert "2 PPE violations" in t1["answer"]

    # Follow-up must NOT hit stale global cache and must include Turn 1 in LLM messages
    t2 = agent.run(
        question="and what about last month?",
        session_id=sid,
        log_run=False,
    )
    assert t2.get("cache_hit") is not True
    assert "4 PPE violations" in t2["answer"]
    assert "Site 12" in t2["answer"]
    assert t2["memory_used"] is True
    assert len(seen_messages) == 2
    assert any(
        m.get("role") == "user" and "PPE violations happened this month at Site 12" in str(m.get("content"))
        for m in seen_messages[1]
    )


def test_per_site_and_per_user_context_survives_restart(monkeypatch):
    """Per-site, per-user, and session dialogue context survive instantiating a fresh memory manager."""
    site_id = str(uuid.uuid4())
    site_name = "Apex Central"
    user_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())

    fake_conn_cls, _ = _build_persistent_memory_pg_fake(
        site_id=site_id,
        site_name=site_name,
        user_id=user_id,
        session_id=session_id,
    )
    monkeypatch.setattr("agentic.memory.get_db_url", lambda: "postgresql://fake/sitesense")
    monkeypatch.setattr("agentic.memory.psycopg2.connect", lambda _url: fake_conn_cls())

    # Before restart: record turn context in session window
    mem_before = ConversationMemory(max_turns=10)
    mem_before.record_turn_context(
        session_id=session_id,
        user_id=user_id,
        site_id=site_id,
        question=f"What failed at {site_name}?",
        answer=f"{site_name} failed mandatory helmet check in Bay A.",
        tools_called=[{"tool": "analyse_media"}],
    )

    # Simulate process restart: create a brand-new ConversationMemory with empty RAM dict
    mem_after = ConversationMemory(max_turns=10)
    assert mem_after.sessions == {}

    # 1. Short-term history is hydrated from DB chat_messages after restart
    reloaded_history = mem_after.get_history(session_id)
    assert len(reloaded_history) == 2
    assert site_name in reloaded_history[0]["content"]

    # 2. Site context block is derived strictly from live inspections & failed findings
    ctx_block = mem_after.build_memory_context_block(
        session_id=session_id,
        user_id=user_id,
        site_id=site_id,
        question="and what about recent inspections?",
    )
    assert "Site Inspection Context" in ctx_block
    assert site_name in ctx_block
    assert "Monthly forklift lane and PPE audit" in ctx_block
    assert "Worker without safety helmet observed in Bay A." in ctx_block


def test_chat_service_hydrates_session_memory_and_passes_site_context(monkeypatch):
    """ChatService restores prior DB session messages into memory after restart and passes site_id."""
    from app.schemas.chat import ChatMessageCreate, ChatSessionCreate
    from app.services.chat_service import ChatService
    from agentic import core as ac
    from agentic.memory import memory as global_memory

    db = SessionLocal()
    try:
        _suffix = uuid.uuid4().hex[:6]
        company = Company(id=uuid.uuid4(), name=f"Memory Co {_suffix}", code=f"MEM{_suffix.upper()}")
        site = Site(name=f"North Hub {_suffix}", type="logistics", location="Zone N1", company_id=company.id)
        user = User(
            email=f"mem_user_{_suffix}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Memory Test Manager",
            role="manager",
            company_id=company.id,
        )
        db.add(company)
        db.flush()
        db.add_all([site, user])
        db.commit()
        db.refresh(site)
        db.refresh(user)

        sess = ChatService.create_session(
            db, user, ChatSessionCreate(title="North Hub Followup", site_id=site.id)
        )

        # Turn 1 (runs in PYTEST fallback mode inside ChatService)
        ChatService.send_message(
            db,
            sess.id,
            user,
            ChatMessageCreate(content="How many walkway violations occurred this month at North Hub?"),
        )

        # Simulate backend restart by clearing in-memory RAM sessions
        global_memory.clear_session(str(sess.id))
        assert str(sess.id) not in global_memory.sessions

        captured_calls = []

        class _CaptureAgent:
            def run(self, **kwargs):
                hist = global_memory.get_history(kwargs["session_id"])
                captured_calls.append({"kwargs": kwargs, "history": hist})
                return {
                    "answer": f"Last month North Hub had 1 walkway violation (site {kwargs.get('site_id')}).",
                    "route": "hybrid",
                    "tools_called": [],
                    "tokens": 90,
                    "cost": 0.0002,
                    "latency": 0.05,
                    "stop_reason": "completed",
                    "memory_used": True,
                }

        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        monkeypatch.setattr(ac, "SiteSenseAgent", _CaptureAgent)

        resp2 = ChatService.send_message(
            db,
            sess.id,
            user,
            ChatMessageCreate(content="and what about last month?"),
        )

        assert len(captured_calls) == 1
        call = captured_calls[0]
        assert call["kwargs"]["site_id"] == str(site.id)
        assert len(call["history"]) == 2
        assert "walkway violations occurred this month at North Hub" in call["history"][0]["content"]
        assert "Last month North Hub had 1 walkway violation" in resp2.assistant_message.content
    finally:
        db.close()


def test_memory_sql_columns_and_previously_discussed_site_issues(monkeypatch):
    """Verify PG queries use started_at/r.rule_name, match real site names, and include previously discussed issues."""
    from agentic import core as ac
    from agentic.security import ToolContext, reset_tool_context, set_tool_context

    site_id = str(uuid.uuid4())
    company_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    executed_sqls = []

    class _StrictPgFakeCursor:
        def __init__(self):
            self._one = None
            self._all = []

        def execute(self, sql, params=None):
            s = " ".join(str(sql).split())
            sl = s.lower()
            executed_sqls.append((s, params))
            self._one = None
            self._all = []
            # Guard against old broken column names
            assert "order by created_at desc" not in sl or "from inspections" in sl
            assert "r.name " not in sl

            if "select user_message, assistant_response from chat_messages" in sl:
                self._all = [
                    {
                        "user_message": "What violations were observed this month at Urban Rise?",
                        "assistant_response": "Urban Rise had 11 high-severity walkway violations this month.",
                    }
                ]
            elif "from sites where" in sl and "coalesce(is_active, true)" in sl:
                self._all = [{"site_id": site_id, "name": "Urban Rise"}]
            elif "from sites" in sl and "site_id::text" in sl:
                self._one = {"site_id": site_id, "name": "Urban Rise"}
            elif "from inspections" in sl:
                self._all = [{"id": str(uuid.uuid4()), "status": "completed", "summary": "Walkway audit #12"}]
            elif "from findings f" in sl:
                self._all = [
                    {
                        "finding_id": str(uuid.uuid4()),
                        "rule_name": "Emergency Walkway Clearance",
                        "severity": "high",
                        "description": "Blocked emergency exit aisle in Bay 2.",
                    }
                ]
            elif "from chat_messages cm" in sl:
                self._all = [
                    {
                        "user_message": "Did forklifts block exit aisle C yesterday?",
                        "assistant_summary": "Confirmed temporary pallet blockage near exit C.",
                        "started_at": None,
                    }
                ]

        def fetchone(self):
            return self._one

        def fetchall(self):
            return list(self._all)

        def close(self):
            pass

    class _StrictPgFakeConn:
        def cursor(self, cursor_factory=None):
            return _StrictPgFakeCursor()

        def close(self):
            pass

    monkeypatch.setattr("agentic.memory.get_db_url", lambda: "postgresql://fake/sitesense")
    monkeypatch.setattr("agentic.memory.psycopg2.connect", lambda _url: _StrictPgFakeConn())

    mem = ConversationMemory(max_turns=10)
    ctx = ToolContext.create(user_id=user_id, role="admin", all_sites=True, company_id=company_id)
    tok = set_tool_context(ctx)
    try:
        # 1. Hydrate from DB using started_at ordering
        restored = mem.get_history(session_id)
        assert len(restored) == 2
        assert "Urban Rise" in restored[0]["content"]

        # 2. Resolve dynamic site name ("Urban Rise") without hardcoded suffix and inject discussed issues
        ctx_block = mem.build_memory_context_block(
            session_id=session_id,
            user_id=user_id,
            question="and what about last month at Urban Rise?",
        )
        assert "Urban Rise" in ctx_block
        assert "Walkway audit #12" in ctx_block
        assert "Emergency Walkway Clearance" in ctx_block
        assert "Previously discussed issue: Did forklifts block exit aisle C yesterday?" in ctx_block

        # 3. Follow-up router + directive injection inside SiteSenseAgent
        route_res = route_query("and what about last month?", history=restored)
        assert route_res["route"] == "database"

        seen_system_prompts = []

        class _CaptureCompletions:
            def create(self, **kwargs):
                seen_system_prompts.append(kwargs["messages"][0]["content"])
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="Last month Urban Rise had 3 violations.", tool_calls=None))],
                    usage=SimpleNamespace(total_tokens=80),
                )

        monkeypatch.setattr(ac, "memory", mem)
        monkeypatch.setattr(ac, "has_indexed_knowledge_pdfs", lambda: True)
        agent = SiteSenseAgent(llm_client=SimpleNamespace(chat=SimpleNamespace(completions=_CaptureCompletions())))
        out = agent.run(
            question="and what about last month?",
            session_id=session_id,
            user_id=user_id,
            user_role="admin",
            tool_context=ctx,
            log_run=False,
        )
        assert out["memory_used"] is True
        assert "Follow-up Resolution Directive" in seen_system_prompts[0]
        assert "What violations were observed this month at Urban Rise?" in seen_system_prompts[0]
    finally:
        reset_tool_context(tok)

