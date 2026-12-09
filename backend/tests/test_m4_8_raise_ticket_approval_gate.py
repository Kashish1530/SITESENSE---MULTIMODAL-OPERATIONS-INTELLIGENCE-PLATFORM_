"""Tests for Feature 4.8: Tool - raise_ticket with human-in-the-loop approval gate."""

from pathlib import Path
import sys
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.tools import registry
from agentic.tools.raise_ticket import approve_ticket, raise_ticket
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.knowledge_compliance import Finding, Rule
from app.models.inspections_media import Inspection
from app.models.system import AuditLog
from app.models.users_sites import Site, User


def _build_fake_psycopg2_ticket_db(
    *,
    fail_finding_id: str,
    pass_finding_id: str,
    inspection_id: str,
    manager_id: str,
    field_id: str,
):
    tickets_store = {}
    audit_store = []

    class _FakeCursor:
        def __init__(self):
            self._one = None

        def execute(self, sql, params=None):
            s = " ".join(str(sql).split()).lower()
            params = params or ()
            if "from findings" in s and "findings_id::text" in s:
                fid = str(params[0])
                if fid == fail_finding_id:
                    self._one = {
                        "id": uuid.UUID(fail_finding_id),
                        "inspection_id": uuid.UUID(inspection_id),
                        "site_id": uuid.uuid4(),
                        "status": "fail",
                        "rule_id": uuid.uuid4(),
                        "severity": "high",
                    }
                elif fid == pass_finding_id:
                    self._one = {
                        "id": uuid.UUID(pass_finding_id),
                        "inspection_id": uuid.UUID(inspection_id),
                        "site_id": uuid.uuid4(),
                        "status": "pass",
                        "rule_id": uuid.uuid4(),
                        "severity": "low",
                    }
                else:
                    self._one = None
            elif "insert into ticket" in s:
                tid = uuid.uuid4()
                row = {
                    "id": tid,
                    "finding_id": uuid.UUID(str(params[0])),
                    "inspection_id": params[1],
                    "title": params[2],
                    "description": params[3],
                    "status": "proposed",
                    "approved_by": None,
                    "approved_at": None,
                    "resolution_notes": None,
                    "created_at": "2026-12-07T19:00:00Z",
                }
                tickets_store[str(tid)] = row
                self._one = row
            elif "from users where user_id::text" in s:
                uid = str(params[0])
                if uid == manager_id:
                    self._one = {"id": uuid.UUID(manager_id), "name": "Priya Manager", "role": "manager"}
                elif uid == field_id:
                    self._one = {"id": uuid.UUID(field_id), "name": "Raj Field", "role": "field"}
                else:
                    self._one = None
            elif "from ticket where ticket_id::text" in s:
                tid = str(params[0])
                row = tickets_store.get(tid)
                self._one = dict(row) if row else None
            elif "update ticket" in s:
                new_status, app_by, res_notes, desc, tid = params
                row = tickets_store.get(str(tid))
                if not row:
                    self._one = None
                else:
                    row["status"] = new_status
                    row["approved_by"] = uuid.UUID(str(app_by))
                    row["approved_at"] = "2026-12-07T19:05:00Z"
                    if res_notes is not None:
                        row["resolution_notes"] = res_notes
                    row["description"] = desc
                    self._one = dict(row)
            elif "insert into audit_logs" in s:
                audit_store.append({"sql": s, "params": params})
                self._one = None

        def fetchone(self):
            return self._one

        def close(self):
            pass

    class _FakeConn:
        autocommit = False

        def cursor(self, cursor_factory=None):
            return _FakeCursor()

        def close(self):
            pass

    return _FakeConn, tickets_store, audit_store


def test_raise_ticket_tool_schema_and_approval_gate(monkeypatch):
    """Agent tool can only propose a ticket on failed findings and never self-approves."""
    schemas = {s["function"]["name"]: s for s in registry.get_all_schemas()}
    assert "raise_ticket" in schemas
    tool_spec = schemas["raise_ticket"]
    schema_props = tool_spec["function"]["parameters"]["properties"]
    assert "finding_id" in schema_props
    assert "description" in schema_props
    assert "status" not in schema_props
    assert "approved_by" not in schema_props

    fail_id = str(uuid.uuid4())
    pass_id = str(uuid.uuid4())
    insp_id = str(uuid.uuid4())
    mgr_id = str(uuid.uuid4())
    field_id = str(uuid.uuid4())

    fake_conn_cls, tickets_store, audit_store = _build_fake_psycopg2_ticket_db(
        fail_finding_id=fail_id,
        pass_finding_id=pass_id,
        inspection_id=insp_id,
        manager_id=mgr_id,
        field_id=field_id,
    )
    monkeypatch.setattr("agentic.tools.raise_ticket.get_db_url", lambda: "postgresql://fake/sitesense")
    monkeypatch.setattr("agentic.tools.raise_ticket.psycopg2.connect", lambda _url: fake_conn_cls())

    from agentic.security import ToolContext, reset_tool_context, set_tool_context

    ctx_token = set_tool_context(ToolContext.create(mgr_id, "manager", all_sites=True))
    try:
        # 1. Passing finding must be rejected
        bad_pass = raise_ticket(pass_id, "Unnecessary ticket")
        assert bad_pass["success"] is False
        assert "pass" in bad_pass["error"].lower()
        assert len(tickets_store) == 0

        # 2. Failed finding creates ticket strictly in 'proposed' state (no approver)
        res = raise_ticket(fail_id, "Worker missing helmet near Bay 2.", title="Missing Safety Helmet")
        assert res["success"] is True
        assert res["status"] == "proposed"
        assert res["requires_approval"] is True
        assert res["proposed_by_agent"] is True
        assert res["approved_by"] is None
        assert res["approved_at"] is None
        tck_id = res["ticket_id"]
        assert tickets_store[tck_id]["status"] == "proposed"
        assert tickets_store[tck_id]["approved_by"] is None

        # 3. Field role cannot approve
        denied = approve_ticket(tck_id, field_id)
        assert denied["success"] is False
        assert "not authorized" in denied["error"].lower()
        assert tickets_store[tck_id]["status"] == "proposed"

        # 4. Manager approval transitions status and records both approval & approver
        approved = approve_ticket(tck_id, mgr_id, resolution_notes="Issued replacement helmet to shift lead.")
        assert approved["success"] is True
        assert approved["status"] == "approved"
        assert approved["approver_id"] == mgr_id
        assert approved["approved_by"] == mgr_id
        assert approved["approver_name"] == "Priya Manager"
        assert approved["approved_at"] is not None
        assert tickets_store[tck_id]["status"] == "approved"
        assert str(tickets_store[tck_id]["approved_by"]) == mgr_id
        assert len(audit_store) >= 2

        # 5. Re-approving same ticket is blocked
        dup = approve_ticket(tck_id, mgr_id)
        assert dup["success"] is False
        assert "already 'approved'" in dup["error"].lower()
    finally:
        reset_tool_context(ctx_token)


def test_ticket_api_approval_gate_rbac_and_audit(client):
    """API enforces agent proposed-only creation, manager RBAC approval, and audit recording."""
    db = SessionLocal()
    try:
        site = Site(name="Gate Test Plant", type="warehouse", location="Bay 9")
        db.add(site)
        db.flush()

        mgr = User(
            email=f"mgr_gate_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Asha Manager",
            role="manager",
        )
        fld = User(
            email=f"fld_gate_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Vikram Operator",
            role="field",
        )
        db.add_all([mgr, fld])
        db.flush()

        rule = Rule(
            name="PPE Helmet Compliance",
            description="Safety helmet mandatory in Bay 9.",
            rule_type="ppe_compliance",
            parameters={"required": ["helmet"]},
            policy_ref="WHP-003",
            severity="high",
        )
        db.add(rule)
        db.flush()

        insp = Inspection(site_id=site.id, user_id=fld.id, status="completed")
        db.add(insp)
        db.flush()

        fail_finding = Finding(
            inspection_id=insp.id,
            rule_id=rule.id,
            status="fail",
            evidence_ids=[str(uuid.uuid4())],
            reasoning="Missing helmet observed in Zone 9.",
            severity="high",
        )
        pass_finding = Finding(
            inspection_id=insp.id,
            rule_id=rule.id,
            status="pass",
            evidence_ids=[str(uuid.uuid4())],
            reasoning="Walkway clear.",
            severity="low",
        )
        db.add_all([fail_finding, pass_finding])
        db.commit()

        mgr_id = str(mgr.id)
        fail_fid = str(fail_finding.id)
        pass_fid = str(pass_finding.id)
        mgr_hdrs = {"Authorization": f"Bearer {create_access_token(mgr_id, mgr.email, 'manager')}"}
        fld_hdrs = {"Authorization": f"Bearer {create_access_token(str(fld.id), fld.email, 'field')}"}
    finally:
        db.close()

    # 1. Agent proposal from a 'pass' finding is rejected
    pass_res = client.post(
        "/api/v1/tickets",
        headers=mgr_hdrs,
        json={
            "finding_id": pass_fid,
            "title": "Should Fail Validation",
            "description": "Compliant finding",
            "priority": "low",
            "proposed_by_agent": True,
        },
    )
    assert pass_res.status_code == 400

    # 2. Agent proposal from failed finding creates strictly 'proposed' ticket
    prop_res = client.post(
        "/api/v1/tickets",
        headers=mgr_hdrs,
        json={
            "finding_id": fail_fid,
            "title": "Enforce Helmet Compliance in Bay 9",
            "description": "Agent detected missing helmet on two workers.",
            "priority": "high",
            "proposed_by_agent": True,
        },
    )
    assert prop_res.status_code == 201
    tck = prop_res.json()
    assert tck["status"] == "proposed"
    assert tck["proposed_by_agent"] is True
    assert tck["approved_by"] is None
    assert tck["approved_at"] is None
    tck_id = tck["id"]

    # 3. Field user cannot approve
    fld_app = client.post(
        f"/api/v1/tickets/{tck_id}/approve",
        headers=fld_hdrs,
        json={"approved": True, "resolution_notes": "Attempted bypass"},
    )
    assert fld_app.status_code == 403

    # 4. Manager approves in UI endpoint -> approved + approved_by + approver_name + approved_at + audit log
    mgr_app = client.post(
        f"/api/v1/tickets/{tck_id}/approve",
        headers=mgr_hdrs,
        json={"approved": True, "resolution_notes": "Assigned Bay 9 supervisor."},
    )
    assert mgr_app.status_code == 200
    app_data = mgr_app.json()
    assert app_data["status"] == "approved"
    assert app_data["approved_by"] == mgr_id
    assert app_data["approver_name"] == "Asha Manager"
    assert app_data["approved_at"] is not None

    # 5. Re-approval returns 409 Conflict
    dup_app = client.post(
        f"/api/v1/tickets/{tck_id}/approve",
        headers=mgr_hdrs,
        json={"approved": False, "resolution_notes": "Late reject"},
    )
    assert dup_app.status_code == 409

    # 6. Verify audit trail recorded approver
    check_db = SessionLocal()
    try:
        audit_row = (
            check_db.query(AuditLog)
            .filter(AuditLog.entity_id == uuid.UUID(tck_id), AuditLog.action == "approve_ticket")
            .first()
        )
        assert audit_row is not None
        assert str(audit_row.user_id) == mgr_id
        assert audit_row.details.get("approver_name") == "Asha Manager"
        assert audit_row.details.get("new_status") == "approved"
    finally:
        check_db.close()


def test_chat_service_surfaces_conversational_raise_ticket_proposal(monkeypatch):
    """Conversational raise_ticket tool output populates attachments + Proposed Remediation Ticket footer."""
    from app.schemas.chat import ChatMessageCreate, ChatSessionCreate
    from app.services.chat_service import ChatService

    fake_tck_id = str(uuid.uuid4())
    fake_finding_id = str(uuid.uuid4())

    class _FakeAgent:
        def run(self, **kwargs):
            return {
                "answer": f"I have proposed a remediation ticket for failed finding {fake_finding_id}. Please review and approve it in the UI.",
                "route": "database",
                "tools_called": [
                    {
                        "tool": "raise_ticket",
                        "arguments": {"finding_id": fake_finding_id, "description": "Blocked emergency exit"},
                        "result": {
                            "success": True,
                            "ticket_id": fake_tck_id,
                            "ticket_code": f"TCK-{fake_tck_id[:8].upper()}",
                            "finding_id": fake_finding_id,
                            "title": "Clear Blocked Emergency Exit",
                            "priority": "high",
                            "status": "proposed",
                            "requires_approval": True,
                            "proposed_by_agent": True,
                        },
                        "status": "success",
                        "latency_ms": 42.0,
                    }
                ],
                "tokens": 180,
                "cost": 0.0004,
                "latency": 0.12,
                "stop_reason": "completed",
            }

    db = SessionLocal()
    try:
        user = User(
            email=f"chat_tck_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Chat Manager",
            role="manager",
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        sess = ChatService.create_session(db, user, ChatSessionCreate(title="Ticket Gate Chat"))

        # Temporarily bypass PYTEST_CURRENT_TEST skip inside send_message agent invocation only via monkeypatch
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        import agentic.core as ac
        monkeypatch.setattr(ac, "SiteSenseAgent", _FakeAgent)

        resp = ChatService.send_message(
            db,
            sess.id,
            user,
            ChatMessageCreate(content=f"Propose a remediation ticket for finding {fake_finding_id}"),
        )
        msg = resp.assistant_message
        assert msg.attachment_metadata is not None
        ticket_atts = [a for a in msg.attachment_metadata if a.get("kind") == "ticket"]
        assert len(ticket_atts) == 1
        assert ticket_atts[0]["ticket_id"] == fake_tck_id
        assert ticket_atts[0]["status"] == "proposed"
        assert f"Ticket ID: `{fake_tck_id}`" in msg.content
        assert "Awaiting Manager Approval" in msg.content
    finally:
        db.close()
