"""Feature 7.7: Multi-site end-to-end acceptance across parallel site workflows."""

from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import time
import uuid

from fastapi.testclient import TestClient
from PIL import Image

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User
from app.workers import image_tasks

BASE = get_settings().API_V1_PREFIX
PASSWORD = "SiteSense@2026"


def _login(client: TestClient, email: str) -> dict:
    resp = client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _make_jpeg_bytes(color=(60, 120, 180)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (320, 240), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _wait_for_job(client: TestClient, headers: dict, job_id: str) -> dict:
    for _ in range(80):
        resp = client.get(f"{BASE}/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal state in time")


def test_m7_7_parallel_multi_site_end_to_end_acceptance(client: TestClient, tmp_path: Path, monkeypatch):
    """Runs parallel inspection workflows for Site A & Site B end-to-end with strict site isolation & DB reconciliation."""
    suffix = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        company = Company(name=f"M77 MultiSite Corp {suffix}", code=f"M77{suffix[:5].upper()}")
        db.add(company)
        db.flush()

        site_a = Site(name=f"Alpha Site {suffix}", type="warehouse", company_id=company.id, active=True)
        site_b = Site(name=f"Beta Site {suffix}", type="construction", company_id=company.id, active=True)
        db.add_all([site_a, site_b])
        db.flush()

        company_admin = User(
            name=f"Company Admin {suffix}",
            email=f"m77_admin_{suffix}@sitesense.test",
            role="admin",
            company_id=company.id,
            password_hash=hash_password(PASSWORD),
        )
        reviewer_a = User(
            name=f"Reviewer A {suffix}",
            email=f"m77_rev_a_{suffix}@sitesense.test",
            role="reviewer",
            company_id=company.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        reviewer_b = User(
            name=f"Reviewer B {suffix}",
            email=f"m77_rev_b_{suffix}@sitesense.test",
            role="reviewer",
            company_id=company.id,
            site_id=site_b.id,
            password_hash=hash_password(PASSWORD),
        )
        field_a = User(
            name=f"Field A {suffix}",
            email=f"m77_fld_a_{suffix}@sitesense.test",
            role="field",
            company_id=company.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        field_b = User(
            name=f"Field B {suffix}",
            email=f"m77_fld_b_{suffix}@sitesense.test",
            role="field",
            company_id=company.id,
            site_id=site_b.id,
            password_hash=hash_password(PASSWORD),
        )
        rule_ppe = Rule(
            name=f"M77 PPE Helmet {suffix}",
            description="Safety helmet mandatory in active bays",
            rule_type="ppe",
            parameters={"recommendation": "Require hardhat before bay entry."},
            policy_ref="PPE-001 · Head Protection",
            severity="critical",
            is_active=True,
        )
        db.add_all([company_admin, reviewer_a, reviewer_b, field_a, field_b, rule_ppe])
        db.commit()

        ids = {
            "site_a_id": str(site_a.id),
            "site_b_id": str(site_b.id),
            "admin_email": company_admin.email,
            "rev_a_email": reviewer_a.email,
            "rev_b_email": reviewer_b.email,
            "fld_a_email": field_a.email,
            "fld_b_email": field_b.email,
            "rule_id": rule_ppe.id,
        }
    finally:
        db.close()

    # Deterministic worker pipeline creating site-scoped high-conf + low-conf detections and linked finding
    def _mock_pipeline(session, media_id, current_user, progress_callback=None, **_kwargs):
        media = session.query(Media).filter(Media.id == media_id).first()
        assert media is not None
        insp = session.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        eff_site = media.site_id or (insp.site_id if insp else None)
        is_site_a = str(eff_site) == ids["site_a_id"]

        ann_path = tmp_path / f"ann_{media_id}.jpg"
        Image.new("RGB", (320, 240), color=(90, 90, 90)).save(ann_path)
        media.annotated_path = str(ann_path)

        high_det = Detection(
            media_id=media.id,
            site_id=eff_site,
            class_name="person" if is_site_a else "forklift",
            bbox=[20.0, 20.0, 140.0, 180.0],
            confidence=0.92,
            zone="Bay Alpha" if is_site_a else "Ramp Beta",
            frame_no=0,
            model_version="yolo11s_best3",
        )
        low_det = Detection(
            media_id=media.id,
            site_id=eff_site,
            class_name="safety_helmet",
            bbox=[150.0, 30.0, 210.0, 90.0],
            confidence=0.42,
            zone="Bay Alpha" if is_site_a else "Ramp Beta",
            frame_no=0,
            model_version="yolo11s_best3",
        )
        session.add_all([high_det, low_det])
        session.flush()

        finding = Finding(
            inspection_id=media.inspection_id,
            site_id=eff_site,
            media_id=media.id,
            rule_id=ids["rule_id"],
            title=f"{'Alpha' if is_site_a else 'Beta'} PPE Compliance Check",
            reasoning="Detected worker missing helmet in operational zone.",
            status="fail",
            severity="critical" if is_site_a else "high",
            evidence_ids=[str(high_det.id)],
        )
        session.add(finding)
        if insp:
            insp.status = "completed"
        session.commit()
        return {"media_id": str(media.id), "total_detections": 2, "total_doc_chunks": 0, "ocr_reports_count": 0}

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", _mock_pipeline)

    from agentic.tools import registry

    monkeypatch.setattr(
        "agentic.tools.analyse_media.analyse_media",
        lambda site_id=None, inspection_id=None, class_name=None, media_id=None: {
            "success": True,
            "found": True,
            "count": 1,
            "detections": [{"site_id": site_id, "inspection_id": inspection_id}],
        },
    )
    monkeypatch.setattr(
        "agentic.tools.search_policies.search_policies",
        lambda query, clause_id=None, policy_type=None: {
            "found": True,
            "count": 1,
            "results": [
                {
                    "source_file": "Warehouse_Safety_Handbook.pdf",
                    "page_number": 4,
                    "section_heading": "PPE-001",
                    "summary": "Approved safety helmets are required in active loading zones.",
                }
            ],
        },
    )
    monkeypatch.setitem(
        registry._tools,
        "analyse_media",
        lambda site_id=None, inspection_id=None, class_name=None, media_id=None: {
            "success": True,
            "found": True,
            "count": 1,
            "detections": [{"site_id": site_id, "inspection_id": inspection_id}],
        },
    )
    monkeypatch.setitem(
        registry._tools,
        "search_policies",
        lambda query, clause_id=None, policy_type=None: {
            "found": True,
            "count": 1,
            "results": [
                {
                    "source_file": "Warehouse_Safety_Handbook.pdf",
                    "page_number": 4,
                    "section_heading": "PPE-001",
                    "summary": "Approved safety helmets are required in active loading zones.",
                }
            ],
        },
    )

    admin_hdrs = _login(client, ids["admin_email"])
    rev_a_hdrs = _login(client, ids["rev_a_email"])
    rev_b_hdrs = _login(client, ids["rev_b_email"])
    fld_a_hdrs = _login(client, ids["fld_a_email"])
    fld_b_hdrs = _login(client, ids["fld_b_email"])

    # Execute parallel inspection workflows (upload -> job completion -> detections -> per-detection report)
    def _run_site_workflow(site_id: str, user_hdrs: dict, label: str) -> dict:
        insp_resp = client.post(
            f"{BASE}/inspections",
            headers=user_hdrs,
            json={"title": f"{label} E2E Inspection", "site_id": site_id},
        )
        assert insp_resp.status_code == 201, insp_resp.text
        insp_id = insp_resp.json()["id"]

        up_resp = client.post(
            f"{BASE}/media/upload",
            headers=user_hdrs,
            data={"inspection_id": insp_id, "site_id": site_id},
            files={"file": (f"{label.lower()}_photo.jpg", _make_jpeg_bytes(), "image/jpeg")},
        )
        assert up_resp.status_code == 201, up_resp.text
        job = _wait_for_job(client, user_hdrs, up_resp.json()["job_id"])
        assert job["status"] == "completed"

        dets_resp = client.get(
            f"{BASE}/detections",
            params={"site_id": site_id, "inspection_id": insp_id},
            headers=user_hdrs,
        )
        assert dets_resp.status_code == 200, dets_resp.text
        det_items = dets_resp.json()["items"]
        assert len(det_items) == 2

        high_det = next(d for d in det_items if d["confidence"] >= 0.75)
        low_det = next(d for d in det_items if d["confidence"] < 0.70)

        rep_resp = client.post(
            f"{BASE}/inspections/{insp_id}/detections/{high_det['id']}/report",
            headers=admin_hdrs,
            json={"export_pdf": True},
        )
        assert rep_resp.status_code == 201, rep_resp.text
        return {
            "site_id": site_id,
            "inspection_id": insp_id,
            "media_id": up_resp.json()["media"]["id"],
            "high_det_id": high_det["id"],
            "low_det_id": low_det["id"],
            "report_id": rep_resp.json()["report_id"],
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_run_site_workflow, ids["site_a_id"], fld_a_hdrs, "SiteA")
        fut_b = pool.submit(_run_site_workflow, ids["site_b_id"], fld_b_hdrs, "SiteB")
        res_a = fut_a.result()
        res_b = fut_b.result()

    # Verify strict site-user isolation across every API surface
    assert client.get(f"{BASE}/detections", params={"site_id": ids["site_b_id"]}, headers=fld_a_hdrs).status_code == 403
    assert client.get(f"{BASE}/detections", params={"site_id": ids["site_a_id"]}, headers=fld_b_hdrs).status_code == 403
    assert client.get(f"{BASE}/detections/{res_b['high_det_id']}/report", headers=rev_a_hdrs).status_code == 403
    assert client.get(f"{BASE}/detections/{res_a['high_det_id']}/report", headers=rev_b_hdrs).status_code == 403
    assert client.get(f"{BASE}/reports/site-analytics", params={"site_id": ids["site_b_id"]}, headers=rev_a_hdrs).status_code == 403

    # Reviewer A & Reviewer B see ONLY their own site's low-confidence items in /reviews/queue
    q_a = client.get(f"{BASE}/reviews/queue", params={"item_type": "detection"}, headers=rev_a_hdrs)
    q_b = client.get(f"{BASE}/reviews/queue", params={"item_type": "detection"}, headers=rev_b_hdrs)
    assert q_a.status_code == 200 and q_b.status_code == 200
    q_a_ids = {item["id"] for item in q_a.json()["items"]}
    q_b_ids = {item["id"] for item in q_b.json()["items"]}
    assert res_a["low_det_id"] in q_a_ids and res_b["low_det_id"] not in q_a_ids
    assert res_b["low_det_id"] in q_b_ids and res_a["low_det_id"] not in q_b_ids

    # Reviewers decide their own low-confidence items; Reviewer A cannot decide Site B's detection
    assert (
        client.post(
            f"{BASE}/reviews",
            headers=rev_a_hdrs,
            json={"item_type": "detection", "item_id": res_b["low_det_id"], "action": "accepted"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/reviews",
            headers=rev_a_hdrs,
            json={"item_type": "detection", "item_id": res_a["low_det_id"], "action": "corrected", "corrected_value": {"class_name": "safety_helmet"}, "reviewer_notes": "Site A verified"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"{BASE}/reviews",
            headers=rev_b_hdrs,
            json={"item_type": "detection", "item_id": res_b["low_det_id"], "action": "rejected", "reviewer_notes": "Site B false positive"},
        ).status_code
        == 201
    )

    # Site report analytics match each site's DB figures exactly (2 detections, 1 finding per site)
    analytics_a = client.get(f"{BASE}/reports/site-analytics", params={"site_id": ids["site_a_id"]}, headers=admin_hdrs).json()
    analytics_b = client.get(f"{BASE}/reports/site-analytics", params={"site_id": ids["site_b_id"]}, headers=admin_hdrs).json()
    assert analytics_a["total_detections"] == 2 and analytics_a["total_findings"] == 1
    assert analytics_b["total_detections"] == 2 and analytics_b["total_findings"] == 1

    # Authorized cross-site summary reconciles across both sites against PostgreSQL/SQLite DB rows
    cross = client.get(f"{BASE}/reports/cross-site-summary", params={"limit": 10}, headers=admin_hdrs)
    assert cross.status_code == 200, cross.text
    cross_body = cross.json()
    assert cross_body["inspections_analyzed"] >= 2
    assert cross_body["total_failed"] >= 2

    verify_db = SessionLocal()
    try:
        db_det_a = verify_db.query(Detection).filter(Detection.site_id == uuid.UUID(ids["site_a_id"])).count()
        db_det_b = verify_db.query(Detection).filter(Detection.site_id == uuid.UUID(ids["site_b_id"])).count()
        assert db_det_a == analytics_a["total_detections"]
        assert db_det_b == analytics_b["total_detections"]
    finally:
        verify_db.close()
