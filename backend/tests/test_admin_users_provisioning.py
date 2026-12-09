"""Tests for Admin user provisioning with manager/reviewer/field roles and supervision column."""

import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.system import AuditLog
from app.models.users_sites import Company, Site, SiteMembership, User


@pytest.fixture()
def admin_provisioning_context():
    session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    admin_user = User(
        first_name="Divyani",
        last_name="Sharma",
        email=f"admin_{suffix}@example.com",
        role="admin",
        password_hash=hash_password("AdminTest@2026"),
        is_active=True,
    )
    company = Company(
        name=f"Provisioning Co {suffix}",
        code=f"PRV{suffix[:5].upper()}",
        industry="warehouse",
        is_active=True,
    )
    session.add_all([admin_user, company])
    session.flush()
    admin_user.company_id = company.id
    admin_user.company_name = company.name

    site = Site(
        company_id=company.id,
        name=f"North Warehouse {suffix}",
        type="warehouse",
        city="Pune",
        state="Maharashtra",
        country="India",
        pincode="411001",
        active=True,
    )
    session.add(site)
    session.commit()
    session.refresh(admin_user)
    session.refresh(site)

    token = create_access_token(
        subject=str(admin_user.id), email=admin_user.email, role="admin"
    )
    created_user_ids = [admin_user.id]

    try:
        yield {
            "headers": {"Authorization": f"Bearer {token}"},
            "admin_name": admin_user.name,
            "site_id": str(site.id),
            "company_id": company.id,
            "site_uuid": site.id,
            "created_user_ids": created_user_ids,
        }
    finally:
        cleanup = SessionLocal()
        try:
            cleanup.query(SiteMembership).filter(
                SiteMembership.user_id.in_(created_user_ids)
            ).delete(synchronize_session=False)
            cleanup.query(AuditLog).filter(
                AuditLog.user_id == admin_user.id
            ).delete(synchronize_session=False)
            cleanup.query(User).filter(User.id.in_(created_user_ids)).delete(
                synchronize_session=False
            )
            cleanup.query(Site).filter(Site.id == site.id).delete(
                synchronize_session=False
            )
            cleanup.query(Company).filter(Company.id == company.id).delete(
                synchronize_session=False
            )
            cleanup.commit()
        finally:
            cleanup.close()
        session.close()


@pytest.mark.parametrize(
    ("submitted_role", "expected_role"),
    [
        ("manager", "manager"),
        ("reviewer", "reviewer"),
        ("field", "field"),
    ],
)
def test_admin_creates_roles_under_admin_supervision(
    client: TestClient,
    admin_provisioning_context,
    submitted_role: str,
    expected_role: str,
):
    headers = admin_provisioning_context["headers"]
    suffix = uuid.uuid4().hex[:6]
    email = f"{expected_role}_{suffix}@example.com"

    res = client.post(
        "/api/v1/admin/users",
        headers=headers,
        json={
            "first_name": "Rohan",
            "last_name": "Verma",
            "email": email,
            "password": "Password123!",
            "role": submitted_role,
            "site_id": admin_provisioning_context["site_id"],
            "gender": "Male",
            "phone_number": "+91 9876543210",
            "is_valid": True,
            "is_active": True,
            "address": {
                "city": "Pune",
                "state": "Maharashtra",
                "country": "India",
                "pincode": "411001",
            },
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    created_id = uuid.UUID(body["id"])
    admin_provisioning_context["created_user_ids"].append(created_id)

    assert body["role"] == expected_role
    assert body["first_name"] == "Rohan"
    assert body["last_name"] == "Verma"
    assert body["name"] == "Rohan Verma"
    assert body["supervision"] == admin_provisioning_context["admin_name"]
    assert body["company_id"] == str(admin_provisioning_context["company_id"])
    assert body["company_name"] is not None
    assert body["gender"] == "Male"
    assert body["city"] == "Pune"
    assert body["state"] == "Maharashtra"
    assert body["country"] == "India"
    assert body["pincode"] == "411001"
    assert body["site_id"] == admin_provisioning_context["site_id"]

    # Confirm persisted in DB columns directly
    db = SessionLocal()
    try:
        db_user = db.query(User).filter(User.id == created_id).first()
        assert db_user is not None
        assert db_user.role == expected_role
        assert db_user.supervision == admin_provisioning_context["admin_name"]
        assert db_user.company_id == admin_provisioning_context["company_id"]
        assert db_user.city == "Pune"
        assert db_user.state == "Maharashtra"
        assert db_user.country == "India"
        assert db_user.pincode == "411001"
        mem = (
            db.query(SiteMembership)
            .filter(
                SiteMembership.user_id == created_id,
                SiteMembership.site_id == admin_provisioning_context["site_uuid"],
            )
            .first()
        )
        assert mem is not None
    finally:
        db.close()

    # Confirm list endpoint returns supervision and all fields
    list_res = client.get("/api/v1/admin/users?limit=100", headers=headers)
    assert list_res.status_code == 200
    found = [u for u in list_res.json()["items"] if u["id"] == body["id"]]
    assert len(found) == 1
    assert found[0]["supervision"] == admin_provisioning_context["admin_name"]
