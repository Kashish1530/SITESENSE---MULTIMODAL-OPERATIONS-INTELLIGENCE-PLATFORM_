"""Scalable hierarchical aggregator, consistency reconciler, and multi-format exporter (PDF, Excel .xlsx, JSON)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
import logging
from pathlib import Path
import re
import textwrap
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, TypeVar
import uuid

import fitz  # PyMuPDF
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.api.deps import (
    _resolve_user_company_id,
    get_accessible_site_ids,
    get_manager_team_user_ids,
    get_other_company_manager_ids,
    verify_site_access,
)
from app.config.settings import get_settings
from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.agent_review import Review, Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Job, Media
from app.models.knowledge_compliance import Extraction, Finding, Policy, Rule
from app.models.users_sites import Company, Site, User

logger = logging.getLogger(__name__)
T = TypeVar("T")

REPORT_KIND_TITLES: Dict[str, str] = {
    "comprehensive": "Comprehensive Inspection & Compliance Report",
    "inspection": "Inspection Report",
    "detection_evidence": "Detection & Evidence Technical Report",
    "compliance_findings": "Compliance & Findings Report",
    "storage_manifest": "Data & Storage Manifest",
}

SEVERITY_LEVELS: Tuple[str, ...] = ("Critical", "High", "Medium", "Low")

# Explicit, mutually exclusive status buckets
_INSP_COMPLETED_STATUSES = {"completed", "done"}
_INSP_IN_PROGRESS_STATUSES = {"in_progress", "processing", "under_review"}
_INSP_FAILED_STATUSES = {"failed", "error"}
_INSP_CANCELLED_STATUSES = {"cancelled", "canceled"}

_JOB_PENDING_STATUSES = {"queued"}
_JOB_PROCESSING_STATUSES = {"processing", "in_progress", "running"}
_JOB_COMPLETED_STATUSES = {"completed", "done", "succeeded"}
_JOB_FAILED_STATUSES = {"failed", "error"}

# Approved tickets have management sign-off to proceed, NOT resolved/completed closure
_CLOSED_TICKET_STATUSES = {"resolved", "closed", "completed"}
_IN_PROGRESS_TICKET_STATUSES = {"in_progress", "assigned"}
_REJECTED_TICKET_STATUSES = {"rejected", "cancelled", "canceled"}
_HUMAN_CONFIRMING_TICKET_STATUSES = {"approved", "in_progress", "assigned", "resolved", "closed", "completed"}

DEFAULT_CONFIDENCE_HIGH_THRESHOLD = 0.75
DEFAULT_CONFIDENCE_MEDIUM_THRESHOLD = 0.50


def _chunked(seq: Sequence[Any], size: int = 400) -> Iterable[Sequence[Any]]:
    for idx in range(0, len(seq), size):
        yield seq[idx : idx + size]


def _chunked_fetch(items: Sequence[Any], fetcher: Callable[[Sequence[Any]], List[T]], size: int = 400) -> List[T]:
    if not items:
        return []
    out: List[T] = []
    for batch in _chunked(list(items), size=size):
        out.extend(fetcher(batch))
    return out


def _user_display_name(user: Optional[User], fallback: str = "Unavailable") -> str:
    if user is None:
        return fallback
    full = f"{getattr(user, 'first_name', '') or ''} {getattr(user, 'last_name', '') or ''}".strip()
    return full or getattr(user, "name", None) or getattr(user, "email", None) or fallback


def _site_location_str(site: Optional[Site]) -> str:
    if site is None:
        return "Location unavailable"
    parts = [p for p in (getattr(site, "city", None), getattr(site, "state", None), getattr(site, "country", None)) if p]
    return ", ".join(parts) or "Location unavailable"


def _parse_filter_date(raw: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not raw or not str(raw).strip():
        return None
    val = str(raw).strip()
    try:
        if len(val) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", val):
            d = datetime.strptime(val, "%Y-%m-%d").date()
            return datetime.combine(d + timedelta(days=1), time.min) if end_of_day else datetime.combine(d, time.min)
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception as exc:
        raise BadRequestError(message=f"Invalid date filter '{val}'. Use YYYY-MM-DD or ISO-8601.") from exc


def _to_utc_aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def sanitize_storage_reference(raw_path: Optional[str], filename: Optional[str] = None) -> str:
    """Return a safe storage reference / MinIO object key without credentials or signed query tokens."""
    if not raw_path:
        return f"unavailable ({filename})" if filename else "Unavailable"
    s = str(raw_path).strip().replace("\\", "/")
    s = re.sub(r"^https?://[^/]+/", "", s, flags=re.IGNORECASE)
    s = s.split("?", 1)[0].split("#", 1)[0]
    s = re.sub(r"^[a-zA-Z]:/", "", s)
    for marker in ("media_storage/", "storage/", "uploads/"):
        if marker in s:
            s = s.split(marker, 1)[1]
    cleaned = s.lstrip("/")
    return cleaned or (filename or "storage-object")


def _extract_minio_key(media: Media, raw_path: Optional[str]) -> str:
    meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
    for key in ("minio_object_key", "object_key", "storage_key"):
        val = meta.get(key)
        if val:
            return sanitize_storage_reference(str(val), media.filename)
    return sanitize_storage_reference(raw_path, media.filename)


def _norm_status(val: Optional[str]) -> str:
    s = str(val or "").strip().lower()
    if s in {"pass", "passed", "compliant"}:
        return "PASS"
    if s in {"fail", "failed", "violation", "non_compliant"}:
        return "FAIL"
    return "REVIEW"


def _norm_severity(val: Optional[str]) -> str:
    s = str(val or "medium").strip().lower()
    if s == "critical":
        return "Critical"
    if s == "high":
        return "High"
    if s == "low":
        return "Low"
    return "Medium"


def _classify_inspection_status(raw: Optional[str]) -> str:
    """Map Inspection.status strictly into completed | pending | in_progress | failed | cancelled."""
    s = str(raw or "pending").strip().lower()
    if s in _INSP_COMPLETED_STATUSES:
        return "completed"
    if s in _INSP_IN_PROGRESS_STATUSES:
        return "in_progress"
    if s in _INSP_FAILED_STATUSES:
        return "failed"
    if s in _INSP_CANCELLED_STATUSES:
        return "cancelled"
    return "pending"


def _compliance_pct(passed: int, failed: int) -> Optional[float]:
    """Approved formula: PASS / (PASS + FAIL) * 100 (excluding REVIEW); None ('N/A') if 0 evaluated."""
    denom = passed + failed
    if denom <= 0:
        return None
    return round((passed / denom) * 100.0, 1)


def _format_compliance_pct(pct: Optional[float]) -> str:
    return f"{pct:.1f}%" if pct is not None else "N/A"


def _confidence_level(
    conf: float,
    high_threshold: float = DEFAULT_CONFIDENCE_HIGH_THRESHOLD,
    medium_threshold: float = DEFAULT_CONFIDENCE_MEDIUM_THRESHOLD,
) -> str:
    if conf >= high_threshold:
        return "High"
    if conf >= medium_threshold:
        return "Medium"
    return "Low"


def _confidence_band(conf: float) -> str:
    if conf < 0.50:
        return "<0.50"
    if conf < 0.75:
        return "0.50-0.74"
    if conf < 0.90:
        return "0.75-0.89"
    return ">=0.90"


def _fast_annotated_path(media: Media, media_root: Path) -> Optional[str]:
    """Determine annotated path without triggering N+1 MinIO network probes per Media object."""
    explicit = getattr(media, "_transient_annotated_path", None)
    if explicit:
        return str(explicit)
    meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
    if meta.get("annotated_path"):
        return str(meta["annotated_path"])
    if not media.path or not media.id:
        return None
    rel_dir = str(Path(media.path).parent).replace("\\", "/")
    rel_dir = "" if rel_dir == "." else rel_dir
    ext = ".mp4" if (media.type or "").lower() == "video" else ".jpg"
    candidate = f"{rel_dir}/annotated_{media.id}{ext}" if rel_dir else f"annotated_{media.id}{ext}"
    if meta.get("annotated_preview_jpeg_b64"):
        return candidate
    if (media_root / candidate).is_file():
        return candidate
    return None


def _check_media_file_available(media: Media, media_root: Path, ann_path: Optional[str], repo_root: Path) -> bool:
    """Check storage availability across preview metadata, local disk, and configured MinIO bucket."""
    meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
    if meta.get("annotated_preview_jpeg_b64") or meta.get("inline_preview_jpeg_b64"):
        return True
    keys_to_check: List[str] = []
    for raw in (ann_path, _extract_minio_key(media, media.path), media.path):
        if not raw:
            continue
        raw_str = str(raw).strip()
        if not raw_str:
            continue
        keys_to_check.append(raw_str)
        p = Path(raw_str)
        candidates = [p] if p.is_absolute() else [
            media_root / raw_str.lstrip("/\\"),
            repo_root / "backend" / "media_storage" / raw_str.lstrip("/\\"),
            repo_root / "media_storage" / raw_str.lstrip("/\\"),
            repo_root / "storage" / raw_str.lstrip("/\\"),
        ]
        for cand in candidates:
            try:
                if cand.is_file():
                    return True
            except OSError:
                continue

    try:
        from app.services.storage_service import storage_service

        minio_client = storage_service._get_minio_client()
        if minio_client is not None:
            tried: set[str] = set()
            for raw_str in keys_to_check:
                clean_raw = raw_str.replace("\\", "/").lstrip("/")
                for obj_key in (storage_service._to_minio_key(raw_str), clean_raw):
                    if not obj_key or obj_key in tried:
                        continue
                    tried.add(obj_key)
                    try:
                        minio_client.stat_object(storage_service.minio_bucket, obj_key)
                        return True
                    except Exception:
                        continue
    except Exception:
        pass
    return False


def _resolve_finding_verification(
    finding: Finding,
    compliance_status: str,
    linked_det_ids: Sequence[str],
    reviews_by_item: Dict[uuid.UUID, List[Review]],
    reviews_by_insp: Dict[uuid.UUID, List[Review]],
    tickets_by_finding: Dict[uuid.UUID, List[Ticket]],
) -> Tuple[str, Optional[Review], str]:
    """Derive human verification state from Review + approved/resolved Ticket records (zero schema migration).

    Returns (verification_state, latest_relevant_review, human_review_status_label).
    verification_state for FAIL findings is strictly one of: CONFIRMED | UNVERIFIED | REJECTED.
    """
    f_revs = reviews_by_item.get(finding.id, [])
    latest_f_rev = f_revs[0] if f_revs else None

    if compliance_status == "PASS":
        if latest_f_rev is not None:
            return "VERIFIED", latest_f_rev, str(latest_f_rev.action).upper()
        return "RULE_PASSED", None, "AUTO_PASS"

    if compliance_status == "REVIEW":
        if latest_f_rev is not None:
            return "VERIFIED", latest_f_rev, str(latest_f_rev.action).upper()
        return "PENDING_REVIEW", None, "UNVERIFIED"

    # compliance_status == "FAIL"
    # 1. Explicit Review row on this Finding (status ended as FAIL after human review/correction)
    if latest_f_rev is not None:
        return "CONFIRMED", latest_f_rev, str(latest_f_rev.action).upper()

    # 2. Human Review rows on linked AI detections
    det_revs: List[Review] = []
    rejected_count = 0
    for did_str in linked_det_ids:
        try:
            did_uuid = uuid.UUID(str(did_str))
        except ValueError:
            continue
        revs = reviews_by_item.get(did_uuid, [])
        if revs:
            det_revs.append(revs[0])
            if str(revs[0].action or "").lower() == "rejected":
                rejected_count += 1
    accepted_det_rev = next(
        (r for r in det_revs if str(r.action or "").lower() in ("accepted", "corrected")),
        None,
    )
    if accepted_det_rev is not None:
        return "CONFIRMED", accepted_det_rev, str(accepted_det_rev.action).upper()
    if linked_det_ids and len(det_revs) == len(linked_det_ids) and rejected_count == len(linked_det_ids):
        return "REJECTED", det_revs[0], "REJECTED"

    # 3. Inspection-level human approval Review
    insp_accepted = next(
        (r for r in reviews_by_insp.get(finding.inspection_id, []) if str(r.action or "").lower() == "accepted"),
        None,
    )
    if insp_accepted is not None:
        return "CONFIRMED", insp_accepted, "ACCEPTED"

    # 4. Linked Corrective Action Ticket with explicit human approval/execution
    for t in tickets_by_finding.get(finding.id, []):
        t_stat = str(t.status or "").strip().lower()
        if t.approved_by is not None or t.approved_at is not None or t_stat in _HUMAN_CONFIRMING_TICKET_STATUSES:
            return "CONFIRMED", None, "TICKET_APPROVED"

    return "UNVERIFIED", None, "UNVERIFIED"


def reconcile_report_payload(payload: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Run mathematical & domain consistency invariants across all payload sections before rendering."""
    mismatches: List[str] = []
    es = payload.get("executive_summary", {})
    sites = payload.get("site_summaries", [])
    det_an = payload.get("detection_analytics", {})
    cf = payload.get("compliance_findings_summary", {})
    ca = payload.get("corrective_actions_summary", {})

    # 1. Company inspection total == sum(site totals)
    sum_site_insps = sum(int(s.get("total_inspections", 0)) for s in sites)
    if int(es.get("total_inspections", 0)) != sum_site_insps:
        mismatches.append(
            f"Inspection total mismatch: company={es.get('total_inspections')} vs sum(sites)={sum_site_insps}."
        )

    # 2. Company & every site inspection status breakdown sum == total_inspections
    comp_status_sum = (
        int(es.get("completed_inspections", 0))
        + int(es.get("pending_inspections", 0))
        + int(es.get("in_progress_inspections", 0))
        + int(es.get("failed_inspections", 0))
        + int(es.get("cancelled_inspections", 0))
    )
    if comp_status_sum != int(es.get("total_inspections", 0)):
        mismatches.append(
            f"Company inspection status sum ({comp_status_sum}) != total_inspections ({es.get('total_inspections')})."
        )
    for s in sites:
        s_sum = (
            int(s.get("completed_inspections", 0))
            + int(s.get("pending_inspections", 0))
            + int(s.get("in_progress_inspections", 0))
            + int(s.get("failed_inspections", 0))
            + int(s.get("cancelled_inspections", 0))
        )
        if s_sum != int(s.get("total_inspections", 0)):
            mismatches.append(
                f"Site '{s.get('site_name')}' inspection status sum ({s_sum}) != total ({s.get('total_inspections')})."
            )

    # 3. Unique detection & finding counts match unique entity totals
    if int(det_an.get("total_detections", 0)) != int(es.get("total_ai_detections", 0)):
        mismatches.append("Detection count mismatch between detection analytics and executive summary.")

    pass_c = int(es.get("passed_findings", 0))
    fail_c = int(es.get("fail_checks", 0))
    rev_c = int(es.get("review_findings", 0))
    if pass_c + fail_c + rev_c != int(es.get("total_unique_findings", 0)):
        mismatches.append("PASS + FAIL + REVIEW does not equal total_unique_findings.")

    # 4. Confirmed vs unverified vs rejected FAIL reconciliation
    conf_v = int(es.get("confirmed_violations", 0))
    unver_v = int(es.get("unverified_potential_violations", 0))
    rej_f = int(es.get("rejected_fail_findings", 0))
    if conf_v + unver_v + rej_f != fail_c:
        mismatches.append(
            f"FAIL breakdown mismatch: confirmed({conf_v}) + unverified({unver_v}) + rejected({rej_f}) != fail_checks({fail_c})."
        )

    # 5. Severity distribution reconciliation for all 3 populations
    sev_all = cf.get("severity_all_findings", {})
    sev_conf = cf.get("severity_confirmed_violations", {})
    sev_unver = cf.get("severity_unverified_violations", {})
    if sum(sev_all.values()) != int(es.get("total_unique_findings", 0)):
        mismatches.append("All-findings severity sum != total_unique_findings.")
    if sum(sev_conf.values()) != conf_v:
        mismatches.append("Confirmed-violations severity sum != confirmed_violations.")
    if sum(sev_unver.values()) != unver_v:
        mismatches.append("Unverified-violations severity sum != unverified_potential_violations.")

    # 6. Corrective actions status reconciliation
    ca_sum = (
        int(ca.get("open", 0))
        + int(ca.get("in_progress", 0))
        + int(ca.get("completed", 0))
        + int(ca.get("rejected", 0))
    )
    if ca_sum != int(ca.get("total", 0)):
        mismatches.append(f"Corrective action status sum ({ca_sum}) != total ({ca.get('total')}).")

    # 7. Unresolved Critical/High confirmed violations guard
    crit_high_conf = sev_conf.get("Critical", 0) + sev_conf.get("High", 0)
    if crit_high_conf > 0:
        closed_ch_tickets = {
            t["finding_id"]
            for t in payload.get("_all_tickets", payload.get("corrective_actions", []))
            if t.get("status") in _CLOSED_TICKET_STATUSES
        }
        expected_unres = sum(
            1
            for f in payload.get("_all_findings", payload.get("findings", []))
            if f.get("confirmed_violation")
            and f.get("severity") in ("Critical", "High")
            and f.get("finding_id") not in closed_ch_tickets
        )
        if expected_unres > 0 and int(ca.get("unresolved_critical_high_count", 0)) < expected_unres:
            mismatches.append(
                f"Unresolved Critical/High count ({ca.get('unresolved_critical_high_count')}) is below expected unclosed confirmed count ({expected_unres})."
            )

    return len(mismatches) == 0, mismatches


def build_structured_report_payload(
    db: Session,
    current_user: User,
    *,
    report_kind: str,
    export_format: str,
    scope: str,
    company_id: Optional[uuid.UUID] = None,
    site_id: Optional[uuid.UUID] = None,
    site_ids: Optional[Sequence[uuid.UUID]] = None,
    inspection_id: Optional[uuid.UUID] = None,
    inspection_ids: Optional[Sequence[uuid.UUID]] = None,
    zone: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    severity: Optional[str] = None,
    category: Optional[str] = None,
    compliance_status: Optional[str] = None,
    ticket_status: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    from_datetime: Optional[datetime] = None,
    to_datetime: Optional[datetime] = None,
    reporting_period_label: Optional[str] = None,
    report_code_override: Optional[str] = None,
    summary_override: Optional[str] = None,
    report_uuid: Optional[uuid.UUID] = None,
    include_appendix: bool = False,
    confidence_high_threshold: float = DEFAULT_CONFIDENCE_HIGH_THRESHOLD,
    confidence_medium_threshold: float = DEFAULT_CONFIDENCE_MEDIUM_THRESHOLD,
    detail_limit: Optional[int] = None,
    detail_offset: int = 0,
) -> Dict[str, Any]:
    """Assemble hierarchical, RBAC-scoped, reconciled report data using consistent cutoff & single source of truth."""
    if confidence_medium_threshold > confidence_high_threshold:
        raise BadRequestError(
            message="confidence_medium_threshold must be less than or equal to confidence_high_threshold."
        )

    role_low = (current_user.role or "field").strip().lower()
    if role_low not in {"super_admin", "admin", "manager", "supervisor", "reviewer"}:
        raise ForbiddenError(message="Your role is not permitted to access compliance reports.")

    if scope == "company" and role_low not in {"admin", "super_admin"}:
        raise ForbiddenError(
            message="Company-wide report aggregation is restricted to Administrators.",
            detail={"scope": scope, "role": current_user.role},
        )

    caller_company_id = None if role_low == "super_admin" else _resolve_user_company_id(db, current_user)
    if role_low != "super_admin" and caller_company_id is None:
        raise ForbiddenError(message="Access denied: user has no active company assignment.")

    if company_id is not None and role_low != "super_admin" and company_id != caller_company_id:
        raise ForbiddenError(message="Access denied: cannot access another company's report records.")

    effective_company_id = company_id if (role_low == "super_admin" and company_id) else caller_company_id

    # Consistent point-in-time reporting cutoff
    snapshot_cutoff_utc = datetime.now(timezone.utc)
    eff_from_str = from_date or start_date
    eff_to_str = to_date or end_date
    start_dt = (
        _to_utc_aware(from_datetime).replace(tzinfo=None)
        if from_datetime is not None
        else _parse_filter_date(eff_from_str, end_of_day=False)
    )
    end_dt = (
        _to_utc_aware(to_datetime).replace(tzinfo=None)
        if to_datetime is not None
        else _parse_filter_date(eff_to_str, end_of_day=True)
    )
    if start_dt and end_dt and start_dt > end_dt:
        raise BadRequestError(message="from_date/start_date must be on or before to_date/end_date.")

    snapshot_naive = snapshot_cutoff_utc.replace(tzinfo=None)
    effective_cutoff_naive = min(end_dt, snapshot_naive) if end_dt else snapshot_naive
    effective_cutoff_utc = effective_cutoff_naive.replace(tzinfo=timezone.utc)

    # Normalize multi-site selection with ownership verification
    requested_site_ids: List[uuid.UUID] = []
    for sid in list(site_ids or []) + ([site_id] if site_id is not None else []):
        if sid and sid not in requested_site_ids:
            verify_site_access(sid, current_user, db)
            requested_site_ids.append(sid)

    if role_low == "super_admin":
        sites_q = db.query(Site).filter(Site.active.is_(True))
        if effective_company_id:
            sites_q = sites_q.filter(Site.company_id == effective_company_id)
        accessible_sites = sites_q.all()
    else:
        accessible_ids = get_accessible_site_ids(db, current_user) or []
        accessible_sites = (
            _chunked_fetch(
                accessible_ids,
                lambda b: db.query(Site).filter(Site.id.in_(b), Site.active.is_(True)).all(),
            )
            if accessible_ids
            else []
        )

    site_map: Dict[uuid.UUID, Site] = {s.id: s for s in accessible_sites}
    target_site_ids = requested_site_ids if requested_site_ids else list(site_map.keys())

    # Normalize inspection selection
    requested_insp_ids: List[uuid.UUID] = []
    for iid in list(inspection_ids or []) + ([inspection_id] if inspection_id is not None else []):
        if iid and iid not in requested_insp_ids:
            requested_insp_ids.append(iid)

    insp_q = db.query(Inspection).filter(Inspection.is_active.is_(True))
    if requested_insp_ids:
        matched_target_insps = _chunked_fetch(
            requested_insp_ids,
            lambda b: db.query(Inspection).filter(Inspection.id.in_(b), Inspection.is_active.is_(True)).all(),
        )
        found_ids = {i.id for i in matched_target_insps}
        for iid in requested_insp_ids:
            if iid not in found_ids:
                raise NotFoundError(message=f"Inspection '{iid}' not found.")
        for target_insp in matched_target_insps:
            verify_site_access(target_insp.site_id, current_user, db)
            if str(target_insp.summary or "").strip().lower().startswith("chat session "):
                raise NotFoundError(message="Chat attachments cannot be exported as inspection reports.")
        insp_q = insp_q.filter(Inspection.id.in_(requested_insp_ids))
    else:
        if target_site_ids:
            insp_q = insp_q.filter(Inspection.site_id.in_(target_site_ids))
        else:
            insp_q = insp_q.filter(False)

    # Align manager scoping strictly with InspectionService.list_inspections
    if role_low == "manager" and not requested_insp_ids:
        other_mgr_ids = get_other_company_manager_ids(db, current_user)
        team_ids = get_manager_team_user_ids(db, current_user)
        site_clause = (
            and_(
                Inspection.site_id.in_(target_site_ids),
                Inspection.user_id.notin_(other_mgr_ids) if other_mgr_ids else True,
                or_(
                    Inspection.assigned_by_user_id.is_(None),
                    Inspection.assigned_by_user_id.notin_(other_mgr_ids),
                )
                if other_mgr_ids
                else True,
            )
            if target_site_ids
            else False
        )
        team_clause = (
            or_(
                Inspection.user_id.in_(team_ids),
                Inspection.assigned_to_user_id.in_(team_ids),
                Inspection.assigned_by_user_id == current_user.id,
            )
            if team_ids
            else False
        )
        insp_q = insp_q.filter(or_(team_clause, site_clause))

    if user_id is not None:
        insp_q = insp_q.filter(or_(Inspection.user_id == user_id, Inspection.assigned_to_user_id == user_id))
    if start_dt:
        insp_q = insp_q.filter(Inspection.created_at >= start_dt)
    if end_dt:
        insp_q = insp_q.filter(Inspection.created_at < end_dt)

    # Fetch all matching active non-chat inspections cleanly with zero duplication
    seen_insp_ids: set[uuid.UUID] = set()
    inspections_all: List[Inspection] = []
    for row in insp_q.order_by(Inspection.created_at.desc()).all():
        if row.id in seen_insp_ids:
            continue
        if str(row.summary or "").strip().lower().startswith("chat session "):
            continue
        if row.created_at and _to_utc_aware(row.created_at) > effective_cutoff_utc:
            continue
        seen_insp_ids.add(row.id)
        inspections_all.append(row)

    if scope in ("current_upload", "inspection") and not requested_insp_ids:
        inspections = inspections_all[:1]
    else:
        inspections = inspections_all

    insp_ids = [i.id for i in inspections]
    insp_by_id: Dict[uuid.UUID, Inspection] = {i.id: i for i in inspections}

    missing_site_ids = {i.site_id for i in inspections if i.site_id and i.site_id not in site_map}
    if missing_site_ids:
        for s in db.query(Site).filter(Site.id.in_(list(missing_site_ids))).all():
            site_map[s.id] = s

    company_ids_needed = {site_map[i.site_id].company_id for i in inspections if i.site_id in site_map and site_map[i.site_id].company_id}
    if not company_ids_needed:
        company_ids_needed = {s.company_id for s in site_map.values() if s.company_id}
    if effective_company_id:
        company_ids_needed.add(effective_company_id)
    companies_by_id: Dict[uuid.UUID, Company] = (
        {c.id: c for c in _chunked_fetch(list(company_ids_needed), lambda b: db.query(Company).filter(Company.id.in_(b)).all())}
        if company_ids_needed
        else {}
    )

    user_ids_needed: set[uuid.UUID] = {current_user.id}
    for i in inspections:
        for uid in (i.user_id, i.assigned_to_user_id, i.assigned_by_user_id):
            if uid:
                user_ids_needed.add(uid)

    # Chunked entity queries (zero N+1 and strict primary-key deduplication)
    media_raw: List[Media] = (
        _chunked_fetch(
            insp_ids,
            lambda b: (
                db.query(Media)
                .filter(Media.is_active.is_(True), Media.inspection_id.in_(b), Media.source.in_(["inspection", "inspections"]))
                .order_by(Media.created_at.desc())
                .all()
            ),
        )
        if insp_ids
        else []
    )
    media_by_id: Dict[uuid.UUID, Media] = {}
    media_rows: List[Media] = []
    for m in media_raw:
        if m.id not in media_by_id:
            media_by_id[m.id] = m
            media_rows.append(m)
            if m.uploaded_by:
                user_ids_needed.add(m.uploaded_by)

    media_by_inspection: Dict[uuid.UUID, List[Media]] = defaultdict(list)
    for m in media_rows:
        if m.inspection_id:
            media_by_inspection[m.inspection_id].append(m)

    media_ids = [m.id for m in media_rows]
    detections_raw: List[Detection] = (
        _chunked_fetch(
            media_ids,
            lambda b: (
                db.query(Detection)
                .filter(Detection.media_id.in_(b))
                .order_by(Detection.serial_no.asc(), Detection.created_at.asc())
                .all()
            ),
        )
        if media_ids
        else []
    )
    detections_by_id: Dict[uuid.UUID, Detection] = {}
    detections_all: List[Detection] = []
    for d in detections_raw:
        if d.id not in detections_by_id:
            detections_by_id[d.id] = d
            detections_all.append(d)

    zone_filter = (zone or "").strip().lower()
    if zone_filter:
        detections_filtered = [d for d in detections_all if (d.zone or "").strip().lower() == zone_filter]
    else:
        detections_filtered = detections_all

    detections_by_media: Dict[uuid.UUID, List[Detection]] = defaultdict(list)
    detections_by_inspection: Dict[uuid.UUID, List[Detection]] = defaultdict(list)
    for d in detections_filtered:
        detections_by_media[d.media_id].append(d)
        med = media_by_id.get(d.media_id)
        if med and med.inspection_id:
            detections_by_inspection[med.inspection_id].append(d)

    extractions_rows: List[Extraction] = (
        _chunked_fetch(
            media_ids,
            lambda b: db.query(Extraction).filter(Extraction.media_id.in_(b)).order_by(Extraction.created_at.desc()).all(),
        )
        if media_ids
        else []
    )

    findings_raw: List[Finding] = (
        _chunked_fetch(
            insp_ids,
            lambda b: db.query(Finding).filter(Finding.inspection_id.in_(b)).order_by(Finding.created_at.desc()).all(),
        )
        if insp_ids
        else []
    )
    findings_by_id: Dict[uuid.UUID, Finding] = {}
    findings_all: List[Finding] = []
    for f in findings_raw:
        if f.id not in findings_by_id:
            findings_by_id[f.id] = f
            findings_all.append(f)

    rule_ids_needed = list({f.rule_id for f in findings_all if f.rule_id})
    rules_by_id: Dict[uuid.UUID, Rule] = {}
    if rule_ids_needed:
        for r in _chunked_fetch(rule_ids_needed, lambda b: db.query(Rule).filter(Rule.id.in_(b)).all()):
            rules_by_id[r.id] = r
    for r in db.query(Rule).filter(Rule.is_active.is_(True)).all():
        rules_by_id.setdefault(r.id, r)

    policies_q = db.query(Policy).filter(Policy.is_active.is_(True))
    if effective_company_id:
        policies_q = policies_q.filter(or_(Policy.company_id == effective_company_id, Policy.company_id.is_(None)))
    policies_rows = policies_q.order_by(Policy.created_at.desc()).all()
    policies_by_id: Dict[uuid.UUID, Policy] = {p.id: p for p in policies_rows}

    finding_ids_all = [f.id for f in findings_all]
    tickets_map_by_id: Dict[uuid.UUID, Ticket] = {}
    if finding_ids_all:
        for t in _chunked_fetch(finding_ids_all, lambda b: db.query(Ticket).filter(Ticket.finding_id.in_(b)).all()):
            tickets_map_by_id[t.id] = t
    if insp_ids:
        for t in _chunked_fetch(insp_ids, lambda b: db.query(Ticket).filter(Ticket.inspection_id.in_(b)).all()):
            tickets_map_by_id[t.id] = t
    tickets_all = sorted(tickets_map_by_id.values(), key=lambda t: t.created_at or datetime.min, reverse=True)
    for t in tickets_all:
        for uid in (t.created_by, t.assigned_to, t.approved_by):
            if uid:
                user_ids_needed.add(uid)

    review_map_by_id: Dict[uuid.UUID, Review] = {}
    if insp_ids:
        for rev in _chunked_fetch(insp_ids, lambda b: db.query(Review).filter(Review.inspection_id.in_(b)).all()):
            review_map_by_id[rev.id] = rev
    review_entity_ids = list(set(finding_ids_all) | {d.id for d in detections_all} | {e.id for e in extractions_rows})
    if review_entity_ids:
        for rev in _chunked_fetch(review_entity_ids, lambda b: db.query(Review).filter(Review.item_id.in_(b)).all()):
            review_map_by_id[rev.id] = rev
    reviews_all = sorted(review_map_by_id.values(), key=lambda r: r.created_at or datetime.min, reverse=True)
    for rev in reviews_all:
        if rev.reviewer_id:
            user_ids_needed.add(rev.reviewer_id)

    jobs_raw: List[Job] = (
        _chunked_fetch(
            insp_ids,
            lambda b: db.query(Job).filter(Job.inspection_id.in_(b)).order_by(Job.created_at.desc()).all(),
        )
        if insp_ids
        else []
    )
    jobs_by_id: Dict[uuid.UUID, Job] = {}
    jobs_rows: List[Job] = []
    for j in jobs_raw:
        if j.id not in jobs_by_id:
            jobs_by_id[j.id] = j
            jobs_rows.append(j)
    jobs_by_inspection: Dict[uuid.UUID, List[Job]] = defaultdict(list)
    for j in jobs_rows:
        if j.inspection_id:
            jobs_by_inspection[j.inspection_id].append(j)

    users_by_id: Dict[uuid.UUID, User] = (
        {u.id: u for u in _chunked_fetch(list(user_ids_needed), lambda b: db.query(User).filter(User.id.in_(b)).all())}
        if user_ids_needed
        else {}
    )

    reviews_by_item: Dict[uuid.UUID, List[Review]] = defaultdict(list)
    reviews_by_insp: Dict[uuid.UUID, List[Review]] = defaultdict(list)
    for rev in reviews_all:
        reviews_by_item[rev.item_id].append(rev)
        if rev.inspection_id:
            reviews_by_insp[rev.inspection_id].append(rev)

    tickets_by_finding: Dict[uuid.UUID, List[Ticket]] = defaultdict(list)
    for t in tickets_all:
        if t.finding_id:
            tickets_by_finding[t.finding_id].append(t)

    # Filter unique findings strictly without duplication
    sev_filter = (severity or "").strip().lower()
    cat_filter = (category or "").strip().lower()
    comp_filter = (compliance_status or "").strip().upper()
    tck_filter = (ticket_status or "").strip().lower()

    findings_filtered: List[Finding] = []
    det_id_strs = {str(d.id) for d in detections_all}
    det_by_id_str = {str(d.id): d for d in detections_all}

    for f in findings_all:
        rule = rules_by_id.get(f.rule_id) if f.rule_id else None
        f_status_norm = _norm_status(f.status)
        f_sev_norm = _norm_severity(rule.severity if (rule and not f.severity) else f.severity).lower()
        cat_txt = f"{(rule.rule_type if rule else '')} {(rule.name if rule else '')} {(rule.policy_ref if rule else '')} {f.title or ''}".lower()
        if sev_filter and sev_filter != "all" and f_sev_norm != sev_filter:
            continue
        if comp_filter and comp_filter != "ALL" and f_status_norm != comp_filter:
            continue
        if cat_filter and cat_filter != "all" and cat_filter not in cat_txt:
            continue
        if zone_filter:
            f_zones = {
                (d.zone or "").strip().lower()
                for d in detections_by_inspection.get(f.inspection_id, [])
                if d.media_id == f.media_id or str(d.id) in (f.evidence_ids or [])
            }
            if zone_filter not in f_zones:
                continue
        findings_filtered.append(f)

    findings_by_inspection: Dict[uuid.UUID, List[Finding]] = defaultdict(list)
    findings_by_media: Dict[uuid.UUID, List[str]] = defaultdict(list)
    for f in findings_filtered:
        findings_by_inspection[f.inspection_id].append(f)
        if f.media_id:
            findings_by_media[f.media_id].append(str(f.id))

    media_root = Path(get_settings().MEDIA_STORAGE_PATH)
    repo_root = Path(__file__).resolve().parents[3]
    media_ann_cache: Dict[uuid.UUID, Optional[str]] = {}
    media_avail_cache: Dict[uuid.UUID, bool] = {}
    for m in media_rows:
        ann = _fast_annotated_path(m, media_root)
        media_ann_cache[m.id] = ann
        media_avail_cache[m.id] = _check_media_file_available(m, media_root, ann, repo_root)

    # ------------------------------------------------------------------
    # Serialize unique findings with clear Rule vs Finding vs Verification split
    # ------------------------------------------------------------------
    findings_serialized: List[Dict[str, Any]] = []
    missing_policy_ref_count = 0
    for f in findings_filtered:
        rule = rules_by_id.get(f.rule_id) if f.rule_id else None
        policy = policies_by_id.get(rule.policy_id) if (rule and rule.policy_id) else None
        med = media_by_id.get(f.media_id) if f.media_id else None
        insp_obj = insp_by_id.get(f.inspection_id)
        eff_site_id = f.site_id or (insp_obj.site_id if insp_obj else None) or (med.site_id if med else None)
        s_obj = site_map.get(eff_site_id) if eff_site_id else None
        ev_list = list(f.evidence_ids) if isinstance(f.evidence_ids, list) else []
        linked_det_ids = list(dict.fromkeys(str(eid) for eid in ev_list if str(eid) in det_id_strs))
        if not linked_det_ids and f.media_id:
            linked_det_ids = [str(d.id) for d in detections_by_media.get(f.media_id, [])]
        linked_zones = sorted({det_by_id_str[did].zone for did in linked_det_ids if did in det_by_id_str and det_by_id_str[did].zone})
        policy_ref = (rule.policy_ref if rule else None) or ""
        if not policy_ref.strip():
            missing_policy_ref_count += 1

        comp_status = _norm_status(f.status)
        verif_state, latest_rev, human_rev_label = _resolve_finding_verification(
            f, comp_status, linked_det_ids, reviews_by_item, reviews_by_insp, tickets_by_finding
        )
        is_confirmed_viol = comp_status == "FAIL" and verif_state == "CONFIRMED"
        is_unverified_viol = comp_status == "FAIL" and verif_state == "UNVERIFIED"
        is_rejected_viol = comp_status == "FAIL" and verif_state == "REJECTED"

        med_ann = media_ann_cache.get(med.id) if med else None
        med_available = media_avail_cache.get(med.id, False) if med else False
        med_tickets = tickets_by_finding.get(f.id, [])
        t_statuses = [str(t.status or "proposed").lower() for t in med_tickets]
        if not med_tickets:
            ca_status_label = "No Corrective Action"
        elif any(st in _CLOSED_TICKET_STATUSES for st in t_statuses):
            ca_status_label = "Closed"
        elif any(st in _IN_PROGRESS_TICKET_STATUSES for st in t_statuses):
            ca_status_label = "In Progress"
        else:
            ca_status_label = t_statuses[0].replace("_", " ").title()

        f_sev = _norm_severity(f.severity or (rule.severity if rule else None))
        rec_text = (
            f"Remediate '{rule.name}' ({policy_ref or 'Site SOP'})"
            if rule and comp_status in ("FAIL", "REVIEW")
            else (f.reasoning or "No remediation required.")
        )

        findings_serialized.append({
            "finding_id": str(f.id),
            "inspection_id": str(f.inspection_id),
            "inspection_title": (insp_obj.summary or "").strip() if insp_obj else f"Inspection {str(f.inspection_id)[:8]}",
            "site_id": str(eff_site_id) if eff_site_id else None,
            "site_name": s_obj.name if s_obj else "Unavailable",
            "zones": linked_zones or ["Unspecified"],
            "rule_id": str(f.rule_id) if f.rule_id else None,
            "rule_name": rule.name if rule else (f.title or "Rule Unavailable"),
            "rule_type": rule.rule_type if rule else "general",
            "policy_id": str(policy.id) if policy else (str(rule.policy_id) if rule and rule.policy_id else None),
            "policy_name": policy.title if policy else "Policy title unavailable",
            "policy_version": policy.version if policy else "Unavailable",
            "policy_ref": policy_ref or "Policy reference unavailable",
            "title": f.title or (rule.name if rule else "Compliance Finding"),
            "description": f.reasoning or (rule.description if rule else "No evaluation reasoning recorded."),
            "recommendation": rec_text,
            "compliance_status": comp_status,
            "severity": f_sev,
            "verification_state": verif_state,
            "confirmed_violation": is_confirmed_viol,
            "unverified_potential_violation": is_unverified_viol,
            "rejected_violation": is_rejected_viol,
            "human_review_status": human_rev_label,
            "reviewed_by": _user_display_name(users_by_id.get(latest_rev.reviewer_id)) if latest_rev else None,
            "reviewed_at": latest_rev.created_at.isoformat() if latest_rev and latest_rev.created_at else None,
            "linked_detection_ids": linked_det_ids,
            "evidence_ids": [str(x) for x in ev_list],
            "media_id": str(f.media_id) if f.media_id else None,
            "original_media_ref": _extract_minio_key(med, med.path) if med else None,
            "annotated_media_ref": sanitize_storage_reference(med_ann, med.filename) if (med and med_ann) else None,
            "evidence_available": med_available,
            "corrective_action_status": ca_status_label,
            "created_at": f.created_at.isoformat() if f.created_at else None,
        })

    # Detection serialization + analytics (strictly deduplicated by Detection.id)
    detections_serialized: List[Dict[str, Any]] = []
    det_class_counts: Counter[str] = Counter()
    det_site_counts: Counter[str] = Counter()
    det_insp_counts: Counter[str] = Counter()
    det_conf_levels: Counter[str] = Counter({"High": 0, "Medium": 0, "Low": 0})
    det_conf_bands: Counter[str] = Counter({"<0.50": 0, "0.50-0.74": 0, "0.75-0.89": 0, ">=0.90": 0})
    det_model_counts: Counter[str] = Counter()
    det_verif_counts: Counter[str] = Counter()
    verified_det_count = 0
    unverified_det_count = 0
    accepted_det_count = 0
    rejected_det_count = 0

    for d in detections_filtered:
        med = media_by_id.get(d.media_id)
        d_revs = reviews_by_item.get(d.id, [])
        d_meta = d.metadata_json if isinstance(d.metadata_json, dict) else {}
        latest_rev = d_revs[0] if d_revs else None
        human_status = (
            str(latest_rev.action).upper()
            if latest_rev
            else (str(d_meta.get("review_status")).upper() if d_meta.get("review_status") else "UNVERIFIED")
        )
        conf = round(float(d.confidence or 0.0), 4)
        conf_lvl = _confidence_level(conf, confidence_high_threshold, confidence_medium_threshold)
        band = _confidence_band(conf)
        model_v = d.model_version or "YOLO11s"
        eff_site = d.site_id or (med.site_id if med else None)
        s_obj = site_map.get(eff_site) if eff_site else None
        site_label = s_obj.name if s_obj else "Unspecified Site"
        insp_ref_str = str(med.inspection_id) if (med and med.inspection_id) else "Unlinked"
        med_ann = media_ann_cache.get(med.id) if med else None

        det_class_counts[str(d.class_name or "object")] += 1
        det_site_counts[site_label] += 1
        det_insp_counts[insp_ref_str[:8]] += 1
        det_conf_levels[conf_lvl] += 1
        det_conf_bands[band] += 1
        det_model_counts[model_v] += 1
        det_verif_counts[human_status] += 1

        if human_status == "UNVERIFIED":
            unverified_det_count += 1
        else:
            verified_det_count += 1
            if human_status in ("ACCEPTED", "CORRECTED"):
                accepted_det_count += 1
            elif human_status == "REJECTED":
                rejected_det_count += 1

        detections_serialized.append({
            "detection_id": str(d.id),
            "inspection_id": str(med.inspection_id) if (med and med.inspection_id) else None,
            "media_id": str(d.media_id),
            "site_id": str(eff_site) if eff_site else None,
            "site_name": site_label,
            "class_name": d.class_name,
            "confidence": conf,
            "confidence_level": conf_lvl,
            "confidence_band": band,
            "bounding_box": d.bounding_box if isinstance(d.bounding_box, list) else None,
            "zone": d.zone or "Unspecified",
            "frame_no": int(d.frame_no or 0),
            "timestamp_seconds": round(float(d.timestamp_seconds or 0.0), 2),
            "model_version": model_v,
            "original_media_ref": _extract_minio_key(med, med.path) if med else "Unavailable",
            "annotated_media_ref": sanitize_storage_reference(med_ann, med.filename) if (med and med_ann) else None,
            "human_verification_status": human_status,
            "reviewer_name": _user_display_name(users_by_id.get(latest_rev.reviewer_id)) if latest_rev else None,
            "detected_at": d.created_at.isoformat() if d.created_at else None,
            "summary": d.summary or "",
        })

    # ------------------------------------------------------------------
    # Inspection & Job aggregation (strictly independent!)
    # ------------------------------------------------------------------
    inspections_serialized: List[Dict[str, Any]] = []
    insp_status_totals: Counter[str] = Counter()
    job_status_totals: Counter[str] = Counter()
    job_failures_list: List[Dict[str, Any]] = []

    for j in jobs_rows:
        jst = str(j.status or "queued").strip().lower()
        if jst in _JOB_FAILED_STATUSES:
            job_status_totals["failed"] += 1
            job_failures_list.append({
                "job_id": str(j.id),
                "job_type": j.job_type,
                "inspection_id": str(j.inspection_id) if j.inspection_id else None,
                "site_id": str(j.site_id) if j.site_id else None,
                "error_message": j.error_message or "Job failed without detailed error message.",
                "created_at": j.created_at.isoformat() if j.created_at else None,
            })
        elif jst in _JOB_COMPLETED_STATUSES:
            job_status_totals["completed"] += 1
        elif jst in _JOB_PROCESSING_STATUSES:
            job_status_totals["processing"] += 1
        else:
            job_status_totals["queued"] += 1

    findings_serialized_by_insp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for f_row in findings_serialized:
        findings_serialized_by_insp[f_row["inspection_id"]].append(f_row)

    for insp in inspections:
        insp_status_bucket = _classify_inspection_status(insp.status)
        insp_status_totals[insp_status_bucket] += 1

        s_obj = site_map.get(insp.site_id)
        u_assignee = users_by_id.get(insp.assigned_to_user_id)
        u_uploader = users_by_id.get(insp.user_id)
        insp_revs = reviews_by_insp.get(insp.id, [])
        accepted_rev = next((r for r in insp_revs if str(r.action or "").lower() == "accepted"), None)

        insp_media = media_by_inspection.get(insp.id, [])
        insp_dets = detections_by_inspection.get(insp.id, [])
        insp_f_rows = findings_serialized_by_insp.get(str(insp.id), [])
        insp_jobs = jobs_by_inspection.get(insp.id, [])

        insp_pending_jobs = sum(
            1 for j in insp_jobs if str(j.status or "").lower() in (_JOB_PENDING_STATUSES | _JOB_PROCESSING_STATUSES)
        )
        insp_failed_jobs = sum(1 for j in insp_jobs if str(j.status or "").lower() in _JOB_FAILED_STATUSES)

        zones_for_insp = sorted({d.zone for d in insp_dets if d.zone})
        f_pass = sum(1 for f in insp_f_rows if f["compliance_status"] == "PASS")
        f_fail = sum(1 for f in insp_f_rows if f["compliance_status"] == "FAIL")
        f_rev = sum(1 for f in insp_f_rows if f["compliance_status"] == "REVIEW")
        f_conf_viol = sum(1 for f in insp_f_rows if f["confirmed_violation"])
        f_unver_viol = sum(1 for f in insp_f_rows if f["unverified_potential_violation"])
        insp_comp_pct = _compliance_pct(f_pass, f_fail)

        # Processing status is strictly job/pipeline state (does NOT overwrite insp_status_bucket)
        if insp_failed_jobs > 0:
            proc_label = "job_failed"
        elif insp_pending_jobs > 0:
            proc_label = "job_pending"
        elif insp_jobs:
            proc_label = "jobs_completed"
        else:
            proc_label = insp_status_bucket

        inspections_serialized.append({
            "inspection_id": str(insp.id),
            "title": (insp.summary or "").strip() or f"Site Inspection {str(insp.id)[:8]}",
            "inspection_type": "Safety & Compliance",
            "site_id": str(insp.site_id),
            "site_name": s_obj.name if s_obj else "Unavailable",
            "zones": zones_for_insp or ["Unavailable"],
            "assigned_employee": _user_display_name(u_assignee, _user_display_name(u_uploader)),
            "inspector_id": str(insp.user_id or insp.assigned_to_user_id) if (insp.user_id or insp.assigned_to_user_id) else None,
            "inspector_name": _user_display_name(u_uploader or u_assignee),
            "status": insp.status,
            "status_bucket": insp_status_bucket,
            "processing_status": proc_label,
            "pass_rate": insp_comp_pct,
            "pass_rate_display": _format_compliance_pct(insp_comp_pct),
            "checklist_summary": {"pass": f_pass, "fail": f_fail, "review": f_rev},
            "evidence_count": len(insp_media),
            "detection_count": len(insp_dets),
            "finding_count": len(insp_f_rows),
            "confirmed_violations_count": f_conf_viol,
            "unverified_potential_violations_count": f_unver_viol,
            "comments": insp.comments or "No observations recorded",
            "capture_source": "SiteSense Field / API Upload",
            "inspection_date": insp.created_at.isoformat() if insp.created_at else None,
            "completed_at": insp.updated_at.isoformat() if (insp.updated_at and insp_status_bucket == "completed") else None,
            "submitted_at": insp.updated_at.isoformat() if (insp.updated_at and str(insp.status or "").lower() in ("under_review", "completed")) else None,
            "due_date": insp.due_date.isoformat() if insp.due_date else None,
            "human_approved": accepted_rev is not None,
            "approval_status": (
                f"Approved by {_user_display_name(users_by_id.get(accepted_rev.reviewer_id))} on {accepted_rev.created_at.isoformat()}"
                if accepted_rev
                else "Not Approved (Pending Human Review)"
            ),
            "pending_jobs": insp_pending_jobs,
            "failed_jobs": insp_failed_jobs,
        })

    # ------------------------------------------------------------------
    # Media & Evidence aggregation (independent of failed jobs unless media quality/file missing)
    # ------------------------------------------------------------------
    upload_counts = Counter(str(m.type or "doc").lower() for m in media_rows)
    images_count = upload_counts.get("image", 0) + upload_counts.get("photo", 0)
    videos_count = upload_counts.get("video", 0)
    documents_count = upload_counts.get("doc", 0) + upload_counts.get("pdf", 0)

    media_serialized: List[Dict[str, Any]] = []
    evidence_images: List[Dict[str, Any]] = []
    media_success_count = 0
    media_pending_count = 0
    media_failed_count = 0
    media_unavailable_count = 0

    for m in media_rows:
        m_meta = dict(m.metadata_json) if isinstance(m.metadata_json, dict) else {}
        ann_path = media_ann_cache.get(m.id)
        file_available = media_avail_cache.get(m.id, False)
        m_type = str(m.type or "doc").lower()
        linked_det_ids = [str(d.id) for d in detections_by_media.get(m.id, [])]
        linked_find_ids = list(findings_by_media.get(m.id, []))
        m_insp = insp_by_id.get(m.inspection_id) if m.inspection_id else None
        s_obj = site_map.get(m.site_id) if m.site_id else (site_map.get(m_insp.site_id) if m_insp else None)
        insp_jobs = jobs_by_inspection.get(m.inspection_id, []) if m.inspection_id else []
        q_flag = str(m_meta.get("quality_flag") or "passed").strip().lower()

        if q_flag in ("failed", "rejected", "corrupt"):
            proc_status = "failed"
            media_failed_count += 1
        elif q_flag in ("pending", "processing") or (
            m_insp and _classify_inspection_status(m_insp.status) in ("pending", "in_progress") and not linked_det_ids
        ):
            proc_status = "pending"
            media_pending_count += 1
        else:
            proc_status = "completed"
            media_success_count += 1

        if not file_available:
            media_unavailable_count += 1

        storage_key = _extract_minio_key(m, m.path)
        ann_key = sanitize_storage_reference(str(ann_path), m.filename) if ann_path else None
        avail_warning = None if file_available else "Evidence image unavailable"
        media_serialized.append({
            "media_id": str(m.id),
            "inspection_id": str(m.inspection_id) if m.inspection_id else None,
            "site_id": str(s_obj.id) if s_obj else (str(m.site_id) if m.site_id else None),
            "site_name": s_obj.name if s_obj else "Unavailable",
            "filename": m.filename or Path(str(m.path or "media")).name,
            "type": m_type,
            "mime_type": m.mime_type or "Unavailable",
            "file_size_bytes": int(m.file_size_bytes or 0),
            "storage_key": storage_key,
            "annotated_storage_key": ann_key,
            "is_annotated": bool(ann_path),
            "processing_status": proc_status,
            "has_failed_job": any(str(j.status or "").lower() in _JOB_FAILED_STATUSES for j in insp_jobs),
            "file_available": file_available,
            "availability_warning": avail_warning,
            "uploaded_at": m.created_at.isoformat() if m.created_at else None,
            "uploaded_by": _user_display_name(users_by_id.get(m.uploaded_by)),
            "detection_ids": linked_det_ids,
            "finding_ids": linked_find_ids,
        })
        if m_type in ("image", "photo"):
            ev_entry: Dict[str, Any] = {
                "media_id": str(m.id),
                "inspection_id": str(m.inspection_id) if m.inspection_id else None,
                "site_name": s_obj.name if s_obj else "Unavailable",
                "filename": m.filename or Path(str(ann_path or m.path or "evidence.jpg")).name,
                "media_path": m.path,
                "annotated_path": ann_path,
                "storage_key": storage_key,
                "annotated_storage_key": ann_key,
                "is_annotated": bool(ann_path),
                "file_available": file_available,
                "availability_warning": avail_warning,
                "detection_ids": linked_det_ids,
                "finding_ids": linked_find_ids,
                "uploaded_at": m.created_at.isoformat() if m.created_at else None,
                "processing_status": proc_status,
                "caption": f"{m.filename or 'Site Image'}" + (" [Annotated]" if ann_path else " [Original]"),
            }
            preview_b64 = m_meta.get("annotated_preview_jpeg_b64") or m_meta.get("inline_preview_jpeg_b64")
            if preview_b64 and export_format == "pdf":
                ev_entry["_preview_b64"] = str(preview_b64)
            evidence_images.append(ev_entry)

    # Policies & rules
    policies_serialized = [
        {
            "policy_id": str(p.id),
            "title": p.title,
            "version": p.version,
            "source_file": sanitize_storage_reference(p.source_file, p.title),
            "company_scope": companies_by_id[p.company_id].name if (p.company_id and p.company_id in companies_by_id) else "Organization / Global",
            "effective_date": p.effective_date.isoformat() if p.effective_date else None,
            "status": p.status,
        }
        for p in policies_rows
    ]
    rules_serialized = [
        {
            "rule_id": str(r.id),
            "policy_id": str(r.policy_id) if r.policy_id else None,
            "rule_name": r.name,
            "rule_type": r.rule_type,
            "policy_ref": r.policy_ref,
            "severity": _norm_severity(r.severity),
            "description": r.description,
            "is_active": bool(r.is_active),
        }
        for r in rules_by_id.values()
    ]

    # ------------------------------------------------------------------
    # Corrective Actions (mutually exclusive buckets + cutoff overdue + missing-ticket Critical/High check)
    # ------------------------------------------------------------------
    tickets_filtered = [
        t
        for t in tickets_all
        if not tck_filter or tck_filter == "all" or str(t.status or "").strip().lower() == tck_filter
    ]

    tickets_serialized: List[Dict[str, Any]] = []
    open_actions = 0
    in_progress_actions = 0
    closed_actions = 0
    rejected_actions = 0
    overdue_actions = 0
    unassigned_actions = 0
    crit_high_linked_actions = 0
    finding_by_id_ser = {f["finding_id"]: f for f in findings_serialized}

    for t in tickets_filtered:
        t_stat = str(t.status or "proposed").strip().lower()
        is_closed = t_stat in _CLOSED_TICKET_STATUSES
        is_rejected = t_stat in _REJECTED_TICKET_STATUSES
        is_in_progress = t_stat in _IN_PROGRESS_TICKET_STATUSES
        if is_closed:
            closed_actions += 1
        elif is_rejected:
            rejected_actions += 1
        elif is_in_progress:
            in_progress_actions += 1
        else:
            open_actions += 1

        if t.assigned_to is None:
            unassigned_actions += 1

        due_dt_utc = _to_utc_aware(t.due_date)
        is_overdue = bool(due_dt_utc is not None and not is_closed and not is_rejected and due_dt_utc < effective_cutoff_utc)
        if is_overdue:
            overdue_actions += 1

        linked_f = finding_by_id_ser.get(str(t.finding_id))
        f_sev = linked_f["severity"] if linked_f else _norm_severity(t.priority)
        if f_sev in ("Critical", "High"):
            crit_high_linked_actions += 1

        resolved_t_site_id = t.site_id
        if resolved_t_site_id is None and t.inspection_id and t.inspection_id in insp_by_id:
            resolved_t_site_id = insp_by_id[t.inspection_id].site_id
        if resolved_t_site_id is None and linked_f and linked_f.get("site_id"):
            try:
                resolved_t_site_id = uuid.UUID(str(linked_f["site_id"]))
            except ValueError:
                pass

        item_dict = {
            "ticket_id": str(t.id),
            "finding_id": str(t.finding_id) if t.finding_id else None,
            "inspection_id": str(t.inspection_id) if t.inspection_id else None,
            "site_id": str(resolved_t_site_id) if resolved_t_site_id else None,
            "site_name": site_map[resolved_t_site_id].name if (resolved_t_site_id and resolved_t_site_id in site_map) else "Unavailable",
            "title": t.title or "Remediation Ticket",
            "description": t.description or "",
            "status": t_stat,
            "priority": t.priority,
            "severity": f_sev,
            "is_overdue": is_overdue,
            "assigned_to": _user_display_name(users_by_id.get(t.assigned_to), "Unassigned"),
            "approved_by": _user_display_name(users_by_id.get(t.approved_by), "Pending Approval"),
            "approved_at": t.approved_at.isoformat() if t.approved_at else None,
            "due_date": t.due_date.isoformat() if t.due_date else None,
            "resolution_notes": t.resolution_notes or "",
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        tickets_serialized.append(item_dict)

    # Unresolved Critical/High CONFIRMED violations — remains unresolved until a closed ticket confirms closure!
    closed_finding_ids = {t["finding_id"] for t in tickets_serialized if t["status"] in _CLOSED_TICKET_STATUSES and t["finding_id"]}
    tickets_by_finding_ser: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for t in tickets_serialized:
        if t["finding_id"]:
            tickets_by_finding_ser[t["finding_id"]].append(t)

    unresolved_critical_high_violations: List[Dict[str, Any]] = []
    for f in findings_serialized:
        if not f["confirmed_violation"] or f["severity"] not in ("Critical", "High"):
            continue
        if f["finding_id"] in closed_finding_ids:
            continue
        f_tcks = tickets_by_finding_ser.get(f["finding_id"], [])
        unresolved_critical_high_violations.append({
            "finding_id": f["finding_id"],
            "inspection_id": f["inspection_id"],
            "site_id": f["site_id"],
            "site_name": f["site_name"],
            "rule_name": f["rule_name"],
            "policy_ref": f["policy_ref"],
            "severity": f["severity"],
            "title": f["title"],
            "ticket_count": len(f_tcks),
            "ticket_status": f_tcks[0]["status"] if f_tcks else "missing_corrective_action",
            "assigned_to": f_tcks[0]["assigned_to"] if f_tcks else "Unassigned",
            "is_overdue": any(t["is_overdue"] for t in f_tcks),
        })

    reviews_serialized = [
        {
            "review_id": str(r.id),
            "item_type": r.item_type,
            "item_id": str(r.item_id),
            "inspection_id": str(r.inspection_id) if r.inspection_id else None,
            "action": r.action,
            "reviewer_name": _user_display_name(users_by_id.get(r.reviewer_id)),
            "reviewer_notes": r.reviewer_notes or "",
            "reviewed_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in reviews_all
    ]

    # ------------------------------------------------------------------
    # Company-wide compliance, findings & severity aggregation
    # ------------------------------------------------------------------
    pass_count = sum(1 for f in findings_serialized if f["compliance_status"] == "PASS")
    fail_count = sum(1 for f in findings_serialized if f["compliance_status"] == "FAIL")
    review_count = sum(1 for f in findings_serialized if f["compliance_status"] == "REVIEW")

    confirmed_violations_list = [f for f in findings_serialized if f["confirmed_violation"]]
    unverified_violations_list = [f for f in findings_serialized if f["unverified_potential_violation"]]
    rejected_fail_list = [f for f in findings_serialized if f["rejected_violation"]]

    confirmed_violations_count = len(confirmed_violations_list)
    unverified_potential_count = len(unverified_violations_list)
    rejected_fail_count = len(rejected_fail_list)

    overall_compliance_pct = _compliance_pct(pass_count, fail_count)
    overall_compliance_display = _format_compliance_pct(overall_compliance_pct)

    sev_all_counter = Counter(f["severity"] for f in findings_serialized)
    sev_conf_counter = Counter(f["severity"] for f in confirmed_violations_list)
    sev_unver_counter = Counter(f["severity"] for f in unverified_violations_list)

    sev_all_dict = {k: sev_all_counter.get(k, 0) for k in SEVERITY_LEVELS}
    sev_conf_dict = {k: sev_conf_counter.get(k, 0) for k in SEVERITY_LEVELS}
    sev_unver_dict = {k: sev_unver_counter.get(k, 0) for k in SEVERITY_LEVELS}

    crit_confirmed_count = sev_conf_dict["Critical"]
    high_confirmed_count = sev_conf_dict["High"]
    critical_high_confirmed = crit_confirmed_count + high_confirmed_count
    critical_high_unverified = sev_unver_dict["Critical"] + sev_unver_dict["High"]

    cat_counts = Counter(f["rule_type"] for f in findings_serialized if f["compliance_status"] in ("FAIL", "REVIEW"))
    rule_viol_counts = Counter(f["rule_name"] for f in confirmed_violations_list)
    rule_flag_counts = Counter(f["rule_name"] for f in findings_serialized if f["compliance_status"] in ("FAIL", "REVIEW"))

    insps_by_site_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for insp_row in inspections_serialized:
        insps_by_site_id[insp_row["site_id"]].append(insp_row)

    findings_by_site_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for f_row in findings_serialized:
        findings_by_site_id[f_row["site_id"] or "unassigned"].append(f_row)

    dets_by_site_id: Dict[str, int] = Counter(d["site_id"] or "unassigned" for d in detections_serialized)
    media_by_site_id: Dict[str, int] = Counter(m["site_id"] or "unassigned" for m in media_serialized)
    tickets_by_site_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for t_row in tickets_serialized:
        tickets_by_site_id[t_row["site_id"] or "unassigned"].append(t_row)

    ordered_site_ids: List[str] = list(dict.fromkeys([i["site_id"] for i in inspections_serialized]))
    if requested_site_ids:
        for sid in requested_site_ids:
            if str(sid) not in ordered_site_ids and sid in site_map:
                ordered_site_ids.append(str(sid))

    site_summaries: List[Dict[str, Any]] = []
    inspections_by_site: List[Dict[str, Any]] = []

    for sid_str in ordered_site_ids:
        sid_uuid = uuid.UUID(sid_str) if re.match(r"^[0-9a-f-]{36}$", sid_str, re.I) else None
        s_obj = site_map.get(sid_uuid) if sid_uuid else None
        s_name = s_obj.name if s_obj else "Unavailable"
        s_loc = _site_location_str(s_obj)
        s_insps = insps_by_site_id.get(sid_str, [])
        s_findings = findings_by_site_id.get(sid_str, [])
        s_tickets = tickets_by_site_id.get(sid_str, [])

        s_pass = sum(1 for f in s_findings if f["compliance_status"] == "PASS")
        s_fail = sum(1 for f in s_findings if f["compliance_status"] == "FAIL")
        s_rev = sum(1 for f in s_findings if f["compliance_status"] == "REVIEW")
        s_conf_v = sum(1 for f in s_findings if f["confirmed_violation"])
        s_unver_v = sum(1 for f in s_findings if f["unverified_potential_violation"])
        s_comp_pct = _compliance_pct(s_pass, s_fail)

        s_sev_all = Counter(f["severity"] for f in s_findings)
        s_sev_conf = Counter(f["severity"] for f in s_findings if f["confirmed_violation"])
        s_top_viol = Counter(f["rule_name"] for f in s_findings if f["compliance_status"] in ("FAIL", "REVIEW"))

        s_open_tck = sum(1 for t in s_tickets if t["status"] not in _CLOSED_TICKET_STATUSES and t["status"] not in _REJECTED_TICKET_STATUSES and t["status"] not in _IN_PROGRESS_TICKET_STATUSES)
        s_inprog_tck = sum(1 for t in s_tickets if t["status"] in _IN_PROGRESS_TICKET_STATUSES)
        s_closed_tck = sum(1 for t in s_tickets if t["status"] in _CLOSED_TICKET_STATUSES)
        s_overdue_tck = sum(1 for t in s_tickets if t["is_overdue"])

        site_summaries.append({
            "site_id": sid_str,
            "site_name": s_name,
            "location": s_loc,
            "site_type": getattr(s_obj, "type", None) or "warehouse",
            "total_inspections": len(s_insps),
            "completed_inspections": sum(1 for i in s_insps if i["status_bucket"] == "completed"),
            "pending_inspections": sum(1 for i in s_insps if i["status_bucket"] == "pending"),
            "in_progress_inspections": sum(1 for i in s_insps if i["status_bucket"] == "in_progress"),
            "failed_inspections": sum(1 for i in s_insps if i["status_bucket"] == "failed"),
            "cancelled_inspections": sum(1 for i in s_insps if i["status_bucket"] == "cancelled"),
            "total_evidence_files": media_by_site_id.get(sid_str, 0),
            "total_ai_detections": dets_by_site_id.get(sid_str, 0),
            "total_unique_findings": len(s_findings),
            "confirmed_violations": s_conf_v,
            "unverified_potential_violations": s_unver_v,
            "fail_checks": s_fail,
            "review_findings": s_rev,
            "passed_findings": s_pass,
            "severity_distribution": {k: s_sev_all.get(k, 0) for k in SEVERITY_LEVELS},
            "confirmed_severity_distribution": {k: s_sev_conf.get(k, 0) for k in SEVERITY_LEVELS},
            "compliance_percentage": s_comp_pct,
            "compliance_percentage_display": _format_compliance_pct(s_comp_pct),
            "open_corrective_actions": s_open_tck + s_inprog_tck,
            "in_progress_corrective_actions": s_inprog_tck,
            "resolved_corrective_actions": s_closed_tck,
            "overdue_corrective_actions": s_overdue_tck,
            "top_recurring_violations": [{"rule": k, "count": v} for k, v in s_top_viol.most_common(5)],
        })
        inspections_by_site.append({
            "site_id": sid_str,
            "site_name": s_name,
            "location": s_loc,
            "inspections": s_insps,
        })

    # Trends & repeated violations
    zone_repeat_counts: Counter[str] = Counter()
    for f in findings_serialized:
        if f["compliance_status"] not in ("FAIL", "REVIEW"):
            continue
        for z in f["zones"]:
            zone_repeat_counts[z] += 1

    trend_by_day: Dict[str, Dict[str, int]] = defaultdict(lambda: {"inspections": 0, "violations": 0, "passed": 0})
    for insp_r in inspections_serialized:
        day_key = (insp_r["inspection_date"] or "")[:10] or "Unknown"
        trend_by_day[day_key]["inspections"] += 1
    for f_r in findings_serialized:
        day_key = (f_r["created_at"] or "")[:10] or "Unknown"
        if f_r["confirmed_violation"]:
            trend_by_day[day_key]["violations"] += 1
        elif f_r["compliance_status"] == "PASS":
            trend_by_day[day_key]["passed"] += 1

    active_open_actions = open_actions + in_progress_actions
    closure_denom = len(tickets_serialized) - rejected_actions
    closure_rate = round((closed_actions / closure_denom) * 100.0, 1) if closure_denom > 0 else 0.0

    site_performance = {
        "total_inspections": len(inspections_serialized),
        "total_detections": len(detections_serialized),
        "total_findings": len(findings_serialized),
        "confirmed_violations": confirmed_violations_count,
        "unverified_potential_violations": unverified_potential_count,
        "fail_checks": fail_count,
        "review_findings": review_count,
        "passed_findings": pass_count,
        "compliance_percentage": overall_compliance_pct,
        "compliance_percentage_display": overall_compliance_display,
        "open_corrective_actions": active_open_actions,
        "closed_corrective_actions": closed_actions,
        "overdue_corrective_actions": overdue_actions,
        "corrective_action_closure_rate_pct": closure_rate,
        "compliance_distribution": [
            {"label": "PASS", "value": pass_count},
            {"label": "FAIL", "value": fail_count},
            {"label": "REVIEW", "value": review_count},
        ],
        "severity_distribution": [
            {"label": sev, "value": sev_all_dict[sev]} for sev in SEVERITY_LEVELS
        ],
        "top_violation_categories": [{"category": k, "count": v} for k, v in rule_flag_counts.most_common(8)],
        "repeated_findings_by_zone": [{"zone": k, "count": v} for k, v in zone_repeat_counts.most_common(8)],
        "inspection_trends": [{"date": k, **vals} for k, vals in sorted(trend_by_day.items())],
    }

    organization_analytics = {
        "sites_covered": len(site_summaries),
        "overall_compliance_percentage": overall_compliance_pct,
        "overall_compliance_display": overall_compliance_display,
        "compliance_denominator_formula": "PASS / (PASS + FAIL) * 100 (excluding REVIEW; N/A if PASS+FAIL=0)",
        "inspection_status_distribution": {
            "completed": insp_status_totals.get("completed", 0),
            "pending": insp_status_totals.get("pending", 0),
            "in_progress": insp_status_totals.get("in_progress", 0),
            "failed": insp_status_totals.get("failed", 0),
            "cancelled": insp_status_totals.get("cancelled", 0),
        },
        "site_comparison": [
            {
                "site_id": s["site_id"],
                "site_name": s["site_name"],
                "inspections": s["total_inspections"],
                "detections": s["total_ai_detections"],
                "unique_findings": s["total_unique_findings"],
                "confirmed_violations": s["confirmed_violations"],
                "unverified_potential_violations": s["unverified_potential_violations"],
                "compliance_percentage": s["compliance_percentage"],
                "compliance_percentage_display": s["compliance_percentage_display"],
                "open_actions": s["open_corrective_actions"],
            }
            for s in sorted(
                site_summaries,
                key=lambda x: (
                    x["compliance_percentage"] if x["compliance_percentage"] is not None else 101.0,
                    -x["confirmed_violations"],
                ),
            )
        ],
        "severity_distribution": site_performance["severity_distribution"],
        "severity_confirmed_violations": [{"label": sev, "value": sev_conf_dict[sev]} for sev in SEVERITY_LEVELS],
        "severity_unverified_violations": [{"label": sev, "value": sev_unver_dict[sev]} for sev in SEVERITY_LEVELS],
        "violation_category_distribution": [{"category": k, "count": v} for k, v in cat_counts.most_common(10)],
        "most_violated_rules": [{"rule_name": k, "count": v} for k, v in rule_viol_counts.most_common(10)],
        "recurring_violations": [{"rule_name": k, "count": v} for k, v in rule_flag_counts.items() if v > 1],
        "corrective_action_completion_rate_pct": closure_rate,
        "inspection_trends": site_performance["inspection_trends"],
    }

    detection_analytics = {
        "total_detections": len(detections_serialized),
        "verified_detections": verified_det_count,
        "unverified_detections": unverified_det_count,
        "accepted_detections": accepted_det_count,
        "rejected_detections": rejected_det_count,
        "high_confidence_count": det_conf_levels.get("High", 0),
        "medium_confidence_count": det_conf_levels.get("Medium", 0),
        "low_confidence_count": det_conf_levels.get("Low", 0),
        "confidence_thresholds": {
            "high": confidence_high_threshold,
            "medium": confidence_medium_threshold,
            "rule": f"High >= {confidence_high_threshold:.2f}, Medium >= {confidence_medium_threshold:.2f} and < {confidence_high_threshold:.2f}, Low < {confidence_medium_threshold:.2f}",
        },
        "by_class": [{"class_name": k, "count": v} for k, v in det_class_counts.most_common(15)],
        "by_site": [{"site_name": k, "count": v} for k, v in det_site_counts.most_common(15)],
        "by_confidence_level": [{"level": lvl, "count": det_conf_levels.get(lvl, 0)} for lvl in ("High", "Medium", "Low")],
        "by_confidence_band": [{"band": k, "count": det_conf_bands[k]} for k in ("<0.50", "0.50-0.74", "0.75-0.89", ">=0.90")],
        "by_model_version": [{"model_version": k, "count": v} for k, v in det_model_counts.most_common()],
        "by_verification_status": [{"status": k, "count": v} for k, v in det_verif_counts.most_common()],
        "note": "AI detections are CV observations only and are never treated as violations until rule-evaluated and human-verified.",
    }

    compliance_findings_summary = {
        "total_evaluated_checks": len(findings_serialized),
        "total_unique_findings": len(findings_serialized),
        "pass_checks": pass_count,
        "fail_checks": fail_count,
        "review_checks": review_count,
        "confirmed_violations": confirmed_violations_count,
        "unverified_potential_violations": unverified_potential_count,
        "rejected_findings": rejected_fail_count,
        "review_findings": review_count,
        "passed_findings": pass_count,
        "severity_counts": sev_all_dict,
        "severity_all_findings": sev_all_dict,
        "severity_confirmed_violations": sev_conf_dict,
        "severity_unverified_violations": sev_unver_dict,
        "critical_high_violations": critical_high_confirmed,
        "critical_high_unverified_violations": critical_high_unverified,
        "most_violated_rules": organization_analytics["most_violated_rules"],
        "repeated_violations_across_inspections": organization_analytics["recurring_violations"],
        "note": "FAIL findings require human confirmation (Review or approved Ticket) to be counted as Confirmed Violations.",
    }

    corrective_actions_summary = {
        "total": len(tickets_serialized),
        "open": open_actions,
        "in_progress": in_progress_actions,
        "completed": closed_actions,
        "rejected": rejected_actions,
        "active_open_total": active_open_actions,
        "overdue": overdue_actions,
        "unassigned": unassigned_actions,
        "linked_to_critical_high": crit_high_linked_actions,
        "completion_rate_pct": closure_rate,
        "unresolved_critical_high_count": len(unresolved_critical_high_violations),
        "unresolved_critical_high": unresolved_critical_high_violations[:50],
    }

    # Explicit Business-Logic & Data-Quality Warnings
    warnings: List[str] = []
    if len(inspections_serialized) == 0:
        warnings.append("No persisted inspections match the selected scope and filters.")
    if len(detections_serialized) == 0:
        warnings.append("No AI CV detections recorded in the selected scope.")
    elif len(findings_serialized) == 0:
        warnings.append(
            f"{len(detections_serialized)} AI detection(s) exist without confirmed compliance findings — detections alone are not treated as violations."
        )
    if unverified_potential_count > 0:
        warnings.append(
            f"{unverified_potential_count} FAIL finding(s) have not yet been human-verified and are classified as Unverified Potential Violations."
        )
    if review_count > 0:
        warnings.append(f"{review_count} compliance check(s) have REVIEW status and require human verification.")
    if media_pending_count > 0 or job_status_totals.get("queued", 0) + job_status_totals.get("processing", 0) > 0:
        warnings.append(
            f"Pending processing: {media_pending_count} media item(s) and {job_status_totals.get('queued', 0) + job_status_totals.get('processing', 0)} background job(s) in progress."
        )
    if media_failed_count > 0 or job_status_totals.get("failed", 0) > 0:
        warnings.append(
            f"Processing failures: {media_failed_count} failed media item(s), {job_status_totals.get('failed', 0)} failed background job(s) (inspection statuses unaffected)."
        )
    if media_unavailable_count > 0:
        warnings.append(f"Evidence image unavailable for {media_unavailable_count} media record(s) in storage.")
    if missing_policy_ref_count > 0:
        warnings.append(f"{missing_policy_ref_count} finding(s) are missing a governing policy clause reference.")
    if overdue_actions > 0:
        warnings.append(f"{overdue_actions} corrective action ticket(s) are overdue as of the reporting cutoff.")
    if unresolved_critical_high_violations:
        warnings.append(
            f"{len(unresolved_critical_high_violations)} Critical/High confirmed violation(s) remain unresolved (including missing corrective actions)."
        )

    any_insp_approved = any(i["human_approved"] for i in inspections_serialized)
    approval_status = (
        "Human Approved"
        if (inspections_serialized and all(i["human_approved"] for i in inspections_serialized))
        else ("Partially Human Approved" if any_insp_approved else "Pending Human Approval (AI Generated)")
    )

    rep_id = str(report_uuid or uuid.uuid4())
    rep_prefix = {
        "comprehensive": "COMP",
        "inspection": "INSP",
        "detection_evidence": "DET",
        "compliance_findings": "FIND",
        "storage_manifest": "MANI",
    }.get(report_kind, "REP")
    report_code = report_code_override or f"{rep_prefix}-{rep_id[:8].upper()}"

    company_name = (
        companies_by_id[effective_company_id].name
        if effective_company_id and effective_company_id in companies_by_id
        else (
            next(iter(companies_by_id.values())).name
            if len(companies_by_id) == 1
            else ("Platform Multi-Company" if role_low == "super_admin" else "Organization")
        )
    )
    included_site_names = [s["site_name"] for s in site_summaries]
    if len(included_site_names) == 1:
        site_name = included_site_names[0]
    elif len(included_site_names) > 1:
        site_name = f"{len(included_site_names)} Selected/Authorized Sites"
    elif requested_site_ids and requested_site_ids[0] in site_map:
        site_name = site_map[requested_site_ids[0]].name
    else:
        site_name = "All Accessible Sites"

    date_range_label = reporting_period_label or (
        f"{eff_from_str or 'Beginning'} to {eff_to_str or 'Present'}"
        if (eff_from_str or eff_to_str)
        else "All available dates"
    )
    generated_at = snapshot_cutoff_utc.isoformat()
    generator_name = _user_display_name(current_user)

    ai_conclusion = (
        f"Across {len(site_summaries)} site(s) and {len(inspections_serialized)} inspection(s), "
        f"compliance stands at {overall_compliance_display} ({pass_count} PASS, {fail_count} FAIL, {review_count} REVIEW across {len(findings_serialized)} unique findings). "
        f"Confirmed violations total {confirmed_violations_count} (with {unverified_potential_count} unverified potential violation(s)). "
        f"AI vision recorded {len(detections_serialized)} detection(s) ({verified_det_count} human-verified) and "
        f"{len(tickets_serialized)} corrective action(s) ({open_actions} open, {in_progress_actions} in progress, {closed_actions} completed, {overdue_actions} overdue)."
    )
    if summary_override:
        ai_conclusion = summary_override

    findings_detail_compat = [
        {
            "finding_id": item["finding_id"],
            "media_id": item["media_id"],
            "media_path": (media_by_id[uuid.UUID(item["media_id"])].path if item["media_id"] and uuid.UUID(item["media_id"]) in media_by_id else None),
            "annotated_path": item["annotated_media_ref"],
            "status": item["compliance_status"].lower(),
            "severity": item["severity"].lower(),
            "title": item["title"],
            "rule_name": item["rule_name"],
            "policy_ref": item["policy_ref"],
            "evidence_ids": item["evidence_ids"],
            "verification_state": item["verification_state"],
            "reasoning": item["description"],
            "description": item["description"],
        }
        for item in findings_serialized
    ]

    def _slice_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if detail_limit is None:
            return rows
        return rows[detail_offset : detail_offset + detail_limit]

    payload: Dict[str, Any] = {
        "report_id": rep_id,
        "report_code": report_code,
        "report_kind": report_kind,
        "report_title": REPORT_KIND_TITLES.get(report_kind, "SiteSense Report"),
        "format": export_format,
        "scope": scope,
        "include_appendix": include_appendix,
        "generated_at": generated_at,
        "reporting_cutoff": effective_cutoff_utc.isoformat(),
        "generated_by": {"user_id": str(current_user.id), "name": generator_name, "role": current_user.role},
        "company": {"company_id": str(effective_company_id) if effective_company_id else None, "name": company_name},
        "site": {
            "site_id": str(requested_site_ids[0]) if len(requested_site_ids) == 1 else None,
            "site_ids": [str(s) for s in requested_site_ids],
            "name": site_name,
            "sites_covered": len(site_summaries),
            "site_names": included_site_names,
        },
        "reporting_period": date_range_label,
        "report_status": approval_status,
        "filters_applied": {
            "company_id": str(effective_company_id) if effective_company_id else None,
            "site_ids": [str(s) for s in requested_site_ids],
            "inspection_ids": [str(i) for i in requested_insp_ids],
            "zone": zone or None,
            "from_date": eff_from_str or None,
            "to_date": eff_to_str or None,
            "severity": severity or None,
            "category": category or None,
            "compliance_status": compliance_status or None,
            "ticket_status": ticket_status or None,
            "user_id": str(user_id) if user_id else None,
        },
        "executive_summary": {
            "sites_covered": len(site_summaries),
            "total_inspections": len(inspections_serialized),
            "completed_inspections": insp_status_totals.get("completed", 0),
            "pending_inspections": insp_status_totals.get("pending", 0),
            "in_progress_inspections": insp_status_totals.get("in_progress", 0),
            "failed_inspections": insp_status_totals.get("failed", 0),
            "cancelled_inspections": insp_status_totals.get("cancelled", 0),
            "total_media_files": len(media_serialized),
            "uploaded_images": images_count,
            "uploaded_videos": videos_count,
            "uploaded_documents": documents_count,
            "total_ai_detections": len(detections_serialized),
            "total_unique_findings": len(findings_serialized),
            "total_findings": len(findings_serialized),
            "fail_checks": fail_count,
            "confirmed_violations": confirmed_violations_count,
            "unverified_potential_violations": unverified_potential_count,
            "rejected_fail_findings": rejected_fail_count,
            "critical_violations": crit_confirmed_count,
            "high_violations": high_confirmed_count,
            "critical_high_violations": critical_high_confirmed,
            "critical_high_unverified_violations": critical_high_unverified,
            "review_findings": review_count,
            "passed_findings": pass_count,
            "overall_compliance_pct": overall_compliance_pct,
            "overall_compliance_display": overall_compliance_display,
            "open_corrective_actions": open_actions,
            "in_progress_corrective_actions": in_progress_actions,
            "closed_corrective_actions": closed_actions,
            "rejected_corrective_actions": rejected_actions,
            "overdue_corrective_actions": overdue_actions,
            "unassigned_corrective_actions": unassigned_actions,
            "unresolved_critical_high_count": len(unresolved_critical_high_violations),
            "pending_processing": media_pending_count,
            "failed_processing": media_failed_count,
            "unavailable_media_count": media_unavailable_count,
            "failed_jobs_count": job_status_totals.get("failed", 0),
            "pending_jobs_count": job_status_totals.get("queued", 0) + job_status_totals.get("processing", 0),
            "ai_summary": ai_conclusion,
            "human_approval_status": approval_status,
        },
        "warnings": warnings,
        "organization_analytics": organization_analytics,
        "site_summaries": site_summaries,
        "inspections_by_site": inspections_by_site,
        "detection_analytics": detection_analytics,
        "compliance_findings_summary": compliance_findings_summary,
        "corrective_actions_summary": corrective_actions_summary,
        "site_performance": site_performance,
        "media_summary": {
            "total_media": len(media_serialized),
            "successfully_processed": media_success_count,
            "pending_processing": media_pending_count,
            "failed_processing": media_failed_count,
            "missing_or_unavailable": media_unavailable_count,
            "images": images_count,
            "videos": videos_count,
            "documents": documents_count,
        },
        "jobs_summary": {
            "total_jobs": len(jobs_rows),
            "queued_jobs": job_status_totals.get("queued", 0),
            "processing_jobs": job_status_totals.get("processing", 0),
            "completed_jobs": job_status_totals.get("completed", 0),
            "failed_jobs": job_status_totals.get("failed", 0),
            "failures": job_failures_list,
        },
        "pagination": {
            "detail_limit": detail_limit,
            "detail_offset": detail_offset,
            "total_inspections": len(inspections_serialized),
            "total_detections": len(detections_serialized),
            "total_findings": len(findings_serialized),
            "total_media": len(media_serialized),
        },
        "inspections": _slice_rows(inspections_serialized),
        "policies": policies_serialized,
        "rules": rules_serialized,
        "detections": _slice_rows(detections_serialized),
        "evidence_images": _slice_rows(evidence_images),
        "findings": _slice_rows(findings_serialized),
        "confirmed_violations": _slice_rows(confirmed_violations_list),
        "unverified_potential_violations": _slice_rows(unverified_violations_list),
        "findings_detail": _slice_rows(findings_detail_compat),
        "corrective_actions": _slice_rows(tickets_serialized),
        "reviews": reviews_serialized,
        "storage_manifest": _slice_rows(media_serialized),
        "conclusion": {
            "ai_observations": ai_conclusion,
            "major_risks": [
                f"{f['title']} ({f['site_name']})" for f in confirmed_violations_list if f["severity"] in ("Critical", "High")
            ][:10],
            "unresolved_findings_count": confirmed_violations_count + unverified_potential_count + review_count,
            "recommended_follow_up": list(
                dict.fromkeys(
                    [f["recommendation"] for f in confirmed_violations_list + unverified_violations_list if f["recommendation"]][:6]
                    + (
                        [f"Verify {unverified_potential_count} unverified potential violation(s) and {review_count} REVIEW item(s)."]
                        if (unverified_potential_count or review_count)
                        else []
                    )
                    + (
                        [f"Close {active_open_actions} open/in-progress corrective action(s) ({overdue_actions} overdue)."]
                        if active_open_actions
                        else []
                    )
                )
            )
            or ["No open violations or pending compliance items."],
            "human_approved": any_insp_approved and all(i["human_approved"] for i in inspections_serialized) if inspections_serialized else False,
            "approval_label": approval_status,
            "finding_verification_summary": f"{confirmed_violations_count} confirmed violation(s), {unverified_potential_count} unverified potential violation(s), {rejected_fail_count} rejected.",
        },
        "_all_findings": findings_serialized,
        "_all_tickets": tickets_serialized,
    }

    reconciled_ok, mismatches = reconcile_report_payload(payload)
    payload.pop("_all_findings", None)
    payload.pop("_all_tickets", None)
    payload["reconciliation"] = {
        "passed": reconciled_ok,
        "checks_run": 7,
        "mismatches": mismatches,
    }
    if not reconciled_ok:
        for mm in mismatches:
            logger.error("Report data reconciliation failed (%s): %s", rep_id, mm)
            warnings.append(f"Data reconciliation mismatch: {mm}")

    return payload


def _style_worksheet(ws, headers: List[str], rows: List[List[Any]]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    header_fill = PatternFill(start_color="0F294A", end_color="0F294A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
    for r_idx, row in enumerate(rows, start=2):
        ws.append([("" if v is None else str(v) if isinstance(v, (dict, list)) else v) for v in row])
        if r_idx % 2 == 1:
            for col_idx in range(1, len(headers) + 1):
                ws.cell(row=r_idx, column=col_idx).fill = alt_fill
    ws.freeze_panes = "A2"
    last_col = get_column_letter(max(1, len(headers)))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, len(rows) + 1)}"
    for col_idx, header in enumerate(headers, start=1):
        max_len = max([len(str(header))] + [min(45, len(str("" if r[col_idx - 1] is None else r[col_idx - 1]))) for r in rows[:60]])
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 14), 46)


def export_payload_to_xlsx(payload: Dict[str, Any], output_path: Path) -> str:
    """Export hierarchical consolidated report payload into multi-worksheet Excel workbook."""
    from openpyxl import Workbook

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Executive Summary"

    es = payload["executive_summary"]
    summary_rows = [
        ["Report ID", payload["report_id"]],
        ["Report Code", payload["report_code"]],
        ["Report Type", payload["report_title"]],
        ["Company", payload["company"]["name"]],
        ["Sites Covered", es["sites_covered"]],
        ["Site Scope", payload["site"]["name"]],
        ["Scope Mode", payload["scope"]],
        ["Reporting Period", payload["reporting_period"]],
        ["Generated At (UTC)", payload["generated_at"]],
        ["Generated By", f"{payload['generated_by']['name']} ({payload['generated_by']['role']})"],
        ["Human Approval Status", payload["report_status"]],
        ["Total Inspections", f"{es['total_inspections']} (Completed: {es['completed_inspections']}, Pending: {es['pending_inspections']}, In Progress: {es['in_progress_inspections']}, Failed: {es['failed_inspections']}, Cancelled: {es['cancelled_inspections']})"],
        ["Overall Compliance %", es["overall_compliance_display"]],
        ["Total Media Files", es["total_media_files"]],
        ["Total AI Detections", es["total_ai_detections"]],
        ["Total Unique Findings", es["total_unique_findings"]],
        ["Confirmed Violations (Verified FAIL)", es["confirmed_violations"]],
        ["Unverified Potential Violations (FAIL)", es["unverified_potential_violations"]],
        ["Critical / High Confirmed Violations", es["critical_high_violations"]],
        ["Needs Human Review (REVIEW)", es["review_findings"]],
        ["Passed Checks (PASS)", es["passed_findings"]],
        ["Corrective Actions", f"Open: {es['open_corrective_actions']} | In Progress: {es['in_progress_corrective_actions']} | Completed: {es['closed_corrective_actions']} | Overdue: {es['overdue_corrective_actions']}"],
        ["Pending / Failed Jobs", f"{es['pending_jobs_count']} / {es['failed_jobs_count']}"],
        ["Reconciliation Passed", "Yes" if payload.get("reconciliation", {}).get("passed", True) else "No"],
        ["AI Executive Summary", es["ai_summary"]],
        ["Warnings", " | ".join(payload.get("warnings") or ["None"])],
    ]
    _style_worksheet(ws_summary, ["Metric / Field", "Value"], summary_rows)

    kind = payload.get("report_kind", "comprehensive")

    if payload.get("site_summaries") and kind in ("comprehensive", "compliance_findings", "inspection"):
        ws_sites = wb.create_sheet("Site-Wise Summary")
        _style_worksheet(
            ws_sites,
            ["Site ID", "Site Name", "Location", "Total Inspections", "Completed", "Pending", "In Progress", "Failed", "Media", "AI Detections", "Unique Findings", "Confirmed Violations", "Unverified Violations", "Compliance %", "Open/In-Progress Actions", "Resolved Actions", "Overdue Actions"],
            [
                [
                    s["site_id"],
                    s["site_name"],
                    s["location"],
                    s["total_inspections"],
                    s["completed_inspections"],
                    s["pending_inspections"],
                    s["in_progress_inspections"],
                    s["failed_inspections"],
                    s["total_evidence_files"],
                    s["total_ai_detections"],
                    s["total_unique_findings"],
                    s["confirmed_violations"],
                    s["unverified_potential_violations"],
                    s["compliance_percentage_display"],
                    s["open_corrective_actions"],
                    s["resolved_corrective_actions"],
                    s["overdue_corrective_actions"],
                ]
                for s in payload["site_summaries"]
            ],
        )

    if kind in ("comprehensive", "inspection"):
        ws_insp = wb.create_sheet("Inspections (By Site)")
        _style_worksheet(
            ws_insp,
            ["Site Name", "Inspection ID", "Title", "Zones", "Assigned Employee", "Inspector", "Status", "Pipeline Jobs Status", "PASS", "FAIL", "REVIEW", "Confirmed Violations", "Evidence", "Detections", "Findings", "Approval Status", "Created At"],
            [
                [
                    i["site_name"],
                    i["inspection_id"],
                    i["title"],
                    ", ".join(i["zones"]),
                    i["assigned_employee"],
                    i["inspector_name"],
                    i["status"],
                    i["processing_status"],
                    i["checklist_summary"]["pass"],
                    i["checklist_summary"]["fail"],
                    i["checklist_summary"]["review"],
                    i["confirmed_violations_count"],
                    i["evidence_count"],
                    i["detection_count"],
                    i["finding_count"],
                    i["approval_status"],
                    i["inspection_date"],
                ]
                for i in payload["inspections"]
            ],
        )

    if kind in ("comprehensive", "detection_evidence", "inspection"):
        ws_da = wb.create_sheet("Detection Analytics")
        da = payload["detection_analytics"]
        da_rows = (
            [["Total Detections", da["total_detections"]], ["Verified", da["verified_detections"]], ["Unverified", da["unverified_detections"]], ["Accepted", da["accepted_detections"]], ["Rejected", da["rejected_detections"]]]
            + [[f"Confidence Level: {lv['level']}", lv["count"]] for lv in da.get("by_confidence_level", [])]
            + [[f"Class: {c['class_name']}", c["count"]] for c in da["by_class"]]
            + [[f"Model {m['model_version']}", m["count"]] for m in da["by_model_version"]]
        )
        _style_worksheet(ws_da, ["Detection Breakdown", "Count"], da_rows)

        if payload.get("include_appendix", False) or kind in ("comprehensive", "detection_evidence"):
            ws_det = wb.create_sheet("Detections")
            _style_worksheet(
                ws_det,
                ["Detection ID", "Site", "Inspection ID", "Media ID", "Class", "Confidence", "Confidence Level", "Bounding Box", "Zone", "Model Version", "Original Ref", "Annotated Ref", "Human Verification", "Detected At"],
                [
                    [
                        d["detection_id"],
                        d["site_name"],
                        d["inspection_id"],
                        d["media_id"],
                        d["class_name"],
                        d["confidence"],
                        d["confidence_level"],
                        d["bounding_box"] or "Unavailable",
                        d["zone"],
                        d["model_version"],
                        d["original_media_ref"],
                        d["annotated_media_ref"] or "Not generated",
                        d["human_verification_status"],
                        d["detected_at"],
                    ]
                    for d in payload["detections"]
                ],
            )

    if kind in ("comprehensive", "compliance_findings", "inspection"):
        ws_find = wb.create_sheet("Findings & Compliance")
        _style_worksheet(
            ws_find,
            ["Finding ID", "Site", "Inspection ID", "Rule Evaluated", "Policy Ref", "Compliance Status", "Verification State", "Severity", "Title", "Reasoning", "Linked Detection IDs", "Human Review Status", "Reviewed By", "Action Status"],
            [
                [
                    f["finding_id"],
                    f["site_name"],
                    f["inspection_id"],
                    f["rule_name"],
                    f["policy_ref"],
                    f["compliance_status"],
                    f["verification_state"],
                    f["severity"],
                    f["title"],
                    f["description"],
                    ", ".join(f["linked_detection_ids"]),
                    f["human_review_status"],
                    f["reviewed_by"] or "Pending",
                    f["corrective_action_status"],
                ]
                for f in payload["findings"]
            ],
        )

    if kind in ("comprehensive", "compliance_findings"):
        ws_pol = wb.create_sheet("Policies & Rules")
        _style_worksheet(
            ws_pol,
            ["Rule ID", "Rule Name", "Type", "Policy Ref", "Severity", "Active", "Description"],
            [
                [r["rule_id"], r["rule_name"], r["rule_type"], r["policy_ref"], r["severity"], "Yes" if r["is_active"] else "No", r["description"]]
                for r in payload["rules"]
            ],
        )

        ws_act = wb.create_sheet("Corrective Actions")
        _style_worksheet(
            ws_act,
            ["Ticket ID", "Finding ID", "Site", "Inspection ID", "Title", "Status", "Severity", "Overdue", "Assigned To", "Approved By", "Due Date", "Resolution Notes"],
            [
                [
                    t["ticket_id"],
                    t["finding_id"],
                    t["site_name"],
                    t["inspection_id"],
                    t["title"],
                    t["status"].upper(),
                    t["severity"],
                    "YES" if t["is_overdue"] else "No",
                    t["assigned_to"],
                    t["approved_by"],
                    t["due_date"] or "N/A",
                    t["resolution_notes"],
                ]
                for t in payload["corrective_actions"]
            ],
        )

    if kind in ("comprehensive", "storage_manifest", "detection_evidence", "inspection"):
        ws_media = wb.create_sheet("Media & Storage Manifest")
        _style_worksheet(
            ws_media,
            ["Media ID", "Site", "Inspection ID", "Filename", "Type", "Storage Key", "Annotated Key", "Processing Status", "File Available", "Availability Warning", "Detection IDs", "Finding IDs", "Uploaded At"],
            [
                [
                    m["media_id"],
                    m["site_name"],
                    m["inspection_id"],
                    m["filename"],
                    m["type"],
                    m["storage_key"],
                    m["annotated_storage_key"] or "N/A",
                    m["processing_status"],
                    "Yes" if m["file_available"] else "No",
                    m["availability_warning"] or "",
                    ", ".join(m["detection_ids"]),
                    ", ".join(m["finding_ids"]),
                    m["uploaded_at"],
                ]
                for m in payload["storage_manifest"]
            ],
        )

    if payload["reviews"]:
        ws_rev = wb.create_sheet("Human Audit Trail")
        _style_worksheet(
            ws_rev,
            ["Review ID", "Item Type", "Item ID", "Inspection ID", "Action", "Reviewer", "Notes", "Reviewed At"],
            [
                [r["review_id"], r["item_type"], r["item_id"], r["inspection_id"], r["action"], r["reviewer_name"], r["reviewer_notes"], r["reviewed_at"]]
                for r in payload["reviews"]
            ],
        )

    wb.save(str(output_path))
    return str(output_path)


def export_payload_to_pdf(payload: Dict[str, Any], output_path: Path) -> str:
    """Render structured multi-section SiteSense Compliance PDF matching the enterprise target design."""
    from agentic.tools.generate_report import _resolve_evidence_image_bytes

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    LEFT = 46.0
    RIGHT = 549.0
    USABLE_W = RIGHT - LEFT  # 503pt
    TOP_Y = 46.0
    BOTTOM_Y = 786.0

    # Target palette matching the approved SiteSense PDF template
    c_navy = (0.059, 0.161, 0.290)
    c_blue = (0.118, 0.369, 0.690)
    c_dark = (0.098, 0.125, 0.165)
    c_muted = (0.388, 0.443, 0.514)
    c_border = (0.820, 0.855, 0.898)
    c_zebra = (0.961, 0.976, 0.992)
    c_card = (0.922, 0.949, 0.984)
    c_total = (0.910, 0.937, 0.973)
    c_green = (0.086, 0.502, 0.239)
    c_red = (0.745, 0.118, 0.118)
    c_amber = (0.680, 0.390, 0.030)
    c_warn_bg = (0.996, 0.969, 0.902)
    c_warn_border = (0.890, 0.750, 0.420)
    c_ok_bg = (0.933, 0.976, 0.953)
    c_ok_border = (0.580, 0.820, 0.680)

    y = TOP_Y
    es = payload["executive_summary"]
    cf = payload["compliance_findings_summary"]
    da = payload["detection_analytics"]
    ca = payload["corrective_actions_summary"]
    media_sum = payload.get("media_summary", {})
    conc = payload["conclusion"]
    kind = payload.get("report_kind", "comprehensive")
    inc_app = bool(payload.get("include_appendix", True))

    def _new_page() -> None:
        nonlocal page, y
        page = doc.new_page(width=595, height=842)
        y = TOP_Y

    def _ensure_space(needed: float = 36.0) -> None:
        if y + needed > BOTTOM_Y:
            _new_page()

    def _wrap_text(txt: str, max_pt_w: float, fontsize: float = 8.0) -> List[str]:
        approx_chars = max(8, int(max_pt_w / (fontsize * 0.48)))
        lines: List[str] = []
        for para in (str(txt or "").splitlines() or [""]):
            wrapped = textwrap.wrap(para, width=approx_chars, break_long_words=True, break_on_hyphens=False)
            lines.extend(wrapped or [""])
        return lines or [""]

    def _draw_section_heading(title: str, subtitle: str = "", start_new_page: bool = False) -> None:
        nonlocal y
        if start_new_page and y > TOP_Y + 4:
            _new_page()
        else:
            _ensure_space(86.0)
            if y > TOP_Y + 4:
                y += 12.0
        page.insert_text(fitz.Point(LEFT, y + 12), title, fontsize=13.5, fontname="hebo", color=c_navy)
        y += 18.0
        if subtitle:
            for line in _wrap_text(subtitle, USABLE_W, 8.0):
                _ensure_space(13.0)
                page.insert_text(fitz.Point(LEFT, y + 6), line, fontsize=8.0, fontname="helv", color=c_muted)
                y += 11.0
            y += 4.0
        else:
            y += 2.0

    def _draw_sub_heading(title: str) -> None:
        nonlocal y
        _ensure_space(34.0)
        y += 6.0
        page.insert_text(fitz.Point(LEFT, y + 9), title, fontsize=9.8, fontname="hebo", color=c_blue)
        y += 14.0

    def _draw_paragraph(txt: str, fontsize: float = 8.3, color=c_dark, x: float = LEFT, max_w: Optional[float] = None) -> None:
        nonlocal y
        w = max_w or (RIGHT - x)
        for line in _wrap_text(txt, w, fontsize):
            _ensure_space(13.0)
            page.insert_text(fitz.Point(x, y + 8), line, fontsize=fontsize, fontname="helv", color=color)
            y += 11.5
        y += 3.0

    font_reg = fitz.Font("helv")
    font_bold = fitz.Font("hebo")

    def _draw_table(
        headers: List[str],
        col_widths: List[float],
        rows: List[List[Any]],
        *,
        font_size: float = 7.6,
        total_row_indices: Optional[set[int]] = None,
        cell_colors: Optional[Dict[Tuple[int, int], Tuple[float, float, float]]] = None,
    ) -> None:
        nonlocal y
        # Scale widths cleanly to USABLE_W
        scale = USABLE_W / sum(col_widths)
        widths = [w * scale for w in col_widths]
        pad_x = 6.0
        pad_y = 4.5
        line_h = font_size + 2.5

        header_lines = [_wrap_text(h, widths[idx] - 2 * pad_x, font_size) for idx, h in enumerate(headers)]
        header_h = max(len(ls) for ls in header_lines) * line_h + 2 * pad_y

        def _render_header(shape: fitz.Shape, tw_white: fitz.TextWriter) -> None:
            nonlocal y
            shape.draw_rect(fitz.Rect(LEFT, y, RIGHT, y + header_h))
            shape.finish(fill=c_navy, color=c_navy, width=0.5)
            cx = LEFT
            for idx, lines in enumerate(header_lines):
                cw = widths[idx]
                ty = y + pad_y + font_size
                for ln in lines:
                    if ln:
                        tw_white.append(fitz.Point(cx + pad_x, ty), ln, font=font_bold, fontsize=font_size)
                    ty += line_h
                cx += cw
            y += header_h

        if not rows:
            _ensure_space(header_h + 28.0)
            shp = page.new_shape()
            tw_w = fitz.TextWriter(page.rect)
            _render_header(shp, tw_w)
            rh = 22.0
            shp.draw_rect(fitz.Rect(LEFT, y, RIGHT, y + rh))
            shp.finish(fill=(1, 1, 1), color=c_border, width=0.5)
            shp.commit()
            tw_w.write_text(page, color=(1, 1, 1))
            page.insert_text(fitz.Point(LEFT + pad_x, y + 14), "No records available in selected scope.", fontsize=font_size, fontname="helv", color=c_muted)
            y += rh + 6.0
            return

        total_set = total_row_indices or set()
        cc_map = cell_colors or {}

        _ensure_space(header_h + 24.0)
        shp = page.new_shape()
        text_batches: Dict[Tuple[float, float, float], fitz.TextWriter] = {}

        def _get_tw(col_rgb: Tuple[float, float, float]) -> fitz.TextWriter:
            tw = text_batches.get(col_rgb)
            if tw is None:
                tw = fitz.TextWriter(page.rect)
                text_batches[col_rgb] = tw
            return tw

        def _flush_page_batch() -> None:
            shp.commit()
            for col_rgb, tw in text_batches.items():
                tw.write_text(page, color=col_rgb)
            text_batches.clear()

        col_edges = [LEFT]
        for cw in widths:
            col_edges.append(col_edges[-1] + cw)

        _render_header(shp, _get_tw((1.0, 1.0, 1.0)))
        body_top_on_page = y

        for r_idx, row in enumerate(rows):
            wrapped_cols = [
                _wrap_text("" if row[c_idx] is None else str(row[c_idx]), widths[c_idx] - 2 * pad_x, font_size)
                for c_idx in range(len(headers))
            ]
            row_h = max(len(ls) for ls in wrapped_cols) * line_h + 2 * pad_y
            if y + row_h > BOTTOM_Y:
                for ex in col_edges:
                    shp.draw_line(fitz.Point(ex, body_top_on_page), fitz.Point(ex, y))
                shp.finish(color=c_border, width=0.45)
                _flush_page_batch()
                _new_page()
                shp = page.new_shape()
                _render_header(shp, _get_tw((1.0, 1.0, 1.0)))
                body_top_on_page = y

            is_tot = r_idx in total_set
            bg = c_total if is_tot else (c_zebra if r_idx % 2 == 1 else (1.0, 1.0, 1.0))
            shp.draw_rect(fitz.Rect(LEFT, y, RIGHT, y + row_h))
            shp.finish(fill=bg, color=c_border, width=0.45)

            f_obj = font_bold if is_tot else font_reg
            cx = LEFT
            for c_idx, lines in enumerate(wrapped_cols):
                cw = widths[c_idx]
                txt_col = cc_map.get((r_idx, c_idx), c_navy if is_tot else c_dark)
                tw = _get_tw(txt_col)
                ty = y + pad_y + font_size
                for ln in lines:
                    if ln:
                        tw.append(fitz.Point(cx + pad_x, ty), ln, font=f_obj, fontsize=font_size)
                    ty += line_h
                cx += cw
            y += row_h

        for ex in col_edges:
            shp.draw_line(fitz.Point(ex, body_top_on_page), fitz.Point(ex, y))
        shp.finish(color=c_border, width=0.45)
        _flush_page_batch()
        y += 6.0

    # ==================================================================
    # PAGE 1: COVER PAGE & REPORT NAVIGATION (NO SAMPLE/FICTIONAL DATA)
    # ==================================================================
    page.insert_text(fitz.Point(LEFT, 68), "SITESENSE", fontsize=10.5, fontname="hebo", color=c_blue)
    title_lines = _wrap_text(payload["report_title"], USABLE_W, 22.0)
    ty = 96.0
    for tl in title_lines:
        page.insert_text(fitz.Point(LEFT, ty), tl, fontsize=22.0, fontname="hebo", color=c_navy)
        ty += 26.0
    scope_desc = f"{payload['scope'].replace('_', ' ').title()} operational safety overview across {es['sites_covered']} site(s) and {es['total_inspections']} inspection(s)"
    page.insert_text(fitz.Point(LEFT, ty), scope_desc, fontsize=8.8, fontname="helv", color=c_muted)
    ty += 16.0
    page.draw_line(fitz.Point(LEFT, ty), fitz.Point(RIGHT, ty), color=c_blue, width=1.4)
    y = ty + 20.0

    meta_grid_rows = [
        ["Company", payload["company"]["name"]],
        ["Reporting period", payload["reporting_period"]],
        ["Generated on", payload["generated_at"][:19].replace("T", " ") + " UTC"],
        ["Report scope", f"{payload['scope'].replace('_', ' ').title()} | {es['sites_covered']} site(s) | {es['total_inspections']} inspection(s) ({payload['site']['name']})"],
        ["Report reference", payload["report_code"]],
        ["Report status", payload["report_status"]],
    ]
    # Clean border-only metadata box table (no dark header)
    for r_i, (k_lbl, v_lbl) in enumerate(meta_grid_rows):
        wrapped_v = _wrap_text(v_lbl, USABLE_W - 140 - 12, 8.2)
        rh = max(22.0, len(wrapped_v) * 11.0 + 10.0)
        bg = (0.980, 0.988, 0.996) if r_i % 2 == 0 else (1, 1, 1)
        page.draw_rect(fitz.Rect(LEFT, y, LEFT + 138, y + rh), fill=bg, color=c_border, width=0.5)
        page.draw_rect(fitz.Rect(LEFT + 138, y, RIGHT, y + rh), fill=bg, color=c_border, width=0.5)
        page.insert_text(fitz.Point(LEFT + 8, y + 14), k_lbl, fontsize=8.2, fontname="helv", color=c_muted)
        vy = y + 14
        for vl in wrapped_v:
            page.insert_text(fitz.Point(LEFT + 146, vy), vl, fontsize=8.2, fontname="helv", color=c_dark)
            vy += 11.0
        y += rh
    y += 16.0

    # Live data verification notice (never a sample/fictional disclaimer)
    warnings_list = list(payload.get("warnings") or [])
    if warnings_list:
        box_title = "DATA-QUALITY & PROCESSING NOTICE"
        box_lines = [f"- {w}" for w in warnings_list[:4]]
        box_bg, box_bd, title_col = c_warn_bg, c_warn_border, c_amber
    else:
        box_title = "LIVE DATABASE AUDIT — RECONCILIATION VERIFIED"
        box_lines = [
            f"All figures in this deliverable are computed directly from persisted SiteSense records as of {payload['reporting_cutoff'][:19].replace('T', ' ')} UTC with full data reconciliation passed."
        ]
        box_bg, box_bd, title_col = c_ok_bg, c_ok_border, c_green

    wrapped_notice = [ln for bl in box_lines for ln in _wrap_text(bl, USABLE_W - 24, 8.0)]
    notice_h = 26.0 + len(wrapped_notice) * 11.0 + 8.0
    page.draw_rect(fitz.Rect(LEFT, y, RIGHT, y + notice_h), fill=box_bg, color=box_bd, width=0.8)
    page.insert_text(fitz.Point(LEFT + 12, y + 18), box_title, fontsize=8.8, fontname="hebo", color=title_col)
    ny = y + 32.0
    for nline in wrapped_notice:
        page.insert_text(fitz.Point(LEFT + 12, ny), nline, fontsize=8.0, fontname="helv", color=c_dark)
        ny += 11.0
    y += notice_h + 18.0

    _draw_sub_heading("Report navigation")
    nav_rows = [
        ["01", "Executive summary and company KPIs"],
        ["02", "Site-wise performance and reconciliation"],
        ["03", "Inspection-wise details nested under sites"],
        ["04", "Policy and rule compliance"],
        ["05", "AI detection analytics"],
        ["06", "Confirmed violations and unverified potential violations"],
        ["07", "Corrective action tracking"],
        ["08", "Visual evidence register and inspection images"],
        ["09", "Audit conclusion and sign-off"],
    ]
    if inc_app and kind != "storage_manifest":
        nav_rows.append(["Appendix", "Detection log, data-quality notes, failures, and metric definitions"])
    _draw_table(["Section", "Content"], [80.0, 423.0], nav_rows, font_size=7.8)

    # ==================================================================
    # 01. EXECUTIVE SUMMARY
    # ==================================================================
    _draw_section_heading(
        "01. Executive Summary",
        "One consolidated company-level view. Site and inspection details appear in later sections.",
        start_new_page=True,
    )

    kpis = [
        (es["overall_compliance_display"], "Overall compliance"),
        (str(es["total_inspections"]), "Inspections"),
        (str(es["sites_covered"]), "Sites"),
        (str(es["total_unique_findings"]), "Unique findings"),
        (str(es["confirmed_violations"]), "Confirmed violations"),
        (str(es["unverified_potential_violations"]), "Unverified potential"),
        (str(es["total_ai_detections"]), "AI detections"),
        (str(ca["total"]), "Corrective actions"),
    ]
    gap = 6.0
    card_w = (USABLE_W - 3 * gap) / 4.0
    card_h = 52.0
    for row_idx in range(2):
        _ensure_space(card_h + 8.0)
        for col_idx in range(4):
            val_txt, lbl_txt = kpis[row_idx * 4 + col_idx]
            cx = LEFT + col_idx * (card_w + gap)
            cy = y
            page.draw_rect(fitz.Rect(cx, cy, cx + card_w, cy + card_h), fill=c_card, color=c_border, width=0.5)
            val_w = fitz.get_text_length(val_txt, fontname="hebo", fontsize=15.0)
            lbl_w = fitz.get_text_length(lbl_txt, fontname="helv", fontsize=7.6)
            page.insert_text(fitz.Point(cx + max(4.0, (card_w - val_w) / 2.0), cy + 25), val_txt, fontsize=15.0, fontname="hebo", color=c_navy)
            page.insert_text(fitz.Point(cx + max(4.0, (card_w - lbl_w) / 2.0), cy + 40), lbl_txt, fontsize=7.6, fontname="helv", color=c_muted)
        y += card_h + gap
    y += 4.0

    _draw_sub_heading("Executive overview")
    _draw_paragraph(es["ai_summary"])

    _draw_sub_heading("Inspection and processing status")
    status_rows = [
        ["Completed", es["completed_inspections"], "Processed", media_sum.get("successfully_processed", 0)],
        ["In progress", es["in_progress_inspections"], "Pending", media_sum.get("pending_processing", 0)],
        ["Pending", es["pending_inspections"], "Failed / Unavailable", f"{media_sum.get('failed_processing', 0)} failed / {media_sum.get('missing_or_unavailable', 0)} unavail"],
        ["Failed / Cancelled", f"{es['failed_inspections']} / {es['cancelled_inspections']}", "Total media records", es["total_media_files"]],
    ]
    _draw_table(
        ["Inspection status", "Count", "Media processing status", "Count"],
        [150.0, 90.0, 163.0, 100.0],
        status_rows,
        font_size=7.6,
    )

    _draw_sub_heading("Management attention")
    attn_rows: List[List[str]] = []
    if ca["unresolved_critical_high_count"] > 0:
        attn_rows.append(["Critical / High", f"{ca['unresolved_critical_high_count']} confirmed Critical/High violation(s) remain unresolved.", "Assign corrective action owner and close with verified evidence."])
    if es["unverified_potential_violations"] > 0:
        attn_rows.append(["Verification", f"{es['unverified_potential_violations']} FAIL finding(s) await human verification.", "Confirm or reject potential violations in Review Queue before sign-off."])
    if es["review_findings"] > 0:
        attn_rows.append(["Review", f"{es['review_findings']} evaluated check(s) remain in REVIEW status.", "Complete human review to finalize pass/fail determinations."])
    if es["unavailable_media_count"] > 0 or es["failed_jobs_count"] > 0:
        attn_rows.append(["Data quality", f"{es['unavailable_media_count']} unavailable evidence file(s); {es['failed_jobs_count']} failed job(s).", "Verify object storage references or re-run background processing."])
    if ca.get("overdue", 0) > 0:
        attn_rows.append(["Overdue", f"{ca['overdue']} corrective action(s) overdue as of reporting cutoff.", "Escalate overdue tickets to assigned site owners."])
    if not attn_rows:
        attn_rows.append(["Status Clear", "No unresolved Critical/High violations, pending reviews, or processing failures.", "Continue scheduled site monitoring."])
    _draw_table(["Priority", "Observation", "Required follow-up"], [85.0, 215.0, 203.0], attn_rows, font_size=7.5)

    calc_text = (
        f"Calculation note: {es['passed_findings']} ÷ ({es['passed_findings']} + {es['fail_checks']}) × 100 = {es['overall_compliance_display']} (REVIEW checks excluded)."
        if (es["passed_findings"] + es["fail_checks"]) > 0
        else "Calculation note: N/A (0 evaluated PASS/FAIL checks; REVIEW and unevaluated checks excluded)."
    )
    _draw_paragraph(calc_text, fontsize=7.6, color=c_muted)

    # ==================================================================
    # 02. SITE-WISE PERFORMANCE
    # ==================================================================
    if kind in ("comprehensive", "compliance_findings", "inspection"):
        _draw_section_heading(
            "02. Site-Wise Performance",
            "Each site is summarized once. Company totals reconcile to the site-level values below.",
            start_new_page=False,
        )
        site_rows: List[List[Any]] = []
        for s in payload["site_summaries"]:
            site_rows.append([
                f"{s['site_name']} ({s['location']})",
                f"{s['completed_inspections']} / {s['in_progress_inspections']} / {s['pending_inspections']} / {s['failed_inspections']}",
                f"{s['passed_findings']} / {s['fail_checks']} / {s['review_findings']}",
                s["compliance_percentage_display"],
                s["total_ai_detections"],
                s["total_unique_findings"],
                s["confirmed_violations"],
            ])
        tot_idx = len(site_rows)
        site_rows.append([
            "COMPANY TOTAL",
            f"{es['completed_inspections']} / {es['in_progress_inspections']} / {es['pending_inspections']} / {es['failed_inspections']}",
            f"{es['passed_findings']} / {es['fail_checks']} / {es['review_findings']}",
            es["overall_compliance_display"],
            es["total_ai_detections"],
            es["total_unique_findings"],
            es["confirmed_violations"],
        ])
        _draw_table(
            ["Site", "Inspections (C/IP/P/F)", "Checks (P/F/R)", "Compliance", "Detections", "Findings", "Confirmed violations"],
            [140.0, 78.0, 68.0, 55.0, 52.0, 48.0, 62.0],
            site_rows,
            font_size=7.3,
            total_row_indices={tot_idx},
        )

        _draw_sub_heading("Site-level notes")
        site_note_rows = [
            [
                s["site_name"],
                (
                    f"{s['total_inspections']} inspection(s) ({s['completed_inspections']} completed, {s['in_progress_inspections']} in progress, {s['pending_inspections']} pending, {s['failed_inspections']} failed). "
                    f"{s['confirmed_violations']} confirmed violation(s), {s['unverified_potential_violations']} unverified FAIL, {s['open_corrective_actions']} open/in-progress action(s)."
                ),
            ]
            for s in payload["site_summaries"]
        ]
        _draw_table(["Site", "Summary"], [135.0, 368.0], site_note_rows, font_size=7.5)

        if payload["site_summaries"]:
            insp_eq = " + ".join(str(s["total_inspections"]) for s in payload["site_summaries"]) + f" = {es['total_inspections']}"
            det_eq = " + ".join(str(s["total_ai_detections"]) for s in payload["site_summaries"]) + f" = {es['total_ai_detections']}"
            _draw_paragraph(
                f"Reconciliation: inspections {insp_eq}. Detections {det_eq}. Status: {'PASSED' if payload.get('reconciliation', {}).get('passed') else 'MISMATCH FLAGGED'}.",
                fontsize=7.5,
                color=c_muted,
            )

    # ==================================================================
    # 03. INSPECTION-WISE DETAILS (NESTED UNDER SITES)
    # ==================================================================
    if kind in ("comprehensive", "inspection"):
        _draw_section_heading(
            "03. Inspection-Wise Details",
            "Inspections are grouped under their site. Inspection status is independent of media-processing status.",
            start_new_page=False,
        )
        insp_rows: List[List[Any]] = []
        insp_limit = 20 if len(payload["inspections"]) > 20 else len(payload["inspections"])
        for grp in payload.get("inspections_by_site", []):
            for insp in grp["inspections"]:
                if len(insp_rows) >= insp_limit:
                    break
                cs = insp["checklist_summary"]
                insp_rows.append([
                    grp["site_name"],
                    f"{insp['inspection_id'][:8]} — {insp['title'][:36]}",
                    f"{(insp['inspection_date'] or '')[:10]}\n{', '.join(insp['zones'])[:20]}",
                    str(insp["status"]).replace("_", " ").title(),
                    f"{cs['pass']} / {cs['fail']} / {cs['review']}",
                    insp["evidence_count"],
                    insp["detection_count"],
                ])
            if len(insp_rows) >= insp_limit:
                break
        _draw_table(
            ["Site", "Inspection", "Date / Zone", "Status", "Checks P/F/R", "Evidence", "Detections"],
            [82.0, 128.0, 74.0, 62.0, 62.0, 47.0, 48.0],
            insp_rows,
            font_size=7.2,
        )
        if len(payload["inspections"]) > insp_limit:
            _draw_paragraph(
                f"{len(payload['inspections']) - insp_limit} additional inspection(s) continued in Appendix D (Complete Inspection Registry).",
                fontsize=7.6,
                color=c_blue,
            )

        if payload["inspections"] and len(payload["inspections"]) <= 5:
            lead = payload["inspections"][0]
            _draw_sub_heading(f"Lead inspection — {lead['inspection_id'][:8]}")
            cs0 = lead["checklist_summary"]
            detail_rows = [
                ["Title & zone", f"{lead['title'][:95]} ({lead['site_name']} — {', '.join(lead['zones'])})"],
                ["Inspector / assignee", f"{lead['inspector_name']} / {lead['assigned_employee']} | {lead['approval_status']}"],
                ["Outcome & assets", f"{lead['status']} ({lead['processing_status']}) | {cs0['pass']} PASS, {cs0['fail']} FAIL, {cs0['review']} REVIEW ({lead['pass_rate_display']}) | {lead['evidence_count']} evidence, {lead['detection_count']} det"],
            ]
            _draw_table(["Field", "Summary"], [110.0, 393.0], detail_rows, font_size=7.3)

    # ==================================================================
    # 04. POLICY AND RULE COMPLIANCE
    # ==================================================================
    if kind in ("comprehensive", "compliance_findings", "inspection"):
        _draw_section_heading(
            "04. Policy and Rule Compliance",
            "Checks grouped by governing rule and site. A FAIL result awaits human verification before becoming a confirmed violation.",
            start_new_page=False,
        )
        grouped_rules: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
        for f in payload["findings"]:
            rk = (f["site_name"], f["policy_ref"], f["rule_name"], f["severity"])
            grp_r = grouped_rules.setdefault(
                rk,
                {"pass": 0, "fail": 0, "review": 0, "confirmed": 0, "unverified": 0},
            )
            st_u = f["compliance_status"]
            if st_u == "PASS":
                grp_r["pass"] += 1
            elif st_u == "FAIL":
                grp_r["fail"] += 1
                if f.get("confirmed_violation"):
                    grp_r["confirmed"] += 1
                else:
                    grp_r["unverified"] += 1
            else:
                grp_r["review"] += 1

        rule_items = list(grouped_rules.items())
        r_limit = 16 if len(rule_items) > 16 else len(rule_items)
        rule_rows: List[List[Any]] = []
        rule_colors: Dict[Tuple[int, int], Tuple[float, float, float]] = {}
        for idx, ((s_name, p_ref, r_name, sev), counts) in enumerate(rule_items[:r_limit]):
            denom_r = counts["pass"] + counts["fail"]
            rate_r = f"{(counts['pass'] / denom_r) * 100:.0f}%" if denom_r > 0 else "N/A"
            if counts["confirmed"] > 0:
                out_lbl = f"{counts['confirmed']} Confirmed"
                rule_colors[(idx, 4)] = c_red
            elif counts["unverified"] > 0 or counts["review"] > 0:
                out_lbl = f"{counts['unverified'] + counts['review']} Pending Review"
                rule_colors[(idx, 4)] = c_amber
            else:
                out_lbl = "Compliant"
                rule_colors[(idx, 4)] = c_green
            rule_rows.append([
                s_name,
                f"{p_ref} — {r_name}",
                f"{counts['pass']} / {counts['fail']} / {counts['review']} ({rate_r})",
                sev,
                out_lbl,
            ])
        if rule_rows:
            _draw_table(
                ["Site", "Rule / policy reference", "P / F / R (Rate)", "Severity", "Outcome"],
                [95.0, 213.0, 78.0, 48.0, 69.0],
                rule_rows,
                font_size=7.2,
                cell_colors=rule_colors,
            )
            if len(rule_items) > r_limit:
                _draw_paragraph(f"{len(rule_items) - r_limit} additional rule group(s) available in XLSX / Appendix.", fontsize=7.4, color=c_blue)
        else:
            _draw_paragraph("No policy rule checks evaluated in the selected scope.", fontsize=7.6, color=c_muted)

        _draw_paragraph(
            f"Compliance formula: PASS ÷ (PASS + FAIL) × 100 = {es['overall_compliance_display']} "
            f"({es['passed_findings']} PASS / {es['fail_checks']} FAIL; {es['review_findings']} REVIEW excluded).",
            fontsize=7.5,
            color=c_muted,
        )

    # ==================================================================
    # 05. AI DETECTION ANALYTICS
    # ==================================================================
    if kind in ("comprehensive", "detection_evidence"):
        _draw_section_heading(
            "05. AI Detection Analytics",
            "AI detections describe model-identified objects or conditions; they are evidence signals, not confirmed compliance outcomes.",
            start_new_page=False,
        )
        tot_d = max(1, da["total_detections"])
        cls_rows: List[List[Any]] = [
            [c["class_name"].replace("_", " ").title(), c["count"], f"{(c['count'] / tot_d) * 100:.1f}%"]
            for c in da["by_class"][:10]
        ]
        cls_rows.append(["TOTAL", da["total_detections"], "100%" if da["total_detections"] > 0 else "0%"])
        _draw_table(["Object class", "Count", "Share"], [240.0, 130.0, 133.0], cls_rows, font_size=7.4, total_row_indices={len(cls_rows) - 1})

        ct = da["confidence_thresholds"]
        ver_map = {st["status"].replace("_", " ").title(): st["count"] for st in da["by_verification_status"]}
        model_desc = ", ".join(f"{m['model_version']} ({m['count']})" for m in da["by_model_version"]) or "None in scope"
        band_ver_rows = [
            [
                f"{da['high_confidence_count']} High (>= {ct['high']:.2f}) | {da['medium_confidence_count']} Med | {da['low_confidence_count']} Low (< {ct['medium']:.2f})",
                ", ".join(f"{k}: {v}" for k, v in ver_map.items()) or f"Unverified: {da['total_detections']}",
                model_desc,
            ]
        ]
        _draw_table(["Confidence distribution", "Human verification state", "Models in DB"], [185.0, 165.0, 153.0], band_ver_rows, font_size=7.3)

    # ==================================================================
    # 06. FINDINGS AND VIOLATIONS
    # ==================================================================
    if kind in ("comprehensive", "compliance_findings", "inspection"):
        _draw_section_heading(
            "06. Findings and Violations",
            "Repeated findings with identical rule, severity, verification, and action status are grouped concisely.",
            start_new_page=False,
        )
        grouped_conf: Dict[Tuple[str, str, str, str, str], List[str]] = {}
        for v in payload.get("confirmed_violations", []):
            gk = (
                v["site_name"],
                f"{v['title']} ({v['policy_ref']})",
                v["severity"],
                v["human_review_status"],
                v["corrective_action_status"],
            )
            grouped_conf.setdefault(gk, []).append(v["finding_id"][:8])

        conf_rows: List[List[Any]] = []
        for (s_name, issue_txt, sev, ver_st, act_st), ids in list(grouped_conf.items())[:14]:
            id_lbl = ids[0] if len(ids) == 1 else f"{ids[0]} (×{len(ids)})"
            conf_rows.append([id_lbl, s_name, issue_txt, sev, ver_st, act_st])
        if conf_rows:
            _draw_table(["Finding(s)", "Site", "Confirmed violation", "Severity", "Verification", "Action status"], [64.0, 84.0, 175.0, 50.0, 62.0, 68.0], conf_rows, font_size=7.2)
            if len(grouped_conf) > 14:
                _draw_paragraph(f"{len(grouped_conf) - 14} additional violation group(s) available in XLSX / Appendix.", fontsize=7.4, color=c_blue)
        else:
            _draw_paragraph("Confirmed violations: 0 in selected scope.", fontsize=7.6, color=c_muted)

        unver_list = payload.get("unverified_potential_violations", [])
        if unver_list:
            grouped_unver: Dict[Tuple[str, str, str], List[str]] = {}
            for uv in unver_list:
                uk = (uv["site_name"], f"{uv['title']} ({uv['policy_ref']})", uv["severity"])
                grouped_unver.setdefault(uk, []).append(uv["finding_id"][:8])
            _draw_sub_heading(f"Unverified potential violations ({len(unver_list)})")
            unver_rows = [
                [
                    ids[0] if len(ids) == 1 else f"{ids[0]} (×{len(ids)})",
                    s_name,
                    issue_txt,
                    sev,
                    "Awaiting human verification",
                ]
                for (s_name, issue_txt, sev), ids in list(grouped_unver.items())[:10]
            ]
            _draw_table(["Finding(s)", "Site", "Potential issue", "Severity", "Review status"], [64.0, 84.0, 193.0, 55.0, 107.0], unver_rows, font_size=7.2)
            if len(grouped_unver) > 10:
                _draw_paragraph(f"{len(grouped_unver) - 10} additional unverified group(s) available in XLSX / Appendix.", fontsize=7.4, color=c_blue)
        else:
            _draw_paragraph("Unverified potential violations: 0 awaiting verification.", fontsize=7.5, color=c_muted)

        sc = cf["severity_confirmed_violations"]
        _draw_table(
            ["Confirmed Severity: Critical", "High", "Medium", "Low", "Total Confirmed"],
            [120.0, 95.0, 95.0, 95.0, 98.0],
            [[sc["Critical"], sc["High"], sc["Medium"], sc["Low"], es["confirmed_violations"]]],
            font_size=7.5,
        )

    # ==================================================================
    # 07. CORRECTIVE ACTION TRACKING
    # ==================================================================
    if kind in ("comprehensive", "compliance_findings", "inspection"):
        _draw_section_heading(
            "07. Corrective Action Tracking",
            "Overdue tickets are open beyond the reporting cutoff; unclosed Critical/High violations remain unresolved.",
            start_new_page=False,
        )
        if payload["corrective_actions"]:
            act_rows: List[List[Any]] = []
            act_colors: Dict[Tuple[int, int], Tuple[float, float, float]] = {}
            for idx, t in enumerate(payload["corrective_actions"][:15]):
                st_lbl = t["status"].replace("_", " ").title() + (" — Overdue" if t["is_overdue"] else "")
                act_rows.append([
                    t["ticket_id"][:8],
                    str(t["finding_id"] or "N/A")[:8],
                    f"{t['title']} / {t['assigned_to']}",
                    (t["due_date"] or "N/A")[:10],
                    st_lbl,
                ])
                if t["is_overdue"]:
                    act_colors[(idx, 4)] = c_red
            _draw_table(["Action ID", "Finding", "Action / owner", "Due date", "Status"], [56.0, 56.0, 228.0, 68.0, 95.0], act_rows, font_size=7.2, cell_colors=act_colors)

        _draw_table(
            ["Total", "Open", "In Progress", "Completed", "Rejected", "Overdue", "Unassigned", "Unresolved Crit/High"],
            [50.0, 50.0, 62.0, 62.0, 58.0, 58.0, 65.0, 98.0],
            [[ca["total"], ca["open"], ca["in_progress"], ca["completed"], ca["rejected"], ca["overdue"], ca["unassigned"], ca["unresolved_critical_high_count"]]],
            font_size=7.3,
        )

    # ==================================================================
    # 08. VISUAL EVIDENCE REGISTER & ACTUAL INSPECTION IMAGES
    # ==================================================================
    if kind in ("comprehensive", "detection_evidence", "inspection"):
        _draw_section_heading(
            "08. Visual Evidence Register",
            "Available inspection images are embedded below; missing object-storage files are explicitly flagged.",
            start_new_page=False,
        )
        prioritized_manifest = sorted(
            payload["storage_manifest"],
            key=lambda m: (not bool(m.get("file_available", False)),),
        )
        ev_reg_rows: List[List[Any]] = []
        ev_colors: Dict[Tuple[int, int], Tuple[float, float, float]] = {}
        ev_limit = min(12, len(prioritized_manifest))
        for idx, m in enumerate(prioritized_manifest[:ev_limit]):
            rel_recs = "; ".join(([f"{len(m['finding_ids'])} finding(s)"] if m["finding_ids"] else []) + ([f"{len(m['detection_ids'])} det(s)"] if m["detection_ids"] else [])) or "Unlinked"
            proc_txt = m["processing_status"].title() + ("" if m["file_available"] else " — Evidence image unavailable")
            ev_reg_rows.append([
                m["media_id"][:8],
                f"{m['site_name']} / {str(m['inspection_id'] or 'N/A')[:8]}",
                m["filename"],
                rel_recs,
                proc_txt,
            ])
            if not m["file_available"]:
                ev_colors[(idx, 4)] = c_amber
        _draw_table(
            ["Evidence ID", "Site / inspection", "File reference", "Related record", "Processing"],
            [62.0, 106.0, 130.0, 90.0, 115.0],
            ev_reg_rows,
            font_size=7.1,
            cell_colors=ev_colors,
        )
        if len(prioritized_manifest) > ev_limit:
            _draw_paragraph(f"+ {len(prioritized_manifest) - ev_limit} additional media record(s) listed in XLSX / JSON manifest.", fontsize=7.4, color=c_muted)

        resolved_imgs = []
        unavailable_imgs = []
        prioritized_imgs = sorted(
            payload["evidence_images"],
            key=lambda e: (not bool(e.get("file_available", True)),),
        )
        for img_entry in prioritized_imgs:
            if len(resolved_imgs) >= 8:
                if not img_entry.get("file_available", True):
                    unavailable_imgs.append(img_entry)
                continue
            img_bytes = _resolve_evidence_image_bytes(img_entry)
            if img_bytes:
                resolved_imgs.append((img_entry, img_bytes))
            else:
                unavailable_imgs.append(img_entry)

        if not resolved_imgs and not unavailable_imgs:
            _draw_paragraph("No image evidence records exist in the selected scope.", fontsize=7.6, color=c_muted)
        else:
            if resolved_imgs:
                _draw_sub_heading(f"Inspection evidence gallery ({len(resolved_imgs)} embedded)")
                for pair_idx in range(0, len(resolved_imgs), 2):
                    _ensure_space(145.0)
                    card_top = y
                    for col_idx in range(2):
                        if pair_idx + col_idx >= len(resolved_imgs):
                            break
                        entry, img_bytes = resolved_imgs[pair_idx + col_idx]
                        x0 = LEFT if col_idx == 0 else LEFT + 255.0
                        cw = 248.0
                        ch = 136.0
                        page.draw_rect(fitz.Rect(x0, card_top, x0 + cw, card_top + ch), fill=(0.988, 0.992, 0.998), color=c_border, width=0.6)
                        page.insert_text(fitz.Point(x0 + 8, card_top + 13), f"{entry['media_id'][:8]} — {entry['filename'][:26]}", fontsize=7.4, fontname="hebo", color=c_navy)
                        page.insert_text(fitz.Point(x0 + 8, card_top + 23), f"{entry['site_name'][:18]} | Det:{len(entry['detection_ids'])} Find:{len(entry['finding_ids'])} | {(entry['uploaded_at'] or '')[:10]}", fontsize=6.7, fontname="helv", color=c_muted)
                        page.insert_image(fitz.Rect(x0 + 8, card_top + 27, x0 + cw - 8, card_top + ch - 5), stream=img_bytes, keep_proportion=True)
                    y = card_top + 144.0

            if unavailable_imgs:
                sample_names = ", ".join(m["filename"] for m in unavailable_imgs[:4])
                more_txt = f" (+{len(unavailable_imgs) - 4} more)" if len(unavailable_imgs) > 4 else ""
                _draw_paragraph(
                    f"Evidence image unavailable in local/object storage for {len(unavailable_imgs)} image(s): {sample_names}{more_txt}.",
                    fontsize=7.5,
                    color=c_amber,
                )

    # ==================================================================
    # 09. AUDIT CONCLUSION
    # ==================================================================
    _draw_section_heading("09. Audit Conclusion")
    _draw_paragraph(es["ai_summary"], fontsize=8.2)
    sc = cf["severity_confirmed_violations"]
    conc_rows = [
        ["Overall compliance", f"{es['overall_compliance_display']} (PASS {es['passed_findings']} / FAIL {es['fail_checks']}; REVIEW {es['review_findings']} excluded)"],
        ["Confirmed violations", f"{es['confirmed_violations']} (Critical {sc['Critical']}, High {sc['High']}, Medium {sc['Medium']}, Low {sc['Low']})"],
        ["Unverified potential violations", f"{es['unverified_potential_violations']} — awaiting human verification"],
        ["Unresolved confirmed Critical/High", str(ca["unresolved_critical_high_count"])],
        ["Data reconciliation", "PASSED" if payload.get("reconciliation", {}).get("passed") else "MISMATCH WARNING — inspect Data-quality notes"],
        ["Evidence & job warnings", f"{es['unavailable_media_count']} unavailable evidence image(s); {es['failed_jobs_count']} failed background job(s)"],
        ["Report approval", conc["approval_label"]],
    ]
    _draw_table(["Review item", "Audit conclusion"], [165.0, 338.0], conc_rows, font_size=7.6)

    signoff_rows = [
        [payload["generated_by"]["name"], "Authorized Human Reviewer" if not conc["human_approved"] else "Verified in Audit Trail", payload["generated_at"][:10] if conc["human_approved"] else "Pending authorized review"]
    ]
    _draw_table(["Prepared by", "Reviewed by", "Approval status / date"], [168.0, 168.0, 167.0], signoff_rows, font_size=7.5)

    if kind == "storage_manifest":
        _draw_section_heading("Data & Storage Manifest (Credential-Safe)")
        mani_rows = [
            [m["media_id"][:8], m["site_name"], m["filename"], m["storage_key"], "Available" if m["file_available"] else "Evidence image unavailable"]
            for m in payload["storage_manifest"]
        ]
        _draw_table(["Media ID", "Site", "Filename", "Storage Key", "Status"], [60.0, 95.0, 105.0, 155.0, 88.0], mani_rows, font_size=7.0)

    # ==================================================================
    # APPENDICES (DYNAMIC & FULL LOGS)
    # ==================================================================
    if inc_app and kind != "storage_manifest":
        if kind in ("comprehensive", "detection_evidence") and payload["detections"]:
            _draw_section_heading(
                f"Appendix A. AI Detection Log ({len(payload['detections'])})",
                "Complete scoped AI detection ledger with confidence level and human verification status.",
                start_new_page=True,
            )
            det_rows = [
                [
                    d["detection_id"][:8],
                    str(d["inspection_id"] or "N/A")[:8],
                    str(d["class_name"]).replace("_", " ").title(),
                    f"{d['confidence']:.2f} ({d['confidence_level']})",
                    d["human_verification_status"].replace("_", " ").title(),
                    d["model_version"],
                ]
                for d in payload["detections"]
            ]
            _draw_table(
                ["Detection ID", "Inspection", "Class", "Confidence", "Verification", "Model"],
                [72.0, 68.0, 108.0, 85.0, 82.0, 88.0],
                det_rows,
                font_size=7.1,
            )

        _draw_section_heading("Appendix B. Data-quality notes", "Automated consistency, processing, and evidence-availability audit rules.")
        dq_rows: List[List[str]] = [
            [f"DQ-{idx:02d}", w] for idx, w in enumerate(warnings_list, 1)
        ]
        if not dq_rows:
            dq_rows = [["DQ-01", "All data reconciliation checks passed with zero missing evidence files or processing errors."]]
        dq_rows.append([f"DQ-{len(dq_rows) + 1:02d}", "Report approval is a report-level state; it does not automatically verify individual detections or FAIL findings."])
        _draw_table(["ID", "Rule / warning"], [55.0, 448.0], dq_rows, font_size=7.4)

        _draw_section_heading("Appendix C. Metric definitions")
        def_rows = [
            ["Compliance", "PASS ÷ (PASS + FAIL) × 100; REVIEW and unevaluated checks excluded; N/A when denominator is zero."],
            ["Confirmed violation", "Unique FAIL finding whose Review record or approved Ticket confirms human validation."],
            ["Unverified potential violation", "FAIL finding awaiting human verification; excluded from Confirmed Violations KPI."],
            ["AI detection", "Model-generated object/condition signal; never counted as a compliance failure without rule evaluation."],
            ["Overdue action", "Corrective action ticket with due date before reporting cutoff and status not resolved/closed/completed."],
            ["Unresolved Critical/High", "Confirmed Critical/High violation without verified closure (includes violations lacking a ticket)."],
        ]
        _draw_table(["Metric", "Definition"], [150.0, 353.0], def_rows, font_size=7.4)

        if len(payload["inspections"]) > 20 or len(payload["findings"]) > 30:
            _draw_section_heading(
                f"Appendix D. Complete Inspection ({len(payload['inspections'])}) & Findings ({len(payload['findings'])}) Registry",
                "Continued full ledger for large multi-site scopes.",
            )
            if len(payload["inspections"]) > 20:
                _draw_sub_heading(f"Complete Inspection Registry ({len(payload['inspections'])})")
                full_i_rows = [
                    [i["inspection_id"][:8], i["site_name"], i["title"], i["status"], f"{i['checklist_summary']['pass']}/{i['checklist_summary']['fail']}/{i['checklist_summary']['review']}", i["detection_count"], i["finding_count"]]
                    for i in payload["inspections"]
                ]
                _draw_table(["Inspection ID", "Site", "Title", "Status", "P/F/R", "Detections", "Findings"], [65.0, 95.0, 145.0, 62.0, 50.0, 43.0, 43.0], full_i_rows, font_size=7.0)
            if len(payload["findings"]) > 30:
                _draw_sub_heading(f"Complete Findings Ledger ({len(payload['findings'])})")
                full_f_rows = [
                    [f["finding_id"][:8], f["site_name"], f["rule_name"], f["compliance_status"], f["verification_state"], f["severity"]]
                    for f in payload["findings"]
                ]
                _draw_table(["Finding ID", "Site", "Rule", "Result", "Verification", "Severity"], [62.0, 95.0, 165.0, 55.0, 72.0, 54.0], full_f_rows, font_size=7.0)

        jobs_failures = payload.get("jobs_summary", {}).get("failures", [])
        if jobs_failures:
            grouped_jf: Dict[Tuple[str, str], List[str]] = {}
            for jf in jobs_failures:
                raw_msg = str(jf.get("error_message") or "Unknown processing error").split("[SQL:")[0].strip()
                clean_msg = " ".join(raw_msg.split())[:110]
                grouped_jf.setdefault((jf["job_type"], clean_msg), []).append(str(jf["job_id"])[:8])
            _draw_sub_heading(f"Background Job Processing Failures ({len(jobs_failures)})")
            jf_rows = [
                [f"{ids[0]} (×{len(ids)})" if len(ids) > 1 else ids[0], jtype, msg]
                for (jtype, msg), ids in grouped_jf.items()
            ]
            _draw_table(["Job(s)", "Job Type", "Error Summary"], [90.0, 105.0, 308.0], jf_rows, font_size=7.0)

    # Consistent professional footer on every page
    total_pages = len(doc)
    for page_idx, pg in enumerate(doc, 1):
        pg.draw_line(fitz.Point(LEFT, 804), fitz.Point(RIGHT, 804), color=c_border, width=0.5)
        pg.insert_text(
            fitz.Point(LEFT, 818),
            f"SITESENSE | COMPLIANCE REPORT | {payload['report_code']} | Cutoff: {payload['reporting_cutoff'][:16]}Z",
            fontsize=7.2,
            fontname="helv",
            color=c_muted,
        )
        page_lbl = f"Page {page_idx} of {total_pages}"
        pw = fitz.get_text_length(page_lbl, fontname="helv", fontsize=7.4)
        pg.insert_text(fitz.Point(RIGHT - pw, 818), page_lbl, fontsize=7.4, fontname="helv", color=c_muted)

    doc.save(str(output_path))
    doc.close()
    return str(output_path)
