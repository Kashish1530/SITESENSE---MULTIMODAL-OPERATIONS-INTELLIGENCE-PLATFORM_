from typing import List, Optional, Tuple
import uuid
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from app.api.deps import (
    _resolve_user_company_id,
    get_accessible_site_ids,
    get_manager_team_user_ids,
    get_other_company_manager_ids,
    verify_inspection_access,
    verify_site_access,
)
from app.core.exceptions import ForbiddenError, NotFoundError
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import User
from app.schemas.findings import FindingCreate, FindingResponse, FindingUpdate


class FindingService:
    """Service handling compliance findings and defect outcomes."""

    @staticmethod
    def _resolve_finding_site(db: Session, finding: Finding):
        site_id = finding.site_id
        inspection = None
        if finding.inspection_id is not None:
            inspection = db.query(Inspection).filter(Inspection.id == finding.inspection_id).first()
        if site_id is None and inspection is not None:
            site_id = inspection.site_id
        return site_id, inspection

    @classmethod
    def _verify_finding_access(cls, db: Session, finding: Finding, current_user: User) -> None:
        role = (current_user.role or "").lower()
        if role == "super_admin":
            return
        site_id, inspection = cls._resolve_finding_site(db, finding)
        if site_id is not None:
            verify_site_access(site_id, current_user, db)
            return
        # Unresolvable site: fail closed unless the caller owns the inspection.
        if inspection is not None and inspection.user_id == current_user.id:
            return
        raise ForbiddenError(
            message="Access denied: finding site cannot be resolved for your scope.",
            detail={"finding_id": str(finding.id), "user_id": str(current_user.id)},
        )

    @classmethod
    def get_finding(
        cls, db: Session, finding_id: uuid.UUID, current_user: Optional[User] = None
    ) -> FindingResponse:
        """Fetch a specific compliance finding by UUID with site access verification."""
        finding = db.query(Finding).filter(Finding.id == finding_id).first()
        if not finding:
            raise NotFoundError(message=f"Finding '{finding_id}' not found.")
        if current_user is not None:
            role_low = (current_user.role or "").strip().lower()
            if role_low != "super_admin":
                site_id = finding.site_id
                inspection = (
                    db.query(Inspection).filter(Inspection.id == finding.inspection_id).first()
                    if finding.inspection_id is not None
                    else None
                )
                if inspection is not None:
                    verify_inspection_access(db, inspection, current_user)
                elif site_id is not None:
                    verify_site_access(site_id, current_user, db)
                else:
                    raise ForbiddenError(
                        message="Access denied: finding site cannot be resolved for your scope.",
                        detail={"finding_id": str(finding.id), "user_id": str(current_user.id)},
                    )
        return cls._serialize_findings(db, [finding])[0]

    @classmethod
    def list_findings(
        cls,
        db: Session,
        *,
        current_user: Optional[User] = None,
        inspection_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[FindingResponse], int]:
        """List compliance findings scoped by site access for all roles except super_admin."""
        if site_id is not None and current_user is not None:
            verify_site_access(site_id, current_user, db)

        query = db.query(Finding)
        joined_insp = False
        if current_user is not None:
            role_low = (current_user.role or "").lower()
            if role_low == "super_admin":
                pass  # explicit global access
            else:
                member_site_ids = get_accessible_site_ids(db, current_user) or []
                company_unresolved = (
                    role_low in ("admin", "manager", "supervisor")
                    and _resolve_user_company_id(db, current_user) is None
                )
                if company_unresolved:
                    member_site_ids = []
                query = query.outerjoin(Inspection, Finding.inspection_id == Inspection.id)
                joined_insp = True
                if role_low == "manager":
                    if company_unresolved:
                        query = query.filter(False)
                    else:
                        team_ids = get_manager_team_user_ids(db, current_user)
                        other_mgr_ids = get_other_company_manager_ids(db, current_user)
                        site_clause = (
                            and_(
                                func.coalesce(Finding.site_id, Inspection.site_id).in_(member_site_ids),
                                or_(Inspection.user_id.is_(None), Inspection.user_id.notin_(other_mgr_ids))
                                if other_mgr_ids
                                else True,
                            )
                            if member_site_ids
                            else False
                        )
                        team_clause = Inspection.user_id.in_(team_ids) if team_ids else False
                        query = query.filter(or_(team_clause, site_clause))
                else:
                    query = query.filter(
                        func.coalesce(Finding.site_id, Inspection.site_id).in_(member_site_ids)
                        if member_site_ids
                        else False
                    )
        if site_id:
            if not joined_insp:
                query = query.outerjoin(Inspection, Finding.inspection_id == Inspection.id)
            query = query.filter(func.coalesce(Finding.site_id, Inspection.site_id) == site_id)
        if inspection_id:
            # Scoping above already limits results to caller-accessible sites,
            # so an inspection_id outside that scope yields no findings.
            query = query.filter(Finding.inspection_id == inspection_id)
        if status:
            query = query.filter(Finding.status == status.strip().lower())
        if severity:
            query = query.filter(Finding.severity == severity.strip().lower())

        total = query.count()
        findings = query.order_by(Finding.created_at.desc()).offset(offset).limit(limit).all()
        return cls._serialize_findings(db, findings), total

    @classmethod
    def _serialize_findings(cls, db: Session, findings: List[Finding]) -> List[FindingResponse]:
        """Serialize findings with originating media provenance (site, user, timestamp, device, GPS)."""
        if not findings:
            return []
        from app.services.detection_service import DetectionService

        media_ids = list({f.media_id for f in findings if f.media_id is not None})
        media_by_id = (
            {m.id: m for m in db.query(Media).filter(Media.id.in_(media_ids)).all()}
            if media_ids
            else {}
        )
        items: List[FindingResponse] = []
        for f in findings:
            resp = FindingResponse.model_validate(f)
            m_obj = media_by_id.get(f.media_id) if f.media_id is not None else None
            if m_obj is not None:
                resp.media_metadata = DetectionService.build_media_provenance(
                    m_obj, site_id=f.site_id or m_obj.site_id
                )
            elif f.site_id is not None:
                resp.media_metadata = {
                    "media_id": str(f.media_id) if f.media_id else None,
                    "site_id": str(f.site_id),
                    "uploaded_by": None,
                    "captured_at": f.created_at.isoformat() if f.created_at else None,
                    "uploaded_at": None,
                    "device_type": None,
                    "gps": None,
                }
            items.append(resp)
        return items

    @classmethod
    def create_finding(
        cls, db: Session, payload: FindingCreate, current_user: Optional[User] = None
    ) -> FindingResponse:
        """Create a new finding linked to an inspection and rule after verifying site access."""
        inspection = db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")
        if current_user is not None:
            verify_site_access(inspection.site_id, current_user, db)

        rule = db.query(Rule).filter(Rule.id == payload.rule_id).first()
        if not rule:
            raise NotFoundError(message=f"Rule '{payload.rule_id}' not found.")

        finding = Finding(
            inspection_id=payload.inspection_id,
            site_id=inspection.site_id,
            rule_id=payload.rule_id,
            status=payload.status.lower(),
            evidence_ids=payload.evidence_ids,
            reasoning=payload.reasoning,
            severity=payload.severity.lower(),
        )
        db.add(finding)
        db.commit()
        db.refresh(finding)
        return cls._serialize_findings(db, [finding])[0]

    @classmethod
    def update_finding(
        cls,
        db: Session,
        finding_id: uuid.UUID,
        payload: FindingUpdate,
        current_user: Optional[User] = None,
    ) -> FindingResponse:
        """Update an existing finding's status, severity, or reasoning."""
        finding = db.query(Finding).filter(Finding.id == finding_id).first()
        if not finding:
            raise NotFoundError(message=f"Finding '{finding_id}' not found.")
        if current_user is not None:
            cls._verify_finding_access(db, finding, current_user)

        if payload.status is not None:
            finding.status = payload.status.lower()
        if payload.severity is not None:
            finding.severity = payload.severity.lower()
        if payload.reasoning is not None:
            finding.reasoning = payload.reasoning
        if payload.evidence_ids is not None:
            finding.evidence_ids = payload.evidence_ids

        db.commit()
        db.refresh(finding)
        return cls._serialize_findings(db, [finding])[0]
