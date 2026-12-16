import uuid

import pytest

from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Job, Media
from app.models.users_sites import Company, Site, User
from app.workers import image_tasks


@pytest.fixture
def worker_job():
    suffix = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        company = Company(name=f"Worker Job Company {suffix}", code=f"WJ{suffix.upper()}")
        db.add(company)
        db.flush()
        site = Site(
            name=f"Worker Job Site {suffix}",
            type="warehouse",
            company_id=company.id,
            active=True,
        )
        db.add(site)
        db.flush()
        user = User(
            id=uuid.uuid4(),
            name=f"Worker {suffix}",
            email=f"worker-{suffix}@example.test",
            role="admin",
            company_id=company.id,
        )
        db.add(user)
        db.flush()
        inspection = Inspection(
            site_id=site.id,
            user_id=user.id,
            status="pending",
            summary="Worker task fixture",
        )
        db.add(inspection)
        db.flush()
        job = Job(
            id=uuid.uuid4(),
            inspection_id=inspection.id,
            site_id=site.id,
            user_id=user.id,
            status="queued",
            progress=0,
        )
        db.add(job)
        db.commit()
        job_id, user_id = job.id, user.id
    finally:
        db.close()
    return job_id, user_id



def invoke_worker(job_id, media_ids, user_id):
    task = image_tasks.process_image_batch_task
    runner = getattr(task, "run", None)
    if runner is not None:
        return runner(str(job_id), [str(item) for item in media_ids], str(user_id))
    return task(None, str(job_id), [str(item) for item in media_ids], str(user_id))
def load_job(job_id):
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        return {
            "status": job.status,
            "current_stage": job.current_stage,
            "completed_at": job.completed_at,
            "result_payload": dict(job.result_payload or {}),
            "error_message": job.error_message,
        }
    finally:
        db.close()


def successful_result(media_id):
    return {
        "media_id": str(media_id),
        "media_type": "image",
        "detection_summary": {"total_detections": 2},
        "ocr_summary": {},
    }


def _add_worker_media(job_id, media_ids):
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        for index, media_id in enumerate(media_ids):
            db.add(
                Media(
                    id=media_id,
                    inspection_id=job.inspection_id,
                    site_id=job.site_id,
                    filename=f"worker_media_{index}.jpg",
                    path=f"worker-media/{media_id}.jpg",
                    type="image",
                )
            )
        db.commit()
    finally:
        db.close()


def _create_scoped_worker_world():
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:8]
        company = Company(name=f"Worker Scope {suffix}", code=f"WS{suffix.upper()}")
        db.add(company)
        db.flush()

        site_a = Site(
            name=f"Worker Site A {suffix}",
            type="warehouse",
            location="North",
            company_id=company.id,
            active=True,
        )
        site_b = Site(
            name=f"Worker Site B {suffix}",
            type="warehouse",
            location="South",
            company_id=company.id,
            active=True,
        )
        db.add_all([site_a, site_b])
        db.flush()

        field_user = User(
            id=uuid.uuid4(),
            name=f"Field User {suffix}",
            email=f"worker_scope_{suffix}@example.test",
            role="field",
            company_id=company.id,
            site_id=site_a.id,
        )
        inspection_a = Inspection(
            site_id=site_a.id,
            user_id=field_user.id,
            status="pending",
            summary="Site A worker scope test",
        )
        inspection_b = Inspection(
            site_id=site_b.id,
            user_id=field_user.id,
            status="pending",
            summary="Site B worker scope test",
        )
        db.add_all([field_user, inspection_a, inspection_b])
        db.flush()

        job_a = Job(
            id=uuid.uuid4(),
            inspection_id=inspection_a.id,
            site_id=site_a.id,
            user_id=field_user.id,
            job_type="vision_ocr_batch",
            status="queued",
            progress=0,
        )
        media_a = Media(
            id=uuid.uuid4(),
            inspection_id=inspection_a.id,
            site_id=site_a.id,
            uploaded_by=field_user.id,
            filename="site_a.jpg",
            path=f"worker-scope/{suffix}/site_a.jpg",
            type="image",
        )
        media_b = Media(
            id=uuid.uuid4(),
            inspection_id=inspection_b.id,
            site_id=site_b.id,
            uploaded_by=field_user.id,
            filename="site_b.jpg",
            path=f"worker-scope/{suffix}/site_b.jpg",
            type="image",
        )
        job_b = Job(
            id=uuid.uuid4(),
            inspection_id=inspection_b.id,
            site_id=site_b.id,
            user_id=field_user.id,
            job_type="vision_ocr_batch",
            status="queued",
            progress=0,
        )
        db.add_all([job_a, job_b, media_a, media_b])
        db.commit()
        return {
            "user_id": field_user.id,
            "job_a_id": job_a.id,
            "job_b_id": job_b.id,
            "media_a_id": media_a.id,
            "media_b_id": media_b.id,
        }
    finally:
        db.close()


def test_worker_rejects_cross_site_media_before_processing_any_item(monkeypatch):
    """A Site A job cannot smuggle Site B media into the processing pipeline."""
    world = _create_scoped_worker_world()
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda *args, **kwargs: pytest.fail("cross-site batches must be rejected before processing"),
    )

    with pytest.raises(ValueError, match="does not belong to job inspection"):
        invoke_worker(
            world["job_a_id"],
            [world["media_a_id"], world["media_b_id"]],
            world["user_id"],
        )

    persisted = load_job(world["job_a_id"])
    assert persisted["status"] == "failed"
    assert "does not belong to job inspection" in persisted["error_message"]


def test_worker_rejects_site_outside_callers_scope(monkeypatch):
    """A queued Site B job cannot use a Site A field user's identity."""
    from app.core.exceptions import ForbiddenError

    world = _create_scoped_worker_world()
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda *args, **kwargs: pytest.fail("unauthorized jobs must be rejected before processing"),
    )

    with pytest.raises(ForbiddenError, match="Access denied"):
        invoke_worker(world["job_b_id"], [world["media_b_id"]], world["user_id"])

    persisted = load_job(world["job_b_id"])
    assert persisted["status"] == "failed"
    assert "Access denied" in persisted["error_message"]


def test_process_image_batch_all_items_succeed(worker_job, monkeypatch):
    job_id, user_id = worker_job
    media_ids = [uuid.uuid4(), uuid.uuid4()]
    _add_worker_media(job_id, media_ids)
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda db, media_id, user, progress_callback=None: successful_result(media_id),
    )

    payload = invoke_worker(
        str(job_id), [str(item) for item in media_ids], str(user_id)
    )
    persisted = load_job(job_id)

    assert payload["stage"] == "completed"
    assert payload["processed_count"] == 2
    assert payload["failed_count"] == 0
    assert persisted["status"] == "completed"
    assert persisted["current_stage"] == "completed"
    assert persisted["completed_at"] is not None
    assert persisted["result_payload"] == payload
    assert len(persisted["result_payload"]["items"]) == 2
    assert persisted["error_message"] is None


def test_process_image_batch_json_normalizes_uuid_detection_ids(worker_job, monkeypatch):
    job_id, user_id = worker_job
    media_id = uuid.uuid4()
    _add_worker_media(job_id, [media_id])
    detection_id = uuid.uuid4()
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda db, media_id, user, progress_callback=None: {
            "media_id": str(media_id),
            "media_type": "image",
            "detection_summary": {
                "total_detections": 1,
                "detections": [{"id": detection_id, "confidence": 0.91}],
            },
            "ocr_summary": {},
        },
    )

    payload = invoke_worker(job_id, [media_id], user_id)
    persisted = load_job(job_id)

    assert payload["stage"] == "completed"
    assert persisted["status"] == "completed"
    assert persisted["result_payload"]["items"][0]["detection_summary"]["detections"][0]["id"] == str(detection_id)


def test_process_image_batch_all_items_fail(worker_job, monkeypatch):
    job_id, user_id = worker_job
    media_ids = [uuid.uuid4(), uuid.uuid4()]
    _add_worker_media(job_id, media_ids)

    def fail_item(db, media_id, user, progress_callback=None):
        raise RuntimeError(f"processing failed for {media_id}")

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", fail_item)

    payload = invoke_worker(
        str(job_id), [str(item) for item in media_ids], str(user_id)
    )
    persisted = load_job(job_id)

    assert payload["stage"] == "failed"
    assert payload["processed_count"] == 0
    assert payload["failed_count"] == 2
    assert persisted["status"] == "failed"
    assert persisted["current_stage"] == "failed"
    assert persisted["completed_at"] is not None
    assert persisted["result_payload"] == payload
    assert len(persisted["result_payload"]["errors"]) == 2
    assert "processing failed" in persisted["error_message"]


def test_process_image_batch_partial_success(worker_job, monkeypatch):
    job_id, user_id = worker_job
    successful_id, failed_id = uuid.uuid4(), uuid.uuid4()
    _add_worker_media(job_id, [successful_id, failed_id])

    def process_item(db, media_id, user, progress_callback=None):
        if media_id == failed_id:
            raise RuntimeError("one media item failed")
        return successful_result(media_id)

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", process_item)

    payload = invoke_worker(
        str(job_id), [str(successful_id), str(failed_id)], str(user_id)
    )
    persisted = load_job(job_id)

    assert payload["stage"] == "completed_with_errors"
    assert payload["processed_count"] == 1
    assert payload["failed_count"] == 1
    assert payload["items"][0]["media_id"] == str(successful_id)
    assert payload["errors"][0]["media_id"] == str(failed_id)
    assert persisted["status"] == "completed"
    assert persisted["current_stage"] == "completed_with_errors"
    assert persisted["completed_at"] is not None
    assert persisted["result_payload"] == payload
    assert "one media item failed" in persisted["error_message"]


def test_process_image_batch_empty_batch_completes(worker_job, monkeypatch):
    job_id, user_id = worker_job
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda *args, **kwargs: pytest.fail("pipeline must not run for an empty batch"),
    )

    payload = invoke_worker(str(job_id), [], str(user_id))
    persisted = load_job(job_id)

    assert payload == {
        "stage": "completed",
        "total_images": 0,
        "processed_count": 0,
        "failed_count": 0,
        "total_detections": 0,
        "total_ocr_reports": 0,
        "total_doc_chunks": 0,
        "items": [],
        "errors": [],
    }
    assert persisted["status"] == "completed"
    assert persisted["current_stage"] == "completed"
    assert persisted["completed_at"] is not None
    assert persisted["result_payload"] == payload


def test_process_image_batch_unexpected_exception_persists_failure(
    worker_job, monkeypatch
):
    job_id, user_id = worker_job
    real_now = image_tasks.ist_now
    call_count = 0

    def fail_once_then_return_time():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("unexpected worker failure")
        return real_now()

    monkeypatch.setattr(image_tasks, "ist_now", fail_once_then_return_time)

    with pytest.raises(RuntimeError, match="unexpected worker failure"):
        invoke_worker(str(job_id), [], str(user_id))

    persisted = load_job(job_id)

    assert persisted["status"] == "failed"
    assert persisted["current_stage"] == "failed"
    assert persisted["completed_at"] is not None
    assert persisted["result_payload"]["stage"] == "failed"
    assert persisted["error_message"] == "unexpected worker failure"



