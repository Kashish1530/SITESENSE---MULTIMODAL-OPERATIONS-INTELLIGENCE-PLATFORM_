import uuid

import pytest

from app.db.session import SessionLocal
from app.models.inspections_media import Job
from app.models.users_sites import User
from app.workers import image_tasks


@pytest.fixture
def worker_job():
    user_id = uuid.uuid4()
    job_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add(User(id=user_id, email=f"worker-{user_id}@example.test", role="field"))
        db.add(Job(id=job_id, status="queued", progress=0))
        db.commit()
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


def test_process_image_batch_all_items_succeed(worker_job, monkeypatch):
    job_id, user_id = worker_job
    media_ids = [uuid.uuid4(), uuid.uuid4()]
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


def test_process_image_batch_all_items_fail(worker_job, monkeypatch):
    job_id, user_id = worker_job
    media_ids = [uuid.uuid4(), uuid.uuid4()]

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



