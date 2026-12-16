"""SMTP delivery service for SiteSense invitation and account emails.

The service is intentionally provider-agnostic and built on the Python
standard library ``smtplib`` SMTP transport. All delivery settings (host, port,
credentials, sender identity, STARTTLS and connection timeout) come from the
server-side environment configuration through ``app.config.settings.Settings``.

Security rules enforced by this module:
* Delivery is disabled unless ``SMTP_ENABLED`` is truthy.
* Credentials and other secrets are never logged, embedded in results, or
  returned to API callers.
* Connection, authentication and data-transfer failures are captured and
  surfaced through a non-raising delivery result so callers can record accurate
  delivery status without faking success.
"""

from dataclasses import dataclass
from email.message import EmailMessage
import html
from typing import Optional

import ssl
import smtplib

from app.config.settings import get_settings
from app.core.logging import get_logger

logger = get_logger("app.services.email")

DEFAULT_SMTP_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class EmailDeliveryResult:
    """Outcome of a single SMTP delivery attempt."""

    success: bool
    message: Optional[str] = None
    error: Optional[str] = None
    recipient: Optional[str] = None
    smtp_enabled: bool = False


def is_smtp_enabled() -> bool:
    """Return whether outbound SMTP delivery is enabled for this deployment."""
    return bool(get_settings().SMTP_ENABLED)


def _build_message(
    from_email: str,
    from_name: str,
    to_email: str,
    subject: str,
    body: str,
    html_body: Optional[str] = None,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = f"{from_name} <{from_email}>"
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    return message


def send_email(
    to_email: str,
    subject: str,
    body: str,
    html_body: Optional[str] = None,
    *,
    from_email: Optional[str] = None,
    from_name: Optional[str] = None,
) -> EmailDeliveryResult:
    """Send an email through the configured SMTP server.

    Returns a structured delivery result. Never raises for SMTP failures so
    callers can persist/log the real delivery status.
    """
    settings = get_settings()
    recipient = (to_email or "").strip().lower()
    enabled = bool(settings.SMTP_ENABLED)

    if not recipient:
        return EmailDeliveryResult(
            success=False,
            error="missing_recipient",
            recipient=None,
            smtp_enabled=enabled,
        )

    if not enabled:
        # Fail closed: an undeployed/disabled SMTP configuration must never be
        # reported as a successful delivery.
        return EmailDeliveryResult(
            success=False,
            error="smtp_disabled",
            recipient=recipient,
            smtp_enabled=False,
        )

    sender = from_email or settings.SMTP_FROM_EMAIL
    sender_name = from_name or settings.SMTP_FROM_NAME
    if not sender:
        return EmailDeliveryResult(
            success=False,
            error="missing_sender",
            recipient=recipient,
            smtp_enabled=True,
        )

    if not (settings.SMTP_HOST or "").strip():
        # Fail closed: an enabled deployment without an SMTP host must never
        # attempt delivery or report success.
        return EmailDeliveryResult(
            success=False,
            error="missing_host",
            recipient=recipient,
            smtp_enabled=True,
        )

    message = _build_message(
        from_email=sender,
        from_name=sender_name or "SiteSense",
        to_email=recipient,
        subject=subject,
        body=body,
        html_body=html_body,
    )

    try:
        timeout = int(getattr(settings, "SMTP_TIMEOUT", None) or DEFAULT_SMTP_TIMEOUT_SECONDS)
        with smtplib.SMTP(
            host=settings.SMTP_HOST,
            port=int(settings.SMTP_PORT or 587),
            timeout=timeout,
        ) as smtp:
            if settings.SMTP_STARTTLS:
                smtp.starttls(context=ssl.create_default_context())
            if settings.SMTP_USERNAME:
                smtp.login(
                    settings.SMTP_USERNAME,
                    settings.SMTP_PASSWORD or "",
                )
            smtp.send_message(message)

        logger.info(f"SMTP delivery succeeded to recipient '{recipient}'.")
        return EmailDeliveryResult(
            success=True,
            message=f"delivered to {recipient}",
            recipient=recipient,
            smtp_enabled=True,
        )

    except smtplib.SMTPResponseException as exc:
        error_name = type(exc).__name__
        smtp_code = getattr(exc, "smtp_code", None)
        raw_err = getattr(exc, "smtp_error", b"")
        err_text = (
            raw_err.decode("utf-8", errors="replace")
            if isinstance(raw_err, (bytes, bytearray))
            else str(raw_err or "")
        )
        first_line = " ".join(err_text.split())
        if smtp_code == 550 and "daily user sending limit exceeded" in first_line.lower():
            readable_err = f"{error_name}: Gmail daily sending limit exceeded (550 5.4.5)"
        elif smtp_code and first_line:
            readable_err = f"{error_name} ({smtp_code}): {first_line[:160]}"
        elif smtp_code:
            readable_err = f"{error_name} ({smtp_code})"
        else:
            readable_err = error_name
        logger.warning(f"SMTP delivery failed for recipient '{recipient}': {readable_err}")
        return EmailDeliveryResult(
            success=False,
            error=readable_err,
            recipient=recipient,
            smtp_enabled=True,
        )

    except Exception as exc:  # noqa: BLE001 - delivery failures must not crash callers
        error_name = type(exc).__name__
        logger.warning(f"SMTP delivery failed for recipient '{recipient}': {error_name}")
        return EmailDeliveryResult(
            success=False,
            error=error_name,
            recipient=recipient,
            smtp_enabled=True,
        )


def send_user_credentials_email(
    *,
    to_email: str,
    user_name: str,
    role: str,
    raw_password: str,
    user_id: str,
    company_name: Optional[str] = None,
    employee_id: Optional[str] = None,
    created_by_name: Optional[str] = None,
    login_url: Optional[str] = None,
) -> EmailDeliveryResult:
    """Send login credentials via SMTP to a newly created user account."""
    settings = get_settings()
    recipient = (to_email or "").strip().lower()
    app_name = settings.PROJECT_NAME or "SiteSense"
    portal_url = (login_url or settings.FRONTEND_BASE_URL or "http://localhost:5173").rstrip("/")
    greeting_name = (user_name or recipient or "Team Member").strip()

    role_labels = {
        "super_admin": "Super Admin",
        "admin": "Company Admin",
        "manager": "Manager",
        "reviewer": "Reviewer",
        "field": "Field Inspector",
    }
    role_label = role_labels.get((role or "").strip().lower(), (role or "User").title())
    subject = f"[{app_name}] Your {role_label} Account Credentials"

    company_line = f"Company: {company_name}\n" if company_name else ""
    company_row = (
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Company</td>"
        f"<td style='padding:6px 12px;color:#0f172a;'>{html.escape(company_name)}</td></tr>"
        if company_name
        else ""
    )
    emp_line = f"Employee ID: {employee_id}\n" if employee_id else ""
    emp_row = (
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Employee ID</td>"
        f"<td style='padding:6px 12px;font-family:monospace;color:#0f172a;'>{html.escape(employee_id)}</td></tr>"
        if employee_id
        else ""
    )
    by_line = f"Created By: {created_by_name}\n" if created_by_name else ""

    text_body = (
        f"Hello {greeting_name},\n\n"
        f"Your {role_label} account has been created on {app_name}.\n\n"
        f"{company_line}"
        f"Role: {role_label}\n"
        f"User ID (Email): {recipient}\n"
        f"{emp_line}"
        f"Initial Password: {raw_password}\n"
        f"Account UUID: {user_id}\n"
        f"{by_line}"
        f"Sign In URL: {portal_url}\n\n"
        "On your first sign-in, you will be prompted to reset your password and complete your profile details.\n"
    )

    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#0f172a;'>"
        f"<h2 style='margin-bottom:8px;'>Welcome to {html.escape(app_name)}</h2>"
        f"<p>Hello {html.escape(greeting_name)},</p>"
        f"<p>Your <strong>{html.escape(role_label)}</strong> account has been created. "
        "Use the credentials below to sign in:</p>"
        "<table style='border-collapse:collapse;width:100%;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;'>"
        f"{company_row}"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Role</td>"
        f"<td style='padding:6px 12px;color:#0f172a;'>{html.escape(role_label)}</td></tr>"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>User ID (Email)</td>"
        f"<td style='padding:6px 12px;color:#0f172a;'>{html.escape(recipient)}</td></tr>"
        f"{emp_row}"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Initial Password</td>"
        f"<td style='padding:6px 12px;font-family:monospace;color:#0f172a;'>{html.escape(raw_password)}</td></tr>"
        f"<tr><td style='padding:6px 12px;font-weight:600;color:#334155;'>Account UUID</td>"
        f"<td style='padding:6px 12px;font-family:monospace;font-size:12px;color:#475569;'>{html.escape(str(user_id))}</td></tr>"
        "</table>"
        f"<p style='margin-top:16px;'><a href='{html.escape(portal_url)}' "
        "style='display:inline-block;background:#4f46e5;color:#ffffff;padding:10px 18px;"
        "border-radius:8px;text-decoration:none;font-weight:600;'>Sign In to SiteSense</a></p>"
        "<p style='font-size:13px;color:#475569;'>On your first sign-in, you will be prompted to reset your password and complete your profile details.</p>"
        "</div>"
    )

    return send_email(
        to_email=recipient,
        subject=subject,
        body=text_body,
        html_body=html_body,
        from_email=settings.SMTP_FROM_EMAIL,
        from_name=settings.SMTP_FROM_NAME,
    )


def send_password_reset_email(
    *,
    to_email: str,
    user_name: str,
    reset_url: str,
    expires_at_iso: str,
    portal_label: str = "SiteSense Workspace",
) -> EmailDeliveryResult:
    """Send a single-use password reset link via SMTP."""
    settings = get_settings()
    recipient = (to_email or "").strip().lower()
    app_name = settings.PROJECT_NAME or "SiteSense"
    greeting_name = (user_name or recipient or "User").strip()
    subject = f"[{app_name}] Reset your {portal_label} password"

    text_body = (
        f"Hello {greeting_name},\n\n"
        f"We received a request to reset your {portal_label} password on {app_name}.\n\n"
        "Open the link below to set a new password (this link expires in 60 minutes "
        "and can only be used once):\n"
        f"{reset_url}\n\n"
        f"Expires at: {expires_at_iso}\n\n"
        "If you did not request a password reset, you can safely ignore this email.\n"
    )

    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#0f172a;'>"
        f"<h2 style='margin-bottom:8px;'>Reset Your {html.escape(portal_label)} Password</h2>"
        f"<p>Hello {html.escape(greeting_name)},</p>"
        f"<p>We received a request to reset your password for <strong>{html.escape(app_name)}</strong>.</p>"
        "<p style='margin-top:16px;'><a href='"
        f"{html.escape(reset_url)}' "
        "style='display:inline-block;background:#2563eb;color:#ffffff;padding:10px 18px;"
        "border-radius:8px;text-decoration:none;font-weight:600;'>Reset Password</a></p>"
        f"<p style='font-size:13px;color:#475569;'>Or copy and paste this link into your browser:<br>"
        f"<a href='{html.escape(reset_url)}'>{html.escape(reset_url)}</a></p>"
        f"<p style='font-size:12px;color:#64748b;'>This single-use link expires at {html.escape(expires_at_iso)}.</p>"
        "<p style='font-size:12px;color:#64748b;'>If you did not request this reset, you can safely ignore this email.</p>"
        "</div>"
    )

    return send_email(
        to_email=recipient,
        subject=subject,
        body=text_body,
        html_body=html_body,
        from_email=settings.SMTP_FROM_EMAIL,
        from_name=settings.SMTP_FROM_NAME,
    )
