"""SMTP delivery service tests (merged schema).

Trimmed after the harsh rework: company-admin invitation issuance and
acceptance were dropped entirely (``account_setup_tokens`` removed,
``invitation_service`` and the invitations router are disabled/commented
out in the merged tree, and ``PlatformService.list_invitations`` returns
``[]``). What remains live is the provider-agnostic SMTP delivery service
in ``app.services.email_service``, which is what these tests cover.
"""

import pytest

from app.config.settings import get_settings
from app.services import email_service
from app.services.email_service import send_email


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
    assert result.error == "SMTPAuthenticationError (535): auth failed"
