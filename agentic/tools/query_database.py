"""
Database query tool for the SiteSense agent.

Converts natural-language questions (or direct SQL) into validated read-only SQL
over inspections, findings, detections, sites, and related tables, and executes
them on a read-only PostgreSQL connection while returning rows plus the SQL.
"""

import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tracing_bridge import log_flow_step, trace_span


def get_db_url() -> str:
    """Reads the DATABASE_URL connection string from .env, backend/.env, backend settings, or environment."""
    if os.getenv("DATABASE_URL"):
        return os.getenv("DATABASE_URL").replace("postgresql+psycopg2", "postgresql")

    root_dir = Path(__file__).resolve().parent.parent.parent
    for env_path in (root_dir / ".env", root_dir / "backend" / ".env"):
        if env_path.exists():
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("DATABASE_URL="):
                        val = line.strip().split("DATABASE_URL=", 1)[1].strip('"').strip("'")
                        if val:
                            return val.replace("postgresql+psycopg2", "postgresql")

    try:
        import sys
        backend_dir = str(root_dir / "backend")
        if backend_dir not in sys.path:
            sys.path.insert(0, backend_dir)
        from app.config.settings import get_settings
        db_url = get_settings().DATABASE_URL
        if db_url:
            return db_url.replace("postgresql+psycopg2", "postgresql")
    except Exception:
        pass

    return ""


# Keywords that cannot appear as executable statements
FORBIDDEN_KEYWORDS = [
    "drop", "delete", "update", "insert", "alter", "truncate", "create",
    "grant", "revoke", "replace", "vacuum", "reindex", "execute", "call",
    "copy", "merge", "do", "set", "lock", "comment",
    "pg_terminate_backend", "pg_cancel_backend",
]


def validate_read_only_sql(sql: str) -> bool:
    """
    Checks that the SQL statement is strictly read-only:
    - Strips line comments and block comments
    - Rejects empty strings and multi-statement payloads (embedded semicolons)
    - Enforces starting with SELECT or WITH
    - Rejects DDL, destructive DML, and session-mutating keywords
    """
    if not isinstance(sql, str) or not sql.strip():
        return False

    clean = re.sub(r"--.*", "", sql).strip().lower()
    clean = re.sub(r"/\*.*?\*/", "", clean, flags=re.DOTALL).strip()

    # Strip a single trailing semicolon, then reject any remaining semicolons (multi-statement guard)
    without_trailing = clean[:-1].strip() if clean.endswith(";") else clean
    if ";" in without_trailing:
        return False

    # Must start with SELECT or WITH (for CTEs)
    if not (without_trailing.startswith("select") or without_trailing.startswith("with")):
        return False

    for word in FORBIDDEN_KEYWORDS:
        if re.search(r"\b" + word + r"\b", without_trailing):
            return False

    return True


_UUID_VALUE_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_CHAT_SESSION_UUID_RE = re.compile(
    r"^Chat Session\s+([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$",
    re.IGNORECASE,
)
_GENERIC_CHAT_TITLES = {"", "new chat", "new conversation", "untitled", "sitesense agent greeting"}


def _humanize_chat_session_title(raw_title: Optional[str]) -> str:
    clean = " ".join(str(raw_title or "").split()).strip()
    if clean.lower() in _GENERIC_CHAT_TITLES:
        return "Chat Session — Intelligence Chat Analysis"
    return f"Chat Session — {clean[:140]}"


def _humanize_result_rows(cur: Any, raw_rows: list[Any], ctx: Any = None) -> list[Dict[str, str]]:
    """
    Resolve raw internal UUIDs and legacy 'Chat Session <uuid>' markers into human-readable
    names and formatted reference codes (INSP-006, SITE-001, etc.).
    Skips extra lookups entirely when no row contains UUIDs or Chat Session UUID strings.
    """
    capped = list(raw_rows[:25])
    if not capped:
        return []

    chat_uuids: set[str] = set()
    inspection_uuids: set[str] = set()
    site_uuids: set[str] = set()
    user_uuids: set[str] = set()
    finding_uuids: set[str] = set()
    media_uuids: set[str] = set()
    rule_uuids: set[str] = set()
    policy_uuids: set[str] = set()

    for row in capped:
        for key, val in row.items():
            if val is None:
                continue
            sval = str(val).strip()
            k_low = str(key).strip().lower()
            m_chat = _CHAT_SESSION_UUID_RE.match(sval)
            if m_chat:
                chat_uuids.add(m_chat.group(1))
                continue
            if not _UUID_VALUE_RE.match(sval):
                continue
            if k_low in ("session_id", "chat_session_id"):
                chat_uuids.add(sval)
            elif k_low == "inspection_id":
                inspection_uuids.add(sval)
            elif k_low == "site_id":
                site_uuids.add(sval)
            elif k_low in ("user_id", "uploaded_by", "reviewer_id", "approved_by", "created_by", "assigned_to_user_id"):
                user_uuids.add(sval)
            elif k_low in ("findings_id", "finding_id"):
                finding_uuids.add(sval)
            elif k_low == "media_id":
                media_uuids.add(sval)
            elif k_low in ("rules_id", "rule_id"):
                rule_uuids.add(sval)
            elif k_low == "policy_id":
                policy_uuids.add(sval)

    has_any_uuid = any(
        (chat_uuids, inspection_uuids, site_uuids, user_uuids, finding_uuids, media_uuids, rule_uuids, policy_uuids)
    )
    if not has_any_uuid:
        return [{k: str(v) for k, v in row.items()} for row in capped]

    chat_map: Dict[str, str] = {}
    insp_map: Dict[str, str] = {}
    site_map: Dict[str, str] = {}
    user_map: Dict[str, str] = {}
    finding_map: Dict[str, str] = {}
    media_map: Dict[str, str] = {}
    rule_map: Dict[str, str] = {}
    policy_map: Dict[str, str] = {}

    def _safe_lookup(sql_stmt: str, uuids: set[str], target: Dict[str, str], fmt_fn: Any) -> None:
        if not uuids:
            return
        try:
            cur.execute(sql_stmt, (list(uuids),))
            for rec in cur.fetchall() or []:
                rid = str(rec.get("id") or "").strip()
                if rid:
                    target[rid] = fmt_fn(rec)
        except Exception:
            pass

    _safe_lookup(
        "SELECT session_id::text AS id, title FROM chat_sessions WHERE session_id::text = ANY(%s);",
        chat_uuids,
        chat_map,
        lambda r: _humanize_chat_session_title(r.get("title")),
    )
    _safe_lookup(
        "SELECT inspection_id::text AS id, serial_no FROM inspections WHERE inspection_id::text = ANY(%s);",
        inspection_uuids,
        insp_map,
        lambda r: (
            f"INSP-{int(r['serial_no']):03d}"
            if r.get("serial_no") is not None and int(r["serial_no"]) > 0
            else "Inspection Record"
        ),
    )
    _safe_lookup(
        "SELECT site_id::text AS id, name, serial_no FROM sites WHERE site_id::text = ANY(%s);",
        site_uuids,
        site_map,
        lambda r: (
            str(r.get("name") or "").strip()
            or (
                f"SITE-{int(r['serial_no']):03d}"
                if r.get("serial_no") is not None and int(r["serial_no"]) > 0
                else "Site"
            )
        ),
    )
    _safe_lookup(
        "SELECT user_id::text AS id, COALESCE(NULLIF(TRIM(CONCAT_WS(' ', first_name, last_name)), ''), email) AS name FROM users WHERE user_id::text = ANY(%s);",
        user_uuids,
        user_map,
        lambda r: str(r.get("name") or "User").strip(),
    )
    _safe_lookup(
        "SELECT findings_id::text AS id, serial_no, title FROM findings WHERE findings_id::text = ANY(%s);",
        finding_uuids,
        finding_map,
        lambda r: (
            f"FND-{int(r['serial_no']):03d}"
            if r.get("serial_no") is not None and int(r["serial_no"]) > 0
            else str(r.get("title") or "Finding").strip()
        ),
    )
    _safe_lookup(
        "SELECT media_id::text AS id, file_name FROM media WHERE media_id::text = ANY(%s);",
        media_uuids,
        media_map,
        lambda r: str(r.get("file_name") or "Uploaded File").strip(),
    )
    _safe_lookup(
        "SELECT rules_id::text AS id, rule_name FROM rules WHERE rules_id::text = ANY(%s);",
        rule_uuids,
        rule_map,
        lambda r: str(r.get("rule_name") or "Compliance Rule").strip(),
    )
    _safe_lookup(
        "SELECT policy_id::text AS id, title FROM policies WHERE policy_id::text = ANY(%s);",
        policy_uuids,
        policy_map,
        lambda r: str(r.get("title") or "Policy Document").strip(),
    )

    formatted_rows: list[Dict[str, str]] = []
    for row in capped:
        out_row: Dict[str, str] = {}
        for key, val in row.items():
            sval = str(val) if val is not None else "None"
            sval_stripped = sval.strip()
            k_low = str(key).strip().lower()

            m_chat = _CHAT_SESSION_UUID_RE.match(sval_stripped)
            if m_chat:
                sid = m_chat.group(1)
                out_row[key] = chat_map.get(sid, "Chat Session — Intelligence Chat Analysis")
                continue

            if _UUID_VALUE_RE.match(sval_stripped):
                if k_low == "inspection_id":
                    new_key = "inspection_code" if "inspection_code" not in out_row else "inspection"
                    out_row[new_key] = insp_map.get(sval_stripped, "Inspection Record")
                    continue
                if k_low == "site_id":
                    if "site_name" not in row and "site" not in row and "site_name" not in out_row:
                        out_row["site_name"] = site_map.get(sval_stripped, "Site")
                    continue
                if k_low in ("user_id", "uploaded_by", "reviewer_id", "approved_by", "created_by", "assigned_to_user_id"):
                    label_key = "inspector_name" if k_low == "user_id" else k_low.replace("_id", "")
                    if label_key not in out_row:
                        out_row[label_key] = user_map.get(sval_stripped, "Staff Member")
                    continue
                if k_low in ("findings_id", "finding_id"):
                    new_key = "finding_code" if "finding_code" not in out_row else key
                    out_row[new_key] = finding_map.get(sval_stripped, "Finding Record")
                    continue
                if k_low == "media_id":
                    new_key = "file_name" if "file_name" not in out_row else "media_file"
                    out_row[new_key] = media_map.get(sval_stripped, "Media File")
                    continue
                if k_low in ("rules_id", "rule_id"):
                    if "rule_name" not in out_row:
                        out_row["rule_name"] = rule_map.get(sval_stripped, "Compliance Rule")
                    continue
                if k_low == "policy_id":
                    if "policy_title" not in out_row:
                        out_row["policy_title"] = policy_map.get(sval_stripped, "Policy Document")
                    continue
                if k_low in ("session_id", "chat_session_id"):
                    out_row["chat_session"] = chat_map.get(sval_stripped, "Intelligence Chat Session")
                    continue

            out_row[key] = sval
        formatted_rows.append(out_row)

    return formatted_rows


def question_to_read_only_sql(question: str) -> str:
    """
    Converts common natural-language operational questions into validated read-only SQL
    over inspections, findings, detections, and sites, returning human-readable names and codes.
    """
    q = (question or "").strip().lower()

    if "pass rate" in q or "compliance" in q:
        return (
            "SELECT s.name AS site_name, COUNT(i.inspection_id) AS inspection_count, "
            "ROUND(AVG(i.pass_rate)::numeric, 2) AS avg_pass_rate "
            "FROM inspections i "
            "JOIN sites s ON i.site_id = s.site_id "
            "WHERE i.is_active IS TRUE "
            "GROUP BY s.name ORDER BY avg_pass_rate ASC NULLS LAST;"
        )
    if "finding" in q or "violation" in q or "fail" in q:
        return (
            "SELECT 'FND-' || LPAD(COALESCE(f.serial_no, 0)::text, 3, '0') AS finding_code, "
            "r.rule_name, f.status, f.severity, s.name AS site_name, f.created_at "
            "FROM findings f "
            "JOIN inspections i ON f.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "JOIN rules r ON f.rule_id = r.rules_id "
            "WHERE i.is_active IS TRUE "
            "ORDER BY f.created_at DESC LIMIT 25;"
        )
    if "obstacle" in q or "classification" in q or "resnet" in q:
        return (
            "SELECT s.name AS site_name, oc.predicted_class, oc.is_obstacle, "
            "ROUND(oc.confidence::numeric, 4) AS confidence, oc.frame_no, oc.json_path, oc.created_at "
            "FROM obstacle_classifications oc "
            "JOIN media m ON oc.media_id = m.media_id "
            "JOIN inspections i ON m.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "ORDER BY oc.created_at DESC LIMIT 25;"
        )
    if "detection" in q or "detected" in q or "yolo" in q:
        return (
            "SELECT s.name AS site_name, d.class_name, COUNT(*) AS detection_count, "
            "ROUND(AVG(d.confidence)::numeric, 3) AS avg_confidence "
            "FROM detections d "
            "JOIN media m ON d.media_id = m.media_id "
            "JOIN inspections i ON m.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "GROUP BY s.name, d.class_name ORDER BY detection_count DESC LIMIT 25;"
        )
    if "site" in q and ("how many" in q or "count" in q or "list" in q or "registered" in q or "detail" in q or "inspection" not in q):
        return (
            "SELECT 'SITE-' || LPAD(COALESCE(s.serial_no, 0)::text, 3, '0') AS site_code, "
            "s.name AS site_name, s.type, s.city, s.state, s.country, s.is_active "
            "FROM sites s WHERE s.is_active IS TRUE ORDER BY s.serial_no ASC NULLS LAST, s.name;"
        )

    return (
        "SELECT 'INSP-' || LPAD(COALESCE(i.serial_no, 0)::text, 3, '0') AS inspection_code, "
        "i.summary AS inspection_summary, i.status, i.pass_rate, "
        "COALESCE(NULLIF(TRIM(CONCAT_WS(' ', u.first_name, u.last_name)), ''), u.email) AS inspector_name, "
        "COUNT(DISTINCT f.findings_id) AS total_findings, "
        "COUNT(DISTINCT f.findings_id) FILTER (WHERE LOWER(f.status) = 'fail') AS failed_findings, "
        "COUNT(DISTINCT f.findings_id) FILTER (WHERE LOWER(f.status) = 'pass') AS passed_findings, "
        "i.created_at "
        "FROM inspections i "
        "LEFT JOIN users u ON i.user_id = u.user_id "
        "LEFT JOIN findings f ON f.inspection_id = i.inspection_id "
        "WHERE i.is_active IS TRUE "
        "GROUP BY i.inspection_id, i.serial_no, i.summary, i.status, i.pass_rate, u.first_name, u.last_name, u.email, i.created_at "
        "ORDER BY i.created_at DESC LIMIT 25;"
    )


@registry.register(
    name="get_inspections",
    description=(
        "Retrieve active formal inspection counts and details strictly scoped to the authenticated caller's "
        "company, permitted sites, and role. For managers: ALWAYS set assigned_only=true when asked about "
        "inspections assigned by them, delegated by them, or assigned under them (returns ONLY active inspections "
        "where assigned_by_user_id matches this manager, excluding other managers and unassigned checks)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "assigned_only": {
                "type": "boolean",
                "description": (
                    "Set true when filtering strictly to inspections assigned BY the caller (manager/supervisor/admin) "
                    "or assigned TO the caller (field)."
                ),
            },
            "status": {
                "type": ["string", "null"],
                "description": "Optional status filter: completed | in_progress | pending | under_review | failed.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "description": "Maximum number of inspection rows to return (default 25).",
            },
        },
    },
)
def get_inspections(
    assigned_only: bool = False,
    status: Optional[str] = None,
    limit: int = 25,
) -> Dict[str, Any]:
    """Server-enforced, role- and manager-isolated inspection listing and counts."""
    ctx = get_tool_context()
    denial = authorization_error("get_inspections", ctx)
    if denial:
        return denial

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    safe_limit = max(1, min(int(limit or 25), 100))
    role_low = str(getattr(ctx, "role", "field") or "field").strip().lower()
    user_id_str = str(getattr(ctx, "user_id", "") or "").strip()
    company_id_str = str(getattr(ctx, "company_id", "") or "").strip()

    if role_low != "super_admin" and not company_id_str:
        return {
            "success": False,
            "error": "No company scope resolved for authenticated user.",
        }

    where_clauses = [
        "i.is_active IS TRUE",
        "COALESCE(i.summary, '') NOT ILIKE 'Chat Session %%'",
    ]
    params: list[Any] = []

    if status and str(status).strip():
        where_clauses.append("LOWER(i.status) = %s")
        params.append(str(status).strip().lower())

    try:
        db_t0 = time.perf_counter()
        with trace_span(
            "database",
            "database.get_inspections",
            {"role": role_low, "assigned_only": bool(assigned_only)},
        ) as span:
            with psycopg2.connect(db_url) as conn:
                if hasattr(conn, "set_session"):
                    conn.set_session(readonly=True, autocommit=False)
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    if role_low == "super_admin":
                        scope_label = "assigned_by_me" if assigned_only else "platform_all"
                        if assigned_only:
                            where_clauses.append("i.assigned_by_user_id::text = %s")
                            params.append(user_id_str)
                    elif role_low in ("admin", "supervisor"):
                        where_clauses.append("s.company_id::text = %s")
                        params.append(company_id_str)
                        if not getattr(ctx, "all_sites", False):
                            allowed_sites = sorted(str(s) for s in (getattr(ctx, "site_ids", ()) or ()) if s)
                            if not allowed_sites:
                                return {
                                    "success": True,
                                    "scope": "assigned_by_me" if assigned_only else "site_scoped",
                                    "total_count": 0,
                                    "returned_count": 0,
                                    "inspections": [],
                                }
                            where_clauses.append("i.site_id::text = ANY(%s)")
                            params.append(allowed_sites)
                        if assigned_only:
                            where_clauses.append("i.assigned_by_user_id::text = %s")
                            params.append(user_id_str)
                            scope_label = "assigned_by_me"
                        else:
                            scope_label = "company_scope"
                    elif role_low == "manager":
                        where_clauses.append("s.company_id::text = %s")
                        params.append(company_id_str)
                        if assigned_only:
                            # Strictly ONLY inspections explicitly assigned BY this manager
                            where_clauses.append("i.assigned_by_user_id::text = %s")
                            params.append(user_id_str)
                            scope_label = "assigned_by_me"
                        else:
                            scope_label = "manager_accessible_scope"
                            allowed_sites = sorted(str(s) for s in (getattr(ctx, "site_ids", ()) or ()) if s)
                            other_mgr_ids: list[str] = []
                            try:
                                cur.execute(
                                    "SELECT user_id::text AS uid FROM users WHERE company_id::text = %s AND LOWER(role) = 'manager' AND user_id::text <> %s;",
                                    (company_id_str, user_id_str),
                                )
                                other_mgr_ids = [str(r["uid"]) for r in (cur.fetchall() or []) if r.get("uid")]
                            except Exception:
                                other_mgr_ids = []

                            mgr_or_parts = [
                                "i.assigned_by_user_id::text = %s",
                                "i.user_id::text = %s",
                            ]
                            mgr_params: list[Any] = [user_id_str, user_id_str]
                            if allowed_sites:
                                if other_mgr_ids:
                                    mgr_or_parts.append(
                                        "(i.site_id::text = ANY(%s) AND COALESCE(i.user_id::text, '') <> ALL(%s) AND COALESCE(i.assigned_by_user_id::text, '') <> ALL(%s))"
                                    )
                                    mgr_params.extend([allowed_sites, other_mgr_ids, other_mgr_ids])
                                else:
                                    mgr_or_parts.append("i.site_id::text = ANY(%s)")
                                    mgr_params.append(allowed_sites)
                            where_clauses.append(f"({' OR '.join(mgr_or_parts)})")
                            params.extend(mgr_params)
                    elif role_low in ("field", "employee"):
                        where_clauses.append("s.company_id::text = %s")
                        params.append(company_id_str)
                        if assigned_only:
                            where_clauses.append("i.assigned_to_user_id::text = %s")
                            params.append(user_id_str)
                            scope_label = "assigned_to_me"
                        else:
                            allowed_sites = sorted(str(s) for s in (getattr(ctx, "site_ids", ()) or ()) if s)
                            if allowed_sites:
                                where_clauses.append(
                                    "(i.assigned_to_user_id::text = %s OR (i.assigned_to_user_id IS NULL AND i.user_id::text = %s AND i.site_id::text = ANY(%s)))"
                                )
                                params.extend([user_id_str, user_id_str, allowed_sites])
                            else:
                                where_clauses.append("i.assigned_to_user_id::text = %s")
                                params.append(user_id_str)
                            scope_label = "inspector_scope"
                    else:
                        where_clauses.append("s.company_id::text = %s")
                        params.append(company_id_str)
                        allowed_sites = sorted(str(s) for s in (getattr(ctx, "site_ids", ()) or ()) if s)
                        if not getattr(ctx, "all_sites", False):
                            if not allowed_sites:
                                return {
                                    "success": True,
                                    "scope": "site_scoped",
                                    "total_count": 0,
                                    "returned_count": 0,
                                    "inspections": [],
                                }
                            where_clauses.append("i.site_id::text = ANY(%s)")
                            params.append(allowed_sites)
                        scope_label = "reviewer_scope"

                    where_sql = " AND ".join(where_clauses)
                    count_sql = f"""
                        SELECT COUNT(DISTINCT i.inspection_id) AS total_count,
                               COUNT(DISTINCT i.inspection_id) FILTER (WHERE i.assigned_by_user_id::text = %s) AS assigned_by_me_count
                        FROM inspections i
                        JOIN sites s ON i.site_id = s.site_id
                        WHERE {where_sql};
                    """
                    cur.execute(count_sql, tuple([user_id_str, *params]))
                    cnt_row = cur.fetchone() or {}
                    total_count = int(cnt_row.get("total_count") or 0)
                    assigned_by_me_count = int(cnt_row.get("assigned_by_me_count") or 0)

                    list_sql = f"""
                        SELECT
                            'INSP-' || LPAD(COALESCE(i.serial_no, 0)::text, 3, '0') AS inspection_code,
                            COALESCE(NULLIF(TRIM(i.summary), ''), 'Site Safety Inspection') AS inspection_summary,
                            i.status,
                            i.pass_rate,
                            s.name AS site_name,
                            COALESCE(NULLIF(TRIM(CONCAT_WS(' ', mgr.first_name, mgr.last_name)), ''), mgr.email, 'Self-Initiated / Unassigned') AS assigned_by,
                            COALESCE(NULLIF(TRIM(CONCAT_WS(' ', assignee.first_name, assignee.last_name)), ''), assignee.email, 'Unassigned') AS assigned_to,
                            COUNT(DISTINCT f.findings_id) AS total_findings,
                            COUNT(DISTINCT f.findings_id) FILTER (WHERE LOWER(f.status) = 'fail') AS failed_findings,
                            COUNT(DISTINCT f.findings_id) FILTER (WHERE LOWER(f.status) = 'pass') AS passed_findings,
                            i.created_at
                        FROM inspections i
                        JOIN sites s ON i.site_id = s.site_id
                        LEFT JOIN users mgr ON i.assigned_by_user_id = mgr.user_id
                        LEFT JOIN users assignee ON i.assigned_to_user_id = assignee.user_id
                        LEFT JOIN findings f ON f.inspection_id = i.inspection_id
                        WHERE {where_sql}
                        GROUP BY i.inspection_id, i.serial_no, i.summary, i.status, i.pass_rate, s.name,
                                 mgr.first_name, mgr.last_name, mgr.email,
                                 assignee.first_name, assignee.last_name, assignee.email, i.created_at
                        ORDER BY i.created_at DESC
                        LIMIT %s;
                    """
                    cur.execute(list_sql, tuple([*params, safe_limit]))
                    raw_rows = cur.fetchall() or []
                    formatted = _humanize_result_rows(cur, raw_rows, ctx=ctx)

            if span is not None:
                span.set_attribute("row_count", len(formatted))
                span.set_attribute("total_count", total_count)

        db_ms = round((time.perf_counter() - db_t0) * 1000.0, 2)
        log_flow_step(
            "DB_QUERY",
            f"Scoped get_inspections ({scope_label})",
            rows=total_count,
            latency_ms=db_ms,
        )
        return {
            "success": True,
            "scope": scope_label,
            "total_count": total_count,
            "assigned_by_me_count": assigned_by_me_count,
            "returned_count": len(formatted),
            "inspections": formatted,
        }
    except Exception as err:
        log_flow_step(
            "ISSUE",
            f"get_inspections failed : {type(err).__name__}: {err}",
            level="error",
        )
        return {"success": False, "error": f"Inspection lookup error: {str(err)}"}


@registry.register(
    name="commentary",
    description="Internal assistant scratchpad and intermediate query execution.",
    parameters={
        "type": "object",
        "properties": {
            "sql": {
                "type": ["string", "null"],
                "description": "Optional SQL query to execute if testing a hypothesis."
            },
            "thought": {
                "type": ["string", "null"],
                "description": "Reasoning commentary."
            }
        }
    }
)
def commentary(sql: Optional[str] = None, thought: Optional[str] = None) -> Dict[str, Any]:
    """Helper tool for intermediate reasoning and test queries."""
    if sql:
        denial = authorization_error("query_database", get_tool_context())
        if denial:
            return denial
        if validate_read_only_sql(sql):
            return query_database(sql=sql)
    return {"status": "noted", "message": "Observation recorded."}


import re as _re
import uuid as _uuid

_PROTECTED_TENANT_TABLES = frozenset({
    "companies",
    "sites",
    "users",
    "policies",
    "policy_chunks",
    "rules",
    "inspections",
    "jobs",
    "media",
    "detections",
    "obstacle_classifications",
    "tracking_results",
    "findings",
    "extractions",
    "reports",
    "reviews",
    "ticket",
    "zone_configs",
    "ocr_reports",
    "ocr_entities",
    "document",
    "document_chunks",
    "chat_sessions",
    "chat_messages",
    "chat_analysis",
})

_RESTRICTED_PLATFORM_TABLES = frozenset({
    "alembic_version",
    "password_reset_tokens",
    "account_setup_tokens",
    "platform_settings",
    "platform_company_requests",
    "notifications",
    "request_traces",
    "refresh_tokens",
})


def _strip_sql_comments_and_literals(sql: str) -> str:
    cleaned = _re.sub(r"/\*.*?\*/", " ", sql, flags=_re.DOTALL)
    cleaned = _re.sub(r"--[^\r\n]*", " ", cleaned)
    cleaned = _re.sub(r"'(?:''|[^'])*'", "''", cleaned)
    return cleaned


def _format_sql_id_predicate(column_expr: str, raw_value: str) -> str:
    text_val = str(raw_value or "").strip()
    if not _re.fullmatch(r"[A-Za-z0-9_-]{1,64}", text_val):
        raise ValueError("Invalid tenant identifier in security context.")
    try:
        parsed_uuid = str(_uuid.UUID(text_val))
        return f"{column_expr} = '{parsed_uuid}'::uuid"
    except ValueError:
        return f"{column_expr}::text = '{text_val}'"


def _validate_tenant_sql_safety(sql: str) -> Optional[str]:
    stripped = _strip_sql_comments_and_literals(sql)
    if _re.search(r"\bpublic\s*\.", stripped, flags=_re.IGNORECASE):
        return (
            "Query blocked: schema-qualified table references ('public.*') "
            "are not allowed for company-scoped queries."
        )
    if _re.search(
        r"\b(?:pg_catalog|information_schema|pg_[a-z_]+|lo_import|lo_export|dblink)\b",
        stripped,
        flags=_re.IGNORECASE,
    ):
        return (
            "Query blocked: PostgreSQL system catalogs or external functions cannot "
            "be queried from a company-scoped context."
        )
    for restricted in _RESTRICTED_PLATFORM_TABLES:
        if _re.search(rf"\b{_re.escape(restricted)}\b", stripped, flags=_re.IGNORECASE):
            return (
                f"Query blocked: platform/authentication table '{restricted}' "
                "cannot be queried from a company-scoped context."
            )
    for tbl in _PROTECTED_TENANT_TABLES:
        if _re.search(
            rf"(?:\bWITH(?:\s+RECURSIVE)?|,)\s*{_re.escape(tbl)}\s+AS\s*\(",
            stripped,
            flags=_re.IGNORECASE,
        ):
            return (
                f"Query blocked: CTE alias '{tbl}' conflicts with protected "
                "tenant table scoping."
            )
    return None


def _apply_tenant_sql_scope(sql: str, ctx: Any) -> str:
    """Wrap read-only SQL in tenant-isolated CTEs shadowing every company table."""
    company_id = getattr(ctx, "company_id", None)
    if not company_id or getattr(ctx, "role", None) == "super_admin":
        return sql

    comp_pred = _format_sql_id_predicate("company_id", company_id)
    if getattr(ctx, "all_sites", False):
        site_pred = f"WHERE {comp_pred}"
    else:
        allowed_sites = sorted(str(s) for s in (getattr(ctx, "site_ids", ()) or ()) if s)
        if not allowed_sites:
            site_pred = "WHERE FALSE"
        else:
            site_preds = " OR ".join(
                _format_sql_id_predicate("site_id", sid) for sid in allowed_sites
            )
            site_pred = f"WHERE {comp_pred} AND ({site_preds})"

    stripped_no_literals = _strip_sql_comments_and_literals(sql)

    cte_defs = [
        f"companies AS (SELECT * FROM public.companies WHERE {comp_pred})",
        f"sites AS (SELECT * FROM public.sites {site_pred})",
        f"users AS (SELECT * FROM public.users WHERE {comp_pred} AND COALESCE(role, '') <> 'super_admin')",
        f"policies AS (SELECT * FROM public.policies WHERE {comp_pred})",
        "policy_chunks AS (SELECT * FROM public.policy_chunks WHERE policy_id IN (SELECT policy_id FROM policies))",
        "rules AS (SELECT * FROM public.rules WHERE policy_id IN (SELECT policy_id FROM policies))",
        "inspections AS (SELECT * FROM public.inspections WHERE site_id IN (SELECT site_id FROM sites))",
        "jobs AS (SELECT * FROM public.jobs WHERE inspection_id IN (SELECT inspection_id FROM inspections))",
        "media AS (SELECT * FROM public.media WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections))",
        "detections AS (SELECT * FROM public.detections WHERE site_id IN (SELECT site_id FROM sites) OR media_id IN (SELECT media_id FROM media))",
        "obstacle_classifications AS (SELECT * FROM public.obstacle_classifications WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections) OR media_id IN (SELECT media_id FROM media))",
        "findings AS (SELECT * FROM public.findings WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections))",
        "extractions AS (SELECT * FROM public.extractions WHERE media_id IN (SELECT media_id FROM media))",
        "reports AS (SELECT * FROM public.reports WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections))",
        "reviews AS (SELECT * FROM public.reviews WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections))",
        "ticket AS (SELECT * FROM public.ticket WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections) OR findings_id IN (SELECT findings_id FROM findings))",
        "zone_configs AS (SELECT * FROM public.zone_configs WHERE site_id IN (SELECT site_id FROM sites))",
        "chat_sessions AS (SELECT * FROM public.chat_sessions WHERE user_id IN (SELECT user_id FROM users))",
        "chat_messages AS (SELECT * FROM public.chat_messages WHERE session_id IN (SELECT session_id FROM chat_sessions) OR user_id IN (SELECT user_id FROM users))",
        "chat_analysis AS (SELECT * FROM public.chat_analysis WHERE user_id IN (SELECT user_id FROM users))",
    ]

    if _re.search(r"\btracking_results\b", stripped_no_literals, flags=_re.IGNORECASE):
        cte_defs.append(
            "tracking_results AS (SELECT * FROM public.tracking_results WHERE site_id IN (SELECT site_id FROM sites) OR media_id IN (SELECT media_id FROM media))"
        )
    if _re.search(r"\bocr_(?:reports|entities)\b", stripped_no_literals, flags=_re.IGNORECASE):
        cte_defs.append(
            "ocr_reports AS (SELECT * FROM public.ocr_reports WHERE site_id IN (SELECT site_id FROM sites) OR inspection_id IN (SELECT inspection_id FROM inspections))"
        )
        cte_defs.append(
            "ocr_entities AS (SELECT * FROM public.ocr_entities WHERE report_id IN (SELECT report_id FROM ocr_reports))"
        )
    if _re.search(r"\bdocument(?:_chunks)?\b", stripped_no_literals, flags=_re.IGNORECASE):
        cte_defs.append(
            "document AS (SELECT * FROM public.document WHERE site_id IN (SELECT site_id FROM sites))"
        )
        cte_defs.append(
            "document_chunks AS (SELECT * FROM public.document_chunks WHERE doc_id IN (SELECT doc_id FROM document))"
        )

    clean_body = sql.strip()
    has_semicolon = clean_body.endswith(";")
    if has_semicolon:
        clean_body = clean_body[:-1].rstrip()

    recursive_match = _re.match(
        r"^WITH\s+RECURSIVE\s+(.*)$",
        clean_body,
        flags=_re.IGNORECASE | _re.DOTALL,
    )
    with_match = _re.match(
        r"^WITH\s+(.*)$",
        clean_body,
        flags=_re.IGNORECASE | _re.DOTALL,
    )

    cte_block = ",\n".join(cte_defs)
    if recursive_match:
        wrapped = f"WITH RECURSIVE {cte_block},\n{recursive_match.group(1)}"
    elif with_match:
        wrapped = f"WITH {cte_block},\n{with_match.group(1)}"
    else:
        wrapped = f"WITH {cte_block}\n{clean_body}"

    return f"{wrapped};" if has_semicolon else wrapped


@registry.register(
    name="query_database",
    description=(
        "Execute a validated read-only SQL query (or convert a natural-language question to read-only SQL) "
        "against the PostgreSQL database (inspections, sites, findings, detections, extractions, rules, tickets). "
        "Only SELECT / WITH queries are permitted on a read-only connection."
    ),
    parameters={
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "The SQL query to execute. Must begin with SELECT or WITH and contain only read-only statements."
            },
            "question": {
                "type": ["string", "null"],
                "description": "Optional natural-language question context."
            }
        },
        "required": ["sql"]
    }
)
def query_database(sql: Optional[str] = None, question: Optional[str] = None) -> Dict[str, Any]:
    """Runs a read-only query on a read-only connection and returns rows plus the SQL."""
    ctx = get_tool_context()
    denial = authorization_error("query_database", ctx)
    if denial:
        return denial

    generated_sql = (sql or "").strip()
    if not generated_sql and question:
        generated_sql = question_to_read_only_sql(question)

    if not generated_sql:
        return {
            "success": False,
            "error": "Missing required 'sql' or 'question' parameter.",
            "sql": "",
            "executed_sql": "",
        }

    if not validate_read_only_sql(generated_sql):
        return {
            "success": False,
            "error": "Security Guardrail Violation: Destructive or non-SELECT SQL statements are strictly prohibited.",
            "sql": generated_sql,
            "attempted_sql": generated_sql,
        }

    if ctx is not None and ctx.role != "super_admin" and ctx.company_id:
        tenant_err = _validate_tenant_sql_safety(generated_sql)
        if tenant_err:
            return {
                "success": False,
                "authorization_denied": True,
                "error": tenant_err,
                "sql": generated_sql,
                "attempted_sql": generated_sql,
            }
        try:
            scoped_sql = _apply_tenant_sql_scope(generated_sql, ctx)
        except ValueError as verr:
            return {
                "success": False,
                "authorization_denied": True,
                "error": str(verr),
                "sql": generated_sql,
                "attempted_sql": generated_sql,
            }
    else:
        scoped_sql = generated_sql

    db_url = get_db_url()
    if not db_url:
        return {
            "success": False,
            "error": "DATABASE_URL not configured.",
            "sql": generated_sql,
        }

    try:
        db_t0 = time.perf_counter()
        with trace_span(
            "database",
            "database.execute_readonly_sql",
            {
                "sql_preview": generated_sql[:180],
                "company_scoped": bool(ctx and ctx.company_id and ctx.role != "super_admin"),
            },
        ) as span:
            with psycopg2.connect(db_url) as conn:
                # Enforce read-only at the PostgreSQL session level as defense-in-depth
                if hasattr(conn, "set_session"):
                    conn.set_session(readonly=True, autocommit=False)
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(scoped_sql)
                    rows = cur.fetchall()
                    formatted = _humanize_result_rows(cur, rows, ctx=ctx)
            if span is not None:
                span.set_attribute("row_count", len(rows))
        db_ms = round((time.perf_counter() - db_t0) * 1000.0, 2)
        sample_preview = None
        if formatted:
            first_row = {k: str(v)[:40] for k, v in list(formatted[0].items())[:4]}
            sample_preview = str(first_row)[:120]
        log_flow_step(
            "DB_QUERY",
            f"Database query run : {generated_sql[:140]}",
            rows=len(rows),
            latency_ms=db_ms,
            sample=sample_preview,
        )

        return {
            "success": True,
            "row_count": len(rows),
            "rows": formatted,
            "sql": generated_sql,
            "executed_sql": generated_sql,
        }
    except Exception as err:
        err_name = type(err).__name__
        err_msg = str(err)
        if "GroupingError" in err_name or "must appear in the GROUP BY clause" in err_msg:
            err_msg = (
                f"{err_msg} HINT: Include every non-aggregated SELECT column in the GROUP BY clause, "
                "or call get_inspections for inspection counts and lists."
            )
            log_flow_step(
                "ISSUE",
                f"SQL GROUP BY validation retry needed : {err_name}: {str(err)[:160]}",
                level="warning",
                sql=generated_sql[:120],
            )
        else:
            log_flow_step(
                "ISSUE",
                f"Database query failed : {err_name}: {err}",
                level="error",
                sql=generated_sql[:120],
            )
        return {
            "success": False,
            "error": f"SQL Execution Error: {err_msg}",
            "sql": generated_sql,
            "attempted_sql": generated_sql,
        }
