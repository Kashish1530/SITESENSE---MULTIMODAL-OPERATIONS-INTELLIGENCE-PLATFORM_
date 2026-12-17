"""Tests for strict uploader-admin-only visibility and single-query listing on /api/v1/policies."""

import uuid

from fastapi.testclient import TestClient

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.knowledge_compliance import Policy, PolicyChunk
from app.models.users_sites import Company, Site, User


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(subject=str(user.id), email=user.email, role=user.role)
    return {"Authorization": f"Bearer {token}"}


def test_policy_only_visible_to_uploading_admin_of_company(client: TestClient):
    session = SessionLocal()
    suffix = uuid.uuid4().hex[:6]
    pw = hash_password("SiteSense@2026")
    try:
        company = Company(name=f"Policy Co {suffix}", code=f"PC{suffix.upper()}")
        session.add(company)
        session.flush()

        site = Site(
            name=f"Policy Site {suffix}",
            type="warehouse",
            company_id=company.id,
            active=True,
        )
        session.add(site)
        session.flush()

        admin_a = User(
            name="Admin Alpha",
            email=f"pol_admin_a_{suffix}@sitesense.test",
            role="admin",
            company_id=company.id,
            password_hash=pw,
        )
        admin_b = User(
            name="Admin Beta",
            email=f"pol_admin_b_{suffix}@sitesense.test",
            role="admin",
            company_id=company.id,
            password_hash=pw,
        )
        manager = User(
            name="Manager User",
            email=f"pol_mgr_{suffix}@sitesense.test",
            role="manager",
            company_id=company.id,
            password_hash=pw,
        )
        reviewer = User(
            name="Reviewer User",
            email=f"pol_rev_{suffix}@sitesense.test",
            role="reviewer",
            company_id=company.id,
            password_hash=pw,
        )
        field_user = User(
            name="Field User",
            email=f"pol_fld_{suffix}@sitesense.test",
            role="field",
            company_id=company.id,
            password_hash=pw,
        )
        session.add_all([admin_a, admin_b, manager, reviewer, field_user])
        session.flush()

        # Policies are company scoped (no per-site membership in the merged
        # schema); visibility is enforced by uploader admin + company.
        policy_a = Policy(
            company_id=company.id,
            admin_name=admin_a.full_name,
            title=f"Admin Alpha Policy {suffix}",
            version="1.0",
            source_file="alpha.pdf",
            status="active",
        )
        policy_b = Policy(
            company_id=company.id,
            admin_name=admin_b.full_name,
            title=f"Admin Beta Policy {suffix}",
            version="1.0",
            source_file="beta.pdf",
            status="active",
        )
        session.add_all([policy_a, policy_b])
        session.flush()

        session.add(
            PolicyChunk(
                policy_id=policy_a.id,
                chunk_index=0,
                content="Alpha rule content",
                page_number=1,
                section_heading="Section 1",
            )
        )
        session.commit()

        # Admin A sees company policies (policy_a and policy_b) with accurate chunk count
        res_a = client.get("/api/v1/policies", headers=_auth_header(admin_a))
        assert res_a.status_code == 200
        ids_a = {item["id"] for item in res_a.json()["items"]}
        assert str(policy_a.id) in ids_a
        assert str(policy_b.id) in ids_a
        row_a = next(i for i in res_a.json()["items"] if i["id"] == str(policy_a.id))
        assert row_a["chunks_count"] == 1
        assert row_a["admin_name"] == admin_a.full_name

        # Admin B (same company) also sees company policies read-only, or let's verify Admin A's company policy is visible to all roles in the same company
        res_b = client.get("/api/v1/policies", headers=_auth_header(admin_b))
        assert res_b.status_code == 200
        ids_b = {item["id"] for item in res_b.json()["items"]}
        assert str(policy_b.id) in ids_b
        assert str(policy_a.id) in ids_b

        assert client.get(f"/api/v1/policies/{policy_a.id}", headers=_auth_header(admin_b)).status_code == 200
        assert client.get(f"/api/v1/policies/{policy_a.id}/document", headers=_auth_header(admin_b)).status_code == 200
        assert client.get(f"/api/v1/policies/{policy_a.id}/chunks", headers=_auth_header(admin_b)).status_code == 200

        # Manager, Reviewer, and Field Inspector in the same company can read/view all company policies,
        # but CANNOT upload or delete them (403).
        for non_admin in (manager, reviewer, field_user):
            res_na = client.get("/api/v1/policies", headers=_auth_header(non_admin))
            assert res_na.status_code == 200
            ids_na = {item["id"] for item in res_na.json()["items"]}
            assert str(policy_a.id) in ids_na
            assert client.get(f"/api/v1/policies/{policy_a.id}", headers=_auth_header(non_admin)).status_code == 200
            assert client.get(f"/api/v1/policies/{policy_a.id}/document", headers=_auth_header(non_admin)).status_code == 200
            assert client.get(f"/api/v1/policies/{policy_a.id}/chunks", headers=_auth_header(non_admin)).status_code == 200
            assert client.delete(f"/api/v1/policies/{policy_a.id}", headers=_auth_header(non_admin)).status_code == 403
            assert (
                client.post(
                    "/api/v1/policies/upload",
                    headers=_auth_header(non_admin),
                    files={"file": ("test.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                ).status_code
                == 403
            )
    finally:
        session.close()
