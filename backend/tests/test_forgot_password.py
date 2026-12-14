from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models.password_reset import PasswordResetToken
from app.models.users_sites import User
from app.services.email_service import EmailDeliveryResult


@pytest.fixture()
def forgot_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as seed_db:
        seed_db.add_all(
            [
                User(
                    email="reviewer@example.com",
                    first_name="Rev",
                    last_name="One",
                    role="reviewer",
                    password_hash=hash_password("OldPass123"),
                ),
                User(
                    email="super@example.com",
                    first_name="Super",
                    last_name="Admin",
                    role="super_admin",
                    password_hash=hash_password("SuperOld123"),
                ),
            ]
        )
        seed_db.commit()

    app = create_application()
    from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_limiter = LoginRateLimiter(
        None,
        max_ip_attempts=1000,
        max_account_attempts=1000,
        window_seconds=60,
        allow_dev_fallback=True,
    )
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_login_rate_limiter] = lambda: test_limiter
    with TestClient(app) as client:
        yield client, TestingSessionLocal


def test_app_forgot_and_reset_password_flow(forgot_client):
    client, SessionLocal = forgot_client

    # Unknown identifier returns generic 200 without enumeration
    r_unknown = client.post("/api/v1/auth/forgot-password", json={"identifier": "nobody@example.com"})
    assert r_unknown.status_code == 200
    assert r_unknown.json()["success"] is True

    # Super admin cannot reset via main app portal
    r_cross = client.post("/api/v1/auth/forgot-password", json={"identifier": "super@example.com"})
    assert r_cross.status_code == 200
    with SessionLocal() as db:
        assert db.query(PasswordResetToken).count() == 0

    captured = {}

    def fake_send_email(*, to_email, user_name, reset_url, expires_at_iso, portal_label="SiteSense Workspace"):
        captured["to_email"] = to_email
        captured["reset_url"] = reset_url
        return EmailDeliveryResult(success=True, recipient=to_email, smtp_enabled=True)

    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_req = client.post(
            "/api/v1/auth/forgot-password",
            json={"identifier": "reviewer@example.com"},
            headers={"origin": "http://localhost:5173"},
        )
    assert r_req.status_code == 200
    assert captured["to_email"] == "reviewer@example.com"
    assert captured["reset_url"].startswith("http://localhost:5173/auth/reset-password?token=")
    token = captured["reset_url"].split("token=")[1].split("&")[0]

    r_status = client.get(f"/api/v1/auth/reset-password/status?token={token}")
    assert r_status.status_code == 200
    assert r_status.json() == {"status": "pending", "portal": "app"}

    r_confirm = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "NewPass456"},
    )
    assert r_confirm.status_code == 200
    assert r_confirm.json()["portal"] == "app"

    # Replaying single-use token is rejected
    r_replay = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "AnotherPass789"},
    )
    assert r_replay.status_code == 409

    # New password works for login
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@example.com", "password": "NewPass456"},
    )
    assert r_login.status_code == 200


def test_platform_super_admin_forgot_and_reset_password_flow(forgot_client):
    client, _SessionLocal = forgot_client
    captured = {}

    def fake_send_email(*, to_email, user_name, reset_url, expires_at_iso, portal_label="SiteSense Workspace"):
        captured["to_email"] = to_email
        captured["reset_url"] = reset_url
        captured["portal_label"] = portal_label
        return EmailDeliveryResult(success=True, recipient=to_email, smtp_enabled=True)

    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_req = client.post(
            "/api/v1/platform/auth/forgot-password",
            json={"email": "super@example.com"},
            headers={"origin": "http://localhost:5174"},
        )
    assert r_req.status_code == 200
    assert captured["to_email"] == "super@example.com"
    assert captured["portal_label"] == "Platform Super Admin"
    assert "portal=super_admin" in captured["reset_url"]
    assert captured["reset_url"].startswith("http://localhost:5174/auth/reset-password?token=")

    token = captured["reset_url"].split("token=")[1].split("&")[0]
    r_confirm = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "SuperNew456"},
    )
    assert r_confirm.status_code == 200
    assert r_confirm.json()["portal"] == "super_admin"

    r_login = client.post(
        "/api/v1/platform/auth/login",
        json={"email": "super@example.com", "password": "SuperNew456"},
    )
    assert r_login.status_code == 200


def test_logout_accepts_empty_and_token_bodies(forgot_client):
    client, _SessionLocal = forgot_client

    r_no_body = client.post("/api/v1/auth/logout")
    assert r_no_body.status_code == 200
    assert r_no_body.json()["success"] is True

    r_empty_json = client.post("/api/v1/auth/logout", json={})
    assert r_empty_json.status_code == 200
    assert r_empty_json.json()["success"] is True

    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@example.com", "password": "OldPass123"},
    )
    assert r_login.status_code == 200
    rt = r_login.json()["refresh_token"]

    r_with_token = client.post("/api/v1/auth/logout", json={"refresh_token": rt})
    assert r_with_token.status_code == 200

    r_refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
    assert r_refresh.status_code == 401
