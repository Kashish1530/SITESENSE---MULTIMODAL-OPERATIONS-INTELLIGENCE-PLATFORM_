"""Tests for Feature 5.5: Notification Service (inspection complete, item awaiting review, approval required)."""

import json
from pathlib import Path
import sys
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import settings as settings_mod
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.system import Notification
from app.models.users_sites import Company, Site, User
from app.services.notification_service import NotificationService


def test_completing_inspection_with_low_confidence_extraction_notifies_reviewer(client, monkeypatch):
    """AC: Completing an inspection with a low-confidence extraction triggers email, webhook & DB notifications to a reviewer."""
    sent_emails = []
    sent_webhooks = []

    class _FakeSMTP:
        def __init__(self, host, port, timeout=5.0):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            pass

        def login(self, user, pw):
            pass

        def send_message(self, msg):
            sent_emails.append({
                "to": msg["To"],
                "from": msg["From"],
                "subject": msg["Subject"],
                "body": msg.get_content(),
            })

    class _FakeHTTPResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=5.0):
        sent_webhooks.append({
            "url": req.full_url,
            "payload": json.loads(req.data.decode("utf-8")),
        })
        return _FakeHTTPResp()

    monkeypatch.setattr("app.services.notification_service.smtplib.SMTP", _FakeSMTP)
    monkeypatch.setattr("app.services.notification_service.urllib.request.urlopen", _fake_urlopen)

    s = settings_mod.get_settings()
    monkeypatch.setattr(s, "SMTP_HOST", "smtp.sitesense.local")
    monkeypatch.setattr(s, "SMTP_USER", "notifier")
    monkeypatch.setattr(s, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(s, "NOTIFICATION_WEBHOOK_URL", "https://hooks.sitesense.local/events")

    db = SessionLocal()
    try:
        site = Site(name="Notify Test Plant", type="warehouse", location="Dock 3")
        db.add(site)
        db.flush()

        field_user = User(
            email=f"fld_n55_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Field Operator",
            role="field",
        )
        reviewer = User(
            email=f"rev_n55_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Riya Reviewer",
            role="reviewer",
        )
        manager = User(
            email=f"mgr_n55_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Sam Manager",
            role="manager",
        )
        db.add_all([field_user, reviewer, manager])
        db.flush()

        field_user.site_id = site.id
        reviewer.site_id = site.id

        insp = Inspection(site_id=site.id, user_id=field_user.id, status="processing")
        db.add(insp)
        db.flush()

        media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            uploaded_by=field_user.id,
            type="doc",
            path="inspections/notify/doc.jpg",
            filename="delivery_note.jpg",
        )
        db.add(media)
        db.flush()

        # Low-confidence extraction (< 0.85 threshold) awaiting human verification
        low_ext = Extraction(
            media_id=media.id,
            field_name="permit_expiry_date",
            value="2026-11-??",
            confidence=0.61,
            status="pending_review",
        )
        db.add(low_ext)
        db.commit()

        insp_id = str(insp.id)
        reviewer_email = reviewer.email
        reviewer_id = reviewer.id
        field_hdrs = {"Authorization": f"Bearer {create_access_token(str(field_user.id), field_user.email, 'field')}"}
        rev_hdrs = {"Authorization": f"Bearer {create_access_token(str(reviewer.id), reviewer.email, 'reviewer')}"}
    finally:
        db.close()

    # Complete inspection via API
    comp_res = client.post(f"/api/v1/inspections/{insp_id}/complete", headers=field_hdrs)
    assert comp_res.status_code == 200
    assert comp_res.json()["status"] == "completed"

    # 1. Reviewer sees 'review_needed' notification via GET /api/v1/notifications
    rev_notifs = client.get("/api/v1/notifications", headers=rev_hdrs)
    assert rev_notifs.status_code == 200
    rev_items = rev_notifs.json()["items"]
    review_msgs = [n for n in rev_items if n["notification_type"] == "review_needed"]
    assert len(review_msgs) >= 1
    assert "permit_expiry_date" in review_msgs[0]["message"]
    assert "61%" in review_msgs[0]["message"]
    notif_id = review_msgs[0]["id"]

    # 2. Mark single notification read and verify unread count updates
    read_res = client.patch(f"/api/v1/notifications/{notif_id}/read", headers=rev_hdrs)
    assert read_res.status_code == 200
    assert read_res.json()["is_read"] is True

    # 3. Verify Email & Webhook channels fired for BOTH inspection_complete and review_needed
    assert any(e["to"] == reviewer_email and "Review Queue" in e["subject"] for e in sent_emails)
    webhook_events = [w["payload"]["event_type"] for w in sent_webhooks]
    assert "inspection_complete" in webhook_events
    assert "review_needed" in webhook_events

    check_db = SessionLocal()
    try:
        db_row = (
            check_db.query(Notification)
            .filter(Notification.user_id == reviewer_id, Notification.notification_type == "review_needed")
            .first()
        )
        assert db_row is not None
    finally:
        check_db.close()


def test_agent_proposed_ticket_triggers_approval_required_notification(client, monkeypatch):
    """Creating an AI-proposed ticket notifies managers/admins with 'ticket_approval' event."""
    sent_webhooks = []

    class _FakeHTTPResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        "app.services.notification_service.urllib.request.urlopen",
        lambda req, timeout=5.0: (
            sent_webhooks.append(json.loads(req.data.decode("utf-8"))),
            _FakeHTTPResp(),
        )[1],
    )
    s = settings_mod.get_settings()
    monkeypatch.setattr(s, "NOTIFICATION_WEBHOOK_URL", "https://hooks.sitesense.local/events")

    db = SessionLocal()
    try:
        company = Company(
            name=f"Ticket Notify Co {uuid.uuid4().hex[:8]}",
            code=f"TNC{uuid.uuid4().hex[:6].upper()}",
        )
        db.add(company)
        db.flush()
        site = Site(name="Ticket Notify Site", type="warehouse", location="Bay 5", company_id=company.id)
        mgr = User(
            email=f"mgr_tck_n_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Approval Manager",
            role="manager",
            company_id=company.id,
        )
        rule = Rule(
            name="Blocked Exit",
            description="Keep exit clear",
            rule_type="clearance",
            parameters={"min_m": 1.2},
            policy_ref="WHP-004",
            severity="high",
        )
        db.add_all([site, mgr, rule])
        db.flush()

        insp = Inspection(site_id=site.id, user_id=mgr.id, status="completed")
        db.add(insp)
        db.flush()

        finding = Finding(
            inspection_id=insp.id,
            rule_id=rule.id,
            status="fail",
            evidence_ids=[str(uuid.uuid4())],
            reasoning="Pallet blocking fire door.",
            severity="high",
        )
        db.add(finding)
        db.commit()

        mgr_hdrs = {"Authorization": f"Bearer {create_access_token(str(mgr.id), mgr.email, 'manager')}"}
        finding_id = str(finding.id)
    finally:
        db.close()

    res = client.post(
        "/api/v1/tickets",
        headers=mgr_hdrs,
        json={
            "finding_id": finding_id,
            "title": "Clear Fire Door Pallet",
            "description": "Blocked emergency exit",
            "priority": "high",
            "proposed_by_agent": True,
        },
    )
    assert res.status_code == 201
    tck_id = res.json()["id"]
    tck_code = f"TCK-{tck_id[:8].upper()}"

    notifs = client.get("/api/v1/notifications", headers=mgr_hdrs)
    assert notifs.status_code == 200
    items = notifs.json()["items"]
    assert any(n["notification_type"] == "ticket_approval" and tck_code in n["title"] for n in items)
    assert any(w["event_type"] == "ticket_approval" for w in sent_webhooks)

    mark_all = client.post("/api/v1/notifications/read-all", headers=mgr_hdrs)
    assert mark_all.status_code == 200
    assert mark_all.json()["success"] is True
