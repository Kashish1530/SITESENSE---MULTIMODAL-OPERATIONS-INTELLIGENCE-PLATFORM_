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

    except Exception as exc:  # noqa: BLE001 - delivery failures must not crash callers
        error_name = type(exc).__name__
        logger.warning(f"SMTP delivery failed for recipient '{recipient}': {error_name}")
        return EmailDeliveryResult(
            success=False,
            error=error_name,
            recipient=recipient,
            smtp_enabled=True,
        )
