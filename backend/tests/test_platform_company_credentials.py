"""Tests for provisioning Company Admin credentials and sending SMTP email on company creation."""

import re
import uuid

from fastapi.testclient import TestClient

from app.db.session import SessionLocal, engine
from app.models.system import AuditLog
from app.models.users_sites import Company, User
from app.services.email_service import EmailDeliveryResult
from app.services.platform_service import (
    SEED_SUPER_ADMIN_EMAIL,
    SEED_SUPER_ADMIN_PASSWORD,
    PlatformService,
)


def _platform_login(client: TestClient) -> str:
    res = client.post(
        "/api/v1/platform/auth/login",
        json={"email": SEED_SUPER_ADMIN_EMAIL, "password": SEED_SUPER_ADMIN_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return res.json()["token"]


def test_create_company_provisions_admin_and_emails_credentials(
    client: TestClient, monkeypatch
):
    PlatformService.ensure_schema_and_seed(engine)
    captured_emails = []

    def fake_send_email(
        to_email: str,
        subject: str,
        body: str,
        html_body=None,
        *,
        from_email=None,
        from_name=None,
    ) -> EmailDeliveryResult:
        captured_emails.append(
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

    monkeypatch.setattr("app.services.platform_service.send_email", fake_send_email)

    unique = uuid.uuid4().hex[:8]
    company_name = f"Cred Mail Co {unique}"
    company_code = f"CM{unique.upper()[:6]}"
    contact_email = f"owner.{unique}@credmail.example"

    session = SessionLocal()
    company_id = None
    admin_user_id = None

    try:
        token = _platform_login(client)
        headers = {"Authorization": f"Bearer {token}"}

        res = client.post(
            "/api/v1/platform/companies",
            headers=headers,
            json={
                "name": company_name,
                "code": company_code,
                "contactPerson": "Priya Verma",
                "contactEmail": contact_email,
                "country": "India",
                "state": "Maharashtra",
                "city": "Pune",
                "pincode": "411001",
            },
        )
        assert res.status_code == 201, res.text
        payload = res.json()
        company_id = uuid.UUID(payload["id"])
        assert payload["userId"] is not None
        admin_user_id = uuid.UUID(payload["userId"])
        assert payload["emailDeliveryStatus"] == "sent"
        assert payload["emailDeliveryRecipient"] == contact_email

        assert len(captured_emails) == 1
        sent = captured_emails[0]
        assert sent["to_email"] == contact_email
        assert company_name in sent["subject"]

        user_id_match = re.search(r"User ID \(Email\):\s*(\S+)", sent["body"])
        password_match = re.search(r"Password:\s*(\S+)", sent["body"])
        assert user_id_match is not None, sent["body"]
        assert password_match is not None, sent["body"]
        emailed_user_id = user_id_match.group(1)
        emailed_password = password_match.group(1)
        assert emailed_user_id == contact_email
        assert f"Account UUID: {admin_user_id}" in sent["body"]

        # Verify created admin can log in using emailed User ID and Password
        login_by_email = client.post(
            "/api/v1/auth/login",
            json={"email": emailed_user_id, "password": emailed_password},
        )
        assert login_by_email.status_code == 200, login_by_email.text
    finally:
        if company_id:
            session.query(AuditLog).filter(AuditLog.entity_id == company_id).delete(
                synchronize_session=False
            )
            session.query(Company).filter(Company.id == company_id).delete(
                synchronize_session=False
            )
        if admin_user_id:
            session.query(AuditLog).filter(AuditLog.user_id == admin_user_id).delete(
                synchronize_session=False
            )
            session.query(User).filter(User.id == admin_user_id).delete(
                synchronize_session=False
            )
        session.commit()
        session.close()


def test_create_company_succeeds_even_when_smtp_fails(client: TestClient, monkeypatch):
    PlatformService.ensure_schema_and_seed(engine)

    def failing_send_email(*args, **kwargs) -> EmailDeliveryResult:
        recipient = kwargs.get("to_email") or (args[0] if args else "")
        return EmailDeliveryResult(
            success=False,
            error="SMTP connection refused",
            recipient=recipient,
            smtp_enabled=True,
        )

    monkeypatch.setattr("app.services.platform_service.send_email", failing_send_email)

    unique = uuid.uuid4().hex[:8]
    contact_email = f"smtpfail.{unique}@credmail.example"

    session = SessionLocal()
    company_id = None
    admin_user_id = None

    try:
        token = _platform_login(client)
        res = client.post(
            "/api/v1/platform/companies",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": f"SMTP Fail Co {unique}",
                "code": f"SF{unique.upper()[:6]}",
                "contactPerson": "Neha Rao",
                "contactEmail": contact_email,
            },
        )
        assert res.status_code == 201, res.text
        payload = res.json()
        company_id = uuid.UUID(payload["id"])
        admin_user_id = uuid.UUID(payload["userId"])
        assert payload["emailDeliveryStatus"] == "failed"
        assert payload["emailDeliveryError"] == "SMTP connection refused"
    finally:
        if company_id:
            session.query(AuditLog).filter(AuditLog.entity_id == company_id).delete(
                synchronize_session=False
            )
            session.query(Company).filter(Company.id == company_id).delete(
                synchronize_session=False
            )
        if admin_user_id:
            session.query(User).filter(User.id == admin_user_id).delete(
                synchronize_session=False
            )
        session.commit()
        session.close()
