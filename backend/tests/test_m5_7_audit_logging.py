from __future__ import annotations

import io
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

_ROOT = Path(__file__).resolve().parents[2]
_BACKEND = _ROOT / "backend"
for p in (str(_ROOT), str(_BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Site, User


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    tok = resp.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_audit_logging_covers_uploads_approvals_reviews_agent_runs_and_config_changes(monkeypatch):
    monkeypatch.setattr("app.services.media_service.MediaService._enqueue_image_job", lambda **kwargs: None)
    db = SessionLocal()
    try:
        admin = User(
            email=f"m57_admin_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=hash_password("AdminPass123!"),
            role="admin",
            full_name="M5.7 Admin",
        )
        manager = User(
            email=f"m57_mgr_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=hash_password("MgrPass123!"),
            role="manager",
            full_name="M5.7 Manager",
        )
        reviewer = User(
            email=f"m57_rev_{uuid.uuid4().hex[:6]}@sitesense.io",
            password_hash=hash_password("RevPass123!"),
            role="reviewer",
            full_name="M5.7 Reviewer",
        )
        db.add_all([admin, manager, reviewer])
        db.flush()

        seed_site = Site(name=f"Seed Site {uuid.uuid4().hex[:4]}", type="warehouse", location="Bengaluru")
        db.add(seed_site)
        db.flush()

        seed_rule = Rule(
            name=f"Seed Rule {uuid.uuid4().hex[:4]}",
            description="Walkways must stay clear.",
            rule_type="clear_zone",
            parameters={"max_pallets": 0},
            policy_ref="WHP-004 Clause 4.2",
            severity="high",
            is_active=True,
        )
        db.add(seed_rule)
        db.flush()

        inspection = Inspection(site_id=seed_site.id, user_id=admin.id, status="pending", summary="M5.7 Audit Flow")
        db.add(inspection)
        db.flush()

        finding = Finding(
            inspection_id=inspection.id,
            rule_id=seed_rule.id,
            status="fail",
            evidence_ids=[],
            reasoning="Pallet blocking aisle",
            severity="high",
        )
        db.add(finding)
        db.commit()

        admin_id = str(admin.id)
        mgr_id = str(manager.id)
        rev_id = str(reviewer.id)
        admin_email, mgr_email, rev_email = admin.email, manager.email, reviewer.email
        insp_id = str(inspection.id)
        finding_id = str(finding.id)
        seed_site_id = str(seed_site.id)
    finally:
        db.close()

    with TestClient(app) as client:
        admin_hdrs = _login(client, admin_email, "AdminPass123!")
        mgr_hdrs = _login(client, mgr_email, "MgrPass123!")
        rev_hdrs = _login(client, rev_email, "RevPass123!")

        # 1. Config changes: Site create/update, Rule create/update, Zone save
        site_res = client.post(
            "/api/v1/sites",
            headers=admin_hdrs,
            json={"name": f"M57 Site {uuid.uuid4().hex[:5]}", "type": "warehouse", "location": "Pune"},
        )
        assert site_res.status_code == 201
        created_site_id = site_res.json()["id"]

        site_upd = client.put(
            f"/api/v1/sites/{created_site_id}",
            headers=admin_hdrs,
            json={"location": "Pune Chakan Hub"},
        )
        assert site_upd.status_code == 200

        rule_res = client.post(
            "/api/v1/rules",
            headers=admin_hdrs,
            json={
                "name": f"Helmet Rule {uuid.uuid4().hex[:5]}",
                "description": "Workers must wear safety helmets",
                "rule_type": "required_object",
                "parameters": {"class_name": "safety_helmet"},
                "policy_ref": "WHP-003",
                "severity": "high",
            },
        )
        assert rule_res.status_code == 201
        created_rule_id = rule_res.json()["id"]

        rule_upd = client.put(
            f"/api/v1/rules/{created_rule_id}",
            headers=admin_hdrs,
            json={"severity": "critical", "is_active": False},
        )
        assert rule_upd.status_code == 200

        zone_res = client.post(
            "/api/v1/zones",
            headers=admin_hdrs,
            json={
                "site_id": seed_site_id,
                "name": "Emergency Walkway A",
                "zone_type": "polygon",
                "coordinates": [[0, 0], [100, 0], [100, 100], [0, 100]],
                "applicable_classes": ["pallet"],
            },
        )
        assert zone_res.status_code == 201
        created_zone_id = zone_res.json()["id"]

        # 2. Upload action: Media upload
        img_buf = io.BytesIO()
        Image.new("RGB", (64, 64), color=(120, 180, 120)).save(img_buf, format="JPEG")
        img_buf.seek(0)
        up_res = client.post(
            "/api/v1/media/upload",
            headers=admin_hdrs,
            data={"inspection_id": insp_id, "auto_process": "false", "enqueue_async": "false"},
            files={"file": ("site_check.jpg", img_buf, "image/jpeg")},
        )
        assert up_res.status_code == 201
        uploaded_media_id = up_res.json()["media"]["id"]

        # 3. Approval lifecycle: Proposed ticket -> Manager approval
        tck_res = client.post(
            "/api/v1/tickets",
            headers=admin_hdrs,
            json={
                "finding_id": finding_id,
                "inspection_id": insp_id,
                "title": "Clear blocked aisle A",
                "description": "Agent flagged pallet obstruction in Zone A.",
                "priority": "high",
                "proposed_by_agent": True,
            },
        )
        assert tck_res.status_code == 201
        ticket_id = tck_res.json()["id"]

        app_res = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            headers=mgr_hdrs,
            json={"approved": True, "resolution_notes": "Verified on CCTV and dispatched forklift team."},
        )
        assert app_res.status_code == 200

        # 4. Human Review action
        rev_res = client.post(
            "/api/v1/reviews",
            headers=rev_hdrs,
            json={
                "item_type": "finding",
                "item_id": finding_id,
                "inspection_id": insp_id,
                "original_value": {"status": "fail"},
                "corrected_value": {"status": "pass"},
                "action": "accepted",
                "reviewer_notes": "Confirmed walkway cleared after shift handover.",
            },
        )
        assert rev_res.status_code == 201

        # 5. Agent run action
        sess_res = client.post("/api/v1/chat/sessions", headers=admin_hdrs, json={"title": "M57 Audit Agent Session"})
        assert sess_res.status_code == 201
        session_id = sess_res.json()["id"]

        msg_res = client.post(
            f"/api/v1/chat/sessions/{session_id}/messages",
            headers=admin_hdrs,
            json={"content": "What does Clause 4.2 say about emergency walkways?"},
        )
        assert msg_res.status_code == 201
        agent_run_id = msg_res.json()["audit_run_id"]
        assert agent_run_id is not None

        # Verify queryable /admin/audit-logs covers every category
        logs_res = client.get("/api/v1/admin/audit-logs?limit=100", headers=admin_hdrs)
        assert logs_res.status_code == 200
        actions_seen = {item["action"] for item in logs_res.json()["items"]}
        for expected_action in (
            "create_site",
            "update_site",
            "create_rule",
            "update_rule",
            "create_zone",
            "upload_media",
            "propose_ticket",
            "approve_ticket",
            "review_accepted",
            "agent_run",
        ):
            assert expected_action in actions_seen, f"Missing audit action: {expected_action}"

        # Acceptance criteria: Reconstruct approval timeline from audit log alone
        tck_hist = client.get(
            f"/api/v1/admin/audit-logs/reconstruct/ticket/{ticket_id}",
            headers=admin_hdrs,
        )
        assert tck_hist.status_code == 200
        tck_events = tck_hist.json()
        assert [e["action"] for e in tck_events] == ["propose_ticket", "approve_ticket"]
        assert tck_events[0]["user_id"] == admin_id
        assert tck_events[1]["user_id"] == mgr_id
        assert tck_events[1]["details"]["previous_status"] == "proposed"
        assert tck_events[1]["details"]["new_status"] == "approved"
        assert "dispatched forklift team" in tck_events[1]["details"]["resolution_notes"]

        # Acceptance criteria: Reconstruct agent action from audit log alone
        run_hist = client.get(
            f"/api/v1/admin/audit-logs/reconstruct/agent_run/{agent_run_id}",
            headers=admin_hdrs,
        )
        assert run_hist.status_code == 200
        run_events = run_hist.json()
        assert len(run_events) == 1
        assert run_events[0]["action"] == "agent_run"
        assert run_events[0]["user_id"] == admin_id
        assert "Clause 4.2" in run_events[0]["details"]["question"]
        assert run_events[0]["details"]["route"] is not None
        assert "Clause 4.2" in run_events[0]["details"]["output"]

        # Also verify upload, review, and config filters on /admin/audit-logs
        media_hist = client.get(
            f"/api/v1/admin/audit-logs?entity_type=media&entity_id={uploaded_media_id}",
            headers=admin_hdrs,
        )
        assert media_hist.status_code == 200
        assert media_hist.json()["total"] == 1
        assert media_hist.json()["items"][0]["action"] == "upload_media"

        zone_hist = client.get(
            f"/api/v1/admin/audit-logs?entity_type=zone_config&entity_id={created_zone_id}",
            headers=admin_hdrs,
        )
        assert zone_hist.status_code == 200
        assert zone_hist.json()["items"][0]["action"] == "create_zone"

        rev_hist = client.get(
            f"/api/v1/admin/audit-logs?user_id={rev_id}&action=review_accepted",
            headers=admin_hdrs,
        )
        assert rev_hist.status_code == 200
        assert rev_hist.json()["total"] >= 1
