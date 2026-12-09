"""End-to-end tests verifying Super Admin persistence & Company Admin database sync."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models.account_setup import AccountSetupToken
from app.models.platform import PlatformCompanyRequest, PlatformSetting
from app.models.system import AuditLog
from app.models.users_sites import Company, User
from app.services.platform_service import (
    SEED_SUPER_ADMIN_EMAIL,
    SEED_SUPER_ADMIN_PASSWORD,
    PlatformService,
)


def _seed_admin_user(session: Session, email: str) -> User:
    user = session.query(User).filter(User.email == email).first()
    if user is None:
        user = User(
            name="Tenant Company Admin",
            email=email,
            role="admin",
            password_hash=hash_password("SiteSense@2026"),
            is_active=True,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
    return user


def _platform_login(client: TestClient, email: str = SEED_SUPER_ADMIN_EMAIL, password: str = SEED_SUPER_ADMIN_PASSWORD) -> str:
    res = client.post("/api/v1/platform/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def test_platform_superadmin_syncs_to_db_and_admin_endpoints(client: TestClient):
    PlatformService.ensure_schema_and_seed(engine)

    session = SessionLocal()
    unique = uuid.uuid4().hex[:8]
    tenant_admin_email = f"tenant.admin.{unique}@sitesense.io"
    comp_code = f"SYNC{unique.upper()[:6]}"
    comp_name = f"Sync Test Org {unique}"
    comp_email = f"ops.{unique}@synctest.io"
    invited_email = f"invited.company.admin.{unique}@synctest.io"
    new_sa_email = f"sa.{unique}@sitesense.demo"

    company_id: uuid.UUID | None = None
    invited_user_id: uuid.UUID | None = None
    new_sa_id: uuid.UUID | None = None

    try:
        _seed_admin_user(session, tenant_admin_email)
        sa_token = _platform_login(client)
        sa_headers = {"Authorization": f"Bearer {sa_token}"}

        # Tenant login must reject super_admin account cleanly
        bad_tenant_login = client.post(
            "/api/v1/auth/login",
            json={"email": SEED_SUPER_ADMIN_EMAIL, "password": SEED_SUPER_ADMIN_PASSWORD},
        )
        assert bad_tenant_login.status_code == 401

        # Tenant admin login + RBAC check against /platform/*
        tenant_login = client.post(
            "/api/v1/auth/login",
            json={"email": tenant_admin_email, "password": "SiteSense@2026"},
        )
        assert tenant_login.status_code == 200
        admin_headers = {"Authorization": f"Bearer {tenant_login.json()['token']}"}

        forbidden = client.get("/api/v1/platform/companies", headers=admin_headers)
        assert forbidden.status_code == 403

        # 1. Super Admin creates & updates a company -> persisted in DB + visible on Admin /admin/companies
        create_res = client.post(
            "/api/v1/platform/companies",
            headers=sa_headers,
            json={
                "name": comp_name,
                "code": comp_code,
                "contactPerson": "Priya Nair",
                "contactEmail": comp_email,
                "contactPhone": "+1 555 0199",
                "address": "100 Harbor Rd",
            },
        )
        assert create_res.status_code == 201, create_res.text
        created_company = create_res.json()
        company_id = uuid.UUID(created_company["id"])

        edit_res = client.patch(
            f"/api/v1/platform/companies/{company_id}",
            headers=sa_headers,
            json={"contactPerson": "Priya Nair Updated", "address": "200 Harbor Rd"},
        )
        assert edit_res.status_code == 200
        assert edit_res.json()["contactPerson"] == "Priya Nair Updated"

        status_res = client.post(
            f"/api/v1/platform/companies/{company_id}/status",
            headers=sa_headers,
            json={"status": "Inactive"},
        )
        assert status_res.status_code == 200
        assert status_res.json()["status"] == "Inactive"

        admin_companies = client.get("/api/v1/admin/companies", headers=admin_headers)
        assert admin_companies.status_code == 200
        matched_company = next(
            (c for c in admin_companies.json() if c["id"] == str(company_id)), None
        )
        assert matched_company is not None
        assert matched_company["name"] == comp_name
        assert matched_company["contact_person"] == "Priya Nair Updated"
        assert matched_company["is_active"] is False

        # 2. Super Admin issues invitation linked to company -> persisted + visible in invitations & admin audit logs
        inv_res = client.post(
            "/api/v1/invitations",
            headers=sa_headers,
            json={
                "email": invited_email,
                "name": "Invited Co Admin",
                "company_id": str(company_id),
                "company_name": comp_name,
                "validity_days": 14,
            },
        )
        assert inv_res.status_code == 201, inv_res.text

        list_inv = client.get("/api/v1/platform/invitations", headers=sa_headers)
        assert list_inv.status_code == 200
        matched_inv = next(
            (i for i in list_inv.json() if i["inviteeEmail"] == invited_email), None
        )
        assert matched_inv is not None
        assert matched_inv["companyId"] == str(company_id)
        assert matched_inv["companyName"] == comp_name

        invited_user = session.query(User).filter(User.email == invited_email).first()
        assert invited_user is not None
        invited_user_id = invited_user.id

        # 3. Super Admin updates Platform Settings -> saved in DB + visible via public-config and Admin /admin/settings
        settings_before = client.get("/api/v1/platform/settings", headers=sa_headers).json()
        try:
            updated_payload = {
                "platformName": "SiteSense Synced",
                "companyAdminInvitationValidityDays": 12,
                "dateFormat": "DD/MM/YYYY",
                "dashboardDensity": "Compact",
                "notifications": {
                    "platformActivity": True,
                    "companyRequests": False,
                    "superAdminActivity": True,
                },
            }
            save_settings = client.put(
                "/api/v1/platform/settings",
                headers=sa_headers,
                json=updated_payload,
            )
            assert save_settings.status_code == 200, save_settings.text

            public_cfg = client.get("/api/v1/platform/public-config")
            assert public_cfg.status_code == 200
            assert public_cfg.json()["platformName"] == "SiteSense Synced"
            assert public_cfg.json()["dateFormat"] == "DD/MM/YYYY"

            admin_settings = client.get("/api/v1/admin/settings", headers=admin_headers)
            assert admin_settings.status_code == 200
            plat_sync = admin_settings.json()["platform_settings"]
            assert plat_sync["platform_name"] == "SiteSense Synced"
            assert plat_sync["company_admin_invitation_validity_days"] == 12
            assert plat_sync["dashboard_density"] == "Compact"
            assert plat_sync["notifications"]["companyRequests"] is False
        finally:
            # Restore prior singleton platform settings cleanly
            client.put(
                "/api/v1/platform/settings",
                headers=sa_headers,
                json=settings_before,
            )

        # 4. Super Admin creates another Super Admin -> persisted in DB with NULL supervision, can log in, hidden from /admin/users
        create_sa = client.post(
            "/api/v1/platform/super-admins",
            headers=sa_headers,
            json={"name": "Second Super Admin", "email": new_sa_email, "password": "SuperSecret@123"},
        )
        assert create_sa.status_code == 201, create_sa.text
        assert create_sa.json()["isOwner"] is False
        new_sa_id = uuid.UUID(create_sa.json()["id"])

        # Both the primary owner and secondary super_admin must have NULL supervision in DB,
        # while the primary owner retains isOwner=True and owner deactivation protection.
        session.expire_all()
        seed_sa_row = session.query(User).filter(User.email == SEED_SUPER_ADMIN_EMAIL).first()
        new_sa_row = session.query(User).filter(User.id == new_sa_id).first()
        assert seed_sa_row is not None and seed_sa_row.supervision is None
        assert new_sa_row is not None and new_sa_row.supervision is None

        bootstrap_res = client.get("/api/v1/platform/bootstrap", headers=sa_headers)
        assert bootstrap_res.status_code == 200
        assert bootstrap_res.json()["admin"]["isOwner"] is True

        deactivate_owner_res = client.post(
            f"/api/v1/platform/super-admins/{seed_sa_row.id}/status",
            headers=sa_headers,
            json={"isActive": False},
        )
        assert deactivate_owner_res.status_code == 403

        new_sa_token = _platform_login(client, new_sa_email, "SuperSecret@123")
        assert len(new_sa_token) > 10

        admin_users_res = client.get("/api/v1/admin/users?limit=100", headers=admin_headers)
        assert admin_users_res.status_code == 200
        assert all(u["email"] != new_sa_email for u in admin_users_res.json()["items"])

        # 5. Admin's Audit Logs (/admin/audit-logs) immediately reflect Super Admin actions
        admin_logs = client.get("/api/v1/admin/audit-logs?limit=50", headers=admin_headers)
        assert admin_logs.status_code == 200
        actions = {entry["action"] for entry in admin_logs.json()["items"]}
        assert "company_created" in actions
        assert "company_edited" in actions
        assert "company_deactivated" in actions
        assert "platform_settings_updated" in actions
        assert "administrator_added" in actions

    finally:
        # Clean test artifacts from shared DB
        session.query(AuditLog).filter(AuditLog.entity_id == company_id).delete(synchronize_session=False)
        if invited_user_id:
            session.query(AccountSetupToken).filter(AccountSetupToken.user_id == invited_user_id).delete(
                synchronize_session=False
            )
            session.query(AuditLog).filter(AuditLog.user_id == invited_user_id).delete(
                synchronize_session=False
            )
            session.query(User).filter(User.id == invited_user_id).delete(synchronize_session=False)
        if new_sa_id:
            session.query(AuditLog).filter(AuditLog.entity_id == new_sa_id).delete(
                synchronize_session=False
            )
            session.query(AuditLog).filter(AuditLog.user_id == new_sa_id).delete(
                synchronize_session=False
            )
            session.query(User).filter(User.id == new_sa_id).delete(synchronize_session=False)
        if company_id:
            session.query(Company).filter(Company.id == company_id).delete(synchronize_session=False)
        session.query(User).filter(User.email == tenant_admin_email).delete(synchronize_session=False)
        session.commit()
        session.close()
