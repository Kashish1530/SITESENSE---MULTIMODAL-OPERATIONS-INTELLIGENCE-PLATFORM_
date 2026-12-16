"""Regression tests for manager site-isolation and guardrails/security RBAC parity."""

import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.guardrails import ALLOWED_TOOLS_BY_ROLE, PRIVILEGED_TOOL_ROLES, enforce_least_privilege_tool
from agentic.security import (
    ALL_SITES_ROLES,
    TOOL_POLICIES,
    ToolContext,
    authorization_error,
)
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Rule
from app.models.users_sites import Company, Site, User
from app.services.chat_service import ChatService


def _login(client: TestClient, email: str, password: str = "SiteSense@2026") -> dict:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_manager_not_in_all_sites_and_scoped_by_accessible_sites():
    """Managers must get all_sites=False and stay isolated from other managers' sites in the same company."""
    assert "manager" not in ALL_SITES_ROLES

    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        pw_hash = hash_password("SiteSense@2026")

        company = Company(name=f"ManagerScopeCo {suffix}", code=f"MSC{suffix}".upper())
        db.add(company)
        db.flush()

        mgr_a = User(
            name="Manager A",
            email=f"mgr_a_{suffix}@sitesense.io",
            role="manager",
            company_name=company.name,
            password_hash=pw_hash,
        )
        mgr_b = User(
            name="Manager B",
            email=f"mgr_b_{suffix}@sitesense.io",
            role="manager",
            company_name=company.name,
            password_hash=pw_hash,
        )
        db.add_all([mgr_a, mgr_b])
        db.flush()

        site_a = Site(
            name=f"MgrA Site {suffix}",
            type="warehouse",
            company_id=company.id,
            user_id=mgr_a.id,
        )
        site_b = Site(
            name=f"MgrB Site {suffix}",
            type="construction",
            company_id=company.id,
            user_id=mgr_b.id,
        )
        db.add_all([site_a, site_b])
        db.commit()

        ctx_from_user = ToolContext.from_user(mgr_a, company_id=company.id)
        assert ctx_from_user.all_sites is False

        ctx_a = ChatService._build_tool_context(db, mgr_a, session_site_id=None)
        assert ctx_a.all_sites is False
        assert ctx_a.company_id == str(company.id)
        assert str(site_a.id) in ctx_a.site_ids
        assert str(site_b.id) not in ctx_a.site_ids
        assert ctx_a.can_access_site(site_a.id) is True
        assert ctx_a.can_access_site(site_b.id) is False

        # Role-level tool authorization succeeds on manager's context
        for tool_name in ("analyse_media", "generate_report", "raise_ticket", "review_extractions", "summarize_cross_site"):
            assert authorization_error(tool_name, ctx_a) is None

        # Broad company-wide SQL queries remain blocked without all_sites=True
        sql_err = authorization_error("query_database", ctx_a)
        assert sql_err is not None
        assert sql_err.get("success") is False
        assert sql_err.get("authorization_denied") is True
    finally:
        db.close()


def test_guardrails_and_security_role_parity():
    """ALLOWED_TOOLS_BY_ROLE, PRIVILEGED_TOOL_ROLES, and TOOL_POLICIES must stay aligned across roles."""
    for role_name in ("field", "employee", "reviewer", "supervisor", "manager", "admin", "super_admin"):
        ctx = ToolContext(
            user_id=str(uuid.uuid4()),
            role=role_name,
            site_ids=frozenset({str(uuid.uuid4())}),
            all_sites=True,
            company_id=str(uuid.uuid4()),
        )
        for tool_name, policy in TOOL_POLICIES.items():
            if not policy.requires_authentication or policy.allowed_roles is None:
                continue
            expected_allowed = role_name in policy.allowed_roles
            actual_guardrail, _ = enforce_least_privilege_tool(tool_name, role_name)
            actual_policy_err = authorization_error(tool_name, ctx)
            assert actual_guardrail is expected_allowed, (
                f"Guardrail mismatch for role={role_name}, tool={tool_name}: "
                f"got {actual_guardrail}, expected {expected_allowed}"
            )
            assert (actual_policy_err is None) is expected_allowed, (
                f"Security policy mismatch for role={role_name}, tool={tool_name}"
            )
            if expected_allowed and role_name in ALLOWED_TOOLS_BY_ROLE:
                assert tool_name in ALLOWED_TOOLS_BY_ROLE[role_name]
            if not expected_allowed and role_name in ALLOWED_TOOLS_BY_ROLE:
                assert tool_name not in ALLOWED_TOOLS_BY_ROLE[role_name]

    # Explicit role-boundary sanity checks
    for denied_for_reviewer in (
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "raise_ticket",
        "query_database",
        "summarize_cross_site",
    ):
        ok, _ = enforce_least_privilege_tool(denied_for_reviewer, "reviewer")
        assert ok is False

    ok_rev, _ = enforce_least_privilege_tool("review_extractions", "reviewer")
    assert ok_rev is True

    for allowed_for_supervisor in (
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "query_database",
        "summarize_cross_site",
    ):
        ok, _ = enforce_least_privilege_tool(allowed_for_supervisor, "supervisor")
        assert ok is True

    ok_sup_ticket, _ = enforce_least_privilege_tool("raise_ticket", "supervisor")
    assert ok_sup_ticket is False

    ok_mgr_ticket, _ = enforce_least_privilege_tool("raise_ticket", "manager")
    assert ok_mgr_ticket is True
    assert set(PRIVILEGED_TOOL_ROLES.keys()) >= {
        "query_database",
        "review_extractions",
        "generate_report",
        "generate_detection_report",
        "generate_period_report",
        "raise_ticket",
        "summarize_cross_site",
    }


def test_field_user_denied_cross_site_finding_creation(client: TestClient):
    """A field inspector may not create findings against an inspection belonging to another site."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        pw_hash = hash_password("SiteSense@2026")

        company = Company(name=f"FindingScopeCo {suffix}", code=f"FSC{suffix}".upper())
        db.add(company)
        db.flush()

        site_a = Site(name=f"Field Site A {suffix}", type="warehouse", company_id=company.id)
        site_b = Site(name=f"Field Site B {suffix}", type="warehouse", company_id=company.id)
        db.add_all([site_a, site_b])
        db.flush()

        field_a = User(
            name="Field A",
            email=f"field_scope_{suffix}@sitesense.io",
            role="field",
            company_name=company.name,
            site_id=site_a.id,
            password_hash=pw_hash,
        )
        db.add(field_a)
        db.flush()

        rule = Rule(
            name=f"Cross Site Finding Rule {suffix}",
            description="Test",
            rule_type="required_object",
            parameters={"required": ["helmet"]},
            policy_ref="TEST-001",
            severity="medium",
        )
        insp_b = Inspection(site_id=site_b.id, user_id=field_a.id, status="completed")
        db.add_all([rule, insp_b])
        db.commit()

        insp_b_id = str(insp_b.id)
        rule_id = str(rule.id)
        field_email = field_a.email
    finally:
        db.close()

    headers = _login(client, field_email)
    res = client.post(
        "/api/v1/findings",
        headers=headers,
        json={
            "inspection_id": insp_b_id,
            "rule_id": rule_id,
            "status": "fail",
            "confidence": 0.9,
            "reasoning": "Cross-site finding injection attempt",
        },
    )
    assert res.status_code == 403, res.text
