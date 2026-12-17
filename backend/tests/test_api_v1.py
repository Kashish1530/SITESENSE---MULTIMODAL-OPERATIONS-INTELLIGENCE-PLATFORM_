import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import AuditEvent
from app.models.users_sites import Company, Site, User


@pytest.fixture(scope="module")
def api_test_setup():
    """Seed test users, site, inspection, media, detection, rule, and finding."""
    session: Session = SessionLocal()
    default_pw = hash_password("SiteSense@2026")

    # Merged scoping is company-based: seed one company and bind users/site.
    company = session.query(Company).filter(Company.code == "APITEST").first()
    if not company:
        company = Company(name="API Test Corp", code="APITEST")
        session.add(company)
        session.flush()

    # 1. Users
    admin = session.query(User).filter(User.email == "api_admin@sitesense.io").first()
    manager = session.query(User).filter(User.email == "api_manager@sitesense.io").first()
    field_user = session.query(User).filter(User.email == "api_field@sitesense.io").first()

    if not admin:
        admin = User(name="API Admin", email="api_admin@sitesense.io", role="admin", password_hash=default_pw, company_id=company.id)
        session.add(admin)
    if not manager:
        manager = User(name="API Manager", email="api_manager@sitesense.io", role="manager", password_hash=default_pw, company_id=company.id)
        session.add(manager)
    if not field_user:
        field_user = User(name="API Field", email="api_field@sitesense.io", role="field", password_hash=default_pw, company_id=company.id)
        session.add(field_user)
    session.flush()

    # 2. Site
    site = Site(name="API Test Depot", type="warehouse", location="Depot 42, North Wing", company_id=company.id)
    session.add(site)
    session.flush()

    # 3. Assign site directly for field user
    field_user.site_id = site.id

    # 4. Rule
    rule = Rule(
        name="API Walkway Rule",
        description="Verify walkways are clear",
        rule_type="forbidden_object",
        parameters={"forbidden": ["pallet", "spill"]},
        policy_ref="Clause 4.1",
        severity="high",
    )
    session.add(rule)
    session.flush()

    # 5. Inspection
    inspection = Inspection(site_id=site.id, user_id=field_user.id, status="completed", summary="Weekly audit")
    session.add(inspection)
    session.flush()

    # 6. Media
    media = Media(
        inspection_id=inspection.id,
        type="image",
        path="/storage/test_img.jpg",
        filename="test_img.jpg",
    )
    session.add(media)
    session.flush()

    # 7. Detection
    detection = Detection(
        media_id=media.id,
        class_name="pallet",
        bbox=[50.0, 100.0, 200.0, 300.0],
        confidence=0.89,
        zone="Walkway A",
    )
    session.add(detection)
    session.flush()

    # 8. Finding
    finding = Finding(
        inspection_id=inspection.id,
        rule_id=rule.id,
        status="fail",
        evidence_ids=[str(detection.id)],
        reasoning="Pallet obstructing walkway in Zone A",
        severity="high",
    )
    session.add(finding)
    session.commit()

    context = {
        "admin_email": admin.email,
        "manager_email": manager.email,
        "field_email": field_user.email,
        "site_id": str(site.id),
        "inspection_id": str(inspection.id),
        "rule_id": str(rule.id),
        "finding_id": str(finding.id),
    }
    session.close()
    return context


def get_token(client: TestClient, email: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": "SiteSense@2026"})
    return res.json()["token"]


def test_list_and_get_sites(client: TestClient, api_test_setup):
    """Verify GET /api/v1/sites and GET /api/v1/sites/{id}."""
    token = get_token(client, api_test_setup["admin_email"])
    headers = {"Authorization": f"Bearer {token}"}

    # List
    res = client.get("/api/v1/sites", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert data["total"] >= 1

    # Detail
    site_id = api_test_setup["site_id"]
    detail_res = client.get(f"/api/v1/sites/{site_id}", headers=headers)
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["name"] == "API Test Depot"
    assert "total_inspections" in detail


def test_create_site_rbac(client: TestClient, api_test_setup):
    """Verify only Admin can create sites; Field user is refused (403)."""
    admin_token = get_token(client, api_test_setup["admin_email"])
    field_token = get_token(client, api_test_setup["field_email"])

    new_site_payload = {
        "name": f"New Warehouse {uuid.uuid4().hex[:6]}",
        "type": "warehouse",
        "location": "Sector 9",
    }

    # Field user attempt -> 403
    res_field = client.post(
        "/api/v1/sites",
        json=new_site_payload,
        headers={"Authorization": f"Bearer {field_token}"},
    )
    assert res_field.status_code == 403

    # Admin attempt -> 201 Created
    res_admin = client.post(
        "/api/v1/sites",
        json=new_site_payload,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_admin.status_code == 201
    assert res_admin.json()["name"] == new_site_payload["name"]


def test_inspections_crud_and_full_detail(client: TestClient, api_test_setup):
    """Verify full inspection detail contract:
    { inspection, media[], detections[], extractions[], findings[] }
    """
    field_token = get_token(client, api_test_setup["field_email"])
    headers = {"Authorization": f"Bearer {field_token}"}

    # 1. Create inspection
    create_res = client.post(
        "/api/v1/inspections",
        json={"site_id": api_test_setup["site_id"], "summary": "Morning Routine Inspection"},
        headers=headers,
    )
    assert create_res.status_code == 201
    created_id = create_res.json()["id"]

    # 2. List inspections
    list_res = client.get(f"/api/v1/inspections?site_id={api_test_setup['site_id']}", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] >= 1

    # 3. Get Full Inspection Detail (media + detections + extractions + findings)
    insp_id = api_test_setup["inspection_id"]
    detail_res = client.get(f"/api/v1/inspections/{insp_id}", headers=headers)
    assert detail_res.status_code == 200
    full_detail = detail_res.json()
    assert "inspection" in full_detail
    assert "media" in full_detail
    assert "detections" in full_detail
    assert "findings" in full_detail
    assert len(full_detail["media"]) >= 1
    assert len(full_detail["detections"]) >= 1
    assert len(full_detail["findings"]) >= 1
    assert full_detail["detections"][0]["class_name"] == "pallet"
    assert full_detail["findings"][0]["status"] == "fail"

    # 4. Delete inspection (RBAC: field -> 403, admin -> 200)
    admin_token = get_token(client, api_test_setup["admin_email"])
    assert client.delete(f"/api/v1/inspections/{created_id}", headers=headers).status_code == 403
    del_res = client.delete(
        f"/api/v1/inspections/{created_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert del_res.status_code == 200
    assert del_res.json()["success"] is True
    assert client.get(f"/api/v1/inspections/{created_id}", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 404


def test_rules_endpoints(client: TestClient, api_test_setup):
    """Verify GET and POST /api/v1/rules."""
    admin_token = get_token(client, api_test_setup["admin_email"])
    mgr_token = get_token(client, api_test_setup["manager_email"])

    # 1. Manager lists rules
    list_res = client.get("/api/v1/rules", headers={"Authorization": f"Bearer {mgr_token}"})
    assert list_res.status_code == 200
    assert list_res.json()["total"] >= 1

    # 2. Admin creates rule
    new_rule = {
        "name": f"Helmet Rule {uuid.uuid4().hex[:6]}",
        "description": "Hardhat mandatory beyond line",
        "rule_type": "required_object",
        "parameters": {"required_class": "safety_helmet"},
        "policy_ref": "Clause 2.4",
        "severity": "critical",
    }
    create_res = client.post(
        "/api/v1/rules",
        json=new_rule,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert create_res.status_code == 201
    assert create_res.json()["name"] == new_rule["name"]


def test_zones_endpoints(client: TestClient, api_test_setup):
    """Verify GET and POST /api/v1/zones."""
    admin_token = get_token(client, api_test_setup["admin_email"])
    headers = {"Authorization": f"Bearer {admin_token}"}
    site_id = api_test_setup["site_id"]

    # 1. Create zone
    zone_payload = {
        "site_id": site_id,
        "name": "Emergency Fire Exit Zone",
        "zone_type": "polygon",
        "coordinates": [[0, 0], [100, 0], [100, 100], [0, 100]],
        "applicable_classes": ["pallet", "debris"],
        "rules_config": {"clear_required": True},
    }
    create_res = client.post("/api/v1/zones", json=zone_payload, headers=headers)
    assert create_res.status_code == 201

    # 2. Retrieve site zones
    get_res = client.get(f"/api/v1/zones?site_id={site_id}", headers=headers)
    assert get_res.status_code == 200
    data = get_res.json()
    assert len(data["zones"]) >= 1
    assert data["zones"][0]["name"] == "Emergency Fire Exit Zone"


def test_tickets_creation_and_approval_workflow(client: TestClient, api_test_setup):
    """Verify Ticket creation and Manager approval gate."""
    mgr_token = get_token(client, api_test_setup["manager_email"])
    headers = {"Authorization": f"Bearer {mgr_token}"}
    finding_id = api_test_setup["finding_id"]

    # 1. Propose ticket (as if proposed by agent)
    ticket_payload = {
        "finding_id": finding_id,
        "title": "Clear Blocked Walkway",
        "description": "Pallet must be moved immediately to clear emergency exit path.",
        "priority": "high",
        "proposed_by_agent": True,
    }
    create_res = client.post("/api/v1/tickets", json=ticket_payload, headers=headers)
    assert create_res.status_code == 201
    ticket = create_res.json()
    assert ticket["status"] == "proposed"
    ticket_id = ticket["id"]

    # 2. Manager approves ticket
    approve_res = client.post(
        f"/api/v1/tickets/{ticket_id}/approve",
        json={"approved": True, "resolution_notes": "Assigned to shift supervisor for immediate relocation."},
        headers=headers,
    )
    assert approve_res.status_code == 200
    approved_ticket = approve_res.json()
    assert approved_ticket["status"] == "approved"
    assert approved_ticket["approved_by"] is not None
    assert approved_ticket["approved_at"] is not None

    # 3. List tickets
    list_res = client.get(f"/api/v1/tickets?finding_id={finding_id}", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] >= 1


def test_policy_deletion_and_rbac(client: TestClient, api_test_setup):
    """Verify Policy deletion is restricted to Admins and cascades properly."""
    from app.models.knowledge_compliance import Policy, PolicyChunk

    session: Session = SessionLocal()
    # Policy access requires both-side non-NULL company match: bind the
    # policy to the fixture company (same company as the API Admin).
    company = session.query(Company).filter(Company.code == "APITEST").first()
    policy = Policy(
        title="Temporary Delete Test Standard",
        version="0.9",
        source_file="temp_policy_test.pdf",
        status="active",
        company_id=company.id if company else None,
        admin_name="API Admin",
    )
    session.add(policy)
    session.flush()

    chunk = PolicyChunk(
        policy_id=policy.id,
        chunk_index=0,
        content="Temporary clause text for test",
        page_number=1,
    )
    session.add(chunk)
    session.commit()
    policy_id = str(policy.id)
    session.close()

    field_token = get_token(client, api_test_setup["field_email"])
    admin_token = get_token(client, api_test_setup["admin_email"])

    # 1. Field user cannot delete policy (403 Forbidden)
    res_field = client.delete(f"/api/v1/policies/{policy_id}", headers={"Authorization": f"Bearer {field_token}"})
    assert res_field.status_code == 403

    # 2. Admin successfully soft-deletes policy (200 OK)
    res_admin = client.delete(f"/api/v1/policies/{policy_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_admin.status_code == 200
    assert res_admin.json()["success"] is True
    assert res_admin.json()["is_active"] is False

    # 3. Verify policy row & chunks remain in DB with is_active=False (status preserved), and active endpoints hide it
    verify_session: Session = SessionLocal()
    soft_deleted = verify_session.query(Policy).filter(Policy.id == uuid.UUID(policy_id)).first()
    assert soft_deleted is not None
    assert soft_deleted.is_active is False
    assert soft_deleted.status == "active"
    assert verify_session.query(PolicyChunk).filter(PolicyChunk.policy_id == uuid.UUID(policy_id)).count() == 1
    verify_session.close()

    res_get = client.get(f"/api/v1/policies/{policy_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_get.status_code == 404
    res_list = client.get("/api/v1/policies", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_list.status_code == 200
    assert all(item["id"] != policy_id for item in res_list.json()["items"])


def test_policy_batch_upload(client: TestClient, api_test_setup, monkeypatch):
    """Verify multiple policy PDFs can be uploaded together in a single POST /policies/upload call."""
    import json
    from app.services.policy_ingestion_service import PolicyIngestionService

    seen_calls = []

    def _mock_ingest(db, company_id, current_user, upload, title, version="1.0", effective_date=None, description=None):
        seen_calls.append({"filename": upload.filename, "title": title})
        return {
            "policy_id": str(uuid.uuid4()),
            "company_id": str(company_id),
            "title": title,
            "filename": upload.filename,
            "pages_extracted": 3,
            "chunks_created": 5,
            "status": "active",
        }

    monkeypatch.setattr(PolicyIngestionService, "ingest", staticmethod(_mock_ingest))
    admin_token = get_token(client, api_test_setup["admin_email"])
    site_id = api_test_setup["site_id"]

    res = client.post(
        "/api/v1/policies/upload",
        data={
            "titles_json": json.dumps(["Custom Helmet Standard", "Fire Egress SOP"]),
            "version": "2.0",
        },
        files=[
            ("files", ("ppe.pdf", b"%PDF-1.4\n1", "application/pdf")),
            ("files", ("fire_sop.pdf", b"%PDF-1.4\n2", "application/pdf")),
        ],
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_uploaded"] == 2
    assert body["total_failed"] == 0
    assert [c["title"] for c in seen_calls] == ["Custom Helmet Standard", "Fire Egress SOP"]


def test_multiformat_batch_upload_and_persisted_metadata(client: TestClient, api_test_setup, monkeypatch):
    """M1.1: Single batch submission with 15 images + 1 video (.mov) + 1 PDF + 1 DOCX persists media + metadata + downloadable files."""
    import io
    import zipfile
    from PIL import Image
    from app.services.media_service import MediaService
    from app.services.document_ingestion_service import DocumentIngestionService

    monkeypatch.setattr(MediaService, "_enqueue_image_job", classmethod(lambda cls, **kwargs: None))
    monkeypatch.setattr(
        DocumentIngestionService,
        "ingest_media_document",
        classmethod(lambda cls, db, media, site_id, **kwargs: {"ingested": True, "filename": media.filename, "chunks_created": 1}),
    )

    admin_token = get_token(client, api_test_setup["admin_email"])
    site_id = api_test_setup["site_id"]
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Create inspection
    insp_res = client.post(
        "/api/v1/inspections",
        json={"site_id": site_id, "summary": "M1.1 batch multi-format test"},
        headers=headers,
    )
    assert insp_res.status_code == 201
    insp_id = insp_res.json()["id"]

    # Build valid JPEG bytes
    img_buf = io.BytesIO()
    Image.new("RGB", (32, 24), color=(10, 120, 200)).save(img_buf, format="JPEG")
    jpg_bytes = img_buf.getvalue()

    # Build valid DOCX archive bytes
    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Forklift Safety Checklist Permit</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    docx_bytes = docx_buf.getvalue()

    files_payload = [
        ("files", (f"img_{i}.jpg", jpg_bytes, "image/jpeg")) for i in range(15)
    ] + [
        ("files", ("walkthrough.mov", b"\x00\x00\x00\x14ftypqt  ", "video/quicktime")),
        ("files", ("permit.pdf", b"%PDF-1.4\n%Test", "application/pdf")),
        (
            "files",
            (
                "sop_notes.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        ),
    ]

    res = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=files_payload,
        headers=headers,
    )
    assert res.status_code == 201
    body = res.json()
    assert body["total_uploaded"] == 18
    assert body["errors"] == []
    audit_db = SessionLocal()
    try:
        uploaded_ids = [str(item["id"]) for item in body["uploaded"]]
        upload_events = (
            audit_db.query(AuditEvent)
            .filter(AuditEvent.action == "media_uploaded", AuditEvent.target_id.in_(uploaded_ids))
            .count()
        )
        assert upload_events == len(uploaded_ids)
    finally:
        audit_db.close()
    audit_api = client.get(
        "/api/v1/admin/audit-events",
        params={"action": "media_uploaded", "site_id": api_test_setup["site_id"], "limit": 100},
        headers=headers,
    )
    assert audit_api.status_code == 200, audit_api.text
    assert audit_api.json()["total"] >= 18

    type_counts = {}
    for item in body["uploaded"]:
        type_counts[item["type"]] = type_counts.get(item["type"], 0) + 1
    assert type_counts == {"image": 15, "video": 1, "doc": 2}

    # Verify persisted metadata survives GET /media/{id} reload and files download cleanly
    sample_img = next(u for u in body["uploaded"] if u["type"] == "image")
    sample_vid = next(u for u in body["uploaded"] if u["filename"] == "walkthrough.mov")
    sample_docx = next(u for u in body["uploaded"] if u["filename"] == "sop_notes.docx")

    got_img = client.get(f"/api/v1/media/{sample_img['id']}", headers=headers)
    assert got_img.status_code == 200
    assert got_img.json()["metadata"]["sha256"]
    assert got_img.json()["metadata"]["width"] == 32
    assert got_img.json()["metadata"]["height"] == 24

    for item in (sample_img, sample_vid, sample_docx):
        dl = client.get(item["download_url"], headers=headers)
        assert dl.status_code == 200
        assert len(dl.content) > 0

    # Verify native DOCX text extraction helper
    from pathlib import Path
    import tempfile
    from app.services.document_ingestion_service import _extract_docx_text

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
        tf.write(docx_bytes)
        tmp_path = Path(tf.name)
    try:
        assert "Forklift Safety Checklist Permit" in _extract_docx_text(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    # Verify native XLSX & TXT extraction and batch upload acceptance
    from app.services.document_ingestion_service import _extract_xlsx_pages

    xlsx_buf = io.BytesIO()
    with zipfile.ZipFile(xlsx_buf, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">'
            "<si><t>Zone A</t></si><si><t>Helmet Missing</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row r="1">'
            '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
            "</row></sheetData></worksheet>",
        )
    xlsx_bytes = xlsx_buf.getvalue()

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as xf:
        xf.write(xlsx_bytes)
        x_path = Path(xf.name)
    try:
        x_pages = _extract_xlsx_pages(x_path)
        assert len(x_pages) == 1
        assert "Zone A | Helmet Missing" in x_pages[0]["text"]
    finally:
        x_path.unlink(missing_ok=True)

    extra_res = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=[
            ("files", ("notes.txt", b"Warehouse Aisle 4 hazard log", "text/plain")),
            ("files", ("audit.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("summary.md", b"# Daily Log\nAll exits clear", "text/markdown")),
            ("files", ("metrics.tsv", b"zone\tstatus\nA\tok", "text/tab-separated-values")),
        ],
        headers=headers,
    )
    assert extra_res.status_code == 201
    extra_body = extra_res.json()
    assert extra_body["total_uploaded"] == 4
    assert extra_body["errors"] == []
    assert all(u["type"] == "doc" for u in extra_body["uploaded"])


def test_m1_2_metadata_capture_exif_filtering_and_pipeline_traceability(client: TestClient, api_test_setup, monkeypatch):
    """M1.2: Capture site_id, user, timestamp, device_type, EXIF GPS; query by site & date range; trace through findings."""
    import io
    from datetime import datetime, timedelta, timezone
    from PIL import Image
    from app.services.detection_service import DetectionService
    from app.services.media_service import MediaService

    monkeypatch.setattr(MediaService, "_enqueue_image_job", classmethod(lambda cls, **kwargs: None))

    admin_token = get_token(client, api_test_setup["admin_email"])
    headers = {"Authorization": f"Bearer {admin_token}"}
    site_a_id = api_test_setup["site_id"]

    # Create a second site to verify site isolation on GET /api/v1/media?site_id=
    site_b_res = client.post(
        "/api/v1/sites",
        json={"name": "Secondary Plant B", "code": "SPB-002", "type": "warehouse", "location": "Austin"},
        headers=headers,
    )
    assert site_b_res.status_code == 201
    site_b_id = site_b_res.json()["id"]

    insp_a = client.post("/api/v1/inspections", json={"site_id": site_a_id, "summary": "Site A M1.2"}, headers=headers).json()["id"]
    insp_b = client.post("/api/v1/inspections", json={"site_id": site_b_id, "summary": "Site B M1.2"}, headers=headers).json()["id"]

    # Build a JPEG containing EXIF Make/Model/DateTimeOriginal & GPSInfo (37.7749, -122.4194)
    from PIL.TiffImagePlugin import IFDRational

    img = Image.new("RGB", (64, 64), color=(100, 150, 200))
    exif = Image.Exif()
    exif[0x010F] = "Apple"  # Make
    exif[0x0110] = "iPhone 15 Pro"  # Model
    exif[0x0132] = "2026:12:07 10:15:30"
    exif[0x9003] = "2026:12:07 10:15:30"
    exif[0x8825] = {
        1: "N",
        2: (IFDRational(37, 1), IFDRational(46, 1), IFDRational(2964, 100)),
        3: "W",
        4: (IFDRational(122, 1), IFDRational(25, 1), IFDRational(984, 100)),
    }
    exif_buf = io.BytesIO()
    img.save(exif_buf, format="JPEG", exif=exif.tobytes())
    exif_jpg_bytes = exif_buf.getvalue()

    # 1. Upload EXIF JPEG to Site A (device_type inferred from EXIF, GPS parsed from EXIF)
    up_a = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_a},
        files={"file": ("exif_site_a.jpg", exif_jpg_bytes, "image/jpeg")},
        headers=headers,
    )
    assert up_a.status_code == 201
    media_a = up_a.json()["media"]
    assert media_a["site_id"] == site_a_id
    assert media_a["uploaded_by"] is not None
    assert media_a["created_at"] is not None
    assert "iPhone 15 Pro" in media_a["metadata"]["device_type"]
    assert media_a["metadata"]["captured_at"].startswith("2026-12-07T10:15:30")
    assert abs(media_a["metadata"]["gps_latitude"] - 37.7749) < 0.01
    assert abs(media_a["metadata"]["gps_longitude"] - (-122.4194)) < 0.01

    # 2. Upload explicit device_type + GPS coords to Site B
    plain_buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(20, 40, 60)).save(plain_buf, format="JPEG")
    up_b = client.post(
        "/api/v1/media/batch-upload",
        data={
            "inspection_id": insp_b,
            "device_type": "Drone Surveillance (Matrice 300)",
            "gps_latitude": "30.2672",
            "gps_longitude": "-97.7431",
            "captured_at": "2026-12-06T08:00:00Z",
        },
        files=[("files", ("site_b_drone.jpg", plain_buf.getvalue(), "image/jpeg"))],
        headers=headers,
    )
    assert up_b.status_code == 201
    media_b = up_b.json()["uploaded"][0]
    assert media_b["site_id"] == site_b_id
    assert media_b["metadata"]["device_type"] == "Drone Surveillance (Matrice 300)"
    assert media_b["metadata"]["gps"]["latitude"] == 30.2672
    assert media_b["metadata"]["gps"]["longitude"] == -97.7431

    # 3. Query filtering by site_id + date range returns exact matching media
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    yesterday_utc = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    past_start = "2020-01-01"
    past_end = "2020-01-02"

    res_site_a = client.get(
        f"/api/v1/media?site_id={site_a_id}&start_date={yesterday_utc}&end_date={today_utc}",
        headers=headers,
    )
    assert res_site_a.status_code == 200
    items_a = res_site_a.json()["items"]
    assert any(item["id"] == media_a["id"] for item in items_a)
    assert all(item["site_id"] == site_a_id for item in items_a)
    assert not any(item["id"] == media_b["id"] for item in items_a)

    res_out_of_range = client.get(
        f"/api/v1/media?site_id={site_a_id}&start_date={past_start}&end_date={past_end}",
        headers=headers,
    )
    assert res_out_of_range.status_code == 200
    assert res_out_of_range.json()["total"] == 0

    # 4. Downstream pipeline propagation: detect_media links Finding.media_id and returns media_metadata
    monkeypatch.setattr(
        DetectionService,
        "run_inference_on_file",
        classmethod(
            lambda cls, path, conf_threshold=0.25, iou_threshold=0.45: (
                [{"class_name": "person", "confidence": 0.92, "bbox": [5.0, 5.0, 50.0, 55.0]}],
                12.5,
            )
        ),
    )
    det_res = client.post(
        f"/api/v1/media/{media_a['id']}/detect",
        json={"confidence_threshold": 0.25, "iou_threshold": 0.45, "save_annotated": False},
        headers=headers,
    )
    assert det_res.status_code == 200
    det_body = det_res.json()
    assert det_body["media_metadata"]["site_id"] == site_a_id
    assert det_body["media_metadata"]["uploaded_by"] == media_a["uploaded_by"]
    assert "iPhone 15 Pro" in det_body["media_metadata"]["device_type"]
    assert det_body["media_metadata"]["gps"]["latitude"] == media_a["metadata"]["gps"]["latitude"]

    db = SessionLocal()
    try:
        m_row = db.query(Media).filter(Media.id == uuid.UUID(media_a["id"])).first()
        assert m_row is not None and str(m_row.site_id) == site_a_id and m_row.uploaded_by is not None
        f_row = db.query(Finding).filter(Finding.inspection_id == uuid.UUID(insp_a)).first()
        assert f_row is not None and str(f_row.media_id) == media_a["id"]
    finally:
        db.close()


def test_m1_3_async_job_queue_and_status_polling(client: TestClient, api_test_setup, monkeypatch):
    """M1.3: Single & batch uploads (including docs) return immediately (<2s) with a job_id; polling tracks queued -> processing -> completed."""
    import io
    import time
    from PIL import Image
    from app.services.detection_service import DetectionService
    from app.services.document_ingestion_service import DocumentIngestionService
    from app.services.media_service import MediaService
    from app.services.ocr_service import OCRService
    from app.workers import image_tasks

    monkeypatch.setattr(MediaService, "_is_redis_reachable", staticmethod(lambda *a, **kw: False))
    monkeypatch.setattr(
        DetectionService,
        "detect_media",
        classmethod(lambda cls, db, media_id, current_user, **kw: {
            "model_version": "yolo_mock",
            "total_detections": 2,
            "class_counts": {"person": 2},
            "violations_detected": 0,
            "annotated_media_url": None,
            "annotated_abs_path": None,
            "inference_time_ms": 5.0,
        }),
    )
    monkeypatch.setattr(
        OCRService,
        "process_annotated_image",
        classmethod(lambda cls, db, media, annotated_image_path, site_id=None: {"report_id": str(uuid.uuid4())}),
    )
    monkeypatch.setattr(
        DocumentIngestionService,
        "ingest_media_document",
        classmethod(lambda cls, db, media, site_id=None, **kw: {
            "ingested": True,
            "filename": media.filename,
            "chunks_created": 3,
            "retention_days": 30,
        }),
    )

    admin_token = get_token(client, api_test_setup["admin_email"])
    headers = {"Authorization": f"Bearer {admin_token}"}
    site_id = api_test_setup["site_id"]
    insp_id = client.post("/api/v1/inspections", json={"site_id": site_id, "summary": "M1.3 Async Job"}, headers=headers).json()["id"]

    # Pause worker briefly inside run_single_media_pipeline so polling observes intermediate processing/queued states
    orig_pipeline = image_tasks.run_single_media_pipeline

    def _slow_pipeline(db, media_id, current_user, progress_callback=None):
        time.sleep(0.15)
        return orig_pipeline(db, media_id, current_user, progress_callback=progress_callback)

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", _slow_pipeline)

    # 1. Single PDF document upload returns immediately with a job_id (not blocking on chunking)
    t0 = time.perf_counter()
    up_doc = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_id},
        files={"file": ("async_manual.txt", b"Warehouse hazard procedures", "text/plain")},
        headers=headers,
    )
    dt_single = time.perf_counter() - t0
    assert up_doc.status_code == 201
    assert dt_single < 2.0
    doc_job_id = up_doc.json()["job_id"]
    assert doc_job_id is not None

    # Poll until completed
    final_doc_job = None
    for _ in range(40):
        poll = client.get(f"/api/v1/jobs/{doc_job_id}", headers=headers)
        assert poll.status_code == 200
        j = poll.json()
        if j["status"] == "completed":
            final_doc_job = j
            break
        time.sleep(0.05)
    assert final_doc_job is not None
    assert final_doc_job["progress"] == 100
    assert final_doc_job["result_payload"]["total_doc_chunks"] == 3

    # 2. Mixed batch upload (image + doc) returns immediately (<2s) with a job_id and completes via polling
    img_buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(20, 100, 180)).save(img_buf, format="JPEG")
    t1 = time.perf_counter()
    batch_res = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=[
            ("files", ("site.jpg", img_buf.getvalue(), "image/jpeg")),
            ("files", ("notes.txt", b"Forklift speed limit 5 mph", "text/plain")),
        ],
        headers=headers,
    )
    dt_batch = time.perf_counter() - t1
    assert batch_res.status_code == 201
    assert dt_batch < 2.0
    batch_body = batch_res.json()
    assert batch_body["status"] == "queued"
    batch_job_id = batch_body["job_id"]
    assert batch_job_id is not None

    seen_statuses = set()
    final_batch_job = None
    for _ in range(40):
        poll = client.get(f"/api/v1/jobs/{batch_job_id}", headers=headers)
        assert poll.status_code == 200
        j = poll.json()
        seen_statuses.add(j["status"])
        if j["status"] == "completed":
            final_batch_job = j
            break
        time.sleep(0.05)
    assert final_batch_job is not None
    assert "completed" in seen_statuses
    assert final_batch_job["result_payload"]["processed_count"] == 2
    assert final_batch_job["result_payload"]["total_doc_chunks"] == 3
