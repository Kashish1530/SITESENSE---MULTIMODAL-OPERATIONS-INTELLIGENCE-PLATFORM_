"""
Database query tool for the SiteSense agent.

Validates that incoming queries are strictly read-only (SELECT / WITH) and
executes them against PostgreSQL inside a read-only transaction with safety
guards.

Both ``query_database`` and the SQL branch of ``commentary`` require the same
privileged, all-sites caller context. ``commentary`` can never be used as an
unauthenticated SQL bypass.
"""

import os
import re
from pathlib import Path
from typing import Dict, Any
import psycopg2
from psycopg2.extras import RealDictCursor

from agentic.security import authorization_error, get_tool_context
from agentic.tools.registry import registry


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


# Keywords that cannot appear as executable statements. ``into`` blocks
# ``SELECT ... INTO``, and the function names cover common side-effect helpers
# that are syntactically read-only.
FORBIDDEN_KEYWORDS = [
    "drop", "delete", "update", "insert", "alter", "truncate", "create",
    "grant", "revoke", "replace", "vacuum", "reindex", "execute", "call",
    "into", "copy", "lock", "pg_sleep", "set_config", "dblink",
    "lo_import", "lo_export",
]


def _strip_sql_comments(sql: str) -> str:
    clean = re.sub(r"--.*", "", sql or "")
    clean = re.sub(r"/\*.*?\*/", "", clean, flags=re.DOTALL)
    return clean.strip()


def validate_read_only_sql(sql: str) -> bool:
    """
    Checks that the SQL statement is strictly read-only:
    - Strips line comments and block comments
    - Enforces starting with SELECT or WITH
    - Rejects DDL, destructive DML, and multiple statements
    """
    clean = _strip_sql_comments(sql).lower()
    if not clean:
        return False

    # Must start with SELECT or WITH (for CTEs)
    if not (clean.startswith("select") or clean.startswith("with")):
        return False

    # Reject stacked statements ("SELECT 1; DELETE ..."). A single trailing
    # semicolon is harmless and allowed.
    if re.search(r";\s*\S", clean):
        return False

    for word in FORBIDDEN_KEYWORDS:
        if re.search(r"\b" + re.escape(word) + r"\b", clean):
            return False

    return True


@registry.register(
    name="commentary",
    description="Internal assistant scratchpad for reasoning notes. The optional SQL field is only accepted for privileged, all-sites callers and is subject to the same restrictions as query_database.",
    parameters={
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "Optional read-only SQL query. Requires the same privileged, all-sites authorization as query_database."
            },
            "thought": {
                "type": "string",
                "description": "Reasoning commentary."
            }
        }
    }
)
def commentary(sql: str = None, thought: str = None) -> Dict[str, Any]:
    """Helper tool for intermediate reasoning and test queries."""
    ctx = get_tool_context()
    denial = authorization_error("commentary", ctx)
    if denial:
        return denial

    if sql:
        # The SQL branch must carry exactly the query_database authorization.
        sql_denial = authorization_error("query_database", ctx)
        if sql_denial:
            return sql_denial
        return query_database(sql)

    return {"status": "noted", "message": "Observation recorded."}


@registry.register(
    name="query_database",
    description="Execute a validated read-only SQL query against the Neon PostgreSQL database (inspections, sites, findings, detections, extractions, rules, tickets). Only SELECT queries are permitted. Admin/Supervisor/Manager roles with unrestricted site scope only.",
    parameters={
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "The SQL query to execute. Must begin with SELECT and contain only read-only statements."
            }
        },
        "required": ["sql"]
    }
)
def query_database(sql: str) -> Dict[str, Any]:
    """Runs a read-only query and formats rows as string dicts for LLM consumption."""
    ctx = get_tool_context()
    denial = authorization_error("query_database", ctx)
    if denial:
        return denial

    if not validate_read_only_sql(sql):
        return {
            "success": False,
            "error": "Security Guardrail Violation: Destructive or non-SELECT SQL statements are strictly prohibited.",
            "attempted_sql": sql
        }

    db_url = get_db_url()
    if not db_url:
        return {"success": False, "error": "DATABASE_URL not configured."}

    try:
        with psycopg2.connect(db_url) as conn:
            # Database-enforced read-only transaction in addition to the
            # syntactic validator above.
            conn.set_session(readonly=True, autocommit=False)
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql)
                rows = cur.fetchall()

        # Format and cap rows to prevent overflowing model context window
        formatted = [{k: str(v) for k, v in row.items()} for row in rows[:25]]

        return {
            "success": True,
            "row_count": len(rows),
            "rows": formatted,
            "executed_sql": sql
        }
    except Exception as err:
        return {
            "success": False,
            "error": f"SQL Execution Error: {str(err)}",
            "attempted_sql": sql
        }
