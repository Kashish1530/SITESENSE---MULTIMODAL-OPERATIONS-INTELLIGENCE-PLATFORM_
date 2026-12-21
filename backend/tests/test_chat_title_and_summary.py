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


def test_idle_threshold_is_10_minutes_and_uses_last_message_activity(monkeypatch):
    assert IDLE_MINUTES == 10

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
            if "SELECT session_id, updated_at, summary FROM public.chat_sessions" in sql:
                return _FakeResult([(uuid.uuid4(), datetime.now(timezone.utc) - timedelta(minutes=11), None)])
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
    assert claim_params["idle_minutes"] == 10
    assert "WHERE is_active = true" in claim_sql
    assert "MAX(cm.started_at)" in claim_sql
    assert "<= CURRENT_TIMESTAMP - (:idle_minutes * INTERVAL '1 minute')" in claim_sql
    assert "WHERE session_id = :session_id" in executed_sql[1][0]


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
    assert res["summary"].startswith("The user has discussed about ")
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
        assert all((b.user_summary or "").startswith("In previous Session the user has discussed about ") for b in batches)
        assert "Safety Check 1" in (batches[0].user_summary or "")
        assert "Safety Check 20" in (batches[3].user_summary or "")
        assert all(isinstance(b.site_ids, list) for b in batches)
        assert all(isinstance(b.hazard_classes, list) for b in batches)
        assert all(isinstance(b.unresolved_topics, list) for b in batches)
        expected_fact_keys = {
            "preferred_language",
            "communication_style",
            "primary_focus",
            "key_user_context",
        }
        assert all(isinstance(b.user_facts, dict) and set(b.user_facts.keys()) == expected_fact_keys for b in batches)
        assert all(bool(b.user_facts.get("key_user_context")) for b in batches)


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
            assert s1_row.summary.startswith("The user has discussed about ")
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
    assert "In previous Session the user has discussed about " in plan_new["long_term_block"]
    assert "Previous session summary (Previous PPE Audit)" in plan_new["combined_system_context"]
    assert "The user has discussed about " in plan_new["short_term_block"]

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
    assert plan_active["toon_summary"].startswith("The user has discussed about ")
    assert "Current session summary (TOON)" in plan_active["combined_system_context"]


def test_memory_summary_prefix_helpers_normalize_variants():
    from agentic.toon import ensure_long_term_summary_prefix, ensure_short_term_summary_prefix

    assert (
        ensure_short_term_summary_prefix("Summary: helmet compliance in Zone B.")
        == "The user has discussed about helmet compliance in Zone B."
    )
    assert (
        ensure_short_term_summary_prefix("the user has discussed about: pallet clearance")
        == "The user has discussed about pallet clearance"
    )
    assert (
        ensure_long_term_summary_prefix("In previous Session the user has discussd about forklift audits.")
        == "In previous Session the user has discussed about forklift audits."
    )
    assert (
        ensure_long_term_summary_prefix("The user has discussed about recurring PPE checks.")
        == "In previous Session the user has discussed about recurring PPE checks."
    )
    # Strips markdown tables, bold headings, and bullets into single-paragraph prose
    messy_markdown = (
        "**Session Summary** | Element | Details | |---|---| "
        "| **User Goals** | - Review Bay 4 pallet clearance. | "
        "**Findings** - 1 obstacle flagged (99.5% confidence)."
    )
    cleaned_short = ensure_short_term_summary_prefix(messy_markdown)
    assert cleaned_short.startswith("The user has discussed about ")
    assert "**" not in cleaned_short
    assert "|" not in cleaned_short
    assert "Review Bay 4 pallet clearance" in cleaned_short
    assert "1 obstacle flagged" in cleaned_short


def test_detections_single_summary_links_message_user_and_feeds_session_summary(tmp_path, monkeypatch):
    from io import BytesIO
    from PIL import Image
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.services.detection_service import DetectionService
    from app.services.storage_service import storage_service

    monkeypatch.setattr(storage_service, "base_dir", tmp_path)

    single_summary = DetectionService.build_detection_summary(
        [
            {"class_name": "safety_cone", "confidence": 0.91, "zone": "Loading Bay A"},
            {"class_name": "safety_cone", "confidence": 0.68, "zone": "Loading Bay A"},
            {"class_name": "machinery", "confidence": 0.56, "zone": "Loading Bay A"},
        ],
        obstacle_classification={"available": True, "predicted_class": "obstacles", "confidence": 0.95},
        violations_count=1,
    )
    assert "Detected 3 objects" in single_summary
    assert "2 safety cone (conf 0.68-0.91)" in single_summary
    assert "1 machinery (conf 0.56)" in single_summary
    assert "Loading Bay A" in single_summary
    assert "1 violation flagged" in single_summary
    assert "obstacles (95.0%)" in single_summary

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        comp = Company(name="Det Summary Co", code="DSC")
        db.add(comp)
        db.flush()
        site = Site(name="North Yard", type="warehouse", company_id=comp.id, active=True)
        db.add(site)
        db.flush()
        user = User(
            first_name="Vision",
            last_name="Uploader",
            email="vision.uploader@example.com",
            role="admin",
            company_id=comp.id,
            password_hash=hash_password("VisionPass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        sess = ChatSession(title="New Conversation", user_id=user.id, site_id=site.id)
        db.add(sess)
        db.flush()
        insp = Inspection(site_id=site.id, user_id=user.id, status="processing", summary=f"Chat Session {sess.id}")
        db.add(insp)
        db.flush()

        img_rel = "chat/det_test.png"
        img_abs = tmp_path / img_rel
        img_abs.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), color=(140, 140, 140)).save(img_abs)

        med = Media(
            inspection_id=insp.id,
            site_id=site.id,
            uploaded_by=user.id,
            source="chat_messages",
            type="image",
            path=img_rel,
            filename="det_test.png",
            mime_type="image/png",
            file_size_bytes=img_abs.stat().st_size,
        )
        db.add(med)
        db.flush()

        # Persist 2 detection rows produced for this uploaded chat image with shared single summary
        d1 = Detection(
            media_id=med.id,
            site_id=site.id,
            user_id=med.uploaded_by,
            class_name="safety_cone",
            confidence=0.91,
            zone="North Yard",
            summary=single_summary,
        )
        d2 = Detection(
            media_id=med.id,
            site_id=site.id,
            user_id=med.uploaded_by,
            class_name="machinery",
            confidence=0.56,
            zone="North Yard",
            summary=single_summary,
        )
        db.add_all([d1, d2])
        db.commit()
        uid = user.id
        sess_id = str(sess.id)
        med_id = str(med.id)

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
            json={"identifier": "vision.uploader@example.com", "password": "VisionPass123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.post(
            f"/api/v1/chat/sessions/{sess_id}/messages",
            headers=headers,
            json={"content": "What was detected in this photo?", "attached_media_id": med_id},
        )
        assert resp.status_code == 201, resp.text
        msg_id = uuid.UUID(resp.json()["user_message"]["id"])

    with TestingSessionLocal() as db:
        dets = db.query(Detection).all()
        assert len(dets) == 2
        assert all(d.message_id == msg_id for d in dets)
        assert all(d.user_id == uid for d in dets)
        assert all(d.summary == single_summary for d in dets)

        sess_row = db.query(ChatSession).filter(ChatSession.id == uuid.UUID(sess_id)).first()
        assert sess_row is not None and sess_row.summary
        assert sess_row.summary.startswith("The user has discussed about ")
        assert "Detected 3 objects" in sess_row.summary


def test_chat_message_confidence_score_uses_rag_retrieval_or_null(monkeypatch):
    import math
    import pytest
    from app.services.chat_service import ChatService

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        user = User(
            first_name="Rag",
            last_name="Tester",
            email="rag.conf@example.com",
            role="admin",
            password_hash=hash_password("RagConfPass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        sess = ChatSession(title="RAG Score Session", user_id=user.id)
        db.add(sess)
        db.commit()
        sess_id = str(sess.id)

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
            json={"identifier": "rag.conf@example.com", "password": "RagConfPass123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        import agentic.core as agentic_core

        class _FakeAgent:
            def run(self, question="", *_args, **_kwargs):
                if "hello" in question.lower():
                    return {
                        "answer": "Hello! How can I assist with your site operations today?",
                        "route": "general",
                        "tokens": 40,
                        "cost": 0.0002,
                        "latency": 0.1,
                        "memory_used": False,
                        "memory_type": None,
                        "tools_called": [],
                    }
                return {
                    "answer": "Walkways must stay unobstructed (Section 2).",
                    "route": "policy",
                    "tokens": 120,
                    "cost": 0.001,
                    "latency": 0.25,
                    "memory_used": False,
                    "memory_type": None,
                    "tools_called": [
                        {
                            "tool": "search_policies",
                            "arguments": {"query": "walkway clearance"},
                            "result": {
                                "found": True,
                                "count": 2,
                                "results": [
                                    {
                                        "source_file": "Safety_Policy.pdf",
                                        "document_title": "Safety Policy",
                                        "page_number": 2,
                                        "section_heading": "Walkway Clearance",
                                        "summary": "Keep walkways clear at all times.",
                                        "source_type": "policy",
                                        "rerank_score": 2.256,
                                    },
                                    {
                                        "source_file": "Fire_SOP.pdf",
                                        "document_title": "Fire SOP",
                                        "page_number": 4,
                                        "section_heading": "Exit Access",
                                        "summary": "Do not block fire exits.",
                                        "source_type": "policy",
                                        "cosine_similarity": 0.78,
                                    },
                                ],
                            },
                            "status": "success",
                            "latency_ms": 15.0,
                        }
                    ],
                }

        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        monkeypatch.setattr(agentic_core, "SiteSenseAgent", _FakeAgent)

        # 1. Non-RAG turn -> confidence_score must be None (NULL)
        r_no_rag = client.post(
            f"/api/v1/chat/sessions/{sess_id}/messages",
            headers=headers,
            json={"content": "hello"},
        )
        assert r_no_rag.status_code == 201
        no_rag_msg_id = uuid.UUID(r_no_rag.json()["user_message"]["id"])

        # 2. RAG turn via search_policies -> confidence_score equals normalized average retrieval score
        r_rag = client.post(
            f"/api/v1/chat/sessions/{sess_id}/messages",
            headers=headers,
            json={"content": "What are the walkway clearance rules in our policy?"},
        )
        assert r_rag.status_code == 201
        rag_msg_id = uuid.UUID(r_rag.json()["user_message"]["id"])

    expected_sig = round(1.0 / (1.0 + math.exp(-2.256)), 4)
    expected_avg = round((expected_sig + 0.78) / 2.0, 4)
    assert ChatService._extract_rag_hit_score({"rerank_score": 2.256}) == expected_sig
    assert ChatService._extract_rag_hit_score({"cosine_similarity": 0.78}) == 0.78

    with TestingSessionLocal() as db:
        m_no_rag = db.query(ChatMessage).filter(ChatMessage.id == no_rag_msg_id).first()
        m_rag = db.query(ChatMessage).filter(ChatMessage.id == rag_msg_id).first()
        assert m_no_rag is not None and m_no_rag.rag_used is False
        assert m_no_rag.confidence_score is None
        assert m_rag is not None and m_rag.rag_used is True
        assert m_rag.confidence_score == pytest.approx(expected_avg, rel=1e-4)


def test_deduplicate_tool_results_keeps_unique_tool_names_and_merges_rows():
    from agentic.core import deduplicate_tool_results

    calls = [
        {"tool_name": "query_database", "result": {"success": True, "rows": [{"site": "Urban Rise"}], "row_count": 1}},
        {"tool_name": "query_database", "result": {"success": True, "rows": [{"site": "Heaven Hill"}, {"site": "Urban Rise"}], "row_count": 2}},
        {"tool_name": "search_policies", "result": {"found": True, "count": 1, "results": [{"source_file": "A.pdf", "page_number": 1, "section_heading": "S1", "summary": "Rule 1"}]}},
        {"tool_name": "search_policies", "result": {"found": True, "count": 1, "results": [{"source_file": "B.pdf", "page_number": 2, "section_heading": "S2", "summary": "Rule 2"}]}},
    ]
    names, results = deduplicate_tool_results(calls)
    assert names == ["query_database", "search_policies"]
    assert len(results) == 2
    assert results[0]["row_count"] == 2
    assert len(results[0]["rows"]) == 2
    assert results[1]["count"] == 2
    assert len(results[1]["results"]) == 2


def test_returning_to_session_after_a_week_updates_summary_and_keeps_first_title(monkeypatch):
    assert (
        ChatService.derive_conversation_title(
            ["hola"],
            assistant_messages=["¡Hola! ¿En qué puedo ayudarte hoy?"],
        )
        == "SiteSense Agent Greeting"
    )
    fallback_title = ChatService.derive_conversation_title(
        ["tell me again"],
        assistant_messages=["Last time we checked forklift aisle clearance and loading dock fire extinguishers."],
    )
    assert "Forklift" in fallback_title and "Aisle" in fallback_title

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    with TestingSessionLocal() as db:
        user = User(
            first_name="Weekly",
            last_name="Returner",
            email="weekly.return@example.com",
            role="admin",
            password_hash=hash_password("WeeklyPass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        sess = ChatSession(
            title="Forklift Speed Limits Policy",
            user_id=user.id,
            created_at=week_ago,
            updated_at=week_ago,
            summary="The user has discussed about forklift speed limits in Warehouse A.",
            summary_status="completed",
        )
        db.add(sess)
        db.flush()
        db.add(
            ChatMessage(
                session_id=sess.id,
                user_id=user.id,
                user_message="What are the forklift speed limits?",
                assistant_response="Maximum 10 km/h inside Warehouse A.",
                started_at=week_ago,
                completed_at=week_ago,
            )
        )
        db.commit()
        sess_id = str(sess.id)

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
            json={"identifier": "weekly.return@example.com", "password": "WeeklyPass123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        r = client.post(
            f"/api/v1/chat/sessions/{sess_id}/messages",
            headers=headers,
            json={"content": "Also check emergency exit clearance rules today"},
        )
        assert r.status_code == 201

    with TestingSessionLocal() as db:
        refreshed = db.query(ChatSession).filter(ChatSession.id == uuid.UUID(sess_id)).first()
        assert refreshed is not None
        assert refreshed.session_id == refreshed.id
        # Title remains anchored to first substantive turn
        assert refreshed.title == "Forklift Speed Limits Policy"
        # Returning after a week resets summary_status to pending and updates summary with new turn context
        assert refreshed.summary_status == "pending"
        assert refreshed.summary is not None
        assert "emergency exit" in refreshed.summary.lower() or "forklift" in refreshed.summary.lower()


def test_session_summary_includes_rag_cv_violations_and_database_findings():
    from agentic.toon import summarize_session_with_toon
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.knowledge_compliance import Finding, Rule

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        company = Company(name="Evidence Corp", code="EVID")
        db.add(company)
        db.flush()
        site = Site(name="Yard B", type="construction", company_id=company.id, active=True)
        db.add(site)
        db.flush()
        user = User(
            first_name="Ev",
            last_name="Tester",
            email="ev.tester@example.com",
            role="admin",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password("EvPass123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        inspection = Inspection(site_id=site.id, user_id=user.id, status="completed")
        db.add(inspection)
        db.flush()
        media = Media(
            filename="yard_b.jpg",
            path="chat/yard_b.jpg",
            mime_type="image/jpeg",
            media_type="image",
            site_id=site.id,
            uploaded_by=user.id,
            source="chat_messages",
        )
        db.add(media)
        db.flush()
        rule = Rule(
            name="PPE Helmet Rule",
            description="Helmets mandatory",
            rule_type="required_object",
            parameters={"class": "safety_helmet"},
            policy_ref="WHP-003",
            severity="high",
            is_active=True,
        )
        db.add(rule)
        db.flush()
        sess = ChatSession(title="Yard B Audit", user_id=user.id, site_id=site.id)
        db.add(sess)
        db.flush()
        msg = ChatMessage(
            session_id=sess.id,
            user_id=user.id,
            site_id=site.id,
            attached_media_id=media.id,
            user_message="Check this image for PPE violations and open inspection counts.",
            assistant_response=(
                "### Executive Summary\n"
                "Detected 1 worker without a safety helmet near machinery. "
                "Proposed remediation ticket TCK-AB12CD34 under WHP-003; Yard B shows 3 open inspections."
            ),
            route="hybrid",
            rag_used=True,
            confidence_score=0.91,
            risk_level="high",
            safety_action="Immediate supervisor verification required.",
            tool_name=["cv_image_detection", "search_policies", "query_database", "auto_propose_ticket"],
            result=[
                {"total_detections": 2, "obstacle_detected": False, "violations_detected": 1},
                {"count": 2, "found": True, "results": [{"section": "WHP-003 PPE", "source_file": "PPE_Policy.pdf"}]},
                {"sql": "SELECT count(*) FROM inspections", "rows": [{"open_inspections": 3}]},
                {"code": "TCK-AB12CD34", "title": "PPE Remediation Ticket", "status": "proposed", "priority": "high"},
            ],
            citations=[{"source_file": "PPE_Policy.pdf", "clause": "WHP-003", "page_number": 2}],
        )
        db.add(msg)
        db.flush()
        db.add(
            Detection(
                media_id=media.id,
                site_id=site.id,
                message_id=msg.id,
                class_name="person",
                confidence=0.88,
                summary="Detected 2 objects (1 person (conf 0.88), 1 machinery (conf 0.81)); 1 violation flagged.",
            )
        )
        db.add(
            Finding(
                inspection_id=inspection.id,
                site_id=site.id,
                rule_id=rule.id,
                media_id=media.id,
                title="Missing Safety Helmet",
                reasoning="Worker observed without helmet near machinery.",
                severity="high",
                status="fail",
                evidence_ids=[str(media.id)],
            )
        )
        db.commit()

        turn_dicts = ChatSummaryService.build_turn_dicts_with_detections(db, [msg])
        assert len(turn_dicts) == 1
        assert "1 person" in turn_dicts[0]["detection_summary"]
        assert "Missing Safety Helmet" in turn_dicts[0]["findings_summary"] or "Worker observed without helmet" in turn_dicts[0]["findings_summary"]

        res = summarize_session_with_toon(turn_dicts, session_title=sess.title)
        assert "TCK-AB12CD34" in res["toon"]
        assert "PPE_Policy.pdf" in res["toon"]
        assert "open_inspections=3" in res["toon"]
        assert "1 person" in res["toon"]
        assert "Missing Safety Helmet" in res["summary"] or "Worker observed without helmet" in res["summary"]
        assert "TCK-AB12CD34" in res["summary"]
        assert "PPE_Policy.pdf" in res["summary"]
        assert "open_inspections=3" in res["summary"]


def test_groq_rate_limit_cooldown_and_save_summary_advances_updated_at():
    import inspect
    from types import SimpleNamespace
    import agentic.toon as toon_mod

    orig_until = toon_mod._GROQ_COOLDOWN_UNTIL
    try:
        toon_mod._GROQ_COOLDOWN_UNTIL = 0.0
        assert toon_mod.is_groq_rate_limited() is False

        exc_429 = RuntimeError("Error code: 429 - Too Many Requests")
        assert toon_mod.is_rate_limit_error(exc_429) is True

        wait = toon_mod.mark_groq_rate_limited(
            SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "120"})),
        )
        assert wait == 120.0
        assert toon_mod.is_groq_rate_limited() is True
    finally:
        toon_mod._GROQ_COOLDOWN_UNTIL = orig_until

    src = inspect.getsource(ChatSummaryService._save_summary)
    assert "GREATEST(" in src
    assert "MAX(cm.started_at)" in src

