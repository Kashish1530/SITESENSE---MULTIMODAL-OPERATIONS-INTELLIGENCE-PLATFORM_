"""Tests verifying SMTP credential emails are sent on user creation across Admin, Manager, and Super Admin dashboards."""

import uuid

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models.users_sites import Company, User
from app.services.email_service import EmailDeliveryResult
from app.services.platform_service import (
    SEED_SUPER_ADMIN_EMAIL,
    SEED_SUPER_ADMIN_PASSWORD,
    PlatformService,
)


def _make_fake_send_email(captured: list):
    def fake_send_email(
        to_email: str,
        subject: str,
        body: str,
        html_body=None,
        *,
        from_email=None,
        from_name=None,
    ) -> EmailDeliveryResult:
        captured.append(
            {
                "to_email": to_email,
                "subject": subject,
                "body": body,
                "html_body": html_body,
            }
        )
        return EmailDeliveryResult(
            success=True,
            message="Email sent via SMTP",
            recipient=to_email,
            smtp_enabled=True,
        )

    return fake_send_email


def test_admin_manager_and_super_admin_user_creation_sends_smtp(
    client: TestClient, monkeypatch
):
    PlatformService.ensure_schema_and_seed(engine)
    captured: list[dict] = []
    monkeypatch.setattr(
        "app.services.email_service.send_email", _make_fake_send_email(captured)
    )

    unique = uuid.uuid4().hex[:8]
    company_id = uuid.uuid4()
    admin_id = uuid.uuid4()
    admin_email = f"smtp.admin.{unique}@sitesense.io"
    manager_email = f"smtp.manager.{unique}@sitesense.io"
    reviewer_email = f"smtp.reviewer.{unique}@sitesense.io"
    inspector_email = f"smtp.inspector.{unique}@sitesense.io"
    super_admin_email = f"smtp.superadmin.{unique}@sitesense.io"
    created_user_ids: list[uuid.UUID] = [admin_id]

    session = SessionLocal()
    try:
        company = Company(
            id=company_id,
            name=f"SMTP Test Co {unique}",
            code=f"SM{unique.upper()[:6]}",
            contact_person="Admin Tester",
            contact_email=admin_email,
            is_active=True,
        )
        session.add(company)
        session.flush()

        admin_user = User(
            id=admin_id,
            first_name="Admin",
            last_name="Tester",
            name="Admin Tester",
            email=admin_email,
            password_hash=hash_password("AdminPass@2026"),
            role="admin",
            company_id=company_id,
            company_name=company.name,
            is_active=True,
        )
        session.add(admin_user)
        session.commit()

        # 1. Admin creates Manager via POST /api/v1/admin/users
        admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": admin_email, "password": "AdminPass@2026"},
        )
        assert admin_login.status_code == 200, admin_login.text
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        mgr_res = client.post(
            "/api/v1/admin/users",
            headers=admin_headers,
            json={
                "first_name": "Maya",
                "last_name": "Manager",
                "email": manager_email,
                "password": "ManagerPass@2026",
                "role": "manager",
            },
        )
        assert mgr_res.status_code == 201, mgr_res.text
        mgr_payload = mgr_res.json()
        created_user_ids.append(uuid.UUID(mgr_payload["id"]))
        assert mgr_payload["email_delivery_status"] == "sent"
        assert mgr_payload["email_delivery_recipient"] == manager_email
        assert len(captured) == 1
        assert captured[0]["to_email"] == manager_email
        assert "ManagerPass@2026" in captured[0]["body"]

        # 2. Manager creates Reviewer and Field Inspector via POST /api/v1/admin/team
        mgr_login = client.post(
            "/api/v1/auth/login",
            json={"email": manager_email, "password": "ManagerPass@2026"},
        )
        assert mgr_login.status_code == 200, mgr_login.text
        mgr_headers = {"Authorization": f"Bearer {mgr_login.json()['access_token']}"}

        rev_res = client.post(
            "/api/v1/admin/team",
            headers=mgr_headers,
            json={
                "first_name": "Ravi",
                "last_name": "Reviewer",
                "email": reviewer_email,
                "password": "ReviewerPass@2026",
                "role": "reviewer",
            },
        )
        assert rev_res.status_code == 201, rev_res.text
        rev_payload = rev_res.json()
        created_user_ids.append(uuid.UUID(rev_payload["id"]))
        assert rev_payload["email_delivery_status"] == "sent"
        assert rev_payload["email_delivery_recipient"] == reviewer_email
        assert len(captured) == 2
        assert captured[1]["to_email"] == reviewer_email
        assert "ReviewerPass@2026" in captured[1]["body"]

        insp_res = client.post(
            "/api/v1/admin/team",
            headers=mgr_headers,
            json={
                "first_name": "Isha",
                "last_name": "Inspector",
                "email": inspector_email,
                "password": "InspectorPass@2026",
                "role": "field",
            },
        )
        assert insp_res.status_code == 201, insp_res.text
        insp_payload = insp_res.json()
        created_user_ids.append(uuid.UUID(insp_payload["id"]))
        assert insp_payload["email_delivery_status"] == "sent"
        assert insp_payload["email_delivery_recipient"] == inspector_email
        assert len(captured) == 3
        assert captured[2]["to_email"] == inspector_email
        assert "InspectorPass@2026" in captured[2]["body"]

        # 3. Super Admin creates another Super Admin via POST /api/v1/platform/super-admins
        sa_login = client.post(
            "/api/v1/platform/auth/login",
            json={"email": SEED_SUPER_ADMIN_EMAIL, "password": SEED_SUPER_ADMIN_PASSWORD},
        )
        assert sa_login.status_code == 200, sa_login.text
        sa_headers = {"Authorization": f"Bearer {sa_login.json()['token']}"}

        sa_res = client.post(
            "/api/v1/platform/super-admins",
            headers=sa_headers,
            json={
                "name": "Sonia Super",
                "firstName": "Sonia",
                "lastName": "Super",
                "email": super_admin_email,
                "password": "SuperPass@2026",
            },
        )
        assert sa_res.status_code == 201, sa_res.text
        sa_payload = sa_res.json()
        created_user_ids.append(uuid.UUID(sa_payload["id"]))
        assert len(captured) == 4
        assert captured[3]["to_email"] == super_admin_email
        assert "SuperPass@2026" in captured[3]["body"]
    finally:
        session.rollback()
        if created_user_ids:
            session.query(User).filter(User.id.in_(created_user_ids)).delete(
                synchronize_session=False
            )
        session.query(Company).filter(Company.id == company_id).delete(
            synchronize_session=False
        )
        session.commit()
        session.close()


def test_send_email_surfaces_gmail_quota_details_on_smtp_data_error(monkeypatch):
    import smtplib
    from types import SimpleNamespace
    from app.services import email_service

    class _QuotaSMTP:
        def __init__(self, host, port, timeout=10):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            pass

        def send_message(self, message):
            raise smtplib.SMTPDataError(
                550, b"5.4.5 Daily user sending limit exceeded. - gsmtp"
            )

    monkeypatch.setattr(
        email_service,
        "get_settings",
        lambda: SimpleNamespace(
            SMTP_ENABLED=True,
            SMTP_HOST="smtp.gmail.com",
            SMTP_PORT=587,
            SMTP_STARTTLS=True,
            SMTP_USERNAME="sender@gmail.com",
            SMTP_PASSWORD="app-password",
            SMTP_FROM_EMAIL="sender@gmail.com",
            SMTP_FROM_NAME="SiteSense",
            SMTP_TIMEOUT=10,
        ),
    )
    monkeypatch.setattr(smtplib, "SMTP", _QuotaSMTP)

    result = email_service.send_email(
        to_email="user@example.com",
        subject="Credentials",
        body="Password info",
    )
    assert result.success is False
    assert result.error == "SMTPDataError: Gmail daily sending limit exceeded (550 5.4.5)"
