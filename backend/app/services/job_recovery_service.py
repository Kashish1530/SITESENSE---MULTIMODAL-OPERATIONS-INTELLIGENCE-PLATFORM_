"""Recover processing jobs abandoned by a stopped or crashed worker."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.inspections_media import Job


class JobRecoveryService:
    """Mark jobs that have exceeded the configured worker runtime as failed."""

    @classmethod
    def fail_stale_processing_jobs(
        cls,
        db: Session,
        *,
        stale_after_seconds: int,
        now: datetime | None = None,
    ) -> int:
        if stale_after_seconds < 1:
            raise ValueError("stale_after_seconds must be positive")

        now = now or datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=stale_after_seconds)
        stale_jobs = (
            db.query(Job)
            .filter(
                Job.status == "processing",
                func.coalesce(Job.started_at, Job.created_at) < cutoff,
            )
            .with_for_update(skip_locked=True)
            .all()
        )

        for job in stale_jobs:
            message = (
                "Processing job exceeded the stale-job timeout; the worker may have stopped or crashed."
            )
            payload = dict(job.result_payload) if isinstance(job.result_payload, dict) else {}
            payload.update(
                {
                    "stage": "stale_worker_recovered",
                    "recovery_reason": "processing_timeout",
                }
            )
            job.status = "failed"
            job.progress = 0
            job.current_stage = "stale_worker_recovered"
            job.result_payload = payload
            job.error_message = message
            job.completed_at = now

        if stale_jobs:
            db.commit()
        return len(stale_jobs)
