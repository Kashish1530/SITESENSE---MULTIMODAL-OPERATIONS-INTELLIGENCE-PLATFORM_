"""
Media analysis tool for the SiteSense agent.

Fetches visual detections, YOLO bounding boxes, spatial zones,
and annotated image evidence paths from the database.

Results are always restricted to the trusted caller's site scope. A caller
without an authenticated context is rejected before any database access.
"""

import uuid
from typing import Dict, Any, Optional
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


@registry.register(
    name="analyse_media",
    description="Retrieve visual findings, object detections, bounding boxes, zones, and annotated image paths for a site or inspection. Results are limited to sites the caller is authorized to access.",
    parameters={
        "type": "object",
        "properties": {
            "site_id": {
                "type": ["string", "null"],
                "description": "Optional UUID or site name (e.g. 'Site 7') to retrieve media findings for."
            },
            "inspection_id": {
                "type": ["string", "null"],
                "description": "Optional inspection UUID."
            },
            "class_name": {
                "type": ["string", "null"],
                "description": "Optional object class to filter (e.g. 'pallet', 'person', 'safety_helmet', 'spill', 'fire_extinguisher')."
            }
        }
    }
)
def analyse_media(site_id: Optional[str] = None, inspection_id: Optional[str] = None, class_name: Optional[str] = None) -> Dict[str, Any]:
    """Queries detection records and links them to media files and inspection context."""
    ctx = get_tool_context()
    denial = authorization_error("analyse_media", ctx)
    if denial:
        return denial

    if not ctx.all_sites:
        # Never query for a site the caller cannot access, even before the SQL
        # scope predicate is applied.
        if site_id and _is_uuid(site_id) and not ctx.can_access_site(site_id):
            return {
                "success": False,
                "authorization_denied": True,
                "error": "Access denied: requested site is outside your authorized scope.",
            }
        if not ctx.site_ids:
            return {
                "success": True,
                "found": False,
                "count": 0,
                "detections": [],
                "message": "No sites are assigned to your account.",
            }

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    try:
        with psycopg2.connect(db_url) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                query = """
                    SELECT 
                        s.name AS site_name,
                        i.inspection_id AS inspection_id,
                        i.status AS inspection_status,
                        m.media_id AS media_id,
                        m.media_type AS media_type,
                        m.file_path AS media_path,
                        d.id AS detection_id,
                        d.class_name,
                        d.bounding_box AS bbox,
                        d.confidence,
                        d.zone
                    FROM detections d
                    JOIN media m ON d.media_id = m.media_id
                    JOIN inspections i ON m.inspection_id = i.inspection_id
                    JOIN sites s ON i.site_id = s.site_id
                    WHERE 1=1
                """
                params = []
                if not ctx.all_sites:
                    query += " AND s.site_id::text = ANY(%s)"
                    params.append(sorted(ctx.site_ids))
                if site_id:
                    query += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                    params.extend([site_id, f"%{site_id}%"])
                if inspection_id:
                    query += " AND i.inspection_id::text = %s"
                    params.append(inspection_id)
                if class_name:
                    query += " AND d.class_name ILIKE %s"
                    params.append(f"%{class_name}%")

                query += " ORDER BY d.created_at DESC LIMIT 15;"

                cur.execute(query, params)
                detections = cur.fetchall()

        if not detections:
            return {
                "success": True,
                "found": False,
                "message": "No visual detections found matching the given criteria."
            }

        formatted = []
        for d in detections:
            formatted.append({
                "site": d["site_name"],
                "class_name": d["class_name"],
                "confidence": float(d["confidence"]),
                "zone": d["zone"],
                "bbox_xyxy": d["bbox"],
                "media_path": d["media_path"],
                "annotated_evidence_url": f"/media/{d['media_id']}?annotated=true",
                "detection_id": str(d["detection_id"])
            })

        return {
            "success": True,
            "found": True,
            "count": len(formatted),
            "detections": formatted
        }
    except Exception as err:
        return {"success": False, "error": str(err)}
