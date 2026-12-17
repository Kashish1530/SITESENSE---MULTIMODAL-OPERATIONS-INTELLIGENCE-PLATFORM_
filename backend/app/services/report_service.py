from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid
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
from app.models.agent_review import Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.system import Report
from app.models.users_sites import Site, User
from app.schemas.reports import (
    CrossSiteSummaryResponse,
    PERIOD_WINDOW_MAP,
    PeriodReportGenerateRequest,
    ReportGenerateRequest,
    ReportResponse,
)

settings = get_settings()


class ReportService:
    """Service handling inspection & period compliance report compilation, storage, and retrieval."""

    @staticmethod
    def _build_combined_sections(
        *,
        findings: Sequence[Finding],
        rules_by_id: Dict[uuid.UUID, Rule],
        media_items: Sequence[Media],
        detections: Sequence[Detection],
        extractions: Sequence[Extraction],
        tickets: Sequence[Ticket],
        site_name: str,
        site_location: str,
        inspector_name: str,
        report_code: str,
        inspection_date_str: str,
        inspections_count: int = 1,
        explicit_pass_rate: Optional[float] = None,
        summary_override: Optional[str] = None,
        period_label: Optional[str] = None,
        date_range_label: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compile findings + rules + detections + media + tickets into one unified payload."""
        total_findings = len(findings)
        passed_findings = sum(1 for f in findings if str(f.status or "").lower() == "pass")
        failed_findings = sum(1 for f in findings if str(f.status or "").lower() == "fail")
        review_findings = sum(1 for f in findings if str(f.status or "").lower() == "review")

        if explicit_pass_rate is not None:
            pass_rate_val = f"{explicit_pass_rate:.1f}%"
        elif total_findings > 0:
            pass_rate_val = f"{(passed_findings / total_findings * 100):.1f}%"
        else:
            pass_rate_val = "100.0%"

        media_by_id = {m.id: m for m in media_items}

        class_counts: Dict[str, int] = {}
        zones: List[str] = []
        seen_zones: set[str] = set()
        media_summaries: List[str] = []
        seen_media_sums: set[uuid.UUID] = set()
        for d in detections:
            cname = str(d.class_name or "object")
            class_counts[cname] = class_counts.get(cname, 0) + 1
            z = str(d.zone or "").strip()
            if z and z not in seen_zones:
                seen_zones.add(z)
                zones.append(z)
            if d.summary and d.media_id not in seen_media_sums:
                seen_media_sums.add(d.media_id)
                med = media_by_id.get(d.media_id)
                prefix = f"{med.filename}: " if med and med.filename else ""
                media_summaries.append(f"{prefix}{d.summary}")

        detections_overview = {
            "total_detections": len(detections),
            "class_counts": class_counts,
            "zones": zones,
            "media_summaries": media_summaries,
        }

        by_type: Dict[str, int] = {}
        by_source: Dict[str, int] = {}
        annotated_count = 0
        evidence_images: List[Dict[str, Any]] = []
        media_inventory: List[Dict[str, Any]] = []
        video_evidence: List[Dict[str, Any]] = []
        for m in media_items:
            mtype = str(m.type or "doc").lower()
            by_type[mtype] = by_type.get(mtype, 0) + 1
            msrc = str(getattr(m, "source", None) or "inspections")
            by_source[msrc] = by_source.get(msrc, 0) + 1
            media_inventory.append({
                "media_id": str(m.id),
                "filename": m.filename or Path(str(m.path or "media")).name,
                "type": mtype,
                "source": msrc,
                "uploaded_at": m.created_at.isoformat() if m.created_at else None,
            })
            m_meta = dict(m.metadata_json) if isinstance(m.metadata_json, dict) else {}
            ann = m.annotated_path or m_meta.get("annotated_path")
            if ann:
                annotated_count += 1
            if mtype in ("image", "photo"):
                evidence_images.append({
                    "media_id": str(m.id),
                    "filename": m.filename or Path(str(ann or m.path or "evidence.jpg")).name,
                    "media_path": m.path,
                    "annotated_path": ann,
                    "is_annotated": bool(ann),
                    "caption": f"Uploaded {m.filename or 'site photo'}" + (" (YOLO Annotated)" if ann else ""),
                })
            elif mtype == "video":
                linked_video_detections = [d for d in detections if d.media_id == m.id]
                video_evidence.append({
                    "media_id": str(m.id),
                    "filename": m.filename or Path(str(m.path or "video")).name,
                    "uploaded_at": m.created_at.isoformat() if m.created_at else None,
                    "detections": [
                        {
                            "class_name": d.class_name or "object",
                            "confidence": round(float(d.confidence or 0.0), 3),
                            "timestamp_seconds": d.timestamp_seconds,
                            "frame_no": d.frame_no,
                            "summary": d.summary,
                        }
                        for d in linked_video_detections
                    ],
                })

        media_overview = {
            "total_media": len(media_items),
            "by_type": by_type,
            "by_source": by_source,
            "annotated_count": annotated_count,
            "items": media_inventory,
            "video_evidence": video_evidence,
        }

        document_extractions = [
            {
                "extraction_id": str(ext.id),
                "media_id": str(ext.media_id),
                "field_name": ext.field_name,
                "value": ext.value,
                "value_type": ext.value_type,
                "confidence": round(float(ext.confidence), 3),
                "status": ext.status or "pending_review",
            }
            for ext in extractions
        ]
        tickets_detail = [
            {
                "ticket_id": str(t.id),
                "finding_id": str(t.finding_id) if t.finding_id else None,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
            }
            for t in tickets
        ]

        findings_detail: List[Dict[str, Any]] = []
        for f in findings:
            rule = rules_by_id.get(f.rule_id) if f.rule_id else None
            src_media = media_by_id.get(f.media_id) if f.media_id else None
            src_meta = (
                dict(src_media.metadata_json)
                if (src_media and isinstance(src_media.metadata_json, dict))
                else {}
            )
            findings_detail.append({
                "finding_id": str(f.id),
                "media_id": str(f.media_id) if f.media_id else None,
                "media_path": src_media.path if src_media else None,
                "annotated_path": (src_media.annotated_path if src_media else None) or src_meta.get("annotated_path"),
                "site_id": str(src_media.site_id) if (src_media and src_media.site_id) else str(f.site_id or ""),
                "uploaded_by": str(src_media.uploaded_by) if (src_media and src_media.uploaded_by) else None,
                "captured_at": src_meta.get("captured_at") or (
                    src_media.created_at.isoformat() if (src_media and src_media.created_at) else None
                ),
                "device_type": src_meta.get("device_type"),
                "gps": src_meta.get("gps"),
                "status": f.status,
                "severity": f.severity,
                "title": f.title,
                "evidence_ids": f.evidence_ids,
                "rule_name": rule.name if rule else (f.title or "Compliance Rule"),
                "policy_ref": rule.policy_ref if rule else "Policy",
                "reasoning": f.reasoning or "",
                "description": f.reasoning or (rule.description if rule else "") or "",
            })

        failures_detail = [item for item in findings_detail if str(item["status"] or "").lower() == "fail"]

        import sys
        root_dir = Path(__file__).resolve().parent.parent.parent.parent
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        from agentic.tools.generate_report import build_grounded_recommendations

        recommended_actions = build_grounded_recommendations(
            findings_detail, document_extractions, tickets_detail
        )

        if summary_override:
            summary_text = summary_override
        else:
            top_rules = ", ".join(
                sorted({item["rule_name"] for item in failures_detail})[:4]
            ) or "none"
            top_dets = ", ".join(
                f"{cnt} {cname.replace('_', ' ')}"
                for cname, cnt in sorted(class_counts.items(), key=lambda kv: -kv[1])[:5]
            ) or "none"
            scope_prefix = (
                f"{period_label} Compliance Report for {site_name} covering {inspections_count} inspection(s). "
                if period_label
                else f"Inspection Report for {site_name} ({report_code}). "
            )
            summary_text = (
                f"{scope_prefix}"
                f"Evaluated {total_findings} rule findings ({passed_findings} passed, {failed_findings} failed, {review_findings} review; pass rate {pass_rate_val}). "
                f"Top failed rules: {top_rules}. "
                f"Processed {len(media_items)} media file(s) with {len(detections)} CV detection(s) ({top_dets}) "
                f"and {len(tickets)} remediation ticket(s)."
            )

        pdf_payload = {
            "report_id": report_code,
            "site": site_name,
            "location": site_location,
            "inspector": inspector_name,
            "inspection_date": inspection_date_str,
            "period_label": period_label,
            "date_range_label": date_range_label,
            "narrative_summary": summary_text,
            "summary": {
                "total_checks": total_findings,
                "passed": passed_findings,
                "failed": failed_findings,
                "needs_review": review_findings,
                "compliance_score": pass_rate_val,
            },
            "findings_detail": findings_detail,
            "failures_detail": failures_detail,
            "document_extractions": document_extractions,
            "tickets": tickets_detail,
            "recommended_actions": recommended_actions,
            "evidence_images": evidence_images,
            "detections_overview": detections_overview,
            "media_overview": media_overview,
        }

        return {
            "total_findings": total_findings,
            "passed_findings": passed_findings,
            "failed_findings": failed_findings,
            "review_findings": review_findings,
            "pass_rate_val": pass_rate_val,
            "summary_text": summary_text,
            "findings_detail": findings_detail,
            "failures_detail": failures_detail,
            "document_extractions": document_extractions,
            "tickets_detail": tickets_detail,
            "evidence_images": evidence_images,
            "recommended_actions": recommended_actions,
            "detections_overview": detections_overview,
            "media_overview": media_overview,
            "pdf_payload": pdf_payload,
        }

    @classmethod
    def generate_report(
        cls, db: Session, current_user: User, payload: ReportGenerateRequest
    ) -> ReportResponse:
        """Generate a strictly database-grounded inspection compliance report."""
        inspection = db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")

        if str(inspection.summary or "").strip().lower().startswith("chat session "):
            raise NotFoundError(message="Chat attachments are not inspection records and cannot generate inspection reports.")

        verify_site_access(inspection.site_id, current_user, db)

        from app.services.job_service import JobService

        rep_job = None
        if not JobService.has_active_job():
            rep_job = JobService.start_job(
                db,
                job_type="report_generation",
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                user_id=current_user.id,
                stage="compiling_inspection_report",
                progress=15,
                result_payload={"format": (payload.format or "pdf").lower().strip()},
            )

        try:
            return cls._execute_generate_report(
                db=db,
                current_user=current_user,
                payload=payload,
                inspection=inspection,
                rep_job=rep_job,
            )
        except Exception as exc:
            if rep_job is not None:
                db.rollback()
                JobService.fail_job(
                    db,
                    rep_job,
                    error_message=str(exc),
                    stage="report_generation_failed",
                    commit=True,
                )
            raise

    @classmethod
    def _execute_generate_report(
        cls,
        *,
        db: Session,
        current_user: User,
        payload: ReportGenerateRequest,
        inspection: Inspection,
        rep_job: Optional[Any] = None,
    ) -> ReportResponse:
        findings = db.query(Finding).filter(Finding.inspection_id == payload.inspection_id).all()
        # Read settings fresh (not the import-time captured instance) so the
        # write root always matches the download resolver's lookup root,
        # even if the settings cache is cleared/reloaded at runtime.
        reports_dir = Path(get_settings().MEDIA_STORAGE_PATH) / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)

        target_format = (payload.format or "pdf").lower().strip()
        report_code = f"REP-{str(inspection.id)[:8].upper()}"

        site = db.query(Site).filter(Site.id == inspection.site_id).first()
        site_name = site.name if site else f"Site {inspection.site_id}"
        site_location = (
            getattr(site, "location", None)
            or getattr(site, "city", None)
            or "N/A"
        ) if site else "N/A"
        inspector_name = (
            getattr(current_user, "full_name", None)
            or f"{getattr(current_user, 'first_name', '')} {getattr(current_user, 'last_name', '')}".strip()
            or current_user.email
        )

        rule_ids = {f.rule_id for f in findings if f.rule_id}
        rules_by_id = (
            {r.id: r for r in db.query(Rule).filter(Rule.id.in_(rule_ids)).all()}
            if rule_ids
            else {}
        )
        media_items = [
            media
            for media in (inspection.media_items or [])
            if str(media.source or "inspections").strip().lower() in {"inspection", "inspections"}
        ]
        media_ids = [m.id for m in media_items]
        detections = (
            db.query(Detection)
            .filter(Detection.media_id.in_(media_ids))
            .order_by(Detection.serial_no.asc(), Detection.created_at.asc())
            .all()
            if media_ids
            else []
        )
        extractions = (
            db.query(Extraction).filter(Extraction.media_id.in_(media_ids)).all()
            if media_ids
            else []
        )
        tickets = db.query(Ticket).filter(Ticket.inspection_id == inspection.id).all()

        compiled = cls._build_combined_sections(
            findings=findings,
            rules_by_id=rules_by_id,
            media_items=media_items,
            detections=detections,
            extractions=extractions,
            tickets=tickets,
            site_name=site_name,
            site_location=site_location,
            inspector_name=inspector_name,
            report_code=report_code,
            inspection_date_str=(
                inspection.created_at.strftime("%d-%m-%Y %H:%M:%S")
                if inspection.created_at
                else "N/A"
            ),
            inspections_count=1,
            explicit_pass_rate=inspection.pass_rate,
            summary_override=payload.summary,
        )

        summary_text = compiled["summary_text"]
        total_findings = compiled["total_findings"]
        passed_findings = compiled["passed_findings"]
        failed_findings = compiled["failed_findings"]
        pass_rate_val = compiled["pass_rate_val"]
        findings_detail = compiled["findings_detail"]
        failures_detail = compiled["failures_detail"]
        document_extractions = compiled["document_extractions"]
        tickets_detail = compiled["tickets_detail"]
        recommended_actions = compiled["recommended_actions"]

        import sys
        root_dir = Path(__file__).resolve().parent.parent.parent.parent
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        from agentic.tools.generate_report import export_report_to_pdf

        if target_format == "pdf":
            report_file_name = f"report_{inspection.id}.pdf"
            report_file_path = reports_dir / report_file_name
            export_report_to_pdf(compiled["pdf_payload"], report_file_path)
        elif target_format == "html":
            report_file_name = f"report_{inspection.id}.html"
            report_file_path = reports_dir / report_file_name
            rows_html = "".join(
                f"<tr><td>{html.escape(item['status'].upper())}</td>"
                f"<td>{html.escape(item['rule_name'])}</td>"
                f"<td>{html.escape(item['policy_ref'])}</td>"
                f"<td>{html.escape(', '.join(str(x) for x in (item['evidence_ids'] or [])))}</td></tr>"
                for item in findings_detail
            )
            ext_html = "".join(
                f"<li><strong>{html.escape(e['field_name'])}:</strong> {html.escape(str(e['value']))} "
                f"(confidence: {e['confidence']:.2f}, status: {html.escape(e['status'])})</li>"
                for e in document_extractions
            )
            rec_html = "".join(f"<li>{html.escape(act)}</li>" for act in recommended_actions)
            html_body = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                f"<title>SiteSense Report {html.escape(report_code)}</title></head><body>"
                f"<h1>SiteSense Inspection Report ({html.escape(report_code)})</h1>"
                f"<p><strong>Site:</strong> {html.escape(site_name)} ({html.escape(site_location)})</p>"
                f"<p><strong>Inspector:</strong> {html.escape(inspector_name)}</p>"
                f"<p><strong>Summary:</strong> {html.escape(summary_text)}</p>"
                "<h2>Per-Rule Results &amp; Evidence</h2>"
                "<table border='1' cellpadding='6' cellspacing='0'>"
                "<tr><th>Status</th><th>Rule</th><th>Policy Ref</th><th>Evidence IDs</th></tr>"
                f"{rows_html or '<tr><td colspan=4>No findings recorded</td></tr>'}"
                "</table>"
                "<h2>Extracted Document Data</h2>"
                f"<ul>{ext_html or '<li>No document extractions recorded</li>'}</ul>"
                "<h2>Recommended Actions</h2>"
                f"<ol>{rec_html}</ol>"
                "</body></html>"
            )
            report_file_path.write_text(html_body, encoding="utf-8")
        elif target_format in ("csv", "excel", "xlsx"):
            import csv
            report_file_name = f"report_{inspection.id}.csv"
            report_file_path = reports_dir / report_file_name
            with open(report_file_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Report Code", "Inspection ID", "Site", "Status", "Pass Rate", "Rule", "Policy Ref", "Finding Status", "Evidence IDs", "Media ID"])
                if findings_detail:
                    for item in findings_detail:
                        writer.writerow([
                            report_code,
                            str(inspection.id),
                            site_name,
                            inspection.status,
                            pass_rate_val,
                            item["rule_name"],
                            item["policy_ref"],
                            item["status"],
                            item["evidence_ids"] or "",
                            item["media_id"] or "",
                        ])
                else:
                    writer.writerow([report_code, str(inspection.id), site_name, inspection.status, pass_rate_val, "Summary", "", "pass", summary_text, ""])
        else:
            report_file_name = f"report_{inspection.id}_{target_format}.json"
            report_file_path = reports_dir / report_file_name
            report_content = {
                "report_id": str(uuid.uuid4()),
                "report_code": report_code,
                "inspection_id": str(inspection.id),
                "site_id": str(inspection.site_id),
                "site_name": site_name,
                "status": inspection.status,
                "pass_rate": inspection.pass_rate,
                "summary": summary_text,
                "findings_count": total_findings,
                "passed_count": passed_findings,
                "failed_count": failed_findings,
                "findings": findings_detail,
                "failures_with_evidence": failures_detail,
                "detections_overview": compiled["detections_overview"],
                "media_overview": compiled["media_overview"],
                "document_extractions": document_extractions,
                "tickets": tickets_detail,
                "recommended_actions": recommended_actions,
                "generated_by": str(current_user.id),
            }
            with open(report_file_path, "w", encoding="utf-8") as f:
                json.dump(report_content, f, indent=2)

        file_size = report_file_path.stat().st_size

        from app.services.job_service import JobService

        report = Report(
            inspection_id=payload.inspection_id,
            site_id=inspection.site_id,
            format=target_format,
            file_path=str(report_file_path),
            file_size_bytes=file_size,
            summary=summary_text,
            generated_by=current_user.id,
        )
        db.add(report)
        db.flush()
        JobService.complete_job(
            db,
            rep_job,
            result_payload={
                "report_id": str(report.id),
                "inspection_id": str(inspection.id),
                "format": target_format,
                "file_size_bytes": file_size,
            },
            stage="report_generated",
            commit=False,
        )
        db.commit()
        db.refresh(report)

        if (current_user.role or "").strip().lower() in (
            "admin",
            "super_admin",
            "manager",
            "supervisor",
        ):
            try:
                has_dets = (
                    db.query(Detection.id)
                    .join(Media, Media.id == Detection.media_id)
                    .filter(Media.inspection_id == inspection.id)
                    .first()
                    is not None
                )
                if has_dets:
                    from app.schemas.detection_report import DetectionAgentReportRunRequest
                    from app.services.detection_report_service import DetectionReportService

                    DetectionReportService.generate_agent_reports_for_inspection(
                        db,
                        inspection.id,
                        current_user,
                        DetectionAgentReportRunRequest(
                            export_pdf=(target_format == "pdf"),
                            force=False,
                        ),
                    )
            except Exception:
                db.rollback()

        return ReportResponse.model_validate(report)

    @classmethod
    def generate_period_report(
        cls, db: Session, current_user: User, payload: PeriodReportGenerateRequest
    ) -> ReportResponse:
        """Generate a period-based (1d/7d/15d/30d/90d) consolidated PDF/JSON report for Admin/Manager/Supervisor."""
        role = (current_user.role or "").strip().lower()
        if role not in ("admin", "manager", "supervisor", "super_admin"):
            raise ForbiddenError(
                message="Only Administrators, Managers, and Supervisors can generate period compliance reports.",
                detail={"user_role": current_user.role},
            )

        days, period_label = PERIOD_WINDOW_MAP[payload.period]
        now_utc = datetime.now(timezone.utc)
        start_dt = now_utc - timedelta(days=days)
        date_range_label = f"{start_dt.strftime('%d-%m-%Y')} to {now_utc.strftime('%d-%m-%Y')}"

        if payload.site_id is not None:
            verify_site_access(payload.site_id, current_user, db)
            site_rows = db.query(Site).filter(Site.id == payload.site_id, Site.active.is_(True)).all()
            site_ids = [payload.site_id]
        else:
            accessible_ids = get_accessible_site_ids(db, current_user)
            site_q = db.query(Site).filter(Site.active.is_(True))
            if accessible_ids is not None:
                site_q = site_q.filter(Site.id.in_(accessible_ids)) if accessible_ids else site_q.filter(False)
            site_rows = site_q.all()
            site_ids = [s.id for s in site_rows]

        target_user: Optional[User] = None
        if payload.user_id is not None:
            target_user = db.query(User).filter(User.id == payload.user_id).first()
            if not target_user:
                raise NotFoundError(message=f"User '{payload.user_id}' not found.")
            if role != "super_admin":
                caller_company = _resolve_user_company_id(db, current_user)
                target_company = _resolve_user_company_id(db, target_user)
                if caller_company is None or target_company != caller_company:
                    raise ForbiddenError(
                        message="Access denied: target user belongs to another company.",
                        detail={"target_user_id": str(payload.user_id)},
                    )
                if role == "manager":
                    team_ids = set(get_manager_team_user_ids(db, current_user))
                    if target_user.id != current_user.id and target_user.id not in team_ids:
                        raise ForbiddenError(
                            message="Access denied: managers can only generate period reports for their direct reports or themselves.",
                            detail={"target_user_id": str(payload.user_id)},
                        )

        from app.services.job_service import JobService

        rep_job = None
        if not JobService.has_active_job():
            rep_job = JobService.start_job(
                db,
                job_type="period_report_generation",
                site_id=payload.site_id,
                user_id=current_user.id,
                stage=f"compiling_{payload.period}_period_report",
                progress=15,
                result_payload={
                    "period": payload.period,
                    "format": (payload.format or "pdf").lower().strip(),
                },
            )

        try:
            return cls._execute_generate_period_report(
                db=db,
                current_user=current_user,
                payload=payload,
                days=days,
                period_label=period_label,
                now_utc=now_utc,
                start_dt=start_dt,
                date_range_label=date_range_label,
                site_rows=site_rows,
                site_ids=site_ids,
                target_user=target_user,
                rep_job=rep_job,
            )
        except Exception as exc:
            if rep_job is not None:
                db.rollback()
                JobService.fail_job(
                    db,
                    rep_job,
                    error_message=str(exc),
                    stage="period_report_generation_failed",
                    commit=True,
                )
            raise

    @classmethod
    def _execute_generate_period_report(
        cls,
        *,
        db: Session,
        current_user: User,
        payload: PeriodReportGenerateRequest,
        days: int,
        period_label: str,
        now_utc: datetime,
        start_dt: datetime,
        date_range_label: str,
        site_rows: List[Site],
        site_ids: List[uuid.UUID],
        target_user: Optional[User] = None,
        rep_job: Optional[Any] = None,
    ) -> ReportResponse:
        if payload.site_id is not None and site_rows:
            site_name = site_rows[0].name
            site_location = site_rows[0].city or site_rows[0].state or site_rows[0].country or "N/A"
        else:
            site_name = (
                f"All Accessible Sites ({len(site_rows)})"
                if site_rows
                else "Company Portfolio"
            )
            cities = sorted({s.city for s in site_rows if s.city})
            site_location = ", ".join(cities[:3]) if cities else "Multi-Site"

        inspections: List[Inspection] = []
        findings: List[Finding] = []
        media_items: List[Media] = []
        detections: List[Detection] = []
        extractions: List[Extraction] = []
        tickets: List[Ticket] = []

        if site_ids:
            insp_query = (
                db.query(Inspection)
                .filter(
                    Inspection.site_id.in_(site_ids),
                    Inspection.is_active.is_(True),
                    Inspection.created_at >= start_dt,
                    or_(
                        Inspection.summary.is_(None),
                        ~Inspection.summary.ilike("Chat Session %"),
                    ),
                )
            )
            if target_user is not None:
                insp_query = insp_query.filter(
                    or_(
                        Inspection.user_id == target_user.id,
                        Inspection.assigned_to_user_id == target_user.id,
                    )
                )
            inspections = insp_query.order_by(Inspection.created_at.desc()).all()
            insp_ids = [i.id for i in inspections]

            findings = (
                db.query(Finding)
                .filter(Finding.inspection_id.in_(insp_ids), Finding.created_at >= start_dt)
                .order_by(Finding.created_at.desc())
                .all()
                if insp_ids
                else []
            )

            media_items = (
                db.query(Media)
                .filter(
                    Media.is_active.is_(True),
                    Media.inspection_id.in_(insp_ids),
                    Media.source.in_(["inspection", "inspections"]),
                    Media.created_at >= start_dt,
                )
                .order_by(Media.created_at.desc())
                .all()
                if insp_ids
                else []
            )
            media_ids = [m.id for m in media_items]

            detections = (
                db.query(Detection)
                .filter(Detection.media_id.in_(media_ids), Detection.created_at >= start_dt)
                .order_by(Detection.serial_no.asc(), Detection.created_at.asc())
                .all()
                if media_ids
                else []
            )

            if media_ids:
                extractions = (
                    db.query(Extraction)
                    .filter(Extraction.media_id.in_(media_ids))
                    .order_by(Extraction.created_at.desc())
                    .all()
                )

            finding_ids = [f.id for f in findings]
            ticket_conds = []
            if finding_ids:
                ticket_conds.append(Ticket.finding_id.in_(finding_ids))
            if insp_ids:
                ticket_conds.append(Ticket.inspection_id.in_(insp_ids))
            if ticket_conds:
                tickets = (
                    db.query(Ticket)
                    .filter(or_(*ticket_conds), Ticket.created_at >= start_dt)
                    .order_by(Ticket.created_at.desc())
                    .all()
                )

        rule_ids = {f.rule_id for f in findings if f.rule_id}
        rules_by_id = (
            {r.id: r for r in db.query(Rule).filter(Rule.id.in_(rule_ids)).all()}
            if rule_ids
            else {}
        )

        if target_user is not None:
            inspector_name = (
                getattr(target_user, "full_name", None)
                or f"{getattr(target_user, 'first_name', '')} {getattr(target_user, 'last_name', '')}".strip()
                or target_user.name
                or target_user.email
            )
        else:
            inspector_name = (
                getattr(current_user, "full_name", None)
                or f"{getattr(current_user, 'first_name', '')} {getattr(current_user, 'last_name', '')}".strip()
                or current_user.email
            )
        report_uuid = uuid.uuid4()
        report_code = f"PER-{payload.period.upper()}-{str(report_uuid)[:8].upper()}"

        compiled = cls._build_combined_sections(
            findings=findings,
            rules_by_id=rules_by_id,
            media_items=media_items,
            detections=detections,
            extractions=extractions,
            tickets=tickets,
            site_name=site_name,
            site_location=site_location,
            inspector_name=inspector_name,
            report_code=report_code,
            inspection_date_str=now_utc.strftime("%d-%m-%Y %H:%M:%S"),
            inspections_count=len(inspections),
            summary_override=payload.summary,
            period_label=period_label,
            date_range_label=date_range_label,
        )

        # Read settings fresh (not the import-time captured instance) so the
        # write root always matches the download resolver's lookup root,
        # even if the settings cache is cleared/reloaded at runtime.
        reports_dir = Path(get_settings().MEDIA_STORAGE_PATH) / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        target_format = (payload.format or "pdf").lower().strip()

        import sys
        root_dir = Path(__file__).resolve().parent.parent.parent.parent
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        from agentic.tools.generate_report import export_report_to_pdf

        if target_format == "json":
            report_file_name = f"period_report_{payload.period}_{report_uuid}.json"
            report_file_path = reports_dir / report_file_name
            with open(report_file_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "report_id": str(report_uuid),
                        "report_code": report_code,
                        "period": payload.period,
                        "period_label": period_label,
                        "date_range": date_range_label,
                        "site_id": str(payload.site_id) if payload.site_id else None,
                        "site_name": site_name,
                        "user_id": str(target_user.id) if target_user is not None else None,
                        "inspector_name": inspector_name,
                        "inspections_count": len(inspections),
                        "summary": compiled["summary_text"],
                        "findings": compiled["findings_detail"],
                        "rules_evaluated": [
                            {
                                "rule_id": str(r.id),
                                "rule_name": r.name,
                                "policy_ref": r.policy_ref,
                                "severity": r.severity,
                            }
                            for r in rules_by_id.values()
                        ],
                        "detections_overview": compiled["detections_overview"],
                        "media_overview": compiled["media_overview"],
                        "tickets": compiled["tickets_detail"],
                        "recommended_actions": compiled["recommended_actions"],
                    },
                    f,
                    indent=2,
                )
        else:
            target_format = "pdf"
            report_file_name = f"period_report_{payload.period}_{report_uuid}.pdf"
            report_file_path = reports_dir / report_file_name
            export_report_to_pdf(compiled["pdf_payload"], report_file_path)

        file_size = report_file_path.stat().st_size
        from app.services.job_service import JobService

        report = Report(
            id=report_uuid,
            inspection_id=None,
            site_id=payload.site_id,
            period=payload.period,
            format=target_format,
            file_path=str(report_file_path),
            file_size_bytes=file_size,
            summary=compiled["summary_text"],
            generated_by=current_user.id,
        )
        db.add(report)
        db.flush()
        JobService.complete_job(
            db,
            rep_job,
            result_payload={
                "report_id": str(report.id),
                "period": payload.period,
                "format": target_format,
                "file_size_bytes": file_size,
                "inspections": len(inspections),
                "findings": compiled["total_findings"],
                "detections": len(detections),
                "media": len(media_items),
                "tickets": len(tickets),
            },
            stage="period_report_generated",
            commit=False,
        )
        db.commit()
        db.refresh(report)

        resp = ReportResponse.model_validate(report)
        resp.metrics = {
            "period": payload.period,
            "period_label": period_label,
            "date_range": date_range_label,
            "user_id": str(target_user.id) if target_user is not None else None,
            "inspector_name": inspector_name if target_user is not None else None,
            "inspections": len(inspections),
            "findings": compiled["total_findings"],
            "passed": compiled["passed_findings"],
            "failed": compiled["failed_findings"],
            "review": compiled["review_findings"],
            "pass_rate": compiled["pass_rate_val"],
            "rules": len(rules_by_id),
            "detections": len(detections),
            "media": len(media_items),
            "tickets": len(tickets),
        }
        return resp

    @staticmethod
    def verify_report_access(db: Session, report: Report, current_user: User) -> None:
        """Enforce site or company RBAC on single-inspection and multi-site period reports."""
        if report.site_id is not None:
            verify_site_access(report.site_id, current_user, db)
            return
        if report.inspection_id is not None:
            inspection = db.query(Inspection).filter(Inspection.id == report.inspection_id).first()
            if inspection is None:
                raise NotFoundError(message=f"Inspection for report '{report.id}' not found.")
            verify_site_access(inspection.site_id, current_user, db)
            return

        role = (current_user.role or "").strip().lower()
        if role == "super_admin":
            return
        # Creator always retains access to their own period report.
        if report.generated_by is not None and report.generated_by == current_user.id:
            return
        if role not in ("admin", "manager", "supervisor"):
            raise ForbiddenError(
                message="Access denied: you are not authorized to access this compliance report.",
                detail={"report_id": str(report.id), "user_role": current_user.role},
            )
        creator = (
            db.query(User).filter(User.id == report.generated_by).first()
            if report.generated_by is not None
            else None
        )
        caller_company = _resolve_user_company_id(db, current_user)
        creator_company = _resolve_user_company_id(db, creator) if creator is not None else None
        if caller_company is None or creator_company is None or creator_company != caller_company:
            raise ForbiddenError(
                message="Access denied: report belongs to another company.",
                detail={"report_id": str(report.id)},
            )
        if role == "manager" and creator and creator.id in set(get_other_company_manager_ids(db, current_user)):
            raise ForbiddenError(
                message="Access denied: report belongs to another manager.",
                detail={"report_id": str(report.id)},
            )
        target_site_id = report.site_id
        if target_site_id is None and report.inspection_id is not None:
            target_site_id = db.query(Inspection.site_id).filter(Inspection.id == report.inspection_id).scalar()
        if target_site_id is not None:
            verify_site_access(target_site_id, current_user, db)

    @classmethod
    def list_reports(
        cls,
        db: Session,
        *,
        current_user: Optional[User] = None,
        inspection_id: Optional[uuid.UUID] = None,
        site_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[ReportResponse], int]:
        """List generated reports scoped to permitted sites for non-privileged users."""
        query = db.query(Report)
        joined_insp = False
        if current_user is not None and (current_user.role or "").lower() != "super_admin":
            role_low = (current_user.role or "").lower()
            member_site_ids = get_accessible_site_ids(db, current_user) or []
            caller_company = None
            if role_low in ("admin", "manager", "supervisor"):
                caller_company = _resolve_user_company_id(db, current_user)
                if caller_company is None:
                    member_site_ids = []
            query = query.outerjoin(Inspection, Report.inspection_id == Inspection.id)
            joined_insp = True
            conditions = []
            if member_site_ids:
                conditions.append(Report.site_id.in_(member_site_ids))
                conditions.append(Inspection.site_id.in_(member_site_ids))
            # Period reports carry no site/inspection: scope by creator company
            # (both sides non-NULL) or by creator ownership.
            period_cond = and_(
                Report.site_id.is_(None),
                Report.inspection_id.is_(None),
                Report.generated_by == current_user.id,
            )
            conditions.append(period_cond)
            if caller_company is not None:
                same_company_creator_ids = [
                    row[0]
                    for row in db.query(User.id).filter(User.company_id == caller_company).all()
                ]
                if same_company_creator_ids:
                    conditions.append(
                        and_(
                            Report.site_id.is_(None),
                            Report.inspection_id.is_(None),
                            Report.generated_by.in_(same_company_creator_ids),
                        )
                    )
            if role_low == "manager":
                other_mgr_ids = get_other_company_manager_ids(db, current_user)
                team_ids = get_manager_team_user_ids(db, current_user)
                site_filter = (
                    or_(
                        Report.site_id.in_(member_site_ids),
                        Inspection.site_id.in_(member_site_ids),
                    )
                    if member_site_ids
                    else False
                )
                own_or_team = or_(
                    Report.generated_by == current_user.id,
                    Inspection.user_id.in_(team_ids) if team_ids else False,
                )
                period_same_company = (
                    and_(
                        Report.site_id.is_(None),
                        Report.inspection_id.is_(None),
                        Report.generated_by.in_(same_company_creator_ids),
                    )
                    if caller_company is not None and same_company_creator_ids
                    else False
                )
                query = query.filter(
                    or_(own_or_team, site_filter, period_same_company),
                    or_(Report.generated_by.is_(None), Report.generated_by.notin_(other_mgr_ids))
                    if other_mgr_ids
                    else True,
                )
            else:
                query = query.filter(or_(*conditions) if conditions else False)
        if site_id:
            if not joined_insp:
                query = query.outerjoin(Inspection, Report.inspection_id == Inspection.id)
            from sqlalchemy import func

            query = query.filter(func.coalesce(Report.site_id, Inspection.site_id) == site_id)
        if inspection_id:
            query = query.filter(Report.inspection_id == inspection_id)

        total = query.count()
        reports = query.order_by(Report.created_at.desc()).offset(offset).limit(limit).all()
        return [ReportResponse.model_validate(r) for r in reports], total

    @classmethod
    def get_report(
        cls, db: Session, report_id: uuid.UUID, current_user: Optional[User] = None
    ) -> ReportResponse:
        """Fetch report metadata by ID after verifying site/company access."""
        report = db.query(Report).filter(Report.id == report_id).first()
        if not report:
            raise NotFoundError(message=f"Report '{report_id}' not found.")
        if current_user is not None:
            cls.verify_report_access(db, report, current_user)
        return ReportResponse.model_validate(report)

    @classmethod
    def get_cross_site_summary(
        cls,
        db: Session,
        current_user: Optional[User] = None,
        limit_inspections: int = 20,
    ) -> CrossSiteSummaryResponse:
        """Compile a DB-grounded cross-site operations summary across recent inspections."""
        import sys

        repo_root = str(Path(__file__).resolve().parents[3])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from genai.summarisation.cross_site_summary import summarize_inspection_records

        insp_q = db.query(Inspection, Site.name).join(Site, Inspection.site_id == Site.id)
        if current_user is not None and (current_user.role or "").lower() != "super_admin":
            role_low = (current_user.role or "").lower()
            member_site_ids = get_accessible_site_ids(db, current_user) or []
            company_unresolved = (
                role_low in ("admin", "manager", "supervisor")
                and _resolve_user_company_id(db, current_user) is None
            )
            if company_unresolved:
                member_site_ids = []
            if role_low == "manager":
                if company_unresolved:
                    insp_q = insp_q.filter(False)
                else:
                    team_ids = get_manager_team_user_ids(db, current_user)
                    other_mgr_ids = get_other_company_manager_ids(db, current_user)
                    insp_q = insp_q.filter(
                        or_(
                            Inspection.user_id.in_(team_ids) if team_ids else False,
                            Inspection.site_id.in_(member_site_ids) if member_site_ids else False,
                        ),
                        Inspection.user_id.notin_(other_mgr_ids) if other_mgr_ids else True,
                    )
            else:
                insp_q = insp_q.filter(Inspection.site_id.in_(member_site_ids) if member_site_ids else False)

        insp_rows = insp_q.order_by(Inspection.created_at.desc()).limit(limit_inspections).all()
        if not insp_rows:
            return CrossSiteSummaryResponse(success=False, error="No inspections found in database.")

        inspections_data = [
            {
                "id": str(insp.id),
                "created_at": insp.created_at.isoformat() if insp.created_at else "",
                "status": insp.status,
                "site_id": str(insp.site_id),
                "site_name": site_name,
            }
            for insp, site_name in insp_rows
        ]
        insp_ids = [insp.id for insp, _ in insp_rows]
        finding_rows = (
            db.query(Finding, Rule, Site.name)
            .outerjoin(Rule, Finding.rule_id == Rule.id)
            .join(Inspection, Finding.inspection_id == Inspection.id)
            .join(Site, Inspection.site_id == Site.id)
            .filter(Finding.inspection_id.in_(insp_ids))
            .all()
        )
        findings_data = [
            {
                "id": str(f.id),
                "inspection_id": str(f.inspection_id),
                "status": f.status,
                "rule_id": str(f.rule_id) if f.rule_id else None,
                "rule_name": (r.name if r is not None else None) or f.title or "Compliance Check",
                "policy_ref": (r.policy_ref if r is not None else None) or "Site Standard",
                "site_name": site_name,
            }
            for f, r, site_name in finding_rows
        ]
        result = summarize_inspection_records(inspections_data, findings_data)
        return CrossSiteSummaryResponse(**result)
