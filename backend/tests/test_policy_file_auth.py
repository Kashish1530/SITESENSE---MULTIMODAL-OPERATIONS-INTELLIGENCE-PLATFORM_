from datetime import timedelta
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.knowledge_compliance import Policy
from app.models.users_sites import Company, Site, User

POLICY_BYTES = b"%PDF-1.4 test policy content"


def _write_policy_file(relative_path: str) -> Path:
    storage_root = Path(get_settings().MEDIA_STORAGE_PATH).resolve()
    target = storage_root / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(POLICY_BYTES)
    return target


@pytest.fixture
def policy_file_env():
    """Seed company-scoped, global, and malicious policy file records.

    Merged policies are company-scoped (no site_id): company A owns the site
    policy, company B owns the restricted policy, and a NULL-company policy
    is global.
    """
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    password = hash_password("PolicyFileTest123!")

    company_a = Company(name=f"Policy Corp A {suffix}", code=f"PA{suffix[:6].upper()}")
    company_b = Company(name=f"Policy Corp B {suffix}", code=f"PB{suffix[:6].upper()}")
    session.add_all([company_a, company_b])
    session.flush()

    site = Site(name=f"Policy Site {suffix}", type="warehouse", active=True, company_id=company_a.id)
    other_site = Site(name=f"Policy Other {suffix}", type="construction", active=True, company_id=company_b.id)
    session.add_all([site, other_site])
    session.flush()

    member = User(
        name="Policy Member",
        email=f"policy-member-{suffix}@sitesense.test",
        role="field",
        password_hash=password,
        company_id=company_a.id,
    )
    outsider = User(
        name="Policy Outsider",
        email=f"policy-outsider-{suffix}@sitesense.test",
        role="field",
        password_hash=password,
        company_id=company_b.id,
    )
    manager = User(
        name="Policy Manager",
        email=f"policy-manager-{suffix}@sitesense.test",
        role="manager",
        password_hash=password,
        company_id=company_b.id,
    )
    admin_a = User(
        name="Policy Admin A",
        email=f"policy-admin-a-{suffix}@sitesense.test",
        role="admin",
        password_hash=password,
        company_id=company_a.id,
    )
    admin_b = User(
        name="Policy Admin B",
        email=f"policy-admin-b-{suffix}@sitesense.test",
        role="admin",
        password_hash=password,
        company_id=company_b.id,
    )
    session.add_all([member, outsider, manager, admin_a, admin_b])
    session.flush()

    member.site_id = site.id

    site_relative = f"policies/{site.id}/site-policy.pdf"
    _write_policy_file(site_relative)

    global_relative = "policies/global/global-policy.pdf"
    _write_policy_file(global_relative)

    restricted_relative = f"policies/{other_site.id}/restricted.pdf"
    _write_policy_file(restricted_relative)

    # A real file that sits outside the configured media root.
    storage_root = Path(get_settings().MEDIA_STORAGE_PATH).resolve()
    outside_secret = storage_root.parent / f"outside-secret-{suffix}.pdf"
    outside_secret.write_bytes(b"top secret policy")

    policies = {
        "site": Policy(
            company_id=company_a.id,
            admin_name="Policy Admin A",
            title="Site Policy",
            version="1.0",
            source_file="site-policy.pdf",
            file_path=site_relative,
        ),
        "restricted": Policy(
            company_id=company_b.id,
            admin_name="Policy Admin B",
            title="Restricted Policy",
            version="1.0",
            source_file="restricted-policy.pdf",
            file_path=f"policies/{other_site.id}/restricted.pdf",
        ),
        "global": Policy(
            company_id=None,
            admin_name="Policy Admin A",
            title="Global Policy",
            version="1.0",
            source_file="global-policy.pdf",
            file_path=global_relative,
        ),
        "traversal": Policy(
            company_id=company_a.id,
            admin_name="Policy Admin A",
            title="Traversal Policy",
            version="1.0",
            source_file="traversal.pdf",
            file_path=f"../{outside_secret.name}",
        ),
        "absolute": Policy(
            company_id=company_a.id,
            admin_name="Policy Admin A",
            title="Absolute Path Policy",
            version="1.0",
            source_file="absolute.pdf",
            file_path=str(outside_secret),
        ),
        "missing": Policy(
            company_id=company_a.id,
            admin_name="Policy Admin A",
            title="Missing Policy",
            version="1.0",
            source_file="missing.pdf",
            file_path=f"policies/{site.id}/missing.pdf",
        ),
    }
    session.add_all(policies.values())
    session.commit()

    env = SimpleNamespace(
        company_a_id=company_a.id,
        company_b_id=company_b.id,
        site_id=site.id,
        other_site_id=other_site.id,
        member_id=member.id,
        member_email=member.email,
        outsider_id=outsider.id,
        outsider_email=outsider.email,
        manager_id=manager.id,
        manager_email=manager.email,
        admin_a_id=admin_a.id,
        admin_a_email=admin_a.email,
        admin_b_id=admin_b.id,
        admin_b_email=admin_b.email,
        policy_ids={name: policy.id for name, policy in policies.items()},
        outside_secret=outside_secret,
    )
    session.close()

    yield env

    cleanup = SessionLocal()
    cleanup.query(Policy).filter(
        Policy.id.in_(list(env.policy_ids.values()))
    ).delete(synchronize_session=False)
    cleanup.query(User).filter(
        User.id.in_([env.member_id, env.outsider_id, env.manager_id, env.admin_a_id, env.admin_b_id])
    ).update({User.site_id: None}, synchronize_session=False)
    cleanup.query(Site).filter(Site.id.in_([env.site_id, env.other_site_id])).delete(
        synchronize_session=False
    )
    cleanup.query(User).filter(
        User.id.in_([env.member_id, env.outsider_id, env.manager_id, env.admin_a_id, env.admin_b_id])
    ).delete(synchronize_session=False)
    cleanup.query(Company).filter(
        Company.id.in_([env.company_a_id, env.company_b_id])
    ).delete(synchronize_session=False)
    cleanup.commit()
    cleanup.close()
    env.outside_secret.unlink(missing_ok=True)


def _url(env, name="site"):
    return f"/api/v1/policies/{env.policy_ids[name]}/file"


def _token(user_id, email, role="field", expires_delta=None):
    return create_access_token(
        subject=user_id,
        email=email,
        role=role,
        expires_delta=expires_delta,
    )


def test_policy_file_requires_authentication(client: TestClient, policy_file_env):
    missing = client.get(_url(policy_file_env))
    invalid = client.get(
        _url(policy_file_env),
        headers={"Authorization": "Bearer not-a-valid-token"},
    )

    assert missing.status_code == 401
    assert invalid.status_code == 401


@pytest.mark.parametrize("user_state", ["inactive", "expired"])
def test_policy_file_rejects_inactive_and_stale_tokens(
    client: TestClient, user_state, policy_file_env
):
    if user_state == "expired":
        token = _token(
            policy_file_env.member_id,
            policy_file_env.member_email,
            expires_delta=timedelta(seconds=-10),
        )
    else:
        token = _token(policy_file_env.member_id, policy_file_env.member_email)
        session: Session = SessionLocal()
        session.query(User).filter(User.id == policy_file_env.member_id).update({"password_hash": None})
        session.commit()
        session.close()

    response = client.get(
        _url(policy_file_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_same_company_member_can_download_policy_file(client: TestClient, policy_file_env):
    # All roles inside the same company have read-only access to company policies.
    token = _token(policy_file_env.member_id, policy_file_env.member_email)

    response = client.get(
        _url(policy_file_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.content == POLICY_BYTES


def test_uploading_admin_can_download_policy_file(client: TestClient, policy_file_env):
    token = _token(policy_file_env.admin_a_id, policy_file_env.admin_a_email, role="admin")

    response = client.get(
        _url(policy_file_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.content == POLICY_BYTES


def test_query_string_token_unlocks_policy_pdf(client: TestClient, policy_file_env):
    token = _token(policy_file_env.admin_a_id, policy_file_env.admin_a_email, role="admin")

    response = client.get(_url(policy_file_env), params={"token": token})

    assert response.status_code == 200
    assert response.content == POLICY_BYTES


def test_policy_file_rejects_user_from_another_company(
    client: TestClient, policy_file_env
):
    token = _token(policy_file_env.outsider_id, policy_file_env.outsider_email)

    response = client.get(
        _url(policy_file_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_same_company_manager_can_download_policy_file(
    client: TestClient, policy_file_env
):
    # A manager inside the same company can read/download the company's uploaded policy PDF.
    token = _token(
        policy_file_env.manager_id,
        policy_file_env.manager_email,
        role="manager",
    )

    response = client.get(
        _url(policy_file_env, "restricted"),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.content == POLICY_BYTES

    owner_token = _token(policy_file_env.admin_b_id, policy_file_env.admin_b_email, role="admin")
    owner_response = client.get(
        _url(policy_file_env, "restricted"),
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_response.status_code == 200


def test_global_policy_denied_when_policy_company_is_null(
    client: TestClient, policy_file_env
):
    # Both sides must be non-NULL and equal; a NULL-company policy is denied
    # to non-super_admin callers.
    token = _token(policy_file_env.admin_a_id, policy_file_env.admin_a_email, role="admin")

    response = client.get(
        _url(policy_file_env, "global"),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


@pytest.mark.parametrize("policy_name", ["traversal", "absolute"])
def test_policy_file_blocks_paths_outside_storage_root(
    client: TestClient, policy_name, policy_file_env
):
    token = _token(policy_file_env.admin_a_id, policy_file_env.admin_a_email, role="admin")

    response = client.get(
        _url(policy_file_env, policy_name),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert b"top secret policy" not in response.content


def test_policy_file_returns_404_when_physical_file_is_missing(
    client: TestClient, policy_file_env
):
    token = _token(policy_file_env.admin_a_id, policy_file_env.admin_a_email, role="admin")

    response = client.get(
        _url(policy_file_env, "missing"),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
