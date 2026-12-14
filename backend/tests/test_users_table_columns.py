"""End-to-end verification of PostgreSQL users (country/state/city/pincode/site_id), companies, and sites (supervisor_name)."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models.system import AuditLog
from app.models.users_sites import Company, Site, User


def _seed_admin_and_sites(db: Session) -> dict:
    pw = hash_password("SiteSense@2026")
    uid_tag = uuid.uuid4().hex[:6]

    company = Company(
        name=f"Test Logistics {uid_tag}",
        code=f"TST{uid_tag.upper()}",
        industry="warehouse",
        is_active=True,
    )
    db.add(company)
    db.flush()

    site_a = Site(
        name=f"Site Alpha {uid_tag}",
        type="warehouse",
        company_id=company.id,
        city="London",
        state="Greater London",
        country="United Kingdom",
        pincode="EC2A 4NE",
        active=True,
    )
    site_b = Site(
        name=f"Site Beta {uid_tag}",
        type="construction",
        company_id=company.id,
        city="Manchester",
        state="Greater Manchester",
        country="United Kingdom",
        pincode="M1 1AE",
        active=True,
    )
    db.add_all([site_a, site_b])
    db.flush()

    max_serial = db.query(User.serial_no).order_by(User.serial_no.desc().nulls_last()).first()
    next_serial = int((max_serial[0] if max_serial and max_serial[0] else 0) + 1)

    admin = User(
        serial_no=next_serial,
        first_name="System",
        last_name="Admin",
        email=f"users_col_admin_{uid_tag}@sitesense.io",
        role="admin",
        company_id=company.id,
        company_name=company.name,
        country="United Kingdom",
        state="Greater London",
        city="London",
        pincode="EC2A 4NE",
        supervision="Morgan Ellis",
        gender="Prefer not to say",
        is_active=True,
        password_hash=pw,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return {
        "admin": admin,
        "company": company,
        "site_a": site_a,
        "site_b": site_b,
        "next_serial": next_serial,
    }


def test_every_users_column_crud_auth_site_and_security_link(client: TestClient):
    insp = sa_inspect(engine)
    table_names = set(insp.get_table_names())
    assert "addresses" not in table_names
    assert "site_memberships" not in table_names
    assert "site_memory" not in table_names
    user_cols = [c["name"] for c in insp.get_columns("users")]
    user_col_set = set(user_cols)
    assert "phone_number" not in user_col_set
    assert "is_valid" not in user_col_set
    assert "token_version" not in user_col_set
    assert "address" not in user_col_set
    assert "address_id" not in user_col_set
    assert "user_context_archive" not in user_col_set
    assert {"company_id", "company_name", "site_id", "is_active", "country", "state", "city", "pincode"}.issubset(user_col_set)

    site_cols = {c["name"] for c in insp.get_columns("sites")}
    assert "supervisor_name" in site_cols

    comp_cols = [c["name"] for c in insp.get_columns("companies")]
    comp_col_set = set(comp_cols)
    assert "company_id" in comp_col_set
    assert "id" not in comp_col_set
    assert "serial_no" in comp_col_set
    assert "contact_phone" not in comp_col_set
    assert "address" not in comp_col_set
    assert {"country", "state", "city", "pincode", "is_active", "user_id"}.issubset(comp_col_set)
    assert comp_cols[-1] == "user_id"

    db = SessionLocal()
    try:
        seeded = _seed_admin_and_sites(db)
        admin_email = seeded["admin"].email
        company_id = str(seeded["company"].id)
        company_name = seeded["company"].name
        site_a_id = str(seeded["site_a"].id)
        site_b_id = str(seeded["site_b"].id)
        admin_serial = seeded["next_serial"]
    finally:
        db.close()

    # 1. Authenticate Admin (multi-site: site_id=None, site_ids has both sites, normalized address, company linked)
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": admin_email, "password": "SiteSense@2026"},
    )
    assert login_res.status_code == 200
    login_body = login_res.json()
    admin_hdr = {"Authorization": f"Bearer {login_body['token']}"}
    assert login_body["user"]["last_login_at"] is not None
    assert login_body["user"]["first_name"] == "System"
    assert login_body["user"]["last_name"] == "Admin"
    assert login_body["user"]["supervision"] == "Morgan Ellis"
    assert login_body["user"]["company_id"] == company_id
    assert login_body["user"]["company_name"] == company_name
    assert login_body["user"]["site_id"] is None
    assert set(login_body["user"]["site_ids"]) == {site_a_id, site_b_id}
    assert login_body["user"]["country"] == "United Kingdom"
    assert login_body["user"]["state"] == "Greater London"
    assert login_body["user"]["city"] == "London"
    assert login_body["user"]["pincode"] == "EC2A 4NE"
    assert login_body["user"]["address"] == {
        "country": "United Kingdom",
        "state": "Greater London",
        "city": "London",
        "pincode": "EC2A 4NE",
    }
    assert "phone_number" not in login_body["user"]
    assert "is_valid" not in login_body["user"]
    assert "token_version" not in login_body["user"]
    assert login_body["user"]["is_active"] is True

    # Also verify Employee ID login via serial_no
    emp_login = client.post(
        "/api/v1/auth/login",
        json={"email": f"ADM-{admin_serial:03d}", "password": "SiteSense@2026"},
    )
    assert emp_login.status_code == 200
    assert emp_login.json()["user"]["email"] == admin_email

    # 2. Create Supervisor/Reviewer with NULL site_id + multi-site supervisor_name links
    tag = uuid.uuid4().hex[:6]
    sup_email = f"supervisor_{tag}@sitesense.io"
    sup_res = client.post(
        "/api/v1/admin/users",
        headers=admin_hdr,
        json={
            "first_name": "Claire",
            "last_name": "Bennett",
            "email": sup_email,
            "password": "Password#123",
            "role": "reviewer",
            "company_id": company_id,
            "site_ids": [site_a_id, site_b_id],
            "country": "United Kingdom",
            "state": "Greater London",
            "city": "London",
            "pincode": "EC1A 1BB",
        },
    )
    assert sup_res.status_code == 201, sup_res.text
    sup_data = sup_res.json()
    assert sup_data["site_id"] is None
    assert set(sup_data["site_ids"]) == {site_a_id, site_b_id}
    assert sup_data["company_id"] == company_id
    assert sup_data["country"] == "United Kingdom"

    # 3. Create Field user with 1 primary site_id and normalized Address row
    user_email = f"inspector_{tag}@sitesense.io"
    create_res = client.post(
        "/api/v1/admin/users",
        headers=admin_hdr,
        json={
            "first_name": "Elena",
            "last_name": "Rostova",
            "email": user_email,
            "password": "Password#123",
            "role": "field",
            "site_id": site_a_id,
            "gender": "Female",
            "is_active": True,
            "city": "London",
            "state": "Greater London",
            "country": "United Kingdom",
            "pincode": "SW1A 1AA",
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    uid = created["id"]

    # Verify direct address columns on `users` + `serial_no` fallback for SQLite
    db = SessionLocal()
    try:
        row = db.query(User).filter(User.id == uuid.UUID(uid)).first()
        assert row is not None
        assert row.country == "United Kingdom"
        assert row.state == "Greater London"
        assert row.city == "London"
        assert row.pincode == "SW1A 1AA"
        if row.serial_no is None:
            row.serial_no = admin_serial + 2
            db.commit()
    finally:
        db.close()

    assert created["user_id"] == uid
    assert created["first_name"] == "Elena"
    assert created["last_name"] == "Rostova"
    assert created["name"] == "Elena Rostova"
    assert created["email"] == user_email
    assert created["role"] == "field"
    assert created["company_id"] == company_id
    assert created["company_name"] == company_name
    assert created["site_id"] == site_a_id
    assert site_a_id in created["site_ids"]
    assert created["supervision"] == "System Admin"
    assert created["gender"] == "Female"
    assert "phone_number" not in created
    assert "is_valid" not in created
    assert "token_version" not in created
    assert created["is_active"] is True
    assert created["city"] == "London"
    assert created["state"] == "Greater London"
    assert created["country"] == "United Kingdom"
    assert created["pincode"] == "SW1A 1AA"
    assert created["created_at"] is not None

    # 4. Verify GET /admin/users/{id}, GET /admin/users, and /sites scope for field user
    detail_res = client.get(f"/api/v1/admin/users/{uid}", headers=admin_hdr)
    assert detail_res.status_code == 200
    assert detail_res.json()["serial_no"] is not None

    user_login_1 = client.post(
        "/api/v1/auth/login",
        json={"email": user_email, "password": "Password#123"},
    )
    assert user_login_1.status_code == 200
    user_token_1 = user_login_1.json()["token"]
    user_refresh_1 = user_login_1.json()["refresh_token"]
    assert user_login_1.json()["user"]["last_login_at"] is not None

    sites_visible = client.get(
        "/api/v1/sites",
        headers={"Authorization": f"Bearer {user_token_1}"},
    )
    assert sites_visible.status_code == 200
    visible_ids = [s["id"] for s in sites_visible.json()["items"]]
    assert site_a_id in visible_ids
    assert site_b_id not in visible_ids

    # 5. Update user across name, email, gender, normalized address, supervision (supervisor email -> full name), site_id (Site B), role (manager)
    updated_email = f"manager_{tag}@sitesense.io"
    patch_res = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin_hdr,
        json={
            "first_name": "Elena",
            "last_name": "Vance",
            "email": updated_email,
            "role": "manager",
            "site_id": site_b_id,
            "supervision": sup_email,
            "gender": "Non-binary",
            "city": "Manchester",
            "state": "Greater Manchester",
            "country": "United Kingdom",
            "pincode": "M1 2AB",
        },
    )
    assert patch_res.status_code == 200, patch_res.text
    updated = patch_res.json()
    assert updated["name"] == "Elena Vance"
    assert updated["email"] == updated_email
    assert updated["role"] == "manager"
    assert updated["site_id"] == site_b_id
    assert site_b_id in updated["site_ids"]
    assert updated["supervision"] == "Claire Bennett"
    assert updated["gender"] == "Non-binary"
    assert updated["city"] == "Manchester"
    assert updated["pincode"] == "M1 2AB"
    assert updated["company_name"] == company_name

    # Role change revokes active refresh tokens cleanly
    old_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": user_refresh_1})
    assert old_ref.status_code == 401

    # 6. Password reset via AdminUserUpdate & test login with new password
    reset_res = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin_hdr,
        json={"password": "NewStrongPassword!9"},
    )
    assert reset_res.status_code == 200

    fail_old_pw = client.post(
        "/api/v1/auth/login",
        json={"email": updated_email, "password": "Password#123"},
    )
    assert fail_old_pw.status_code == 401

    ok_new_pw = client.post(
        "/api/v1/auth/login",
        json={"email": updated_email, "password": "NewStrongPassword!9"},
    )
    assert ok_new_pw.status_code == 200
    user_token_2 = ok_new_pw.json()["token"]

    # 7. Verify clearing site_id=None inherits sites from matching supervision, and clearing both removes all site links
    clear_sup_only = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin_hdr,
        json={"site_id": None},
    )
    assert clear_sup_only.status_code == 200
    assert set(clear_sup_only.json()["site_ids"]) == {site_a_id, site_b_id}

    clear_res = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin_hdr,
        json={"site_id": None, "supervision": ""},
    )
    assert clear_res.status_code == 200
    assert clear_res.json()["site_id"] is None
    assert clear_res.json()["site_ids"] == []
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {user_token_2}"}).status_code == 200

    # 8. Role escalation to super_admin must be rejected
    bad_role_res = client.patch(
        f"/api/v1/admin/users/{uid}",
        headers=admin_hdr,
        json={"role": "super_admin"},
    )
    assert bad_role_res.status_code == 400

    # 9. Verify AuditLog recorded create_user and update_user
    db = SessionLocal()
    try:
        logs = (
            db.query(AuditLog)
            .filter(AuditLog.entity_type == "user", AuditLog.entity_id == uuid.UUID(uid))
            .all()
        )
        actions = {log.action for log in logs}
        assert "create_user" in actions
        assert "update_user" in actions
        # Clean up test-scoped rows so shared SQLite DB stays isolated for subsequent tests
        db.query(Site).filter(Site.company_id == uuid.UUID(company_id)).delete(synchronize_session=False)
        db.query(User).filter(User.company_id == uuid.UUID(company_id)).delete(synchronize_session=False)
        db.query(Company).filter(Company.id == uuid.UUID(company_id)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
