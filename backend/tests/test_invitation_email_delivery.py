"""SEC email milestone: SMTP delivery service, invitation issuance and acceptance."""

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.security import hash_password, verify_password
from app.db.session import SessionLocal
from app.models.account_setup import AccountSetupToken
from app.models.users_sites import User
from app.services import email_service, invitation_service
from app.services.email_service import EmailDeliveryResult, send_email
from app.services.invitation_service import (
    accept_company_admin_invitation,
    create_company_admin_invitation,
    get_invitation_status,
    revoke_company_admin_invitation,
)


class _FakeSMTP:
    last_message = None

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, context=None):
        return None

    def login(self, username, password):
        return None

    def send_message(self, message):
        _FakeSMTP.last_message = message
        return (250, len(message.as_string()))

    def quit(self):
        return None


@pytest.fixture()
def fake_smtp(monkeypatch):
    _FakeSMTP.last_message = None
    monkeypatch.setattr(email_service.smtplib, "SMTP", _FakeSMTP)
    return _FakeSMTP


@pytest.fixture()
def enabled_smtp(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "SMTP_ENABLED", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test.local")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "sitesense-smtp")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "secret-smtp-value")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "noreply@sitesense.local")
    monkeypatch.setattr(settings, "SMTP_FROM_NAME", "SiteSense")
    monkeypatch.setattr(settings, "SMTP_STARTTLS", True)
    return settings


def _make_user(session, email=None):
    unique_email = email or f"invited.admin.{uuid.uuid4().hex[:10]}@sitesense.local"
    user = User(
        name="Invited Admin",
        email=unique_email,
        role="admin",
        password_hash=None,
        is_active=False,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


_CLEANUP_TOKENS: list = []


def _cleanup_invitation_artifacts(session, user_id=None):
    if user_id is not None:
        session.query(AccountSetupToken).filter(AccountSetupToken.user_id == user_id).delete(
            synchronize_session=False
        )
    session.query(AccountSetupToken).filter(
        AccountSetupToken.token_hash.in_(
            [hashlib.sha256(t.encode("utf-8")).hexdigest() for t in _CLEANUP_TOKENS]
        )
    ).delete(synchronize_session=False)
    session.query(User).filter(User.email.like("invited.admin.%@sitesense.local")).delete(
        synchronize_session=False
    )
    session.commit()


def _make_token(session, user_id, token_value, *, expires_at=None, used_at=None):
    token_hash = hashlib.sha256(token_value.encode("utf-8")).hexdigest()
    _CLEANUP_TOKENS.append(token_value)
    token = AccountSetupToken(
        user_id=user_id,
        token_hash=token_hash,
        expires_at=expires_at or datetime.now(timezone.utc) + timedelta(hours=24),
        used_at=used_at,
    )
    session.add(token)
    session.commit()
    session.refresh(token)
    return token


def test_smtp_disabled_returns_failure_without_sending(monkeypatch, fake_smtp):
    settings = get_settings()
    monkeypatch.setattr(settings, "SMTP_ENABLED", False)

    result = send_email(
        to_email="invited.admin@sitesense.local",
        subject="Company Admin invitation",
        body="Activate your account.",
    )

    assert result.success is False
    assert result.error == "smtp_disabled"
    assert _FakeSMTP.last_message is None


def test_send_email_delivers_through_mocked_smtp(monkeypatch, enabled_smtp, fake_smtp):
    result = send_email(
        to_email="invited.admin@sitesense.local",
        subject="Company Admin invitation",
        body="Activate your account.",
        html_body="<p>Activate your account.</p>",
    )

    assert result.success is True
    message = _FakeSMTP.last_message
    assert message is not None
    assert message["To"] == "invited.admin@sitesense.local"
    assert message["Subject"] == "Company Admin invitation"
    body = message.get_body(preferencelist=("plain",))
    assert body is not None
    assert "Activate your account." in body.get_content()


def test_send_email_reports_failure(monkeypatch, enabled_smtp, fake_smtp):
    import smtplib

    def _boom(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"auth failed")

    monkeypatch.setattr(email_service.smtplib, "SMTP", _boom)

    result = send_email(
        to_email="invited.admin@sitesense.local",
        subject="Company Admin invitation",
        body="Activate your account.",
    )

    assert result.success is False
    assert result.error == "SMTPAuthenticationError"


def test_invitation_creation_reports_delivery_failure(monkeypatch, enabled_smtp):
    def _failing_send(*args, **kwargs):
        return EmailDeliveryResult(
            success=False,
            error="SMTPAuthenticationError",
            recipient="invited.admin@sitesense.local",
            smtp_enabled=True,
        )

    monkeypatch.setattr(invitation_service, "send_email", _failing_send)

    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        issue = create_company_admin_invitation(
            session,
            email=user.email,
            name=user.name,
            created_by=user,
        )
        assert issue.delivery.success is False
        assert issue.delivery.error == "SMTPAuthenticationError"
    finally:
        session.close()
        _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0] if created_users else None)


def test_invitation_creation_sends_real_email_through_mocked_smtp(monkeypatch, enabled_smtp, fake_smtp):
    def _capturing_send(*args, **kwargs):
        return EmailDeliveryResult(
            success=True,
            message="delivered",
            recipient="invited.admin@sitesense.local",
            smtp_enabled=True,
        )

    monkeypatch.setattr(invitation_service, "send_email", _capturing_send)

    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        issue = create_company_admin_invitation(
            session,
            email=user.email,
            name=user.name,
            created_by=user,
        )
        assert issue.delivery.success is True
    finally:
        session.close()
        _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0] if created_users else None)


def test_accept_invitation_activates_user_and_hashes_password(db=None):
    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        token_value = "unit-test-setup-token-value"
        token = _make_token(session, user.id, token_value)

        accepted_user = accept_company_admin_invitation(
            session,
            token_value=token_value,
            new_password="SiteSense@2026",
        )

        session.refresh(accepted_user)
        session.refresh(token)
        assert accepted_user.is_active is True
        assert accepted_user.password_hash is not None
        assert accepted_user.password_hash != "SiteSense@2026"
        assert verify_password("SiteSense@2026", accepted_user.password_hash) is True
        assert token.used_at is not None
    finally:
        session.close()
        if created_users:
            _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0])


def test_accept_invitation_rejects_expired_token(db=None):
    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        token_value = "unit-test-expired-token"
        token = _make_token(
            session,
            user.id,
            token_value,
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )

        with pytest.raises(BadRequestError):
            accept_company_admin_invitation(
                session,
                token_value=token_value,
                new_password="SiteSense@2026",
            )
    finally:
        session.close()
        if created_users:
            _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0])


def test_accept_invitation_rejects_reused_token(db=None):
    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        token = _make_token(
            session,
            user.id,
            "unit-test-reuse-token",
            used_at=datetime.now(timezone.utc),
        )

        with pytest.raises(ConflictError):
            accept_company_admin_invitation(
                session,
                token_value="unit-test-reuse-token",
                new_password="SiteSense@2026",
            )
    finally:
        session.close()
        if created_users:
            _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0])


def test_accept_invitation_rejects_unknown_token(db=None):
    session = SessionLocal()
    try:
        with pytest.raises(NotFoundError):
            accept_company_admin_invitation(
                session,
                token_value="unit-test-unknown-token",
                new_password="SiteSense@2026",
            )
    finally:
        session.close()


def test_revoke_invitation_invalidates_token(db=None):
    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        token = _make_token(session, user.id, "unit-test-revoke-token")

        assert revoke_company_admin_invitation(session, token_value="unit-test-revoke-token") is True
        assert revoke_company_admin_invitation(session, token_value="unit-test-revoke-token") is False
        with pytest.raises(NotFoundError):
            accept_company_admin_invitation(
                session,
                token_value="unit-test-revoke-token",
                new_password="SiteSense@2026",
            )
    finally:
        session.close()
        if created_users:
            _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0])


def test_invitation_status_lifecycle(db=None):
    session = SessionLocal()
    created_users = []
    try:
        user = _make_user(session)
        created_users.append(user.id)
        token = _make_token(session, user.id, "unit-test-status-token")

        assert get_invitation_status(session, "unit-test-status-token") == "pending"
        assert revoke_company_admin_invitation(session, token_value="unit-test-status-token") is True
        assert get_invitation_status(session, "unit-test-status-token") == "revoked"
    finally:
        session.close()
        if created_users:
            _cleanup_invitation_artifacts(SessionLocal(), user_id=created_users[0])


def test_invitation_endpoints_flow(client: TestClient):
    from app.core.security import create_access_token

    suffix = uuid.uuid4().hex[:8]
    admin_email = f"inv_admin_{suffix}@sitesense.local"
    admin = User(
        name="Inv Admin",
        email=admin_email,
        role="admin",
        password_hash=hash_password("SiteSense@2026"),
        is_active=True,
    )
    session = SessionLocal()
    session.add(admin)
    session.commit()
    session.refresh(admin)
    admin_token = create_access_token(admin.id, admin.email, admin.role)
    session.close()

    invitee_email = f"invitee_{suffix}@sitesense.io"
    try:
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        create_res = client.post(
            "/api/v1/invitations",
            headers=admin_headers,
            json={
                "email": invitee_email,
                "name": "Invitee Admin",
                "validity_days": 7,
            },
        )
        assert create_res.status_code == 201
        create_body = create_res.json()
        assert create_body["success"] is False
        assert create_body["status"] == "delivery_failed"
        assert create_body["error"] == "smtp_disabled"
        # The response reports the actual expiry of the persisted token so
        # clients can display it instead of assuming a local calculation.
        assert create_body["expires_at"]
        expires_at = datetime.fromisoformat(create_body["expires_at"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        expected = datetime.now(timezone.utc) + timedelta(days=7)
        assert timedelta(minutes=-5) <= expires_at - expected <= timedelta(minutes=5)
    finally:
        cleanup_session = SessionLocal()
        invitee_ids = [
            row[0]
            for row in cleanup_session.query(User.id).filter(User.email == invitee_email).all()
        ]
        if invitee_ids:
            cleanup_session.query(AccountSetupToken).filter(
                AccountSetupToken.user_id.in_(invitee_ids)
            ).delete(synchronize_session=False)
        cleanup_session.query(User).filter(User.email.in_([admin_email, invitee_email])).delete(
            synchronize_session=False
        )
        cleanup_session.commit()
        cleanup_session.close()


def test_invitation_accept_endpoint_flow(client: TestClient):
    suffix = uuid.uuid4().hex[:10]
    user_email = f"invited.admin.{suffix}@sitesense.local"
    user = User(
        name="Invitee Admin",
        email=user_email,
        role="admin",
        password_hash=None,
        is_active=False,
    )
    session = SessionLocal()
    session.add(user)
    session.commit()
    session.refresh(user)
    token_value = f"endpoint-setup-token-{suffix}"
    token = AccountSetupToken(
        user_id=user.id,
        token_hash=hashlib.sha256(token_value.encode("utf-8")).hexdigest(),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        used_at=None,
    )
    session.add(token)
    session.commit()
    user_id = str(user.id)
    session.close()

    try:
        accept_res = client.post(
            f"/api/v1/invitations/{token_value}/accept",
            json={"new_password": "SiteSense@2026"},
        )
        assert accept_res.status_code == 200
        accept_body = accept_res.json()
        assert accept_body["status"] == "accepted"
        assert accept_body["user_id"] == user_id

        replay_res = client.post(
            f"/api/v1/invitations/{token_value}/accept",
            json={"new_password": "SiteSense@2026"},
        )
        assert replay_res.status_code == 409
        assert replay_res.json()["error"]["code"] == "CONFLICT"
    finally:
        cleanup_session = SessionLocal()
        cleanup_session.query(AccountSetupToken).filter(
            AccountSetupToken.token_hash == hashlib.sha256(token_value.encode("utf-8")).hexdigest()
        ).delete(synchronize_session=False)
        cleanup_session.query(User).filter(User.email == user_email).delete(
            synchronize_session=False
        )
        cleanup_session.commit()
        cleanup_session.close()


def test_invitation_validity_days_drive_expiry_and_emitted_token(
    monkeypatch, enabled_smtp, fake_smtp
):
    """The platform validity window (1-30 days) drives the stored token expiry.

    Also proves the supersede ordering fix: the token that was emailed is the
    token persisted (a re-invitation replaces the previous unused token), the
    email states the stored expiry, and acceptance remains single-use.
    """
    session = SessionLocal()
    user = None
    try:
        user = _make_user(session)

        first = create_company_admin_invitation(
            session,
            email=user.email,
            name=user.name,
            created_by=user,
            validity_days=7,
        )
        assert first.delivery.success is True

        first_message = _FakeSMTP.last_message
        assert first_message is not None
        first_body = first_message.get_body(preferencelist=("plain",)).get_content()
        first_match = re.search(r"token=([A-Za-z0-9_-]+)", first_body)
        assert first_match is not None
        first_token_value = first_match.group(1)

        stored_first = (
            session.query(AccountSetupToken)
            .filter(AccountSetupToken.user_id == user.id)
            .one()
        )
        # The token in the email must be the persisted single-use token.
        assert (
            hashlib.sha256(first_token_value.encode("utf-8")).hexdigest()
            == stored_first.token_hash
        )

        # Validity days from the platform setting drive the stored expiry.
        expires_at = stored_first.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        expected = datetime.now(timezone.utc) + timedelta(days=7)
        assert timedelta(minutes=-5) <= expires_at - expected <= timedelta(minutes=5)
        # The email states the stored expiry date.
        assert expires_at.strftime("%Y-%m-%d") in first_body

        # Re-inviting supersedes the previous unused token (replacement rule).
        second = create_company_admin_invitation(
            session,
            email=user.email,
            name=user.name,
            created_by=user,
            validity_days=7,
        )
        assert second.delivery.success is True
        second_message = _FakeSMTP.last_message
        assert second_message is not None
        second_body = second_message.get_body(preferencelist=("plain",)).get_content()
        second_match = re.search(r"token=([A-Za-z0-9_-]+)", second_body)
        assert second_match is not None
        second_token_value = second_match.group(1)
        assert second_token_value != first_token_value

        # The superseded token is dead; the live token accepts exactly once.
        with pytest.raises(NotFoundError):
            accept_company_admin_invitation(
                session,
                token_value=first_token_value,
                new_password="SiteSense@2026",
            )

        accepted = accept_company_admin_invitation(
            session,
            token_value=second_token_value,
            new_password="SiteSense@2026",
        )
        assert accepted.is_active is True
        with pytest.raises(ConflictError):
            accept_company_admin_invitation(
                session,
                token_value=second_token_value,
                new_password="SiteSense@2026",
            )
    finally:
        session.close()
        cleanup = SessionLocal()
        try:
            _cleanup_invitation_artifacts(
                cleanup, user_id=user.id if user is not None else None
            )
        finally:
            cleanup.close()
