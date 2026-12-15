import uuid
import pytest
import jwt
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    settings,
    verify_password,
)
from app.db.session import SessionLocal
from app.models.users_sites import User


@pytest.fixture
def token_version_test_user():
    """Create an isolated user for token-version dependency tests."""
    email = f"token-version-{uuid.uuid4()}@sitesense.test"
    session: Session = SessionLocal()
    user = User(
        name="Token Version Test",
        email=email,
        role="field",
        password_hash=hash_password("TokenVersionTest123!"),
    )
    session.add(user)
    session.commit()
    user_id = user.id
    session.close()

    yield user_id, email

    cleanup = SessionLocal()
    cleanup.query(User).filter(User.id == user_id).delete()
    cleanup.commit()
    cleanup.close()


def _token_without_version(user_id, email):
    token = create_access_token(user_id, email, "field")
    payload = decode_token(token)
    payload.pop("token_version")
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def _me_response(client, token):
    return client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )


def test_legacy_access_token_accepted_for_version_zero(
    client: TestClient, token_version_test_user
):
    user_id, email = token_version_test_user
    response = _me_response(client, _token_without_version(user_id, email))

    assert response.status_code == 200
    assert response.json()["email"] == email


def test_legacy_access_token_accepted_without_version_claim(
    client: TestClient, token_version_test_user
):
    # Merged auth dropped per-user token_version entirely: access tokens are
    # stateless (validated by signature/expiry/active-user only in deps), so a
    # token without the legacy claim is accepted exactly like one with it.
    user_id, email = token_version_test_user

    response = _me_response(client, _token_without_version(user_id, email))

    assert response.status_code == 200


@pytest.mark.parametrize("any_version", [True, False, "0", 1, None])
def test_access_token_version_claim_is_ignored(
    client: TestClient, token_version_test_user, any_version
):
    # The merged dependency no longer compares token_version against the user
    # record (the column was dropped), so any/absent claim value is ignored.
    user_id, email = token_version_test_user
    token = create_access_token(
        user_id, email, "field", token_version=any_version
    )

    response = _me_response(client, token)

    assert response.status_code == 200
    assert response.json()["email"] == email


def _set_user_active(user_id, is_active):
    session: Session = SessionLocal()
    session.query(User).filter(User.id == user_id).update({"is_active": is_active})
    session.commit()
    session.close()


def test_inactive_user_cannot_login(client: TestClient, token_version_test_user):
    user_id, email = token_version_test_user
    _set_user_active(user_id, False)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "TokenVersionTest123!"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_inactive_user_access_token_is_rejected(
    client: TestClient, token_version_test_user
):
    user_id, email = token_version_test_user
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "TokenVersionTest123!"},
    )
    assert login.status_code == 200
    access_token = login.json()["access_token"]
    _set_user_active(user_id, False)

    response = _me_response(client, access_token)

    assert response.status_code == 401


def test_inactive_user_refresh_token_cannot_rotate(
    client: TestClient, token_version_test_user
):
    user_id, email = token_version_test_user
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "TokenVersionTest123!"},
    )
    assert login.status_code == 200
    refresh_token = login.json()["refresh_token"]
    _set_user_active(user_id, False)

    response = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.fixture(scope="module")
def setup_auth_users():
    """Ensure demo users exist in the test database with known passwords."""
    session: Session = SessionLocal()
    default_pwd_hash = hash_password("SiteSense@2026")

    users_data = [
        {"name": "Admin Tester", "email": "admin_test@sitesense.io", "role": "admin"},
        {"name": "Manager Tester", "email": "manager_test@sitesense.io", "role": "manager"},
        {"name": "Field Tester", "email": "field_test@sitesense.io", "role": "field"},
        {"name": "Reviewer Tester", "email": "reviewer_test@sitesense.io", "role": "reviewer"},
    ]

    created_users = []
    for data in users_data:
        existing = session.query(User).filter(User.email == data["email"]).first()
        if not existing:
            u = User(
                name=data["name"],
                email=data["email"],
                role=data["role"],
                password_hash=default_pwd_hash,
            )
            session.add(u)
            session.flush()
            created_users.append(u)
        else:
            existing.password_hash = default_pwd_hash
            created_users.append(existing)

    session.commit()
    session.close()
    return created_users


def test_password_hashing():
    """Verify bcrypt password hashing and verification."""
    password = "SuperSecretPassword123!"
    hashed = hash_password(password)
    assert hashed != password
    assert verify_password(password, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False
    assert verify_password(password, None) is False


def test_login_success(client: TestClient, setup_auth_users):
    """Verify POST /api/v1/auth/login issues valid access & refresh token pair."""
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "manager_test@sitesense.io", "password": "SiteSense@2026"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "token" in data
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "manager_test@sitesense.io"
    assert data["user"]["role"] == "manager"


def test_login_invalid_credentials(client: TestClient, setup_auth_users):
    """Verify POST /api/v1/auth/login fails on invalid credentials with standard error format."""
    # 1. Wrong password
    res_wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "manager_test@sitesense.io", "password": "IncorrectPassword"},
    )
    assert res_wrong_pw.status_code == 401
    err_data = res_wrong_pw.json()
    assert err_data["error"]["code"] == "UNAUTHORIZED"

    # 2. Non-existent email
    res_no_user = client.post(
        "/api/v1/auth/login",
        json={"email": "non_existent@sitesense.io", "password": "SiteSense@2026"},
    )
    assert res_no_user.status_code == 401
    assert res_no_user.json()["error"]["code"] == "UNAUTHORIZED"


def test_get_me_endpoint(client: TestClient, setup_auth_users):
    """Verify GET /api/v1/auth/me returns caller profile with valid token, or 401 without."""
    # 1. Without token -> 401
    unauth_res = client.get("/api/v1/auth/me")
    assert unauth_res.status_code == 401

    # 2. Login to get token
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "field_test@sitesense.io", "password": "SiteSense@2026"},
    )
    token = login_res.json()["token"]

    # 3. With token -> 200
    auth_res = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert auth_res.status_code == 200
    me_data = auth_res.json()
    assert me_data["email"] == "field_test@sitesense.io"
    assert me_data["role"] == "field"


def test_refresh_token_rotation(client: TestClient, setup_auth_users):
    """Verify POST /api/v1/auth/refresh rotates the token and revokes the prior one."""
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer_test@sitesense.io", "password": "SiteSense@2026"},
    )
    old_refresh_token = login_res.json()["refresh_token"]

    # Refresh token
    refresh_res = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh_token}
    )
    assert refresh_res.status_code == 200
    new_data = refresh_res.json()
    assert "token" in new_data
    assert "refresh_token" in new_data
    new_refresh_token = new_data["refresh_token"]
    assert new_refresh_token != old_refresh_token

    # Reusing the old refresh token must be rejected (Token Rotation)
    reuse_res = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh_token}
    )
    assert reuse_res.status_code == 401
    assert reuse_res.json()["error"]["code"] == "UNAUTHORIZED"


def test_replayed_refresh_token_revokes_remaining_user_sessions(
    client: TestClient, token_version_test_user
):
    user_id, email = token_version_test_user
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "TokenVersionTest123!"},
    )
    assert login_res.status_code == 200
    original_refresh_token = login_res.json()["refresh_token"]

    rotation_res = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": original_refresh_token},
    )
    assert rotation_res.status_code == 200
    replacement_refresh_token = rotation_res.json()["refresh_token"]
    assert replacement_refresh_token != original_refresh_token

    replay_res = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": original_refresh_token},
    )
    assert replay_res.status_code == 401
    assert replay_res.json()["error"]["code"] == "UNAUTHORIZED"

    replacement_res = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": replacement_refresh_token},
    )
    assert replacement_res.status_code == 401

    session: Session = SessionLocal()
    remaining_active = (
        session.query(User)
        .filter(User.id == user_id)
        .one()
        .refresh_tokens
    )
    assert all(token.revoked for token in remaining_active)
    session.close()


def test_password_change_revokes_refresh_tokens(client: TestClient):
    """Password changes revoke refresh tokens (merged behavior).

    Access tokens are stateless short-lived JWTs: the merged auth service
    revokes all refresh tokens on password change but does not blacklist the
    still-unexpired access token, which remains valid until its own expiry.
    """
    email = f"sec03-{uuid.uuid4()}@sitesense.test"
    old_password = "OldSecurePassword123!"
    new_password = "NewSecurePassword456!"
    session: Session = SessionLocal()
    user = User(
        name="SEC-03 Regression",
        email=email,
        role="field",
        password_hash=hash_password(old_password),
    )
    session.add(user)
    session.commit()
    session.close()

    old_login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": old_password}
    )
    assert old_login.status_code == 200
    old_access_token = old_login.json()["access_token"]
    old_refresh_token = old_login.json()["refresh_token"]

    changed = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": old_password, "new_password": new_password},
        headers={"Authorization": f"Bearer {old_access_token}"},
    )
    assert changed.status_code == 200

    # Merged behavior: refresh tokens are revoked, so the old refresh token
    # can no longer mint a new access token.
    stale_refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh_token}
    )
    assert stale_refresh.status_code == 401

    # The stateless access token itself stays valid until natural expiry
    # (no token_version/blacklist in the merged auth model).
    stale_access = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {old_access_token}"},
    )
    assert stale_access.status_code == 200

    new_login = client.post(
        "/api/v1/auth/login", json={"email": email, "password": new_password}
    )
    assert new_login.status_code == 200
    current_access_token = new_login.json()["access_token"]
    current_access = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {current_access_token}"},
    )
    assert current_access.status_code == 200

    cleanup = SessionLocal()
    cleanup.query(User).filter(User.email == email).delete()
    cleanup.commit()
    cleanup.close()


def test_logout_revokes_token(client: TestClient, setup_auth_users):
    """Verify POST /api/v1/auth/logout revokes refresh token."""
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "admin_test@sitesense.io", "password": "SiteSense@2026"},
    )
    refresh_token = login_res.json()["refresh_token"]

    logout_res = client.post(
        "/api/v1/auth/logout", json={"refresh_token": refresh_token}
    )
    assert logout_res.status_code == 200

    # Refreshing with logged out token fails
    retry_res = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert retry_res.status_code == 401


def test_role_based_access_control_enforcement(client: TestClient, setup_auth_users):
    """Acid Test for Acceptance Criteria:
    'A field user is refused a manager-only endpoint at the API even when calling it directly.'
    """
    # 1. Field user token
    field_login = client.post(
        "/api/v1/auth/login",
        json={"email": "field_test@sitesense.io", "password": "SiteSense@2026"},
    )
    field_token = field_login.json()["token"]

    # Field user tries to call manager-only endpoint -> 403 Forbidden
    field_attempt = client.get(
        "/api/v1/auth/rbac-test/manager-only",
        headers={"Authorization": f"Bearer {field_token}"},
    )
    assert field_attempt.status_code == 403
    assert field_attempt.json()["error"]["code"] == "FORBIDDEN"

    # Field user tries to call admin-only endpoint -> 403 Forbidden
    field_admin_attempt = client.get(
        "/api/v1/auth/rbac-test/admin-only",
        headers={"Authorization": f"Bearer {field_token}"},
    )
    assert field_admin_attempt.status_code == 403

    # 2. Manager user token
    manager_login = client.post(
        "/api/v1/auth/login",
        json={"email": "manager_test@sitesense.io", "password": "SiteSense@2026"},
    )
    manager_token = manager_login.json()["token"]

    # Manager calls manager-only endpoint -> 200 OK
    mgr_res = client.get(
        "/api/v1/auth/rbac-test/manager-only",
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    assert mgr_res.status_code == 200
    assert mgr_res.json()["status"] == "granted"

    # Manager tries to call admin-only endpoint -> 403 Forbidden
    mgr_admin_attempt = client.get(
        "/api/v1/auth/rbac-test/admin-only",
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    assert mgr_admin_attempt.status_code == 403

    # 3. Admin user token
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin_test@sitesense.io", "password": "SiteSense@2026"},
    )
    admin_token = admin_login.json()["token"]

    # Admin calls manager-only -> 200 OK
    adm_mgr_res = client.get(
        "/api/v1/auth/rbac-test/manager-only",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert adm_mgr_res.status_code == 200

    # Admin calls admin-only -> 200 OK
    adm_res = client.get(
        "/api/v1/auth/rbac-test/admin-only",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert adm_res.status_code == 200


def test_first_login_setup_resets_password_and_profile(client: TestClient, setup_auth_users):
    from app.core.security import hash_password
    from app.db.session import SessionLocal
    from app.models.users_sites import User

    db = SessionLocal()
    try:
        db.query(User).filter(User.email == "fresh_onboard@sitesense.io").delete(synchronize_session=False)
        db.add(
            User(
                name="Fresh User",
                email="fresh_onboard@sitesense.io",
                role="field",
                password_hash=hash_password("SiteSense@2026"),
                is_active=True,
            )
        )
        db.commit()
    finally:
        db.close()

    # First login on a brand-new account (last_login_at is None) -> requires_onboarding=True
    first_login = client.post(
        "/api/v1/auth/login",
        json={"email": "fresh_onboard@sitesense.io", "password": "SiteSense@2026"},
    )
    assert first_login.status_code == 200, first_login.text
    first_body = first_login.json()
    assert first_body["requires_onboarding"] is True
    assert first_body["user"]["requires_onboarding"] is True

    # Complete first-login setup: reset password + fill gender/location columns
    setup_res = client.post(
        "/api/v1/auth/first-login-setup",
        headers={"Authorization": f"Bearer {first_body['token']}"},
        json={
            "new_password": "NewFieldPass@2026",
            "first_name": "Rohan",
            "last_name": "Sharma",
            "gender": "Male",
            "country": "India",
            "state": "Maharashtra",
            "city": "Pune",
            "pincode": "411001",
            "address": "MG Road",
        },
    )
    assert setup_res.status_code == 200, setup_res.text
    setup_body = setup_res.json()
    assert setup_body["requires_onboarding"] is False
    assert setup_body["user"]["gender"] == "Male"
    assert setup_body["user"]["country"] == "India"
    assert setup_body["user"]["state"] == "Maharashtra"
    assert setup_body["user"]["city"] == "MG Road, Pune"
    assert setup_body["user"]["pincode"] == "411001"

    # Old password no longer works
    old_pw_res = client.post(
        "/api/v1/auth/login",
        json={"email": "fresh_onboard@sitesense.io", "password": "SiteSense@2026"},
    )
    assert old_pw_res.status_code == 401

    # Subsequent login with new password works and requires_onboarding is False
    second_login = client.post(
        "/api/v1/auth/login",
        json={"email": "fresh_onboard@sitesense.io", "password": "NewFieldPass@2026"},
    )
    assert second_login.status_code == 200, second_login.text
    assert second_login.json()["requires_onboarding"] is False
