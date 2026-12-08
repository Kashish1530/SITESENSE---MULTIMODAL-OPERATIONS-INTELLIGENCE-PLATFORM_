import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.db.session import SessionLocal
from app.models.users_sites import RefreshToken, User
from app.services.auth_service import AuthService

DEFAULT_PASSWORD = "SiteSense@2026"
VALID_PASSWORD = "ValidPassword123!"


@pytest.fixture
def auth_accounts():
    """Seed accounts with NULL, empty, malformed, and valid password hashes."""
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]

    def build(key, password_hash):
        return User(
            name=f"Auth Removal {key}",
            email=f"auth-removal-{key}-{suffix}@sitesense.test",
            role="field",
            password_hash=password_hash,
        )

    users = {
        "null-hash": build("null-hash", None),
        "empty-hash": build("empty-hash", ""),
        "malformed-hash": build("malformed-hash", "not-a-bcrypt-hash"),
        "valid-hash": build("valid-hash", hash_password(VALID_PASSWORD)),
    }
    session.add_all(users.values())
    session.commit()

    env = SimpleNamespace(
        ids={key: user.id for key, user in users.items()},
        emails={key: user.email for key, user in users.items()},
    )
    session.close()

    yield env

    cleanup = SessionLocal()
    user_ids = list(env.ids.values())
    cleanup.query(RefreshToken).filter(RefreshToken.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    cleanup.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    cleanup.commit()
    cleanup.close()


def _login(client: TestClient, email: str, password: str):
    return client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )


def _stored_hash(user_id):
    session: Session = SessionLocal()
    user = session.query(User).filter(User.id == user_id).first()
    stored = user.password_hash
    session.close()
    return stored


def test_user_with_null_password_hash_cannot_authenticate(
    client: TestClient, auth_accounts
):
    email = auth_accounts.emails["null-hash"]

    for password in (DEFAULT_PASSWORD, "anything"):
        response = _login(client, email, password)

        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UNAUTHORIZED"

    # Empty passwords are rejected at input validation before authentication.
    empty_response = _login(client, email, "")
    assert empty_response.status_code == 400
    assert empty_response.json()["error"]["code"] == "BAD_REQUEST"


def test_user_with_empty_password_hash_cannot_authenticate(
    client: TestClient, auth_accounts
):
    email = auth_accounts.emails["empty-hash"]

    response = _login(client, email, DEFAULT_PASSWORD)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_user_with_malformed_hash_gets_auth_failure_not_server_error(
    client: TestClient, auth_accounts
):
    email = auth_accounts.emails["malformed-hash"]

    response = _login(client, email, DEFAULT_PASSWORD)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_login_does_not_assign_or_commit_default_password(
    client: TestClient, auth_accounts
):
    for key in ("null-hash", "empty-hash"):
        email = auth_accounts.emails[key]
        before = _stored_hash(auth_accounts.ids[key])

        response = _login(client, email, DEFAULT_PASSWORD)

        assert response.status_code == 401
        assert _stored_hash(auth_accounts.ids[key]) == before


def test_default_password_seeder_was_removed():
    assert not hasattr(AuthService, "seed_default_passwords_if_needed")


def test_user_with_valid_password_hash_can_still_authenticate(
    client: TestClient, auth_accounts
):
    email = auth_accounts.emails["valid-hash"]

    response = _login(client, email, VALID_PASSWORD)

    assert response.status_code == 200
    data = response.json()
    assert data["token"]
    assert data["access_token"]
    assert data["refresh_token"]
    assert data["user"]["email"] == email


def test_incorrect_password_still_fails_for_valid_hash(
    client: TestClient, auth_accounts
):
    email = auth_accounts.emails["valid-hash"]

    response = _login(client, email, "WrongPassword123!")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("missing_hash", [None, ""])
def test_verify_password_rejects_missing_hashes(missing_hash):
    assert verify_password(DEFAULT_PASSWORD, missing_hash) is False


def test_verify_password_rejects_malformed_hash():
    assert verify_password(DEFAULT_PASSWORD, "not-a-bcrypt-hash") is False
