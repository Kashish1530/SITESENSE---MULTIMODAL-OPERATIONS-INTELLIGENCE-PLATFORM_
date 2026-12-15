from datetime import datetime, timedelta, timezone
import uuid

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(str(user.id), user.email, user.role)
    return {"Authorization": f"Bearer {token}"}


def test_management_dashboard_parity_and_filters(client):
    with SessionLocal() as db_session:
        _run_parity_test(client, db_session)


def _run_parity_test(client, db_session):
    # Company-scope the fixture: the merged dashboard is company-scoped, and
    # the shared test DB contains other tests' inspections.
    company = Company(
        id=uuid.uuid4(),
        name=f"Dashboard Corp {uuid.uuid4().hex[:6]}",
        code=f"DASH{uuid.uuid4().hex[:4].upper()}",
    )
    db_session.add(company)
    db_session.flush()
    site_a = Site(id=uuid.uuid4(), name="Site Alpha", type="warehouse", active=True, company_id=company.id)
    site_b = Site(id=uuid.uuid4(), name="Site Beta", type="warehouse", active=True, company_id=company.id)
    db_session.add_all([site_a, site_b])

    manager = User(
        id=uuid.uuid4(),
        email=f"mgr-{uuid.uuid4().hex[:6]}@example.com",
        name="Manager",
        role="manager",
        company_id=company.id,
        hashed_password=hash_password("pass1234"),
    )
    field_user = User(
        id=uuid.uuid4(),
        email=f"fld-{uuid.uuid4().hex[:6]}@example.com",
        name="Field",
        role="field_user",
        company_id=company.id,
        hashed_password=hash_password("pass1234"),
    )
    db_session.add_all([manager, field_user])

    rule_1 = Rule(
        id=uuid.uuid4(),
        name="PPE compliance",
        description="Require PPE",
        rule_type="required_object",
        parameters={"object": "helmet"},
        policy_ref="POL-01",
        severity="high",
    )
    rule_2 = Rule(
        id=uuid.uuid4(),
        name="Exit clearance",
        description="Keep exits clear",
        rule_type="clear_zone",
        parameters={"zone": "exit"},
        policy_ref="POL-02",
        severity="medium",
    )
    db_session.add_all([rule_1, rule_2])

    # Site A: 1 completed failed inspection (2 fail findings -> must count as 1 failed inspection),
    # 1 completed passed inspection (1 pass finding)
    ins_a1 = Inspection(
        id=uuid.uuid4(),
        site_id=site_a.id,
        user_id=field_user.id,
        status="completed",
        created_at=datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc),
    )
    ins_a2 = Inspection(
        id=uuid.uuid4(),
        site_id=site_a.id,
        user_id=field_user.id,
        status="completed",
        created_at=datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc),
    )
    # Site B: 1 pending inspection
    ins_b1 = Inspection(
        id=uuid.uuid4(),
        site_id=site_b.id,
        user_id=field_user.id,
        status="pending",
        # >7 days old so the merged overdue computation always counts it.
        created_at=datetime.now(timezone.utc) - timedelta(days=10),
    )
    db_session.add_all([ins_a1, ins_a2, ins_b1])

    f1 = Finding(
        id=uuid.uuid4(),
        inspection_id=ins_a1.id,
        rule_id=rule_1.id,
        title="No helmet",
        severity="high",
        status="fail",
        evidence_reference={},
        created_at=datetime(2026, 12, 5, 10, 5, tzinfo=timezone.utc),
    )
    f2 = Finding(
        id=uuid.uuid4(),
        inspection_id=ins_a1.id,
        rule_id=rule_2.id,
        title="Blocked exit",
        severity="medium",
        status="fail",
        evidence_reference={},
        created_at=datetime(2026, 12, 5, 10, 6, tzinfo=timezone.utc),
    )
    f3 = Finding(
        id=uuid.uuid4(),
        inspection_id=ins_a2.id,
        rule_id=rule_1.id,
        title="PPE ok",
        severity="low",
        status="pass",
        evidence_reference={},
        created_at=datetime(2026, 12, 6, 10, 5, tzinfo=timezone.utc),
    )
    f4 = Finding(
        id=uuid.uuid4(),
        inspection_id=ins_a1.id,
        rule_id=rule_1.id,
        title="Needs review",
        severity="medium",
        status="review",
        evidence_reference={},
        created_at=datetime(2026, 12, 5, 10, 7, tzinfo=timezone.utc),
    )
    db_session.add_all([f1, f2, f3, f4])
    db_session.commit()

    # Field user is forbidden
    resp_forbidden = client.get(
        "/api/v1/admin/dashboard",
        headers=_auth_headers(field_user),
    )
    assert resp_forbidden.status_code == 403

    # Manager: all sites
    resp_all = client.get(
        "/api/v1/admin/dashboard",
        headers=_auth_headers(manager),
    )
    assert resp_all.status_code == 200
    data_all = resp_all.json()
    assert data_all["total"] == 3
    assert data_all["completed"] == 2
    assert data_all["passed"] == 1
    assert data_all["failed"] == 1
    assert data_all["pass_rate"] == 50
    assert data_all["failure_rate"] == 50
    assert data_all["pending_reviews"] == 1
    # Merged dashboard computes overdue (pending > 7 days) instead of None.
    assert data_all["overdue"] == 1
    assert len(data_all["failed_rules"]) == 2
    assert data_all["site_risks"][0]["site_id"] == str(site_a.id)
    assert data_all["site_risks"][0]["failed_inspections"] == 1
    assert data_all["site_risks"][0]["overdue_inspections"] == 0

    # Manager: filter to site_a and 2026-12-05..2026-12-05
    resp_filtered = client.get(
        f"/api/v1/admin/dashboard?site_id={site_a.id}&from_date=2026-12-05&to_date=2026-12-05",
        headers=_auth_headers(manager),
    )
    assert resp_filtered.status_code == 200
    data_f = resp_filtered.json()
    assert data_f["total"] == 1
    assert data_f["completed"] == 1
    assert data_f["passed"] == 0
    assert data_f["failed"] == 1
    assert data_f["pass_rate"] == 0
    assert data_f["failure_rate"] == 100
    assert data_f["pending_reviews"] == 1
