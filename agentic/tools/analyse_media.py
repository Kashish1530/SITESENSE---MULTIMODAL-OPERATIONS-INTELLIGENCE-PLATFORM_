"""
Media analysis tool for the SiteSense agent.

Runs or retrieves full vision pipeline outputs for a given inspection, site,
or image/video:
- Object detections (class, confidence, bounding box, zone, frame/track ID)
- Spatial zone evaluations and rule compliance findings
- Temporal tracking results (dwell time, frame span, line crossings)
- Annotated output image/video paths and evidence URLs
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tools.query_database import get_db_url
from agentic.tracing_bridge import trace_span


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


_WEEKDAY_TO_PG_DOW = {
    "sunday": 0,
    "sun": 0,
    "monday": 1,
    "mon": 1,
    "tuesday": 2,
    "tue": 2,
    "tues": 2,
    "wednesday": 3,
    "wed": 3,
    "thursday": 4,
    "thu": 4,
    "thur": 4,
    "thurs": 4,
    "friday": 5,
    "fri": 5,
    "saturday": 6,
    "sat": 6,
}


def _resolve_annotated_output_path(
    media_path: Optional[str],
    media_id: Optional[str],
    media_type: Optional[str] = "image",
) -> Optional[str]:
    """Derive the canonical annotated output path for a media record."""
    if not media_id:
        return None
    ext = ".mp4" if (media_type or "").lower() == "video" else ".jpg"
    rel_dir = os.path.dirname(media_path or "").replace("\\", "/")
    candidate = f"{rel_dir}/annotated_{media_id}{ext}" if rel_dir else f"annotated_{media_id}{ext}"

    # Prefer verifying local storage path if available, otherwise return canonical path
    try:
        from app.services.storage_service import storage_service

        abs_p = storage_service.resolve_safe_path(candidate)
        if abs_p.exists() and abs_p.is_file():
            return candidate
    except Exception:
        pass
    return candidate


def _build_date_filter_sql(
    date_filter: Optional[str],
    ts_expr: str,
) -> Tuple[str, List[Any]]:
    """Build a parameterized SQL clause for weekday names, relative days, or YYYY-MM-DD dates."""
    if not date_filter or not date_filter.strip():
        return "", []

    cleaned = date_filter.strip().lower()
    for prefix in ("on ", "last ", "this "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()

    if cleaned in _WEEKDAY_TO_PG_DOW:
        return f" AND EXTRACT(DOW FROM {ts_expr}) = %s", [_WEEKDAY_TO_PG_DOW[cleaned]]

    now_utc = datetime.now(timezone.utc).date()
    if cleaned == "today":
        return f" AND DATE({ts_expr}) = %s", [now_utc.isoformat()]
    if cleaned == "yesterday":
        return f" AND DATE({ts_expr}) = %s", [(now_utc - timedelta(days=1)).isoformat()]

    try:
        parsed = datetime.strptime(cleaned[:10], "%Y-%m-%d").date()
        return f" AND DATE({ts_expr}) = %s", [parsed.isoformat()]
    except ValueError:
        return "", []


def _run_direct_image_analysis(image_path: str) -> Dict[str, Any]:
    """Run YOLO inference + annotation directly on a local image file."""
    from app.services.detection_service import DetectionService
    from app.services.preprocessing_service import PreprocessingService

    resolved = Path(image_path)
    if not resolved.exists():
        try:
            from app.services.storage_service import storage_service

            resolved = storage_service.resolve_safe_path(image_path)
        except Exception:
            pass

    if not resolved.exists() or not resolved.is_file():
        return {
            "success": False,
            "error": f"Image file not found: {image_path}",
        }

    prep = PreprocessingService.prepare_image_for_inference(str(resolved))
    infer_path = prep["path"]
    try:
        raw_dets, latency_ms, obstacle_cls = DetectionService.run_parallel_detection_and_classification(infer_path)
        annotated_path = str(resolved.with_name(f"annotated_{resolved.stem}.jpg"))
        annotated_ok = DetectionService.annotate_and_save_image(infer_path, annotated_path, raw_dets)
    finally:
        if prep.get("cleanup_required") and infer_path != str(resolved):
            try:
                os.remove(infer_path)
            except OSError:
                pass

    formatted_dets = []
    zone_counts: Dict[str, int] = {}
    for idx, det in enumerate(raw_dets, 1):
        zone_name = det.get("zone") or "Active Work Zone"
        zone_counts[zone_name] = zone_counts.get(zone_name, 0) + 1
        formatted_dets.append({
            "detection_id": f"direct-{idx}",
            "class_name": det.get("class_name"),
            "confidence": round(float(det.get("confidence", 0.0)), 4),
            "zone": zone_name,
            "bbox_xyxy": det.get("bbox"),
            "media_path": str(resolved),
            "annotated_output_path": annotated_path if annotated_ok else None,
            "annotated_evidence_url": annotated_path if annotated_ok else None,
        })

    zone_evaluations = [
        {
            "zone": zone_name,
            "detection_count": count,
            "status": "observed",
        }
        for zone_name, count in zone_counts.items()
    ]

    return {
        "success": True,
        "found": bool(formatted_dets) or bool(obstacle_cls and obstacle_cls.get("available")),
        "analysis_source": "executed",
        "count": len(formatted_dets),
        "detections": formatted_dets,
        "obstacle_classification": obstacle_cls,
        "zone_evaluations": zone_evaluations,
        "tracking_results": [],
        "annotated_output_paths": (
            [
                {
                    "media_path": str(resolved),
                    "annotated_output_path": annotated_path,
                    "annotated_evidence_url": annotated_path,
                }
            ]
            if annotated_ok
            else []
        ),
        "inference_time_ms": round(float(latency_ms), 2),
    }


@registry.register(
    name="analyse_media",
    description=(
        "Run or retrieve full vision analysis for a site, inspection, media ID, or image path: "
        "returns object detections, spatial zone evaluations, tracking results, and annotated output paths."
    ),
    parameters={
        "type": "object",
        "properties": {
            "site_id": {
                "type": ["string", "null"],
                "description": "Optional UUID or site name (e.g. 'Site 7') to retrieve media findings for.",
            },
            "inspection_id": {
                "type": ["string", "null"],
                "description": "Optional inspection UUID.",
            },
            "media_id": {
                "type": ["string", "null"],
                "description": "Optional media UUID for a specific image or video.",
            },
            "image_path": {
                "type": ["string", "null"],
                "description": "Optional path to an image file to run or retrieve vision analysis on.",
            },
            "class_name": {
                "type": ["string", "null"],
                "description": "Optional object class to filter (e.g. 'pallet', 'person', 'safety_helmet', 'spill', 'fire_extinguisher').",
            },
            "date_filter": {
                "type": ["string", "null"],
                "description": "Optional day or date filter (e.g. 'Tuesday', 'today', 'yesterday', or 'YYYY-MM-DD').",
            },
            "run_if_missing": {
                "type": ["boolean", "null"],
                "description": "If true (default), run vision inference when a matching local image has no stored detections yet.",
            },
        },
    },
)
def analyse_media(
    site_id: Optional[str] = None,
    inspection_id: Optional[str] = None,
    media_id: Optional[str] = None,
    image_path: Optional[str] = None,
    class_name: Optional[str] = None,
    date_filter: Optional[str] = None,
    run_if_missing: bool = True,
) -> Dict[str, Any]:
    """Runs or retrieves vision analysis: detections, zone evaluations, tracking results, and annotated output paths."""
    with trace_span(
        "database",
        "database.analyse_media_query",
        {
            "site_id": site_id,
            "inspection_id": inspection_id,
            "media_id": media_id,
            "class_name": class_name,
        },
    ):
        return _execute_analyse_media(
            site_id=site_id,
            inspection_id=inspection_id,
            media_id=media_id,
            image_path=image_path,
            class_name=class_name,
            date_filter=date_filter,
            run_if_missing=run_if_missing,
        )


def _execute_analyse_media_sqlalchemy(
    *,
    ctx: Any,
    site_id: Optional[str] = None,
    inspection_id: Optional[str] = None,
    media_id: Optional[str] = None,
    image_path: Optional[str] = None,
    class_name: Optional[str] = None,
) -> Dict[str, Any]:
    """SQLAlchemy fallback for SQLite/non-psycopg2 test environments."""
    import uuid as _uuid
    from sqlalchemy import or_
    from app.db.session import SessionLocal
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.users_sites import Site

    sess = SessionLocal()
    try:
        q = (
            sess.query(Detection, Media, Inspection, Site)
            .join(Media, Media.id == Detection.media_id)
            .join(Inspection, Inspection.id == Media.inspection_id)
            .join(Site, Site.id == Inspection.site_id)
        )
        if ctx.company_id and ctx.role != "super_admin":
            try:
                q = q.filter(Site.company_id == _uuid.UUID(str(ctx.company_id)))
            except (ValueError, TypeError):
                pass
        if not ctx.all_sites:
            allowed = []
            for sid in ctx.site_ids:
                try:
                    allowed.append(_uuid.UUID(str(sid)))
                except (ValueError, TypeError):
                    pass
            q = q.filter(Site.id.in_(allowed) if allowed else False)
        if site_id:
            if _is_uuid(site_id):
                q = q.filter(Site.id == _uuid.UUID(site_id))
            else:
                q = q.filter(Site.name.ilike(f"%{site_id}%"))
        if inspection_id and _is_uuid(inspection_id):
            q = q.filter(Inspection.id == _uuid.UUID(inspection_id))
        if media_id and _is_uuid(media_id):
            q = q.filter(Media.id == _uuid.UUID(media_id))
        if image_path:
            q = q.filter(Media.path.ilike(f"%{image_path}%"))
        if class_name:
            q = q.filter(Detection.class_name.ilike(f"%{class_name}%"))

        rows = q.order_by(Detection.created_at.desc()).limit(100).all()
        formatted_detections: List[Dict[str, Any]] = []
        annotated_map: Dict[str, Dict[str, Any]] = {}
        for det, med, insp, site in rows:
            m_id = str(med.id)
            annot_out = med.annotated_path or _resolve_annotated_output_path(
                med.path, m_id, med.type
            )
            if m_id not in annotated_map:
                annotated_map[m_id] = {
                    "media_id": m_id,
                    "media_path": med.path,
                    "annotated_output_path": annot_out,
                    "annotated_evidence_url": f"/api/v1/media/{m_id}/annotated",
                }
            formatted_detections.append({
                "detection_id": str(det.id),
                "media_id": m_id,
                "inspection_id": str(insp.id),
                "inspection_status": insp.status,
                "site": site.name,
                "site_id": str(site.id),
                "class_name": det.class_name,
                "confidence": round(float(det.confidence or 0.0), 4),
                "zone": det.zone or "General Site Area",
                "bbox": list(det.bbox or []),
                "frame_no": det.frame_no,
                "track_id": det.track_id,
                "timestamp_seconds": det.timestamp_seconds,
                "media_path": med.path,
                "media_type": med.type,
                "annotated_output_path": annot_out,
                "annotated_evidence_url": f"/api/v1/media/{m_id}/annotated",
                "detected_at": str(det.created_at) if det.created_at else None,
            })

        return {
            "success": True,
            "found": bool(formatted_detections),
            "analysis_source": "retrieved",
            "count": len(formatted_detections),
            "detections": formatted_detections,
            "classifications": [],
            "zone_evaluations": [],
            "tracking_results": [],
            "annotated_output_paths": list(annotated_map.values()),
        }
    except Exception as err:
        return {"success": False, "error": str(err)}
    finally:
        sess.close()


def _execute_analyse_media(
    site_id: Optional[str] = None,
    inspection_id: Optional[str] = None,
    media_id: Optional[str] = None,
    image_path: Optional[str] = None,
    class_name: Optional[str] = None,
    date_filter: Optional[str] = None,
    run_if_missing: bool = True,
) -> Dict[str, Any]:
    ctx = get_tool_context()
    denial = authorization_error("analyse_media", ctx)
    if denial:
        return denial

    if not ctx.all_sites:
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

    if image_path and not any([site_id, inspection_id, media_id]):
        return _run_direct_image_analysis(image_path)

    db_url = get_db_url()
    if not db_url:
        if image_path:
            return _run_direct_image_analysis(image_path)
        return {"success": False, "error": "DATABASE_URL not configured."}

    if str(db_url).lower().startswith("sqlite"):
        return _execute_analyse_media_sqlalchemy(
            ctx=ctx,
            site_id=site_id,
            inspection_id=inspection_id,
            media_id=media_id,
            image_path=image_path,
            class_name=class_name,
        )

    try:
        with psycopg2.connect(db_url) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # 1. Retrieve object detections
                det_query = """
                    SELECT
                        s.site_id::text AS site_id,
                        s.name AS site_name,
                        i.inspection_id::text AS inspection_id,
                        i.status AS inspection_status,
                        i.created_at AS inspection_created_at,
                        m.media_id::text AS media_id,
                        m.media_type AS media_type,
                        m.file_path AS media_path,
                        m.created_at AS media_created_at,
                        d.detection_id::text AS detection_id,
                        d.class_name,
                        d.bounding_box AS bbox,
                        d.confidence,
                        d.zone,
                        d.frame_no,
                        d.track_id,
                        d.timestamp_seconds,
                        d.created_at AS detected_at
                    FROM detections d
                    JOIN media m ON d.media_id = m.media_id
                    JOIN inspections i ON m.inspection_id = i.inspection_id
                    JOIN sites s ON i.site_id = s.site_id
                    WHERE 1=1
                """
                det_params: List[Any] = []
                if ctx.company_id and ctx.role != "super_admin":
                    det_query += " AND s.company_id::text = %s"
                    det_params.append(str(ctx.company_id))
                if not ctx.all_sites:
                    det_query += " AND s.site_id::text = ANY(%s)"
                    det_params.append(sorted(ctx.site_ids))
                if site_id:
                    det_query += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                    det_params.extend([site_id, f"%{site_id}%"])
                if inspection_id:
                    det_query += " AND i.inspection_id::text = %s"
                    det_params.append(inspection_id)
                if media_id:
                    det_query += " AND m.media_id::text = %s"
                    det_params.append(media_id)
                if image_path:
                    det_query += " AND m.file_path ILIKE %s"
                    det_params.append(f"%{image_path}%")
                if class_name:
                    det_query += " AND d.class_name ILIKE %s"
                    det_params.append(f"%{class_name}%")

                det_date_sql, det_date_params = _build_date_filter_sql(
                    date_filter, "COALESCE(d.created_at, m.created_at, i.created_at)"
                )
                det_query += det_date_sql
                det_params.extend(det_date_params)
                det_query += " ORDER BY d.created_at DESC LIMIT 25;"

                cur.execute(det_query, det_params)
                detections = cur.fetchall()

                # 2. Retrieve spatial zone evaluations / findings for matching inspections/sites
                zone_eval_query = """
                    SELECT
                        f.findings_id::text AS finding_id,
                        f.inspection_id::text AS inspection_id,
                        s.name AS site_name,
                        r.rule_name,
                        r.rule_type,
                        r.policy_ref,
                        f.status,
                        f.severity,
                        f.description AS reasoning,
                        f.evidence_reference AS evidence_ids,
                        f.created_at
                    FROM findings f
                    JOIN rules r ON f.rule_id = r.rules_id
                    JOIN inspections i ON f.inspection_id = i.inspection_id
                    JOIN sites s ON i.site_id = s.site_id
                    WHERE 1=1
                """
                ze_params: List[Any] = []
                if ctx.company_id and ctx.role != "super_admin":
                    zone_eval_query += " AND s.company_id::text = %s"
                    ze_params.append(str(ctx.company_id))
                if not ctx.all_sites:
                    zone_eval_query += " AND s.site_id::text = ANY(%s)"
                    ze_params.append(sorted(ctx.site_ids))
                if site_id:
                    zone_eval_query += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                    ze_params.extend([site_id, f"%{site_id}%"])
                if inspection_id:
                    zone_eval_query += " AND i.inspection_id::text = %s"
                    ze_params.append(inspection_id)
                ze_date_sql, ze_date_params = _build_date_filter_sql(
                    date_filter, "COALESCE(f.created_at, i.created_at)"
                )
                zone_eval_query += ze_date_sql
                ze_params.extend(ze_date_params)
                zone_eval_query += " ORDER BY f.created_at DESC LIMIT 20;"
                cur.execute(zone_eval_query, ze_params)
                finding_rows = cur.fetchall()

                # 3. Retrieve temporal tracking results (for video / multi-frame media)
                track_query = """
                    SELECT
                        tr.id::text AS tracking_id,
                        tr.media_id::text AS media_id,
                        tr.track_id,
                        tr.class_name,
                        tr.start_frame,
                        tr.end_frame,
                        tr.dwell_time_seconds,
                        tr.counting_line_crossed,
                        tr.created_at,
                        m.file_path AS media_path,
                        m.media_type,
                        s.name AS site_name,
                        i.inspection_id::text AS inspection_id
                    FROM tracking_results tr
                    JOIN media m ON tr.media_id = m.media_id
                    JOIN inspections i ON m.inspection_id = i.inspection_id
                    JOIN sites s ON i.site_id = s.site_id
                    WHERE 1=1
                """
                tr_params: List[Any] = []
                if ctx.company_id and ctx.role != "super_admin":
                    track_query += " AND s.company_id::text = %s"
                    tr_params.append(str(ctx.company_id))
                if not ctx.all_sites:
                    track_query += " AND s.site_id::text = ANY(%s)"
                    tr_params.append(sorted(ctx.site_ids))
                if site_id:
                    track_query += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                    tr_params.extend([site_id, f"%{site_id}%"])
                if inspection_id:
                    track_query += " AND i.inspection_id::text = %s"
                    tr_params.append(inspection_id)
                if media_id:
                    track_query += " AND m.media_id::text = %s"
                    tr_params.append(media_id)
                if class_name:
                    track_query += " AND tr.class_name ILIKE %s"
                    tr_params.append(f"%{class_name}%")
                tr_date_sql, tr_date_params = _build_date_filter_sql(
                    date_filter, "COALESCE(tr.created_at, m.created_at, i.created_at)"
                )
                track_query += tr_date_sql
                tr_params.extend(tr_date_params)
                track_query += " ORDER BY tr.created_at DESC LIMIT 20;"
                cur.execute(track_query, tr_params)
                tracking_rows = cur.fetchall()

                # 3b. Retrieve ResNet-50 obstacle classification records
                classification_rows: List[Dict[str, Any]] = []
                try:
                    cls_query = """
                        SELECT
                            oc.id::text AS classification_id,
                            oc.media_id::text AS media_id,
                            oc.predicted_class,
                            oc.is_obstacle,
                            oc.confidence,
                            oc.probabilities,
                            oc.frame_no,
                            oc.model_version,
                            oc.json_path,
                            oc.created_at,
                            m.file_path AS media_path,
                            s.name AS site_name,
                            i.inspection_id::text AS inspection_id
                        FROM obstacle_classifications oc
                        JOIN media m ON oc.media_id = m.media_id
                        JOIN inspections i ON m.inspection_id = i.inspection_id
                        JOIN sites s ON i.site_id = s.site_id
                        WHERE 1=1
                    """
                    cls_params: List[Any] = []
                    if ctx.company_id and ctx.role != "super_admin":
                        cls_query += " AND s.company_id::text = %s"
                        cls_params.append(str(ctx.company_id))
                    if not ctx.all_sites:
                        cls_query += " AND s.site_id::text = ANY(%s)"
                        cls_params.append(sorted(ctx.site_ids))
                    if site_id:
                        cls_query += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                        cls_params.extend([site_id, f"%{site_id}%"])
                    if inspection_id:
                        cls_query += " AND i.inspection_id::text = %s"
                        cls_params.append(inspection_id)
                    if media_id:
                        cls_query += " AND m.media_id::text = %s"
                        cls_params.append(media_id)
                    if image_path:
                        cls_query += " AND m.file_path ILIKE %s"
                        cls_params.append(f"%{image_path}%")
                    cls_date_sql, cls_date_params = _build_date_filter_sql(
                        date_filter, "COALESCE(oc.created_at, m.created_at, i.created_at)"
                    )
                    cls_query += cls_date_sql
                    cls_params.extend(cls_date_params)
                    cls_query += " ORDER BY oc.created_at DESC LIMIT 25;"
                    cur.execute(cls_query, cls_params)
                    classification_rows = cur.fetchall()
                except Exception:
                    classification_rows = []

                # 4. If no detections exist yet for a matching local media item and run_if_missing=True, run inference on-demand
                executed_media: Optional[Dict[str, Any]] = None
                if not detections and run_if_missing and (media_id or inspection_id or image_path):
                    media_lookup = """
                        SELECT m.media_id::text AS media_id, m.file_path, m.media_type, s.name AS site_name, i.inspection_id::text AS inspection_id
                        FROM media m
                        JOIN inspections i ON m.inspection_id = i.inspection_id
                        JOIN sites s ON i.site_id = s.site_id
                        WHERE m.media_type IN ('image', 'video')
                    """
                    ml_params: List[Any] = []
                    if ctx.company_id and ctx.role != "super_admin":
                        media_lookup += " AND s.company_id::text = %s"
                        ml_params.append(str(ctx.company_id))
                    if not ctx.all_sites:
                        media_lookup += " AND s.site_id::text = ANY(%s)"
                        ml_params.append(sorted(ctx.site_ids))
                    if site_id:
                        media_lookup += " AND (s.site_id::text = %s OR s.name ILIKE %s)"
                        ml_params.extend([site_id, f"%{site_id}%"])
                    if media_id:
                        media_lookup += " AND m.media_id::text = %s"
                        ml_params.append(media_id)
                    if inspection_id:
                        media_lookup += " AND i.inspection_id::text = %s"
                        ml_params.append(inspection_id)
                    if image_path:
                        media_lookup += " AND m.file_path ILIKE %s"
                        ml_params.append(f"%{image_path}%")
                    media_lookup += " ORDER BY m.created_at DESC LIMIT 1;"
                    cur.execute(media_lookup, ml_params)
                    pending_media = cur.fetchone()
                    if pending_media and pending_media.get("file_path"):
                        executed_media = _run_direct_image_analysis(pending_media["file_path"])
                        if executed_media.get("success") and executed_media.get("detections"):
                            for d in executed_media["detections"]:
                                d["media_id"] = pending_media["media_id"]
                                d["inspection_id"] = pending_media["inspection_id"]
                                d["site"] = pending_media["site_name"]
                                d["annotated_evidence_url"] = f"/api/v1/media/{pending_media['media_id']}/annotated"
                            return executed_media

        if image_path and not detections:
            return _run_direct_image_analysis(image_path)

        formatted_detections: List[Dict[str, Any]] = []
        annotated_map: Dict[str, Dict[str, Any]] = {}
        zone_summary: Dict[str, Dict[str, Any]] = {}

        for d in detections:
            m_id = str(d["media_id"])
            m_path = d["media_path"]
            m_type = d.get("media_type") or "image"
            annotated_out = _resolve_annotated_output_path(m_path, m_id, m_type)
            annotated_url = f"/api/v1/media/{m_id}/annotated"
            zone_name = d["zone"] or "Unassigned Zone"

            if m_id not in annotated_map:
                annotated_map[m_id] = {
                    "media_id": m_id,
                    "media_path": m_path,
                    "annotated_output_path": annotated_out,
                    "annotated_evidence_url": annotated_url,
                }

            if zone_name not in zone_summary:
                zone_summary[zone_name] = {
                    "zone": zone_name,
                    "detection_count": 0,
                    "classes": [],
                }
            zone_summary[zone_name]["detection_count"] += 1
            if d["class_name"] not in zone_summary[zone_name]["classes"]:
                zone_summary[zone_name]["classes"].append(d["class_name"])

            formatted_detections.append({
                "detection_id": str(d["detection_id"]),
                "media_id": m_id,
                "inspection_id": str(d["inspection_id"]),
                "site": d["site_name"],
                "class_name": d["class_name"],
                "confidence": round(float(d["confidence"]), 4),
                "zone": d["zone"],
                "bbox_xyxy": d["bbox"],
                "frame_no": d.get("frame_no"),
                "track_id": d.get("track_id"),
                "timestamp_seconds": float(d["timestamp_seconds"]) if d.get("timestamp_seconds") is not None else 0.0,
                "detected_at": d["detected_at"].isoformat() if d.get("detected_at") else None,
                "media_path": m_path,
                "annotated_output_path": annotated_out,
                "annotated_evidence_url": annotated_url,
            })

        zone_evaluations: List[Dict[str, Any]] = []
        for f in finding_rows:
            zone_evaluations.append({
                "finding_id": str(f["finding_id"]),
                "inspection_id": str(f["inspection_id"]),
                "site": f["site_name"],
                "rule_name": f["rule_name"],
                "rule_type": f["rule_type"],
                "policy_ref": f["policy_ref"],
                "status": f["status"],
                "severity": f["severity"],
                "reasoning": f["reasoning"],
                "evidence_ids": f.get("evidence_ids") or [],
            })
        for z in zone_summary.values():
            zone_evaluations.append({
                "zone": z["zone"],
                "detection_count": z["detection_count"],
                "classes_detected": z["classes"],
                "status": "observed",
            })

        formatted_tracking: List[Dict[str, Any]] = []
        for tr in tracking_rows:
            m_id = str(tr["media_id"])
            if m_id not in annotated_map:
                annotated_map[m_id] = {
                    "media_id": m_id,
                    "media_path": tr["media_path"],
                    "annotated_output_path": _resolve_annotated_output_path(
                        tr["media_path"], m_id, tr.get("media_type")
                    ),
                    "annotated_evidence_url": f"/api/v1/media/{m_id}/annotated",
                }
            formatted_tracking.append({
                "tracking_id": str(tr["tracking_id"]),
                "media_id": m_id,
                "inspection_id": str(tr["inspection_id"]),
                "site": tr["site_name"],
                "track_id": tr["track_id"],
                "class_name": tr["class_name"],
                "start_frame": tr["start_frame"],
                "end_frame": tr["end_frame"],
                "dwell_time_seconds": round(float(tr["dwell_time_seconds"]), 2),
                "counting_line_crossed": bool(tr["counting_line_crossed"]),
            })

        formatted_classifications: List[Dict[str, Any]] = []
        for oc in classification_rows:
            formatted_classifications.append({
                "classification_id": str(oc["classification_id"]),
                "media_id": str(oc["media_id"]),
                "inspection_id": str(oc["inspection_id"]),
                "site": oc["site_name"],
                "predicted_class": oc["predicted_class"],
                "is_obstacle": bool(oc["is_obstacle"]),
                "confidence": round(float(oc["confidence"]), 4),
                "probabilities": oc.get("probabilities") or {},
                "frame_no": oc.get("frame_no"),
                "model_version": oc.get("model_version"),
                "json_path": oc.get("json_path"),
                "media_path": oc.get("media_path"),
            })

        has_any = bool(formatted_detections or zone_evaluations or formatted_tracking or formatted_classifications)
        if not has_any:
            return {
                "success": True,
                "found": False,
                "analysis_source": "retrieved",
                "count": 0,
                "detections": [],
                "classifications": [],
                "zone_evaluations": [],
                "tracking_results": [],
                "annotated_output_paths": [],
                "message": "No visual detections, obstacle classifications, zone evaluations, or tracking results found matching the given criteria.",
            }

        return {
            "success": True,
            "found": True,
            "analysis_source": "retrieved",
            "count": len(formatted_detections),
            "detections": formatted_detections,
            "classifications": formatted_classifications,
            "zone_evaluations": zone_evaluations,
            "tracking_results": formatted_tracking,
            "annotated_output_paths": list(annotated_map.values()),
        }
    except Exception as err:
        return {"success": False, "error": str(err)}
