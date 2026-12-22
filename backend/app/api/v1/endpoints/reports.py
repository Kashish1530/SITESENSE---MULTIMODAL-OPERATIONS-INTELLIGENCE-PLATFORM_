import os
from pathlib import Path
from datetime import date, datetime, time, timedelta
from typing import Optional
import uuid
from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.api.deps import (
    RoleChecker,
    get_current_user,
    get_db,
    get_download_user,
    limit_report_requests,
    require_manager,
    require_report_generator,
    verify_site_access,
)
from app.config.settings import get_settings
from app.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.security import decode_token
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import User
from app.schemas.common import PaginatedResponse
from app.schemas.reports import (
    AdvancedReportGenerateRequest,
    AdvancedReportPreviewResponse,
    CrossSiteSummaryResponse,
    PeriodReportGenerateRequest,
    ReportGenerateRequest,
    ReportResponse,
    ReportChartValue,
    SiteReportAnalyticsResponse,
)
from app.services.report_service import ReportService

router = APIRouter()
require_report_previewer = RoleChecker(["admin", "manager", "supervisor", "reviewer"])
_PROJECT_ROOT = Path(__file__).resolve().parents[5]
_resolve_download_user = get_download_user


@router.get(
    "/site-analytics",
    response_model=SiteReportAnalyticsResponse,
    summary="Site Report Chart Analytics",
    description="Returns site and date scoped detection and finding aggregates for report charts.",
)
def get_site_report_analytics(
    site_id: uuid.UUID = Query(...),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> SiteReportAnalyticsResponse:
    if from_date and to_date and from_date > to_date:
        from app.core.exceptions import BadRequestError
        raise BadRequestError(message="from_date must be on or before to_date.")
    verify_site_access(site_id, current_user, db)
    start_dt = datetime.combine(from_date, time.min) if from_date else None
    end_dt = datetime.combine(to_date + timedelta(days=1), time.min) if to_date else None

    detections_q = (
        db.query(Detection)
        .join(Media, Media.id == Detection.media_id)
        .join(Inspection, Inspection.id == Media.inspection_id)
        .filter(
            Inspection.site_id == site_id,
            Inspection.is_active.is_(True),
            Media.is_active.is_(True),
        )
    )
    findings_q = (
        db.query(Finding, Rule)
        .join(Inspection, Inspection.id == Finding.inspection_id)
        .outerjoin(Rule, Rule.id == Finding.rule_id)
        .filter(
            Inspection.site_id == site_id,
            Inspection.is_active.is_(True),
        )
    )
    if start_dt:
        detections_q = detections_q.filter(Inspection.created_at >= start_dt)
        findings_q = findings_q.filter(Inspection.created_at >= start_dt)
    if end_dt:
        detections_q = detections_q.filter(Inspection.created_at < end_dt)
        findings_q = findings_q.filter(Inspection.created_at < end_dt)

    detections = detections_q.all()
    findings = findings_q.all()
    category_counts: dict[str, int] = {}
    confidence_counts = {"<0.50": 0, "0.50–0.74": 0, "0.75–0.89": 0, "≥0.90": 0}
    for detection in detections:
        label = str(detection.class_name or "unknown")
        category_counts[label] = category_counts.get(label, 0) + 1
        confidence = float(detection.confidence or 0.0)
        band = "<0.50" if confidence < .5 else "0.50–0.74" if confidence < .75 else "0.75–0.89" if confidence < .9 else "≥0.90"
        confidence_counts[band] += 1

    outcome_counts: dict[str, int] = {}
    severity_counts: dict[str, int] = {}
    for finding, rule in findings:
        outcome = str(finding.status or "unknown").lower()
        severity = str((rule.severity if rule else None) or finding.severity or "unknown").lower()
        outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
        severity_counts[severity] = severity_counts.get(severity, 0) + 1

    chart = lambda values: [ReportChartValue(label=key, value=values[key]) for key in sorted(values)]
    return SiteReportAnalyticsResponse(
        site_id=site_id,
        from_date=from_date.isoformat() if from_date else None,
        to_date=to_date.isoformat() if to_date else None,
        total_detections=len(detections),
        total_findings=len(findings),
        detections_by_category=chart(category_counts),
        findings_by_outcome=chart(outcome_counts),
        findings_by_severity=chart(severity_counts),
        detections_by_confidence=[ReportChartValue(label=key, value=value) for key, value in confidence_counts.items()],
    )


def resolve_agent_report_path(filename: str) -> Optional[Path]:
    """Locate an agent-generated report by basename only, confined to approved report dirs."""
    safe_name = Path(filename).name
    for directory in (
        _PROJECT_ROOT / "storage" / "reports",
        _PROJECT_ROOT / "backend" / "storage" / "reports",
    ):
        resolved_dir = directory.resolve()
        candidate = (resolved_dir / safe_name).resolve()
        if candidate.is_relative_to(resolved_dir) and candidate.is_file():
            return candidate
    return None


def _report_storage_roots() -> list[Path]:
    """Approved roots for database-sourced report file paths."""
    return [
        Path(get_settings().MEDIA_STORAGE_PATH).resolve(),
        (_PROJECT_ROOT / "storage" / "reports").resolve(),
        (_PROJECT_ROOT / "backend" / "storage" / "reports").resolve(),
    ]


def resolve_stored_report_path(stored_path: str) -> Optional[Path]:
    """Resolve a stored report path, returning it only if confined to approved roots."""
    candidate = Path(stored_path).resolve()
    for root in _report_storage_roots():
        if candidate.is_relative_to(root) and candidate.is_file():
            return candidate
    return None


@router.get(
    "",
    response_model=PaginatedResponse[ReportResponse],
    summary="List Inspection Reports",
    description="Lists generated compliance reports with search, filtering, sorting, and pagination.",
)
def list_reports(
    inspection_id: Optional[uuid.UUID] = Query(None, description="Filter by inspection ID"),
    detection_id: Optional[uuid.UUID] = Query(None, description="Filter by detection ID"),
    site_id: Optional[uuid.UUID] = Query(None, description="Filter by site ID"),
    q: Optional[str] = Query(None, description="Search by summary or file name"),
    report_kind: Optional[str] = Query(None, description="Filter by report kind"),
    format: Optional[str] = Query(None, description="Filter by format (pdf, xlsx, json)"),
    status: Optional[str] = Query(None, description="Filter by generation status (queued, processing, completed, failed)"),
    sort_by: str = Query("created_at", description="Sort field: created_at | format | status"),
    sort_dir: str = Query("desc", description="Sort direction: asc | desc"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_report_previewer),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ReportResponse]:
    """List generated inspection reports."""
    items, total = ReportService.list_reports(
        db,
        current_user=current_user,
        inspection_id=inspection_id,
        detection_id=detection_id,
        site_id=site_id,
        q=q,
        report_kind=report_kind,
        format=format,
        status=status,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/generate",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate Inspection Report",
    description="Compiles compliance findings, rules, detections, media, and tickets into an official report (Admin, Manager, or Supervisor).",
)
def generate_report(
    payload: ReportGenerateRequest,
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> ReportResponse:
    """Generate a new inspection compliance report."""
    return ReportService.generate_report(db, current_user, payload)


@router.post(
    "/preview",
    response_model=AdvancedReportPreviewResponse,
    summary="Preview Advanced Multi-Type Report",
    description="Compiles live DB counts, warnings, site-level safety performance metrics, and structured payload preview before generation.",
)
def preview_advanced_report(
    payload: AdvancedReportGenerateRequest,
    current_user: User = Depends(require_report_previewer),
    db: Session = Depends(get_db),
) -> AdvancedReportPreviewResponse:
    """Preview counts, evidence availability, warnings, and report payload."""
    return ReportService.preview_advanced_report(db, current_user, payload)


@router.post(
    "/generate-advanced",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate Multi-Type Exportable Report (PDF / Excel / JSON)",
    description="Generates Comprehensive, Inspection, Detection & Evidence, Compliance & Findings, or Storage Manifest reports across PDF, XLSX, and JSON (synchronous or async job).",
)
def generate_advanced_report(
    payload: AdvancedReportGenerateRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> ReportResponse:
    """Generate and persist a multi-type report in PDF, XLSX, or JSON format."""
    return ReportService.generate_advanced_report(
        db, current_user, payload, background_tasks=background_tasks
    )


@router.post(
    "/{report_id}/retry",
    response_model=ReportResponse,
    summary="Retry Failed Report Generation",
    description="Retries generation for an eligible failed report using its saved scope and filters.",
)
def retry_report(
    report_id: uuid.UUID,
    current_user: User = Depends(require_report_generator),
    db: Session = Depends(get_db),
) -> ReportResponse:
    """Retry a failed report generation task."""
    return ReportService.retry_failed_report(db, report_id, current_user)


@router.post(
    "/generate-period",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate Period Compliance PDF Report",
    description="Compiles findings, rules, detections, media, tickets, and unified executive summary for 1d, 7d, 15d, 30d, or 90d (Admin, Manager, or Supervisor).",
)
def generate_period_report(
    payload: PeriodReportGenerateRequest,
    current_user: User = Depends(require_report_generator),
    _rate_limit: User = Depends(limit_report_requests),
    db: Session = Depends(get_db),
) -> ReportResponse:
    """Generate a consolidated period-based compliance report."""
    return ReportService.generate_period_report(db, current_user, payload)


@router.get(
    "/files/{filename}",
    summary="Stream Agent-Generated Report File",
    description="Streams PDF reports generated by the Agentic generate_report tool from storage/reports.",
)
def download_agent_report_file(
    filename: str,
    _user: User = Depends(get_download_user),
    db: Session = Depends(get_db),
):
    """Serve agent-generated report PDFs safely by basename."""
    if (_user.role or "").strip().lower() not in {"admin", "manager", "supervisor", "reviewer", "super_admin"}:
        raise ForbiddenError(message="Your role is not permitted to access reports.")
    safe_name = Path(filename).name
    # Authorize against the Report row owning this file (by file_path basename);
    # files with no matching row are denied for every caller.
    report_row = None
    for row in db.query(Report).filter(Report.file_path.like(f"%{safe_name}")).all():
        if Path(row.file_path or "").name == safe_name:
            report_row = row
            break
    if report_row is None:
        raise NotFoundError(message=f"Generated report file '{safe_name}' not found.")
    ReportService.verify_report_access(db, report_row, _user)
    candidate = resolve_agent_report_path(filename)
    if candidate is not None:
        media_type = "application/pdf" if candidate.suffix.lower() == ".pdf" else "application/octet-stream"
        return FileResponse(path=str(candidate), filename=safe_name, media_type=media_type)
    raise NotFoundError(message=f"Generated report file '{safe_name}' not found.")


@router.get(
    "/cross-site-summary",
    response_model=CrossSiteSummaryResponse,
    summary="Cross-Site Operations Summary",
    description="Summarises recurring rule failures and worst-trending sites across recent inspections, grounded strictly in DB figures (Feature 3.8).",
)
def get_cross_site_summary(
    limit_inspections: int = Query(20, ge=1, le=200, description="Number of latest inspections to analyse"),
    current_user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> CrossSiteSummaryResponse:
    """Return DB-grounded cross-site compliance summary for managers and admins."""
    return ReportService.get_cross_site_summary(
        db=db, current_user=current_user, limit_inspections=limit_inspections
    )


@router.get(
    "/{report_id}",
    response_model=ReportResponse,
    summary="Get Report Metadata",
    description="Retrieves metadata, summary, file size, and timestamps for a generated report.",
)
def get_report(
    report_id: uuid.UUID,
    current_user: User = Depends(require_report_previewer),
    db: Session = Depends(get_db),
) -> ReportResponse:
    """Retrieve report metadata by ID."""
    return ReportService.get_report(db, report_id, current_user=current_user)


@router.get(
    "/{report_id}/download",
    summary="Download Generated Report File",
    description="Streams the raw report file (PDF, HTML, CSV, or JSON) directly to the client.",
)
def download_report(
    report_id: uuid.UUID,
    current_user: User = Depends(get_download_user),
    db: Session = Depends(get_db),
):
    """Download the generated report artifact."""
    if (current_user.role or "").strip().lower() not in {"admin", "manager", "supervisor", "reviewer", "super_admin"}:
        raise ForbiddenError(message="Your role is not permitted to access reports.")
    report_row = db.query(Report).filter(Report.id == report_id).first()
    if not report_row:
        raise NotFoundError(message=f"Report '{report_id}' not found.")
    ReportService.verify_report_access(db, report_row, current_user)
    if (report_row.status or "").lower() in ("queued", "processing"):
        from app.core.exceptions import BadRequestError
        raise BadRequestError(message=f"Report '{report_id}' is currently {report_row.status}. Try downloading again shortly.")
    if (report_row.status or "").lower() == "failed":
        from app.core.exceptions import BadRequestError
        raise BadRequestError(message=f"Report '{report_id}' failed during generation. Use Retry to regenerate.")

    file_path = resolve_stored_report_path(report_row.file_path)
    if file_path is None:
        raise NotFoundError(message=f"Report file '{Path(report_row.file_path).name}' not found on storage disk.")

    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        media_type = "application/pdf"
    elif suffix == ".xlsx":
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif suffix == ".html":
        media_type = "text/html"
    elif suffix == ".csv":
        media_type = "text/csv"
    else:
        media_type = "application/json"

    return FileResponse(
        path=str(file_path),
        filename=file_path.name,
        media_type=media_type,
    )
