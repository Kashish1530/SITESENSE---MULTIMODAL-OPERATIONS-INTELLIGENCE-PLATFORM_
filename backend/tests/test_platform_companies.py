"""Database persistence and RBAC tests for Platform Super Admin endpoints."""

import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import SessionLocal
from app.models.system import AuditLog
from app.models.users_sites import Company, PlatformCompanyRequest, User


@pytest.fixture()
def platform_actors():
    session = SessionLocal()
    super_email = f"super_{uuid.uuid4().hex[:8]}@sitesense.test"
    admin_email = f"admin_{uuid.uuid4().hex[:8]}@sitesense.test"

    super_user = User(
        name="Platform Tester",
        email=super_email,
        role="super_admin",
        password_hash=hash_password("PlatformTest@2026"),
        is_active=True,
        is_valid=True,
    )
    company_admin = User(
        name="Company Admin Tester",
        email=admin_email,
        role="admin",
        password_hash=hash_password("AdminTest@2026"),
        is_active=True,
        is_valid=True,
    )
    session.add_all([super_user, company_admin])
    session.commit()
    session.refresh(super_user)
    session.refresh(company_admin)

    created_company_ids = []
    created_admin_ids = [super_user.id, company_admin.id]

    try:
        super_token = create_access_token(
            subject=str(super_user.id), email=super_user.email, role="super_admin"
        )
        admin_token = create_access_token(
            subject=str(company_admin.id), email=company_admin.email, role="admin"
        )
        yield {
            "super_headers": {"Authorization": f"Bearer {super_token}"},
            "admin_headers": {"Authorization": f"Bearer {admin_token}"},
            "super_user_id": super_user.id,
            "created_company_ids": created_company_ids,
            "created_admin_ids": created_admin_ids,
        }
    finally:
        cleanup = SessionLocal()
        try:
            if created_company_ids:
                cleanup.query(Company).filter(Company.id.in_(created_company_ids)).delete(
                    synchronize_session=False
                )
            cleanup.query(AuditLog).filter(AuditLog.user_id.in_(created_admin_ids)).delete(
                synchronize_session=False
            )
            cleanup.query(User).filter(User.id.in_(created_admin_ids)).delete(
                synchronize_session=False
            )
            cleanup.commit()
        finally:
            cleanup.close()
        session.close()


def test_platform_company_crud_persists_to_postgres(client: TestClient, platform_actors):
    headers = platform_actors["super_headers"]
    unique_suffix = uuid.uuid4().hex[:6].upper()
    code = f"TST{unique_suffix}"
    contact_email = f"owner_{unique_suffix.lower()}@example.com"

    # Non-super-admin cannot access platform endpoints
    forbidden = client.get("/api/v1/platform/companies", headers=platform_actors["admin_headers"])
    assert forbidden.status_code == 403

    # Create company via API
    create_res = client.post(
        "/api/v1/platform/companies",
        headers=headers,
        json={
            "name": f"Test Co {unique_suffix}",
            "code": f" {code.lower()} ",
            "industry": "construction",
            "contact_person": "Alex Mercer",
            "contact_email": f" {contact_email.upper()} ",
            "contact_phone": "+1 555 888 9999",
            "address": "742 Evergreen Terrace",
            "password": "CompanyChosen@99",
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    company_id = uuid.UUID(created["id"])
    platform_actors["created_company_ids"].append(company_id)

    assert created["code"] == code
    assert created["contact_email"] == contact_email
    assert created["contact_person"] == "Alex Mercer"
    assert created["contact_phone"] == "+1 555 888 9999"
    assert created["address"] == "742 Evergreen Terrace"
    assert created["industry"] == "construction"
    assert created["status"] == "Active"

    # Verify persisted directly in PostgreSQL (companies + users table)
    db = SessionLocal()
    try:
        db_company = db.query(Company).filter(Company.id == company_id).first()
        assert db_company is not None
        assert db_company.name == f"Test Co {unique_suffix}"
        assert db_company.code == code
        assert db_company.contact_person == "Alex Mercer"
        assert db_company.contact_email == contact_email
        assert db_company.address == "742 Evergreen Terrace"
        assert db_company.city == "742 Evergreen Terrace"
        assert db_company.is_active is True

        db_admin = db.query(User).filter(User.email == contact_email).first()
        assert db_admin is not None
        assert db_admin.role == "admin"
        assert db_admin.name == "Alex Mercer"
        assert db_admin.company_id == company_id
        assert db_admin.company_name == f"Test Co {unique_suffix}"
        assert db_admin.supervision == "Platform Tester"
        assert verify_password("CompanyChosen@99", db_admin.password_hash) is True
        assert db_company.user_id == db_admin.id
    finally:
        db.close()

    # Verify appears in list endpoint
    list_res = client.get("/api/v1/platform/companies", headers=headers)
    assert list_res.status_code == 200
    assert any(item["id"] == created["id"] for item in list_res.json()["items"])

    # Duplicate code returns 409 Conflict
    dup_res = client.post(
        "/api/v1/platform/companies",
        headers=headers,
        json={
            "name": "Another Company",
            "code": code.lower(),
            "contact_person": "Other",
            "contact_email": f"other_{unique_suffix.lower()}@example.com",
        },
    )
    assert dup_res.status_code == 409

    # Update & deactivate company
    patch_res = client.patch(
        f"/api/v1/platform/companies/{created['id']}",
        headers=headers,
        json={"name": f"Updated Co {unique_suffix}", "is_active": False},
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["name"] == f"Updated Co {unique_suffix}"
    assert patched["status"] == "Inactive"
    assert patched["is_active"] is False

    # Audit log entry created
    logs_res = client.get("/api/v1/platform/audit-logs", headers=headers)
    assert logs_res.status_code == 200
    assert any(
        entry["targetId"] == created["id"] and entry["action"] == "company_created"
        for entry in logs_res.json()["items"]
    )

    # Delete company -> also deletes the company admin user
    del_res = client.delete(f"/api/v1/platform/companies/{created['id']}", headers=headers)
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["deleted"] is True
    assert del_res.json()["usersDeleted"] >= 1
    platform_actors["created_company_ids"].remove(company_id)

    verify_db = SessionLocal()
    try:
        assert verify_db.query(Company).filter(Company.id == company_id).first() is None
        assert verify_db.query(User).filter(User.email == contact_email).first() is None
    finally:
        verify_db.close()


def test_platform_super_admin_crud_and_delete(client: TestClient, platform_actors):
    headers = platform_actors["super_headers"]
    unique_suffix = uuid.uuid4().hex[:6].lower()
    email = f"sa_{unique_suffix}@example.com"

    # Create Super Admin with full users-table fields
    create_res = client.post(
        "/api/v1/platform/admins",
        headers=headers,
        json={
            "first_name": "Aarav",
            "last_name": "Patel",
            "email": email,
            "password": "SuperPassword@123",
            "gender": "Male",
            "supervision": "Platform Tester",
            "company_name": "SiteSense HQ",
            "city": "Pune",
            "state": "Maharashtra",
            "country": "India",
            "pincode": "411001",
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    created_id = uuid.UUID(created["id"])
    platform_actors["created_admin_ids"].append(created_id)
    assert created["first_name"] == "Aarav"
    assert created["last_name"] == "Patel"
    assert created["gender"] == "Male"
    assert created["city"] == "Pune"
    assert created["supervision"] == "Platform Tester"

    # Deactivate and reactivate
    deact_res = client.patch(
        f"/api/v1/platform/admins/{created['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert deact_res.status_code == 200
    assert deact_res.json()["is_active"] is False

    react_res = client.patch(
        f"/api/v1/platform/admins/{created['id']}",
        headers=headers,
        json={"is_active": True},
    )
    assert react_res.status_code == 200
    assert react_res.json()["is_active"] is True

    # Cannot delete self
    self_del = client.delete(
        f"/api/v1/platform/admins/{platform_actors['super_user_id']}",
        headers=headers,
    )
    assert self_del.status_code == 403

    # Delete created Super Admin
    del_res = client.delete(f"/api/v1/platform/admins/{created['id']}", headers=headers)
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["deleted"] is True
    platform_actors["created_admin_ids"].remove(created_id)


def test_platform_requests_support_string_ids_and_updates(client: TestClient, platform_actors):
    headers = platform_actors["super_headers"]
    req_id = f"PLATFORM-REQUEST-{uuid.uuid4().hex[:6].upper()}"
    db = SessionLocal()
    try:
        db.add(
            PlatformCompanyRequest(
                id=req_id,
                company_name="Legacy Req Co",
                requester_name="Jordan Lee",
                contact_email="jordan@legacyreq.test",
                message="Need onboarding access.",
                submitted_at="2026-04-01",
                status="pending",
                reminder_history=[],
                history=[],
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        list_res = client.get("/api/v1/platform/requests", headers=headers)
        assert list_res.status_code == 200, list_res.text
        matching = [item for item in list_res.json()["items"] if item["id"] == req_id]
        assert len(matching) == 1
        assert matching[0]["submitted_at"] == "2026-04-01"

        patch_res = client.patch(
            f"/api/v1/platform/requests/{req_id}",
            headers=headers,
            json={"status": "under_review"},
        )
        assert patch_res.status_code == 200, patch_res.text
        assert patch_res.json()["status"] == "under_review"
    finally:
        cleanup = SessionLocal()
        try:
            cleanup.query(PlatformCompanyRequest).filter(PlatformCompanyRequest.id == req_id).delete()
            cleanup.commit()
        finally:
            cleanup.close()


def test_delete_platform_company_cascades_all_related_data(client: TestClient, platform_actors):
    from app.models.agent_review import ChatMessage, ChatSession, Review
    from app.models.inspections_media import Inspection, Media
    from app.models.knowledge_compliance import Finding, Policy, Rule
    from app.models.system import Notification, Report
    from app.models.users_sites import RefreshToken, Site, SiteMembership

    headers = platform_actors["super_headers"]
    suffix = uuid.uuid4().hex[:6].upper()
    company_name = f"Cascade Co {suffix}"
    contact_email = f"owner_{suffix.lower()}@cascade.test"

    db = SessionLocal()
    try:
        company = Company(
            name=company_name,
            code=f"CSC{suffix}",
            industry="warehouse",
            contact_person="Cascade Owner",
            contact_email=contact_email,
            is_active=True,
        )
        db.add(company)
        db.flush()

        comp_user = User(
            name=f"User {suffix}",
            email=f"user_{suffix.lower()}@cascade.test",
            role="reviewer",
            company_id=company.id,
            password_hash=hash_password("Cascade@2026"),
            is_active=True,
            is_valid=True,
        )
        db.add(comp_user)
        db.flush()

        site = Site(
            name=f"Site {suffix}",
            type="warehouse",
            company_id=company.id,
            user_id=comp_user.id,
        )
        db.add(site)
        db.flush()

        db.add(SiteMembership(user_id=comp_user.id, site_id=site.id))
        db.add(
            RefreshToken(
                user_id=comp_user.id,
                token=f"tok_{suffix}",
                expires_at=db.query(User).filter(User.id == comp_user.id).first().created_at,
            )
        )
        db.add(Notification(user_id=comp_user.id, title="Alert", message="Test", notification_type="info"))

        inspection = Inspection(site_id=site.id, user_id=comp_user.id, status="pending", summary=f"Insp {suffix}")
        db.add(inspection)
        db.flush()

        media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            uploaded_by=comp_user.id,
            filename="img.jpg",
            type="image",
            path=f"test/{suffix}/img.jpg",
        )
        db.add(media)
        db.flush()

        policy = Policy(
            site_id=site.id,
            title=f"Policy {suffix}",
            version="v1.0",
            source_file=f"pol_{suffix}.pdf",
            file_path=f"pol/{suffix}.pdf",
            effective_date=db.query(User).filter(User.id == comp_user.id).first().created_at,
        )
        db.add(policy)
        db.flush()

        rule = Rule(
            policy_id=policy.id,
            name=f"Rule {suffix}",
            description="Wear PPE",
            rule_type="required_object",
            parameters={"object": "helmet"},
            policy_ref="PPE-1",
        )
        db.add(rule)
        db.flush()

        finding = Finding(
            inspection_id=inspection.id,
            site_id=site.id,
            rule_id=rule.id,
            media_id=media.id,
            status="fail",
            reasoning="Missing helmet",
            evidence_ids=[str(media.id)],
        )
        db.add(finding)
        db.flush()

        review = Review(
            item_type="finding",
            item_id=finding.id,
            inspection_id=inspection.id,
            site_id=site.id,
            original_value={"status": "fail"},
            action="accepted",
            reviewer_id=comp_user.id,
        )
        db.add(review)
        db.add(
            Report(
                inspection_id=inspection.id,
                site_id=site.id,
                generated_by=comp_user.id,
                report_type="pdf",
                file_path=f"rep/{suffix}.pdf",
            )
        )

        chat = ChatSession(user_id=comp_user.id, site_id=site.id, title="Chat")
        db.add(chat)
        db.flush()
        db.add(
            ChatMessage(
                session_id=chat.id,
                user_id=comp_user.id,
                site_id=site.id,
                attached_media_id=media.id,
                role="user",
                content="hi",
            )
        )
        db.add(
            PlatformCompanyRequest(
                id=f"REQ-{suffix}",
                company_name=company_name,
                requester_name="Cascade Owner",
                contact_email=contact_email,
                message="Onboard",
                submitted_at="2026-05-01",
                status="approved",
            )
        )
        db.commit()

        company_id = company.id
        site_id = site.id
        user_id = comp_user.id
        inspection_id = inspection.id
        media_id = media.id
        finding_id = finding.id
        review_id = review.id
        chat_id = chat.id
    finally:
        db.close()

    del_res = client.delete(f"/api/v1/platform/companies/{company_id}", headers=headers)
    assert del_res.status_code == 200, del_res.text
    body = del_res.json()
    assert body["deleted"] is True
    assert body["sitesDeleted"] == 1
    assert body["usersDeleted"] == 1

    verify = SessionLocal()
    try:
        assert verify.query(Company).filter(Company.id == company_id).first() is None
        assert verify.query(Site).filter(Site.id == site_id).first() is None
        assert verify.query(User).filter(User.id == user_id).first() is None
        assert verify.query(Inspection).filter(Inspection.id == inspection_id).first() is None
        assert verify.query(Media).filter(Media.id == media_id).first() is None
        assert verify.query(Finding).filter(Finding.id == finding_id).first() is None
        assert verify.query(Review).filter(Review.id == review_id).first() is None
        assert verify.query(ChatSession).filter(ChatSession.id == chat_id).first() is None
        assert verify.query(PlatformCompanyRequest).filter(PlatformCompanyRequest.id == f"REQ-{suffix}").first() is None
    finally:
        verify.close()


def test_delete_platform_company_cascades_when_links_use_company_name_only(client: TestClient, platform_actors):
    from app.models.users_sites import Site, SiteMembership

    headers = platform_actors["super_headers"]
    suffix = uuid.uuid4().hex[:6].upper()
    company_name = f"NameLink Co {suffix}"

    db = SessionLocal()
    try:
        company = Company(
            name=company_name,
            code=f"NML{suffix}",
            industry="warehouse",
            contact_person="NameLink Owner",
            contact_email=f"owner_{suffix.lower()}@namelink.test",
            is_active=True,
        )
        db.add(company)
        db.flush()

        comp_user = User(
            name=f"NameUser {suffix}",
            email=f"nameuser_{suffix.lower()}@namelink.test",
            role="admin",
            company_id=None,
            company_name=company_name,
            password_hash=hash_password("NameLink@2026"),
            is_active=True,
            is_valid=True,
        )
        db.add(comp_user)
        db.flush()

        site = Site(
            name=f"NameSite {suffix}",
            type="warehouse",
            company_id=None,
            user_id=comp_user.id,
        )
        db.add(site)
        db.flush()
        db.add(SiteMembership(user_id=comp_user.id, site_id=site.id))
        db.commit()

        company_id = company.id
        site_id = site.id
        user_id = comp_user.id
    finally:
        db.close()

    del_res = client.delete(f"/api/v1/platform/companies/{company_id}", headers=headers)
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["sitesDeleted"] == 1
    assert del_res.json()["usersDeleted"] == 1

    verify = SessionLocal()
    try:
        assert verify.query(Company).filter(Company.id == company_id).first() is None
        assert verify.query(Site).filter(Site.id == site_id).first() is None
        assert verify.query(User).filter(User.id == user_id).first() is None
    finally:
        verify.close()
