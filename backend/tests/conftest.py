import importlib
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

# Ensure backend root is on sys.path.
backend_path = Path(__file__).resolve().parents[1]
if str(backend_path) not in sys.path:
    sys.path.insert(0, str(backend_path))

# Create isolated runtime storage before importing the app and its settings.
_test_runtime_dir = tempfile.TemporaryDirectory(prefix="sitesense-pytest-")
_test_runtime_path = Path(_test_runtime_dir.name)

# Force SQLite and local storage before application imports.
os.environ["DATABASE_URL"] = "sqlite:///./test_sitesense.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["DEBUG"] = "False"
os.environ["STORAGE_BACKEND"] = "local"
os.environ["MEDIA_STORAGE_PATH"] = str(_test_runtime_path / "media")

from app.main import app
from app.db.base import Base
from app.db.session import engine


@pytest.fixture(scope="session", autouse=True)
def setup_test_db():
    test_db_file = Path("./test_sitesense.db")
    db_path_was_available = not test_db_file.exists()
    if not db_path_was_available:
        _test_runtime_dir.cleanup()
        raise RuntimeError(
            "test_sitesense.db already exists; refusing to modify or delete it"
        )

    try:
        Base.metadata.create_all(bind=engine)
        yield
    finally:
        try:
            engine.dispose()
        except Exception:
            pass

        # Remove only the SQLite file this fixture was allowed to create.
        if db_path_was_available and test_db_file.exists():
            test_db_file.unlink()

        # TemporaryDirectory owns this unique directory and its contents.
        _test_runtime_dir.cleanup()


@pytest.fixture(autouse=True)
def isolate_celery_dispatch(monkeypatch):
    """Keep real job persistence while suppressing broker dispatch and workers."""
    celery_module = importlib.import_module("app.workers.celery_app")
    image_tasks = importlib.import_module("app.workers.image_tasks")

    fake_inspection = SimpleNamespace(
        ping=lambda: {"pytest-worker": {"ok": "pong"}}
    )
    fake_celery = SimpleNamespace(
        control=SimpleNamespace(
            inspect=lambda timeout=0.5: fake_inspection
        )
    )

    # media_service imports this reference inside _enqueue_image_job, so patch
    # the defining module before each test invokes that function.
    monkeypatch.setattr(celery_module, "celery_app", fake_celery)

    # Patch the task object used by the direct import inside _enqueue_image_job.
    # The fake active worker keeps the thread fallback unreachable.
    monkeypatch.setattr(
        image_tasks.process_image_batch_task,
        "delay",
        lambda *args, **kwargs: None,
        raising=False,
    )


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


class _DeterministicRedis:
    """Test-only Redis fake; production always uses the shared Redis server."""

    def __init__(self):
        self.counters = {}

    async def eval(self, _script, _numkeys, key, _window_seconds):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]


def pytest_runtest_setup(item):
    """Skip only the weights-presence check when neither supported file exists."""
    if item.name != "test_yolo_weights_and_classes_configured":
        return

    detection_service = importlib.import_module(
        "app.services.detection_service"
    ).DetectionService
    if not detection_service.get_model_paths():
        pytest.skip("Neither supported YOLO weights file is present")
