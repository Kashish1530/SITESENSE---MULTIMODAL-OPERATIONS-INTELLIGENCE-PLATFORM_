"""SEC07-04 regression tests: agent cache isolation and tool authorization.

These tests do not connect to PostgreSQL or Neon. Database-backed tools are
exercised with small in-memory fakes so the tests can assert both the
fail-closed authorization decisions and the SQL scope predicates that are
built from the trusted caller context.
"""

import os
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

# The agent packages live at the project root; backend/tests is two levels down.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ``agentic.core`` calls ``load_dotenv`` at import time. Snapshot the test
# environment and restore it afterwards so this module cannot leak REDIS_URL or
# other production values into unrelated tests (for example the settings
# validation in test_login_rate_limiter).
_ENV_SNAPSHOT = dict(os.environ)

import agentic.core as core_module
import agentic.tools.analyse_media as analyse_media_module
import agentic.tools.generate_report as generate_report_module
import agentic.tools.query_database as query_database_module
import agentic.tools.raise_ticket as raise_ticket_module
import agentic.tools.review_extractions as review_extractions_module
from agentic.security import (
    ToolContext,
    get_tool_context,
    reset_tool_context,
    set_tool_context,
)
from agentic.tools.analyse_media import analyse_media
from agentic.tools.generate_report import generate_report
from agentic.tools.query_database import commentary, query_database, validate_read_only_sql
from agentic.tools.raise_ticket import raise_ticket
from agentic.tools.registry import registry
from agentic.tools.review_extractions import review_extractions
from genai.caching.cache_manager import SemanticCacheManager

# Undo any variables injected by dotenv during the imports above.
os.environ.clear()
os.environ.update(_ENV_SNAPSHOT)


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


@contextmanager
def active_context(ctx):
    """Set a trusted tool context for the duration of a test block."""
    token = set_tool_context(ctx)
    try:
        yield
    finally:
        reset_tool_context(token)


@pytest.fixture(autouse=True)
def _clear_context():
    token = set_tool_context(None)
    try:
        yield
    finally:
        reset_tool_context(token)


class _RecordingCache:
    def __init__(self):
        self.gets = []
        self.puts = []

    def get(self, query, query_embedding=None, scope=""):
        self.gets.append((query, scope))
        return False, None, "miss"

    def put(self, query, data, cost=0.0, latency=0.0, query_embedding=None, scope=""):
        self.puts.append((query, scope))


class _FakeCursor:
    def __init__(self, results=None):
        self._results = list(results or [])
        self.executions = []

    def execute(self, sql, params=None):
        self.executions.append((sql, params))

    def fetchall(self):
        if not self._results:
            return []
        value = self._results.pop(0)
        return value if isinstance(value, list) else []

    def fetchone(self):
        if not self._results:
            return None
        return self._results.pop(0)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.autocommit = False
        self.set_session_kwargs = None
        self.closed = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    def set_session(self, **kwargs):
        self.set_session_kwargs = kwargs

    def close(self):
        self.closed = True

    def commit(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _install_fake_db(monkeypatch, module, results=None):
    cursor = _FakeCursor(results=results)
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(module, "get_db_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(module.psycopg2, "connect", lambda url: connection)
    return cursor, connection


def _context(role="field", user="user-1", site_ids=(), all_sites=None, company_id=None):
    return ToolContext.create(
        user,
        role,
        site_ids=site_ids,
        all_sites=all_sites,
        company_id=company_id,
    )


# ---------------------------------------------------------------------------
# 1-4: Semantic cache authorization ordering and partitioning
# ---------------------------------------------------------------------------


def test_cache_lookup_requires_trusted_context(monkeypatch):
    """No cache read may happen before a trusted caller context exists."""
    spy = _RecordingCache()
    monkeypatch.setattr(core_module, "cache_manager", spy)
    monkeypatch.setattr(
        core_module, "route_query", lambda *args, **kwargs: {"route": "general"}
    )

    agent = core_module.SiteSenseAgent()
    agent.api_key = None
    agent.run("hello", user_id=None, tool_context=None, use_cache=True)

    assert spy.gets == []
    assert spy.puts == []


def test_cache_lookup_uses_context_scope(monkeypatch):
    """A context-bearing run passes the full authorization scope to the cache."""
    spy = _RecordingCache()
    monkeypatch.setattr(core_module, "cache_manager", spy)
    monkeypatch.setattr(
        core_module, "route_query", lambda *args, **kwargs: {"route": "general"}
    )

    agent = core_module.SiteSenseAgent()
    agent.api_key = None
    ctx = _context(
        "field",
        user="user-cache",
        site_ids=["site-a"],
        company_id="company-abc",
    )
    agent.run("hello", tool_context=ctx, use_cache=True)

    assert spy.gets, "expected a scoped cache lookup"
    _, scope = spy.gets[0]
    assert "user=user-cache" in scope
    assert "role=field" in scope
    assert "sites=site-a" in scope
    assert "all_sites=0" in scope
    assert "company=company-abc" in scope


def test_cache_fails_closed_without_company_context(monkeypatch):
    """A context without a company must not reuse cached tenant data."""
    spy = _RecordingCache()
    monkeypatch.setattr(core_module, "cache_manager", spy)
    monkeypatch.setattr(
        core_module, "route_query", lambda *args, **kwargs: {"route": "general"}
    )

    agent = core_module.SiteSenseAgent()
    agent.api_key = None
    ctx = _context("field", user="user-no-company", site_ids=["site-a"])
    agent.run("hello", tool_context=ctx, use_cache=True)

    assert spy.gets == []
    assert spy.puts == []


def test_exact_cache_is_partitioned_by_user_role_and_site(monkeypatch):
    cache = SemanticCacheManager()
    cache.put("same question", {"answer": "secret"}, scope="user=a|role=field|sites=s1")

    hit, _, _ = cache.get("same question", scope="user=b|role=field|sites=s1")
    assert hit is False

    hit, _, _ = cache.get("same question", scope="user=a|role=admin|sites=s1")
    assert hit is False

    hit, _, _ = cache.get("same question", scope="user=a|role=field|sites=s2")
    assert hit is False

    hit, data, match = cache.get(
        "same question", scope="user=a|role=field|sites=s1"
    )
    assert hit is True
    assert data == {"answer": "secret"}
    assert match == "exact_match"


def test_semantic_cache_respects_scope(monkeypatch):
    cache = SemanticCacheManager(semantic_threshold=0.99)
    embedding = [1.0, 0.0, 0.0]
    cache.put(
        "policy question",
        {"answer": "scoped"},
        query_embedding=embedding,
        scope="user=a|role=field|sites=s1",
    )

    hit, _, _ = cache.get(
        "policy question reworded",
        query_embedding=embedding,
        scope="user=b|role=field|sites=s1",
    )
    assert hit is False

    hit, data, match = cache.get(
        "policy question reworded",
        query_embedding=embedding,
        scope="user=a|role=field|sites=s1",
    )
    assert hit is True
    assert data == {"answer": "scoped"}
    assert match.startswith("semantic_match")


# ---------------------------------------------------------------------------
# 5-7: query_database requires privileged, all-sites, trusted context
# ---------------------------------------------------------------------------


def test_query_database_denied_without_context():
    result = query_database("SELECT 1")
    assert result["success"] is False
    assert result["authorization_denied"] is True
    assert "missing authenticated caller context" in result["error"]


def test_query_database_denied_for_field_role():
    with active_context(_context("field", site_ids=["site-a"])):
        result = query_database("SELECT 1")
    assert result["authorization_denied"] is True
    assert "role is not permitted" in result["error"]


def test_query_database_denied_for_site_partial_privileged_role():
    # A manager is in DB_ROLES but must also have an unrestricted site scope.
    with active_context(_context("manager", site_ids=["site-a"], all_sites=False)):
        result = query_database("SELECT 1")
    assert result["authorization_denied"] is True
    assert "unrestricted site scope" in result["error"]


def test_query_database_uses_read_only_transaction(monkeypatch):
    cursor, connection = _install_fake_db(
        monkeypatch, query_database_module, results=[[{"value": 1}]]
    )
    with active_context(_context("admin", all_sites=True)):
        result = query_database("SELECT 1;")

    assert result["success"] is True
    assert result["row_count"] == 1
    assert connection.set_session_kwargs == {"readonly": True, "autocommit": False}
    assert cursor.executions[0][0] == "SELECT 1;"


def test_query_database_rejects_stacked_statements():
    assert validate_read_only_sql("SELECT 1; DELETE FROM users") is False
    with active_context(_context("admin", all_sites=True)):
        result = query_database("SELECT 1; DELETE FROM users")
    assert result["success"] is False
    assert "Guardrail Violation" in result["error"]


# ---------------------------------------------------------------------------
# 8-9: commentary cannot bypass query_database authorization
# ---------------------------------------------------------------------------


def test_commentary_sql_requires_query_database_authorization():
    with active_context(_context("field", site_ids=["site-a"])):
        result = commentary(sql="SELECT 1")
    assert result["authorization_denied"] is True
    assert "query_database" in result["error"]


def test_commentary_sql_denied_without_context():
    result = commentary(sql="SELECT 1")
    assert result["authorization_denied"] is True
    assert "commentary" in result["error"]


def test_commentary_sql_allowed_only_for_privileged_all_sites(monkeypatch):
    _cursor, _connection = _install_fake_db(
        monkeypatch, query_database_module, results=[[{"value": 42}]]
    )
    with active_context(_context("admin", all_sites=True)):
        result = commentary(sql="SELECT 42")

    assert result["success"] is True
    assert result["row_count"] == 1
    assert result["executed_sql"] == "SELECT 42"


def test_commentary_without_sql_is_plain_scratchpad():
    with active_context(_context("field", site_ids=["site-a"])):
        result = commentary(thought="check later")
    assert result == {"status": "noted", "message": "Observation recorded."}


# ---------------------------------------------------------------------------
# 10: analyse_media is authenticated and site-scoped
# ---------------------------------------------------------------------------


def test_analyse_media_requires_context():
    result = analyse_media()
    assert result["authorization_denied"] is True
    assert "missing authenticated caller context" in result["error"]


def test_analyse_media_rejects_cross_site_uuid():
    other_site = str(uuid.uuid4())
    with active_context(_context("field", site_ids=["site-a"])):
        result = analyse_media(site_id=other_site)
    assert result["authorization_denied"] is True
    assert "outside your authorized scope" in result["error"]


def test_analyse_media_filters_query_by_site_scope(monkeypatch):
    cursor, _connection = _install_fake_db(
        monkeypatch, analyse_media_module, results=[[]]
    )
    with active_context(_context("field", site_ids=["site-a"])):
        result = analyse_media(site_id="Site A")

    assert result["success"] is True
    assert result["found"] is False
    sql, params = cursor.executions[0]
    assert "s.site_id::text = ANY(%s)" in sql
    assert params[0] == ["site-a"]


# ---------------------------------------------------------------------------
# 11: privileged write/artefact tools enforce role and site scope
# ---------------------------------------------------------------------------


def test_generate_report_denied_for_field_role():
    with active_context(_context("field", site_ids=["site-a"])):
        result = generate_report(str(uuid.uuid4()))
    assert result["authorization_denied"] is True
    assert "role is not permitted" in result["error"]


def test_generate_report_rejects_inspection_on_other_site(monkeypatch):
    inspection_id = "11111111-1111-1111-1111-111111111111"
    _install_fake_db(
        monkeypatch,
        generate_report_module,
        results=[
            {
                "id": inspection_id,
                "site_id": "site-b",
                "created_at": "2026-01-01",
                "status": "completed",
                "site_name": "Other Site",
                "location": "Remote",
                "inspector": "Inspector",
            }
        ],
    )
    with active_context(_context("manager", site_ids=["site-a"], all_sites=False)):
        result = generate_report(inspection_id)
    assert result["authorization_denied"] is True
    assert "outside your authorized scope" in result["error"]


def test_raise_ticket_denied_for_field_role():
    with active_context(_context("field", site_ids=["site-a"])):
        result = raise_ticket(str(uuid.uuid4()), "fix it")
    assert result["authorization_denied"] is True
    assert "role is not permitted" in result["error"]


def test_raise_ticket_rejects_finding_on_other_site(monkeypatch):
    finding_id = "22222222-2222-2222-2222-222222222222"
    cursor, _connection = _install_fake_db(
        monkeypatch,
        raise_ticket_module,
        results=[
            {
                "id": finding_id,
                "inspection_id": "33333333-3333-3333-3333-333333333333",
                "status": "fail",
                "rule_id": "44444444-4444-4444-4444-444444444444",
                "site_id": "site-b",
            }
        ],
    )
    with active_context(_context("manager", site_ids=["site-a"], all_sites=False)):
        result = raise_ticket(finding_id, "fix it")

    assert result["authorization_denied"] is True
    assert "outside your authorized scope" in result["error"]
    # Only the finding lookup ran; no INSERT was attempted.
    assert len(cursor.executions) == 1


# ---------------------------------------------------------------------------
# 12: review_extractions requires review role and site scope
# ---------------------------------------------------------------------------


def test_review_extractions_denied_for_field_role():
    with active_context(_context("field", site_ids=["site-a"])):
        result = review_extractions()
    assert result["authorization_denied"] is True
    assert "role is not permitted" in result["error"]


def test_review_extractions_filters_query_by_site_scope(monkeypatch):
    cursor, _connection = _install_fake_db(
        monkeypatch, review_extractions_module, results=[[]]
    )
    with active_context(_context("reviewer", site_ids=["site-a"])):
        result = review_extractions()

    assert result["success"] is True
    assert result["total_extracted_fields"] == 0
    sql, params = cursor.executions[0]
    assert "i.site_id::text = ANY(%s)" in sql
    assert params[0] == ["site-a"]


# ---------------------------------------------------------------------------
# Cross-cutting: arguments cannot elevate identity, context is request-scoped
# ---------------------------------------------------------------------------


def test_tool_arguments_cannot_supply_identity_or_role():
    with active_context(_context("field", site_ids=["site-a"])):
        result = registry.execute(
            "query_database",
            {"sql": "SELECT 1", "user_id": "admin", "role": "admin"},
        )
    assert result.get("authorization_denied") is True
    assert "role is not permitted" in result["error"]


def test_context_is_reset_after_agent_run(monkeypatch):
    seen = {}

    def fake_run(**kwargs):
        seen["context"] = get_tool_context()
        return {"answer": "ok", "route": "general", "tools_called": []}

    agent = core_module.SiteSenseAgent()
    monkeypatch.setattr(agent, "_run", fake_run)
    ctx = _context("field", user="request-user", site_ids=["site-a"])

    result = agent.run("hello", tool_context=ctx)

    assert result["answer"] == "ok"
    assert seen["context"] is ctx
    assert get_tool_context() is None


def test_registry_denies_protected_tool_without_context():
    result = registry.execute("query_database", {"sql": "SELECT 1"})
    assert result.get("authorization_denied") is True
    assert "missing authenticated caller context" in result["error"]
