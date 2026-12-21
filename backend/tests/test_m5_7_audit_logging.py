"""Tests for Feature 5.7: Queryable system audit logging across uploads, approvals, reviews, agent runs, and config changes."""

import io
from pathlib import Path
import sys
import uuid

from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User

BASE = get_settings().API_V1_PREFIX
PASSWORD = "SiteSense@2026"


def _login(client: TestClient, email: str) -> dict:
    resp = client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=(140, 160, 180)).save(buf, format="JPEG")
    return buf.getvalue()


def test_m5_7_audit_trail_captures_uploads_approvals_reviews_agent_runs_and_config_changes(
    client: TestClient, tmp_path: Path
):
    suffix = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        company_a = Company(name=f"Audit Corp A {suffix}", code=f"ACA{suffix[:4].upper()}")
        company_b = Company(name=f"Audit Corp B {suffix}", code=f"ACB{suffix[:4].upper()}")
        db.add_all([company_a, company_b])
        db.flush()

        site_a = Site(name=f"Audit Site A {suffix}", type="warehouse", company_id=company_a.id, active=True)
        site_b = Site(name=f"Audit Site B {suffix}", type="warehouse", company_id=company_b.id, active=True)
        db.add_all([site_a, site_b])
        db.flush()

        admin_a = User(
            name=f"Audit Admin A {suffix}",
            email=f"audit_admin_a_{suffix}@sitesense.test",
            role="admin",
            company_id=company_a.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        manager_a = User(
            name=f"Audit Manager A {suffix}",
            email=f"audit_mgr_a_{suffix}@sitesense.test",
            role="manager",
            company_id=company_a.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        reviewer_a = User(
            name=f"Audit Reviewer A {suffix}",
            email=f"audit_rev_a_{suffix}@sitesense.test",
            role="reviewer",
            company_id=company_a.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        admin_b = User(
            name=f"Audit Admin B {suffix}",
            email=f"audit_admin_b_{suffix}@sitesense.test",
            role="admin",
            company_id=company_b.id,
            site_id=site_b.id,
            password_hash=hash_password(PASSWORD),
        )
        db.add_all([admin_a, manager_a, reviewer_a, admin_b])
        db.flush()

        inspection = Inspection(site_id=site_a.id, user_id=manager_a.id, status="in_progress")
        db.add(inspection)
        db.flush()

        img_file = tmp_path / f"audit_det_{suffix}.jpg"
        Image.new("RGB", (64, 64), color=(120, 120, 120)).save(img_file)
        media = Media(
            inspection_id=inspection.id,
            site_id=site_a.id,
            type="image",
            path=str(img_file),
            filename=img_file.name,
            mime_type="image/jpeg",
        )
        db.add(media)
        db.flush()

        det = Detection(
            media_id=media.id,
            site_id=site_a.id,
            class_name="safety_helmet",
            bbox=[10.0, 10.0, 40.0, 40.0],
            confidence=0.45,
            zone="Bay 1",
        )
        seed_rule = Rule(
            name=f"Audit Seed Rule {suffix}",
            description="Workers must wear helmets",
            rule_type="ppe",
            parameters={"required": ["safety_helmet"]},
            policy_ref="PPE-001",
            severity="high",
            is_active=True,
        )
        db.add_all([det, seed_rule])
        db.flush()
        finding = Finding(
            inspection_id=inspection.id,
            site_id=site_a.id,
            media_id=media.id,
            rule_id=seed_rule.id,
            title="Missing Helmet Check",
            reasoning="Low confidence helmet detection",
            status="fail",
            severity="high",
            evidence_ids=[str(det.id)],
        )
        db.add(finding)
        db.commit()

        site_a_id = str(site_a.id)
        site_b_id = str(site_b.id)
        insp_id = str(inspection.id)
        det_id = str(det.id)
        finding_id = str(finding.id)
        admin_a_email = admin_a.email
        mgr_a_email = manager_a.email
        rev_a_email = reviewer_a.email
        admin_b_email = admin_b.email
    finally:
        db.close()

    admin_a_hdrs = _login(client, admin_a_email)
    mgr_a_hdrs = _login(client, mgr_a_email)
    rev_a_hdrs = _login(client, rev_a_email)
    admin_b_hdrs = _login(client, admin_b_email)

    # 1. Upload audit event
    up = client.post(
        f"{BASE}/media/upload",
        headers=mgr_a_hdrs,
        data={"inspection_id": insp_id, "device_type": "TestClient"},
        files={"file": ("audit_photo.jpg", _make_jpeg_bytes(), "image/jpeg")},
    )
    assert up.status_code == 201, up.text
    uploaded_media_id = up.json()["media"]["id"]

    # 2. Agent-proposed ticket + manager approval audit event
    tck = client.post(
        f"{BASE}/tickets",
        headers=mgr_a_hdrs,
        json={
            "finding_id": finding_id,
            "inspection_id": insp_id,
            "title": "Audit Helmet Remediation",
            "description": "Issue helmet compliance ticket",
            "priority": "high",
            "proposed_by_agent": True,
        },
    )
    assert tck.status_code == 201, tck.text
    ticket_id = tck.json()["id"]

    app_resp = client.post(
        f"{BASE}/tickets/{ticket_id}/approve",
        headers=mgr_a_hdrs,
        json={"approved": True, "resolution_notes": "Approved for remediation"},
    )
    assert app_resp.status_code == 200, app_resp.text

    # 3. Review decision audit event
    rev_resp = client.post(
        f"{BASE}/reviews",
        headers=rev_a_hdrs,
        json={
            "item_type": "detection",
            "item_id": det_id,
            "inspection_id": insp_id,
            "original_value": {"class_name": "safety_helmet", "confidence": 0.45},
            "corrected_value": {"class_name": "safety_helmet"},
            "action": "corrected",
            "reviewer_notes": "Confirmed helmet present",
        },
    )
    assert rev_resp.status_code == 201, rev_resp.text

    # 4. Agent run audit event
    sess_resp = client.post(
        f"{BASE}/chat/sessions",
        headers=mgr_a_hdrs,
        json={"title": "Audit Agent Run", "site_id": site_a_id},
    )
    assert sess_resp.status_code == 201, sess_resp.text
    chat_sid = sess_resp.json()["id"]
    msg_resp = client.post(
        f"{BASE}/chat/sessions/{chat_sid}/messages",
        headers=mgr_a_hdrs,
        json={"content": "Summarize site compliance rules"},
    )
    assert msg_resp.status_code == 201, msg_resp.text

    # 5. Config changes: rule create/update, zone create/update/delete, site create/update/delete
    rule_resp = client.post(
        f"{BASE}/rules",
        headers=admin_a_hdrs,
        json={
            "name": f"Audit Rule {suffix}",
            "description": "Audit compliance rule",
            "rule_type": "ppe",
            "parameters": {"required": ["helmet"]},
            "policy_ref": "PPE-001",
            "severity": "high",
        },
    )
    assert rule_resp.status_code == 201, rule_resp.text
    rule_id = rule_resp.json()["id"]
    rule_upd = client.put(
        f"{BASE}/rules/{rule_id}",
        headers=admin_a_hdrs,
        json={"severity": "critical"},
    )
    assert rule_upd.status_code == 200, rule_upd.text

    zone_resp = client.post(
        f"{BASE}/zones",
        headers=admin_a_hdrs,
        json={
            "site_id": site_a_id,
            "camera_id": "cam-audit-1",
            "name": f"Audit Zone {suffix}",
            "zone_type": "polygon",
            "coordinates": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]],
            "applicable_classes": ["person"],
            "rules_config": {"max_dwell_sec": 30},
        },
    )
    assert zone_resp.status_code == 201, zone_resp.text
    zone_id = zone_resp.json()["id"]
    assert client.put(
        f"{BASE}/zones/{zone_id}",
        headers=admin_a_hdrs,
        json={"name": f"Audit Zone Renamed {suffix}"},
    ).status_code == 200
    assert client.delete(f"{BASE}/zones/{zone_id}", headers=admin_a_hdrs).status_code == 200

    new_site_resp = client.post(
        f"{BASE}/sites",
        headers=admin_a_hdrs,
        json={"name": f"Audit Config Site {suffix}", "type": "warehouse", "location": "Dock A"},
    )
    assert new_site_resp.status_code == 201, new_site_resp.text
    new_site_id = new_site_resp.json()["id"]
    assert client.put(
        f"{BASE}/sites/{new_site_id}",
        headers=admin_a_hdrs,
        json={"name": f"Audit Config Site Updated {suffix}"},
    ).status_code == 200
    assert client.delete(f"{BASE}/sites/{new_site_id}", headers=admin_a_hdrs).status_code == 200

    # Non-admin role cannot query /admin/audit-events directly
    assert client.get(f"{BASE}/admin/audit-events", headers=mgr_a_hdrs).status_code == 403

    # Query Company A audit events and verify all categories are reconstructable
    audit_resp = client.get(
        f"{BASE}/admin/audit-events",
        params={"limit": 100},
        headers=admin_a_hdrs,
    )
    assert audit_resp.status_code == 200, audit_resp.text
    items = audit_resp.json()["items"]
    actions_by_target = {(ev["action"], ev.get("target_id")): ev for ev in items}

    expected_pairs = [
        ("media_uploaded", uploaded_media_id),
        ("ticket_approved", ticket_id),
        ("review_decision_submitted", det_id),
        ("rule_created", rule_id),
        ("rule_updated", rule_id),
        ("zone_created", zone_id),
        ("zone_updated", zone_id),
        ("zone_deleted", zone_id),
        ("site_created", new_site_id),
        ("site_updated", new_site_id),
        ("site_deleted", new_site_id),
    ]
    for action, target_id in expected_pairs:
        ev = actions_by_target.get((action, target_id))
        assert ev is not None, f"Missing audit event {(action, target_id)}"
        assert ev["actor_email"] in {admin_a_email, mgr_a_email, rev_a_email}
        assert ev["occurred_at"]

    agent_events = [ev for ev in items if ev["action"] == "agent_run_completed"]
    assert agent_events, "Expected agent_run_completed audit event"
    assert any(
        ev.get("actor_email") == mgr_a_email and (ev.get("details") or {}).get("route") is not None
        for ev in agent_events
    )

    # Filtering by action and site_id returns exact site-scoped records
    site_filtered = client.get(
        f"{BASE}/admin/audit-events",
        params={"site_id": site_a_id, "action": "ticket_approved"},
        headers=admin_a_hdrs,
    )
    assert site_filtered.status_code == 200, site_filtered.text
    sf_items = site_filtered.json()["items"]
    assert any(ev["target_id"] == ticket_id and ev["actor_email"] == mgr_a_email for ev in sf_items)

    # Company B admin cannot see Company A's audit events or query site_a_id
    b_events = client.get(f"{BASE}/admin/audit-events", params={"limit": 100}, headers=admin_b_hdrs)
    assert b_events.status_code == 200, b_events.text
    b_targets = {(ev["action"], ev.get("target_id")) for ev in b_events.json()["items"]}
    assert ("ticket_approved", ticket_id) not in b_targets
    assert ("media_uploaded", uploaded_media_id) not in b_targets

    assert (
        client.get(
            f"{BASE}/admin/audit-events",
            params={"site_id": site_a_id},
            headers=admin_b_hdrs,
        ).status_code
        == 403
    )
    assert site_b_id != site_a_id
