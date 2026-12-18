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
from app.models.password_reset import PasswordResetRequest, PasswordResetToken
from app.models.system import Notification
from app.models.users_sites import Company, User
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
        company_a = Company(name="Company A", code="COMPA")
        company_b = Company(name="Company B", code="COMPB")
        seed_db.add_all([company_a, company_b])
        seed_db.flush()
        seed_db.add_all(
            [
                User(
                    email="reviewer@example.com",
                    first_name="Rev",
                    last_name="One",
                    role="reviewer",
                    company_id=company_a.id,
                    company_name=company_a.name,
                    password_hash=hash_password("OldPass123"),
                ),
                User(
                    email="admin@example.com",
                    first_name="Company",
                    last_name="Admin",
                    role="admin",
                    company_id=company_a.id,
                    company_name=company_a.name,
                    password_hash=hash_password("AdminOld123"),
                ),
                User(
                    email="other_admin@example.com",
                    first_name="Other",
                    last_name="Admin",
                    role="admin",
                    company_id=company_b.id,
                    company_name=company_b.name,
                    password_hash=hash_password("OtherOld123"),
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
        assert db.query(PasswordResetRequest).count() == 0

    captured = {}

    def fake_send_email(*, to_email, user_name, reset_url, expires_at_iso, portal_label="SiteSense Workspace"):
        captured["to_email"] = to_email
        captured["reset_url"] = reset_url
        return EmailDeliveryResult(success=True, recipient=to_email, smtp_enabled=True)

    # 1) Non-admin role submits forgot-password -> goes to Admin for approval (no token/email yet!)
    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_req = client.post(
            "/api/v1/auth/forgot-password",
            json={"identifier": "reviewer@example.com"},
            headers={"origin": "http://localhost:5173"},
        )
    assert r_req.status_code == 200
    assert captured == {}
    with SessionLocal() as db:
        assert db.query(PasswordResetToken).count() == 0
        req_row = db.query(PasswordResetRequest).one()
        assert req_row.approver_role == "admin"
        assert req_row.status == "pending"
        assert db.query(Notification).filter(Notification.notification_type == "password_reset_request").count() == 1

    # Other company's admin cannot see or approve this request
    r_other_admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "other_admin@example.com", "password": "OtherOld123"},
    )
    assert r_other_admin_login.status_code == 200
    other_admin_headers = {"Authorization": f"Bearer {r_other_admin_login.json()['access_token']}"}
    assert client.get("/api/v1/admin/password-reset-requests", headers=other_admin_headers).json() == []

    # Super admin does not see non-admin role requests in platform queue
    r_super_login = client.post(
        "/api/v1/platform/auth/login",
        json={"email": "super@example.com", "password": "SuperOld123"},
    )
    assert r_super_login.status_code == 200
    super_headers = {"Authorization": f"Bearer {r_super_login.json()['token']}"}
    assert client.get("/api/v1/platform/password-reset-requests", headers=super_headers).json() == []

    # Same-company Admin logs in, sees the request, and approves it
    r_admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "AdminOld123"},
    )
    assert r_admin_login.status_code == 200
    admin_headers = {"Authorization": f"Bearer {r_admin_login.json()['access_token']}"}

    r_list = client.get("/api/v1/admin/password-reset-requests", headers=admin_headers)
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 1
    assert items[0]["user_email"] == "reviewer@example.com"
    assert items[0]["status"] == "pending"
    request_id = items[0]["id"]

    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_approve = client.post(
            f"/api/v1/admin/password-reset-requests/{request_id}/approve",
            headers=admin_headers,
        )
    assert r_approve.status_code == 200
    assert r_approve.json()["email_sent"] is True
    assert r_approve.json()["reset_url"] is None
    assert r_approve.json()["request"]["status"] == "approved"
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


def test_admin_forgot_password_routes_to_superadmin_and_reject_flow(forgot_client):
    client, SessionLocal = forgot_client
    captured = {}

    def fake_send_email(*, to_email, user_name, reset_url, expires_at_iso, portal_label="SiteSense Workspace"):
        captured["to_email"] = to_email
        captured["reset_url"] = reset_url
        return EmailDeliveryResult(success=True, recipient=to_email, smtp_enabled=True)

    # Admin submits forgot-password -> goes to Super Admin (not Admin queue)
    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_req = client.post(
            "/api/v1/auth/forgot-password",
            json={"identifier": "admin@example.com"},
            headers={"origin": "http://localhost:5173"},
        )
    assert r_req.status_code == 200
    assert captured == {}

    r_super_login = client.post(
        "/api/v1/platform/auth/login",
        json={"email": "super@example.com", "password": "SuperOld123"},
    )
    assert r_super_login.status_code == 200
    super_headers = {"Authorization": f"Bearer {r_super_login.json()['token']}"}

    r_list = client.get("/api/v1/platform/password-reset-requests", headers=super_headers)
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 1
    assert items[0]["user_email"] == "admin@example.com"
    assert items[0]["approver_role"] == "super_admin"
    assert items[0]["status"] == "pending"
    req_id = items[0]["id"]

    # Super Admin approves -> email sent to admin, admin can now reset password
    with patch("app.services.email_service.send_password_reset_email", side_effect=fake_send_email):
        r_approve = client.post(
            f"/api/v1/platform/password-reset-requests/{req_id}/approve",
            headers=super_headers,
        )
    assert r_approve.status_code == 200
    assert r_approve.json()["request"]["status"] == "approved"
    assert captured["to_email"] == "admin@example.com"
    token = captured["reset_url"].split("token=")[1].split("&")[0]

    r_confirm = client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "AdminNew456"},
    )
    assert r_confirm.status_code == 200

    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "AdminNew456"},
    )
    assert r_login.status_code == 200

    # Test rejection flow: reviewer requests again, admin denies -> no token issued
    client.post(
        "/api/v1/auth/forgot-password",
        json={"identifier": "reviewer@example.com"},
    )
    admin_headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}
    pending_reqs = client.get(
        "/api/v1/admin/password-reset-requests?status=pending",
        headers=admin_headers,
    ).json()
    assert len(pending_reqs) == 1
    r_reject = client.post(
        f"/api/v1/admin/password-reset-requests/{pending_reqs[0]['id']}/reject",
        json={"reason": "Verify identity in person first"},
        headers=admin_headers,
    )
    assert r_reject.status_code == 200
    assert r_reject.json()["status"] == "rejected"
    assert r_reject.json()["rejection_reason"] == "Verify identity in person first"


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
