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

import io
import os
from pathlib import Path
import textwrap
from typing import Any, Dict, List, Optional
import uuid
import psycopg2
from psycopg2.extras import RealDictCursor
import fitz  # PyMuPDF
from PIL import Image, ImageOps

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url
from agentic.tracing_bridge import trace_span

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


def _resolve_evidence_image_bytes(entry: Dict[str, Any]) -> Optional[bytes]:
    """Resolve and normalize an evidence image path/stream into valid JPEG/PNG bytes for PDF embedding."""
    raw_bytes = entry.get("image_bytes")
    if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                norm = ImageOps.exif_transpose(img).convert("RGB")
                out = io.BytesIO()
                norm.save(out, format="JPEG", quality=88)
                return out.getvalue()
        except Exception:
            return None

    candidate_paths: List[Path] = []
    for key in ("local_path", "annotated_path", "media_path", "file_path", "path"):
        val = entry.get(key)
        if not val:
            continue
        p = Path(str(val))
        candidate_paths.append(p)
        if not p.is_absolute():
            rel_str = str(val).lstrip("/\\")
            env_media_root = os.getenv("MEDIA_STORAGE_PATH")
            roots = [
                Path(env_media_root) if env_media_root else None,
                _PROJECT_ROOT / "media_storage",
                _PROJECT_ROOT / "backend" / "media_storage",
                _PROJECT_ROOT / "storage",
                _PROJECT_ROOT,
            ]
            for root in roots:
                if root is not None:
                    candidate_paths.append(root / rel_str)

    for cand in candidate_paths:
        try:
            if cand.is_file():
                with Image.open(cand) as img:
                    norm = ImageOps.exif_transpose(img).convert("RGB")
                    out = io.BytesIO()
                    norm.save(out, format="JPEG", quality=88)
                    return out.getvalue()
        except Exception:
            continue
    return None


def export_report_to_pdf(report_data: Dict[str, Any], output_path: Path) -> str:
    """Render strictly DB-grounded structured inspection report data with embedded evidence images into a multi-page PDF."""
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
        if y + needed > 785:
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

    # Top brand header banner
    page.draw_rect(fitz.Rect(50, 34, 545, 76), fill=c_primary, color=c_primary)
    page.insert_text(fitz.Point(62, 54), "SITESENSE OPERATIONS INTELLIGENCE", fontsize=14, fontname="helv", color=(1, 1, 1))
    page.insert_text(
        fitz.Point(62, 69),
        f"Inspection Compliance Report - {report_data['report_id']}",
        fontsize=9.5,
        fontname="helv",
        color=(0.86, 0.92, 1.0),
    )
    y = 94

    # Metadata
    page.insert_text(fitz.Point(50, y), f"Site: {report_data.get('site', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    page.insert_text(fitz.Point(320, y), f"Location: {report_data.get('location', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    y += 16
    page.insert_text(fitz.Point(50, y), f"Inspector: {report_data.get('inspector', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    page.insert_text(fitz.Point(320, y), f"Date: {report_data.get('inspection_date', 'N/A')}", fontsize=9.5, fontname="helv", color=c_dark)
    if report_data.get("period_label"):
        y += 15
        page.insert_text(
            fitz.Point(50, y),
            f"Reporting Window: {report_data.get('period_label')} ({report_data.get('date_range_label', '')})",
            fontsize=9.0,
            fontname="helv",
            color=c_primary,
        )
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

    # 6. Embedded Visual Evidence Photographs & Annotated Frames
    candidate_images: List[Dict[str, Any]] = list(report_data.get("evidence_images") or [])
    seen_img_paths = {
        str(item.get("annotated_path") or item.get("media_path") or item.get("file_path") or item.get("local_path") or "")
        for item in candidate_images
    }
    for f in findings_detail:
        p_val = f.get("annotated_path") or f.get("media_path")
        if p_val and str(p_val) not in seen_img_paths:
            seen_img_paths.add(str(p_val))
            candidate_images.append({
                "media_id": f.get("media_id"),
                "filename": Path(str(p_val)).name,
                "annotated_path": f.get("annotated_path"),
                "media_path": f.get("media_path"),
                "caption": f"{f.get('rule_name', 'Finding Evidence')} ({str(f.get('status', '')).upper()})",
                "is_annotated": bool(f.get("annotated_path")),
            })

    embedded_entries = []
    for item in candidate_images:
        img_bytes = _resolve_evidence_image_bytes(item)
        if img_bytes:
            embedded_entries.append({**item, "resolved_bytes": img_bytes})

    _section_header("5. EVIDENCE PHOTOGRAPHS & ANNOTATED FRAMES")
    if not embedded_entries:
        _draw_wrapped(
            55,
            "No local evidence image files available to embed for this inspection.",
            fontsize=8.5,
            color=c_gray,
        )
    else:
        for idx, item in enumerate(embedded_entries, 1):
            card_height = 205
            _ensure_space(card_height + 16)
            box_top = y
            box_rect = fitz.Rect(50, box_top, 545, box_top + card_height)
            page.draw_rect(box_rect, fill=(0.985, 0.99, 0.995), color=(0.82, 0.85, 0.9), width=0.7)

            tag = "ANNOTATED" if item.get("is_annotated") else "EVIDENCE"
            fname = str(item.get("filename") or f"evidence_{idx}.jpg")
            cap = str(item.get("caption") or item.get("rule_name") or "Captured site inspection media")
            mid_short = str(item.get("media_id") or "")[:8]
            header_line = f"Exhibit #{idx} [{tag}] - {fname}" + (f" (Media ID: {mid_short})" if mid_short else "")
            page.insert_text(fitz.Point(60, box_top + 16), header_line[:90], fontsize=9, fontname="helv", color=c_primary)
            page.insert_text(fitz.Point(60, box_top + 29), cap[:95], fontsize=8, fontname="helv", color=c_gray)

            img_rect = fitz.Rect(60, box_top + 36, 535, box_top + card_height - 10)
            page.insert_image(img_rect, stream=item["resolved_bytes"], keep_proportion=True)
            y = box_top + card_height + 14

    # 7. Detections Summary & Media Inventory (included whenever detection/media metrics are supplied)
    det_section = report_data.get("detections_overview")
    media_overview = report_data.get("media_overview")
    if det_section or media_overview:
        _section_header("6. DETECTIONS SUMMARY & MEDIA INVENTORY")
        if det_section:
            total_dets = int(det_section.get("total_detections", 0))
            class_counts = det_section.get("class_counts") or {}
            cls_txt = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in class_counts.items()) or "None"
            zones_txt = ", ".join(det_section.get("zones") or []) or "N/A"
            _draw_wrapped(
                55,
                f"Total CV Detections: {total_dets} | Classes: {cls_txt} | Zones: {zones_txt}",
                fontsize=8.5,
                color=c_dark,
                width_chars=92,
                step=12,
            )
            for ds in (det_section.get("media_summaries") or [])[:12]:
                _draw_wrapped(62, f"- {ds}", fontsize=8, color=c_gray, width_chars=88, step=11)
        if media_overview:
            total_media = int(media_overview.get("total_media", 0))
            by_type = media_overview.get("by_type") or {}
            by_src = media_overview.get("by_source") or {}
            type_txt = ", ".join(f"{k}: {v}" for k, v in by_type.items()) or "None"
            src_txt = ", ".join(f"{k}: {v}" for k, v in by_src.items()) or "None"
            _draw_wrapped(
                55,
                f"Total Media Files: {total_media} | By Type: {type_txt} | By Source: {src_txt}",
                fontsize=8.5,
                color=c_dark,
                width_chars=92,
                step=12,
            )

    # 8. Remediation Tickets
    tickets_list = report_data.get("tickets") or []
    if tickets_list or report_data.get("period_label"):
        _section_header("7. REMEDIATION TICKETS")
        if not tickets_list:
            _draw_wrapped(55, "No remediation tickets recorded for this reporting scope.", fontsize=8.5, color=c_gray)
        else:
            for tck in tickets_list[:25]:
                t_status = str(tck.get("status") or "proposed").upper()
                t_prio = str(tck.get("priority") or "medium").upper()
                t_title = str(tck.get("title") or "Ticket")
                f_ref = str(tck.get("finding_id") or "")[:8]
                _draw_wrapped(
                    55,
                    f"- [{t_status} | {t_prio}] {t_title}" + (f" (Finding: {f_ref})" if f_ref else ""),
                    fontsize=8.5,
                    color=c_dark,
                    width_chars=90,
                    step=12,
                )

    # Consistent professional page footer on every page
    total_pages = len(doc)
    for page_idx, pg in enumerate(doc, 1):
        pg.draw_line(fitz.Point(50, 804), fitz.Point(545, 804), color=(0.85, 0.87, 0.9), width=0.5)
        pg.insert_text(
            fitz.Point(50, 818),
            f"SiteSense Operations Intelligence  |  External Audit Deliverable ({report_data['report_id']})",
            fontsize=7.5,
            fontname="helv",
            color=c_gray,
        )
        pg.insert_text(
            fitz.Point(485, 818),
            f"Page {page_idx} of {total_pages}",
            fontsize=7.5,
            fontname="helv",
            color=c_gray,
        )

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

    conn = None
    cur = None
    try:
        with trace_span(
            "report",
            "report.generate_inspection_pdf",
            {"inspection_ref": str(inspection_id)[:64], "export_pdf": bool(export_pdf)},
        ) as rep_span:
            conn = psycopg2.connect(db_url)
            cur = conn.cursor(cursor_factory=RealDictCursor)

            raw_ref = str(inspection_id or "").strip()
            base_select = """
                SELECT i.inspection_id AS id, i.site_id AS site_id, i.created_at, i.status,
                       s.name AS site_name, s.company_id::text AS site_company_id,
                       TRIM(BOTH ', ' FROM CONCAT_WS(', ', s.city, s.state, s.country)) AS location,
                       COALESCE(NULLIF(TRIM(CONCAT_WS(' ', u.first_name, u.last_name)), ''), u.email) AS inspector
                FROM inspections i
                JOIN sites s ON i.site_id = s.site_id
                LEFT JOIN users u ON i.user_id = u.user_id
            """
            company_clause = ""
            company_params: List[Any] = []
            if ctx.company_id and ctx.role != "super_admin":
                company_clause = "s.company_id::text = %s"
                company_params = [str(ctx.company_id)]

            if raw_ref.lower() in ("latest", "recent", "last"):
                where_parts: List[str] = list([company_clause] if company_clause else [])
                q_params: List[Any] = list(company_params)
                if not ctx.all_sites and ctx.site_ids:
                    where_parts.append("i.site_id::text = ANY(%s)")
                    q_params.append(list(ctx.site_ids))
                where_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ""
                cur.execute(f"{base_select}{where_sql} ORDER BY i.created_at DESC LIMIT 1;", tuple(q_params))
                insp = cur.fetchone()
            else:
                cur.execute(f"{base_select} WHERE i.inspection_id::text = %s;", (raw_ref,))
                insp = cur.fetchone()
                if not insp and len(raw_ref) >= 4:
                    prefix_where = "(i.inspection_id::text ILIKE %s OR s.name ILIKE %s)"
                    prefix_params: List[Any] = [f"{raw_ref}%", f"%{raw_ref}%"]
                    if company_clause:
                        prefix_where = f"{company_clause} AND {prefix_where}"
                        prefix_params = [*company_params, *prefix_params]
                    cur.execute(
                        f"{base_select} WHERE {prefix_where} ORDER BY i.created_at DESC LIMIT 1;",
                        tuple(prefix_params),
                    )
                    insp = cur.fetchone()

            if not insp:
                return {"success": False, "error": f"Inspection '{inspection_id}' not found."}

            insp_company_id = insp.get("site_company_id")
            if (
                ctx.company_id
                and ctx.role != "super_admin"
                and (not insp_company_id or str(insp_company_id).strip() != str(ctx.company_id).strip())
            ):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: inspection belongs to a company outside your authorized scope.",
                }

            if not ctx.can_access_site(insp.get("site_id"), site_company_id=insp_company_id):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: inspection belongs to a site outside your authorized scope.",
                }

            resolved_inspection_id = str(insp["id"])

            cur.execute(
                """
                SELECT f.findings_id AS finding_id, f.status, f.severity, f.title,
                       f.description AS reasoning, f.media_id::text AS media_id,
                       f.evidence_reference AS evidence_ids,
                       m.file_path AS media_path,
                       COALESCE(r.rule_name, f.title, 'Compliance Check') AS rule_name,
                       COALESCE(r.policy_ref, 'Site Standard') AS policy_ref,
                       r.description AS rule_description
                FROM findings f
                LEFT JOIN rules r ON f.rule_id = r.rules_id
                LEFT JOIN media m ON f.media_id = m.media_id
                WHERE f.inspection_id::text = %s
                ORDER BY f.created_at ASC;
                """,
                (resolved_inspection_id,),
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
                (resolved_inspection_id,),
            )
            extractions = [dict(row) for row in cur.fetchall()]

            cur.execute(
                """
                SELECT m.media_id::text AS media_id,
                       COALESCE(m.metadata->>'filename', 'evidence.jpg') AS filename,
                       m.file_path AS media_path,
                       COALESCE(m.annotated_path, m.metadata->>'annotated_path') AS annotated_path,
                       m.media_type
                FROM media m
                WHERE m.inspection_id::text = %s
                  AND LOWER(COALESCE(m.media_type, 'image')) IN ('image', 'photo')
                ORDER BY m.created_at ASC;
                """,
                (resolved_inspection_id,),
            )
            evidence_images = [
                {
                    "media_id": str(row.get("media_id") or ""),
                    "filename": row.get("filename") or Path(str(row.get("annotated_path") or row.get("media_path") or "evidence.jpg")).name,
                    "media_path": row.get("media_path"),
                    "annotated_path": row.get("annotated_path"),
                    "is_annotated": bool(row.get("annotated_path")),
                    "caption": "Inspection photographic evidence",
                }
                for row in (cur.fetchall() or [])
            ]

            try:
                cur.execute(
                    """
                    SELECT t.tickets_id::text AS ticket_id, t.finding_id::text AS finding_id,
                           t.title, t.status, t.priority
                    FROM tickets t
                    WHERE t.inspection_id::text = %s
                    ORDER BY t.created_at ASC;
                    """,
                    (resolved_inspection_id,),
                )
                tickets = [dict(row) for row in cur.fetchall()]
            except Exception:
                try:
                    conn.rollback()
                    cur.execute(
                        """
                        SELECT t.ticket_id::text AS ticket_id, t.findings_id::text AS finding_id,
                               t.title, t.status, 'medium' AS priority
                        FROM ticket t
                        WHERE t.inspection_id::text = %s
                        ORDER BY t.created_at ASC;
                        """,
                        (resolved_inspection_id,),
                    )
                    tickets = [dict(row) for row in cur.fetchall()]
                except Exception:
                    tickets = []

            total = len(findings)
            passed = sum(1 for f in findings if f["status"] == "pass")
            failed = sum(1 for f in findings if f["status"] == "fail")
            reviews = sum(1 for f in findings if f["status"] == "review")

            pass_rate = f"{(passed / total * 100):.1f}%" if total > 0 else "N/A"
            report_id = f"REP-{resolved_inspection_id[:8].upper()}"

            failures_detail = [f for f in findings if f["status"] == "fail"]
            recommended_actions = build_grounded_recommendations(findings, extractions, tickets)

            pdf_path_str = None
            download_url = None
            if export_pdf:
                pdf_filename = f"{report_id}.pdf"
                pdf_path = REPORT_OUTPUT_DIR / pdf_filename
                pdf_path_str = str(pdf_path)
                download_url = f"/api/v1/reports/files/{pdf_filename}"

            summary_block = {
                "total_checks": total,
                "passed": passed,
                "failed": failed,
                "needs_review": reviews,
                "compliance_score": pass_rate,
            }

            # Keep report_id & document location fields first so agent observation truncation never clips them
            raw_insp_created = insp["created_at"]
            if hasattr(raw_insp_created, "strftime"):
                insp_date_str = raw_insp_created.strftime("%d-%m-%Y %H:%M:%S")
            else:
                insp_date_str = str(raw_insp_created)[:19]
            report_payload: Dict[str, Any] = {
                "success": True,
                "report_id": report_id,
                "inspection_id": resolved_inspection_id,
                "site": insp["site_name"],
                "location": insp["location"] or "N/A",
                "inspector": insp["inspector"] or "Certified Lead Auditor",
                "inspection_date": insp_date_str,
                "download_url": download_url,
                "pdf_path": pdf_path_str,
                "document_location": download_url or pdf_path_str,
                "summary": summary_block,
                "recommended_actions": recommended_actions,
                "findings_detail": findings,
                "failures_detail": failures_detail,
                "document_extractions": extractions,
                "tickets": tickets,
                "evidence_images": evidence_images,
            }

            if export_pdf and pdf_path_str:
                export_report_to_pdf(report_payload, Path(pdf_path_str))
                try:
                    file_bytes = Path(pdf_path_str).stat().st_size
                    rep_summary_text = (
                        f"Agent-generated inspection report {report_id} for {insp['site_name']}. "
                        f"{passed}/{total} checks passed ({failed} failed, pass rate: {pass_rate})."
                    )
                    cur.execute(
                        """
                        INSERT INTO reports (reports_id, inspection_id, format, file_path, file_size_bytes, summary, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP);
                        """,
                        (str(uuid.uuid4()), resolved_inspection_id, "pdf", pdf_path_str, file_bytes, rep_summary_text),
                    )
                    conn.commit()
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass

            if rep_span is not None:
                rep_span.set_attribute("report_id", report_id)
                rep_span.set_attribute("total_checks", total)
                rep_span.set_attribute("failed_checks", failed)
            return report_payload

    except Exception as e:
        return {"success": False, "error": str(e)}
    finally:
        if cur is not None:
            try:
                cur.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


@registry.register(
    name="summarize_cross_site",
    description="Summarise recurring rule failures, site failure trends, and worst-trending facilities across recent inspections directly from database records (Feature 3.8).",
    parameters={
        "type": "object",
        "properties": {
            "limit_inspections": {
                "type": "integer",
                "minimum": 1,
                "maximum": 200,
                "description": "Number of latest inspections to analyse across sites (default 20)."
            }
        }
    }
)
def summarize_cross_site(limit_inspections: int = 20) -> Dict[str, Any]:
    """Return strictly database-grounded cross-site operations summary across recent inspections."""
    ctx = get_tool_context()
    denial = authorization_error("summarize_cross_site", ctx)
    if denial:
        return denial

    from genai.summarisation.cross_site_summary import generate_cross_site_summary

    company_id = str(ctx.company_id) if (ctx and ctx.company_id and ctx.role != "super_admin") else None
    site_ids = sorted(ctx.site_ids) if (ctx and not ctx.all_sites) else None
    if site_ids is not None and not site_ids:
        return {"success": False, "error": "No accessible sites found for your account."}
    if company_id is None and site_ids is None:
        return generate_cross_site_summary(limit_inspections=int(limit_inspections))
    return generate_cross_site_summary(
        limit_inspections=int(limit_inspections),
        site_ids=site_ids,
        company_id=company_id,
    )
