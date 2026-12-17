"""Tests 1-9 validating SiteSense consolidated report data accuracy, reconciliation, and 12-section PDF output."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import uuid

import fitz
from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review, Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Job, Media
from app.models.knowledge_compliance import Finding, Policy, Rule
from app.models.users_sites import Company, Site, User


def _make_org(db, name_prefix: str):
    sfx = uuid.uuid4().hex[:6]
    co = Company(id=uuid.uuid4(), name=f"{name_prefix} {sfx}", code=f"{name_prefix[:3].upper()}{sfx}")
    db.add(co)
    db.flush()
    admin = User(
        email=f"audit_{sfx}@example.com",
        first_name="Audit",
        last_name="Admin",
        role="admin",
        company_id=co.id,
        company_name=co.name,
        password_hash=hash_password("SiteSense@2026"),
    )
    db.add(admin)
    db.flush()
    hdrs = {"Authorization": f"Bearer {create_access_token(str(admin.id), admin.email, 'admin')}"}
    return co, admin, hdrs, sfx


def _create_rule(db, company_id, name: str, policy_ref: str, severity: str = "high"):
    pol = Policy(title=f"Policy {policy_ref}", version="v1.0", source_file=f"policies/{policy_ref}.pdf", company_id=company_id)
    db.add(pol)
    db.flush()
    rule = Rule(
        name=name,
        description=f"Enforce {name}",
        rule_type="ppe",
        parameters={"required": ["helmet"]},
        policy_ref=policy_ref,
        severity=severity,
        policy_id=pol.id,
    )
    db.add(rule)
    db.flush()
    return rule


def _generate_json_and_pdf(client: TestClient, hdrs: dict, body: dict):
    j_res = client.post("/api/v1/reports/generate-advanced", headers=hdrs, json={**body, "format": "json"})
    assert j_res.status_code == 201, j_res.text
    j_dl = client.get(f"/api/v1/reports/{j_res.json()['id']}/download", headers=hdrs)
    assert j_dl.status_code == 200
    payload = json.loads(j_dl.content.decode("utf-8"))

    p_res = client.post("/api/v1/reports/generate-advanced", headers=hdrs, json={**body, "format": "pdf"})
    assert p_res.status_code == 201, p_res.text
    p_dl = client.get(f"/api/v1/reports/{p_res.json()['id']}/download", headers=hdrs)
    assert p_dl.status_code == 200
    doc = fitz.open(stream=p_dl.content, filetype="pdf")
    pdf_text = "\n".join(doc[i].get_text() for i in range(len(doc)))
    page_count = len(doc)
    doc.close()
    return payload, pdf_text, page_count


def test_1_single_site_single_inspection(client: TestClient):
    """Test 1: Single site, single inspection returns exact totals and PASS/(PASS+FAIL) compliance %."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "SingleCo")
        site = Site(name=f"Single Site {sfx}", type="warehouse", city="Pune", company_id=co.id)
        db.add(site)
        db.flush()
        rule = _create_rule(db, co.id, f"Rule {sfx}", "SOP-1.1", "high")
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Single Audit")
        db.add(insp)
        db.flush()
        f1 = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="pass", severity="low", evidence_ids=[])
        f2 = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="high", evidence_ids=[])
        db.add_all([f1, f2])
        db.flush()
        db.add(Review(item_type="finding", item_id=f2.id, inspection_id=insp.id, site_id=site.id, reviewer_id=admin.id, original_value={"status": "fail"}, action="corrected"))
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    payload, pdf_text, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "inspection", "inspection_id": insp_id}
    )
    es = payload["executive_summary"]
    assert es["total_inspections"] == 1
    assert es["completed_inspections"] == 1
    assert es["passed_findings"] == 1
    assert es["confirmed_violations"] == 1
    assert es["overall_compliance_pct"] == 50.0
    assert payload["reconciliation"]["passed"] is True
    assert f"Single Site {sfx}" in pdf_text
    assert "Single Audit" in pdf_text


def test_2_multiple_sites_multiple_inspections_reconcile_and_single_company_summary(client: TestClient):
    """Test 2: Company totals reconcile with site totals, inspections nest under sites, and executive summary appears once."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "MultiCo")
        s1 = Site(name=f"North Site {sfx}", type="warehouse", city="Austin", company_id=co.id)
        s2 = Site(name=f"South Site {sfx}", type="construction", city="Dallas", company_id=co.id)
        db.add_all([s1, s2])
        db.flush()
        rule = _create_rule(db, co.id, f"Multi Rule {sfx}", "SOP-2.0")
        for idx, s in enumerate([s1, s1, s2]):
            i = Inspection(site_id=s.id, user_id=admin.id, status="completed", summary=f"SiteInsp-{idx}-{s.name}")
            db.add(i)
            db.flush()
            db.add(Finding(inspection_id=i.id, site_id=s.id, rule_id=rule.id, status="pass" if idx != 2 else "fail", severity="high", evidence_ids=[]))
        db.commit()
        co_id = str(co.id)
    finally:
        db.close()

    payload, pdf_text, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "company", "company_id": co_id}
    )
    es = payload["executive_summary"]
    sites = payload["site_summaries"]
    assert es["sites_covered"] == 2
    assert es["total_inspections"] == sum(s["total_inspections"] for s in sites) == 3
    assert len(payload["inspections_by_site"]) == 2
    assert payload["reconciliation"]["passed"] is True
    # Company Executive Summary section appears ONCE (not repeated per inspection)
    assert pdf_text.count("01. Executive Summary") == 1
    assert pdf_text.count("02. Site-Wise Performance") == 1


def test_3_mixed_inspection_statuses_independent_of_failed_media_job(client: TestClient):
    """Test 3: Completed, pending, in_progress, failed inspections count accurately; failed job does NOT mark completed inspection failed."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "StatusCo")
        site = Site(name=f"Status Site {sfx}", type="warehouse", city="Boston", company_id=co.id)
        db.add(site)
        db.flush()
        i_comp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Done with Failed Job")
        i_pend = Inspection(site_id=site.id, user_id=admin.id, status="pending", summary="Pending Insp")
        i_prog = Inspection(site_id=site.id, user_id=admin.id, status="in_progress", summary="InProgress Insp")
        i_fail = Inspection(site_id=site.id, user_id=admin.id, status="failed", summary="Failed Insp")
        db.add_all([i_comp, i_pend, i_prog, i_fail])
        db.flush()
        db.add(Job(inspection_id=i_comp.id, site_id=site.id, job_type="inspection_ingestion", status="failed", error_message="OCR worker timeout"))
        db.commit()
        site_id = str(site.id)
    finally:
        db.close()

    payload, _, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "site", "site_id": site_id}
    )
    es = payload["executive_summary"]
    s0 = payload["site_summaries"][0]
    assert es["total_inspections"] == 4
    assert es["completed_inspections"] == s0["completed_inspections"] == 1
    assert es["pending_inspections"] == s0["pending_inspections"] == 1
    assert es["in_progress_inspections"] == s0["in_progress_inspections"] == 1
    assert es["failed_inspections"] == s0["failed_inspections"] == 1
    assert es["failed_jobs_count"] == 1
    assert payload["reconciliation"]["passed"] is True


def test_4_mixed_findings_confirmed_vs_unverified_and_review_excluded_compliance(client: TestClient):
    """Test 4: PASS/(PASS+FAIL) excludes REVIEW; unverified FAIL is NOT counted in confirmed_violations."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "FindingCo")
        site = Site(name=f"Finding Site {sfx}", type="warehouse", city="Denver", company_id=co.id)
        db.add(site)
        db.flush()
        rule = _create_rule(db, co.id, f"Finding Rule {sfx}", "SOP-4.1")
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Mixed Findings")
        db.add(insp)
        db.flush()

        f_pass = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="pass", severity="low", evidence_ids=[])
        f_fail_verified = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="critical", title="Verified Crit", evidence_ids=[])
        f_fail_unverified = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="high", title="Unverified High", evidence_ids=[])
        f_review = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="review", severity="medium", title="Review Item", evidence_ids=[])
        db.add_all([f_pass, f_fail_verified, f_fail_unverified, f_review])
        db.flush()
        db.add(Review(item_type="finding", item_id=f_fail_verified.id, inspection_id=insp.id, site_id=site.id, reviewer_id=admin.id, original_value={"status": "fail"}, action="corrected"))
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    payload, pdf_text, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "inspection", "inspection_id": insp_id}
    )
    es = payload["executive_summary"]
    cf = payload["compliance_findings_summary"]
    assert es["passed_findings"] == 1
    assert es["fail_checks"] == 2
    assert es["review_findings"] == 1
    # 1 PASS / (1 PASS + 2 FAIL) = 33.3% (REVIEW excluded!)
    assert es["overall_compliance_pct"] == 33.3
    assert es["confirmed_violations"] == 1
    assert es["unverified_potential_violations"] == 1
    assert cf["severity_confirmed_violations"] == {"Critical": 1, "High": 0, "Medium": 0, "Low": 0}
    assert cf["severity_unverified_violations"] == {"Critical": 0, "High": 1, "Medium": 0, "Low": 0}
    assert cf["severity_all_findings"] == {"Critical": 1, "High": 1, "Medium": 1, "Low": 1}
    assert payload["reconciliation"]["passed"] is True
    assert "Unverified potential violations" in pdf_text


def test_5_detection_linked_to_multiple_findings_not_double_counted(client: TestClient):
    """Test 5: One detection referenced by multiple findings & media counts once in detection analytics."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "DedupCo")
        site = Site(name=f"Dedup Site {sfx}", type="warehouse", city="Seattle", company_id=co.id)
        db.add(site)
        db.flush()
        r1 = _create_rule(db, co.id, f"Rule A {sfx}", "SOP-5.1")
        r2 = _create_rule(db, co.id, f"Rule B {sfx}", "SOP-5.2")
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Dedup Test")
        db.add(insp)
        db.flush()
        med = Media(inspection_id=insp.id, site_id=site.id, uploaded_by=admin.id, type="image", path="inspections/d.jpg", filename="d.jpg")
        db.add(med)
        db.flush()
        det = Detection(media_id=med.id, site_id=site.id, class_name="no_helmet", confidence=0.82, zone="Zone A")
        db.add(det)
        db.flush()
        db.add(Finding(inspection_id=insp.id, site_id=site.id, rule_id=r1.id, media_id=med.id, status="fail", severity="high", evidence_ids=[str(det.id)]))
        db.add(Finding(inspection_id=insp.id, site_id=site.id, rule_id=r2.id, media_id=med.id, status="pass", severity="low", evidence_ids=[str(det.id)]))
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    payload, _, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "inspection", "inspection_id": insp_id}
    )
    assert payload["detection_analytics"]["total_detections"] == 1
    assert payload["executive_summary"]["total_ai_detections"] == 1
    assert payload["executive_summary"]["total_unique_findings"] == 2
    assert payload["reconciliation"]["passed"] is True


def test_6_corrective_actions_cutoff_overdue_and_missing_ticket_critical_high(client: TestClient):
    """Test 6: Approved tickets are NOT closed; overdue respects cutoff; missing tickets leave Crit/High confirmed violations unresolved."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "ActionCo")
        site = Site(name=f"Action Site {sfx}", type="construction", city="Chicago", company_id=co.id)
        db.add(site)
        db.flush()
        rule = _create_rule(db, co.id, f"Crit Rule {sfx}", "SOP-6.1", "critical")
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Actions Audit")
        db.add(insp)
        db.flush()
        # 2 confirmed critical violations: one with an 'approved' (still open!) overdue ticket, one with NO ticket at all
        f_crit_approved_tck = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="critical", evidence_ids=[])
        f_crit_no_tck = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="critical", evidence_ids=[])
        f_high_closed_tck = Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="high", evidence_ids=[])
        db.add_all([f_crit_approved_tck, f_crit_no_tck, f_high_closed_tck])
        db.flush()
        for f in (f_crit_approved_tck, f_crit_no_tck, f_high_closed_tck):
            db.add(Review(item_type="finding", item_id=f.id, inspection_id=insp.id, site_id=site.id, reviewer_id=admin.id, original_value={"status": "fail"}, action="corrected"))

        now = datetime.now(timezone.utc)
        db.add(Ticket(finding_id=f_crit_approved_tck.id, inspection_id=insp.id, site_id=site.id, status="approved", approved_by=admin.id, due_date=now - timedelta(days=2), title="Overdue Approved"))
        db.add(Ticket(finding_id=f_high_closed_tck.id, inspection_id=insp.id, site_id=site.id, status="resolved", approved_by=admin.id, due_date=now - timedelta(days=1), title="Closed Ticket"))
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    payload, _, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "inspection", "inspection_id": insp_id}
    )
    ca = payload["corrective_actions_summary"]
    assert ca["total"] == 2
    assert ca["open"] == 1  # 'approved' is open, NOT completed!
    assert ca["completed"] == 1
    assert ca["overdue"] == 1
    assert ca["unassigned"] == 2
    # Both critical violations (1 approved-open ticket + 1 missing ticket!) must stay unresolved!
    assert ca["unresolved_critical_high_count"] == 2
    assert any(u["ticket_status"] == "missing_corrective_action" for u in ca["unresolved_critical_high"])
    assert payload["reconciliation"]["passed"] is True


def test_7_missing_evidence_file_warning_and_no_crash(client: TestClient):
    """Test 7: Missing image file emits 'Evidence image unavailable' warning and renders clean PDF."""
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "MissingEvCo")
        site = Site(name=f"Missing Ev Site {sfx}", type="warehouse", city="Miami", company_id=co.id)
        db.add(site)
        db.flush()
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Missing File Insp")
        db.add(insp)
        db.flush()
        db.add(Media(inspection_id=insp.id, site_id=site.id, uploaded_by=admin.id, type="image", path="inspections/does_not_exist.jpg", filename="missing_ev.jpg"))
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    payload, pdf_text, page_count = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "inspection", "inspection_id": insp_id}
    )
    assert page_count >= 1
    assert payload["media_summary"]["missing_or_unavailable"] == 1
    assert any("evidence image unavailable" in w.lower() for w in payload["warnings"])
    assert "Evidence image unavailable" in pdf_text


def test_8_empty_data_produces_na_compliance_and_zero_reconciliation_errors(client: TestClient):
    """Test 8: Empty site with no inspections/findings displays N/A compliance instead of 0% or 100%."""
    db = SessionLocal()
    try:
        co, _admin, hdrs, sfx = _make_org(db, "EmptyCo")
        site = Site(name=f"Empty Site {sfx}", type="warehouse", city="Phoenix", company_id=co.id)
        db.add(site)
        db.commit()
        site_id = str(site.id)
    finally:
        db.close()

    payload, pdf_text, _ = _generate_json_and_pdf(
        client, hdrs, {"report_kind": "comprehensive", "scope": "site", "site_id": site_id}
    )
    es = payload["executive_summary"]
    assert es["total_inspections"] == 0
    assert es["overall_compliance_pct"] is None
    assert es["overall_compliance_display"] == "N/A"
    assert payload["reconciliation"]["passed"] is True
    assert "N/A" in pdf_text


def test_9_large_multi_site_report_12_sections_pagination_and_real_evidence(client: TestClient):
    """Test 9: Multiple sites, inspections, detections, and real image render clean paginated 12-section PDF."""
    settings = get_settings()
    storage_root = Path(settings.MEDIA_STORAGE_PATH)
    storage_root.mkdir(parents=True, exist_ok=True)
    created_files: list[Path] = []
    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "LargePdfCo")
        sites = [
            Site(name=f"Plant {k} {sfx}", type="warehouse", city=f"City{k}", company_id=co.id)
            for k in range(1, 4)
        ]
        db.add_all(sites)
        db.flush()
        rule = _create_rule(db, co.id, f"Plant PPE {sfx}", "SOP-9.1", "high")

        rel = f"inspections/test9_{sfx}.jpg"
        abs_img = storage_root / rel
        abs_img.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 80), color=(40, 110, 190)).save(abs_img, format="JPEG")
        created_files.append(abs_img)

        for idx in range(12):
            s = sites[idx % 3]
            insp = Inspection(site_id=s.id, user_id=admin.id, status="completed", summary=f"Walkthrough {idx+1}")
            db.add(insp)
            db.flush()
            med = Media(inspection_id=insp.id, site_id=s.id, uploaded_by=admin.id, type="image", path=rel, filename=f"ev_{idx}.jpg")
            db.add(med)
            db.flush()
            dets = [
                Detection(media_id=med.id, site_id=s.id, class_name="person", confidence=0.88, zone=f"Z{(idx%2)+1}")
                for _ in range(4)
            ]
            db.add_all(dets)
            db.flush()
            f = Finding(inspection_id=insp.id, site_id=s.id, rule_id=rule.id, media_id=med.id, status="fail" if idx % 2 else "pass", severity="high" if idx % 2 else "low", evidence_ids=[str(dets[0].id)])
            db.add(f)
            db.flush()
            if idx % 2:
                db.add(Review(item_type="finding", item_id=f.id, inspection_id=insp.id, site_id=s.id, reviewer_id=admin.id, original_value={"status": "fail"}, action="corrected"))
        db.commit()
        co_id = str(co.id)
    finally:
        db.close()

    try:
        payload, pdf_text, page_count = _generate_json_and_pdf(
            client, hdrs, {"report_kind": "comprehensive", "scope": "company", "company_id": co_id, "include_appendix": True}
        )
        assert page_count >= 2
        assert payload["reconciliation"]["passed"] is True
        for heading in (
            "01. Executive Summary",
            "02. Site-Wise Performance",
            "03. Inspection-Wise Details",
            "04. Policy and Rule Compliance",
            "05. AI Detection Analytics",
            "06. Findings and Violations",
            "07. Corrective Action Tracking",
            "08. Visual Evidence Register",
            "09. Audit Conclusion",
            "Appendix A. AI Detection Log (48)",
            "Appendix B. Data-quality notes",
            "Appendix C. Metric definitions",
        ):
            assert heading in pdf_text
        assert f"Page 1 of {page_count}" in pdf_text
    finally:
        for p in created_files:
            p.unlink(missing_ok=True)


def test_10_cross_host_inline_preview_fallback_embeds_image_without_local_disk_or_minio(client: TestClient):
    """Test 10: Cross-host uploads with inline_preview_jpeg_b64 in DB embed into Section 08 PDF even without local file or MinIO."""
    import base64
    from io import BytesIO

    buf = BytesIO()
    Image.new("RGB", (180, 120), color=(35, 130, 80)).save(buf, format="JPEG")
    inline_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    db = SessionLocal()
    try:
        co, admin, hdrs, sfx = _make_org(db, "CrossHostCo")
        site = Site(name=f"Mobile Field Site {sfx}", type="construction", city="Pune", company_id=co.id)
        db.add(site)
        db.flush()
        insp = Inspection(site_id=site.id, user_id=admin.id, status="completed", summary="Mobile Cross-Host Upload")
        db.add(insp)
        db.flush()
        db.add(
            Media(
                inspection_id=insp.id,
                site_id=site.id,
                uploaded_by=admin.id,
                type="image",
                path=f"inspections/{insp.id}/remote_desktop_only_{sfx}.jpg",
                filename=f"mobile_capture_{sfx}.jpg",
                metadata_json={"inline_preview_jpeg_b64": inline_b64, "storage_backend": "minio"},
            )
        )
        db.commit()
        insp_id = str(insp.id)
    finally:
        db.close()

    p_res = client.post(
        "/api/v1/reports/generate-advanced",
        headers=hdrs,
        json={"report_kind": "comprehensive", "format": "pdf", "scope": "inspection", "inspection_id": insp_id},
    )
    assert p_res.status_code == 201, p_res.text
    p_dl = client.get(f"/api/v1/reports/{p_res.json()['id']}/download", headers=hdrs)
    assert p_dl.status_code == 200
    doc = fitz.open(stream=p_dl.content, filetype="pdf")
    total_imgs = sum(len(doc[i].get_images()) for i in range(len(doc)))
    full_txt = "\n".join(doc[i].get_text() for i in range(len(doc)))
    doc.close()

    assert total_imgs >= 1
    assert "Inspection evidence gallery (1 embedded)" in full_txt
    assert f"mobile_capture_{sfx}.jpg" in full_txt
    assert "Evidence image unavailable" not in full_txt
