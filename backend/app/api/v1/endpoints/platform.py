from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from app.api.deps import get_db, require_super_admin
from app.config.settings import get_settings
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.models.account_setup import AccountSetupToken
from app.models.agent_review import AgentRun, AgentToolCall, ChatMessage, ChatSession, Review, Ticket
from app.models.computer_vision import Detection, ObstacleClassification, TrackingResult, ZoneConfig
from app.models.inspections_media import Inspection, Job, Media
from app.models.knowledge_compliance import Extraction, Finding, Policy, PolicyChunk, Rule
from app.models.site_text_intelligence import (
    SiteTextComplianceCheck,
    SiteTextEntity,
    SiteTextGenAIContext,
    SiteTextReport,
    SiteTextReviewQueue,
)
from app.models.system import AuditLog, Notification, Report
from app.models.users_sites import Company, PlatformCompanyRequest, RefreshToken, Site, SiteMembership, User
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

    created_admin_id: Optional[uuid.UUID] = None
    if clean_email:
        existing_user = db.query(User).filter(func.lower(User.email) == clean_email).first()
        if existing_user:
            if (existing_user.role or "").lower() == "super_admin":
                raise ConflictError(message="A Super Admin account already uses this email.")
            existing_user.company_id = company.id
            existing_user.company_name = company.name
            if not existing_user.supervision:
                existing_user.supervision = admin_user.name
            if payload.password:
                existing_user.password_hash = hash_password(payload.password)
                existing_user.token_version = (existing_user.token_version or 0) + 1
            company.user_id = existing_user.id
            created_admin_id = existing_user.id
        else:
            contact_name = (payload.contact_person or "").strip() or clean_name
            name_parts = contact_name.split(None, 1)
            first_name = name_parts[0]
            last_name = name_parts[1] if len(name_parts) > 1 else None
            chosen_pw = payload.password or get_settings().DEFAULT_DEMO_PASSWORD or "SiteSense@2026"
            company_admin = User(
                first_name=first_name,
                last_name=last_name,
                email=clean_email,
                password_hash=hash_password(chosen_pw),
                role="admin",
                company_id=company.id,
                company_name=company.name,
                supervision=admin_user.name,
                city=company.address,
                is_active=bool(payload.is_active),
                is_valid=True,
            )
            db.add(company_admin)
            db.flush()
            company.user_id = company_admin.id
            created_admin_id = company_admin.id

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
            "companyAdminUserId": str(created_admin_id) if created_admin_id else None,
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
    if payload.password:
        linked_admin = None
        if company.user_id:
            linked_admin = (
                db.query(User)
                .filter(User.id == company.user_id, func.lower(User.role) != "super_admin")
                .first()
            )
        if not linked_admin and company.contact_email:
            linked_admin = (
                db.query(User)
                .filter(
                    func.lower(User.email) == company.contact_email.lower(),
                    func.lower(User.role) != "super_admin",
                )
                .first()
            )
        if linked_admin:
            linked_admin.password_hash = hash_password(payload.password)
            linked_admin.token_version = (linked_admin.token_version or 0) + 1
            changed_fields.append("password")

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


def _delete_company_and_related_data(db: Session, company: Company) -> Dict[str, int]:
    """Delete a company and all associated sites, users, operational data, and logs."""
    company_name = (company.name or "").strip()
    contact_email = (company.contact_email or "").strip().lower()

    initial_site_ids = {
        r[0] for r in db.query(Site.id).filter(Site.company_id == company.id).all()
    }

    user_filters = [User.company_id == company.id]
    if company.user_id is not None:
        user_filters.append(User.id == company.user_id)
    if company_name:
        user_filters.append(
            func.lower(func.coalesce(User.company_name, "")) == company_name.lower()
        )
    if initial_site_ids:
        member_user_ids = [
            r[0]
            for r in db.query(SiteMembership.user_id)
            .filter(SiteMembership.site_id.in_(initial_site_ids))
            .distinct()
            .all()
        ]
        if member_user_ids:
            user_filters.append(User.id.in_(member_user_ids))

    user_ids = [
        r[0]
        for r in db.query(User.id)
        .filter(or_(*user_filters), func.lower(User.role) != "super_admin")
        .all()
    ]
    if user_ids:
        supervisor_names = [
            f"{(fn or '').strip()} {(ln or '').strip()}".strip().lower()
            for fn, ln in db.query(User.first_name, User.last_name)
            .filter(User.id.in_(user_ids))
            .all()
        ]
        supervisor_names = [n for n in supervisor_names if n]
        if supervisor_names:
            sub_user_ids = [
                r[0]
                for r in db.query(User.id)
                .filter(
                    func.lower(func.coalesce(User.supervision, "")).in_(supervisor_names),
                    func.lower(User.role) != "super_admin",
                )
                .all()
            ]
            user_ids = list(set(user_ids) | set(sub_user_ids))

    site_id_set = set(initial_site_ids)
    if user_ids:
        site_id_set.update(
            r[0] for r in db.query(Site.id).filter(Site.user_id.in_(user_ids)).all()
        )
        site_id_set.update(
            r[0]
            for r in db.query(SiteMembership.site_id)
            .filter(SiteMembership.user_id.in_(user_ids))
            .distinct()
            .all()
        )
    site_ids = list(site_id_set)

    insp_filters = []
    if site_ids:
        insp_filters.append(Inspection.site_id.in_(site_ids))
    if user_ids:
        insp_filters.append(Inspection.user_id.in_(user_ids))
    inspection_ids = (
        [r[0] for r in db.query(Inspection.id).filter(or_(*insp_filters)).all()]
        if insp_filters
        else []
    )

    media_filters = []
    if site_ids:
        media_filters.append(Media.site_id.in_(site_ids))
    if inspection_ids:
        media_filters.append(Media.inspection_id.in_(inspection_ids))
    if user_ids:
        media_filters.append(Media.uploaded_by.in_(user_ids))
    media_ids = (
        [r[0] for r in db.query(Media.id).filter(or_(*media_filters)).all()]
        if media_filters
        else []
    )

    policy_ids = (
        [r[0] for r in db.query(Policy.id).filter(Policy.site_id.in_(site_ids)).all()]
        if site_ids
        else []
    )
    rule_ids = (
        [r[0] for r in db.query(Rule.id).filter(Rule.policy_id.in_(policy_ids)).all()]
        if policy_ids
        else []
    )

    finding_filters = []
    if site_ids:
        finding_filters.append(Finding.site_id.in_(site_ids))
    if inspection_ids:
        finding_filters.append(Finding.inspection_id.in_(inspection_ids))
    if media_ids:
        finding_filters.append(Finding.media_id.in_(media_ids))
    if rule_ids:
        finding_filters.append(Finding.rule_id.in_(rule_ids))
    finding_ids = (
        [r[0] for r in db.query(Finding.id).filter(or_(*finding_filters)).all()]
        if finding_filters
        else []
    )

    chat_filters = []
    if site_ids:
        chat_filters.append(ChatSession.site_id.in_(site_ids))
    if user_ids:
        chat_filters.append(ChatSession.user_id.in_(user_ids))
    chat_session_ids = (
        [r[0] for r in db.query(ChatSession.id).filter(or_(*chat_filters)).all()]
        if chat_filters
        else []
    )

    run_filters = []
    if user_ids:
        run_filters.append(AgentRun.user_id.in_(user_ids))
    if chat_session_ids:
        run_filters.append(AgentRun.session_id.in_(chat_session_ids))
    agent_run_ids = (
        [r[0] for r in db.query(AgentRun.id).filter(or_(*run_filters)).all()]
        if run_filters
        else []
    )

    # 1. Site Text Intelligence (OCR reports & children)
    ocr_filters = []
    if site_ids:
        ocr_filters.append(SiteTextReport.site_id.in_([str(s) for s in site_ids]))
    if inspection_ids:
        ocr_filters.append(SiteTextReport.inspection_id.in_([str(i) for i in inspection_ids]))
    if ocr_filters:
        ocr_report_ids = [
            r[0] for r in db.query(SiteTextReport.report_id).filter(or_(*ocr_filters)).all()
        ]
        if ocr_report_ids:
            db.query(SiteTextReviewQueue).filter(
                SiteTextReviewQueue.report_id.in_(ocr_report_ids)
            ).delete(synchronize_session=False)
            db.query(SiteTextComplianceCheck).filter(
                SiteTextComplianceCheck.report_id.in_(ocr_report_ids)
            ).delete(synchronize_session=False)
            db.query(SiteTextGenAIContext).filter(
                SiteTextGenAIContext.report_id.in_(ocr_report_ids)
            ).delete(synchronize_session=False)
            db.query(SiteTextEntity).filter(
                SiteTextEntity.report_id.in_(ocr_report_ids)
            ).delete(synchronize_session=False)
            db.query(SiteTextReport).filter(
                SiteTextReport.report_id.in_(ocr_report_ids)
            ).delete(synchronize_session=False)

    # 2. Tickets, Reviews, Agent & Chat
    ticket_filters = []
    if site_ids:
        ticket_filters.append(Ticket.site_id.in_(site_ids))
    if inspection_ids:
        ticket_filters.append(Ticket.inspection_id.in_(inspection_ids))
    if finding_ids:
        ticket_filters.append(Ticket.finding_id.in_(finding_ids))
    if user_ids:
        ticket_filters.extend([
            Ticket.created_by.in_(user_ids),
            Ticket.assigned_to.in_(user_ids),
            Ticket.approved_by.in_(user_ids),
        ])
    if ticket_filters:
        db.query(Ticket).filter(or_(*ticket_filters)).delete(synchronize_session=False)

    review_filters = []
    if site_ids:
        review_filters.append(Review.site_id.in_(site_ids))
    if inspection_ids:
        review_filters.append(Review.inspection_id.in_(inspection_ids))
    if user_ids:
        review_filters.append(Review.reviewer_id.in_(user_ids))
    if review_filters:
        db.query(Review).filter(or_(*review_filters)).delete(synchronize_session=False)

    if agent_run_ids:
        db.query(AgentToolCall).filter(
            AgentToolCall.agent_run_id.in_(agent_run_ids)
        ).delete(synchronize_session=False)
        db.query(AgentRun).filter(AgentRun.id.in_(agent_run_ids)).delete(
            synchronize_session=False
        )

    msg_filters = []
    if chat_session_ids:
        msg_filters.append(ChatMessage.session_id.in_(chat_session_ids))
    if site_ids:
        msg_filters.append(ChatMessage.site_id.in_(site_ids))
    if user_ids:
        msg_filters.append(ChatMessage.user_id.in_(user_ids))
    if media_ids:
        msg_filters.append(ChatMessage.attached_media_id.in_(media_ids))
    if msg_filters:
        db.query(ChatMessage).filter(or_(*msg_filters)).delete(synchronize_session=False)
    if chat_session_ids:
        db.query(ChatSession).filter(ChatSession.id.in_(chat_session_ids)).delete(
            synchronize_session=False
        )

    # 3. Findings, CV detections/classifications/tracking, Extractions, Rules, Policies
    if finding_ids:
        db.query(Finding).filter(Finding.id.in_(finding_ids)).delete(synchronize_session=False)

    cv_filters_media_site = lambda model: (
        [model.media_id.in_(media_ids)] if media_ids else []
    ) + ([model.site_id.in_(site_ids)] if site_ids else [])

    for cv_model in (ObstacleClassification, Detection, TrackingResult):
        f = cv_filters_media_site(cv_model)
        if cv_model is ObstacleClassification and inspection_ids:
            f.append(ObstacleClassification.inspection_id.in_(inspection_ids))
        if f:
            db.query(cv_model).filter(or_(*f)).delete(synchronize_session=False)

    ext_filters = []
    if media_ids:
        ext_filters.append(Extraction.media_id.in_(media_ids))
    if user_ids:
        ext_filters.append(Extraction.reviewed_by.in_(user_ids))
    if ext_filters:
        db.query(Extraction).filter(or_(*ext_filters)).delete(synchronize_session=False)

    if site_ids:
        db.query(ZoneConfig).filter(ZoneConfig.site_id.in_(site_ids)).delete(
            synchronize_session=False
        )
    if rule_ids:
        db.query(Rule).filter(Rule.id.in_(rule_ids)).delete(synchronize_session=False)
    if policy_ids:
        db.query(PolicyChunk).filter(PolicyChunk.policy_id.in_(policy_ids)).delete(
            synchronize_session=False
        )
        db.query(Policy).filter(Policy.id.in_(policy_ids)).delete(synchronize_session=False)

    # 4. Jobs, Media, Inspections
    if inspection_ids:
        db.query(Job).filter(Job.inspection_id.in_(inspection_ids)).delete(
            synchronize_session=False
        )

    if media_ids:
        db.query(Media).filter(Media.id.in_(media_ids)).delete(synchronize_session=False)
    if inspection_ids:
        db.query(Inspection).filter(Inspection.id.in_(inspection_ids)).delete(
            synchronize_session=False
        )

    # 5. Reports, Notifications, Audit logs, Auth tokens, Site memberships, Onboarding requests
    report_filters = []
    if site_ids:
        report_filters.append(Report.site_id.in_(site_ids))
    if inspection_ids:
        report_filters.append(Report.inspection_id.in_(inspection_ids))
    if user_ids:
        report_filters.append(Report.generated_by.in_(user_ids))
    if report_filters:
        db.query(Report).filter(or_(*report_filters)).delete(synchronize_session=False)

    if user_ids:
        db.query(Notification).filter(Notification.user_id.in_(user_ids)).delete(
            synchronize_session=False
        )
        db.query(AccountSetupToken).filter(AccountSetupToken.user_id.in_(user_ids)).delete(
            synchronize_session=False
        )
        db.query(RefreshToken).filter(RefreshToken.user_id.in_(user_ids)).delete(
            synchronize_session=False
        )

    audit_filters = [and_(AuditLog.entity_type == "company", AuditLog.entity_id == company.id)]
    if user_ids:
        audit_filters.append(AuditLog.user_id.in_(user_ids))
    if site_ids:
        audit_filters.append(AuditLog.entity_id.in_(site_ids))
    db.query(AuditLog).filter(or_(*audit_filters)).delete(synchronize_session=False)

    mem_filters = []
    if site_ids:
        mem_filters.append(SiteMembership.site_id.in_(site_ids))
    if user_ids:
        mem_filters.append(SiteMembership.user_id.in_(user_ids))
    if mem_filters:
        db.query(SiteMembership).filter(or_(*mem_filters)).delete(synchronize_session=False)

    req_filters = []
    if company_name:
        req_filters.append(func.lower(PlatformCompanyRequest.company_name) == company_name.lower())
    if contact_email:
        req_filters.append(func.lower(PlatformCompanyRequest.contact_email) == contact_email)
    if req_filters:
        db.query(PlatformCompanyRequest).filter(or_(*req_filters)).delete(
            synchronize_session=False
        )

    # 6. Sites, Users, and Company
    if site_ids:
        db.query(Site).filter(Site.id.in_(site_ids)).delete(synchronize_session=False)
    if user_ids:
        db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)

    db.delete(company)
    return {"sitesDeleted": len(site_ids), "usersDeleted": len(user_ids)}


@router.delete(
    "/companies/{company_id}",
    summary="Delete Company and All Related Data from Database",
)
def delete_platform_company(
    company_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise NotFoundError(message=f"Company '{company_id}' not found.")

    company_name = company.name
    company_code = company.code
    summary = _delete_company_and_related_data(db, company)

    AuditService.record_event(
        db,
        action="company_deleted",
        entity_type="company",
        entity_id=company_id,
        user_id=admin_user.id,
        details={
            "category": "companies",
            "targetType": "Company",
            "targetName": company_name,
            "code": company_code,
            **summary,
        },
    )
    db.commit()
    return {"deleted": True, "id": str(company_id), **summary}


def _serialize_admin(u: User, is_owner: bool) -> PlatformAdminResponse:
    return PlatformAdminResponse(
        id=u.id,
        first_name=u.first_name,
        last_name=u.last_name,
        name=u.name,
        email=u.email,
        role="super_admin",
        gender=u.gender,
        supervision=u.supervision,
        company_name=u.company_name,
        city=u.city,
        state=u.state,
        country=u.country,
        pincode=u.pincode,
        is_active=bool(u.is_active),
        is_owner=is_owner,
    )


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
            _serialize_admin(
                u,
                is_owner=(idx == 0),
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

    if payload.first_name and payload.first_name.strip():
        first_name = payload.first_name.strip()
        last_name = (payload.last_name or "").strip() or None
    else:
        parts = (payload.name or "").strip().split(None, 1)
        first_name = parts[0] if parts else "Super"
        last_name = parts[1] if len(parts) > 1 else None

    supervision_name = (payload.supervision or "").strip() or None

    new_admin = User(
        first_name=first_name,
        last_name=last_name,
        email=clean_email,
        password_hash=hash_password(payload.password),
        role="super_admin",
        gender=payload.gender.strip() if payload.gender and payload.gender.strip() else None,
        supervision=supervision_name,
        company_name=payload.company_name.strip() if payload.company_name and payload.company_name.strip() else None,
        city=payload.city.strip() if payload.city and payload.city.strip() else None,
        state=payload.state.strip() if payload.state and payload.state.strip() else None,
        country=payload.country.strip() if payload.country and payload.country.strip() else None,
        pincode=payload.pincode.strip() if payload.pincode and payload.pincode.strip() else None,
        is_active=True,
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
            "supervision": new_admin.supervision,
        },
    )
    db.commit()
    db.refresh(new_admin)
    return _serialize_admin(new_admin, is_owner=False)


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

    if payload.first_name is not None:
        target.first_name = payload.first_name.strip() or target.first_name
    if payload.last_name is not None:
        target.last_name = payload.last_name.strip() or None
    if payload.name is not None and payload.first_name is None:
        target.name = payload.name.strip()
    if payload.gender is not None:
        target.gender = payload.gender.strip() or None
    if payload.supervision is not None:
        target.supervision = payload.supervision.strip() or None
    if payload.company_name is not None:
        target.company_name = payload.company_name.strip() or None
    if payload.city is not None:
        target.city = payload.city.strip() or None
    if payload.state is not None:
        target.state = payload.state.strip() or None
    if payload.country is not None:
        target.country = payload.country.strip() or None
    if payload.pincode is not None:
        target.pincode = payload.pincode.strip() or None
    if payload.password:
        target.password_hash = hash_password(payload.password)
        target.token_version = (target.token_version or 0) + 1

    owner_row = (
        db.query(User.id)
        .filter(func.lower(User.role) == "super_admin")
        .order_by(User.created_at.asc())
        .first()
    )
    target_is_owner = bool(owner_row and target.id == owner_row[0])

    action_name = "administrator_edited"
    if payload.is_active is not None and payload.is_active != target.is_active:
        if not payload.is_active:
            if target_is_owner:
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
    return _serialize_admin(
        target,
        is_owner=target_is_owner,
    )


@router.delete(
    "/admins/{user_id}",
    summary="Delete Super Admin from Database",
)
def delete_platform_admin(
    user_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = (
        db.query(User)
        .filter(User.id == user_id, func.lower(User.role) == "super_admin")
        .first()
    )
    if not target:
        raise NotFoundError(message="Platform administrator not found.")

    owner_row = (
        db.query(User.id)
        .filter(func.lower(User.role) == "super_admin")
        .order_by(User.created_at.asc())
        .first()
    )
    if owner_row and target.id == owner_row[0]:
        raise ForbiddenError(message="The platform owner cannot be deleted.")
    if target.id == admin_user.id:
        raise ForbiddenError(message="You cannot delete your own active Super Admin account.")

    if target.is_active:
        active_count = (
            db.query(User)
            .filter(func.lower(User.role) == "super_admin", User.is_active.is_(True))
            .count()
        )
        if active_count <= 1:
            raise ForbiddenError(message="At least one active platform administrator is required.")

    target_name = target.name
    target_email = target.email

    db.query(RefreshToken).filter(RefreshToken.user_id == target.id).delete(
        synchronize_session=False
    )
    db.query(AuditLog).filter(AuditLog.user_id == target.id).update(
        {AuditLog.user_id: None}, synchronize_session=False
    )

    AuditService.record_event(
        db,
        action="administrator_deleted",
        entity_type="super_admin",
        entity_id=target.id,
        user_id=admin_user.id,
        details={
            "category": "super_admins",
            "targetType": "Platform Administrator",
            "targetName": target_name,
            "email": target_email,
        },
    )
    db.delete(target)
    db.commit()
    return {"deleted": True, "id": str(user_id)}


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
