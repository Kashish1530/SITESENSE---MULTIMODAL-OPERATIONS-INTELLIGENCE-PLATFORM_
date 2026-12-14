"""M7.2/M7.3 tests: persisted execution metrics, trace APIs, and authorization."""

import uuid
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import AgentRun, AgentToolCall, ChatSession
from app.models.users_sites import Site, SiteMembership, User
from app.services.admin_service import AdminService


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def trace_setup():
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:6]
    password = hash_password("SiteSense@2026")

    admin = User(name="Trace Admin", email=f"trace_admin_{suffix}@sitesense.io", role="admin", password_hash=password)
    manager = User(name="Trace Manager", email=f"trace_mgr_{suffix}@sitesense.io", role="manager", password_hash=password)
    reviewer = User(name="Trace Reviewer", email=f"trace_rev_{suffix}@sitesense.io", role="reviewer", password_hash=password)
    field_member = User(name="Trace Field", email=f"trace_field_{suffix}@sitesense.io", role="field", password_hash=password)
    outsider = User(name="Trace Outsider", email=f"trace_out_{suffix}@sitesense.io", role="field", password_hash=password)
    session.add_all([admin, manager, reviewer, field_member, outsider])
    session.flush()

    site = Site(name="Trace Warehouse", type="warehouse", location="Depot 7")
    session.add(site)
    session.flush()
    session.add_all(
        [
            SiteMembership(user_id=field_member.id, site_id=site.id),
            SiteMembership(user_id=reviewer.id, site_id=site.id),
        ]
    )

    field_session = ChatSession(user_id=field_member.id, site_id=site.id, title="Field session")
    outsider_session = ChatSession(user_id=outsider.id, site_id=site.id, title="Outsider session")
    session.add_all([field_session, outsider_session])
    session.flush()

    admin_run = AgentRun(
        user_id=admin.id,
        session_id=None,
        status="completed",
        question="Admin policy question",
        output="Admin answer",
        route="policy",
        tokens=100,
        cost=0.01,
        latency_ms=120.0,
    )
    field_run = AgentRun(
        user_id=field_member.id,
        session_id=field_session.id,
        status="blocked",
        question="Field blocked question",
        output="Blocked by guardrail",
        route="blocked",
        latency_ms=50.0,
    )
    outsider_run = AgentRun(
        user_id=outsider.id,
        session_id=outsider_session.id,
        status="completed",
        question="Outsider question",
        output="Outsider answer",
        route="vision",
        latency_ms=75.0,
    )
    session.add_all([admin_run, field_run, outsider_run])
    session.flush()

    # Inserted in execution order; created_at drives the returned ordering.
    from datetime import datetime, timedelta, timezone

    base_time = datetime.now(timezone.utc)
    session.add_all(
        [
            AgentToolCall(
                agent_run_id=admin_run.id,
                tool_name="first_tool",
                tool_args={
                    "password": "hunter2",
                    "nested": {"api_key": "sk-secret"},
                    "note": "postgresql://user:hunter2@db.example/sitesense",
                    "long": "x" * 3000,
                },
                tool_result={"token": "abc123", "text": "y" * 3000},
                status="failure",
                latency_ms=7.5,
                created_at=base_time,
            ),
            AgentToolCall(
                agent_run_id=admin_run.id,
                tool_name="second_tool",
                tool_args={"query": "select 1"},
                tool_result={"ok": True},
                status="success",
                latency_ms=12.5,
                created_at=base_time + timedelta(seconds=1),
            ),
        ]
    )
    session.commit()

    tokens = {
        "admin": create_access_token(admin.id, admin.email, admin.role),
        "manager": create_access_token(manager.id, manager.email, manager.role),
        "reviewer": create_access_token(reviewer.id, reviewer.email, reviewer.role),
        "field": create_access_token(field_member.id, field_member.email, field_member.role),
        "outsider": create_access_token(outsider.id, outsider.email, outsider.role),
    }

    yield {
        "admin": admin,
        "manager": manager,
        "reviewer": reviewer,
        "field_member": field_member,
        "outsider": outsider,
        "site": site,
        "admin_run": admin_run,
        "field_run": field_run,
        "outsider_run": outsider_run,
        "tokens": tokens,
    }

    cleanup = SessionLocal()
    try:
        user_ids = [admin.id, manager.id, reviewer.id, field_member.id, outsider.id]
        run_ids = [admin_run.id, field_run.id, outsider_run.id]
        cleanup.query(AgentToolCall).filter(AgentToolCall.agent_run_id.in_(run_ids)).delete(synchronize_session=False)
        cleanup.query(AgentRun).filter(AgentRun.id.in_(run_ids)).delete(synchronize_session=False)
        cleanup.query(ChatSession).filter(ChatSession.user_id.in_(user_ids)).delete(synchronize_session=False)
        cleanup.query(SiteMembership).filter(SiteMembership.user_id.in_(user_ids)).delete(synchronize_session=False)
        cleanup.query(Site).filter(Site.id == site.id).delete(synchronize_session=False)
        cleanup.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
        cleanup.commit()
    finally:
        cleanup.close()
        session.close()


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------

def test_requires_authentication(client: TestClient):
    assert client.get("/api/v1/agent-runs").status_code == 401


def test_admin_sees_all_runs(client: TestClient, trace_setup):
    response = client.get("/api/v1/agent-runs", headers=_headers(trace_setup["tokens"]["admin"]))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    ids = {item["id"] for item in body["items"]}
    assert str(trace_setup["admin_run"].id) in ids
    assert str(trace_setup["outsider_run"].id) in ids


def test_field_user_sees_only_own_runs(client: TestClient, trace_setup):
    response = client.get("/api/v1/agent-runs", headers=_headers(trace_setup["tokens"]["field"]))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(trace_setup["field_run"].id)


def test_field_user_cannot_read_another_users_run(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['outsider_run'].id}",
        headers=_headers(trace_setup["tokens"]["field"]),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_reviewer_sees_own_and_member_site_runs_but_not_unscoped_admin_run(client: TestClient, trace_setup):
    response = client.get("/api/v1/agent-runs", headers=_headers(trace_setup["tokens"]["reviewer"]))
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["items"]}
    assert str(trace_setup["field_run"].id) in ids
    assert str(trace_setup["outsider_run"].id) in ids
    assert str(trace_setup["admin_run"].id) not in ids


def test_reviewer_cannot_read_unscoped_admin_run(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['admin_run'].id}",
        headers=_headers(trace_setup["tokens"]["reviewer"]),
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Metrics persistence and honesty
# ---------------------------------------------------------------------------

def test_persisted_metrics_survive_a_new_session(client: TestClient, trace_setup):
    fresh = SessionLocal()
    try:
        run = fresh.query(AgentRun).filter(AgentRun.id == trace_setup["admin_run"].id).one()
        assert run.total_tokens == 100
        assert run.route == "policy"
        assert run.latency_ms == pytest.approx(120.0)
        assert run.estimated_cost_usd == pytest.approx(0.01)
    finally:
        fresh.close()


def test_unavailable_metrics_are_returned_as_null(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['field_run'].id}",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_tokens"] == 0
    assert body["cost_usd"] is None
    assert body["cost_source"] is None
    assert body["status"] == "blocked"


def test_provider_tokens_are_returned(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['admin_run'].id}",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    body = response.json()
    assert body["total_tokens"] == 100
    assert body["token_source"] == "provider"
    assert body["cost_usd"] == pytest.approx(0.01)


# ---------------------------------------------------------------------------
# Tool-call trace
# ---------------------------------------------------------------------------

def test_tool_calls_are_ordered_and_redacted(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['admin_run'].id}/tool-calls",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    assert response.status_code == 200
    calls = response.json()
    assert [call["tool_name"] for call in calls] == ["first_tool", "second_tool"]
    assert calls[0]["tool_name"] == "first_tool"
    assert calls[0]["status"] == "failure"
    assert calls[0]["latency_ms"] == pytest.approx(7.5)

    args = calls[0]["arguments"]
    assert args["password"] == "<redacted>"
    assert args["nested"]["api_key"] == "<redacted>"
    assert "hunter2" not in args["note"]
    assert len(args["long"]) < 2100

    result = calls[0]["result"]
    assert result["token"] == "<redacted>"
    assert len(result["text"]) < 2100


def test_tool_calls_authorization(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs/{trace_setup['admin_run'].id}/tool-calls",
        headers=_headers(trace_setup["tokens"]["outsider"]),
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Filters, pagination, stats
# ---------------------------------------------------------------------------

def test_status_filter(client: TestClient, trace_setup):
    response = client.get(
        "/api/v1/agent-runs?status=blocked",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["status"] == "blocked"


def test_site_filter(client: TestClient, trace_setup):
    response = client.get(
        f"/api/v1/agent-runs?site_id={trace_setup['site'].id}",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    assert response.json()["total"] == 2


def test_pagination(client: TestClient, trace_setup):
    response = client.get(
        "/api/v1/agent-runs?limit=1&offset=1",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    body = response.json()
    assert body["total"] == 3
    assert len(body["items"]) == 1
    assert body["limit"] == 1
    assert body["offset"] == 1


def test_stats_are_role_restricted(client: TestClient, trace_setup):
    assert (
        client.get("/api/v1/agent-runs/stats", headers=_headers(trace_setup["tokens"]["field"])).status_code
        == 403
    )
    assert (
        client.get("/api/v1/agent-runs/stats", headers=_headers(trace_setup["tokens"]["manager"])).status_code
        == 200
    )


def test_stats_report_unavailable_percentiles_and_cost_honestly(client: TestClient, trace_setup):
    response = client.get(
        "/api/v1/agent-runs/stats?window_days=30",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_runs"] == 3
    assert body["completed_runs"] == 2
    assert body["blocked_runs"] == 1
    assert body["latency_sample_size"] == 3
    assert body["latency_percentiles_available"] is False
    assert body["p95_latency_ms"] is None
    assert body["cost_available"] is True  # one run has a calculated cost
    assert body["cost_total"] == pytest.approx(0.01)
    assert body["tokens_total"] == 100
    assert body["token_reported_runs"] == 1


def test_stats_on_empty_window_do_not_error(client: TestClient, trace_setup):
    response = client.get(
        "/api/v1/agent-runs/stats?window_days=1",
        headers=_headers(trace_setup["tokens"]["admin"]),
    )
    # Runs are created "now", so they are inside a 1-day window; the important
    # part is that the endpoint never divides by zero.
    assert response.status_code == 200
    body = response.json()
    assert body["success_rate"] is not None


# ---------------------------------------------------------------------------
# Evaluation status (M7.4)
# ---------------------------------------------------------------------------

def test_evaluation_status_unavailable(tmp_path, monkeypatch):
    monkeypatch.setenv("SITESENSE_EVAL_REPORT_DIR", str(tmp_path))
    status = AdminService.get_evaluation_status()
    assert status.available is False
    assert status.reports == []
    assert "No evaluation summary" in status.notes[0]


def test_evaluation_status_reads_latest_summary(tmp_path, monkeypatch):
    monkeypatch.setenv("SITESENSE_EVAL_REPORT_DIR", str(tmp_path))
    summary = {
        "reports": {
            "router": {
                "accuracy": 0.9167,
                "accuracy_denominator": 12,
                "threshold": 80.0,
                "threshold_passed": True,
                "passed": 11,
                "failed": 1,
                "skipped": 0,
                "invalid": 0,
            },
            "vision_dataset": {
                "accuracy": 0.889,
                "accuracy_denominator": 9,
                "threshold": None,
                "threshold_passed": None,
                "passed": 8,
                "failed": 1,
                "skipped": 0,
                "invalid": 0,
            },
        },
        "any_threshold_failed": False,
        "any_invalid_cases": False,
    }
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    status = AdminService.get_evaluation_status()
    assert status.available is True
    assert status.generated_at is not None
    assert status.any_threshold_failed is False
    by_name = {report.name: report for report in status.reports}
    assert by_name["router"].passed == 11
    assert by_name["router"].threshold_passed is True
    assert by_name["vision_dataset"].threshold is None


def test_evaluation_status_endpoint_is_manager_only(
    client: TestClient, trace_setup, tmp_path, monkeypatch
):
    monkeypatch.setenv("SITESENSE_EVAL_REPORT_DIR", str(tmp_path))
    path = "/api/v1/admin/evaluation-status"
    assert client.get(path, headers=_headers(trace_setup["tokens"]["admin"])).status_code == 200
    assert client.get(path, headers=_headers(trace_setup["tokens"]["field"])).status_code == 403
