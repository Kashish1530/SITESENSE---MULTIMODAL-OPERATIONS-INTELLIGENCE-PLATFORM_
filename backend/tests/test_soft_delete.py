from datetime import datetime, timezone
from unittest.mock import patch
import uuid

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
from app.models.agent_review import ChatMessage, ChatSession
from app.models.knowledge_compliance import Policy, PolicyChunk
from app.models.password_reset import PasswordResetToken
from app.models.users_sites import Company, RefreshToken, Site, User
from app.services.email_service import EmailDeliveryResult
from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter


@pytest.fixture()
def soft_delete_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        company = Company(name="SoftDelete Corp", code="SOFTDEL")
        db.add(company)
        db.flush()

        site = Site(
            name="Primary Warehouse",
            type="warehouse",
            company_id=company.id,
            active=True,
        )
        db.add(site)
        db.flush()

        super_admin_primary = User(
            first_name="Primary",
            last_name="Super",
            email="super.primary@softdelete.io",
            role="super_admin",
            password_hash=hash_password("SuperPass123"),
            is_active=True,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        super_admin_secondary = User(
            first_name="Secondary",
            last_name="Super",
            email="super.secondary@softdelete.io",
            role="super_admin",
            password_hash=hash_password("SuperPass123"),
            is_active=True,
            created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
        admin = User(
            first_name="Site",
            last_name="Admin",
            email="admin@softdelete.io",
            role="admin",
            company_id=company.id,
            password_hash=hash_password("AdminPass123"),
            is_active=True,
        )
        manager = User(
            first_name="Site",
            last_name="Manager",
            email="manager@softdelete.io",
            role="manager",
            company_id=company.id,
            password_hash=hash_password("ManagerPass123"),
            is_active=True,
        )
        db.add_all([super_admin_primary, super_admin_secondary, admin, manager])
        db.flush()

        manager.site_id = site.id
        site.supervisor_name = manager.name

        mgr_session = ChatSession(title="Manager Session", user_id=manager.id, site_id=site.id)
        db.add(mgr_session)
        db.flush()
        db.add(
            ChatMessage(
                session_id=mgr_session.id,
                user_id=manager.id,
                site_id=site.id,
                user_message="Check exit clearance",
                assistant_response="Exit clearance verified.",
            )
        )

        policy = Policy(
            title="Walkway Safety SOP",
            version="1.0",
            source_file="walkway_sop.pdf",
            description="Keep aisles unobstructed",
            status="active",
            is_active=True,
            company_id=company.id,
            admin_name="Site Admin",
        )
        db.add(policy)
        db.flush()

        chunk = PolicyChunk(
            policy_id=policy.id,
            chunk_index=0,
            page_number=1,
            section_heading="Section 1",
            content="Emergency exits must stay clear.",
        )
        db.add(chunk)
        db.commit()

        ids = {
            "company_id": company.id,
            "site_id": site.id,
            "super_primary_id": super_admin_primary.id,
            "super_secondary_id": super_admin_secondary.id,
            "admin_id": admin.id,
            "manager_id": manager.id,
            "policy_id": policy.id,
        }

    app = create_application()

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
        yield client, TestingSessionLocal, ids


def _login(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/v1/auth/login", json={"identifier": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def test_user_soft_delete_blocks_access_hides_listing_and_reserves_email(soft_delete_client):
    client, SessionLocal, ids = soft_delete_client

    admin_tokens = _login(client, "admin@softdelete.io", "AdminPass123")
    manager_tokens = _login(client, "manager@softdelete.io", "ManagerPass123")

    # Manager works before deactivation
    pre_res = client.get(
        "/api/v1/sites",
        headers={"Authorization": f"Bearer {manager_tokens['access_token']}"},
    )
    assert pre_res.status_code == 200

    # Admin soft-deletes manager
    del_res = client.delete(
        f"/api/v1/admin/users/{ids['manager_id']}",
        headers={"Authorization": f"Bearer {admin_tokens['access_token']}"},
    )
    assert del_res.status_code == 200

    # DB retains user + email + related records with is_active=False and revoked refresh tokens
    with SessionLocal() as db:
        mgr = db.query(User).filter(User.id == ids["manager_id"]).first()
        assert mgr is not None
        assert mgr.email == "manager@softdelete.io"
        assert mgr.is_active is False
        sessions = (
            db.query(ChatSession)
            .execution_options(include_inactive=True)
            .filter(ChatSession.user_id == ids["manager_id"])
            .all()
        )
        assert sessions and all(s.is_active is False for s in sessions)
        active_tokens = (
            db.query(RefreshToken)
            .filter(RefreshToken.user_id == ids["manager_id"], RefreshToken.revoked.is_(False))
            .count()
        )
        assert active_tokens == 0

    # Manager excluded from active user listings
    list_res = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_tokens['access_token']}"},
    )
    assert list_res.status_code == 200
    assert all(u["email"] != "manager@softdelete.io" for u in list_res.json()["items"])

    # Existing access token & refresh token are rejected
    me_res = client.get(
        "/api/v1/sites",
        headers={"Authorization": f"Bearer {manager_tokens['access_token']}"},
    )
    assert me_res.status_code == 401

    ref_res = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": manager_tokens["refresh_token"]},
    )
    assert ref_res.status_code == 401

    # Fresh login is blocked
    login_res = client.post(
        "/api/v1/auth/login",
        json={"identifier": "manager@softdelete.io", "password": "ManagerPass123"},
    )
    assert login_res.status_code == 401

    # Forgot password issues no reset token
    with patch(
        "app.services.email_service.send_password_reset_email",
        return_value=EmailDeliveryResult(success=True, recipient="manager@softdelete.io", smtp_enabled=True),
    ):
        fp_res = client.post(
            "/api/v1/auth/forgot-password",
            json={"identifier": "manager@softdelete.io"},
        )
        assert fp_res.status_code == 200
    with SessionLocal() as db:
        assert db.query(PasswordResetToken).filter(PasswordResetToken.user_id == ids["manager_id"]).count() == 0

    # Email stays reserved against new user creation
    dup_res = client.post(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {admin_tokens['access_token']}"},
        json={
            "first_name": "Replacement",
            "last_name": "Manager",
            "email": "manager@softdelete.io",
            "role": "manager",
            "password": "Password123",
        },
    )
    assert dup_res.status_code == 409


def test_super_admin_soft_delete_blocks_login_and_hides_from_list(soft_delete_client):
    client, SessionLocal, ids = soft_delete_client

    p_login = client.post(
        "/api/v1/platform/auth/login",
        json={"email": "super.primary@softdelete.io", "password": "SuperPass123"},
    )
    assert p_login.status_code == 200, p_login.text
    p_token = p_login.json()["token"]

    del_res = client.delete(
        f"/api/v1/platform/super-admins/{ids['super_secondary_id']}",
        headers={"Authorization": f"Bearer {p_token}"},
    )
    assert del_res.status_code == 200, del_res.text

    with SessionLocal() as db:
        sec = db.query(User).filter(User.id == ids["super_secondary_id"]).first()
        assert sec is not None
        assert sec.is_active is False
        assert sec.email == "super.secondary@softdelete.io"

    list_res = client.get(
        "/api/v1/platform/super-admins",
        headers={"Authorization": f"Bearer {p_token}"},
    )
    assert list_res.status_code == 200
    assert all(a["email"] != "super.secondary@softdelete.io" for a in list_res.json())

    sec_login = client.post(
        "/api/v1/platform/auth/login",
        json={"email": "super.secondary@softdelete.io", "password": "SuperPass123"},
    )
    assert sec_login.status_code == 401


def test_policy_soft_delete_marks_is_active_false_and_preserves_status(soft_delete_client):
    client, SessionLocal, ids = soft_delete_client
    admin_tokens = _login(client, "admin@softdelete.io", "AdminPass123")
    headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

    pre_list = client.get("/api/v1/policies", headers=headers)
    assert pre_list.status_code == 200
    assert any(item["id"] == str(ids["policy_id"]) for item in pre_list.json()["items"])

    del_res = client.delete(f"/api/v1/policies/{ids['policy_id']}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["is_active"] is False

    with SessionLocal() as db:
        pol = db.query(Policy).filter(Policy.id == ids["policy_id"]).first()
        assert pol is not None
        assert pol.is_active is False
        assert pol.status == "active"
        assert db.query(PolicyChunk).filter(PolicyChunk.policy_id == ids["policy_id"]).count() == 1

    post_list = client.get("/api/v1/policies", headers=headers)
    assert post_list.status_code == 200
    assert all(item["id"] != str(ids["policy_id"]) for item in post_list.json()["items"])

    assert client.get(f"/api/v1/policies/{ids['policy_id']}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/policies/{ids['policy_id']}/document", headers=headers).status_code == 404
    assert client.get(f"/api/v1/policies/{ids['policy_id']}/chunks", headers=headers).status_code == 404
    assert client.delete(f"/api/v1/policies/{ids['policy_id']}", headers=headers).status_code == 404


def test_site_soft_delete_marks_inactive_and_hides_from_list(soft_delete_client):
    client, SessionLocal, ids = soft_delete_client
    admin_tokens = _login(client, "admin@softdelete.io", "AdminPass123")
    headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

    pre_sites = client.get("/api/v1/sites", headers=headers)
    assert pre_sites.status_code == 200
    assert any(s["id"] == str(ids["site_id"]) for s in pre_sites.json()["items"])

    del_res = client.delete(f"/api/v1/sites/{ids['site_id']}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["is_active"] is False

    with SessionLocal() as db:
        site = db.query(Site).filter(Site.id == ids["site_id"]).first()
        assert site is not None
        assert site.active is False

    post_sites = client.get("/api/v1/sites", headers=headers)
    assert post_sites.status_code == 200
    assert all(s["id"] != str(ids["site_id"]) for s in post_sites.json()["items"])

    assert client.delete(f"/api/v1/sites/{ids['site_id']}", headers=headers).status_code == 404
