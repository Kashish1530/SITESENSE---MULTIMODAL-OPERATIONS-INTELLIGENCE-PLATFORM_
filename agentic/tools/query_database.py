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


def question_to_read_only_sql(question: str) -> str:
    """
    Converts common natural-language operational questions into validated read-only SQL
    over inspections, findings, detections, and sites.
    """
    q = (question or "").strip().lower()

    if "pass rate" in q or "compliance" in q:
        return (
            "SELECT s.name AS site, COUNT(i.inspection_id) AS inspection_count, "
            "ROUND(AVG(i.pass_rate)::numeric, 2) AS avg_pass_rate "
            "FROM inspections i "
            "JOIN sites s ON i.site_id = s.site_id "
            "GROUP BY s.name ORDER BY avg_pass_rate ASC NULLS LAST;"
        )
    if "finding" in q or "violation" in q or "fail" in q:
        return (
            "SELECT s.name AS site, r.rule_name, f.status, f.severity, f.created_at "
            "FROM findings f "
            "JOIN inspections i ON f.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "JOIN rules r ON f.rule_id = r.rules_id "
            "ORDER BY f.created_at DESC LIMIT 25;"
        )
    if "obstacle" in q or "classification" in q or "resnet" in q:
        return (
            "SELECT s.name AS site, oc.predicted_class, oc.is_obstacle, "
            "ROUND(oc.confidence::numeric, 4) AS confidence, oc.frame_no, oc.json_path, oc.created_at "
            "FROM obstacle_classifications oc "
            "JOIN media m ON oc.media_id = m.media_id "
            "JOIN inspections i ON m.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "ORDER BY oc.created_at DESC LIMIT 25;"
        )
    if "detection" in q or "detected" in q or "yolo" in q:
        return (
            "SELECT s.name AS site, d.class_name, COUNT(*) AS detection_count, "
            "ROUND(AVG(d.confidence)::numeric, 3) AS avg_confidence "
            "FROM detections d "
            "JOIN media m ON d.media_id = m.media_id "
            "JOIN inspections i ON m.inspection_id = i.inspection_id "
            "JOIN sites s ON i.site_id = s.site_id "
            "GROUP BY s.name, d.class_name ORDER BY detection_count DESC LIMIT 25;"
        )
    if "site" in q and ("how many" in q or "count" in q or "list" in q or "registered" in q):
        return "SELECT site_id, name, type, city, state, country, is_active FROM sites ORDER BY name;"

    return (
        "SELECT i.inspection_id, s.name AS site, i.status, i.pass_rate, i.created_at "
        "FROM inspections i "
        "JOIN sites s ON i.site_id = s.site_id "
        "ORDER BY i.created_at DESC LIMIT 25;"
    )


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
            if span is not None:
                span.set_attribute("row_count", len(rows))
        db_ms = round((time.perf_counter() - db_t0) * 1000.0, 2)
        sample_preview = None
        if rows:
            first_row = {k: str(v)[:40] for k, v in list(rows[0].items())[:4]}
            sample_preview = str(first_row)[:120]
        log_flow_step(
            "DB_QUERY",
            f"Database query run : {generated_sql[:140]}",
            rows=len(rows),
            latency_ms=db_ms,
            sample=sample_preview,
        )

        # Format and cap rows to prevent overflowing model context window
        formatted = [{k: str(v) for k, v in row.items()} for row in rows[:25]]

        return {
            "success": True,
            "row_count": len(rows),
            "rows": formatted,
            "sql": generated_sql,
            "executed_sql": generated_sql,
        }
    except Exception as err:
        log_flow_step(
            "ISSUE",
            f"Database query failed : {type(err).__name__}: {err}",
            level="error",
            sql=generated_sql[:120],
        )
        return {
            "success": False,
            "error": f"SQL Execution Error: {str(err)}",
            "sql": generated_sql,
            "attempted_sql": generated_sql,
        }
