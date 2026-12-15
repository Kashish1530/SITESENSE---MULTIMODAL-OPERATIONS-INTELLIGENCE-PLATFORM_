import sys
from pathlib import Path

try:
    from celery import Celery
except ImportError:
    Celery = None

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent.parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings

settings = get_settings()


class _NoOpCeleryApp:
    """Fallback task decorator when celery is not installed in the active environment."""

    def task(self, *args, **kwargs):
        def decorator(fn):
            return fn
        return decorator


if Celery is not None:
    celery_app = Celery(
        "sitesense_worker",
        broker=settings.CELERY_BROKER_URL,
        backend=settings.CELERY_RESULT_BACKEND,
        include=["app.workers.image_tasks"],
    )

    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        task_soft_time_limit=int(settings.VIDEO_PROCESSING_TIMEOUT_SECONDS) + 60,
        task_time_limit=int(settings.VIDEO_PROCESSING_TIMEOUT_SECONDS) + 120,
    )
else:
    celery_app = _NoOpCeleryApp()
