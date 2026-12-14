from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models.agent_review import ChatAnalysis, ChatMessage, ChatSession
from app.models.users_sites import Company, Site, User
from app.services.chat_service import ChatService
from app.services.chat_summary_service import ChatSummaryService, IDLE_MINUTES
from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter


def test_derive_conversation_title_extracts_keywords_and_upgrades_greetings():
    assert (
        ChatService.derive_conversation_title(
            ["Compare our PPE safety helmet policy with recent site detections."]
        )
        == "PPE Safety Helmet Policy Site Detections"
    )
    assert (
        ChatService.derive_conversation_title(["hii"])
        == "SiteSense Agent Greeting"
    )
    # Multi-turn: greeting turn 1 + real domain question turn 2 produces keyword title
    assert (
        ChatService.derive_conversation_title(
            ["hii", "Check emergency walkway clearance compliance rules"]
        )
        == "Emergency Walkway Clearance Compliance Rules"
    )


def test_session_title_updates_from_keywords_across_chat_turns():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        company = Company(name="Title Corp", code="TITL")
        db.add(company)
        db.flush()
        site = Site(name="North Hub", type="warehouse", company_id=company.id, active=True)
        db.add(site)
        db.flush()
        user = User(
            first_name="Title",
            last_name="User",
            email="title.user@example.com",
            role="admin",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password("TitlePass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        session = ChatSession(title="New Conversation", user_id=user.id, site_id=site.id)
        db.add(session)
        db.commit()
        session_id = str(session.id)

    app = create_application()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    limiter = LoginRateLimiter(
        None,
        max_ip_attempts=1000,
        max_account_attempts=1000,
        window_seconds=60,
        allow_dev_fallback=True,
    )
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter

    with TestClient(app) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"identifier": "title.user@example.com", "password": "TitlePass123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Turn 1: greeting -> title starts as greeting
        r1 = client.post(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers, json={"content": "hii"})
        assert r1.status_code == 201
        with TestingSessionLocal() as db:
            assert db.query(ChatSession).filter(ChatSession.id == uuid.UUID(session_id)).first().title == "SiteSense Agent Greeting"

        # Turn 2: substantive domain question -> title automatically upgrades to keywords
        r2 = client.post(
            f"/api/v1/chat/sessions/{session_id}/messages",
            headers=headers,
            json={"content": "Compare our PPE safety helmet policy with forklift aisle rules"},
        )
        assert r2.status_code == 201
        with TestingSessionLocal() as db:
            updated_title = db.query(ChatSession).filter(ChatSession.id == uuid.UUID(session_id)).first().title
            assert "PPE" in updated_title
            assert "Helmet" in updated_title
            assert updated_title != "SiteSense Agent Greeting"


def test_idle_threshold_is_15_minutes_and_uses_session_activity(monkeypatch):
    assert IDLE_MINUTES == 15

    executed_sql = []
    saved = {}

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            executed_sql.append((sql, params or {}))
            if "SELECT id, updated_at FROM public.chat_sessions" in sql:
                return _FakeResult([(uuid.uuid4(), datetime.now(timezone.utc) - timedelta(minutes=16))])
            return _FakeResult([])

    fake_engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        begin=lambda: _FakeConn(),
    )
    monkeypatch.setattr("app.services.chat_summary_service.engine", fake_engine)
    monkeypatch.setattr(
        ChatSummaryService,
        "_load_turns",
        classmethod(lambda cls, sid: [{"user_message": "PPE check", "assistant_response": "Compliant"}]),
    )
    monkeypatch.setattr(
        ChatSummaryService,
        "_summarize",
        classmethod(lambda cls, turns: "PPE compliance confirmed."),
    )
    monkeypatch.setattr(
        ChatSummaryService,
        "_save_summary",
        staticmethod(lambda sid, upd, summary: saved.update({"sid": sid, "summary": summary})),
    )

    processed = ChatSummaryService.process_idle_sessions()
    assert processed == 1
    assert saved["summary"] == "PPE compliance confirmed."

    claim_sql, claim_params = executed_sql[0]
    assert claim_params["idle_minutes"] == 15
    assert "WHERE is_active = true" in claim_sql
    assert "updated_at <= CURRENT_TIMESTAMP - (:idle_minutes * INTERVAL '1 minute')" in claim_sql


def test_toon_session_summary_tool_registered_and_formats_compact_toon():
    from agentic.toon import encode_toon, summarize_session_with_toon
    from agentic.tools import registry

    assert "summarize_session_toon" in registry.list_tool_names()
    toon_txt = encode_toon(
        {
            "session_title": "Forklift Safety Audit",
            "turns": [
                {"turn": 1, "route": "policy", "risk": "medium", "user": "Helmet rule?", "assistant": "Clause 4.1 requires helmets."}
            ],
        }
    )
    assert "session_title: Forklift Safety Audit" in toon_txt
    assert "turns[1]{turn,route,risk,user,assistant}:" in toon_txt

    res = summarize_session_with_toon(
        [
            {"user_message": "Are exits clear?", "assistant_response": "Bay 2 exit clear per WHP-004.", "route": "policy", "risk_level": "low"},
            {"user_message": "What about Bay 3?", "assistant_response": "Bay 3 pallet obstruction flagged.", "route": "database", "risk_level": "high"},
        ],
        session_title="Exit Clearance Review",
    )
    assert res["success"] is True
    assert res["turn_count"] == 2
    assert "turns[2]" in res["toon"]
    assert "Bay 2 exit clear" in res["summary"]


def test_chat_analysis_batches_every_5_sessions_up_to_4_rows_for_20_sessions():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        user = User(
            first_name="Batch",
            last_name="Tester",
            email="batch.tester@example.com",
            role="admin",
            password_hash=hash_password("BatchPass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()

        base_time = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        for idx in range(1, 21):
            sess = ChatSession(
                title=f"Safety Check {idx}",
                user_id=user.id,
                created_at=base_time + timedelta(hours=idx),
                updated_at=base_time + timedelta(hours=idx),
                summary=f"Reviewed safety rule #{idx} in Loading Bay.",
                summary_status="completed",
            )
            db.add(sess)
            db.flush()
            db.add(
                ChatMessage(
                    session_id=sess.id,
                    user_id=user.id,
                    user_message=f"Check rule #{idx}",
                    assistant_response=f"Rule #{idx} verified.",
                    risk_level="high" if idx % 5 == 0 else "low",
                    safety_action="Verify bay clearance" if idx % 5 == 0 else "Monitor",
                )
            )
            db.flush()
            created_batches = ChatSummaryService.sync_user_chat_analysis_batches(db, user.id)
            total_rows = db.query(ChatAnalysis).filter(ChatAnalysis.user_id == user.id).count()
            assert total_rows == idx // 5
            if idx % 5 == 0:
                assert created_batches == 1
            else:
                assert created_batches == 0

        batches = (
            db.query(ChatAnalysis)
            .filter(ChatAnalysis.user_id == user.id)
            .order_by(ChatAnalysis.batch_index.asc())
            .all()
        )
        assert len(batches) == 4
        assert [b.batch_index for b in batches] == [1, 2, 3, 4]
        assert all(b.session_count == 5 and len(b.session_ids or []) == 5 for b in batches)
        assert "Safety Check 1" in (batches[0].user_summary or "")
        assert "Safety Check 20" in (batches[3].user_summary or "")


def test_memory_type_tracks_long_term_and_short_term_memory_in_chat_messages():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        user = User(
            first_name="Mem",
            last_name="Type",
            email="memtype@example.com",
            role="admin",
            password_hash=hash_password("MemTypePass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        s1 = ChatSession(title="Session One", user_id=user.id)
        db.add(s1)
        db.commit()
        uid = user.id
        s1_id = str(s1.id)

    app = create_application()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    limiter = LoginRateLimiter(
        None,
        max_ip_attempts=1000,
        max_account_attempts=1000,
        window_seconds=60,
        allow_dev_fallback=True,
    )
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter

    with TestClient(app) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"identifier": "memtype@example.com", "password": "MemTypePass123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Very first message with no prior history or long-term batch -> memory_used=False, memory_type=None
        r1 = client.post(f"/api/v1/chat/sessions/{s1_id}/messages", headers=headers, json={"content": "Check helmet SOP"})
        assert r1.status_code == 201
        assert r1.json()["assistant_message"]["memory_used"] is False
        assert r1.json()["assistant_message"]["memory_type"] is None

        # 2. Second message in same session -> memory_used=True, memory_type="short_term_memory" + TOON session summary saved
        r2 = client.post(f"/api/v1/chat/sessions/{s1_id}/messages", headers=headers, json={"content": "And check vests too"})
        assert r2.status_code == 201
        assert r2.json()["assistant_message"]["memory_used"] is True
        assert r2.json()["assistant_message"]["memory_type"] == "short_term_memory"

        with TestingSessionLocal() as db:
            s1_row = db.query(ChatSession).filter(ChatSession.id == uuid.UUID(s1_id)).first()
            assert s1_row.summary
            # Add a long-term ChatAnalysis user_summary batch for this user
            db.add(
                ChatAnalysis(
                    user_id=uid,
                    batch_index=1,
                    session_count=5,
                    user_summary="User regularly audits PPE helmets and vests with friendly concise updates.",
                    risk_level="low",
                )
            )
            s2 = ChatSession(title="New Session Two", user_id=uid)
            db.add(s2)
            db.commit()
            s2_id = str(s2.id)

        # 3. New session started when BOTH long_term_memory (chat_analysis) + prior session_summary exist
        r3 = client.post(f"/api/v1/chat/sessions/{s2_id}/messages", headers=headers, json={"content": "Start today's PPE walk"})
        assert r3.status_code == 201
        assert r3.json()["assistant_message"]["memory_used"] is True
        assert r3.json()["assistant_message"]["memory_type"] == "long_term_memory,short_term_memory"

        # 4. Deactivate s1 so only chat_analysis remains, then start s3 -> long_term_memory only
        with TestingSessionLocal() as db:
            db.query(ChatSession).filter(ChatSession.user_id == uid).update({ChatSession.summary: None})
            s3 = ChatSession(title="Session Three", user_id=uid)
            db.add(s3)
            db.commit()
            s3_id = str(s3.id)

        r4 = client.post(f"/api/v1/chat/sessions/{s3_id}/messages", headers=headers, json={"content": "Hi again"})
        assert r4.status_code == 201
        assert r4.json()["assistant_message"]["memory_used"] is True
        assert r4.json()["assistant_message"]["memory_type"] == "long_term_memory"


def test_build_dual_memory_context_combines_long_term_and_short_term_toon(monkeypatch):
    from agentic.memory import ConversationMemory

    mem = ConversationMemory(max_turns=10)
    monkeypatch.setattr(
        mem,
        "get_user_long_term_memory",
        lambda _uid: [
            {
                "batch_index": 1,
                "session_count": 5,
                "user_summary": "Prefers friendly concise forklift and PPE summaries for North Hub.",
            }
        ],
    )
    monkeypatch.setattr(
        mem,
        "get_previous_session_summary",
        lambda _uid, _sid: {
            "session_id": str(uuid.uuid4()),
            "title": "Previous PPE Audit",
            "summary": "Flagged missing vests in Loading Bay A.",
        },
    )
    monkeypatch.setattr(mem, "build_memory_context_block", lambda **_kwargs: "")

    # New session (empty history) -> uses long_term_memory + previous session summary (short_term_memory)
    plan_new = mem.build_dual_memory_context(
        session_id="new-sess",
        user_id=str(uuid.uuid4()),
        question="Hi, let's continue today",
        session_history=[],
    )
    assert plan_new["memory_used"] is True
    assert plan_new["memory_type"] == "long_term_memory,short_term_memory"
    assert "Long-Term User Memory" in plan_new["combined_system_context"]
    assert "Previous session summary (Previous PPE Audit)" in plan_new["combined_system_context"]

    # Active session with previous messages -> triggers TOON current-session summary
    plan_active = mem.build_dual_memory_context(
        session_id="active-sess",
        user_id=str(uuid.uuid4()),
        question="and bay 2?",
        session_history=[
            {"role": "user", "content": "Check forklift aisle in Bay 1"},
            {"role": "assistant", "content": "Bay 1 is clear."},
        ],
    )
    assert plan_active["memory_used"] is True
    assert plan_active["memory_type"] == "long_term_memory,short_term_memory"
    assert plan_active["toon_summary"]
    assert "Current session summary (TOON)" in plan_active["combined_system_context"]
