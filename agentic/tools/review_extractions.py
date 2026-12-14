"""
Document extraction and review tool for the SiteSense agent.

Queries structured fields extracted from delivery notes, invoices, and permits,
identifying low-confidence items flagged for the review queue.
"""

from pathlib import Path
import sys
from typing import Dict, Any
import psycopg2
from psycopg2.extras import RealDictCursor
from agentic.guardrails import scan_untrusted_content
from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url

_BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings

@registry.register(
    name="review_extractions",
    description="Query structured fields extracted from uploaded documents (delivery notes, permits, invoices) and identify low-confidence fields requiring human review.",
    parameters={
        "type": "object",
        "properties": {
            "media_id": {
                "type": ["string", "null"],
                "description": "Optional UUID of the document media record."
            },
            "low_confidence_only": {
                "type": "boolean",
                "description": "If true, returns only extractions below the 0.85 confidence threshold flagged for human review."
            }
        }
    }
)
def review_extractions(media_id: str = None, low_confidence_only: bool = False) -> Dict[str, Any]:
    ctx = get_tool_context()
    denial = authorization_error("review_extractions", ctx)
    if denial:
        return denial

    if not ctx.all_sites and not ctx.site_ids:
        return {
            "success": True,
            "total_extracted_fields": 0,
            "extractions": [],
            "message": "No sites are assigned to your account.",
        }

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    conn = None
    cur = None
    try:
        conn = psycopg2.connect(db_url)
        cur = conn.cursor(cursor_factory=RealDictCursor)

        query = """
            SELECT e.id, e.media_id, e.field_name, e.value, e.confidence, e.reviewed_by, m.file_path AS source_doc
            FROM extractions e
            JOIN media m ON e.media_id = m.media_id
            JOIN inspections i ON m.inspection_id = i.inspection_id
            JOIN sites s ON i.site_id = s.site_id
            WHERE 1=1
        """
        threshold = float(_get_settings().EXTRACTION_REVIEW_THRESHOLD)
        params = []
        if ctx.company_id and ctx.role != "super_admin":
            query += " AND s.company_id::text = %s"
            params.append(str(ctx.company_id))
        if not ctx.all_sites:
            query += " AND i.site_id::text = ANY(%s)"
            params.append(sorted(ctx.site_ids))
        if media_id:
            query += " AND e.media_id::text = %s"
            params.append(media_id)
        if low_confidence_only:
            query += " AND (e.confidence < %s OR e.status = 'pending_review')"
            params.append(threshold)

        query += " ORDER BY e.created_at DESC LIMIT 20;"

        cur.execute(query, params)
        extractions = cur.fetchall()

        formatted = []
        for e in extractions:
            clean_field = scan_untrusted_content(str(e["field_name"] or ""), source="extraction_field")[2]
            is_clean_val, _, clean_val = scan_untrusted_content(str(e["value"] or ""), source="extraction_value")
            formatted.append({
                "extraction_id": str(e["id"]),
                "field_name": clean_field,
                "value": clean_val,
                "injection_neutralized": not is_clean_val,
                "confidence": float(e["confidence"]),
                "needs_human_review": float(e["confidence"]) < threshold,
                "reviewed": e["reviewed_by"] is not None,
                "document_path": e["source_doc"]
            })

        return {
            "success": True,
            "total_extracted_fields": len(formatted),
            "extractions": formatted
        }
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

