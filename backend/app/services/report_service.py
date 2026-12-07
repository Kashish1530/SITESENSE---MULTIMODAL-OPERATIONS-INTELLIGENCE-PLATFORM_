import html
import json
import os
from pathlib import Path
from typing import List, Optional, Tuple
import uuid
from sqlalchemy.orm import Session
from app.api.deps import verify_site_access
from app.config.settings import get_settings
from app.core.exceptions import NotFoundError
from app.models.agent_review import Ticket
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.system import Report
from app.models.users_sites import Site, SiteMembership, User
from app.schemas.reports import ReportGenerateRequest, ReportResponse

settings = get_settings()


class ReportService:
    """Service handling inspection report compilation, storage, and retrieval."""

    @classmethod
    def generate_report(
        cls, db: Session, current_user: User, payload: ReportGenerateRequest
    ) -> ReportResponse:
        """Generate a strictly database-grounded inspection compliance report."""
        inspection = db.query(Inspection).filter(Inspection.id == payload.inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection '{payload.inspection_id}' not found.")

        verify_site_access(inspection.site_id, current_user, db)

        findings = db.query(Finding).filter(Finding.inspection_id == payload.inspection_id).all()
        total_findings = len(findings)
        passed_findings = sum(1 for f in findings if f.status == "pass")
        failed_findings = sum(1 for f in findings if f.status == "fail")
        review_findings = sum(1 for f in findings if f.status == "review")

        pass_rate_val = (
            f"{inspection.pass_rate:.1f}%"
            if inspection.pass_rate is not None
            else (f"{(passed_findings / total_findings * 100):.1f}%" if total_findings > 0 else "100.0%")
        )

        summary_text = payload.summary or (
            f"Inspection Report for SiteSense ID {inspection.id}. "
            f"Evaluated {total_findings} compliance points: {passed_findings} passed, {failed_findings} failed. "
            f"Pass rate: {pass_rate_val}."
        )

        # Prepare report storage directory
        reports_dir = Path(settings.MEDIA_STORAGE_PATH) / "reports"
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
        media_by_id = {m.id: m for m in (inspection.media_items or [])}
        media_ids = list(media_by_id.keys())
        extraction_rows = (
            db.query(Extraction).filter(Extraction.media_id.in_(media_ids)).all()
            if media_ids
            else []
        )
        ticket_rows = (
            db.query(Ticket).filter(Ticket.inspection_id == inspection.id).all()
        )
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
            for ext in extraction_rows
        ]
        tickets_detail = [
            {
                "ticket_id": str(t.id),
                "finding_id": str(t.finding_id) if t.finding_id else None,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
            }
            for t in ticket_rows
        ]

        findings_detail = []
        for f in findings:
            rule = rules_by_id.get(f.rule_id)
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
                "annotated_path": src_meta.get("annotated_path"),
                "site_id": str(src_media.site_id) if (src_media and src_media.site_id) else str(inspection.site_id),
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
                "rule_name": rule.name if rule else "Compliance Rule",
                "policy_ref": rule.policy_ref if rule else "Policy",
                "reasoning": f.reasoning or "",
                "description": f.reasoning or (rule.description if rule else "") or "",
            })

        import sys
        root_dir = Path(__file__).resolve().parent.parent.parent.parent
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        from agentic.tools.generate_report import (
            build_grounded_recommendations,
            export_report_to_pdf,
        )

        failures_detail = [item for item in findings_detail if item["status"] == "fail"]
        recommended_actions = build_grounded_recommendations(
            findings_detail, document_extractions, tickets_detail
        )

        if target_format == "pdf":
            report_file_name = f"report_{inspection.id}.pdf"
            report_file_path = reports_dir / report_file_name
            pdf_payload = {
                "report_id": report_code,
                "site": site_name,
                "location": site_location,
                "inspector": inspector_name,
                "inspection_date": str(inspection.created_at)[:19] if inspection.created_at else "N/A",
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
            }
            export_report_to_pdf(pdf_payload, report_file_path)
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
                "document_extractions": document_extractions,
                "tickets": tickets_detail,
                "recommended_actions": recommended_actions,
                "generated_by": str(current_user.id),
            }
            with open(report_file_path, "w", encoding="utf-8") as f:
                json.dump(report_content, f, indent=2)

        file_size = report_file_path.stat().st_size

        report = Report(
            inspection_id=payload.inspection_id,
            format=target_format,
            file_path=str(report_file_path),
            file_size_bytes=file_size,
            summary=summary_text,
            generated_by=current_user.id,
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return ReportResponse.model_validate(report)

    @classmethod
    def list_reports(
        cls,
        db: Session,
        *,
        current_user: Optional[User] = None,
        inspection_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[ReportResponse], int]:
        """List generated reports scoped to permitted sites for non-privileged users."""
        query = db.query(Report)
        if current_user is not None and (current_user.role or "").lower() not in ("admin", "manager", "supervisor"):
            member_site_ids = [
                row[0]
                for row in db.query(SiteMembership.site_id)
                .filter(SiteMembership.user_id == current_user.id)
                .all()
            ]
            query = query.join(Inspection, Report.inspection_id == Inspection.id).filter(
                Inspection.site_id.in_(member_site_ids) if member_site_ids else False
            )
        if inspection_id:
            query = query.filter(Report.inspection_id == inspection_id)

        total = query.count()
        reports = query.order_by(Report.created_at.desc()).offset(offset).limit(limit).all()
        return [ReportResponse.model_validate(r) for r in reports], total

    @classmethod
    def get_report(
        cls, db: Session, report_id: uuid.UUID, current_user: Optional[User] = None
    ) -> ReportResponse:
        """Fetch report metadata by ID after verifying site access."""
        report = db.query(Report).filter(Report.id == report_id).first()
        if not report:
            raise NotFoundError(message=f"Report '{report_id}' not found.")
        if current_user is not None and report.inspection_id is not None:
            from app.api.deps import verify_site_access

            inspection = db.query(Inspection).filter(Inspection.id == report.inspection_id).first()
            if inspection is not None:
                verify_site_access(inspection.site_id, current_user, db)
        return ReportResponse.model_validate(report)
