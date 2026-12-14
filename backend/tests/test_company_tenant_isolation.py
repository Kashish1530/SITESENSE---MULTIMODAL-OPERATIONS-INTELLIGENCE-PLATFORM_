"""Multi-tenant company isolation tests across agentic tools, retrieval, memory, and backend services."""

from contextlib import contextmanager
import sys
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _PROJECT_ROOT / "backend"
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import app.models  # noqa: F401
from app.api.deps import get_accessible_site_ids, verify_site_access
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.security import hash_password
from app.db.base import Base
from app.models.agent_review import ChatMessage, ChatSession
from app.models.users_sites import Company, Site, User
from app.services.agent_run_service import AgentRunService
from app.services.chat_service import ChatService

from agentic.memory import ConversationMemory
from agentic.security import ToolContext, reset_tool_context, set_tool_context
import agentic.tools.analyse_media as analyse_media_module
import agentic.tools.generate_report as generate_report_module
import agentic.tools.query_database as query_database_module
import agentic.tools.raise_ticket as raise_ticket_module
import agentic.tools.review_extractions as review_extractions_module
import agentic.tools.search_policies as search_policies_module
from agentic.tools.analyse_media import analyse_media
from agentic.tools.generate_report import generate_report, summarize_cross_site
from agentic.tools.query_database import query_database
from agentic.tools.raise_ticket import raise_ticket
from agentic.tools.review_extractions import review_extractions
from agentic.tools.search_policies import search_policies


@contextmanager
def _active_ctx(ctx):
    token = set_tool_context(ctx)
    try:
        yield
    finally:
        reset_tool_context(token)


class _RecordingCursor:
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


class _RecordingConnection:
    def __init__(self, cursor: _RecordingCursor):
        self._cursor = cursor
        self.readonly = False

    def set_session(self, readonly=None, autocommit=None):
        self.readonly = bool(readonly)

    def cursor(self, *args, **kwargs):
        return self._cursor

    def commit(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _mock_pg(monkeypatch, module, results=None):
    cur = _RecordingCursor(results=results)
    conn = _RecordingConnection(cur)
    monkeypatch.setattr(module, "get_db_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(module.psycopg2, "connect", lambda url: conn)
    return cur, conn


def test_tool_context_from_user_requires_company_for_non_super_admin():
    comp_a = uuid.uuid4()
    admin_with_comp = SimpleNamespace(id=uuid.uuid4(), role="admin", company_id=comp_a)
    ctx_comp = ToolContext.from_user(admin_with_comp)
    assert ctx_comp.all_sites is True
    assert ctx_comp.company_id == str(comp_a)

    admin_without_comp = SimpleNamespace(id=uuid.uuid4(), role="admin", company_id=None)
    ctx_orphan = ToolContext.from_user(admin_without_comp)
    assert ctx_orphan.all_sites is False

    super_admin = SimpleNamespace(id=uuid.uuid4(), role="super_admin", company_id=comp_a)
    ctx_super = ToolContext.from_user(super_admin)
    assert ctx_super.all_sites is True
    assert ctx_super.company_id is None


def test_query_database_wraps_sql_in_company_cte_and_blocks_bypasses(monkeypatch):
    cur, _ = _mock_pg(monkeypatch, query_database_module, results=[[{"name": "Site A"}]])
    comp_a = str(uuid.uuid4())
    ctx = ToolContext.create("admin-a", "admin", all_sites=True, company_id=comp_a)

    with _active_ctx(ctx):
        res = query_database("SELECT s.name, f.severity FROM findings f JOIN inspections i ON f.inspection_id = i.inspection_id JOIN sites s ON i.site_id = s.site_id")
    assert res["success"] is True
    executed = cur.executions[0][0]
    assert f"company_id = '{comp_a}'::uuid" in executed
    assert "FROM public.sites" in executed
    assert "FROM public.findings" in executed

    # WITH CTE merging should not produce double WITH
    cur2, _ = _mock_pg(monkeypatch, query_database_module, results=[[{"name": "Site A"}]])
    with _active_ctx(ctx):
        res_with = query_database("WITH recent AS (SELECT site_id FROM inspections) SELECT site_id FROM recent;")
    assert res_with["success"] is True
    executed_with = cur2.executions[0][0]
    assert executed_with.count("WITH ") == 1
    assert "recent AS (SELECT site_id FROM inspections)" in executed_with

    # Bypass attempts rejected before reaching DB
    with _active_ctx(ctx):
        for bad_sql in [
            "SELECT * FROM public.sites;",
            "SELECT * FROM pg_tables;",
            "SELECT * FROM information_schema.tables;",
            "SELECT * FROM password_reset_tokens;",
            "WITH sites AS (SELECT 1) SELECT * FROM sites;",
        ]:
            blocked = query_database(bad_sql)
            assert blocked["success"] is False
            assert blocked["authorization_denied"] is True

    # Super admin executes unwrapped SQL globally
    cur_super, _ = _mock_pg(monkeypatch, query_database_module, results=[[{"name": "All"}]])
    super_ctx = ToolContext.create("super-1", "super_admin", all_sites=True)
    with _active_ctx(super_ctx):
        res_super = query_database("SELECT name FROM sites;")
    assert res_super["success"] is True
    assert cur_super.executions[0][0] == "SELECT name FROM sites;"


def test_search_policies_enforces_company_ownership():
    class _FakeHybrid:
        def search(self, query, top_k=5, **kwargs):
            return [
                {
                    "chunk_id": "C-A",
                    "document_id": "POL-A",
                    "source_type": "policy",
                    "source_file": "comp_a.pdf",
                    "page_number": 1,
                    "text": "Company A forklift rule.",
                    "rerank_score": 0.9,
                    "company_id": "comp-a",
                },
                {
                    "chunk_id": "C-B",
                    "document_id": "POL-B",
                    "source_type": "policy",
                    "source_file": "comp_b.pdf",
                    "page_number": 1,
                    "text": "Company B secret forklift rule.",
                    "rerank_score": 0.95,
                    "company_id": "comp-b",
                },
                {
                    "chunk_id": "C-NULL",
                    "document_id": "POL-NULL",
                    "source_type": "policy",
                    "source_file": "unowned.pdf",
                    "page_number": 1,
                    "text": "Unowned global rule.",
                    "rerank_score": 0.92,
                },
            ]

    orig_loader = search_policies_module.get_hybrid_search
    search_policies_module.get_hybrid_search = lambda: _FakeHybrid()
    try:
        ctx_a = ToolContext.create("admin-a", "admin", all_sites=True, company_id="comp-a")
        with _active_ctx(ctx_a):
            res = search_policies("forklift rule")
        assert res["found"] is True
        assert res["count"] == 1
        assert res["results"][0]["source_id"] == "POL-A"
        assert "comp_a.pdf" in res["results"][0]["citation"]
    finally:
        search_policies_module.get_hybrid_search = orig_loader


def test_media_extractions_ticket_report_and_memory_enforce_company(monkeypatch):
    comp_a = str(uuid.uuid4())
    comp_b = str(uuid.uuid4())
    ctx_a = ToolContext.create("admin-a", "admin", all_sites=True, company_id=comp_a)

    # analyse_media includes company filter in every SQL branch
    cur_m, _ = _mock_pg(monkeypatch, analyse_media_module, results=[[], [], [], []])
    with _active_ctx(ctx_a):
        analyse_media(site_id="Urban Rise")
    assert all("s.company_id::text = %s" in sql and comp_a in (params or []) for sql, params in cur_m.executions)

    # review_extractions includes company filter
    cur_e, _ = _mock_pg(monkeypatch, review_extractions_module, results=[[]])
    with _active_ctx(ctx_a):
        review_extractions()
    assert "s.company_id::text = %s" in cur_e.executions[0][0]
    assert comp_a in cur_e.executions[0][1]

    # raise_ticket denies finding belonging to Company B even when all_sites=True
    _mock_pg(
        monkeypatch,
        raise_ticket_module,
        results=[{
            "id": str(uuid.uuid4()),
            "inspection_id": str(uuid.uuid4()),
            "status": "fail",
            "rule_id": None,
            "severity": "high",
            "site_id": str(uuid.uuid4()),
            "site_company_id": comp_b,
        }],
    )
    with _active_ctx(ctx_a):
        res_t = raise_ticket(str(uuid.uuid4()), "Fix hazard")
    assert res_t["success"] is False
    assert res_t["authorization_denied"] is True

    # generate_report denies inspection belonging to Company B even when all_sites=True
    _mock_pg(
        monkeypatch,
        generate_report_module,
        results=[{
            "id": str(uuid.uuid4()),
            "site_id": str(uuid.uuid4()),
            "created_at": None,
            "status": "completed",
            "site_name": "Other Co Site",
            "site_company_id": comp_b,
            "location": "Mumbai",
            "inspector": "Other",
        }],
    )
    with _active_ctx(ctx_a):
        res_r = generate_report(str(uuid.uuid4()), export_pdf=False)
    assert res_r["success"] is False
    assert res_r["authorization_denied"] is True

    # summarize_cross_site forwards company_id for admin and None for super_admin
    captured = {}
    import genai.summarisation.cross_site_summary as css_mod

    monkeypatch.setattr(
        css_mod,
        "generate_cross_site_summary",
        lambda limit_inspections=20, site_ids=None, company_id=None: captured.update(
            {"company_id": company_id, "site_ids": site_ids}
        ) or {"success": True},
    )
    with _active_ctx(ctx_a):
        summarize_cross_site(10)
    assert captured["company_id"] == comp_a

    # ConversationMemory._resolve_site filters by active caller's company_id
    cur_mem = _RecordingCursor(results=[None])
    mem = ConversationMemory()
    with _active_ctx(ctx_a):
        mem._resolve_site(cur_mem, "Urban Rise")
    assert "company_id::text = %s" in cur_mem.executions[0][0]
    assert comp_a in cur_mem.executions[0][1]


def test_backend_services_isolate_sites_sessions_and_agent_runs():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        comp_a = Company(name="Alpha Logistics", code="ALPHA")
        comp_b = Company(name="Beta Warehousing", code="BETA")
        db.add_all([comp_a, comp_b])
        db.flush()

        site_a = Site(name="Alpha Dock", type="warehouse", company_id=comp_a.id, active=True)
        site_b = Site(name="Beta Hub", type="warehouse", company_id=comp_b.id, active=True)
        db.add_all([site_a, site_b])
        db.flush()

        admin_a = User(
            first_name="Alice",
            last_name="Admin",
            email="alice@alpha.io",
            password_hash=hash_password("Pass123!"),
            role="admin",
            company_id=comp_a.id,
        )
        admin_b = User(
            first_name="Bob",
            last_name="Admin",
            email="bob@beta.io",
            password_hash=hash_password("Pass123!"),
            role="admin",
            company_id=comp_b.id,
        )
        super_user = User(
            first_name="Super",
            last_name="Owner",
            email="owner@sitesense.io",
            password_hash=hash_password("Pass123!"),
            role="super_admin",
            company_id=None,
        )
        db.add_all([admin_a, admin_b, super_user])
        db.flush()

        sess_a = ChatSession(user_id=admin_a.id, site_id=site_a.id, title="Alpha Chat")
        sess_b = ChatSession(user_id=admin_b.id, site_id=site_b.id, title="Beta Chat")
        db.add_all([sess_a, sess_b])
        db.flush()

        msg_a = ChatMessage(
            session_id=sess_a.id,
            user_id=admin_a.id,
            site_id=site_a.id,
            user_message="Alpha violations",
            assistant_response="Alpha answer",
            route="database",
            total_tokens=10,
            estimated_cost_usd=0.0,
            total_latency_ms=120.0,
        )
        msg_b = ChatMessage(
            session_id=sess_b.id,
            user_id=admin_b.id,
            site_id=site_b.id,
            user_message="Beta violations",
            assistant_response="Beta secret answer",
            route="database",
            total_tokens=15,
            estimated_cost_usd=0.0,
            total_latency_ms=150.0,
        )
        db.add_all([msg_a, msg_b])
        db.commit()

        # deps.py site scoping
        assert get_accessible_site_ids(db, admin_a) == [site_a.id]
        assert verify_site_access(site_a.id, admin_a, db) is True
        with pytest.raises(ForbiddenError):
            verify_site_access(site_b.id, admin_a, db)
        assert get_accessible_site_ids(db, super_user) is None
        assert verify_site_access(site_b.id, super_user, db) is True

        # ChatService session + agent run isolation
        assert ChatService.get_session(db, sess_a.id, admin_a).id == sess_a.id
        with pytest.raises(NotFoundError):
            ChatService.get_session(db, sess_b.id, admin_a)
        assert ChatService.get_session(db, sess_b.id, super_user).id == sess_b.id

        runs_a, total_a = ChatService.list_agent_runs(db, admin_a)
        assert total_a == 1
        assert runs_a[0].id == msg_a.id
        with pytest.raises(ForbiddenError):
            ChatService.get_agent_run(db, msg_b.id, admin_a)

        runs_super, total_super = ChatService.list_agent_runs(db, super_user)
        assert total_super == 2

        # AgentRunService isolation
        svc_runs_a, svc_total_a = AgentRunService.list_runs(db, admin_a)
        assert svc_total_a == 1
        assert svc_runs_a[0].id == msg_a.id
        with pytest.raises(NotFoundError):
            AgentRunService.get_run(db, msg_b.id, admin_a)
        svc_runs_super, svc_total_super = AgentRunService.list_runs(db, super_user)
        assert svc_total_super == 2
