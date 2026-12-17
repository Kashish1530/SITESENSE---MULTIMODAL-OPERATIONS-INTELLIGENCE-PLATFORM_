"""End-to-end tests for period-based PDF compliance reports (1d/7d/15d/30d/90d) and RBAC."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import uuid

import fitz
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_application
from app.models.agent_review import Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Policy, Rule
from app.models.users_sites import Company, Site, User
from app.services.login_rate_limiter import LoginRateLimiter, get_login_rate_limiter
from app.services.storage_service import storage_service


def _seed_period_report_world(db, tmp_path):
    pw = hash_password("ReportPass123!")
    comp_a = Company(name="Apex Warehousing", code="APX")
    comp_b = Company(name="Other Logistics", code="OTL")
    db.add_all([comp_a, comp_b])
    db.flush()

    site_a = Site(
        name="Apex North Hub",
        type="warehouse",
        city="Pune",
        state="Maharashtra",
        country="India",
        company_id=comp_a.id,
        supervisor_name="Priya Supervisor",
        active=True,
    )
    site_b = Site(
        name="Other Yard",
        type="warehouse",
        city="Mumbai",
        company_id=comp_b.id,
        active=True,
    )
    db.add_all([site_a, site_b])
    db.flush()

    admin_a = User(
        first_name="A", last_name="Admin", email="rep.admin@apex.test",
        role="admin", company_id=comp_a.id, password_hash=pw, is_active=True,
    )
    manager_a = User(
        first_name="M", last_name="Manager", email="rep.manager@apex.test",
        role="manager", company_id=comp_a.id, site_id=site_a.id, password_hash=pw, is_active=True,
    )
    sup_a = User(
        first_name="Priya", last_name="Supervisor", email="rep.sup@apex.test",
        role="supervisor", company_id=comp_a.id, site_id=site_a.id,
        supervision="Priya Supervisor", password_hash=pw, is_active=True,
    )
    field_a = User(
        first_name="F", last_name="Field", email="rep.field@apex.test",
        role="field", company_id=comp_a.id, site_id=site_a.id, password_hash=pw, is_active=True,
    )
    admin_b = User(
        first_name="B", last_name="Admin", email="rep.admin@other.test",
        role="admin", company_id=comp_b.id, password_hash=pw, is_active=True,
    )
    db.add_all([admin_a, manager_a, sup_a, field_a, admin_b])
    db.flush()

    policy = Policy(
        title="Warehouse PPE SOP", version="v1.0", source_file="whp_001.pdf", company_id=comp_a.id
    )
    db.add(policy)
    db.flush()
    rule_helmet = Rule(
        name="Mandatory Hardhat Rule",
        description="Workers must wear safety helmets.",
        rule_type="required_object",
        parameters={"required": "safety_helmet"},
        policy_ref="WHP-001 Clause 2.1",
        severity="high",
        policy_id=policy.id,
    )
    rule_walkway = Rule(
        name="Clear Emergency Walkway",
        description="No pallets blocking aisles.",
        rule_type="clear_zone",
        parameters={"forbidden": "pallet"},
        policy_ref="WHP-004 Clause 4.2",
        severity="medium",
        policy_id=policy.id,
    )
    db.add_all([rule_helmet, rule_walkway])
    db.flush()

    now_utc = datetime.now(timezone.utc)
    recent_dt = now_utc - timedelta(hours=4)
    old_dt = now_utc - timedelta(days=20)

    # Recent inspection (inside 1d, 7d, 15d, 30d, 90d)
    insp_recent = Inspection(
        site_id=site_a.id, user_id=sup_a.id, status="completed", pass_rate=50.0, created_at=recent_dt
    )
    # Historical inspection (outside 1d and 15d, inside 30d and 90d)
    insp_old = Inspection(
        site_id=site_a.id, user_id=sup_a.id, status="completed", pass_rate=100.0, created_at=old_dt
    )
    db.add_all([insp_recent, insp_old])
    db.flush()

    img_rel = "inspections/recent_bay.jpg"
    img_abs = tmp_path / img_rel
    img_abs.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color=(180, 90, 40)).save(img_abs)

    med_recent = Media(
        inspection_id=insp_recent.id,
        site_id=site_a.id,
        uploaded_by=sup_a.id,
        source="inspections",
        type="image",
        path=img_rel,
        filename="recent_bay.jpg",
        mime_type="image/jpeg",
        file_size_bytes=img_abs.stat().st_size,
        created_at=recent_dt,
    )
    med_old = Media(
        inspection_id=insp_old.id,
        site_id=site_a.id,
        uploaded_by=sup_a.id,
        source="inspections",
        type="image",
        path="inspections/old_bay.jpg",
        filename="old_bay.jpg",
        mime_type="image/jpeg",
        file_size_bytes=200,
        created_at=old_dt,
    )
    db.add_all([med_recent, med_old])
    video_old = Media(
        inspection_id=insp_old.id,
        site_id=site_a.id,
        uploaded_by=sup_a.id,
        source="inspections",
        type="video",
        path="inspections/old_walkthrough.mp4",
        filename="old_walkthrough.mp4",
        mime_type="video/mp4",
        file_size_bytes=400,
        created_at=old_dt,
    )
    db.add(video_old)
    db.flush()

    d1 = Detection(
        media_id=med_recent.id,
        site_id=site_a.id,
        user_id=sup_a.id,
        class_name="person",
        confidence=0.92,
        bounding_box=[10.0, 20.0, 120.0, 260.0],
        zone="Loading Bay A",
        frame_no=0,
        summary="Detected 2 objects (1 person (conf 0.92), 1 pallet (conf 0.88)) in Loading Bay A.",
        created_at=recent_dt,
    )
    d2 = Detection(
        media_id=med_recent.id,
        site_id=site_a.id,
        user_id=sup_a.id,
        class_name="pallet",
        confidence=0.88,
        bounding_box=[130.0, 40.0, 220.0, 180.0],
        zone="Loading Bay A",
        frame_no=0,
        summary="Detected 2 objects (1 person (conf 0.92), 1 pallet (conf 0.88)) in Loading Bay A.",
        created_at=recent_dt,
    )
    d_old = Detection(
        media_id=med_old.id,
        site_id=site_a.id,
        user_id=sup_a.id,
        class_name="safety_helmet",
        confidence=0.95,
        bounding_box=[15.0, 15.0, 45.0, 45.0],
        zone="Packing Zone",
        frame_no=0,
        summary="Detected 1 object (1 safety helmet (conf 0.95)) in Packing Zone.",
        created_at=old_dt,
    )
    db.add_all([d1, d2, d_old])
    db.flush()

    f_fail = Finding(
        inspection_id=insp_recent.id,
        site_id=site_a.id,
        rule_id=rule_helmet.id,
        media_id=med_recent.id,
        status="fail",
        severity="high",
        title="Missing Hardhat Violation",
        reasoning="Person detected in Loading Bay A without safety helmet.",
        evidence_ids=[str(d1.id)],
        created_at=recent_dt,
    )
    f_pass_old = Finding(
        inspection_id=insp_old.id,
        site_id=site_a.id,
        rule_id=rule_walkway.id,
        media_id=med_old.id,
        status="pass",
        severity="low",
        title="Walkway Clear Check",
        reasoning="Packing Zone walkway verified clear.",
        evidence_ids=[str(d_old.id)],
        created_at=old_dt,
    )
    db.add_all([f_fail, f_pass_old])
    db.flush()

    # Chat uses synthetic inspection rows to anchor attachments. They must
    # never appear in inspection reports or period counts.
    chat_inspection = Inspection(
        site_id=site_a.id,
        user_id=sup_a.id,
        status="processing",
        summary=f"Chat Session {uuid.uuid4()}",
        created_at=recent_dt,
    )
    db.add(chat_inspection)
    db.flush()
    chat_media = Media(
        inspection_id=chat_inspection.id,
        site_id=site_a.id,
        uploaded_by=sup_a.id,
        source="chat_messages",
        type="image",
        path="chat/session-photo.jpg",
        filename="session-photo.jpg",
        mime_type="image/jpeg",
        file_size_bytes=100,
        created_at=recent_dt,
    )
    db.add(chat_media)
    db.flush()
    chat_detection = Detection(
        media_id=chat_media.id,
        site_id=site_a.id,
        user_id=sup_a.id,
        class_name="chat_only_detection",
        confidence=0.99,
        bounding_box=[1.0, 2.0, 3.0, 4.0],
        created_at=recent_dt,
    )
    db.add(chat_detection)
    db.flush()
    db.add(Finding(
        inspection_id=chat_inspection.id,
        site_id=site_a.id,
        rule_id=rule_helmet.id,
        media_id=chat_media.id,
        status="fail",
        severity="critical",
        title="Chat-only test finding",
        evidence_ids=[str(chat_detection.id)],
        created_at=recent_dt,
    ))

    t1 = Ticket(
        finding_id=f_fail.id,
        inspection_id=insp_recent.id,
        title="Issue Hardhat in Loading Bay A",
        description="Immediate supervisor follow-up needed.",
        priority="high",
        status="proposed",
        proposed_by_agent=True,
        created_by=sup_a.id,
        created_at=recent_dt,
    )
    db.add(t1)
    db.commit()

    return {
        "site_a_id": str(site_a.id),
        "site_b_id": str(site_b.id),
        "chat_inspection_id": str(chat_inspection.id),
        "user_ids": {
            "admin": str(admin_a.id),
            "manager": str(manager_a.id),
            "supervisor": str(sup_a.id),
            "field": str(field_a.id),
            "other_admin": str(admin_b.id),
        },
        "emails": {
            "admin": "rep.admin@apex.test",
            "manager": "rep.manager@apex.test",
            "supervisor": "rep.sup@apex.test",
            "field": "rep.field@apex.test",
            "other_admin": "rep.admin@other.test",
        },
        "pw": "ReportPass123!",
    }


def test_period_pdf_report_rbac_windows_and_combined_sections(tmp_path, monkeypatch):
    from app.config.settings import get_settings

    monkeypatch.setattr(storage_service, "base_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "MEDIA_STORAGE_PATH", str(tmp_path))

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        seeded = _seed_period_report_world(db, tmp_path)

    app = create_application()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    limiter = LoginRateLimiter(
        None,
        max_ip_attempts=1000,
        max_account_attempts=1000,
        window_seconds=60,
        allow_dev_fallback=True,
    )
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter

    def _login_headers(client, email):
        tok = client.post(
            "/api/v1/auth/login",
            json={"identifier": email, "password": seeded["pw"]},
        ).json()["access_token"]
        return {"Authorization": f"Bearer {tok}"}

    with TestClient(app) as client:
        admin_h = _login_headers(client, seeded["emails"]["admin"])
        mgr_h = _login_headers(client, seeded["emails"]["manager"])
        sup_h = _login_headers(client, seeded["emails"]["supervisor"])
        fld_h = _login_headers(client, seeded["emails"]["field"])
        other_h = _login_headers(client, seeded["emails"]["other_admin"])

        listed_inspections = client.get("/api/v1/inspections", headers=sup_h)
        assert listed_inspections.status_code == 200, listed_inspections.text
        assert listed_inspections.json()["total"] == 2
        assert all(not (row.get("summary") or "").startswith("Chat Session ") for row in listed_inspections.json()["items"])
        chat_report = client.post(
            "/api/v1/reports/generate",
            headers=sup_h,
            json={"inspection_id": seeded["chat_inspection_id"], "format": "pdf"},
        )
        assert chat_report.status_code == 404, chat_report.text

        # 1. Field user MUST be forbidden (403)
        r_fld = client.post(
            "/api/v1/reports/generate-period",
            headers=fld_h,
            json={"period": "7d", "format": "pdf"},
        )
        assert r_fld.status_code == 403

        # 2. Invalid period must return 422 validation error
        r_bad = client.post(
            "/api/v1/reports/generate-period",
            headers=admin_h,
            json={"period": "100d", "format": "pdf"},
        )
        assert r_bad.status_code == 422

        # 3. 1-day period as Supervisor includes ONLY recent inspection (1 inspection, 1 finding, 2 detections, 1 media, 1 ticket)
        r_1d = client.post(
            "/api/v1/reports/generate-period",
            headers=sup_h,
            json={"period": "1d", "site_id": seeded["site_a_id"], "format": "pdf"},
        )
        assert r_1d.status_code == 201, r_1d.text
        d_1d = r_1d.json()
        assert d_1d["period"] == "1d"
        assert d_1d["metrics"]["inspections"] == 1
        assert d_1d["metrics"]["findings"] == 1
        assert d_1d["metrics"]["rules"] == 1
        assert d_1d["metrics"]["detections"] == 2
        assert d_1d["metrics"]["media"] == 1
        assert d_1d["metrics"]["tickets"] == 1

        # Download the generated PDF and inspect contents with PyMuPDF
        dl_1d = client.get(f"/api/v1/reports/{d_1d['id']}/download", headers=sup_h)
        assert dl_1d.status_code == 200
        assert dl_1d.headers["content-type"].startswith("application/pdf")
        doc = fitz.open(stream=BytesIO(dl_1d.content), filetype="pdf")
        full_pdf_text = "\n".join(pg.get_text("text") for pg in doc)
        doc.close()
        assert "Last 24 Hours (1 Day)" in full_pdf_text
        assert "Mandatory Hardhat Rule" in full_pdf_text
        assert "6. DETECTIONS SUMMARY & MEDIA INVENTORY" in full_pdf_text
        assert "7. REMEDIATION TICKETS" in full_pdf_text
        assert "Issue Hardhat in Loading Bay A" in full_pdf_text
        assert "5. EVIDENCE PHOTOGRAPHS & ANNOTATED FRAMES" in full_pdf_text

        # 4. All supported windows (1 week, 15 days, 1 month, 3 months) work for Manager/Admin
        monthly_report_id = None
        for label, expected_insps, expected_findings, expected_dets in [
            ("1 week", 1, 1, 2),
            ("15d", 1, 1, 2),
            ("1 month", 2, 2, 3),
            ("3 months", 2, 2, 3),
        ]:
            resp = client.post(
                "/api/v1/reports/generate-period",
                headers=mgr_h if label == "1 week" else admin_h,
                json={"period": label, "format": "pdf"},
            )
            assert resp.status_code == 201, resp.text
            m = resp.json()["metrics"]
            assert m["inspections"] == expected_insps
            assert m["findings"] == expected_findings
            assert m["detections"] == expected_dets
            if label == "1 month":
                monthly_report_id = resp.json()["id"]

        assert monthly_report_id is not None
        monthly_download = client.get(
            f"/api/v1/reports/{monthly_report_id}/download", headers=admin_h
        )
        assert monthly_download.status_code == 200, monthly_download.text
        monthly_pdf = fitz.open(stream=BytesIO(monthly_download.content), filetype="pdf")
        monthly_text = "\n".join(page.get_text("text") for page in monthly_pdf)
        monthly_pdf.close()
        assert "old_walkthrough.mp4" in monthly_text
        assert "Video evidence old_walkthrough.mp4" in monthly_text

        # 5. Cross-tenant isolation: Other company Admin gets 403 on Company A site or report
        r_cross = client.post(
            "/api/v1/reports/generate-period",
            headers=other_h,
            json={"period": "7d", "site_id": seeded["site_a_id"], "format": "pdf"},
        )
        assert r_cross.status_code == 403

        r_co_wide = client.post(
            "/api/v1/reports/generate-period",
            headers=admin_h,
            json={"period": "7d", "format": "pdf"},
        )
        assert r_co_wide.status_code == 201
        co_report_id = r_co_wide.json()["id"]
        assert client.get(f"/api/v1/reports/{co_report_id}/download", headers=other_h).status_code == 403
        assert client.get(f"/api/v1/reports/{co_report_id}/download", headers=fld_h).status_code == 403

        # 6. Filtering period report by user_id returns only that user's inspections & isolates cross-company users
        r_sup_only = client.post(
            "/api/v1/reports/generate-period",
            headers=admin_h,
            json={"period": "7d", "user_id": seeded["user_ids"]["supervisor"], "format": "json"},
        )
        assert r_sup_only.status_code == 201, r_sup_only.text
        assert r_sup_only.json()["metrics"]["inspections"] == 1
        assert r_sup_only.json()["metrics"]["user_id"] == seeded["user_ids"]["supervisor"]
        assert "Priya Supervisor" in (r_sup_only.json()["metrics"].get("inspector_name") or "")

        r_field_empty = client.post(
            "/api/v1/reports/generate-period",
            headers=admin_h,
            json={"period": "7d", "user_id": seeded["user_ids"]["field"], "format": "json"},
        )
        assert r_field_empty.status_code == 201, r_field_empty.text
        assert r_field_empty.json()["metrics"]["inspections"] == 0

        r_cross_user = client.post(
            "/api/v1/reports/generate-period",
            headers=admin_h,
            json={"period": "7d", "user_id": seeded["user_ids"]["other_admin"], "format": "json"},
        )
        assert r_cross_user.status_code == 403
