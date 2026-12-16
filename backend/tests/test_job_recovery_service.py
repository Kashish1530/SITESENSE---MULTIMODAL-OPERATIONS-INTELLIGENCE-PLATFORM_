from datetime import datetime, timedelta, timezone
import uuid

from app.db.session import SessionLocal
from app.models.inspections_media import Job
from app.services.job_recovery_service import JobRecoveryService


def test_stale_job_recovery_fails_only_expired_processing_jobs():
    now = datetime.now(timezone.utc)
    stale_id = uuid.uuid4()
    fresh_id = uuid.uuid4()
    completed_id = uuid.uuid4()
    db = SessionLocal()
    try:
        db.add_all(
            [
                Job(
                    id=stale_id,
                    job_type="vision_ocr_batch",
                    status="processing",
                    progress=42,
                    started_at=now - timedelta(hours=8),
                    created_at=now - timedelta(hours=8),
                    result_payload={"stage": "inference"},
                ),
                Job(
                    id=fresh_id,
                    job_type="vision_ocr_batch",
                    status="processing",
                    progress=42,
                    started_at=now - timedelta(minutes=10),
                    created_at=now - timedelta(minutes=10),
                ),
                Job(
                    id=completed_id,
                    job_type="vision_ocr_batch",
                    status="completed",
                    progress=100,
                    started_at=now - timedelta(hours=8),
                    created_at=now - timedelta(hours=8),
                ),
            ]
        )
        db.commit()

        recovered = JobRecoveryService.fail_stale_processing_jobs(
            db,
            stale_after_seconds=6 * 60 * 60,
            now=now,
        )

        assert recovered == 1
        stale = db.query(Job).filter(Job.id == stale_id).one()
        fresh = db.query(Job).filter(Job.id == fresh_id).one()
        completed = db.query(Job).filter(Job.id == completed_id).one()
        assert stale.status == "failed"
        assert stale.error_message and "stale-job timeout" in stale.error_message
        assert stale.result_payload["stage"] == "stale_worker_recovered"
        assert stale.completed_at is not None
        assert fresh.status == "processing"
        assert completed.status == "completed"
    finally:
        db.query(Job).filter(Job.id.in_([stale_id, fresh_id, completed_id])).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()
