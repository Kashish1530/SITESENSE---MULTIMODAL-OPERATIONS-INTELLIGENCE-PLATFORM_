from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agentic.core import SiteSenseAgent
from agentic.security import ToolContext, reset_tool_context, set_tool_context
from agentic.tools.query_database import (
    query_database,
    question_to_read_only_sql,
    validate_read_only_sql,
)


def _set_admin_context():
    """Merged query_database is fail-closed without an authenticated caller.

    A super_admin context mirrors the privileged internal caller the agent
    builds via ToolContext.create in production (all-sites, no company wrap).
    """
    return set_tool_context(
        ToolContext.create(user_id="admin-1", role="super_admin", all_sites=True)
    )


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows
        self.executed_sql = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql):
        self.executed_sql = sql

    def fetchall(self):
        return self._rows


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor
        self.readonly_set = None
        self.autocommit_set = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def set_session(self, readonly=None, autocommit=None):
        self.readonly_set = readonly
        self.autocommit_set = autocommit

    def cursor(self, *args, **kwargs):
        return self._cursor


class _FakeDatabaseAgentCompletions:
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            tc = SimpleNamespace(
                id="call_db_1",
                function=SimpleNamespace(
                    name="query_database",
                    arguments=json.dumps({
                        "sql": (
                            "SELECT s.name AS site, ROUND(AVG(i.pass_rate)::numeric, 2) AS avg_pass_rate "
                            "FROM inspections i JOIN sites s ON i.site_id = s.site_id GROUP BY s.name;"
                        )
                    }),
                ),
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
                usage=SimpleNamespace(total_tokens=45),
            )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            "Average compliance pass rate at Site 7 is **88.50%**.\n\n"
                            "Executed SQL: `SELECT s.name AS site, ROUND(AVG(i.pass_rate)::numeric, 2) AS avg_pass_rate "
                            "FROM inspections i JOIN sites s ON i.site_id = s.site_id GROUP BY s.name;`"
                        ),
                        tool_calls=None,
                    )
                )
            ],
            usage=SimpleNamespace(total_tokens=60),
        )


class _FakeLLMClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeDatabaseAgentCompletions())


def test_validate_read_only_sql_blocks_destructive_and_multistatement_sql():
    destructive_payloads = [
        "DROP TABLE sites;",
        "DELETE FROM findings;",
        "UPDATE inspections SET status = 'completed';",
        "INSERT INTO sites (name) VALUES ('Evil');",
        "ALTER TABLE detections ADD COLUMN hacked TEXT;",
        "TRUNCATE TABLE media;",
        "SELECT * FROM sites; DROP TABLE sites;",
        "SELECT 1; SELECT 2;",
        "/* comment */ DELETE FROM users;",
        "-- comment\nUPDATE rules SET is_active = false;",
        "COPY sites TO '/tmp/out.csv';",
        "DO $$ BEGIN DELETE FROM sites; END $$;",
    ]
    token = _set_admin_context()
    try:
        for payload in destructive_payloads:
            assert validate_read_only_sql(payload) is False, f"Expected blocked SQL: {payload}"
            res = query_database(sql=payload)
            assert res["success"] is False
            assert "prohibited" in res["error"].lower()
            assert res["sql"] == payload
    finally:
        reset_tool_context(token)


def test_query_database_uses_readonly_connection_and_returns_rows_plus_sql(monkeypatch):
    fake_cur = _FakeCursor([{"site": "Site 7", "avg_pass_rate": 88.5}])
    fake_conn = _FakeConnection(fake_cur)
    monkeypatch.setattr("agentic.tools.query_database.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.tools.query_database.psycopg2.connect", lambda url: fake_conn)

    sql = (
        "WITH recent AS (SELECT site_id, pass_rate FROM inspections) "
        "SELECT s.name AS site, AVG(r.pass_rate) AS avg_pass_rate "
        "FROM recent r JOIN sites s ON r.site_id = s.site_id GROUP BY s.name;"
    )
    token = _set_admin_context()
    try:
        res = query_database(sql=sql)
    finally:
        reset_tool_context(token)

    assert res["success"] is True
    assert fake_conn.readonly_set is True
    assert fake_conn.autocommit_set is False
    assert res["row_count"] == 1
    assert res["rows"][0]["site"] == "Site 7"
    assert res["sql"] == sql
    assert res["executed_sql"] == sql


def test_question_to_read_only_sql_covers_inspections_findings_and_detections(monkeypatch):
    fake_cur = _FakeCursor([{"site": "Site 7", "detection_count": 14}])
    fake_conn = _FakeConnection(fake_cur)
    monkeypatch.setattr("agentic.tools.query_database.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.tools.query_database.psycopg2.connect", lambda url: fake_conn)

    for q, expected_table in [
        ("What is the average compliance pass rate per site?", "inspections"),
        ("Show recent failed findings across sites", "findings"),
        ("How many YOLO detections were logged per site?", "detections"),
    ]:
        generated = question_to_read_only_sql(q)
        assert validate_read_only_sql(generated) is True
        assert expected_table in generated.lower()

    token = _set_admin_context()
    try:
        res = query_database(question="How many YOLO detections were logged per site?")
    finally:
        reset_tool_context(token)
    assert res["success"] is True
    assert "detections" in res["sql"].lower()
    assert res["executed_sql"] == res["sql"]
    assert res["rows"][0]["detection_count"] == "14"


def test_agent_executes_query_database_and_returns_sql_verification(monkeypatch):
    fake_cur = _FakeCursor([{"site": "Site 7", "avg_pass_rate": "88.50"}])
    fake_conn = _FakeConnection(fake_cur)
    monkeypatch.setattr("agentic.tools.query_database.get_db_url", lambda: "postgresql://fake/db")
    monkeypatch.setattr("agentic.tools.query_database.psycopg2.connect", lambda url: fake_conn)
    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)

    agent = SiteSenseAgent(llm_client=_FakeLLMClient())
    result = agent.run(
        question="What is the average compliance pass rate across all inspections?",
        user_id="admin-1",
        user_role="admin",
        log_run=False,
    )

    assert result["route"] == "database"
    assert len(result["tools_called"]) == 1
    tool_call = result["tools_called"][0]
    assert tool_call["tool"] == "query_database"
    assert tool_call["result"]["success"] is True
    assert "SELECT s.name AS site" in tool_call["result"]["executed_sql"]
    assert fake_conn.readonly_set is True
