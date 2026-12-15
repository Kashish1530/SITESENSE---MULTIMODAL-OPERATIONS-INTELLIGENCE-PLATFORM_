import threading
import time
import uuid

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models import Inspection, Site, User
from app.models.users_sites import Company
from app.workers import image_tasks


def _setup_two_sites():
    with SessionLocal() as db:
        pw = hash_password("SiteSense@2026")
        suffix = uuid.uuid4().hex[:6]

        # Privileged users fail closed without a resolvable company: bind
        # admin + both sites to one shared company (same-company access).
        company = Company(name=f"M54 Co {suffix}", code=f"M54{suffix.upper()}")
        db.add(company)
        db.flush()

        admin = User(
            id=uuid.uuid4(),
            name="M54 Admin",
            email=f"m54_admin_{suffix}@sitesense.io",
            role="admin",
            company_id=company.id,
            password_hash=pw,
        )
        field_a = User(
            id=uuid.uuid4(),
            name="M54 Field A",
            email=f"m54_field_a_{suffix}@sitesense.io",
            role="field",
            password_hash=pw,
        )
        site_a = Site(id=uuid.uuid4(), name="M54 Site A", type="warehouse", location="A", company_id=company.id, active=True)
        site_b = Site(id=uuid.uuid4(), name="M54 Site B", type="factory", location="B", company_id=company.id, active=True)
        db.add_all([admin, field_a, site_a, site_b])
        db.flush()

        field_a.site_id = site_a.id
        insp_a = Inspection(site_id=site_a.id, user_id=field_a.id, status="pending", summary="Site A Audit")
        insp_b = Inspection(site_id=site_b.id, user_id=admin.id, status="pending", summary="Site B Audit")
        db.add_all([insp_a, insp_b])
        db.commit()

        return {
            "admin_headers": {"Authorization": f"Bearer {create_access_token(admin.id, admin.email, admin.role)}"},
            "field_a_headers": {"Authorization": f"Bearer {create_access_token(field_a.id, field_a.email, field_a.role)}"},
            "site_a_id": str(site_a.id),
            "site_b_id": str(site_b.id),
            "insp_a_id": str(insp_a.id),
            "insp_b_id": str(insp_b.id),
        }


def test_m5_4_polling_persisted_stage_timestamps_failure_reason_and_partial_errors(client, monkeypatch):
    ctx = _setup_two_sites()
    headers = ctx["admin_headers"]
    insp_id = ctx["insp_a_id"]

    stage_seen = threading.Event()
    release_worker = threading.Event()

    def paused_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        if progress_callback:
            progress_callback(42, "running_yolo_detection_stage")
        stage_seen.set()
        release_worker.wait(timeout=3.0)
        return {"media_id": str(media_id), "total_doc_chunks": 3, "total_detections": 2, "ocr_reports_count": 1}

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", paused_pipeline)

    # 1. Poll intermediate processing stage + progress + started_at
    up = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_id},
        files={"file": ("report.txt", b"safety check log", "text/plain")},
        headers=headers,
    )
    assert up.status_code == 201
    job_id = up.json()["job_id"]
    assert stage_seen.wait(timeout=3.0)

    mid = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert mid.status_code == 200
    mid_body = mid.json()
    assert mid_body["status"] == "processing"
    assert mid_body["progress"] == 42
    assert mid_body["current_stage"] == "running_yolo_detection_stage"
    assert mid_body["started_at"] is not None
    assert mid_body["completed_at"] is None

    release_worker.set()
    done_body = None
    for _ in range(40):
        r = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert r.status_code == 200
        if r.json()["status"] == "completed":
            done_body = r.json()
            break
        time.sleep(0.05)
    assert done_body is not None
    assert done_body["progress"] == 100
    assert done_body["current_stage"] == "completed"
    assert done_body["completed_at"] is not None
    assert done_body["updated_at"] is not None
    assert done_body["error_message"] is None

    # 2. Failed job reports status='failed', current_stage='failed', progress < 100, clear error_message
    def crash_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        raise RuntimeError("Corrupt file header in stream")

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", crash_pipeline)
    fail_up = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=[("files", ("bad.txt", b"corrupt", "text/plain"))],
        headers=headers,
    )
    assert fail_up.status_code == 201
    fail_job_id = fail_up.json()["job_id"]

    fail_body = None
    for _ in range(40):
        r = client.get(f"/api/v1/jobs/{fail_job_id}", headers=headers)
        assert r.status_code == 200
        if r.json()["status"] == "failed":
            fail_body = r.json()
            break
        time.sleep(0.05)
    assert fail_body is not None
    assert fail_body["current_stage"] == "failed"
    assert fail_body["progress"] < 100
    assert "Corrupt file header in stream" in (fail_body["error_message"] or "")
    assert fail_body["completed_at"] is not None

    # 3. Partial batch failure keeps completed + 'completed_with_errors' + summary error_message
    call_num = {"n": 0}

    def mixed_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        call_num["n"] += 1
        if call_num["n"] == 2:
            raise ValueError("Second file decoding failed")
        return {"media_id": str(media_id), "total_doc_chunks": 1, "total_detections": 0, "ocr_reports_count": 0}

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", mixed_pipeline)
    partial_up = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=[
            ("files", ("ok.txt", b"valid document", "text/plain")),
            ("files", ("broken.txt", b"bad document", "text/plain")),
        ],
        headers=headers,
    )
    assert partial_up.status_code == 201
    partial_job_id = partial_up.json()["job_id"]

    partial_body = None
    for _ in range(40):
        r = client.get(f"/api/v1/jobs/{partial_job_id}", headers=headers)
        assert r.status_code == 200
        if r.json()["status"] in ("completed", "failed"):
            partial_body = r.json()
            break
        time.sleep(0.05)
    assert partial_body is not None
    assert partial_body["status"] == "completed"
    assert partial_body["current_stage"] == "completed_with_errors"
    assert "1 of 2 items failed" in (partial_body["error_message"] or "")
    assert len(partial_body["result_payload"]["errors"]) == 1


def test_m5_4_jobs_api_enforces_site_rbac(client):
    ctx = _setup_two_sites()
    job_a_resp = client.post(
        "/api/v1/jobs",
        json={"inspection_id": ctx["insp_a_id"], "job_type": "inspection_ingestion"},
        headers=ctx["admin_headers"],
    )
    job_b_resp = client.post(
        "/api/v1/jobs",
        json={"inspection_id": ctx["insp_b_id"], "job_type": "inspection_ingestion"},
        headers=ctx["admin_headers"],
    )
    assert job_a_resp.status_code == 201
    assert job_b_resp.status_code == 201
    job_a_id = job_a_resp.json()["id"]
    job_b_id = job_b_resp.json()["id"]

    # Field user for Site A can poll Site A job, gets 403 on Site B job
    assert client.get(f"/api/v1/jobs/{job_a_id}", headers=ctx["field_a_headers"]).status_code == 200
    assert client.get(f"/api/v1/jobs/{job_b_id}", headers=ctx["field_a_headers"]).status_code == 403

    # Listing jobs for Field user A only shows Site A jobs (excludes Site B job)
    list_a = client.get("/api/v1/jobs", headers=ctx["field_a_headers"])
    assert list_a.status_code == 200
    returned_ids = {item["id"] for item in list_a.json()["items"]}
    assert job_a_id in returned_ids
    assert job_b_id not in returned_ids
