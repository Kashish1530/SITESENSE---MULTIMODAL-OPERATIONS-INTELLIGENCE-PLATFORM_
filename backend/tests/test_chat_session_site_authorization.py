"""SEC07-04 regression tests: chat session site-scope validation."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import ChatSession
from app.models.users_sites import Company, Site, User


@pytest.fixture(scope="module")
def chat_site_setup():
    session: Session = SessionLocal()
    default_pw = hash_password("SiteSense@2026")
    suffix = uuid.uuid4().hex[:6]

    company = Company(name=f"Chat Scope Co {suffix}", code=f"CSC{suffix.upper()}")
    session.add(company)
    session.flush()

    admin = User(
        name="Admin ChatScope",
        email=f"chatcov_admin_{suffix}@sitesense.io",
        role="admin",
        password_hash=default_pw,
        company_id=company.id,
    )
    field_member = User(
        name="Field ChatScope",
        email=f"chatcov_field_{suffix}@sitesense.io",
        role="field",
        password_hash=default_pw,
    )
    outsider = User(
        name="Outsider ChatScope",
        email=f"chatcov_out_{suffix}@sitesense.io",
        role="field",
        password_hash=default_pw,
    )

    session.add_all([admin, field_member, outsider])
    session.flush()

    site = Site(name=f"Chat Scope Warehouse {suffix}", type="warehouse", location="Depot 42", company_id=company.id)
    session.add(site)
    session.flush()

    field_member.site_id = site.id
    session.commit()

    tokens = {
        "admin": create_access_token(admin.id, admin.email, admin.role),
        "field": create_access_token(field_member.id, field_member.email, field_member.role),
        "outsider": create_access_token(outsider.id, outsider.email, outsider.role),
    }

    yield {
        "admin": admin,
        "field_member": field_member,
        "outsider": outsider,
        "site": site,
        "tokens": tokens,
    }

    cleanup = SessionLocal()
    try:
        cleanup.query(ChatSession).filter(
            ChatSession.user_id.in_([admin.id, field_member.id, outsider.id])
        ).delete(synchronize_session=False)
        cleanup.query(User).filter(
            User.id.in_([admin.id, field_member.id, outsider.id])
        ).update({User.site_id: None}, synchronize_session=False)
        cleanup.query(Site).filter(Site.id == site.id).delete(synchronize_session=False)
        cleanup.query(User).filter(User.id.in_([admin.id, field_member.id, outsider.id])).delete(
            synchronize_session=False
        )
        cleanup.query(Company).filter(Company.id == company.id).delete(synchronize_session=False)
        cleanup.commit()
    finally:
        cleanup.close()
        session.close()


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_field_user_cannot_create_session_for_inaccessible_site(
    client: TestClient, chat_site_setup
):
    response = client.post(
        "/api/v1/chat/sessions",
        headers=_headers(chat_site_setup["tokens"]["outsider"]),
        json={"title": "Should Not Exist", "site_id": str(chat_site_setup["site"].id)},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_field_user_cannot_create_session_for_missing_site(client: TestClient, chat_site_setup):
    response = client.post(
        "/api/v1/chat/sessions",
        headers=_headers(chat_site_setup["tokens"]["outsider"]),
        json={"title": "Missing Site", "site_id": str(uuid.uuid4())},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_field_user_can_create_session_for_authorized_site(
    client: TestClient, chat_site_setup
):
    response = client.post(
        "/api/v1/chat/sessions",
        headers=_headers(chat_site_setup["tokens"]["field"]),
        json={"title": "Authorized Site", "site_id": str(chat_site_setup["site"].id)},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["site_id"] == str(chat_site_setup["site"].id)
    assert body["user_id"] == str(chat_site_setup["field_member"].id)


def test_field_user_can_create_session_without_site(client: TestClient, chat_site_setup):
    response = client.post(
        "/api/v1/chat/sessions",
        headers=_headers(chat_site_setup["tokens"]["field"]),
        json={"title": "Global Session"},
    )

    assert response.status_code == 201
    assert response.json()["site_id"] is None


def test_admin_can_create_session_for_valid_site(client: TestClient, chat_site_setup):
    response = client.post(
        "/api/v1/chat/sessions",
        headers=_headers(chat_site_setup["tokens"]["admin"]),
        json={"title": "Admin Site", "site_id": str(chat_site_setup["site"].id)},
    )

    assert response.status_code == 201
    assert response.json()["site_id"] == str(chat_site_setup["site"].id)
