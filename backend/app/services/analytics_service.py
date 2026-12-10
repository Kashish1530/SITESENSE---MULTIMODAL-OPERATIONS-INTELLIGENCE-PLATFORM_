from collections import defaultdict
from datetime import date, datetime, time, timezone
from typing import Dict, List, Optional, Set
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Site, User
from app.schemas.analytics import (
    FailedRuleMetric,
    ManagementDashboardResponse,
    SiteRiskMetric,
    TrendPoint,
)
from app.api.deps import verify_site_access
from app.services.review_service import ReviewService


def _parse_date_bounds(
    start_date: Optional[date],
    end_date: Optional[date],
) -> tuple[Optional[datetime], Optional[datetime]]:
    start_dt = (
        datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        if start_date is not None
        else None
    )
    end_dt = (
        datetime.combine(end_date, time.max, tzinfo=timezone.utc)
        if end_date is not None
        else None
    )
    return start_dt, end_dt


def _in_date_bounds(
    value: Optional[datetime],
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
) -> bool:
    if start_dt is None and end_dt is None:
        return True
    if value is None:
        return False
    dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if start_dt is not None and dt < start_dt:
        return False
    if end_dt is not None and dt > end_dt:
        return False
    return True


def get_management_dashboard(
    db: Session,
    user: User,
    site_id: Optional[uuid.UUID] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> ManagementDashboardResponse:
    """Compute management dashboard metrics directly from PostgreSQL."""
    if site_id is not None:
        verify_site_access(site_id, user, db)

    allowed_sites: Optional[Set[uuid.UUID]] = None
    if (user.role or "").lower() not in ("admin", "manager"):
        from app.models.users_sites import UserSite
        allowed_sites = {
            row[0]
            for row in db.query(UserSite.site_id).filter(UserSite.user_id == user.id).all()
        }
    start_dt, end_dt = _parse_date_bounds(start_date, end_date)

    # 1. Filtered inspections (authoritative source for total, completed, trend)
    insp_query = db.query(Inspection)
    if site_id is not None:
        insp_query = insp_query.filter(Inspection.site_id == site_id)
    elif allowed_sites is not None:
        if not allowed_sites:
            return ManagementDashboardResponse(
                total=0,
                completed=0,
                passed=0,
                failed=0,
                pass_rate=0,
                failure_rate=0,
                pending_reviews=0,
                overdue=None,
                overdue_available=False,
                trend=[],
                failed_rules=[],
                site_risks=[],
            )
        insp_query = insp_query.filter(Inspection.site_id.in_(allowed_sites))

    if start_dt is not None:
        insp_query = insp_query.filter(Inspection.created_at >= start_dt)
    if end_dt is not None:
        insp_query = insp_query.filter(Inspection.created_at <= end_dt)

    inspections: List[Inspection] = insp_query.all()
    inspection_ids = [ins.id for ins in inspections]
    completed_ids: Set[uuid.UUID] = {
        ins.id for ins in inspections if (ins.status or "").lower() == "completed"
    }

    # 2. Findings for filtered inspections (deduplicated per inspection)
    findings: List[Finding] = []
    if inspection_ids:
        findings = (
            db.query(Finding)
            .filter(Finding.inspection_id.in_(inspection_ids))
            .all()
        )

    failed_completed_ids: Set[uuid.UUID] = set()
    passed_candidate_ids: Set[uuid.UUID] = set()
    failed_rule_counts: Dict[uuid.UUID, int] = defaultdict(int)
    seen_finding_ids: Set[uuid.UUID] = set()

    for finding in findings:
        if finding.id in seen_finding_ids:
            continue
        seen_finding_ids.add(finding.id)

        f_status = (finding.status or "").lower()
        if f_status == "fail":
            failed_rule_counts[finding.rule_id] += 1
            if finding.inspection_id in completed_ids:
                failed_completed_ids.add(finding.inspection_id)
        elif f_status == "pass" and finding.inspection_id in completed_ids:
            passed_candidate_ids.add(finding.inspection_id)

    passed_completed_ids = passed_candidate_ids - failed_completed_ids
    passed_count = len(passed_completed_ids)
    failed_count = len(failed_completed_ids)
    reviewed_count = passed_count + failed_count

    pass_rate = round((passed_count / reviewed_count) * 100) if reviewed_count else 0
    failure_rate = round((failed_count / reviewed_count) * 100) if reviewed_count else 0

    # 3. Most frequently failing rules
    rule_titles: Dict[uuid.UUID, str] = {}
    if failed_rule_counts:
        rules = (
            db.query(Rule.id, Rule.name)
            .filter(Rule.id.in_(list(failed_rule_counts.keys())))
            .all()
        )
        rule_titles = {r_id: title for r_id, title in rules}

    failed_rules = sorted(
        [
            FailedRuleMetric(
                rule_id=str(rule_id),
                label=rule_titles.get(rule_id) or str(rule_id),
                count=count,
            )
            for rule_id, count in failed_rule_counts.items()
        ],
        key=lambda item: (-item.count, item.label),
    )

    # 4. Pending reviews using the exact ReviewService.get_queue eligibility rules
    queue_items, _ = ReviewService.get_queue(db, limit=10000, offset=0)
    filtered_queue_items = [
        item
        for item in queue_items
        if (site_id is None or item.site_id == site_id)
        and _in_date_bounds(item.created_at, start_dt, end_dt)
    ]
    pending_by_site: Dict[uuid.UUID, int] = defaultdict(int)
    for item in filtered_queue_items:
        if item.site_id is not None:
            pending_by_site[item.site_id] += 1

    # 5. Inspections over time (grouped by YYYY-MM of created_at)
    trend_buckets: Dict[str, Dict[str, object]] = {}
    for ins in inspections:
        if ins.created_at is None:
            continue
        dt = (
            ins.created_at
            if ins.created_at.tzinfo is not None
            else ins.created_at.replace(tzinfo=timezone.utc)
        )
        key = dt.strftime("%Y-%m")
        if key not in trend_buckets:
            trend_buckets[key] = {
                "label": dt.strftime("%b %Y"),
                "created": 0,
                "completed": 0,
            }
        trend_buckets[key]["created"] = int(trend_buckets[key]["created"]) + 1
        if (ins.status or "").lower() == "completed":
            trend_buckets[key]["completed"] = int(trend_buckets[key]["completed"]) + 1

    trend = [
        TrendPoint(
            label=str(trend_buckets[k]["label"]),
            created=int(trend_buckets[k]["created"]),
            completed=int(trend_buckets[k]["completed"]),
        )
        for k in sorted(trend_buckets.keys())
    ]

    # 6. Risk-ranked sites (overdue_inspections is None because inspections has no due_date)
    site_ids_present: Set[uuid.UUID] = {ins.site_id for ins in inspections if ins.site_id}
    site_ids_present.update(pending_by_site.keys())
    site_names: Dict[uuid.UUID, str] = {}
    if site_ids_present:
        site_rows = (
            db.query(Site.id, Site.name)
            .filter(Site.id.in_(list(site_ids_present)))
            .all()
        )
        site_names = {s_id: name for s_id, name in site_rows}

    failed_by_site: Dict[uuid.UUID, int] = defaultdict(int)
    for ins in inspections:
        if ins.id in failed_completed_ids and ins.site_id is not None:
            failed_by_site[ins.site_id] += 1

    site_risks = sorted(
        [
            SiteRiskMetric(
                site_id=str(s_id),
                site_name=site_names.get(s_id) or str(s_id),
                failed_inspections=failed_by_site[s_id],
                overdue_inspections=None,
                pending_reviews=pending_by_site[s_id],
                score=failed_by_site[s_id] * 3 + pending_by_site[s_id],
            )
            for s_id in site_ids_present
        ],
        key=lambda item: (-item.score, item.site_name),
    )

    return ManagementDashboardResponse(
        total=len(inspections),
        completed=len(completed_ids),
        passed=passed_count,
        failed=failed_count,
        pass_rate=pass_rate,
        failure_rate=failure_rate,
        pending_reviews=len(filtered_queue_items),
        overdue=None,
        overdue_available=False,
        trend=trend,
        failed_rules=failed_rules,
        site_risks=site_risks,
    )
