"""Tests for Feature 4.7: Tool - generate_report conversational execution & artifact location."""

import json
from pathlib import Path
import sys
import types
import uuid

import fitz  # PyMuPDF

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import agentic.core as agent_core
from agentic.router import route_query
from agentic.tools import registry
from agentic.tools.generate_report import REPORT_OUTPUT_DIR, generate_report
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.system import Report
from app.models.users_sites import Company, Site, User


def _build_fake_psycopg2_for_report(inspection_id: str, site_name: str, media_path: str):
    finding_id = str(uuid.uuid4())
    media_id = str(uuid.uuid4())
    ev_id = str(uuid.uuid4())
    extraction_id = str(uuid.uuid4())
    ticket_id = str(uuid.uuid4())

    class _FakeCursor:
        def __init__(self):
            self._mode = ""
            self.executed_sqls = []

        def execute(self, sql, params=None):
            s = " ".join(str(sql).split()).lower()
            self.executed_sqls.append((s, params))
            assert "m.annotated_path" not in s
            if "insert into reports" in s:
                assert "report_type" in s and "file_size_bytes" not in s
            if "from inspections i" in s:
                self._mode = "insp"
            elif "from findings f" in s:
                self._mode = "findings"
            elif "from extractions e" in s:
                self._mode = "extractions"
            elif "from tickets t" in s:
                self._mode = "tickets"
            else:
                self._mode = "other"

        def fetchone(self):
            if self._mode == "insp":
                return {
                    "id": inspection_id,
                    "site_id": str(uuid.uuid4()),
                    "created_at": "2026-12-07 10:00:00",
                    "status": "completed",
                    "site_name": site_name,
                    "location": "Houston, TX",
                    "inspector": "Lead Auditor",
                }
            return None

        def fetchall(self):
            if self._mode == "findings":
                return [
                    {
                        "finding_id": finding_id,
                        "status": "fail",
                        "severity": "high",
                        "title": "Unobstructed Emergency Exit Violation",
                        "reasoning": "Pallet blocking east emergency exit doorway.",
                        "media_id": media_id,
                        "evidence_ids": [ev_id],
                        "media_path": media_path,
                        "rule_name": "Walkway Clearance",
                        "policy_ref": "WHP-004",
                        "rule_description": "Maintain 1.2m clear egress width.",
                    }
                ]
            if self._mode == "extractions":
                return [
                    {
                        "extraction_id": extraction_id,
                        "media_id": media_id,
                        "field_name": "document_number",
                        "value": "WP-4701",
                        "value_type": "string",
                        "confidence": 0.96,
                        "status": "auto_approved",
                    }
                ]
            if self._mode == "tickets":
                return [
                    {
                        "ticket_id": ticket_id,
                        "finding_id": finding_id,
                        "title": "Clear blocked emergency exit",
                        "status": "proposed",
                        "priority": "high",
                    }
                ]
            return []

        def close(self):
            return None

    class _FakeConn:
        def cursor(self, **_kw):
            return _FakeCursor()

        def commit(self):
            return None

        def rollback(self):
            return None

        def close(self):
            return None

    return _FakeConn(), ev_id, finding_id


def test_conversational_agent_generates_evidence_linked_report_and_returns_download_location(
    client, monkeypatch, tmp_path
):
    """4.7 AC: Asking agent to produce a report triggers generate_report and returns downloadable PDF location."""
    insp_id = str(uuid.uuid4())
    site_name = f"North Logistics Hub {insp_id[:6]}"
    media_path = f"inspections/{insp_id}/annotated_bay.jpg"
    fake_conn, ev_id, _finding_id = _build_fake_psycopg2_for_report(insp_id, site_name, media_path)

    import agentic.tools.generate_report as gr_mod

    monkeypatch.setattr(gr_mod, "get_db_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(gr_mod.psycopg2, "connect", lambda *_a, **_kw: fake_conn)
    monkeypatch.setattr(gr_mod, "REPORT_OUTPUT_DIR", tmp_path)

    # Confirm router directs conversational report prompt cleanly to 'hybrid'
    routing = route_query(f"Generate an inspection report for inspection {insp_id}")
    assert routing["route"] == "hybrid"

    turn = {"n": 0}

    def _fake_groq_create(**kwargs):
        turn["n"] += 1
        if turn["n"] == 1:
            tc = types.SimpleNamespace(
                id="call_gen_rep_1",
                function=types.SimpleNamespace(
                    name="generate_report",
                    arguments=json.dumps({"inspection_id": insp_id, "export_pdf": True}),
                ),
            )
            msg = types.SimpleNamespace(content="", tool_calls=[tc])
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=types.SimpleNamespace(total_tokens=140))

        # Second call verifies tool observation includes document location at the top
        user_obs_msg = kwargs["messages"][-1]["content"]
        assert f"/api/v1/reports/files/REP-{insp_id[:8].upper()}.pdf" in user_obs_msg
        msg = types.SimpleNamespace(
            content=(
                f"Generated compliance report `REP-{insp_id[:8].upper()}` for **{site_name}** "
                f"(0/1 checks passed; evidence `{ev_id}` linked). "
                f"Download location: `/api/v1/reports/files/REP-{insp_id[:8].upper()}.pdf`."
            ),
            tool_calls=None,
        )
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=types.SimpleNamespace(total_tokens=160))

    fake_llm = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=_fake_groq_create)))
    monkeypatch.setattr(agent_core, "has_indexed_knowledge_pdfs", lambda: True)

    agent = agent_core.SiteSenseAgent(llm_client=fake_llm)
    agent.api_key = "test-key"
    res = agent.run(
        question=f"Generate a compliance report for inspection {insp_id}",
        user_id="report-test-admin",
        use_cache=False,
        log_run=False,
    )

    assert res["route"] == "hybrid"
    tool_calls = [t for t in res["tools_called"] if t.get("tool") == "generate_report"]
    assert len(tool_calls) == 1
    rep_result = tool_calls[0]["result"]
    assert rep_result["success"] is True
    expected_url = f"/api/v1/reports/files/REP-{insp_id[:8].upper()}.pdf"
    assert rep_result["download_url"] == expected_url
    assert rep_result["document_location"] == expected_url
    assert expected_url in res["answer"]

    pdf_file = Path(rep_result["pdf_path"])
    assert pdf_file.is_file()
    with fitz.open(str(pdf_file)) as doc:
        pdf_text = "\n".join(page.get_text() for page in doc)
    assert site_name in pdf_text
    assert ev_id in pdf_text
    assert "WP-4701" in pdf_text

    # Also verify /api/v1/reports/files/{filename} serves the generated PDF binary
    monkeypatch.setattr(REPORT_OUTPUT_DIR.__class__, "__truediv__", REPORT_OUTPUT_DIR.__class__.__truediv__)
    copied_in_default = REPORT_OUTPUT_DIR / pdf_file.name
    copied_in_default.write_bytes(pdf_file.read_bytes())
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:8]
        # The agent-report download endpoint now authorizes against the Report
        # row owning the file and denies files with no row, so seed a
        # same-company site + Report(generated_by=user) for this download.
        company = Company(id=uuid.uuid4(), name=f"Report47 Co {suffix}", code=f"R47{suffix.upper()}")
        site = Site(
            id=uuid.uuid4(),
            name=f"Report47 Site {suffix}",
            type="warehouse",
            location="Houston, TX",
            company_id=company.id,
            active=True,
        )
        user = User(
            email=f"rep47_{suffix}@sitesense.io",
            full_name="Report 47 User",
            role="manager",
            password_hash=hash_password("Pass47@2026"),
            company_id=company.id,
        )
        db.add(company)
        db.flush()
        db.add_all([site, user])
        db.flush()
        db.add(
            Report(
                format="pdf",
                file_path=str(copied_in_default),
                site_id=site.id,
                generated_by=user.id,
            )
        )
        db.commit()
        token = create_access_token(str(user.id), user.email, "manager")
    finally:
        db.close()

    try:
        dl = client.get(expected_url, headers={"Authorization": f"Bearer {token}"})
        assert dl.status_code == 200
        assert dl.content.startswith(b"%PDF-")
    finally:
        copied_in_default.unlink(missing_ok=True)


def test_generate_report_handles_prefix_and_missing_inspection(monkeypatch, tmp_path):
    """4.7: generate_report resolves UUID prefixes/latest cleanly and returns clear error on unknown ID."""
    insp_id = str(uuid.uuid4())
    fake_conn, _, _ = _build_fake_psycopg2_for_report(insp_id, "Prefix Site", "inspections/x/a.jpg")

    import agentic.tools.generate_report as gr_mod

    monkeypatch.setattr(gr_mod, "get_db_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(gr_mod.psycopg2, "connect", lambda *_a, **_kw: fake_conn)
    monkeypatch.setattr(gr_mod, "REPORT_OUTPUT_DIR", tmp_path)

    from agentic.security import ToolContext, reset_tool_context, set_tool_context

    ctx_token = set_tool_context(ToolContext.create("report-test-admin", "admin", all_sites=True))
    try:
        res = registry.execute("generate_report", {"inspection_id": insp_id[:8], "export_pdf": True})
        assert res["success"] is True
        assert res["result"]["report_id"] == f"REP-{insp_id[:8].upper()}"
        assert res["result"]["download_url"].endswith(f"REP-{insp_id[:8].upper()}.pdf")

        # Missing inspection check
        class _EmptyCur:
            def execute(self, *_a):
                return None

            def fetchone(self):
                return None

            def close(self):
                return None

        class _EmptyConn:
            def cursor(self, **_kw):
                return _EmptyCur()

            def close(self):
                return None

        monkeypatch.setattr(gr_mod.psycopg2, "connect", lambda *_a, **_kw: _EmptyConn())
        missing = generate_report("nonexistent-id", export_pdf=False)
        assert missing["success"] is False
        assert "not found" in missing["error"].lower()
    finally:
        reset_tool_context(ctx_token)
