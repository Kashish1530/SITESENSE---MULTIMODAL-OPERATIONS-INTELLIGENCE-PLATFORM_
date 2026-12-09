import uuid

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.orm import Session

from app.api.v1.endpoints.auth import get_login_rate_limiter
from app.config.settings import Settings
from app.core.exceptions import ServiceUnavailableError, TooManyRequestsError
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.users_sites import User
from app.services.auth_service import AuthService
from app.services.login_rate_limiter import LoginRateLimiter


class FakeRedis:
    """Deterministic Redis-compatible test backend; never used by production."""

    def __init__(self, clock=None, fail=False):
        self.clock = clock if clock is not None else [0]
        self.fail = fail
        self.entries = {}

    async def eval(self, _script, _numkeys, key, window_seconds):
        if self.fail:
            raise RedisConnectionError("test connection failure")
        now = self.clock[0]
        count, expires_at = self.entries.get(key, (0, now))
        if expires_at <= now:
            count = 0
        count += 1
        if count == 1:
            expires_at = now + int(window_seconds)
        self.entries[key] = (count, expires_at)
        return count


@pytest.fixture
def limiter_factory():
    def make(redis, *, ip_limit=60, account_limit=10, window=60):
        return LoginRateLimiter(
            "redis://test.invalid/0",
            max_ip_attempts=ip_limit,
            max_account_attempts=account_limit,
            window_seconds=window,
            redis_client=redis,
        )

    return make


@pytest.fixture
def configured_test_limiter(client: TestClient, limiter_factory):
    redis = FakeRedis()
    limiter = limiter_factory(redis)
    previous = app.dependency_overrides.get(get_login_rate_limiter)
    app.dependency_overrides[get_login_rate_limiter] = lambda: limiter
    yield limiter, redis
    if previous is None:
        app.dependency_overrides.pop(get_login_rate_limiter, None)
    else:
        app.dependency_overrides[get_login_rate_limiter] = previous


@pytest.fixture
def rate_limit_test_user():
    email = f"rate-limit-{uuid.uuid4()}@sitesense.test"
    session: Session = SessionLocal()
    user = User(
        name="Rate Limit Test",
        email=email,
        role="field",
        password_hash=hash_password("RateLimitTest123!"),
    )
    session.add(user)
    session.commit()
    session.close()

    yield email

    cleanup = SessionLocal()
    cleanup.query(User).filter(User.email == email).delete()
    cleanup.commit()
    cleanup.close()


@pytest.mark.asyncio
async def test_rate_limiter_enforces_threshold(limiter_factory):
    limiter = limiter_factory(FakeRedis(), ip_limit=2, account_limit=2)
    await limiter.enforce_attempt("192.0.2.1", "person@example.test")
    await limiter.enforce_attempt("192.0.2.1", "person@example.test")

    with pytest.raises(TooManyRequestsError):
        await limiter.enforce_attempt("192.0.2.1", "person@example.test")


@pytest.mark.asyncio
async def test_rate_limiter_window_expiry_resets_counts(limiter_factory):
    clock = [100]
    limiter = limiter_factory(FakeRedis(clock), ip_limit=1, account_limit=1, window=60)
    await limiter.enforce_attempt("192.0.2.2", "person@example.test")
    with pytest.raises(TooManyRequestsError):
        await limiter.enforce_attempt("192.0.2.2", "person@example.test")

    clock[0] += 61
    await limiter.enforce_attempt("192.0.2.2", "person@example.test")


@pytest.mark.asyncio
async def test_rate_limiter_keeps_ip_and_account_buckets_independent(limiter_factory):
    ip_limiter = limiter_factory(FakeRedis(), ip_limit=1, account_limit=10)
    await ip_limiter.enforce_attempt("192.0.2.3", "first@example.test")
    with pytest.raises(TooManyRequestsError):
        await ip_limiter.enforce_attempt("192.0.2.3", "second@example.test")
    await ip_limiter.enforce_attempt("192.0.2.4", "second@example.test")

    account_limiter = limiter_factory(FakeRedis(), ip_limit=10, account_limit=1)
    normalized = AuthService.normalize_login_identifier(" Person@Example.Test ")
    await account_limiter.enforce_attempt("192.0.2.5", normalized)
    with pytest.raises(TooManyRequestsError):
        await account_limiter.enforce_attempt(
            "192.0.2.6",
            AuthService.normalize_login_identifier("person@example.test"),
        )


@pytest.mark.asyncio
async def test_redis_failure_fails_closed(limiter_factory):
    limiter = limiter_factory(FakeRedis(fail=True))

    with pytest.raises(ServiceUnavailableError):
        await limiter.enforce_attempt("192.0.2.7", "person@example.test")


@pytest.mark.asyncio
async def test_missing_redis_url_fails_closed(limiter_factory):
    limiter = limiter_factory(FakeRedis())
    limiter.redis_url = None

    with pytest.raises(ServiceUnavailableError):
        await limiter.enforce_attempt("192.0.2.8", "person@example.test")


def test_login_counts_successful_and_failed_attempts(
    client: TestClient, configured_test_limiter, rate_limit_test_user
):
    limiter, _ = configured_test_limiter
    limiter.max_ip_attempts = 100
    limiter.max_account_attempts = 2

    failed = client.post(
        "/api/v1/auth/login",
        json={"email": rate_limit_test_user, "password": "wrong-password"},
    )
    successful = client.post(
        "/api/v1/auth/login",
        json={"email": rate_limit_test_user.upper(), "password": "RateLimitTest123!"},
    )
    limited = client.post(
        "/api/v1/auth/login",
        json={"email": rate_limit_test_user, "password": "RateLimitTest123!"},
    )

    assert failed.status_code == 401
    assert successful.status_code == 200
    assert limited.status_code == 429


def test_rate_limited_response_does_not_reveal_account_existence(
    client: TestClient, configured_test_limiter, rate_limit_test_user
):
    limiter, _ = configured_test_limiter
    limiter.max_ip_attempts = 1
    limiter.max_account_attempts = 100

    unknown_first = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@sitesense.test", "password": "wrong"},
    )
    known_limited = client.post(
        "/api/v1/auth/login",
        json={"email": rate_limit_test_user, "password": "RateLimitTest123!"},
    )
    unknown_limited = client.post(
        "/api/v1/auth/login",
        json={"email": "another-missing@sitesense.test", "password": "wrong"},
    )

    assert unknown_first.status_code == 401
    assert known_limited.status_code == unknown_limited.status_code == 429
    assert known_limited.json() == unknown_limited.json()
    assert rate_limit_test_user not in known_limited.text


def test_login_ignores_untrusted_forwarded_headers(
    client: TestClient, configured_test_limiter, rate_limit_test_user
):
    _, redis = configured_test_limiter
    response = client.post(
        "/api/v1/auth/login",
        json={"email": rate_limit_test_user, "password": "wrong-password"},
        headers={"X-Forwarded-For": "198.51.100.123"},
    )

    assert response.status_code == 401
    assert "sitesense:login-rate:v1:ip:testclient" in redis.entries
    assert "198.51.100.123" not in redis.entries
    assert all(rate_limit_test_user not in key for key in redis.entries)


def test_redis_unavailable_returns_generic_503(
    client: TestClient, limiter_factory, rate_limit_test_user
):
    failing_limiter = limiter_factory(FakeRedis(fail=True))
    previous = app.dependency_overrides.get(get_login_rate_limiter)
    app.dependency_overrides[get_login_rate_limiter] = lambda: failing_limiter
    try:
        response = client.post(
            "/api/v1/auth/login",
            json={"email": rate_limit_test_user, "password": "RateLimitTest123!"},
        )
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_login_rate_limiter, None)
        else:
            app.dependency_overrides[get_login_rate_limiter] = previous

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert rate_limit_test_user not in response.text


def test_nonlocal_settings_require_explicit_redis_url(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    with pytest.raises(ValueError, match="REDIS_URL must be explicitly configured"):
        Settings(_env_file=None, ENVIRONMENT="production")

    settings = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        SECRET_KEY="test-production-secret-key-at-least-32-bytes",
        STORAGE_BACKEND="local",
        REDIS_URL="rediss://shared-redis.example.test:6380/0",
    )
    assert settings.REDIS_URL.startswith("rediss://")
