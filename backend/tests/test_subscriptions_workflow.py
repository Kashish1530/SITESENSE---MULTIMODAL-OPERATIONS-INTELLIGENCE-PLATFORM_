"""End-to-end subscription request & approval workflow tests (real backend + DB)."""

import uuid
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models.subscriptions import SINGLE_SUBSCRIPTION_PLAN_ID, Subscription
from app.models.system import AuditLog
from app.models.users_sites import Company, User
from app.services.platform_service import (
    SEED_SUPER_ADMIN_EMAIL,
    SEED_SUPER_ADMIN_PASSWORD,
    PlatformService,
)

PASSWORD = "SiteSense@2026"


def _login(client: TestClient, email: str) -> str:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _super_login(client: TestClient) -> str:
    PlatformService.ensure_schema_and_seed(engine)
    res = client.post(
        "/api/v1/platform/auth/login",
        json={"email": SEED_SUPER_ADMIN_EMAIL, "password": SEED_SUPER_ADMIN_PASSWORD},
    )
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _make_company(session: Session, suffix: str) -> Company:
    company = Company(name=f"Sub Test Org {suffix}", code=f"SUB{suffix.upper()}")
    session.add(company)
    session.flush()
    return company


def _make_user(
    session: Session, *, email: str, role: str, company: Company | None, name: str
) -> User:
    user = User(
        name=name,
        email=email,
        role=role,
        password_hash=hash_password(PASSWORD),
        company_id=company.id if company else None,
    )
    session.add(user)
    session.flush()
    return user


def test_subscription_request_approval_workflow(client: TestClient):
    PlatformService.ensure_schema_and_seed(engine)
    session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    today = date.today()

    try:
        company = _make_company(session, suffix)
        other_company = _make_company(session, f"{suffix}b")
        admin = _make_user(
            session,
            email=f"sub.admin.{suffix}@example.io",
            role="admin",
            company=company,
            name="Company Admin",
        )
        employee = _make_user(
            session,
            email=f"sub.employee.{suffix}@example.io",
            role="field",
            company=company,
            name="Field Employee",
        )
        other_admin = _make_user(
            session,
            email=f"sub.other.{suffix}@example.io",
            role="admin",
            company=other_company,
            name="Other Admin",
        )
        session.commit()

        admin_headers = _headers(_login(client, admin.email))
        employee_headers = _headers(_login(client, employee.email))
        other_headers = _headers(_login(client, other_admin.email))
        super_headers = _headers(_super_login(client))

        # There is exactly one subscription; the backend serves it (no plan picker).
        plan_res = client.get("/api/v1/platform/subscription-plans", headers=super_headers)
        assert plan_res.status_code == 200, plan_res.text
        assert len(plan_res.json()) == 1
        plan_id = plan_res.json()[0]["id"]
        assert plan_id == str(SINGLE_SUBSCRIPTION_PLAN_ID)

        # Company admin forbidden from platform endpoints.
        forbidden = client.get("/api/v1/platform/subscription-requests", headers=admin_headers)
        assert forbidden.status_code == 403

        # Plans load from backend for company users.
        plans = client.get("/api/v1/subscriptions/plans", headers=admin_headers)
        assert plans.status_code == 200, plans.text
        assert any(p["id"] == plan_id for p in plans.json())

        # Employee cannot submit (backend enforcement), but can read own-company status.
        emp_create = client.post(
            "/api/v1/subscriptions/requests",
            headers=employee_headers,
            json={"planId": plan_id},
        )
        assert emp_create.status_code == 403, emp_create.text
        emp_current = client.get("/api/v1/subscriptions/current", headers=employee_headers)
        assert emp_current.status_code == 200, emp_current.text
        assert emp_current.json()["status"] == "free"

        # Company Admin submits; a forged companyId in the payload is ignored.
        create_res = client.post(
            "/api/v1/subscriptions/requests",
            headers=admin_headers,
            json={
                "planId": plan_id,
                "billingCycle": "yearly",
                "requestedDurationMonths": 6,
                "comments": "Please review our expansion.",
                "companyId": str(other_company.id),
                "requestedBy": str(other_admin.id),
            },
        )
        assert create_res.status_code == 201, create_res.text
        created = create_res.json()
        assert created["status"] == "pending"
        assert created["companyId"] == str(company.id)
        assert created["requestedBy"]["email"] == admin.email
        request_id = created["id"]

        # Duplicate pending request is prevented.
        dup = client.post(
            "/api/v1/subscriptions/requests",
            headers=admin_headers,
            json={"planId": plan_id},
        )
        assert dup.status_code == 409, dup.text

        # Another company sees none of this company's data.
        other_reqs = client.get("/api/v1/subscriptions/requests", headers=other_headers)
        assert other_reqs.status_code == 200
        assert all(r["id"] != request_id for r in other_reqs.json())
        other_current = client.get("/api/v1/subscriptions/current", headers=other_headers)
        assert other_current.json()["status"] == "free"

        # Requesting company sees pending status and history.
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "pending"
        assert current.json()["pendingRequest"]["id"] == request_id

        # Super Admin sees and inspects the request.
        listed = client.get("/api/v1/platform/subscription-requests", headers=super_headers)
        assert listed.status_code == 200, listed.text
        match = next((r for r in listed.json() if r["id"] == request_id), None)
        assert match is not None
        detail = client.get(
            f"/api/v1/platform/subscription-requests/{request_id}", headers=super_headers
        )
        assert detail.status_code == 200
        assert detail.json()["companyName"] == company.name
        assert detail.json()["requestedPlanId"] == plan_id
        assert detail.json()["requestedDurationMonths"] == 6

        # Rejection requires a reason.
        blank_reject = client.post(
            f"/api/v1/platform/subscription-requests/{request_id}/reject",
            headers=super_headers,
            json={"rejectionReason": "  "},
        )
        assert blank_reject.status_code == 422, blank_reject.text

        # Approve: expiry = start + requested duration (6 months); subscription activates.
        approve = client.post(
            f"/api/v1/platform/subscription-requests/{request_id}/approve",
            headers=super_headers,
            json={"startDate": today.isoformat(), "internalReviewNote": "Verified."},
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["status"] == "approved"
        assert approve.json()["reviewedBy"]["email"] == SEED_SUPER_ADMIN_EMAIL

        # Duplicate approval / rejection after approval is prevented.
        dup_approve = client.post(
            f"/api/v1/platform/subscription-requests/{request_id}/approve",
            headers=super_headers,
            json={"startDate": today.isoformat()},
        )
        assert dup_approve.status_code == 409, dup_approve.text
        reject_after = client.post(
            f"/api/v1/platform/subscription-requests/{request_id}/reject",
            headers=super_headers,
            json={"rejectionReason": "Too late."},
        )
        assert reject_after.status_code == 409, reject_after.text

        # Company now sees the active subscription.
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        body = current.json()
        assert body["status"] == "active"
        assert body["subscription"]["planId"] == plan_id
        assert body["subscription"]["startDate"] == today.isoformat()
        expected_end = date(today.year + (today.month + 5) // 12, (today.month + 5) % 12 + 1, today.day)
        # (month arithmetic via explicit computation below avoids brittle literals)
        y, m = today.year, today.month + 6
        while m > 12:
            m -= 12
            y += 1
        expected_end = date(y, m, min(today.day, 28) if today.day > 28 else today.day)
        assert body["subscription"]["endDate"] == expected_end.isoformat(), body["subscription"]

        # Upgrade request: current subscription stays intact while pending...
        upgrade = client.post(
            "/api/v1/subscriptions/requests",
            headers=admin_headers,
            json={"planId": plan_id, "comments": "Upgrade please."},
        )
        assert upgrade.status_code == 201, upgrade.text
        upgrade_id = upgrade.json()["id"]
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "active"
        assert current.json()["subscription"]["id"] == body["subscription"]["id"]

        # ...and a rejected upgrade does not modify the active subscription.
        reject_upgrade = client.post(
            f"/api/v1/platform/subscription-requests/{upgrade_id}/reject",
            headers=super_headers,
            json={"rejectionReason": "Provide usage justification.", "internalReviewNote": "Internal only."},
        )
        assert reject_upgrade.status_code == 200, reject_upgrade.text
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "active"
        assert current.json()["subscription"]["id"] == body["subscription"]["id"]
        assert current.json()["latestRequest"]["rejectionReason"] == "Provide usage justification."

        # A rejected company can submit a new request; approving a renewal supersedes the old plan.
        renewal = client.post(
            "/api/v1/subscriptions/requests",
            headers=admin_headers,
            json={"planId": plan_id},
        )
        assert renewal.status_code == 201, renewal.text
        renewal_id = renewal.json()["id"]
        approve_renewal = client.post(
            f"/api/v1/platform/subscription-requests/{renewal_id}/approve",
            headers=super_headers,
            json={"startDate": today.isoformat()},
        )
        assert approve_renewal.status_code == 200, approve_renewal.text
        session.expire_all()
        old_sub = session.query(Subscription).filter(
            Subscription.id == uuid.UUID(body["subscription"]["id"])
        ).first()
        assert old_sub.status == "superseded"
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "active"
        assert current.json()["subscription"]["id"] != body["subscription"]["id"]

        # Audit events recorded for the lifecycle transitions.
        actions = {
            row.action
            for row in session.query(AuditLog)
            .filter(AuditLog.entity_id == uuid.UUID(request_id))
            .all()
        }
        assert "subscription_request_created" in actions
        assert "subscription_request_approved" in actions
        assert "subscription_activated" in actions
        created_row = session.query(Subscription).filter(
            Subscription.id == uuid.UUID(request_id)
        ).first()
        # Single-table lifecycle: the first row was superseded by the renewal approval.
        assert created_row.status == "superseded"
        assert created_row.reviewed_by is not None
        assert created_row.reviewed_at is not None
    finally:
        session.close()


def test_super_admin_can_change_dates_and_revoke_subscription(client: TestClient):
    PlatformService.ensure_schema_and_seed(engine)
    session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    today = date.today()
    try:
        company = _make_company(session, suffix)
        admin = _make_user(
            session,
            email=f"sub.dates.{suffix}@example.io",
            role="admin",
            company=company,
            name="Dates Admin",
        )
        plan_id = SINGLE_SUBSCRIPTION_PLAN_ID
        session.commit()

        admin_headers = _headers(_login(client, admin.email))
        super_headers = _headers(_super_login(client))
        employee = _make_user(
            session,
            email=f"sub.dates.emp.{suffix}@example.io",
            role="field",
            company=company,
            name="Dates Employee",
        )
        session.commit()
        employee_headers = _headers(_login(client, employee.email))

        created = client.post(
            "/api/v1/subscriptions/requests", headers=admin_headers, json={"planId": str(plan_id)}
        )
        assert created.status_code == 201, created.text
        request_id = created.json()["id"]

        approved = client.post(
            f"/api/v1/platform/subscription-requests/{request_id}/approve",
            headers=super_headers,
            json={"startDate": today.isoformat()},
        )
        assert approved.status_code == 200, approved.text
        subscription = approved.json()["subscription"]
        assert subscription is not None and subscription["status"] == "active"
        subscription_id = subscription["id"]

        # Company users cannot call the management endpoints.
        forbidden = client.patch(
            f"/api/v1/platform/company-subscriptions/{subscription_id}",
            headers=admin_headers,
            json={"startDate": today.isoformat(), "endDate": today.isoformat()},
        )
        assert forbidden.status_code == 403, forbidden.text

        # End date must be after start date.
        invalid = client.patch(
            f"/api/v1/platform/company-subscriptions/{subscription_id}",
            headers=super_headers,
            json={"startDate": today.isoformat(), "endDate": today.isoformat()},
        )
        assert invalid.status_code == 400, invalid.text

        # Super Admin extends the subscription by a year.
        new_end = date(today.year + 2, today.month, min(today.day, 28))
        changed = client.patch(
            f"/api/v1/platform/company-subscriptions/{subscription_id}",
            headers=super_headers,
            json={"startDate": today.isoformat(), "endDate": new_end.isoformat(), "reason": "Extended term."},
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["subscription"]["endDate"] == new_end.isoformat()

        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "active"
        assert current.json()["subscription"]["endDate"] == new_end.isoformat()

        # Revoke: company loses access immediately.
        revoked = client.post(
            f"/api/v1/platform/company-subscriptions/{subscription_id}/revoke",
            headers=super_headers,
            json={"reason": "Policy violation."},
        )
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["subscription"]["status"] == "revoked"
        assert revoked.json()["subscription"]["revocationReason"] == "Policy violation."

        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "revoked"
        current_emp = client.get("/api/v1/subscriptions/current", headers=employee_headers)
        assert current_emp.json()["status"] == "revoked"

        # Revoking again / editing dates on a revoked subscription is prevented.
        again = client.post(
            f"/api/v1/platform/company-subscriptions/{subscription_id}/revoke",
            headers=super_headers, json={},
        )
        assert again.status_code == 409, again.text
        edit_revoked = client.patch(
            f"/api/v1/platform/company-subscriptions/{subscription_id}",
            headers=super_headers,
            json={"startDate": today.isoformat(), "endDate": new_end.isoformat()},
        )
        assert edit_revoked.status_code == 409, edit_revoked.text

        # The company can request again after revocation, and approval reactivates access.
        re_request = client.post(
            "/api/v1/subscriptions/requests", headers=admin_headers, json={"planId": str(plan_id)}
        )
        assert re_request.status_code == 201, re_request.text
        re_approved = client.post(
            f"/api/v1/platform/subscription-requests/{re_request.json()['id']}/approve",
            headers=super_headers, json={"startDate": today.isoformat()},
        )
        assert re_approved.status_code == 200, re_approved.text
        current = client.get("/api/v1/subscriptions/current", headers=admin_headers)
        assert current.json()["status"] == "active"

        actions = {
            row.action for row in session.query(AuditLog)
            .filter(AuditLog.entity_id == uuid.UUID(request_id)).all()
        }
        assert "subscription_dates_changed" in actions
        assert "subscription_revoked" in actions
    finally:
        session.close()


def test_expired_subscription_is_not_treated_as_active(client: TestClient):
    session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    today = date.today()
    try:
        company = _make_company(session, suffix)
        admin = _make_user(
            session,
            email=f"sub.expired.{suffix}@example.io",
            role="admin",
            company=company,
            name="Expiring Admin",
        )
        sub = Subscription(
            company_id=company.id,
            requested_by=admin.id,
            status="active",
            billing_cycle="yearly",
            start_date=today - timedelta(days=400),
            end_date=today - timedelta(days=30),
            approved_by=admin.id,
        )
        session.add(sub)
        session.commit()

        headers = _headers(_login(client, admin.email))
        current = client.get("/api/v1/subscriptions/current", headers=headers)
        assert current.status_code == 200, current.text
        assert current.json()["status"] == "expired"

        session.expire_all()
        row = session.query(Subscription).filter(Subscription.id == sub.id).first()
        assert row.status == "expired"

        # A second read must not record a duplicate expiry audit event.
        again = client.get("/api/v1/subscriptions/current", headers=headers)
        assert again.json()["status"] == "expired"
        expiry_audits = [
            log for log in session.query(AuditLog).filter(AuditLog.action == "subscription_expired").all()
            if (log.details or {}).get("subscriptionId") == str(sub.id)
        ]
        assert len(expiry_audits) == 1
    finally:
        session.close()
