import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Ensure backend root is on sys.path
backend_path = Path(__file__).resolve().parents[1]
if str(backend_path) not in sys.path:
    sys.path.insert(0, str(backend_path))

# Force SQLite for test execution
os.environ["DATABASE_URL"] = "sqlite:///./test_sitesense.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["DEBUG"] = "False"

from app.main import app
from app.db.base import Base
from app.db.session import engine


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    try:
        engine.dispose()
    except Exception:
        pass
    test_db_file = Path("./test_sitesense.db")
    if test_db_file.exists():
        try:
            test_db_file.unlink()
        except Exception:
            pass


class _DeterministicRedis:
    """Test-only Redis fake; production always uses the shared Redis server."""

    def __init__(self):
        self.counters = {}

    async def eval(self, _script, _numkeys, key, _window_seconds):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]


@pytest.fixture(scope="module")
def client():
    from app.api.v1.endpoints.auth import get_login_rate_limiter
    from app.services.login_rate_limiter import LoginRateLimiter

    test_limiter = LoginRateLimiter(
        "redis://test.invalid/0",
        max_ip_attempts=100000,
        max_account_attempts=100000,
        window_seconds=60,
        redis_client=_DeterministicRedis(),
    )
    app.dependency_overrides[get_login_rate_limiter] = lambda: test_limiter
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_login_rate_limiter, None)
