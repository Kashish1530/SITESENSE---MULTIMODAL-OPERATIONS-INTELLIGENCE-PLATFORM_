from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.api.deps import get_db, require_super_admin
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.models.system import AuditLog
from app.models.users_sites import Company, PlatformCompanyRequest, Site, User
from app.schemas.platform import (
    PlatformAdminCreate,
    PlatformAdminResponse,
    PlatformAdminUpdate,
    PlatformCompanyCreate,
    PlatformCompanyRequestCreate,
    PlatformCompanyRequestResponse,
    PlatformCompanyRequestUpdate,
    PlatformCompanyResponse,
    PlatformCompanyUpdate,
)
from app.services.audit_service import AuditService

router = APIRouter()


def _serialize_company(company: Company, sites_count: int = 0) -> PlatformCompanyResponse:
    created_dt = getattr(company, "created_at", None)
    return PlatformCompanyResponse(
        id=company.id,
        name=company.name,
        code=company.code,
        industry=company.industry or "warehouse",
        contact_person=company.contact_person,
        contact_email=company.contact_email,
        contact_phone=company.contact_phone,
        address=company.address,
        is_active=bool(company.is_active),
        status="Active" if company.is_active else "Inactive",
        created_date=created_dt.date().isoformat() if created_dt else "",
        sites_count=sites_count,
    )


def _serialize_request(req: PlatformCompanyRequest) -> PlatformCompanyRequestResponse:
    created_dt = getattr(req, "created_at", None)
    return PlatformCompanyRequestResponse(
        id=str(req.id),
        company_name=req.company_name,
        requester_name=req.requester_name,
        contact_email=req.contact_email,
        phone_number=req.phone_number,
        message=req.message,
        submitted_at=req.submitted_at or (created_dt.date().isoformat() if created_dt else ""),
        status=req.status or "pending",
        last_information_request_date=req.last_information_request_date,
        reminder_history=list(req.reminder_history or []),
        history=list(req.history or []),
        internal_review_notes=req.internal_review_notes,
    )


@router.get("/companies", summary="List Platform Companies")
def list_platform_companies(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, List[PlatformCompanyResponse]]:
    site_counts = dict(
        db.query(Site.company_id, func.count(Site.id))
        .filter(Site.company_id.isnot(None))
        .group_by(Site.company_id)
        .all()
    )
    rows = db.query(Company).order_by(Company.created_at.desc(), Company.name.asc()).all()
    return {
        "items": [_serialize_company(c, int(site_counts.get(c.id, 0))) for c in rows],
    }


@router.post(
    "/companies",
    response_model=PlatformCompanyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Company in Database",
)
def create_platform_company(
    payload: PlatformCompanyCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyResponse:
    clean_name = payload.name.strip()
    clean_code = payload.code.strip().upper()
    clean_email = str(payload.contact_email).strip().lower() if payload.contact_email else None

    if db.query(Company).filter(func.lower(Company.name) == clean_name.lower()).first():
        raise ConflictError(message=f"Company '{clean_name}' already exists.")
    if db.query(Company).filter(func.upper(Company.code) == clean_code).first():
        raise ConflictError(message=f"A company with code '{clean_code}' already exists.")
    if clean_email and db.query(Company).filter(func.lower(Company.contact_email) == clean_email).first():
        raise ConflictError(message="A company with this contact email already exists.")

    company = Company(
        name=clean_name,
        code=clean_code,
        industry=(payload.industry or "warehouse").strip().lower(),
        contact_person=payload.contact_person.strip() if payload.contact_person else None,
        contact_email=clean_email,
        contact_phone=payload.contact_phone.strip() if payload.contact_phone else None,
        address=payload.address.strip() if payload.address else None,
        is_active=payload.is_active,
    )
    db.add(company)
    db.flush()

    AuditService.record_event(
        db,
        action="company_created",
        entity_type="company",
        entity_id=company.id,
        user_id=admin_user.id,
        details={
            "category": "companies",
            "targetType": "Company",
            "targetName": company.name,
            "code": company.code,
            "contactEmail": company.contact_email,
        },
    )
    db.commit()
    db.refresh(company)
    return _serialize_company(company, 0)


@router.patch(
    "/companies/{company_id}",
    response_model=PlatformCompanyResponse,
    summary="Update Company in Database",
)
def update_platform_company(
    company_id: uuid.UUID,
    payload: PlatformCompanyUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyResponse:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise NotFoundError(message=f"Company '{company_id}' not found.")

    changed_fields: List[str] = []
    if payload.name is not None:
        clean_name = payload.name.strip()
        dup = db.query(Company).filter(func.lower(Company.name) == clean_name.lower(), Company.id != company.id).first()
        if dup:
            raise ConflictError(message=f"Company '{clean_name}' already exists.")
        if company.name != clean_name:
            company.name = clean_name
            changed_fields.append("name")

    if payload.code is not None:
        clean_code = payload.code.strip().upper()
        dup = db.query(Company).filter(func.upper(Company.code) == clean_code, Company.id != company.id).first()
        if dup:
            raise ConflictError(message="A company with this code already exists.")
        if company.code != clean_code:
            company.code = clean_code
            changed_fields.append("code")

    if payload.industry is not None:
        company.industry = payload.industry.strip().lower()
        changed_fields.append("industry")
    if payload.contact_person is not None:
        company.contact_person = payload.contact_person.strip() or None
        changed_fields.append("contactPerson")
    if payload.contact_email is not None:
        clean_email = str(payload.contact_email).strip().lower()
        dup = db.query(Company).filter(func.lower(Company.contact_email) == clean_email, Company.id != company.id).first()
        if dup:
            raise ConflictError(message="A company with this contact email already exists.")
        company.contact_email = clean_email
        changed_fields.append("contactEmail")
    if payload.contact_phone is not None:
        company.contact_phone = payload.contact_phone.strip() or None
        changed_fields.append("contactPhone")
    if payload.address is not None:
        company.address = payload.address.strip() or None
        changed_fields.append("address")

    action_name = "company_edited"
    if payload.is_active is not None and payload.is_active != company.is_active:
        company.is_active = payload.is_active
        action_name = "company_reactivated" if payload.is_active else "company_deactivated"

    AuditService.record_event(
        db,
        action=action_name,
        entity_type="company",
        entity_id=company.id,
        user_id=admin_user.id,
        details={
            "category": "companies",
            "targetType": "Company",
            "targetName": company.name,
            "changedFields": ", ".join(changed_fields) if changed_fields else action_name,
            "status": "Active" if company.is_active else "Inactive",
        },
    )
    db.commit()
    db.refresh(company)
    sites_count = db.query(Site).filter(Site.company_id == company.id).count()
    return _serialize_company(company, sites_count)


@router.get("/admins", summary="List Super Admins from Database")
def list_platform_admins(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, List[PlatformAdminResponse]]:
    rows = (
        db.query(User)
        .filter(func.lower(User.role) == "super_admin")
        .order_by(User.created_at.asc())
        .all()
    )
    return {
        "items": [
            PlatformAdminResponse(
                id=u.id,
                name=u.name,
                email=u.email,
                role="super_admin",
                is_active=bool(u.is_active),
                is_owner=(idx == 0 or u.email.lower() == "platform-admin@sitesense.demo"),
            )
            for idx, u in enumerate(rows)
        ]
    }


@router.post(
    "/admins",
    response_model=PlatformAdminResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Super Admin in Database",
)
def create_platform_admin(
    payload: PlatformAdminCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformAdminResponse:
    clean_email = str(payload.email).strip().lower()
    if db.query(User).filter(func.lower(User.email) == clean_email).first():
        raise ConflictError(message="An account with this email already exists.")

    new_admin = User(
        name=payload.name.strip(),
        email=clean_email,
        password_hash=hash_password(payload.password),
        role="super_admin",
        is_active=True,
        is_valid=True,
    )
    db.add(new_admin)
    db.flush()

    AuditService.record_event(
        db,
        action="administrator_added",
        entity_type="super_admin",
        entity_id=new_admin.id,
        user_id=admin_user.id,
        details={
            "category": "super_admins",
            "targetType": "Platform Administrator",
            "targetName": new_admin.name,
            "email": new_admin.email,
        },
    )
    db.commit()
    db.refresh(new_admin)
    return PlatformAdminResponse(
        id=new_admin.id,
        name=new_admin.name,
        email=new_admin.email,
        role="super_admin",
        is_active=True,
        is_owner=False,
    )


@router.patch(
    "/admins/{user_id}",
    response_model=PlatformAdminResponse,
    summary="Update Super Admin in Database",
)
def update_platform_admin(
    user_id: uuid.UUID,
    payload: PlatformAdminUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformAdminResponse:
    target = (
        db.query(User)
        .filter(User.id == user_id, func.lower(User.role) == "super_admin")
        .first()
    )
    if not target:
        raise NotFoundError(message="Platform administrator not found.")

    if payload.email is not None:
        clean_email = str(payload.email).strip().lower()
        dup = db.query(User).filter(func.lower(User.email) == clean_email, User.id != target.id).first()
        if dup:
            raise ConflictError(message="An account with this email already exists.")
        target.email = clean_email

    if payload.name is not None:
        target.name = payload.name.strip()
    if payload.password:
        target.password_hash = hash_password(payload.password)
        target.token_version = (target.token_version or 0) + 1

    action_name = "administrator_edited"
    if payload.is_active is not None and payload.is_active != target.is_active:
        if not payload.is_active:
            if target.email.lower() == "platform-admin@sitesense.demo":
                raise ForbiddenError(message="The platform owner cannot be deactivated.")
            active_count = (
                db.query(User)
                .filter(func.lower(User.role) == "super_admin", User.is_active.is_(True))
                .count()
            )
            if active_count <= 1:
                raise ForbiddenError(message="At least one active platform administrator is required.")
        target.is_active = payload.is_active
        action_name = "administrator_reactivated" if payload.is_active else "administrator_deactivated"

    AuditService.record_event(
        db,
        action=action_name,
        entity_type="super_admin",
        entity_id=target.id,
        user_id=admin_user.id,
        details={
            "category": "super_admins",
            "targetType": "Platform Administrator",
            "targetName": target.name,
            "email": target.email,
        },
    )
    db.commit()
    db.refresh(target)
    return PlatformAdminResponse(
        id=target.id,
        name=target.name,
        email=target.email,
        role="super_admin",
        is_active=bool(target.is_active),
        is_owner=(target.email.lower() == "platform-admin@sitesense.demo"),
    )


@router.get("/requests", summary="List Company Onboarding Requests from Database")
def list_platform_requests(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, List[PlatformCompanyRequestResponse]]:
    rows = db.query(PlatformCompanyRequest).order_by(PlatformCompanyRequest.created_at.desc()).all()
    return {"items": [_serialize_request(r) for r in rows]}


@router.post(
    "/requests",
    response_model=PlatformCompanyRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Company Onboarding Request",
)
def create_platform_request(
    payload: PlatformCompanyRequestCreate,
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyRequestResponse:
    req = PlatformCompanyRequest(
        company_name=payload.company_name.strip(),
        requester_name=payload.requester_name.strip(),
        contact_email=str(payload.contact_email).strip().lower(),
        phone_number=payload.phone_number.strip() if payload.phone_number else None,
        message=payload.message.strip(),
        submitted_at=datetime.now(timezone.utc).date().isoformat(),
        status="pending",
        reminder_history=[],
        history=[],
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return _serialize_request(req)


@router.patch(
    "/requests/{request_id}",
    response_model=PlatformCompanyRequestResponse,
    summary="Update Company Onboarding Request in Database",
)
def update_platform_request(
    request_id: str,
    payload: PlatformCompanyRequestUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> PlatformCompanyRequestResponse:
    req = db.query(PlatformCompanyRequest).filter(PlatformCompanyRequest.id == request_id).first()
    if not req:
        raise NotFoundError(message="Company request not found.")

    if payload.status is not None:
        req.status = payload.status
    if payload.internal_review_notes is not None:
        req.internal_review_notes = payload.internal_review_notes
    if payload.last_information_request_date is not None:
        req.last_information_request_date = payload.last_information_request_date
    if payload.reminder_history is not None:
        req.reminder_history = payload.reminder_history
    if payload.history is not None:
        req.history = payload.history

    try:
        parsed_entity_id: Optional[uuid.UUID] = uuid.UUID(str(req.id))
    except ValueError:
        parsed_entity_id = None

    AuditService.record_event(
        db,
        action="company_request_updated",
        entity_type="platform_company_request",
        entity_id=parsed_entity_id,
        user_id=admin_user.id,
        details={
            "category": "company_requests",
            "targetType": "Company Request",
            "targetId": str(req.id),
            "targetName": req.company_name,
            "status": req.status,
        },
    )
    db.commit()
    db.refresh(req)
    return _serialize_request(req)


@router.get("/audit-logs", summary="List Platform Audit Logs from Database")
def list_platform_audit_logs(
    _admin: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, List[Dict[str, Any]]]:
    platform_entities = (
        "company",
        "super_admin",
        "platform_company_request",
        "invitation",
        "platform_settings",
        "site",
        "user",
    )
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.entity_type.in_(platform_entities))
        .order_by(AuditLog.created_at.desc())
        .limit(100)
        .all()
    )
    user_ids = {r.user_id for r in rows if r.user_id}
    users_by_id = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}
        if user_ids
        else {}
    )
    items = []
    for row in rows:
        details = row.details if isinstance(row.details, dict) else {}
        actor = users_by_id.get(row.user_id)
        items.append(
            {
                "id": str(row.id),
                "category": details.get("category") or "companies",
                "action": row.action,
                "actor": {
                    "id": str(actor.id) if actor else str(row.user_id or "SYSTEM"),
                    "name": actor.name if actor else "Platform System",
                    "email": actor.email if actor else "system@sitesense.io",
                },
                "targetType": details.get("targetType") or row.entity_type,
                "targetId": str(details.get("targetId") or row.entity_id or ""),
                "targetName": details.get("targetName") or details.get("name") or str(row.entity_id or row.entity_type),
                "timestamp": row.created_at.isoformat() if row.created_at else "",
                "details": {
                    k: v
                    for k, v in details.items()
                    if k not in ("category", "targetType", "targetId", "targetName") and v is not None
                },
            }
        )
    return {"items": items}
