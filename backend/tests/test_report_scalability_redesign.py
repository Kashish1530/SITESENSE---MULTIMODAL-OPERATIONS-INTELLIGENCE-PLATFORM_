"""Scalability & architectural tests for SiteSense Consolidated Report Generation Redesign (Scenarios 1..5)."""

from io import BytesIO
import json
from pathlib import Path
import sys
import time
import uuid

import fitz
from fastapi.testclient import TestClient
from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review, Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import Company, Site, User


def _seed_multi_site_scale_fixture(num_sites: int, total_inspections: int, detections_per_insp: int):
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:6]
    try:
        co = Company(id=uuid.uuid4(), name=f"ScaleCo {num_sites}x{total_inspections} {suffix}", code=f"SC{suffix}".upper())
        rival = Company(id=uuid.uuid4(), name=f"RivalCo {suffix}", code=f"RV{suffix}".upper())
        db.add_all([co, rival])
        db.flush()

        admin = User(
            email=f"scale_admin_{suffix}@scaleco.io",
            first_name="Scale",
            last_name="Admin",
            role="admin",
            company_id=co.id,
            company_name=co.name,
            password_hash=hash_password("SiteSense@2026"),
        )
        rival_admin = User(
            email=f"rival_admin_{suffix}@rival.io",
            first_name="Rival",
            last_name="Admin",
            role="admin",
            company_id=rival.id,
            company_name=rival.name,
            password_hash=hash_password("SiteSense@2026"),
        )
        db.add_all([admin, rival_admin])
        db.flush()

        sites = [
            Site(name=f"Site-{idx+1} {suffix}", type="warehouse", city=f"City-{idx+1}", company_id=co.id)
            for idx in range(num_sites)
        ]
        rival_site = Site(name=f"Rival Site {suffix}", type="warehouse", city="RivalCity", company_id=rival.id)
        db.add_all(sites + [rival_site])
        db.flush()

        rule = Rule(
            name=f"Scale PPE Rule {suffix}",
            description="Safety helmet and vest compliance",
            rule_type="ppe",
            parameters={"required": ["safety_helmet"]},
            policy_ref="PPE-101",
            severity="high",
        )
        db.add(rule)
        db.flush()

        insp_objs = []
        for idx in range(total_inspections):
            target_site = sites[idx % num_sites]
            insp_objs.append(
                Inspection(
                    id=uuid.uuid4(),
                    site_id=target_site.id,
                    user_id=admin.id,
                    status="completed" if idx % 10 != 0 else "pending",
                    pass_rate=100.0 if idx % 2 == 0 else 0.0,
                    summary=f"Audit #{idx + 1} at {target_site.name}",
                )
            )
        rival_insp = Inspection(id=uuid.uuid4(), site_id=rival_site.id, user_id=rival_admin.id, status="completed", summary="Rival Secret Audit")
        db.add_all(insp_objs + [rival_insp])
        db.flush()

        media_objs = []
        find_objs = []
        for idx, insp in enumerate(insp_objs):
            m = Media(
                id=uuid.uuid4(),
                inspection_id=insp.id,
                site_id=insp.site_id,
                uploaded_by=admin.id,
                type="image",
                path=f"inspections/{insp.id}/img_{idx}.jpg",
                filename=f"img_{idx}.jpg",
            )
            media_objs.append(m)
        db.add_all(media_objs)
        db.flush()

        det_objs = []
        review_objs = []
        for idx, (insp, med) in enumerate(zip(insp_objs, media_objs)):
            det_ids = []
            for d_idx in range(detections_per_insp):
                d_id = uuid.uuid4()
                det_ids.append(str(d_id))
                det_objs.append(
                    Detection(
                        id=d_id,
                        media_id=med.id,
                        site_id=insp.site_id,
                        class_name="person" if d_idx % 2 == 0 else "safety_helmet",
                        confidence=0.88 if d_idx % 3 != 0 else 0.42,
                        zone=f"Zone-{(idx % 3) + 1}",
                        model_version="YOLO11s",
                    )
                )
            f_id = uuid.uuid4()
            is_fail = idx % 2 == 1
            find_objs.append(
                Finding(
                    id=f_id,
                    inspection_id=insp.id,
                    site_id=insp.site_id,
                    rule_id=rule.id,
                    media_id=med.id,
                    status="fail" if is_fail else "pass",
                    severity="low" if not is_fail else "high",
                    title=f"PPE Check #{idx + 1}",
                    evidence_ids=det_ids,
                    reasoning="Batch compliance check",
                )
            )
            if is_fail and idx < 120:
                review_objs.append(
                    Review(
                        item_type="finding",
                        item_id=f_id,
                        inspection_id=insp.id,
                        site_id=insp.site_id,
                        reviewer_id=admin.id,
                        original_value={"status": "fail"},
                        action="corrected",
                        reviewer_notes="Confirmed during audit QA",
                    )
                )
        db.bulk_save_objects(det_objs)
        db.bulk_save_objects(find_objs)
        if review_objs:
            db.bulk_save_objects(review_objs)
        db.commit()

        return {
            "admin_hdrs": {"Authorization": f"Bearer {create_access_token(str(admin.id), admin.email, 'admin')}"},
            "rival_hdrs": {"Authorization": f"Bearer {create_access_token(str(rival_admin.id), rival_admin.email, 'admin')}"},
            "company_id": str(co.id),
            "site_ids": [str(s.id) for s in sites],
            "insp_ids": [str(i.id) for i in insp_objs],
        }
    finally:
        db.close()


def test_multi_site_scalability_up_to_10_sites_200_inspections_and_1200_detections(client: TestClient):
    """Benchmark Scenario 3 & 4 & 5: 10 sites, 200 inspections, 1,200 detections — exact counts, zero 200-cap, PDF/XLSX/JSON."""
    fixture = _seed_multi_site_scale_fixture(num_sites=10, total_inspections=200, detections_per_insp=6)

    # Preview with pagination should stay small and report true DB totals across all 10 sites / 200 inspections / 1200 detections
    t0 = time.perf_counter()
    prev = client.post(
        "/api/v1/reports/preview",
        headers=fixture["admin_hdrs"],
        json={
            "report_kind": "comprehensive",
            "format": "pdf",
            "scope": "company",
            "company_id": fixture["company_id"],
            "detail_limit": 25,
            "detail_offset": 0,
        },
    )
    prev_sec = time.perf_counter() - t0
    assert prev.status_code == 200, prev.text
    p = prev.json()
    assert p["included_sites_count"] == 10
    assert p["inspections_count"] == 200
    assert p["detections_count"] == 1200
    assert p["findings_count"] == 200
    assert p["confirmed_violations_count"] == 60
    assert p["unverified_potential_violations_count"] == 40
    assert p["compliance_percentage"] == 50.0
    assert p["payload"]["reconciliation"]["passed"] is True
    assert len(p["payload"]["site_summaries"]) == 10
    assert len(p["payload"]["detections"]) == 25  # Lazily paginated slice!
    assert p["payload"]["pagination"]["total_detections"] == 1200
    assert prev_sec < 10.0

    # Consolidated PDF (with Appendix) + XLSX + JSON exports
    for fmt in ("pdf", "xlsx", "json"):
        t_gen = time.perf_counter()
        res = client.post(
            "/api/v1/reports/generate-advanced",
            headers=fixture["admin_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": fmt,
                "scope": "company",
                "company_id": fixture["company_id"],
                "include_appendix": True,
                "client_request_id": f"scale-200-{fmt}",
            },
        )
        assert res.status_code == 201, res.text
        gen_sec = time.perf_counter() - t_gen
        assert gen_sec < 15.0
        rep = res.json()
        assert rep["inspections_count"] == 200

        # Idempotent duplicate click must return same Report ID instead of creating duplicate row
        dup = client.post(
            "/api/v1/reports/generate-advanced",
            headers=fixture["admin_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": fmt,
                "scope": "company",
                "company_id": fixture["company_id"],
                "client_request_id": f"scale-200-{fmt}",
            },
        )
        assert dup.status_code == 201
        assert dup.json()["id"] == rep["id"]

        dl = client.get(f"/api/v1/reports/{rep['id']}/download", headers=fixture["admin_hdrs"])
        assert dl.status_code == 200
        if fmt == "pdf":
            doc = fitz.open(stream=dl.content, filetype="pdf")
            text = "\n".join(doc[i].get_text() for i in range(len(doc)))
            assert "02. Site-Wise Performance" in text
            assert "Complete Inspection Registry (200)" in text
            assert "Appendix A. AI Detection Log (1200)" in text
            assert "continued in Appendix" in text
            doc.close()
        elif fmt == "xlsx":
            wb = load_workbook(BytesIO(dl.content))
            assert "Site-Wise Summary" in wb.sheetnames
            assert "Detection Analytics" in wb.sheetnames
            assert wb["Site-Wise Summary"].max_row == 11  # 1 header + 10 sites
            assert wb["Inspections (By Site)"].max_row == 201  # 1 header + 200 inspections
        else:
            parsed = json.loads(dl.content.decode("utf-8"))
            assert len(parsed["site_summaries"]) == 10
            assert len(parsed["inspections"]) == 200
            assert len(parsed["detections"]) == 1200

    # Rival company must still be isolated (`403` on company_id, empty in history)
    rival_block = client.post(
        "/api/v1/reports/preview",
        headers=fixture["rival_hdrs"],
        json={"report_kind": "comprehensive", "format": "json", "scope": "company", "company_id": fixture["company_id"]},
    )
    assert rival_block.status_code == 403


def test_multi_site_subset_multi_inspection_async_job_retry_and_history_filters(client: TestClient):
    """Verify site_ids[], inspection_ids[], async_mode, failed retry, and server-side history search/filter/sort."""
    fixture = _seed_multi_site_scale_fixture(num_sites=3, total_inspections=6, detections_per_insp=2)

    # 1. Multi-site selection (2 of 3 sites -> 4 inspections)
    prev_sites = client.post(
        "/api/v1/reports/preview",
        headers=fixture["admin_hdrs"],
        json={
            "report_kind": "comprehensive",
            "format": "json",
            "scope": "site",
            "site_ids": fixture["site_ids"][:2],
        },
    )
    assert prev_sites.status_code == 200
    assert prev_sites.json()["included_sites_count"] == 2
    assert prev_sites.json()["inspections_count"] == 4

    # 2. Multi-inspection selection (3 specific inspections)
    prev_insps = client.post(
        "/api/v1/reports/preview",
        headers=fixture["admin_hdrs"],
        json={
            "report_kind": "inspection",
            "format": "json",
            "scope": "inspection",
            "inspection_ids": fixture["insp_ids"][:3],
        },
    )
    assert prev_insps.status_code == 200
    assert prev_insps.json()["inspections_count"] == 3

    # 3. Async background generation (`async_mode=True`) completes via FastAPI BackgroundTasks
    async_res = client.post(
        "/api/v1/reports/generate-advanced",
        headers=fixture["admin_hdrs"],
        json={
            "report_kind": "compliance_findings",
            "format": "json",
            "scope": "site",
            "site_ids": fixture["site_ids"][:2],
            "async_mode": True,
        },
    )
    assert async_res.status_code == 201, async_res.text
    rep_id = async_res.json()["id"]
    assert async_res.json()["job_id"] is not None

    detail_res = client.get(f"/api/v1/reports/{rep_id}", headers=fixture["admin_hdrs"])
    assert detail_res.status_code == 200
    assert detail_res.json()["status"] == "completed"

    # 4. Retry endpoint on an eligible failed report
    db = SessionLocal()
    try:
        row = db.query(Report).filter(Report.id == uuid.UUID(rep_id)).first()
        row.status = "failed"
        db.commit()
    finally:
        db.close()

    retried = client.post(f"/api/v1/reports/{rep_id}/retry", headers=fixture["admin_hdrs"])
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "completed"

    # 5. History search, filter, sort & pagination
    hist = client.get(
        "/api/v1/reports?format=json&status=completed&report_kind=compliance_findings&sort_by=created_at&sort_dir=desc&limit=5&offset=0",
        headers=fixture["admin_hdrs"],
    )
    assert hist.status_code == 200
    assert hist.json()["total"] >= 1
