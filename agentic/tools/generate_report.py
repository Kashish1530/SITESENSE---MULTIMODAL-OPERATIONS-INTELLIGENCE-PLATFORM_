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
import json
import os
from pathlib import Path
import re
import textwrap
from typing import Any, Dict, List, Optional
import unicodedata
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

    preview_b64 = (
        entry.get("_preview_b64")
        or entry.get("annotated_preview_jpeg_b64")
        or entry.get("inline_preview_jpeg_b64")
    )
    if isinstance(preview_b64, str) and preview_b64.strip():
        try:
            import base64

            b64_clean = preview_b64.split(",", 1)[1] if "," in preview_b64 else preview_b64
            decoded = base64.b64decode(b64_clean)
            with Image.open(io.BytesIO(decoded)) as img:
                norm = ImageOps.exif_transpose(img).convert("RGB")
                out = io.BytesIO()
                norm.save(out, format="JPEG", quality=88)
                return out.getvalue()
        except Exception:
            pass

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

    # MinIO fallback when local disk copy is absent (try both prefixed & raw object keys)
    try:
        from app.services.storage_service import storage_service

        minio_client = storage_service._get_minio_client()
        if minio_client is not None:
            tried_keys: set[str] = set()
            for key in (
                "annotated_storage_key",
                "annotated_path",
                "storage_key",
                "media_path",
                "file_path",
                "path",
            ):
                val = entry.get(key)
                if not val:
                    continue
                val_str = str(val).strip()
                clean_raw = val_str.replace("\\", "/").lstrip("/")
                for obj_key in (storage_service._to_minio_key(val_str), clean_raw):
                    if not obj_key or obj_key in tried_keys:
                        continue
                    tried_keys.add(obj_key)
                    try:
                        resp = minio_client.get_object(storage_service.minio_bucket, obj_key)
                        data = resp.read()
                        resp.close()
                        resp.release_conn()
                        if data:
                            with Image.open(io.BytesIO(data)) as img:
                                norm = ImageOps.exif_transpose(img).convert("RGB")
                                out = io.BytesIO()
                                norm.save(out, format="JPEG", quality=88)
                                return out.getvalue()
                    except Exception:
                        continue
    except Exception:
        pass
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
            for media in (media_overview.get("items") or [])[:20]:
                media_kind = str(media.get("type") or "media").upper()
                filename = str(media.get("filename") or "uploaded media")
                media_id = str(media.get("media_id") or "")[:8]
                uploaded = str(media.get("uploaded_at") or "upload time unavailable")
                _draw_wrapped(
                    62,
                    f"- [{media_kind}] {filename} (Media ID: {media_id}; uploaded: {uploaded})",
                    fontsize=7.5,
                    color=c_gray,
                    width_chars=100,
                    step=10,
                )
            remaining_media = max(0, len(media_overview.get("items") or []) - 20)
            if remaining_media:
                _draw_wrapped(62, f"- {remaining_media} additional media file(s) listed in the JSON report.", fontsize=7.5, color=c_gray)
            for video in (media_overview.get("video_evidence") or [])[:20]:
                video_dets = video.get("detections") or []
                if video_dets:
                    det_labels = []
                    for det in video_dets[:5]:
                        timestamp = det.get("timestamp_seconds")
                        when = f" at {float(timestamp):.1f}s" if timestamp is not None else ""
                        det_labels.append(f"{str(det.get('class_name') or 'object').replace('_', ' ')} ({float(det.get('confidence') or 0.0):.0%}){when}")
                    description = "; ".join(det_labels)
                else:
                    description = "No CV detections recorded"
                _draw_wrapped(
                    62,
                    f"Video evidence {video.get('filename') or 'video'}: {len(video_dets)} detection(s) — {description}",
                    fontsize=7.5,
                    color=c_gray,
                    width_chars=100,
                    step=10,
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
                insp_code_match = re.match(r"^INSP[-_ ]?0*(\d+)$", raw_ref, re.IGNORECASE)
                if insp_code_match:
                    serial_num = int(insp_code_match.group(1))
                    code_where = "i.serial_no = %s"
                    code_params: List[Any] = [serial_num]
                    if company_clause:
                        code_where = f"{company_clause} AND {code_where}"
                        code_params = [*company_params, *code_params]
                    cur.execute(f"{base_select} WHERE {code_where} ORDER BY i.created_at DESC LIMIT 1;", tuple(code_params))
                    insp = cur.fetchone()
                else:
                    insp = None

                if not insp:
                    cur.execute(f"{base_select} WHERE i.inspection_id::text = %s;", (raw_ref,))
                    insp = cur.fetchone()
                if not insp and len(raw_ref) >= 4:
                    prefix_where = "(i.inspection_id::text ILIKE %s OR s.name ILIKE %s OR i.summary ILIKE %s)"
                    prefix_params: List[Any] = [f"{raw_ref}%", f"%{raw_ref}%", f"%{raw_ref}%"]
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
                       COALESCE(NULLIF(m.file_name, ''), m.metadata->>'filename', 'evidence.jpg') AS filename,
                       m.file_path AS media_path,
                       m.metadata->>'annotated_path' AS annotated_path,
                       COALESCE(
                           NULLIF(m.metadata->>'annotated_preview_jpeg_b64', ''),
                           m.metadata->>'inline_preview_jpeg_b64'
                       ) AS preview_b64,
                       m.media_type
                FROM media m
                WHERE m.inspection_id::text = %s
                  AND m.is_active IS TRUE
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
                    **({"_preview_b64": row["preview_b64"]} if row.get("preview_b64") else {}),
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
            resolved_site_id_str = str(insp["site_id"]) if insp.get("site_id") else None
            report_payload: Dict[str, Any] = {
                "success": True,
                "report_id": report_id,
                "inspection_id": resolved_inspection_id,
                "site_id": resolved_site_id_str,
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
                    gen_by_uuid = None
                    if ctx and ctx.user_id:
                        try:
                            gen_by_uuid = str(uuid.UUID(str(ctx.user_id)))
                        except (ValueError, TypeError):
                            gen_by_uuid = None
                    ev_meta_json = json.dumps({
                        "file_size_bytes": file_bytes,
                        "download_url": download_url,
                        "evidence_count": len(evidence_images),
                        "findings_count": total,
                    })
                    cur.execute(
                        """
                        INSERT INTO reports (reports_id, inspection_id, site_id, report_type, file_path, status, summary, evidence, generated_by, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, CURRENT_TIMESTAMP);
                        """,
                        (
                            str(uuid.uuid4()),
                            resolved_inspection_id,
                            resolved_site_id_str,
                            "pdf",
                            pdf_path_str,
                            "completed",
                            rep_summary_text,
                            ev_meta_json,
                            gen_by_uuid,
                        ),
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


def evaluate_detection_eligibility(
    detection: Any,
    media: Any,
    finding: Any = None,
    *,
    min_confidence: float = 0.0,
    only_violations: bool = False,
) -> Dict[str, Any]:
    """Determine whether a detection is eligible for per-detection agent report generation."""
    if detection is None:
        return {"eligible": False, "reason": "Detection record not found."}
    if media is None:
        return {"eligible": False, "reason": "No source media linked to detection."}

    mtype = str(getattr(media, "type", None) or getattr(media, "media_type", None) or "").lower()
    has_visual = mtype in ("image", "photo", "video") and bool(
        getattr(media, "path", None) or getattr(media, "annotated_path", None)
    )
    if not has_visual:
        return {
            "eligible": False,
            "reason": f"Detection media type '{mtype or 'unknown'}' has no renderable visual evidence.",
        }

    conf = float(getattr(detection, "confidence", 0.0) or 0.0)
    if conf < float(min_confidence or 0.0):
        return {
            "eligible": False,
            "reason": f"Detection confidence {conf:.2f} is below minimum threshold {min_confidence:.2f}.",
        }

    if only_violations:
        f_status = str(getattr(finding, "status", "") or "").lower() if finding is not None else ""
        if f_status not in ("fail", "review"):
            return {
                "eligible": False,
                "reason": "Detection is not linked to a fail/review compliance finding.",
            }

    return {"eligible": True, "reason": None}


def export_detection_report_to_pdf(report_data: Dict[str, Any], output_path: Path) -> str:
    """Render a polished, paginated per-detection report with evidence and policy context."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page_width, page_height = 595.0, 842.0
    margin, content_width = 44.0, 507.0
    colors = {
        "navy": (0.08, 0.14, 0.28),
        "blue": (0.20, 0.31, 0.88),
        "ink": (0.12, 0.16, 0.24),
        "muted": (0.39, 0.44, 0.53),
        "line": (0.87, 0.89, 0.93),
        "pale": (0.96, 0.97, 0.99),
        "white": (1.0, 1.0, 1.0),
        "green": (0.08, 0.48, 0.34),
        "green_bg": (0.90, 0.97, 0.93),
        "red": (0.72, 0.20, 0.18),
        "red_bg": (1.0, 0.93, 0.92),
        "amber": (0.66, 0.40, 0.05),
        "amber_bg": (1.0, 0.97, 0.88),
    }
    status = str(report_data.get("compliance_status") or "UNLINKED").upper()
    status_color = colors["green"] if status == "PASS" else colors["red"] if status == "FAIL" else colors["amber"]
    status_bg = colors["green_bg"] if status == "PASS" else colors["red_bg"] if status == "FAIL" else colors["amber_bg"]
    y = 0.0
    page = None

    def _plain(value: Any) -> str:
        text = str(value or "")
        text = text.replace("\u00a0", " ").replace("\u2022", "- ").replace("\u2013", "-").replace("\u2014", "-")
        text = text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
        text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
        text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
        text = text.replace("---", "\n")
        text = re.sub(r"#{1,6}\s*", "", text)
        text = re.sub(r"\*{1,3}|`", "", text)
        text = re.sub(r"^\s*[-*+]\s+", "- ", text, flags=re.MULTILINE)
        text = re.sub(r"[ \t]+", " ", text)
        return text.strip()

    def _draw_page_header() -> None:
        nonlocal y, page
        page = doc.new_page(width=page_width, height=page_height)
        page.draw_rect(fitz.Rect(0, 0, page_width, 70), fill=colors["navy"], color=None)
        page.draw_rect(fitz.Rect(0, 67, page_width, 70), fill=colors["blue"], color=None)
        page.insert_text(fitz.Point(margin, 30), "SITESENSE  /  OPERATIONS INTELLIGENCE", fontsize=9, fontname="hebo", color=(0.75, 0.82, 1.0))
        page.insert_text(fitz.Point(margin, 52), "Detection Compliance Report", fontsize=17, fontname="hebo", color=colors["white"])
        page.insert_text(fitz.Point(page_width - margin - 142, 51), _plain(report_data.get("report_code") or "DET-REPORT")[:24], fontsize=9, fontname="hebo", color=colors["white"])
        y = 91

    def _new_page() -> None:
        nonlocal y
        _draw_page_header()

    def _ensure_space(height: float) -> None:
        if y + height > page_height - 52:
            _new_page()

    def _wrap(text: str, width: float, font_name: str, font_size: float) -> List[str]:
        font = fitz.Font(fontname=font_name)
        lines: List[str] = []
        for paragraph in text.splitlines() or [""]:
            words = paragraph.split()
            if not words:
                lines.append("")
                continue
            line = ""
            for word in words:
                candidate = f"{line} {word}".strip()
                if line and font.text_length(candidate, fontsize=font_size) > width:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            if line:
                lines.append(line)
        return lines

    def _paragraph(text: Any, *, x: float = margin, width: float = content_width, size: float = 9.2, color=None, font: str = "helv", leading: Optional[float] = None, gap: float = 5.0) -> None:
        nonlocal y
        cleaned = _plain(text)
        if not cleaned:
            return
        leading_val = leading or size * 1.48
        paragraphs = cleaned.split("\n")
        for para in paragraphs:
            lines = _wrap(para, width, font, size)
            for line in lines:
                _ensure_space(leading_val + 2)
                page.insert_text(fitz.Point(x, y + size), line, fontsize=size, fontname=font, color=color or colors["ink"])
                y += leading_val
            y += gap if para else 2

    def _section(title: str, subtitle: Optional[str] = None) -> None:
        nonlocal y
        _ensure_space(35 if subtitle else 25)
        page.draw_rect(fitz.Rect(margin, y, margin + 3, y + 17), fill=colors["blue"], color=None)
        page.insert_text(fitz.Point(margin + 12, y + 13), title.upper(), fontsize=9, fontname="hebo", color=colors["navy"])
        y += 23
        if subtitle:
            _paragraph(subtitle, x=margin + 12, width=content_width - 12, size=8.2, color=colors["muted"], gap=2)

    def _label_value(label: str, value: Any, x: float, top: float, width: float, max_lines: int = 2) -> None:
        page.insert_text(fitz.Point(x, top + 11), label.upper(), fontsize=6.8, fontname="hebo", color=colors["muted"])
        val = _plain(value) or "Not available"
        lines = _wrap(val, width, "helv", 8.4)[:max_lines]
        for idx, line in enumerate(lines):
            page.insert_text(fitz.Point(x, top + 26 + idx * 11), line, fontsize=8.4, fontname="helv", color=colors["ink"])

    def _pill(label: str, x: float, top: float, fill, ink) -> None:
        width = fitz.Font("hebo").text_length(label, fontsize=8) + 18
        page.draw_rect(fitz.Rect(x, top, x + width, top + 20), radius=0.18, color=None, fill=fill)
        page.insert_text(fitz.Point(x + 9, top + 13.5), label, fontsize=8, fontname="hebo", color=ink)

    _new_page()

    # Detection overview hero.
    class_name = _plain(report_data.get("class_name") or "Unknown object").replace("_", " ").title()
    confidence = max(0.0, min(1.0, float(report_data.get("confidence") or 0.0)))
    confidence_pct = confidence * 100.0
    hero_top = y
    page.draw_rect(fitz.Rect(margin, hero_top, margin + content_width, hero_top + 83), radius=0.06, color=colors["line"], fill=colors["pale"], width=0.8)
    page.insert_text(fitz.Point(margin + 16, hero_top + 25), "DETECTED OBJECT", fontsize=7, fontname="hebo", color=colors["muted"])
    page.insert_text(fitz.Point(margin + 16, hero_top + 50), class_name[:44], fontsize=18, fontname="hebo", color=colors["navy"])
    page.insert_text(fitz.Point(margin + 16, hero_top + 68), f"{confidence_pct:.1f}% model confidence", fontsize=8.5, fontname="helv", color=colors["muted"])
    bar_x, bar_y, bar_w = margin + 16, hero_top + 74, 240.0
    page.draw_rect(fitz.Rect(bar_x, bar_y, bar_x + bar_w, bar_y + 3), color=None, fill=colors["line"])
    page.draw_rect(fitz.Rect(bar_x, bar_y, bar_x + bar_w * confidence, bar_y + 3), color=None, fill=colors["blue"])
    _pill(status, margin + content_width - 105, hero_top + 16, status_bg, status_color)
    page.insert_text(fitz.Point(margin + content_width - 105, hero_top + 55), f"Zone: {_plain(report_data.get('zone') or 'General Site Area')[:18]}", fontsize=8, fontname="helv", color=colors["muted"])
    y += 96

    _section("Report details")
    details_top = y
    page.draw_rect(fitz.Rect(margin, details_top, margin + content_width, details_top + 65), radius=0.06, color=colors["line"], fill=colors["white"], width=0.7)
    col_w = (content_width - 32) / 2
    _label_value("Site", report_data.get("site_name") or report_data.get("site_id"), margin + 14, details_top + 5, col_w - 12)
    _label_value("Inspection", report_data.get("inspection_id"), margin + 18 + col_w, details_top + 5, col_w - 12)
    _label_value("Detection ID", report_data.get("detection_id"), margin + 14, details_top + 36, col_w - 12)
    _label_value("Zone", report_data.get("zone") or "General Site Area", margin + 18 + col_w, details_top + 36, col_w - 12)
    y += 77

    _section("Observation")
    _paragraph(report_data.get("observation") or "No observation was supplied.", x=margin + 12, width=content_width - 22, size=9.3)

    _section("Compliance assessment")
    compliance_top = y
    _ensure_space(60)
    compliance_top = y
    page.draw_rect(fitz.Rect(margin, compliance_top, margin + content_width, compliance_top + 49), radius=0.06, color=colors["line"], fill=colors["white"], width=0.7)
    _pill(status, margin + 12, compliance_top + 10, status_bg, status_color)
    page.insert_text(fitz.Point(margin + 125, compliance_top + 22), f"Severity: {_plain(report_data.get('severity') or 'Not assigned').title()}", fontsize=8.5, fontname="helv", color=colors["ink"])
    page.insert_text(fitz.Point(margin + 125, compliance_top + 38), f"Rule: {_plain(report_data.get('rule_name') or 'No linked rule')[:58]}", fontsize=8.2, fontname="helv", color=colors["muted"])
    y = compliance_top + 59
    if report_data.get("policy_reference"):
        _paragraph(f"Policy reference: {report_data.get('policy_reference')}", x=margin + 12, width=content_width - 22, size=8.2, color=colors["blue"], gap=4)
    if report_data.get("policy_context"):
        _paragraph(report_data.get("policy_context"), x=margin + 12, width=content_width - 22, size=8.4, color=colors["muted"], leading=12.3, gap=3)

    action_top = y
    action_text = _plain(report_data.get("recommendation") or "Review the detection evidence and confirm site controls.")
    action_lines = _wrap(action_text, content_width - 28, "helv", 9)
    action_height = max(44, len(action_lines) * 13 + 18)
    _ensure_space(action_height + 42)
    _section("Recommended action")
    action_top = y
    page.draw_rect(fitz.Rect(margin, action_top, margin + content_width, action_top + action_height), radius=0.06, color=(0.84, 0.88, 0.98), fill=(0.95, 0.97, 1.0), width=0.7)
    y = action_top + 9
    _paragraph(action_text, x=margin + 14, width=content_width - 28, size=9, color=colors["navy"], leading=13, gap=0)
    y = max(y, action_top + action_height + 10)

    ev = report_data.get("evidence") or {}
    img_bytes = _resolve_evidence_image_bytes(ev) if isinstance(ev, dict) else None
    _ensure_space(275 if img_bytes else 82)
    _section("Visual evidence")
    ev_top = y
    ev_height = 230 if img_bytes else 58
    page.draw_rect(fitz.Rect(margin, ev_top, margin + content_width, ev_top + ev_height), radius=0.06, color=colors["line"], fill=colors["white"], width=0.7)
    media_label = f"{_plain(ev.get('filename') or ev.get('media_path') or 'Evidence image')}  |  Media {_plain(str(ev.get('media_id') or '')[:8])}"
    page.insert_text(fitz.Point(margin + 13, ev_top + 17), media_label[:86], fontsize=7.6, fontname="hebo", color=colors["muted"])
    if img_bytes:
        image_rect = fitz.Rect(margin + 14, ev_top + 26, margin + content_width - 14, ev_top + ev_height - 12)
        page.insert_image(image_rect, stream=img_bytes, keep_proportion=True)
    else:
        bbox = ev.get("bbox") or []
        _paragraph(f"Evidence preview is unavailable. Bounding box: {bbox}", x=margin + 14, width=content_width - 28, size=8.5, color=colors["muted"])
    y = ev_top + ev_height + 12

    sources = report_data.get("sources_used") or []
    tools = report_data.get("tools_used") or ["analyse_media", "search_policies", "generate_detection_report"]
    if sources or tools:
        _section("Agent trace and sources")
        tool_labels = [str(tool).replace("_", " ") for tool in tools]
        _paragraph(f"Tools: {', '.join(tool_labels)}", x=margin + 12, width=content_width - 22, size=8.1, color=colors["muted"], gap=2)
        for source in sources[:10]:
            _paragraph(f"- {source}", x=margin + 16, width=content_width - 26, size=7.8, color=colors["muted"], leading=10.5, gap=1)

    # Consistent footer and page numbering after pagination is complete.
    for page_index, current_page in enumerate(doc, start=1):
        current_page.draw_line(fitz.Point(margin, page_height - 36), fitz.Point(page_width - margin, page_height - 36), color=colors["line"], width=0.7)
        current_page.insert_text(fitz.Point(margin, page_height - 21), "SITESENSE  |  CONFIDENTIAL OPERATIONS RECORD", fontsize=7, fontname="hebo", color=colors["muted"])
        current_page.insert_text(fitz.Point(page_width - margin - 42, page_height - 21), f"{page_index} / {len(doc)}", fontsize=7, fontname="helv", color=colors["muted"])

    doc.save(str(output_path), garbage=4, deflate=True)
    doc.close()
    return str(output_path)


def generate_detection_report_impl(
    detection_id: str,
    *,
    policy_reference: Optional[str] = None,
    policy_context: Optional[str] = None,
    sources_used: Optional[List[str]] = None,
    tools_used: Optional[List[str]] = None,
    evidence_context: Optional[Dict[str, Any]] = None,
    export_pdf: bool = True,
    min_confidence: float = 0.0,
    only_violations: bool = False,
    agent_run_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    db: Any = None,
) -> Dict[str, Any]:
    """Core DB-grounded per-detection report generation & persistence (Feature 4.12)."""
    ctx = get_tool_context()
    denial = authorization_error("generate_detection_report", ctx)
    if denial:
        return denial

    try:
        det_uuid = uuid.UUID(str(detection_id).strip())
    except (ValueError, TypeError):
        return {"success": False, "eligible": False, "error": f"Invalid detection_id '{detection_id}'."}

    from app.db.session import SessionLocal
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.system import Report
    from app.models.users_sites import Site
    from app.services.detection_report_service import DetectionReportService

    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        with trace_span("tool", "tool.generate_detection_report", {"detection_id": str(det_uuid)}) as det_span:
            row = (
                sess.query(Detection, Media, Inspection, Site)
                .join(Media, Media.id == Detection.media_id)
                .join(Inspection, Inspection.id == Media.inspection_id)
                .join(Site, Site.id == Inspection.site_id)
                .filter(Detection.id == det_uuid)
                .first()
            )
            if not row:
                return {"success": False, "eligible": False, "error": f"Detection '{detection_id}' not found."}

            detection, media, inspection, site = row
            if (
                ctx
                and ctx.company_id
                and not ctx.is_super_admin
                and str(site.company_id or "").strip() != str(ctx.company_id).strip()
            ):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: detection belongs to a company outside your authorized scope.",
                }
            if ctx and not ctx.can_access_site(site.id, site_company_id=site.company_id):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": "Access denied: detection belongs to a site outside your authorized scope.",
                }

            linked_findings = DetectionReportService._linked_findings(
                sess, inspection.id, detection
            )
            conflicting_findings = DetectionReportService._conflicting_findings(
                linked_findings
            )
            finding, rule = DetectionReportService._resolve_finding(sess, inspection.id, detection)
            if conflicting_findings:
                conflict_detail = "; ".join(
                    f"{item['status']} ({item['rule_name'] or 'unnamed rule'})"
                    for item in conflicting_findings
                )
                reason = f"Conflicting linked findings require human review: {conflict_detail}."
                if det_span is not None:
                    det_span.set_attribute("uncertain", True)
                    det_span.set_attribute("reason", reason)
                    det_span.status = "error"
                    det_span.error = reason
                return {
                    "success": False,
                    "eligible": True,
                    "uncertain": True,
                    "status": "uncertain",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                    "error": reason,
                    "reason": reason,
                    "conflicting_findings": conflicting_findings,
                }

            elig = evaluate_detection_eligibility(
                detection,
                media,
                finding=finding,
                min_confidence=min_confidence,
                only_violations=only_violations,
            )
            if not elig["eligible"]:
                return {
                    "success": False,
                    "eligible": False,
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                    "error": elig["reason"],
                }

            observation = DetectionReportService._build_observation(detection)
            recommendation, rec_source = DetectionReportService._build_recommendation(finding, rule)

            rule_policy_ref = getattr(rule, "policy_ref", None) if rule is not None else None
            resolved_policy_ref = (
                str(policy_reference or "").strip()
                or str(rule_policy_ref or "").strip()
                or None
            )
            if not resolved_policy_ref:
                reason = (
                    "No linked rule reference or retrieved policy clause is available. "
                    "Compliance remains uncertain pending policy review."
                )
                if det_span is not None:
                    det_span.set_attribute("uncertain", True)
                    det_span.set_attribute("reason", reason)
                    det_span.status = "error"
                    det_span.error = reason
                return {
                    "success": False,
                    "eligible": True,
                    "uncertain": True,
                    "status": "uncertain",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                    "error": reason,
                    "reason": reason,
                }

            extra_ev = dict(evidence_context) if isinstance(evidence_context, dict) else {}
            m_meta = media.metadata_json if isinstance(media.metadata_json, dict) else {}
            evidence_payload: Dict[str, Any] = {
                "detection_id": str(detection.id),
                "media_id": str(media.id),
                "media_type": media.type,
                "filename": media.filename or Path(str(media.annotated_path or media.path or "evidence.jpg")).name,
                "media_path": media.path,
                "annotated_path": media.annotated_path,
                "is_annotated": bool(media.annotated_path),
                "bbox": list(detection.bbox or []),
                "zone": detection.zone or "General Site Area",
                "confidence": round(float(detection.confidence or 0.0), 4),
                "frame_no": detection.frame_no,
                "timestamp_seconds": detection.timestamp_seconds,
                "track_id": detection.track_id,
            }
            preview_b64 = m_meta.get("annotated_preview_jpeg_b64") or m_meta.get("inline_preview_jpeg_b64")
            if preview_b64:
                evidence_payload["_preview_b64"] = str(preview_b64)
            for k, v in extra_ev.items():
                if k not in evidence_payload and v is not None:
                    evidence_payload[k] = v

            resolved_tools = list(
                dict.fromkeys(
                    tools_used or ["analyse_media", "search_policies", "generate_detection_report"]
                )
            )
            resolved_sources = list(
                dict.fromkeys(
                    [s for s in (sources_used or []) if s]
                    + [f"media:{media.id} ({evidence_payload['filename']})"]
                    + ([f"policy:{resolved_policy_ref}"] if resolved_policy_ref else [])
                )
            )

            report_uuid = uuid.uuid4()
            report_code = f"DET-{str(detection.id)[:8].upper()}"
            summary_bits = [
                f"Agent detection report {report_code} for {detection.class_name} ({float(detection.confidence or 0.0) * 100:.1f}%) at {site.name}",
                f"zone={detection.zone or 'General Site Area'}",
            ]
            if resolved_policy_ref:
                summary_bits.append(f"policy_ref={resolved_policy_ref}")
            if finding is not None:
                summary_bits.append(f"finding={finding.status} ({finding.severity})")
            summary_text = " | ".join(summary_bits) + "."

            pdf_path_str: Optional[str] = None
            download_url: Optional[str] = None
            file_path_val = f"storage/reports/{report_code}-{str(report_uuid)[:8]}.json"
            if export_pdf:
                pdf_filename = f"{report_code}-{str(report_uuid)[:8]}.pdf"
                pdf_path = REPORT_OUTPUT_DIR / pdf_filename
                pdf_path_str = str(pdf_path)
                file_path_val = pdf_path_str
                download_url = f"/api/v1/reports/files/{pdf_filename}"

            report_doc_payload: Dict[str, Any] = {
                "report_id": str(report_uuid),
                "report_code": report_code,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "site_name": site.name,
                "class_name": detection.class_name,
                "confidence": detection.confidence,
                "zone": detection.zone,
                "observation": observation,
                "compliance_status": finding.status if finding is not None else None,
                "severity": finding.severity if finding is not None else None,
                "rule_name": rule.name if rule is not None else None,
                "policy_reference": resolved_policy_ref,
                "policy_context": policy_context or (finding.reasoning if finding is not None else None),
                "recommendation": recommendation,
                "recommendation_source": rec_source,
                "summary": summary_text,
                "evidence": evidence_payload,
                "tools_used": resolved_tools,
                "sources_used": resolved_sources,
            }
            if export_pdf and pdf_path_str:
                export_detection_report_to_pdf(report_doc_payload, Path(pdf_path_str))

            generated_by_uuid = None
            if ctx and ctx.user_id:
                try:
                    generated_by_uuid = uuid.UUID(str(ctx.user_id))
                except (ValueError, TypeError):
                    generated_by_uuid = None

            trace_record = {
                "agent_run_id": agent_run_id,
                "trace_id": trace_id,
                "tools_used": resolved_tools,
                "sources_used": resolved_sources,
                "observation": observation,
                "recommendation": recommendation,
                "recommendation_source": rec_source,
                "policy_context": policy_context or "",
                "finding_id": str(finding.id) if finding is not None else None,
                "finding_status": finding.status if finding is not None else None,
                "download_url": download_url,
            }

            report_row = Report(
                id=report_uuid,
                detection_id=detection.id,
                inspection_id=inspection.id,
                site_id=site.id,
                generated_by=generated_by_uuid,
                format="detection_pdf" if export_pdf else "json",
                file_path=file_path_val,
                status="completed",
                summary=summary_text,
                policy_reference=resolved_policy_ref,
                evidence=evidence_payload,
                agent_run_trace=trace_record,
            )
            sess.add(report_row)
            sess.commit()
            sess.refresh(report_row)

            if det_span is not None:
                det_span.set_attribute("report_id", str(report_row.id))
                det_span.set_attribute("site_id", str(site.id))
                det_span.set_attribute("policy_reference", resolved_policy_ref)

            return {
                "success": True,
                "eligible": True,
                "report_id": str(report_row.id),
                "report_code": report_code,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "media_id": str(media.id),
                "policy_reference": resolved_policy_ref,
                "evidence": evidence_payload,
                "sources_used": resolved_sources,
                "tools_used": resolved_tools,
                "download_url": download_url,
                "pdf_path": pdf_path_str,
                "summary": summary_text,
                "observation": observation,
                "recommendation": recommendation,
                "agent_run_trace": trace_record,
            }
    except Exception as exc:
        try:
            sess.rollback()
        except Exception:
            pass
        return {"success": False, "eligible": False, "error": str(exc)}
    finally:
        if owns_session:
            try:
                sess.close()
            except Exception:
                pass


@registry.register(
    name="generate_detection_report",
    description="Generate and persist a detection-level compliance report linked to detection_id, inspection_id, site_id, visual evidence, and governing policy reference (Feature 4.12). Can process a single detection_id or all eligible detections for an inspection_id.",
    parameters={
        "type": "object",
        "properties": {
            "detection_id": {
                "type": "string",
                "description": "UUID of the eligible detection to generate a stored report for."
            },
            "inspection_id": {
                "type": "string",
                "description": "Optional inspection UUID to generate per-detection reports for every eligible detection in that inspection."
            },
            "policy_reference": {
                "type": "string",
                "description": "Resolved governing policy reference or clause citation (e.g. 'PPE-001 | PPE_Policy.pdf p.2')."
            },
            "policy_context": {
                "type": "string",
                "description": "Supporting policy passage or compliance guidance retrieved via search_policies."
            },
            "sources_used": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of policy document citations and media evidence sources used."
            },
            "export_pdf": {
                "type": "boolean",
                "description": "Whether to render and save a PDF report file (default True)."
            }
        },
    },
)
def generate_detection_report(
    detection_id: Optional[str] = None,
    inspection_id: Optional[str] = None,
    policy_reference: Optional[str] = None,
    policy_context: Optional[str] = None,
    sources_used: Optional[List[str]] = None,
    export_pdf: bool = True,
) -> Dict[str, Any]:
    """Generate and persist a compliance report for one eligible detection or an entire inspection."""
    if inspection_id and not detection_id:
        from agentic.detection_report_workflow import run_inspection_detection_reports_workflow

        return run_inspection_detection_reports_workflow(
            inspection_id,
            export_pdf=export_pdf,
        )
    if not detection_id:
        return {"success": False, "eligible": False, "error": "Either detection_id or inspection_id is required."}
    if policy_reference is None and policy_context is None and sources_used is None:
        from agentic.detection_report_workflow import run_detection_report_for_detection

        return run_detection_report_for_detection(
            detection_id,
            export_pdf=export_pdf,
        )
    return generate_detection_report_impl(
        detection_id=detection_id,
        policy_reference=policy_reference,
        policy_context=policy_context,
        sources_used=sources_used,
        export_pdf=export_pdf,
    )


def resolve_report_date_range(
    *,
    period: Optional[str] = None,
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    now_utc: Optional[Any] = None,
) -> Dict[str, Any]:
    """Parse a natural or explicit date, week, month, or rolling period into UTC bounds."""
    import calendar
    from datetime import date as DateOnly, datetime, time as TimeOnly, timedelta, timezone

    ref_now = now_utc or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    today = ref_now.date()

    def _bounds(d1: DateOnly, d2: DateOnly, code: str, label: str) -> Dict[str, Any]:
        s_dt = datetime.combine(d1, TimeOnly.min, tzinfo=timezone.utc)
        e_dt = datetime.combine(d2, TimeOnly.max, tzinfo=timezone.utc)
        date_range = (
            d1.strftime("%d %b %Y")
            if d1 == d2
            else f"{d1.strftime('%d %b %Y')} - {d2.strftime('%d %b %Y')}"
        )
        return {
            "start_dt": s_dt,
            "end_dt": e_dt,
            "period_code": str(code)[:20],
            "period_label": label,
            "date_range_label": date_range,
        }

    def _parse_single_date(raw_str: str) -> Optional[DateOnly]:
        s = " ".join(str(raw_str or "").strip().split())
        if not s:
            return None
        low = s.lower()
        if low == "today":
            return today
        if low == "yesterday":
            return today - timedelta(days=1)
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%b %d, %Y", "%B %d, %Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None

    if start_date and end_date:
        d1 = _parse_single_date(start_date)
        d2 = _parse_single_date(end_date)
        if d1 is not None and d2 is not None:
            if d2 < d1:
                d1, d2 = d2, d1
            return _bounds(d1, d2, f"{d1.strftime('%Y%m%d')}_{d2.strftime('%Y%m%d')}", f"Custom Range ({d1.isoformat()} to {d2.isoformat()})")

    raw_expr = " ".join(str(date or period or start_date or "7d").strip().split())
    low = raw_expr.lower()

    # Exact calendar date
    single_d = _parse_single_date(raw_expr)
    if single_d is not None:
        return _bounds(single_d, single_d, single_d.isoformat(), f"Daily Report ({single_d.strftime('%d %b %Y')})")

    # Rolling presets matching PERIOD_WINDOW_MAP
    rolling_days = {
        "1d": 1, "1 day": 1, "1_day": 1, "daily": 1, "last 24 hours": 1,
        "7d": 7, "1w": 7, "1 week": 7, "1_week": 7, "week": 7, "weekly": 7,
        "15d": 15, "15 days": 15, "15_days": 15,
        "30d": 30, "1m": 30, "1 month": 30, "1_month": 30, "monthly": 30,
        "90d": 90, "3m": 90, "3 months": 90, "3_months": 90,
    }
    if low in rolling_days:
        days = rolling_days[low]
        d1 = today - timedelta(days=days - 1) if days > 1 else today
        return _bounds(d1, today, f"{days}d", f"Last {days} Day(s)")

    if low in ("this week", "current week"):
        d1 = today - timedelta(days=today.weekday())
        return _bounds(d1, today, "this_week", f"This Week ({d1.strftime('%d %b')} - {today.strftime('%d %b %Y')})")

    if low in ("last week", "previous week", "prior week"):
        this_mon = today - timedelta(days=today.weekday())
        last_mon = this_mon - timedelta(days=7)
        last_sun = this_mon - timedelta(days=1)
        return _bounds(last_mon, last_sun, "last_week", f"Last Week ({last_mon.strftime('%d %b')} - {last_sun.strftime('%d %b %Y')})")

    if low in ("this month", "current month", "month"):
        d1 = today.replace(day=1)
        return _bounds(d1, today, today.strftime("%Y-%m"), f"{today.strftime('%B %Y')} (MTD)")

    if low in ("last month", "previous month", "prior month"):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return _bounds(first_prev, last_prev, first_prev.strftime("%Y-%m"), first_prev.strftime("%B %Y"))

    # Specific YYYY-MM or Month YYYY (e.g. "2026-12", "December 2026", "Dec 2026", "December")
    for fmt in ("%Y-%m", "%Y/%m", "%B %Y", "%b %Y"):
        try:
            parsed_m = datetime.strptime(raw_expr, fmt).date()
            last_day = calendar.monthrange(parsed_m.year, parsed_m.month)[1]
            d1 = parsed_m.replace(day=1)
            d2 = parsed_m.replace(day=last_day)
            return _bounds(d1, d2, d1.strftime("%Y-%m"), d1.strftime("%B %Y"))
        except ValueError:
            continue

    for fmt in ("%B", "%b"):
        try:
            parsed_m = datetime.strptime(raw_expr, fmt).date()
            yr = today.year
            last_day = calendar.monthrange(yr, parsed_m.month)[1]
            d1 = DateOnly(yr, parsed_m.month, 1)
            d2 = DateOnly(yr, parsed_m.month, last_day)
            return _bounds(d1, d2, d1.strftime("%Y-%m"), d1.strftime("%B %Y"))
        except ValueError:
            continue

    raise ValueError(
        f"Unrecognized date/period '{raw_expr}'. Use YYYY-MM-DD, YYYY-MM, 'December 2026', 'today', 'yesterday', 'this week', 'last week', 'this month', 'last month', or 1d/7d/15d/30d/90d."
    )


@registry.register(
    name="generate_period_report",
    description=(
        "Generate a database-grounded compliance report PDF for a specific date (e.g. '2026-12-15', 'today', 'yesterday'), "
        "week ('this week', 'last week', '7d'), month ('2026-12', 'December 2026', 'this month', 'last month', '30d'), "
        "or custom start_date..end_date range, optionally scoped to a site."
    ),
    parameters={
        "type": "object",
        "properties": {
            "period": {
                "type": "string",
                "description": "Date, week, month, or rolling period (e.g. '2026-12-15', '2026-12', 'December 2026', 'this week', 'last week', 'this month', 'last month', '7d', '30d').",
            },
            "date": {
                "type": "string",
                "description": "Optional specific calendar date (e.g. '2026-12-15', 'today', 'yesterday').",
            },
            "start_date": {
                "type": "string",
                "description": "Optional range start date (YYYY-MM-DD).",
            },
            "end_date": {
                "type": "string",
                "description": "Optional range end date (YYYY-MM-DD).",
            },
            "site_id": {
                "type": "string",
                "description": "Optional site UUID or site name to filter the report to one site.",
            },
            "user_id": {
                "type": "string",
                "description": "Optional field inspector / user UUID, name, or email to filter the report to inspections for that user.",
            },
            "export_pdf": {
                "type": "boolean",
                "description": "Whether to render and save a PDF deliverable (default True).",
            },
        },
    },
)
def generate_period_report(
    period: Optional[str] = None,
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    site_id: Optional[str] = None,
    user_id: Optional[str] = None,
    export_pdf: bool = True,
) -> Dict[str, Any]:
    """Generate and persist a compliance PDF/JSON report for a date, week, month, or period."""
    ctx = get_tool_context()
    denial = authorization_error("generate_period_report", ctx)
    if denial:
        return denial

    try:
        window = resolve_report_date_range(
            period=period,
            date=date,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as err:
        return {"success": False, "error": str(err)}

    from sqlalchemy import or_
    from app.db.session import SessionLocal
    from app.models.agent_review import Ticket
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.knowledge_compliance import Extraction, Finding, Rule
    from app.models.system import Report
    from app.models.users_sites import Site, User
    from app.services.report_service import ReportService

    sess = SessionLocal()
    try:
        with trace_span(
            "report",
            "report.generate_period_pdf",
            {
                "period_code": window["period_code"],
                "period_label": window["period_label"],
                "site_filter": str(site_id or "all")[:64],
            },
        ) as rep_span:
            site_q = sess.query(Site).filter(Site.active.is_(True))
            if ctx and ctx.company_id and not ctx.is_super_admin:
                try:
                    site_q = site_q.filter(Site.company_id == uuid.UUID(str(ctx.company_id)))
                except (ValueError, TypeError):
                    return {"success": False, "error": "Invalid company context."}
            if ctx and not ctx.all_sites:
                allowed_site_uuids = []
                for sid in ctx.site_ids:
                    try:
                        allowed_site_uuids.append(uuid.UUID(str(sid)))
                    except (ValueError, TypeError):
                        pass
                site_q = site_q.filter(Site.id.in_(allowed_site_uuids) if allowed_site_uuids else False)

            resolved_site_uuid: Optional[uuid.UUID] = None
            if site_id:
                raw_site = str(site_id).strip()
                try:
                    resolved_site_uuid = uuid.UUID(raw_site)
                    site_q = site_q.filter(Site.id == resolved_site_uuid)
                except (ValueError, TypeError):
                    site_q = site_q.filter(Site.name.ilike(f"%{raw_site}%"))

            site_rows = site_q.all()
            if site_id and not site_rows:
                return {"success": False, "error": f"Site '{site_id}' not found or outside your authorized scope."}
            if len(site_rows) == 1 and site_id:
                resolved_site_uuid = site_rows[0].id

            site_ids = [s.id for s in site_rows]
            start_dt = window["start_dt"]
            end_dt = window["end_dt"]

            target_user: Optional[User] = None
            if user_id:
                raw_user = str(user_id).strip()
                user_q = sess.query(User)
                if ctx and ctx.company_id and not ctx.is_super_admin:
                    try:
                        user_q = user_q.filter(User.company_id == uuid.UUID(str(ctx.company_id)))
                    except (ValueError, TypeError):
                        return {"success": False, "error": "Invalid company context."}
                try:
                    target_uid = uuid.UUID(raw_user)
                    target_user = user_q.filter(User.id == target_uid).first()
                except (ValueError, TypeError):
                    target_user = (
                        user_q.filter(
                            or_(
                                User.name.ilike(f"%{raw_user}%"),
                                User.email.ilike(f"%{raw_user}%"),
                            )
                        )
                        .order_by(User.created_at.desc())
                        .first()
                    )
                if target_user is None:
                    return {
                        "success": False,
                        "error": f"User '{user_id}' not found or outside your authorized company scope.",
                    }

            inspections: List[Inspection] = []
            findings: List[Finding] = []
            media_items: List[Media] = []
            detections: List[Detection] = []
            extractions: List[Extraction] = []
            tickets: List[Ticket] = []

            if site_ids:
                insp_q = sess.query(Inspection).filter(
                    Inspection.site_id.in_(site_ids),
                    Inspection.is_active.is_(True),
                    Inspection.created_at >= start_dt,
                    Inspection.created_at <= end_dt,
                )
                if target_user is not None:
                    insp_q = insp_q.filter(
                        or_(
                            Inspection.user_id == target_user.id,
                            Inspection.assigned_to_user_id == target_user.id,
                        )
                    )
                inspections = insp_q.order_by(Inspection.created_at.desc()).all()
                insp_ids = [i.id for i in inspections]

                if target_user is not None:
                    findings = (
                        sess.query(Finding)
                        .filter(Finding.inspection_id.in_(insp_ids), Finding.created_at >= start_dt, Finding.created_at <= end_dt)
                        .order_by(Finding.created_at.desc())
                        .all()
                        if insp_ids
                        else []
                    )
                    media_items = (
                        sess.query(Media)
                        .filter(Media.is_active.is_(True), Media.inspection_id.in_(insp_ids), Media.created_at >= start_dt, Media.created_at <= end_dt)
                        .order_by(Media.created_at.desc())
                        .all()
                        if insp_ids
                        else []
                    )
                    media_ids = [m.id for m in media_items]
                    detections = (
                        sess.query(Detection)
                        .filter(Detection.media_id.in_(media_ids), Detection.created_at >= start_dt, Detection.created_at <= end_dt)
                        .order_by(Detection.created_at.asc())
                        .all()
                        if media_ids
                        else []
                    )
                else:
                    finding_conds = [Finding.site_id.in_(site_ids)]
                    if insp_ids:
                        finding_conds.append(Finding.inspection_id.in_(insp_ids))
                    findings = (
                        sess.query(Finding)
                        .filter(or_(*finding_conds), Finding.created_at >= start_dt, Finding.created_at <= end_dt)
                        .order_by(Finding.created_at.desc())
                        .all()
                    )

                    media_conds = [Media.site_id.in_(site_ids)]
                    if insp_ids:
                        media_conds.append(Media.inspection_id.in_(insp_ids))
                    media_items = (
                        sess.query(Media)
                        .filter(Media.is_active.is_(True), or_(*media_conds), Media.created_at >= start_dt, Media.created_at <= end_dt)
                        .order_by(Media.created_at.desc())
                        .all()
                    )
                    media_ids = [m.id for m in media_items]

                    det_conds = [Detection.site_id.in_(site_ids)]
                    if media_ids:
                        det_conds.append(Detection.media_id.in_(media_ids))
                    detections = (
                        sess.query(Detection)
                        .filter(or_(*det_conds), Detection.created_at >= start_dt, Detection.created_at <= end_dt)
                        .order_by(Detection.created_at.asc())
                        .all()
                    )

                if media_ids:
                    extractions = (
                        sess.query(Extraction)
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
                        sess.query(Ticket)
                        .filter(or_(*ticket_conds), Ticket.created_at >= start_dt, Ticket.created_at <= end_dt)
                        .order_by(Ticket.created_at.desc())
                        .all()
                    )

            rule_ids = {f.rule_id for f in findings if f.rule_id}
            rules_by_id = (
                {r.id: r for r in sess.query(Rule).filter(Rule.id.in_(rule_ids)).all()}
                if rule_ids
                else {}
            )

            if resolved_site_uuid and site_rows:
                site_name = site_rows[0].name
                site_location = site_rows[0].city or site_rows[0].state or site_rows[0].country or "N/A"
            else:
                site_name = f"All Accessible Sites ({len(site_rows)})" if site_rows else "Company Portfolio"
                cities = sorted({s.city for s in site_rows if s.city})
                site_location = ", ".join(cities[:3]) if cities else "Multi-Site"

            inspector_name = "SiteSense Agent"
            generated_by_uuid: Optional[uuid.UUID] = None
            if target_user is not None:
                inspector_name = target_user.name or target_user.email
            elif ctx and ctx.user_id:
                try:
                    generated_by_uuid = uuid.UUID(str(ctx.user_id))
                    u = sess.query(User).filter(User.id == generated_by_uuid).first()
                    if u:
                        inspector_name = u.name or u.email
                except (ValueError, TypeError):
                    generated_by_uuid = None
            if generated_by_uuid is None and ctx and ctx.user_id:
                try:
                    generated_by_uuid = uuid.UUID(str(ctx.user_id))
                except (ValueError, TypeError):
                    generated_by_uuid = None

            report_uuid = uuid.uuid4()
            safe_tag = "".join(ch if ch.isalnum() else "_" for ch in window["period_code"].upper()).strip("_") or "PERIOD"
            report_code = f"PER-{safe_tag[:12]}-{str(report_uuid)[:8].upper()}"

            compiled = ReportService._build_combined_sections(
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
                inspection_date_str=start_dt.strftime("%d-%m-%Y"),
                inspections_count=len(inspections),
                period_label=window["period_label"],
                date_range_label=window["date_range_label"],
            )

            pdf_path_str: Optional[str] = None
            download_url: Optional[str] = None
            file_path_val = str(REPORT_OUTPUT_DIR / f"{report_code}.json")
            if export_pdf:
                pdf_filename = f"{report_code}.pdf"
                pdf_path = REPORT_OUTPUT_DIR / pdf_filename
                pdf_path_str = str(pdf_path)
                file_path_val = pdf_path_str
                download_url = f"/api/v1/reports/files/{pdf_filename}"
                export_report_to_pdf(compiled["pdf_payload"], pdf_path)
            else:
                import json as _json

                Path(file_path_val).parent.mkdir(parents=True, exist_ok=True)
                with open(file_path_val, "w", encoding="utf-8") as fh:
                    _json.dump(compiled["pdf_payload"], fh, indent=2, default=str)

            file_size = Path(file_path_val).stat().st_size if Path(file_path_val).exists() else 0
            report_row = Report(
                id=report_uuid,
                inspection_id=None,
                site_id=resolved_site_uuid,
                period=window["period_code"],
                format="pdf" if export_pdf else "json",
                file_path=file_path_val,
                file_size_bytes=file_size,
                summary=compiled["summary_text"],
                generated_by=generated_by_uuid,
            )
            sess.add(report_row)
            sess.commit()
            sess.refresh(report_row)

            metrics = {
                "inspections": len(inspections),
                "findings": compiled["total_findings"],
                "passed": compiled["passed_findings"],
                "failed": compiled["failed_findings"],
                "review": compiled["review_findings"],
                "pass_rate": compiled["pass_rate_val"],
                "detections": len(detections),
                "media": len(media_items),
                "tickets": len(tickets),
            }
            if rep_span is not None:
                rep_span.set_attribute("report_id", str(report_row.id))
                rep_span.set_attribute("inspections", len(inspections))

            return {
                "success": True,
                "report_id": str(report_row.id),
                "report_code": report_code,
                "period": window["period_code"],
                "period_label": window["period_label"],
                "date_range": window["date_range_label"],
                "site": site_name,
                "site_id": str(resolved_site_uuid) if resolved_site_uuid else None,
                "user_id": str(target_user.id) if target_user is not None else None,
                "inspector_name": inspector_name,
                "download_url": download_url,
                "pdf_path": pdf_path_str,
                "document_location": download_url or file_path_val,
                "summary": compiled["summary_text"],
                "metrics": metrics,
            }
    except Exception as exc:
        try:
            sess.rollback()
        except Exception:
            pass
        return {"success": False, "error": str(exc)}
    finally:
        try:
            sess.close()
        except Exception:
            pass
