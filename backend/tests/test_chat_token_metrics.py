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


def test_chat_message_turn_persists_non_null_token_and_cost_columns():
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
