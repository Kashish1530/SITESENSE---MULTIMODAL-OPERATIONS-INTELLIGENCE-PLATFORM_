import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Site, SiteMembership, User


@pytest.fixture(scope="module")
def api_test_setup():
    """Seed test users, site, inspection, media, detection, rule, and finding."""
    session: Session = SessionLocal()
    default_pw = hash_password("SiteSense@2026")

    # 1. Users
    admin = session.query(User).filter(User.email == "api_admin@sitesense.io").first()
    manager = session.query(User).filter(User.email == "api_manager@sitesense.io").first()
    field_user = session.query(User).filter(User.email == "api_field@sitesense.io").first()

    if not admin:
        admin = User(name="API Admin", email="api_admin@sitesense.io", role="admin", password_hash=default_pw)
        session.add(admin)
    if not manager:
        manager = User(name="API Manager", email="api_manager@sitesense.io", role="manager", password_hash=default_pw)
        session.add(manager)
    if not field_user:
        field_user = User(name="API Field", email="api_field@sitesense.io", role="field", password_hash=default_pw)
        session.add(field_user)
    session.flush()

    # 2. Site
    site = Site(name="API Test Depot", type="warehouse", location="Depot 42, North Wing")
    session.add(site)
    session.flush()

    # 3. Membership for field user
    membership = SiteMembership(user_id=field_user.id, site_id=site.id)
    session.add(membership)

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
    policy = Policy(
        title="Temporary Delete Test Standard",
        version="0.9",
        source_file="temp_policy_test.pdf",
        status="active",
        site_id=uuid.UUID(api_test_setup["site_id"]),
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

    # 2. Admin successfully deletes policy (200 OK)
    res_admin = client.delete(f"/api/v1/policies/{policy_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_admin.status_code == 200
    assert res_admin.json()["success"] is True

    # 3. Verify policy and chunk no longer exist
    verify_session: Session = SessionLocal()
    assert verify_session.query(Policy).filter(Policy.id == uuid.UUID(policy_id)).first() is None
    assert verify_session.query(PolicyChunk).filter(PolicyChunk.policy_id == uuid.UUID(policy_id)).count() == 0
    verify_session.close()


def test_policy_batch_upload(client: TestClient, api_test_setup, monkeypatch):
    """Verify multiple policy PDFs can be uploaded together in a single POST /policies/upload call."""
    import json
    from app.services.policy_ingestion_service import PolicyIngestionService

    seen_calls = []

    def _mock_ingest(db, site_id, current_user, upload, title, version="1.0", effective_date=None, description=None):
        seen_calls.append({"filename": upload.filename, "title": title})
        return {
            "policy_id": str(uuid.uuid4()),
            "site_id": str(site_id),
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
            "site_id": site_id,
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
        classmethod(lambda cls, db, media, site_id: {"ingested": True, "filename": media.filename, "chunks_created": 1}),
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
