from contextvars import ContextVar, Token
from typing import Any, Dict, List, Optional, Tuple
import uuid
from fastapi.encoders import jsonable_encoder
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from app.api.deps import _resolve_user_company_id, get_accessible_site_ids, verify_site_access
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.tracing import log_flow_step
from app.models.base import ist_now
from app.models.inspections_media import Inspection, Job
from app.models.users_sites import User
from app.schemas.jobs import JobCreate, JobResponse

_active_job_id: ContextVar[Optional[uuid.UUID]] = ContextVar("_active_job_id", default=None)


class JobService:
    """Service handling asynchronous and pipeline execution jobs across CV, OCR, Reports, Policies, and Agent/GenAI."""

    @staticmethod
    def _json_safe_payload(value: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Normalize UUIDs, datetimes, and other API values before JSON storage."""
        encoded = jsonable_encoder(value if isinstance(value, dict) else {})
        return encoded if isinstance(encoded, dict) else {}

    @staticmethod
    def has_active_job() -> bool:
        return _active_job_id.get() is not None

    @staticmethod
    def get_active_job_id() -> Optional[uuid.UUID]:
        return _active_job_id.get()

    @staticmethod
    def set_active_job_id(job_id: Optional[uuid.UUID]) -> Token[Optional[uuid.UUID]]:
        return _active_job_id.set(job_id)

    @staticmethod
    def reset_active_job_id(token: Token[Optional[uuid.UUID]]) -> None:
        _active_job_id.reset(token)

    @classmethod
    def start_job(
        cls,
        db: Session,
        *,
        job_type: str,
        inspection_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        stage: str = "running",
        progress: int = 10,
        result_payload: Optional[Dict[str, Any]] = None,
        commit: bool = False,
    ) -> Job:
        """Create and persist a Job row in processing state."""
        resolved_site_id = site_id
        if resolved_site_id is None and inspection_id is not None:
            insp = db.query(Inspection).filter(Inspection.id == inspection_id).first()
            if insp is not None:
                resolved_site_id = insp.site_id

        now = ist_now()
        payload = cls._json_safe_payload(result_payload)
        payload["stage"] = stage
        job = Job(
            id=uuid.uuid4(),
            inspection_id=inspection_id,
            site_id=resolved_site_id,
            user_id=user_id,
            job_type=job_type,
            status="processing",
            progress=max(0, min(int(progress), 100)),
            current_stage=stage,
            result_payload=payload,
            created_at=now,
            started_at=now,
        )
        # Keep non-SQLAlchemy snapshot so failure recording survives caller db.rollback().
        job._job_meta = {
            "id": job.id,
            "job_type": job_type,
            "inspection_id": inspection_id,
            "site_id": resolved_site_id,
            "user_id": user_id,
            "started_at": now,
        }
        db.add(job)
        if commit:
            db.commit()
        else:
            db.flush()
        log_flow_step(
            "JOB_START",
            f"Background job started : {job_type}",
            job_id=str(job.id),
            job_stage=stage,
            site_id=str(resolved_site_id) if resolved_site_id else None,
        )
        return job

    @classmethod
    def update_job_progress(
        cls,
        db: Session,
        job: Optional[Job],
        *,
        progress: int,
        stage: str,
        extra_payload: Optional[Dict[str, Any]] = None,
        commit: bool = False,
    ) -> None:
        """Update job progress and stage cleanly."""
        if job is None:
            return
        payload = cls._json_safe_payload(job.result_payload)
        if extra_payload:
            payload.update(cls._json_safe_payload(extra_payload))
        payload["stage"] = stage
        job.result_payload = payload
        job.current_stage = stage
        job.progress = max(0, min(int(progress), 100))
        if commit:
            db.commit()
        else:
            db.flush()

    @classmethod
    def complete_job(
        cls,
        db: Session,
        job: Optional[Job],
        *,
        result_payload: Optional[Dict[str, Any]] = None,
        stage: str = "completed",
        commit: bool = False,
    ) -> None:
        """Mark a Job row as completed with structured output payload."""
        if job is None:
            return
        now = ist_now()
        payload = cls._json_safe_payload(job.result_payload)
        if result_payload:
            payload.update(cls._json_safe_payload(result_payload))
        payload["stage"] = stage
        job.status = "completed"
        job.progress = 100
        job.current_stage = stage
        job.result_payload = payload
        job.error_message = None
        job.completed_at = now
        if commit:
            db.commit()
        else:
            db.flush()
        log_flow_step(
            "JOB_DONE",
            f"Background job completed : {job.job_type}",
            job_id=str(job.id),
            job_stage=stage,
        )

    @classmethod
    def fail_job(
        cls,
        db: Session,
        job: Optional[Job],
        *,
        error_message: str,
        stage: str = "failed",
        result_payload: Optional[Dict[str, Any]] = None,
        commit: bool = True,
    ) -> None:
        """Mark a Job row as failed; recreates row if caller rolled back uncommitted transaction."""
        if job is None:
            return
        now = ist_now()
        meta = dict(getattr(job, "_job_meta", None) or {})
        job_id = meta.get("id")
        if job_id is None:
            try:
                job_id = job.id
            except Exception:
                job_id = None

        existing = db.query(Job).filter(Job.id == job_id).first() if job_id is not None else None
        err_text = str(error_message)[:2000]
        if existing is not None:
            payload = cls._json_safe_payload(existing.result_payload)
            if result_payload:
                payload.update(cls._json_safe_payload(result_payload))
            payload["stage"] = stage
            existing.status = "failed"
            existing.progress = 0
            existing.current_stage = stage
            existing.result_payload = payload
            existing.error_message = err_text
            existing.completed_at = now
        else:
            payload = cls._json_safe_payload(result_payload)
            payload["stage"] = stage
            started_at = meta.get("started_at") or now
            failed_job = Job(
                id=job_id or uuid.uuid4(),
                inspection_id=meta.get("inspection_id"),
                site_id=meta.get("site_id"),
                user_id=meta.get("user_id"),
                job_type=str(meta.get("job_type") or "unknown_job"),
                status="failed",
                progress=0,
                current_stage=stage,
                result_payload=payload,
                error_message=err_text,
                created_at=started_at,
                started_at=started_at,
                completed_at=now,
            )
            db.add(failed_job)

        if commit:
            db.commit()
        else:
            db.flush()
        log_flow_step(
            "JOB_FAIL",
            f"Background job failed : {meta.get('job_type') or 'job'} - {err_text[:140]}",
            level="error",
            job_id=str(job_id) if job_id else None,
            job_stage=stage,
        )

    @staticmethod
    def _is_privileged(user: Optional[User]) -> bool:
        return user is not None and (user.role or "").lower() in ("super_admin", "admin", "manager", "supervisor")

    @classmethod
    def _authorize_inspection_job(cls, db: Session, inspection_id: Optional[uuid.UUID], current_user: Optional[User]) -> None:
        if current_user is None:
            return
        if inspection_id is None:
            if (current_user.role or "").lower() != "super_admin":
                raise ForbiddenError(
                    message="Access denied: you do not have permission to access unassigned jobs."
                )
            return
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")
        verify_site_access(inspection.site_id, current_user, db)

    @classmethod
    def _authorize_job(cls, db: Session, job: Job, current_user: Optional[User]) -> None:
        if current_user is None:
            return
        if job.inspection_id is not None:
            cls._authorize_inspection_job(db, job.inspection_id, current_user)
            return
        if job.site_id is not None:
            verify_site_access(job.site_id, current_user, db)
            return
        if job.user_id is not None:
            if job.user_id == current_user.id:
                return
            role = (current_user.role or "").lower()
            if role == "super_admin":
                return
            if cls._is_privileged(current_user):
                owner = db.query(User).filter(User.id == job.user_id).first()
                caller_company = _resolve_user_company_id(db, current_user)
                owner_company = _resolve_user_company_id(db, owner) if owner is not None else None
                if caller_company is not None and owner_company is not None and owner_company == caller_company:
                    return
            raise ForbiddenError(
                message="Access denied: you do not have permission to access another user's job."
            )
        # Unassigned job (no inspection/site/user): owner impossible, super_admin only.
        if (current_user.role or "").lower() != "super_admin":
            raise ForbiddenError(
                message="Access denied: you do not have permission to access unassigned jobs."
            )

    @classmethod
    def get_job(
        cls,
        db: Session,
        job_id: uuid.UUID,
        current_user: Optional[User] = None,
    ) -> JobResponse:
        """Fetch an individual job by its UUID with site/user-access enforcement."""
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise NotFoundError(message=f"Job '{job_id}' not found.")
        cls._authorize_job(db, job, current_user)
        return JobResponse.model_validate(job)

    @classmethod
    def list_jobs(
        cls,
        db: Session,
        *,
        current_user: Optional[User] = None,
        inspection_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        job_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[JobResponse], int]:
        """List jobs with pagination, optional filters, and site/user-scoped RBAC."""
        if inspection_id and current_user is not None:
            cls._authorize_inspection_job(db, inspection_id, current_user)
        if site_id and current_user is not None:
            verify_site_access(site_id, current_user, db)

        query = db.query(Job)
        if current_user is not None and (current_user.role or "").lower() != "super_admin":
            role = (current_user.role or "").lower()
            site_ids = get_accessible_site_ids(db, current_user) or []
            caller_company = None
            if role in ("admin", "manager", "supervisor"):
                caller_company = _resolve_user_company_id(db, current_user)
                if caller_company is None:
                    site_ids = []  # fail closed for unresolved privileged users
            user_owned_unscoped = (
                Job.inspection_id.is_(None)
                & Job.site_id.is_(None)
                & (Job.user_id == current_user.id)
            )
            conditions = [user_owned_unscoped]
            if site_ids:
                conditions.append(Inspection.site_id.in_(site_ids))
                conditions.append(Job.site_id.in_(site_ids))
            if caller_company is not None:
                # Jobs with no site linkage are scoped by the owner's company
                # (both sides non-NULL via the equality on a resolved company).
                has_site_link = or_(Job.site_id.is_not(None), Inspection.site_id.is_not(None))
                conditions.append(
                    and_(
                        ~has_site_link,
                        Job.inspection_id.is_(None),
                        Job.user_id.is_not(None),
                        User.company_id == caller_company,
                    )
                )
            query = query.outerjoin(Inspection, Job.inspection_id == Inspection.id).outerjoin(
                User, Job.user_id == User.id
            ).filter(or_(*conditions))

        if inspection_id:
            query = query.filter(Job.inspection_id == inspection_id)
        if site_id:
            query = query.filter(Job.site_id == site_id)
        if job_type:
            query = query.filter(Job.job_type == job_type.strip().lower())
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
        resolved_site_id = payload.site_id
        if payload.inspection_id is not None:
            inspection = db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
            if not inspection:
                raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")
            if current_user is not None:
                verify_site_access(inspection.site_id, current_user, db)
            resolved_site_id = inspection.site_id
        elif resolved_site_id is not None and current_user is not None:
            verify_site_access(resolved_site_id, current_user, db)

        job = Job(
            inspection_id=payload.inspection_id,
            site_id=resolved_site_id,
            user_id=current_user.id if current_user is not None else None,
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
