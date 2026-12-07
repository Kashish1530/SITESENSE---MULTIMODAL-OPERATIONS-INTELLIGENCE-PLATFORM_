from typing import List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.api.deps import verify_site_access
from app.core.exceptions import ForbiddenError, NotFoundError
from app.models.inspections_media import Inspection, Job
from app.models.users_sites import SiteMembership, User
from app.schemas.jobs import JobCreate, JobResponse


class JobService:
    """Service handling asynchronous background jobs and execution status."""

    @staticmethod
    def _is_privileged(user: Optional[User]) -> bool:
        return user is not None and (user.role or "").lower() in ("admin", "manager", "supervisor")

    @classmethod
    def _authorize_inspection_job(cls, db: Session, inspection_id: Optional[uuid.UUID], current_user: Optional[User]) -> None:
        if current_user is None:
            return
        if inspection_id is None:
            if not cls._is_privileged(current_user):
                raise ForbiddenError(
                    message="Access denied: you do not have permission to access unassigned jobs."
                )
            return
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")
        verify_site_access(inspection.site_id, current_user, db)

    @classmethod
    def get_job(
        cls,
        db: Session,
        job_id: uuid.UUID,
        current_user: Optional[User] = None,
    ) -> JobResponse:
        """Fetch an individual job by its UUID with site-access enforcement."""
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise NotFoundError(message=f"Job '{job_id}' not found.")
        cls._authorize_inspection_job(db, job.inspection_id, current_user)
        return JobResponse.model_validate(job)

    @classmethod
    def list_jobs(
        cls,
        db: Session,
        *,
        current_user: Optional[User] = None,
        inspection_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[JobResponse], int]:
        """List jobs with pagination, optional filters, and site-scoped RBAC."""
        if inspection_id and current_user is not None:
            cls._authorize_inspection_job(db, inspection_id, current_user)

        query = db.query(Job)
        if current_user is not None and not cls._is_privileged(current_user):
            site_ids = [
                row[0]
                for row in db.query(SiteMembership.site_id)
                .filter(SiteMembership.user_id == current_user.id)
                .all()
            ]
            if not site_ids:
                return [], 0
            query = query.join(Inspection, Job.inspection_id == Inspection.id).filter(
                Inspection.site_id.in_(site_ids)
            )

        if inspection_id:
            query = query.filter(Job.inspection_id == inspection_id)
        if status:
            query = query.filter(Job.status == status.strip().lower())

        total = query.count()
        jobs = query.order_by(Job.created_at.desc()).offset(offset).limit(limit).all()
        return [JobResponse.model_validate(j) for j in jobs], total

    @classmethod
    def create_job(
        cls,
        db: Session,
        payload: JobCreate,
        current_user: Optional[User] = None,
    ) -> JobResponse:
        """Enqueue a new processing job."""
        if payload.inspection_id is not None:
            inspection = db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
            if not inspection:
                raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")
            if current_user is not None:
                verify_site_access(inspection.site_id, current_user, db)

        job = Job(
            inspection_id=payload.inspection_id,
            job_type=payload.job_type,
            status="queued",
            progress=0,
            current_stage="queued_for_worker",
            result_payload={"stage": "queued_for_worker"},
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return JobResponse.model_validate(job)
