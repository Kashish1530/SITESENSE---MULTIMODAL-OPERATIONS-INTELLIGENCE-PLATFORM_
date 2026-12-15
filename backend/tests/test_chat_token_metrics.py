import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agentic.core import resolve_token_cost_breakdown
import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models.agent_review import ChatMessage, ChatSession
from app.models.users_sites import Company, Site, User
from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter


def test_resolve_token_cost_breakdown_prefers_provider_usage():
    res = resolve_token_cost_breakdown(
        prompt_text="Check walkway policy",
        output_text="Walkways must remain clear.",
        prompt_tokens=120,
        completion_tokens=45,
        total_tokens=165,
        cost_per_1k_tokens=0.003,
        provider_usage_seen=True,
    )
    assert res["prompt_tokens"] == 120
    assert res["completion_tokens"] == 45
    assert res["total_tokens"] == 165
    assert res["token_source"] == "provider"
    assert res["cost_usd"] > 0
    assert res["cost_source"] == "estimated"


def test_resolve_token_cost_breakdown_estimates_split_from_total():
    res = resolve_token_cost_breakdown(
        prompt_text="Compare our PPE safety helmet policy with recent site detections.",
        output_text="x" * 3394,
        total_tokens=6487,
        cost_usd=0.019461,
        provider_usage_seen=False,
    )
    assert res["prompt_tokens"] > 0
    assert res["completion_tokens"] > 0
    assert res["prompt_tokens"] + res["completion_tokens"] == 6487
    assert res["token_source"] == "estimated"
    assert res["cost_usd"] == 0.019461
    assert res["cost_source"] == "estimated"


def test_chat_message_turn_persists_non_null_token_and_cost_columns(monkeypatch):
    from app.config.settings import get_settings

    # Configure pricing via the environment so it survives settings reloads
    # during app startup (attribute monkeypatches on a cached instance do not).
    monkeypatch.setenv("AGENT_COST_PER_1K_TOKENS", "0.003")
    get_settings.cache_clear()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        company = Company(name="Metrics Corp", code="METR")
        db.add(company)
        db.flush()
        site = Site(name="Metrics Site", type="warehouse", company_id=company.id, active=True)
        db.add(site)
        db.flush()
        user = User(
            first_name="Chat",
            last_name="Tester",
            email="chat.metrics@example.com",
            role="admin",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password("ChatPass123"),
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
        login = client.post(
            "/api/v1/auth/login",
            json={"identifier": "chat.metrics@example.com", "password": "ChatPass123"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]

        res = client.post(
            f"/api/v1/chat/sessions/{session_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "Check PPE safety helmet policy"},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["total_tokens"] > 0
        assert body["estimated_cost_usd"] > 0

    with TestingSessionLocal() as db:
        msg = db.query(ChatMessage).first()
        assert msg is not None
        assert msg.prompt_tokens is not None and msg.prompt_tokens > 0
        assert msg.completion_tokens is not None and msg.completion_tokens > 0
        assert msg.total_tokens == msg.prompt_tokens + msg.completion_tokens
        assert msg.token_source is not None
        assert msg.cost_usd is not None and msg.cost_usd > 0
        assert msg.cost_source is not None


def test_chat_message_persists_attached_media_id_on_pipeline_error_and_list(tmp_path, monkeypatch):
    import uuid
    from PIL import Image
    from app.models.inspections_media import Inspection, Media
    from app.schemas.chat import ChatAttachmentItem, ChatMessageCreate
    from app.services.chat_service import ChatService
    from app.services.storage_service import storage_service

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        comp = Company(name="Media Link Co", code="MLC")
        db.add(comp)
        db.flush()
        site = Site(name="Dock One", type="warehouse", company_id=comp.id, active=True)
        db.add(site)
        db.flush()
        usr = User(
            first_name="Media",
            last_name="Tester",
            email="media.link@example.com",
            password_hash=hash_password("ChatPass123"),
            role="admin",
            company_id=comp.id,
        )
        db.add(usr)
        db.flush()
        sess = ChatSession(user_id=usr.id, site_id=site.id, title="Media Link Chat")
        db.add(sess)
        db.flush()
        insp = Inspection(site_id=site.id, user_id=usr.id, status="completed", summary="Seed")
        db.add(insp)
        db.flush()
        existing_media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            type="image",
            path="seed/sample.jpg",
            filename="sample.jpg",
            mime_type="image/jpeg",
            file_size_bytes=123,
        )
        db.add(existing_media)
        db.commit()

        # Case A: attached_media_ids fallback populates attached_media_id
        resp_list = ChatService.send_message(
            db,
            sess.id,
            usr,
            ChatMessageCreate(
                content="Check existing media",
                attached_media_ids=[existing_media.id],
            ),
        )
        assert resp_list.user_message.attached_media_id == existing_media.id
        msg_a = db.query(ChatMessage).filter(ChatMessage.user_message == "Check existing media").first()
        assert msg_a is not None and msg_a.attached_media_id == existing_media.id

        # Case B: uploaded attachment whose downstream CV pipeline raises still keeps attached_media_id
        monkeypatch.setattr(storage_service, "base_dir", tmp_path)
        att_rel = "chat/test_upload.png"
        abs_att = tmp_path / att_rel
        abs_att.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), color=(120, 120, 120)).save(abs_att)

        att_id = uuid.uuid4()
        storage_service.register_chat_attachment(
            relative_path=att_rel,
            owner_id=usr.id,
            session_id=sess.id,
            filename="test_upload.png",
            media_type="image",
            mime_type="image/png",
            attachment_id=att_id,
        )

        import app.workers.image_tasks as img_tasks_mod
        from app.services.detection_service import DetectionService
        from agentic import core as agent_core

        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        monkeypatch.setattr(
            img_tasks_mod,
            "run_single_media_pipeline",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("simulated CV failure")),
        )
        monkeypatch.setattr(
            DetectionService,
            "run_parallel_detection_and_classification",
            classmethod(lambda cls, *args, **kwargs: ([], None, {"available": False})),
        )
        monkeypatch.setattr(
            agent_core,
            "SiteSenseAgent",
            type("_FakeAgent", (), {"run": lambda self, **kw: {"answer": "Checked.", "route": "multimodal", "tools_called": []}}),
        )
        monkeypatch.setattr(
            ChatService,
            "_normalize_attachment_metadata",
            classmethod(lambda cls, *a, **kw: [{
                "id": str(att_id),
                "name": "test_upload.png",
                "type": "image",
                "size": 128,
                "storage_path": att_rel,
                "mime_type": "image/png",
                "preview_url": f"/api/v1/chat/attachments/{att_id}",
            }]),
        )

        resp_att = ChatService.send_message(
            db,
            sess.id,
            usr,
            ChatMessageCreate(
                content="Inspect uploaded photo",
                attachments=[ChatAttachmentItem(id=str(att_id), name="test_upload.png", type="image")],
            ),
        )
        msg_b = db.query(ChatMessage).filter(ChatMessage.user_message == "Inspect uploaded photo").first()
        assert msg_b is not None
        assert msg_b.attached_media_id is not None
        assert resp_att.user_message.attached_media_id == msg_b.attached_media_id
        linked_b = db.query(Media).filter(Media.id == msg_b.attached_media_id).first()
        assert linked_b is not None
        assert linked_b.source == "chat_messages"
        assert linked_b.chat_message_id == msg_b.id
        assert linked_b.uploaded_by == usr.id


def test_multiple_chat_uploads_create_distinct_media_rows_and_link_foreign_keys(tmp_path, monkeypatch):
    from io import BytesIO
    import uuid
    from fastapi.testclient import TestClient
    from PIL import Image
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db.session import get_db
    from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter
    from app.core.security import hash_password
    from app.db.base import Base
    from app.main import create_application
    from app.models.agent_review import ChatMessage, ChatSession
    from app.models.inspections_media import Media
    from app.models.users_sites import User
    from app.services.storage_service import storage_service

    monkeypatch.setattr(storage_service, "base_dir", tmp_path)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        user = User(
            first_name="Multi",
            last_name="Uploader",
            email="multi.media@example.com",
            role="reviewer",
            password_hash=hash_password("MultiMedia123"),
            is_active=True,
        )
        db.add(user)
        db.flush()
        sess = ChatSession(title="Multi Photo Session", user_id=user.id)
        db.add(sess)
        db.commit()
        sess_id = str(sess.id)
        uid = user.id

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

    def _png_bytes(color):
        buf = BytesIO()
        Image.new("RGB", (48, 48), color=color).save(buf, format="PNG")
        return buf.getvalue()

    with TestClient(app) as client:
        token = client.post(
            "/api/v1/auth/login",
            json={"identifier": "multi.media@example.com", "password": "MultiMedia123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        up1 = client.post(
            "/api/v1/chat/upload-attachment",
            headers=headers,
            data={"session_id": sess_id},
            files={"file": ("bay1.png", _png_bytes((200, 40, 40)), "image/png")},
        )
        up2 = client.post(
            "/api/v1/chat/upload-attachment",
            headers=headers,
            data={"session_id": sess_id},
            files={"file": ("bay2.png", _png_bytes((40, 200, 40)), "image/png")},
        )
        assert up1.status_code == 201, up1.text
        assert up2.status_code == 201, up2.text
        m1_id = uuid.UUID(up1.json()["id"])
        m2_id = uuid.UUID(up2.json()["id"])
        assert m1_id != m2_id

        with TestingSessionLocal() as db:
            rows = db.query(Media).filter(Media.id.in_([m1_id, m2_id])).all()
            assert len(rows) == 2
            assert all(r.source == "chat_messages" for r in rows)
            assert all(r.uploaded_by == uid for r in rows)
            assert all((r.metadata_json or {}).get("minio_object_key") for r in rows)

        msg_resp = client.post(
            f"/api/v1/chat/sessions/{sess_id}/messages",
            headers=headers,
            json={
                "content": "Check both uploaded bays",
                "attached_media_id": str(m1_id),
                "attachments": [
                    {"id": str(m1_id), "name": "bay1.png", "type": "image"},
                    {"id": str(m2_id), "name": "bay2.png", "type": "image"},
                ],
            },
        )
        assert msg_resp.status_code == 201, msg_resp.text
        assert msg_resp.json()["user_message"]["attached_media_id"] == str(m1_id)

        with TestingSessionLocal() as db:
            turn = db.query(ChatMessage).filter(ChatMessage.user_message == "Check both uploaded bays").first()
            assert turn is not None
            assert turn.attached_media_id == m1_id
            linked_rows = db.query(Media).filter(Media.id.in_([m1_id, m2_id])).all()
            assert len(linked_rows) == 2
            assert all(r.chat_message_id == turn.id for r in linked_rows)
            assert all(r.source == "chat_messages" for r in linked_rows)

        hist_resp = client.get(f"/api/v1/chat/sessions/{sess_id}/messages", headers=headers)
        assert hist_resp.status_code == 200
        user_hist = [m for m in hist_resp.json()["items"] if m["role"] == "user"]
        assert user_hist
        assert user_hist[0]["attached_media_id"] == str(m1_id)
        assert len(user_hist[0]["attachment_metadata"]) == 2
        assert {a["id"] for a in user_hist[0]["attachment_metadata"]} == {str(m1_id), str(m2_id)}
