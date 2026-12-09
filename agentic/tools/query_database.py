"""
Database query tool for the SiteSense agent.

Converts natural-language questions (or direct SQL) into validated read-only SQL
over inspections, findings, detections, sites, and related tables, and executes
them on a read-only PostgreSQL connection while returning rows plus the SQL.
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, Optional
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry
from agentic.tracing_bridge import trace_span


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
    denial = authorization_error("query_database", get_tool_context())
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

    db_url = get_db_url()
    if not db_url:
        return {
            "success": False,
            "error": "DATABASE_URL not configured.",
            "sql": generated_sql,
        }

    try:
        with trace_span(
            "database",
            "database.execute_readonly_sql",
            {"sql_preview": generated_sql[:180]},
        ) as span:
            with psycopg2.connect(db_url) as conn:
                # Enforce read-only at the PostgreSQL session level as defense-in-depth
                if hasattr(conn, "set_session"):
                    conn.set_session(readonly=True, autocommit=False)
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(generated_sql)
                    rows = cur.fetchall()
            if span is not None:
                span.set_attribute("row_count", len(rows))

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
        return {
            "success": False,
            "error": f"SQL Execution Error: {str(err)}",
            "sql": generated_sql,
            "attempted_sql": generated_sql,
        }
