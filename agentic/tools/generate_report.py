"""
Report generation tool for the SiteSense agent.

Assembles strictly database-grounded inspection reports:
  1. Summary (derived from DB inspection & finding counts)
  2. Per-rule results
  3. Failures with linked evidence (finding_id, media_id/path, evidence_ids)
  4. Extracted document data (from extractions table)
  5. Recommended actions (derived 1-to-1 from real DB failed/review findings & extractions)
Exportable as PDF via PyMuPDF.
"""

from pathlib import Path
import textwrap
from typing import Any, Dict, List
import psycopg2
from psycopg2.extras import RealDictCursor
import fitz  # PyMuPDF

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPORT_OUTPUT_DIR = _PROJECT_ROOT / "storage" / "reports"
REPORT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def build_grounded_recommendations(
    findings_detail: List[Dict[str, Any]],
    document_extractions: List[Dict[str, Any]],
    tickets: List[Dict[str, Any]] | None = None,
) -> List[str]:
    """Build recommended actions derived strictly from real DB failed/review findings and extractions."""
    actions: List[str] = []
    tickets_by_finding = {
        str(t.get("finding_id")): t for t in (tickets or []) if t.get("finding_id")
    }

    for f in findings_detail:
        status_val = str(f.get("status") or "").lower()
        if status_val not in ("fail", "review"):
            continue
        fid = str(f.get("finding_id") or "")
        rule_name = f.get("rule_name") or "Compliance Rule"
        policy_ref = f.get("policy_ref") or "Policy"
        ev = f.get("evidence_ids") or []
        ev_str = ", ".join(str(x) for x in ev) if isinstance(ev, list) else str(ev or "")
        media_ref = f.get("media_id") or f.get("media_path") or ""
        reason = (f.get("reasoning") or f.get("description") or "").strip()

        tck = tickets_by_finding.get(fid)
        tck_note = f" [Ticket: {tck.get('title')} ({tck.get('status')})]" if tck else ""
        ev_note = f" | Evidence: {ev_str or media_ref or 'linked DB finding'}"
        prefix = "Remediate failed rule" if status_val == "fail" else "Verify flagged rule"
        line = f"{prefix} '{rule_name}' ({policy_ref}, Finding {fid[:8]}): {reason or 'Compliance threshold not met.'}{ev_note}{tck_note}"
        actions.append(line)

    pending_exts = [
        e for e in document_extractions if str(e.get("status") or "").lower() == "pending_review"
    ]
    if pending_exts:
        fields_str = ", ".join(
            f"{e.get('field_name')}={e.get('value')} (conf {float(e.get('confidence', 0.0)):.2f})"
            for e in pending_exts[:5]
        )
        actions.append(f"Human review required for {len(pending_exts)} low-confidence extracted document field(s): {fields_str}.")

    if not actions:
        total = len(findings_detail)
        actions.append(
            f"All {total} evaluated compliance rule(s) in the database passed; no remediation actions required."
        )
    return actions


def export_report_to_pdf(report_data: Dict[str, Any], output_path: Path) -> str:
    """Render strictly DB-grounded structured inspection report data into a clean multi-page PDF."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4 format

    c_primary = (0.05, 0.2, 0.45)
    c_dark = (0.1, 0.1, 0.15)
    c_gray = (0.4, 0.45, 0.5)
    c_green = (0.1, 0.55, 0.2)
    c_red = (0.75, 0.1, 0.1)
    c_amber = (0.75, 0.45, 0.05)

    y = 50

    def _ensure_space(needed: int = 36) -> None:
        nonlocal page, y
        if y + needed > 790:
            page = doc.new_page(width=595, height=842)
            y = 50

    def _draw_wrapped(x: float, text_val: str, fontsize: float = 8.5, color=c_dark, width_chars: int = 92, step: float = 12) -> None:
        nonlocal y
        lines = textwrap.wrap(str(text_val or ""), width=width_chars) or [""]
        for ln in lines:
            _ensure_space(int(step + 6))
            page.insert_text(fitz.Point(x, y), ln, fontsize=fontsize, fontname="helv", color=color)
            y += step

    def _section_header(title: str) -> None:
        nonlocal y
        _ensure_space(36)
        y += 6
        page.insert_text(fitz.Point(50, y), title, fontsize=11, fontname="helv", color=c_primary)
        y += 6
        page.draw_line(fitz.Point(50, y), fitz.Point(545, y), color=c_gray, width=0.5)
        y += 16

    # Header
    page.insert_text(fitz.Point(50, y), "SITESENSE OPERATIONS INTELLIGENCE", fontsize=15, fontname="helv", color=c_primary)
    y += 18
    page.insert_text(
        fitz.Point(50, y),
        f"Inspection Compliance Report - {report_data['report_id']}",
        fontsize=10.5,
        fontname="helv",
        color=c_gray,
    )
    y += 12
    page.draw_line(fitz.Point(50, y), fitz.Point(545, y), color=c_gray, width=0.8)
    y += 20

    # Metadata
    page.insert_text(fitz.Point(50, y), f"Site: {report_data.get('site', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    page.insert_text(fitz.Point(320, y), f"Location: {report_data.get('location', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    y += 16
    page.insert_text(fitz.Point(50, y), f"Inspector: {report_data.get('inspector', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    page.insert_text(fitz.Point(320, y), f"Date: {report_data.get('inspection_date', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    y += 22

    # 1. Summary
    summ = report_data["summary"]
    page.draw_rect(fitz.Rect(50, y, 545, y + 36), fill=(0.95, 0.97, 1.0), color=c_primary, width=0.5)
    summary_text = (
        f"Compliance Score: {summ['compliance_score']}  |  "
        f"Total Rules: {summ['total_checks']}  |  "
        f"Passed: {summ['passed']}  |  "
        f"Failed: {summ['failed']}  |  "
        f"Review: {summ['needs_review']}"
    )
    page.insert_text(fitz.Point(60, y + 22), summary_text, fontsize=9.5, fontname="helv", color=c_primary)
    y += 48

    if report_data.get("narrative_summary"):
        _draw_wrapped(50, report_data["narrative_summary"], fontsize=9, color=c_dark, width_chars=96, step=13)
        y += 4

    # 2. Per-Rule Results
    _section_header("1. PER-RULE EVALUATION RESULTS")
    findings_detail = report_data.get("findings_detail", [])
    if not findings_detail:
        _draw_wrapped(55, "No rule findings recorded in database for this inspection.", fontsize=8.5, color=c_gray)
    for f in findings_detail:
        status_str = str(f.get("status", "pass")).upper()
        status_color = c_green if status_str == "PASS" else (c_red if status_str == "FAIL" else c_amber)
        _ensure_space(28)
        page.insert_text(fitz.Point(50, y), f"[{status_str}]", fontsize=8.5, fontname="helv", color=status_color)
        page.insert_text(
            fitz.Point(98, y),
            f"{f.get('rule_name', 'Rule')} ({f.get('policy_ref', 'Policy')}) [ID: {str(f.get('finding_id', ''))[:8]}]",
            fontsize=8.5,
            fontname="helv",
            color=c_dark,
        )
        y += 13
        desc = f.get("reasoning") or f.get("description") or ""
        if desc:
            _draw_wrapped(98, desc, fontsize=8, color=c_gray, width_chars=82, step=11)
        y += 3

    # 3. Failures with Linked Evidence
    _section_header("2. FAILURES WITH LINKED EVIDENCE")
    failures = [f for f in findings_detail if str(f.get("status", "")).lower() == "fail"]
    if not failures:
        _draw_wrapped(55, "No failed findings recorded in database.", fontsize=8.5, color=c_gray)
    else:
        for f in failures:
            ev_ids = f.get("evidence_ids") or []
            ev_text = ", ".join(str(x) for x in ev_ids) if isinstance(ev_ids, list) else str(ev_ids)
            media_txt = f.get("annotated_path") or f.get("media_path") or f.get("media_id") or "N/A"
            _draw_wrapped(
                55,
                f"- Finding {f.get('finding_id')}: {f.get('rule_name')} ({f.get('policy_ref')}) | "
                f"Evidence IDs: [{ev_text}] | Media: {media_txt}",
                fontsize=8.5,
                color=c_red,
                width_chars=90,
                step=12,
            )
            if f.get("reasoning") or f.get("description"):
                _draw_wrapped(68, f"Details: {f.get('reasoning') or f.get('description')}", fontsize=8, color=c_dark, width_chars=86, step=11)

    # 4. Extracted Document Data
    _section_header("3. EXTRACTED DOCUMENT DATA")
    extractions = report_data.get("document_extractions", [])
    if not extractions:
        _draw_wrapped(55, "No structured document extractions linked to this inspection.", fontsize=8.5, color=c_gray)
    else:
        for ex in extractions:
            conf = float(ex.get("confidence", 0.0))
            ex_status = ex.get("status", "recorded")
            _draw_wrapped(
                55,
                f"- {ex.get('field_name')}: {ex.get('value')} (confidence: {conf:.2f}, status: {ex_status})",
                fontsize=8.5,
                color=c_dark,
                width_chars=90,
                step=12,
            )

    # 5. Recommended Actions (Strictly DB-grounded)
    _section_header("4. RECOMMENDED ACTIONS")
    recs = report_data.get("recommended_actions") or build_grounded_recommendations(
        findings_detail, extractions, report_data.get("tickets")
    )
    for idx, act in enumerate(recs, 1):
        _draw_wrapped(55, f"{idx}. {act}", fontsize=8.5, color=c_dark, width_chars=90, step=12)

    doc.save(str(output_path))
    doc.close()
    return str(output_path)


@registry.register(
    name="generate_report",
    description="Generate a strictly database-grounded inspection compliance report (summary, per-rule results, failures with linked evidence, extracted document data, recommended actions), exportable as PDF.",
    parameters={
        "type": "object",
        "properties": {
            "inspection_id": {
                "type": "string",
                "description": "The UUID of the inspection to generate a report for.",
            },
            "export_pdf": {
                "type": "boolean",
                "description": "If true, exports and renders a formal PDF report document.",
            },
        },
        "required": ["inspection_id"],
    },
)
def generate_report(inspection_id: str, export_pdf: bool = True) -> Dict[str, Any]:
    ctx = get_tool_context()
    denial = authorization_error("generate_report", ctx)
    if denial:
        return denial

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    try:
        conn = psycopg2.connect(db_url)
        cur = conn.cursor(cursor_factory=RealDictCursor)

        cur.execute(
            """
            SELECT i.inspection_id AS id, i.site_id AS site_id, i.created_at, i.status,
                   s.name AS site_name,
                   TRIM(BOTH ', ' FROM CONCAT_WS(', ', s.city, s.state, s.country)) AS location,
                   COALESCE(NULLIF(TRIM(CONCAT_WS(' ', u.first_name, u.last_name)), ''), u.email) AS inspector
            FROM inspections i
            JOIN sites s ON i.site_id = s.site_id
            LEFT JOIN users u ON i.user_id = u.user_id
            WHERE i.inspection_id::text = %s;
            """,
            (inspection_id,),
        )
        insp = cur.fetchone()
        if not insp:
            cur.close()
            conn.close()
            return {"success": False, "error": f"Inspection '{inspection_id}' not found."}

        if not ctx.can_access_site(insp.get("site_id")):
            cur.close()
            conn.close()
            return {
                "success": False,
                "authorization_denied": True,
                "error": "Access denied: inspection belongs to a site outside your authorized scope.",
            }

        cur.execute(
            """
            SELECT f.findings_id AS finding_id, f.status, f.severity, f.title,
                   f.description AS reasoning, f.media_id::text AS media_id,
                   f.evidence_reference AS evidence_ids,
                   m.file_path AS media_path,
                   r.rule_name AS rule_name, r.policy_ref, r.description AS rule_description
            FROM findings f
            JOIN rules r ON f.rule_id = r.rules_id
            LEFT JOIN media m ON f.media_id = m.media_id
            WHERE f.inspection_id::text = %s
            ORDER BY f.created_at ASC;
            """,
            (inspection_id,),
        )
        findings = [dict(row) for row in cur.fetchall()]

        cur.execute(
            """
            SELECT e.id::text AS extraction_id, e.media_id::text AS media_id,
                   e.field_name, e.value, e.value_type, e.confidence, e.status
            FROM extractions e
            JOIN media m ON e.media_id = m.media_id
            WHERE m.inspection_id::text = %s
            ORDER BY e.created_at ASC;
            """,
            (inspection_id,),
        )
        extractions = [dict(row) for row in cur.fetchall()]

        cur.execute(
            """
            SELECT t.tickets_id::text AS ticket_id, t.finding_id::text AS finding_id,
                   t.title, t.status, t.priority
            FROM tickets t
            WHERE t.inspection_id::text = %s
            ORDER BY t.created_at ASC;
            """,
            (inspection_id,),
        )
        tickets = [dict(row) for row in cur.fetchall()]

        cur.close()
        conn.close()

        total = len(findings)
        passed = sum(1 for f in findings if f["status"] == "pass")
        failed = sum(1 for f in findings if f["status"] == "fail")
        reviews = sum(1 for f in findings if f["status"] == "review")

        pass_rate = f"{(passed / total * 100):.1f}%" if total > 0 else "N/A"
        report_id = f"REP-{inspection_id[:8].upper()}"

        failures_detail = [f for f in findings if f["status"] == "fail"]
        recommended_actions = build_grounded_recommendations(findings, extractions, tickets)

        report_payload = {
            "success": True,
            "report_id": report_id,
            "site": insp["site_name"],
            "location": insp["location"] or "N/A",
            "inspector": insp["inspector"] or "Certified Lead Auditor",
            "inspection_date": str(insp["created_at"])[:19],
            "summary": {
                "total_checks": total,
                "passed": passed,
                "failed": failed,
                "needs_review": reviews,
                "compliance_score": pass_rate,
            },
            "findings_detail": findings,
            "failures_detail": failures_detail,
            "document_extractions": extractions,
            "tickets": tickets,
            "recommended_actions": recommended_actions,
        }

        if export_pdf:
            pdf_filename = f"{report_id}.pdf"
            pdf_path = REPORT_OUTPUT_DIR / pdf_filename
            export_report_to_pdf(report_payload, pdf_path)
            report_payload["pdf_path"] = str(pdf_path)
            report_payload["download_url"] = f"/api/v1/reports/files/{pdf_filename}"

        return report_payload

    except Exception as e:
        return {"success": False, "error": str(e)}
