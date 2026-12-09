from typing import Any, Dict, List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.core.security import hash_password
from app.models.agent_review import Ticket
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding
from app.models.system import AuditLog
from app.models.users_sites import Company, Site, SiteMembership, User
from app.schemas.admin import (
    AdminStatsResponse,
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
    AuditLogResponse,
)


class AdminService:
    """Service managing administration, user provisioning, system audits, and metrics."""

    _ROLE_ALIASES = {
        "manager": "manager",
        "reviewer": "reviewer",
        "supervisor": "reviewer",
        "field": "field",
        "field_inspector": "field",
        "employee": "field",
        "admin": "admin",
    }

    @classmethod
    def _normalize_role(cls, raw_role: Optional[str]) -> str:
        key = (raw_role or "field").strip().lower().replace("-", "_").replace(" ", "_")
        normalized = cls._ROLE_ALIASES.get(key)
        if not normalized:
            raise BadRequestError(
                message=f"Unsupported role '{raw_role}'. Allowed roles: manager, reviewer, field."
            )
        return normalized

    @staticmethod
    def _build_address_payload(payload: AdminUserCreate) -> Optional[Dict[str, Any]]:
        source: Dict[str, Any] = dict(payload.address) if isinstance(payload.address, dict) else {}
        for field_name in ("city", "state", "country", "pincode"):
            val = getattr(payload, field_name, None)
            if val is not None and str(val).strip():
                source[field_name] = str(val).strip()
        cleaned = {
            k: str(v).strip()
            for k, v in source.items()
            if v is not None and str(v).strip()
        }
        return cleaned or None

    @staticmethod
    def _serialize_user(
        u: User, explicit_site_ids: Optional[List[uuid.UUID]] = None
    ) -> AdminUserResponse:
        site_ids = (
            explicit_site_ids
            if explicit_site_ids is not None
            else [m.site_id for m in u.site_memberships]
        )
        addr = u.address
        return AdminUserResponse(
            id=u.id,
            user_id=u.id,
            serial_no=u.serial_no,
            first_name=u.first_name,
            last_name=u.last_name,
            name=u.name,
            email=u.email,
            role=u.role,
            supervision=u.supervision,
            company_id=u.company_id,
            company_name=u.company_name,
            site_id=site_ids[0] if site_ids else None,
            gender=u.gender,
            phone_number=u.phone_number,
            is_valid=bool(u.is_valid),
            address=addr,
            city=u.city,
            state=u.state,
            country=u.country,
            pincode=u.pincode,
            is_active=bool(u.is_active),
            site_ids=site_ids,
            created_at=u.created_at,
            updated_at=u.updated_at,
            last_login_at=u.last_login_at,
        )

    @classmethod
    def list_users(
        cls,
        db: Session,
        *,
        role: Optional[str] = None,
        is_active: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AdminUserResponse], int]:
        """List system users with site memberships."""
        query = db.query(User)
        if role:
            query = query.filter(User.role == cls._normalize_role(role))
        if is_active is not None:
            query = query.filter(User.is_active == is_active)

        total = query.count()
        users = query.order_by(User.created_at.desc()).offset(offset).limit(limit).all()

        return [cls._serialize_user(u) for u in users], total

    @classmethod
    def create_user(cls, db: Session, payload: AdminUserCreate, admin_user: User) -> AdminUserResponse:
        """Provision a new user under the supervising admin and assign site membership."""
        clean_email = payload.email.strip().lower()
        existing = db.query(User).filter(User.email == clean_email).first()
        if existing:
            raise ConflictError(message=f"User with email '{payload.email}' already exists.")

        clean_role = cls._normalize_role(payload.role)

        if payload.site_id:
            site = db.query(Site).filter(Site.id == payload.site_id).first()
            if not site:
                raise NotFoundError(message=f"Site '{payload.site_id}' not found.")

        if payload.first_name and payload.first_name.strip():
            first_name = payload.first_name.strip()
            last_name = (payload.last_name or "").strip() or None
        else:
            parts = (payload.name or "").strip().split(None, 1)
            first_name = parts[0] if parts else "User"
            last_name = parts[1] if len(parts) > 1 else None

        supervision_name = (payload.supervision or "").strip() or admin_user.name
        address_payload = cls._build_address_payload(payload) or {}
        resolved_company_id = payload.company_id or getattr(admin_user, "company_id", None)
        resolved_company_name = (payload.company_name or "").strip() or getattr(
            admin_user, "company_name", None
        )
        if resolved_company_id and not resolved_company_name:
            comp = db.query(Company).filter(Company.id == resolved_company_id).first()
            if comp:
                resolved_company_name = comp.name
        hashed_pw = hash_password(payload.password)

        new_user = User(
            first_name=first_name,
            last_name=last_name,
            email=clean_email,
            role=clean_role,
            supervision=supervision_name,
            company_id=resolved_company_id,
            company_name=resolved_company_name,
            gender=payload.gender.strip() if payload.gender and payload.gender.strip() else None,
            city=address_payload.get("city"),
            state=address_payload.get("state"),
            country=address_payload.get("country"),
            pincode=address_payload.get("pincode"),
            is_active=payload.is_active,
            password_hash=hashed_pw,
        )
        db.add(new_user)
        db.flush()

        site_ids: List[uuid.UUID] = []
        if payload.site_id:
            membership = SiteMembership(user_id=new_user.id, site_id=payload.site_id)
            db.add(membership)
            site_ids.append(payload.site_id)

        audit = AuditLog(
            user_id=admin_user.id,
            action="create_user",
            entity_type="user",
            entity_id=new_user.id,
            details={
                "email": new_user.email,
                "role": new_user.role,
                "supervision": new_user.supervision,
                "company_name": new_user.company_name,
                "site_id": str(payload.site_id) if payload.site_id else None,
            },
        )
        db.add(audit)

        db.commit()
        db.refresh(new_user)

        return cls._serialize_user(new_user, explicit_site_ids=site_ids)

    @classmethod
    def update_user(
        cls, db: Session, user_id: uuid.UUID, payload: AdminUserUpdate, admin_user: User
    ) -> AdminUserResponse:
        """Update user role, status, supervision, or site assignment."""
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise NotFoundError(message=f"User '{user_id}' not found.")

        changes: Dict[str, Any] = {}
        if payload.first_name is not None:
            user.first_name = payload.first_name.strip() or user.first_name
            changes["first_name"] = user.first_name
        if payload.last_name is not None:
            user.last_name = payload.last_name.strip() or None
            changes["last_name"] = user.last_name
        if payload.name is not None:
            changes["name"] = {"old": user.name, "new": payload.name}
            user.name = payload.name.strip()
        if payload.role is not None:
            clean_role = cls._normalize_role(payload.role)
            changes["role"] = {"old": user.role, "new": clean_role}
            user.role = clean_role
        if payload.supervision is not None:
            user.supervision = payload.supervision.strip() or None
            changes["supervision"] = user.supervision
        if payload.company_id is not None:
            user.company_id = payload.company_id
            changes["company_id"] = str(payload.company_id)
        if payload.company_name is not None:
            user.company_name = payload.company_name.strip() or None
            changes["company_name"] = user.company_name
        if payload.gender is not None:
            user.gender = payload.gender.strip() or None
            changes["gender"] = user.gender
        if payload.city is not None:
            user.city = payload.city.strip() or None
            changes["city"] = user.city
        if payload.state is not None:
            user.state = payload.state.strip() or None
            changes["state"] = user.state
        if payload.country is not None:
            user.country = payload.country.strip() or None
            changes["country"] = user.country
        if payload.pincode is not None:
            user.pincode = payload.pincode.strip() or None
            changes["pincode"] = user.pincode
        if payload.address is not None:
            user.address = payload.address
            changes["address"] = payload.address
        if payload.is_active is not None:
            changes["is_active"] = {"old": user.is_active, "new": payload.is_active}
            user.is_active = payload.is_active

        if payload.site_id is not None:
            site = db.query(Site).filter(Site.id == payload.site_id).first()
            if not site:
                raise NotFoundError(message=f"Site '{payload.site_id}' not found.")
            existing_mem = (
                db.query(SiteMembership)
                .filter(SiteMembership.user_id == user.id, SiteMembership.site_id == payload.site_id)
                .first()
            )
            if not existing_mem:
                db.add(SiteMembership(user_id=user.id, site_id=payload.site_id))
                changes["added_site_id"] = str(payload.site_id)

        if changes:
            audit = AuditLog(
                user_id=admin_user.id,
                action="update_user",
                entity_type="user",
                entity_id=user.id,
                details=changes,
            )
            db.add(audit)

        db.commit()
        db.refresh(user)

        return cls._serialize_user(user)

    @classmethod
    def list_audit_logs(
        cls,
        db: Session,
        *,
        user_id: Optional[uuid.UUID] = None,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[uuid.UUID] = None,
        since=None,
        until=None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AuditLogResponse], int]:
        """Retrieve system audit logs."""
        from app.services.audit_service import AuditService

        return AuditService.list_logs(
            db,
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
        )

    @classmethod
    def get_system_stats(cls, db: Session) -> AdminStatsResponse:
        """Calculate system-wide platform statistics."""
        total_users = db.query(User).count()
        total_sites = db.query(Site).count()
        total_inspections = db.query(Inspection).count()
        total_findings = db.query(Finding).count()
        total_tickets = db.query(Ticket).count()

        # Compute average pass rate
        inspections = db.query(Inspection.pass_rate).filter(Inspection.pass_rate != None).all()  # noqa: E711
        if inspections:
            rates = [r[0] for r in inspections if r[0] is not None]
            pass_rate = round(sum(rates) / len(rates), 2) if rates else 100.0
        else:
            pass_rate = 100.0

        return AdminStatsResponse(
            total_users=total_users,
            total_sites=total_sites,
            total_inspections=total_inspections,
            total_findings=total_findings,
            total_tickets=total_tickets,
            pass_rate=pass_rate,
        )

    @staticmethod
    def _parse_date_filter(raw: Optional[str], *, is_end: bool = False):
        from datetime import datetime

        if not raw or not str(raw).strip():
            return None
        val = str(raw).strip()
        try:
            if len(val) == 10:
                dt = datetime.strptime(val, "%Y-%m-%d")
                if is_end:
                    return dt.replace(hour=23, minute=59, second=59, microsecond=999999)
                return dt.replace(hour=0, minute=0, second=0, microsecond=0)
            parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=None)
        except Exception:
            return None

    @classmethod
    def get_management_dashboard(
        cls,
        db: Session,
        *,
        site_id: Optional[uuid.UUID] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ):
        """Compute cross-site Management Dashboard metrics directly from DB tables."""
        from collections import defaultdict
        from datetime import datetime, timedelta
        from app.models.knowledge_compliance import Rule
        from app.schemas.admin import (
            DashboardFailingRule,
            DashboardPendingReviewItem,
            DashboardSiteRisk,
            DashboardTrendBucket,
            ManagementDashboardResponse,
        )
        from app.services.review_service import ReviewService

        start_dt = cls._parse_date_filter(from_date, is_end=False)
        end_dt = cls._parse_date_filter(to_date, is_end=True)

        # 1. Filtered inspections from DB
        insp_q = db.query(Inspection, Site.name.label("site_name")).join(
            Site, Site.id == Inspection.site_id
        )
        if site_id:
            insp_q = insp_q.filter(Inspection.site_id == site_id)
        if start_dt:
            insp_q = insp_q.filter(Inspection.created_at >= start_dt)
        if end_dt:
            insp_q = insp_q.filter(Inspection.created_at <= end_dt)

        insp_rows = insp_q.order_by(Inspection.created_at.asc()).all()
        inspections_list = [row[0] for row in insp_rows]
        site_names: Dict[uuid.UUID, str] = {row[0].site_id: row[1] for row in insp_rows}
        insp_ids = [i.id for i in inspections_list]

        # Ensure filtered site(s) also have names resolved even if zero inspections
        if site_id and site_id not in site_names:
            s_obj = db.query(Site).filter(Site.id == site_id).first()
            if s_obj:
                site_names[s_obj.id] = s_obj.name
        elif not site_id:
            for s_obj in db.query(Site).all():
                site_names.setdefault(s_obj.id, s_obj.name)

        # 2. Filtered findings joined with rules & tickets
        findings_by_insp: Dict[uuid.UUID, List[Tuple[Finding, Optional[Rule]]]] = defaultdict(list)
        all_findings: List[Tuple[Finding, Optional[Rule]]] = []
        open_tickets_by_site: Dict[uuid.UUID, int] = defaultdict(int)

        if insp_ids:
            f_rows = (
                db.query(Finding, Rule)
                .outerjoin(Rule, Rule.id == Finding.rule_id)
                .filter(Finding.inspection_id.in_(insp_ids))
                .all()
            )
            for f_obj, r_obj in f_rows:
                findings_by_insp[f_obj.inspection_id].append((f_obj, r_obj))
                all_findings.append((f_obj, r_obj))

            t_rows = (
                db.query(Ticket, Inspection.site_id)
                .join(Inspection, Inspection.id == Ticket.inspection_id)
                .filter(
                    Ticket.inspection_id.in_(insp_ids),
                    Ticket.status.in_(["proposed", "approved"]),
                )
                .all()
            )
            for _t, sid in t_rows:
                if sid:
                    open_tickets_by_site[sid] += 1

        # 3. Review Queue items filtered by site_id and date window
        raw_queue, _ = ReviewService.get_queue(db, limit=250, offset=0, site_id=site_id)
        filtered_queue = []
        for q_item in raw_queue:
            q_dt = q_item.created_at.replace(tzinfo=None) if q_item.created_at else None
            if start_dt and (q_dt is None or q_dt < start_dt):
                continue
            if end_dt and (q_dt is None or q_dt > end_dt):
                continue
            filtered_queue.append(q_item)

        pending_by_site: Dict[str, int] = defaultdict(int)
        for q_item in filtered_queue:
            if q_item.site_id:
                pending_by_site[str(q_item.site_id)] += 1

        # 4. Classify inspections (pass/fail, overdue, monthly trend)
        now_naive = datetime.utcnow()
        overdue_cutoff = now_naive - timedelta(days=7)

        completed_count = 0
        passed_inspections = 0
        failed_inspections = 0
        overdue_count = 0

        insp_outcome: Dict[uuid.UUID, str] = {}
        trend_buckets: Dict[str, Dict[str, Any]] = {}

        for insp in inspections_list:
            st_low = str(insp.status or "").strip().lower()
            is_comp = st_low == "completed"
            if is_comp:
                completed_count += 1

            insp_findings = findings_by_insp.get(insp.id, [])
            has_fail_finding = any((f.status or "").lower() == "fail" for f, _ in insp_findings)
            has_pass_finding = any((f.status or "").lower() == "pass" for f, _ in insp_findings)

            outcome = "active"
            if is_comp:
                if has_fail_finding or (insp.pass_rate is not None and float(insp.pass_rate) < 100.0):
                    outcome = "failed"
                    failed_inspections += 1
                elif has_pass_finding or (insp.pass_rate is not None and float(insp.pass_rate) >= 100.0):
                    outcome = "passed"
                    passed_inspections += 1
            insp_outcome[insp.id] = outcome

            c_dt = insp.created_at.replace(tzinfo=None) if insp.created_at else None
            if not is_comp and c_dt is not None and c_dt < overdue_cutoff:
                overdue_count += 1

            if c_dt is not None:
                m_key = c_dt.strftime("%Y-%m")
                bucket = trend_buckets.setdefault(
                    m_key,
                    {
                        "month": m_key,
                        "label": c_dt.strftime("%b %Y"),
                        "created": 0,
                        "completed": 0,
                        "passed": 0,
                        "failed": 0,
                    },
                )
                bucket["created"] += 1
                if is_comp:
                    bucket["completed"] += 1
                    if outcome == "passed":
                        bucket["passed"] += 1
                    elif outcome == "failed":
                        bucket["failed"] += 1

        reviewed_insp = passed_inspections + failed_inspections
        pass_rate = round((passed_inspections / reviewed_insp) * 100.0, 1) if reviewed_insp > 0 else 0.0
        failure_rate = round((failed_inspections / reviewed_insp) * 100.0, 1) if reviewed_insp > 0 else 0.0

        # 5. Most frequently failing rules from DB findings
        failed_findings_total = 0
        passed_findings_total = 0
        rule_counts: Dict[uuid.UUID, Dict[str, Any]] = {}
        for f_obj, r_obj in all_findings:
            fst = (f_obj.status or "").lower()
            if fst == "fail":
                failed_findings_total += 1
                rid = f_obj.rule_id
                entry = rule_counts.setdefault(
                    rid,
                    {
                        "rule_id": str(rid),
                        "rule_name": (r_obj.name if r_obj else None) or f"Rule {str(rid)[:8]}",
                        "policy_ref": r_obj.policy_ref if r_obj else None,
                        "severity": (r_obj.severity if r_obj else None) or f_obj.severity or "medium",
                        "count": 0,
                    },
                )
                entry["count"] += 1
            elif fst == "pass":
                passed_findings_total += 1

        failed_rules_list = [
            DashboardFailingRule(**item)
            for item in sorted(
                rule_counts.values(),
                key=lambda x: (-x["count"], x["rule_name"]),
            )
        ]

        # 6. Sites ranked by risk (failed inspections, failed findings, pending review, overdue)
        candidate_site_ids = set(insp.site_id for insp in inspections_list)
        if site_id:
            candidate_site_ids.add(site_id)
        for sid_str in pending_by_site.keys():
            try:
                candidate_site_ids.add(uuid.UUID(sid_str))
            except Exception:
                pass

        site_risks: List[DashboardSiteRisk] = []
        for sid in candidate_site_ids:
            s_insps = [i for i in inspections_list if i.site_id == sid]
            s_failed_insp = sum(1 for i in s_insps if insp_outcome.get(i.id) == "failed")
            s_passed_insp = sum(1 for i in s_insps if insp_outcome.get(i.id) == "passed")
            s_reviewed = s_failed_insp + s_passed_insp
            s_pass_rate = round((s_passed_insp / s_reviewed) * 100.0, 1) if s_reviewed > 0 else 100.0
            s_overdue = sum(
                1
                for i in s_insps
                if str(i.status or "").lower() != "completed"
                and i.created_at is not None
                and i.created_at.replace(tzinfo=None) < overdue_cutoff
            )
            s_failed_findings = sum(
                1
                for i in s_insps
                for f_obj, _ in findings_by_insp.get(i.id, [])
                if (f_obj.status or "").lower() == "fail"
            )
            s_pending = pending_by_site.get(str(sid), 0)
            s_open_tickets = open_tickets_by_site.get(sid, 0)
            risk_score = (s_failed_insp * 3) + (s_failed_findings * 2) + (s_overdue * 2) + s_pending

            site_risks.append(
                DashboardSiteRisk(
                    site_id=str(sid),
                    site_name=site_names.get(sid) or str(sid),
                    total_inspections=len(s_insps),
                    failed_inspections=s_failed_insp,
                    failed_findings=s_failed_findings,
                    overdue_inspections=s_overdue,
                    pending_reviews=s_pending,
                    open_tickets=s_open_tickets,
                    pass_rate=s_pass_rate,
                    score=risk_score,
                )
            )

        site_risks.sort(key=lambda r: (-r.score, -r.failed_findings, r.site_name))

        pending_items_out = [
            DashboardPendingReviewItem(
                id=str(q.id),
                item_type=q.item_type,
                title=q.title,
                site_id=str(q.site_id) if q.site_id else None,
                site_name=q.site_name,
                inspection_id=str(q.inspection_id) if q.inspection_id else None,
                confidence_score=q.confidence_score,
                flagged_reason=q.flagged_reason,
                created_at=q.created_at,
            )
            for q in filtered_queue[:50]
        ]

        return ManagementDashboardResponse(
            total=len(inspections_list),
            completed=completed_count,
            passed=passed_inspections,
            failed=failed_inspections,
            pass_rate=pass_rate,
            failure_rate=failure_rate,
            total_findings=len(all_findings),
            passed_findings=passed_findings_total,
            failed_findings=failed_findings_total,
            pending_reviews=len(filtered_queue),
            overdue=overdue_count,
            trend=[DashboardTrendBucket(**trend_buckets[k]) for k in sorted(trend_buckets.keys())],
            failed_rules=failed_rules_list,
            site_risks=site_risks,
            pending_review_items=pending_items_out,
        )
