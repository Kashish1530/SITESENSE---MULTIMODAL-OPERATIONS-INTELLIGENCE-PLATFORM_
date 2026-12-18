import threading
import time
import uuid

from app.core.security import create_access_token
from app.db.session import SessionLocal
from app.models import Company, Site, User
from app.workers import image_tasks


def _admin_headers() -> tuple[dict[str, str], str]:
    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        company = Company(
            id=uuid.uuid4(),
            name=f"M13 Co {suffix}",
            code=f"M13{suffix.upper()}",
        )
        db.add(company)
        db.flush()

        admin = User(
            id=uuid.uuid4(),
            email=f"m13-admin-{suffix}@example.com",
            name="M13 Admin",
            password_hash="x",
            role="admin",
            company_id=company.id,
            is_active=True,
        )
        site = Site(
            id=uuid.uuid4(),
            name=f"M13 Test Site {suffix}",
            type="warehouse",
            location="Zone A",
            company_id=company.id,
            active=True,
        )
        db.add_all([admin, site])
        db.commit()
        token = create_access_token(str(admin.id), admin.email, admin.role)
        return {"Authorization": f"Bearer {token}"}, str(site.id)


def test_m1_3_single_and_batch_upload_sub_2s_and_failed_transition(client, monkeypatch):
    headers, site_id = _admin_headers()
    insp_resp = client.post(
        "/api/v1/inspections",
        json={"title": "M1.3 Async Failure & Latency Check", "site_id": site_id},
        headers=headers,
    )
    assert insp_resp.status_code == 201
    inspection_id = insp_resp.json()["id"]

    observed_statuses: list[str] = []
    release_worker = threading.Event()
    processing_started = threading.Event()

    def slow_succeed_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        if progress_callback:
            progress_callback(50, "mock_processing")
        processing_started.set()
        release_worker.wait(timeout=2.0)
        return {"media_id": str(media_id), "total_doc_chunks": 2, "total_detections": 0, "ocr_reports_count": 0}

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", slow_succeed_pipeline)

    # 1. Single upload returns under 2s with job_id and tracks queued -> processing -> completed
    t0 = time.perf_counter()
    single_resp = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": inspection_id, "site_id": site_id},
        files={"file": ("brief.txt", b"inspection checklist notes", "text/plain")},
        headers=headers,
    )
    elapsed_single = time.perf_counter() - t0
    assert single_resp.status_code == 201
    assert elapsed_single < 2.0
    job_id = single_resp.json().get("job_id")
    assert job_id

    initial_job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert initial_job.status_code == 200
    observed_statuses.append(initial_job.json()["status"])

    assert processing_started.wait(timeout=2.0)
    processing_job = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert processing_job.status_code == 200
    assert processing_job.json()["status"] == "processing"
    observed_statuses.append("processing")

    release_worker.set()
    for _ in range(40):
        poll_resp = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert poll_resp.status_code == 200
        status = poll_resp.json()["status"]
        if status not in observed_statuses:
            observed_statuses.append(status)
        if status == "completed":
            assert poll_resp.json()["progress"] == 100
            break
        time.sleep(0.05)

    assert "completed" in observed_statuses
    assert "processing" in observed_statuses

    # 2. Failed background job transitions to 'failed' with error_message populated
    def failing_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        raise RuntimeError("Simulated vision/extraction worker crash")

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", failing_pipeline)

    t1 = time.perf_counter()
    fail_resp = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": inspection_id, "site_id": site_id},
        files=[("files", ("corrupt.txt", b"broken payload", "text/plain"))],
        headers=headers,
    )
    elapsed_batch = time.perf_counter() - t1
    assert fail_resp.status_code == 201
    assert elapsed_batch < 2.0
    fail_job_id = fail_resp.json()["job_id"]
    assert fail_job_id

    final_failed_job = None
    for _ in range(40):
        poll_resp = client.get(f"/api/v1/jobs/{fail_job_id}", headers=headers)
        assert poll_resp.status_code == 200
        body = poll_resp.json()
        if body["status"] == "failed":
            final_failed_job = body
            break
        time.sleep(0.05)

    assert final_failed_job is not None
    assert final_failed_job["status"] == "failed"
    assert final_failed_job.get("error_message")
