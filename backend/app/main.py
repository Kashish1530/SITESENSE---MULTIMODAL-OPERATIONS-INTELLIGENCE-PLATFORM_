import os

# Disable noisy HuggingFace/tqdm progress bars in terminal output
os.environ.setdefault("TQDM_DISABLE", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse
from app.api.deps import get_download_user
from app.api.v1.router import api_router
from app.config.settings import get_settings
from app.core.handlers import register_exception_handlers
from app.core.logging import get_logger, setup_logging
from app.core.middleware import RequestLoggingMiddleware
from app.core.openapi import configure_openapi
from app.core.tracing import log_flow_step
from app.db.session import SessionLocal, check_database_connection, engine
from app.models.users_sites import User
from app.services.login_rate_limiter import LoginRateLimiter
from sqlalchemy import Table, inspect as sa_inspect, text

settings = get_settings()
logger = get_logger("app.main")


def _run_document_retention_cleanup() -> None:
    """Purge expired (>30 days) rows from document_chunks and orphaned document records."""
    db = SessionLocal()
    try:
        from app.services.document_ingestion_service import DocumentIngestionService

        DocumentIngestionService.cleanup_expired_document_chunks(db)
    except Exception as exc:
        logger.warning(f"Document retention cleanup skipped: {exc}")
    finally:
        db.close()


def _run_idle_chat_summaries() -> None:
    try:
        from app.services.chat_summary_service import ChatSummaryService

        count = ChatSummaryService.process_idle_sessions()
        if count:
            logger.info("Generated %s idle chat session summary/summaries", count)
    except Exception as exc:
        logger.warning("Idle chat summary pass skipped: %s", exc)


def _ensure_media_columns() -> None:
    """Idempotently ensure `media.metadata` and `media.site_id` (plus backfill/index) exist in older DBs."""
    try:
        inspector = sa_inspect(engine)
        if not inspector.has_table("media"):
            return
        cols = {c["name"] for c in inspector.get_columns("media")}
        is_pg = "postgres" in engine.dialect.name.lower()

        with engine.begin() as conn:
            if "metadata" not in cols:
                conn.execute(text(
                    "ALTER TABLE media ADD COLUMN IF NOT EXISTS metadata JSONB DEFAULT '{}'::jsonb"
                    if is_pg
                    else "ALTER TABLE media ADD COLUMN metadata JSON"
                ))
                logger.info("Added missing `media.metadata` column.")

            if "site_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE media ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE"
                    if is_pg
                    else "ALTER TABLE media ADD COLUMN site_id CHAR(36)"
                ))
                if is_pg:
                    conn.execute(text(
                        """
                        UPDATE media m
                        SET site_id = i.site_id
                        FROM inspections i
                        WHERE m.inspection_id = i.inspection_id
                          AND m.site_id IS NULL
                        """
                    ))
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS ix_media_site_created ON media (site_id, created_at)"
                    ))
                else:
                    conn.execute(text(
                        """
                        UPDATE media
                        SET site_id = (
                            SELECT i.site_id FROM inspections i WHERE i.inspection_id = media.inspection_id
                        )
                        WHERE site_id IS NULL
                        """
                    ))
                logger.info("Added and backfilled missing `media.site_id` column.")

        from app.services.migration_service import MultiSiteMigrationService

        migration_res = MultiSiteMigrationService.ensure_multi_site_schema_and_backfill(engine)
        if migration_res["added_columns"] or any(v > 0 for v in migration_res["backfilled"].values()):
            logger.info(f"Multi-site schema & backfill applied: {migration_res}")
    except Exception as exc:
        logger.warning(f"Media schema check skipped: {exc}")


def _ensure_classification_table() -> None:
    """Idempotently ensure the `obstacle_classifications` table exists in PostgreSQL/Neon."""
    try:
        from app.models.computer_vision import ObstacleClassification

        table = ObstacleClassification.__table__
        if isinstance(table, Table):
            table.create(bind=engine, checkfirst=True)
    except Exception as exc:
        logger.warning(f"Classification table check skipped: {exc}")


def _ensure_report_detection_columns() -> None:
    """Idempotently ensure per-detection report columns exist on `reports` (Feature 4.12)."""
    try:
        from sqlalchemy import inspect, text

        inspector = inspect(engine)
        if not inspector.has_table("reports"):
            return
        cols = {c["name"] for c in inspector.get_columns("reports")}
        is_pg = engine.dialect.name == "postgresql"
        with engine.begin() as conn:
            if "detection_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS detection_id UUID REFERENCES detections(detection_id) ON DELETE CASCADE"
                    if is_pg
                    else "ALTER TABLE reports ADD COLUMN detection_id CHAR(36)"
                ))
                if is_pg:
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS ix_reports_detection_id ON reports (detection_id)"
                    ))
            if "policy_reference" not in cols:
                conn.execute(text(
                    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS policy_reference TEXT"
                    if is_pg
                    else "ALTER TABLE reports ADD COLUMN policy_reference TEXT"
                ))
            if "evidence" not in cols:
                conn.execute(text(
                    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS evidence JSONB"
                    if is_pg
                    else "ALTER TABLE reports ADD COLUMN evidence JSON"
                ))
            if "agent_run_trace" not in cols:
                conn.execute(text(
                    "ALTER TABLE reports ADD COLUMN IF NOT EXISTS agent_run_trace JSONB"
                    if is_pg
                    else "ALTER TABLE reports ADD COLUMN agent_run_trace JSON"
                ))
    except Exception as exc:
        logger.warning(f"Reports detection columns check skipped: {exc}")


def _ensure_policy_admin_name_column() -> None:
    """Idempotently ensure `policies.admin_name` exists and replace legacy `uploaded_by`."""
    try:
        from sqlalchemy import inspect, text

        inspector = inspect(engine)
        if not inspector.has_table("policies"):
            return
        cols = {c["name"] for c in inspector.get_columns("policies")}
        is_pg = engine.dialect.name == "postgresql"
        with engine.begin() as conn:
            if "admin_name" not in cols:
                conn.execute(text(
                    "ALTER TABLE policies ADD COLUMN IF NOT EXISTS admin_name VARCHAR(255)"
                    if is_pg
                    else "ALTER TABLE policies ADD COLUMN admin_name VARCHAR(255)"
                ))
                if is_pg:
                    conn.execute(text(
                        "CREATE INDEX IF NOT EXISTS ix_policies_admin_name ON policies (admin_name)"
                    ))
                logger.info("Added `policies.admin_name` column.")
            if "uploaded_by" in cols:
                if is_pg:
                    conn.execute(text("""
                        UPDATE policies p
                        SET admin_name = NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '')
                        FROM users u
                        WHERE p.uploaded_by = u.user_id AND p.admin_name IS NULL
                    """))
                    conn.execute(text("ALTER TABLE policies DROP COLUMN IF EXISTS uploaded_by"))
                else:
                    conn.execute(text("ALTER TABLE policies DROP COLUMN uploaded_by"))
                logger.info("Migrated `policies.uploaded_by` -> `policies.admin_name`.")
    except Exception as exc:
        logger.warning(f"Policy admin_name schema check skipped: {exc}")


def _ensure_platform_sync_schema() -> None:
    """Idempotently ensure Super Admin platform tables, columns, and initial records exist."""
    try:
        from app.models.password_reset import PasswordResetToken
        from app.services.platform_service import PlatformService

        reset_table = PasswordResetToken.__table__
        if isinstance(reset_table, Table):
            reset_table.create(bind=engine, checkfirst=True)
        PlatformService.ensure_schema_and_seed(engine)
    except Exception as exc:
        logger.warning(f"Platform sync schema check skipped: {exc}")


def _ensure_inspections_assignment_schema() -> None:
    """Ensure inspections table has task assignment columns on existing databases."""
    try:
        inspector = sa_inspect(engine)
        if not inspector.has_table("inspections"):
            return
        cols = {c["name"] for c in inspector.get_columns("inspections")}
        is_pg = "postgres" in engine.dialect.name.lower()
        with engine.begin() as conn:
            if "assigned_to_user_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE inspections ADD COLUMN IF NOT EXISTS assigned_to_user_id UUID REFERENCES users(user_id) ON DELETE SET NULL"
                    if is_pg
                    else "ALTER TABLE inspections ADD COLUMN assigned_to_user_id CHAR(36)"
                ))
            if "assigned_by_user_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE inspections ADD COLUMN IF NOT EXISTS assigned_by_user_id UUID REFERENCES users(user_id) ON DELETE SET NULL"
                    if is_pg
                    else "ALTER TABLE inspections ADD COLUMN assigned_by_user_id CHAR(36)"
                ))
            if "due_date" not in cols:
                conn.execute(text(
                    "ALTER TABLE inspections ADD COLUMN IF NOT EXISTS due_date TIMESTAMPTZ"
                    if is_pg
                    else "ALTER TABLE inspections ADD COLUMN due_date TIMESTAMP"
                ))
    except Exception as exc:
        logger.warning(f"Inspection assignment schema check skipped: {exc}")


def _ensure_cv_mirror_trigger() -> None:
    """Ensure legacy Postgres trigger sync_cv_mirror_cols() does not reference dropped detections.id or detections.bbox."""
    try:
        if "postgres" not in engine.dialect.name.lower():
            return
        with engine.begin() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_proc WHERE proname = 'sync_cv_mirror_cols'")
            ).first()
            if not exists:
                return
            conn.execute(
                text(
                    """
                    CREATE OR REPLACE FUNCTION public.sync_cv_mirror_cols()
                     RETURNS trigger
                     LANGUAGE plpgsql
                    AS $function$
                    BEGIN
                        IF TG_TABLE_NAME = 'detections' THEN
                            NEW.detection_id := COALESCE(NEW.detection_id, gen_random_uuid());
                            NEW.frame_no := COALESCE(NEW.frame_no, 0);
                            NEW.track_id := COALESCE(NEW.track_id, 0);
                            NEW.timestamp_seconds := COALESCE(
                                NEW.timestamp_seconds,
                                ROUND((COALESCE(NEW.frame_no, 0)::numeric / 30.0), 2)::double precision
                            );
                        ELSIF TG_TABLE_NAME = 'tracking_results' THEN
                            NEW.tracking_results_id := COALESCE(NEW.tracking_results_id, NEW.id);
                        ELSIF TG_TABLE_NAME = 'zone_configs' THEN
                            NEW.zone_configs_id := COALESCE(NEW.zone_configs_id, NEW.id);
                            NEW.geometry := COALESCE(NEW.geometry, NEW.coordinates::jsonb);
                        END IF;
                        RETURN NEW;
                    END;
                    $function$;
                    """
                )
            )
    except Exception as exc:
        logger.warning(f"CV mirror trigger check skipped: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager to initialize logging, database, and background services."""
    # 1. Initialize logging
    setup_logging(settings.LOG_LEVEL)
    log_flow_step(
        "SYSTEM",
        f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENVIRONMENT}]",
    )

    is_test_runtime = (
        settings.ENVIRONMENT.strip().lower() == "test"
        or bool(os.getenv("PYTEST_CURRENT_TEST"))
    )

    # 2. Verify database connection
    db_status = check_database_connection()
    if db_status["connected"]:
        log_flow_step(
            "SYSTEM",
            f"Database connected ({db_status['dialect']}, {db_status['latency_ms']}ms)",
        )
        # Idempotent legacy-schema checks/seeds can take tens of seconds against a
        # cold remote Postgres (Neon). Run them in the background so the API starts
        # accepting traffic immediately; skip during pytest runs where tests manage
        # an isolated SQLite schema directly.
        if not is_test_runtime:
            def _startup_schema_ensures() -> None:
                _ensure_media_columns()
                _ensure_classification_table()
                _ensure_policy_admin_name_column()
                _ensure_report_detection_columns()
                _ensure_platform_sync_schema()
                _ensure_inspections_assignment_schema()
                _ensure_cv_mirror_trigger()
                logger.info("Startup schema checks completed.")

            threading.Thread(
                target=_startup_schema_ensures, daemon=True, name="startup-schema-ensures"
            ).start()
    else:
        logger.error(f"Database connection failed on startup: {db_status.get('error')}")

    stop_event = threading.Event()

    if not is_test_runtime:
        def _stale_job_recovery_loop() -> None:
            if not db_status.get("connected"):
                return
            while not stop_event.is_set():
                db = SessionLocal()
                try:
                    from app.services.job_recovery_service import JobRecoveryService

                    recovered = JobRecoveryService.fail_stale_processing_jobs(
                        db,
                        stale_after_seconds=settings.JOB_STALE_AFTER_SECONDS,
                    )
                    if recovered:
                        logger.warning("Marked %s abandoned processing job(s) as failed.", recovered)
                except Exception as exc:
                    db.rollback()
                    logger.warning("Stale job recovery pass failed: %s", exc)
                finally:
                    db.close()
                if stop_event.wait(settings.JOB_RECOVERY_INTERVAL_SECONDS):
                    break

        threading.Thread(
            target=_stale_job_recovery_loop,
            daemon=True,
            name="stale-job-recovery",
        ).start()

        def _retention_loop() -> None:
            if db_status.get("connected"):
                _run_document_retention_cleanup()
            while not stop_event.wait(6 * 3600):
                _run_document_retention_cleanup()

        threading.Thread(target=_retention_loop, daemon=True, name="doc-retention-cleanup").start()

        def _chat_summary_loop() -> None:
            while not stop_event.is_set():
                _run_idle_chat_summaries()
                if stop_event.wait(60):
                    break

        threading.Thread(target=_chat_summary_loop, daemon=True, name="idle-chat-summaries").start()

        def _warmup_retrieval_models() -> None:
            try:
                from genai.caching.cache_manager import cache_manager
                from agentic.tools.search_policies import get_hybrid_search

                if cache_manager is not None:
                    cache_manager.embed_text("warmup")
                get_hybrid_search()
                logger.info("Retrieval embedding and cross-encoder models warmed up.")
            except Exception as exc:
                logger.warning(f"Retrieval model warmup skipped: {exc}")

        threading.Thread(target=_warmup_retrieval_models, daemon=True, name="retrieval-warmup").start()

    base_url = f"http://localhost:{settings.PORT}"
    log_flow_step(
        "SYSTEM",
        f"Backend ready | App API: {base_url}{settings.API_V1_PREFIX} | Docs: {base_url}/docs | Health: {base_url}{settings.API_V1_PREFIX}/health",
    )

    try:
        yield
    finally:
        # Shutdown
        stop_event.set()
        if hasattr(app.state, "login_rate_limiter"):
            await app.state.login_rate_limiter.aclose()
        logger.info("Shutting down SiteSense backend...")


def create_application() -> FastAPI:
    """Application factory creating the configured FastAPI instance."""
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="""
# SiteSense - Multimodal Operations Intelligence Platform

The backend serves as the **central integration and orchestration layer** connecting:
* **M1 - Computer Vision**: Detections, tracking, zone analysis, and annotated evidence.
* **M2 - Knowledge / Document Intelligence**: Hybrid retrieval, chunking, and document extraction.
* **M3 - GenAI**: Grounded Q&A, citations, multimodal visual QA, and report generation.
* **M4 - Agentic Layer**: ReAct loop, tool registry, query routing, and human-in-the-loop approvals.
* **M5 - Backend and APIs**: Auth & RBAC, job queue, streaming chat (SSE), and audit trails.
* **M6 - Frontend**: Web app endpoints, review queue, and management dashboards.
* **M7 - Evaluation & Observability**: Tracing, latency tracking, and golden test benchmarks.
* **M8 - Security, Deployment & Documentation**: Central config, PII handling, and container deployment.

---
### API Conventions
- **Errors**: Uniform shape `{ "error": { "code": str, "message": str, "detail": Any } }`
- **Timestamps**: ISO 8601 UTC
- **Bounding Boxes**: `[x1, y1, x2, y2]` absolute pixel coordinates
        """,
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
        openapi_tags=[
            {
                "name": "Authentication & RBAC",
                "description": "JWT authentication, token refresh rotation, and role-based access control.",
            },
            {
                "name": "Sites & Locations",
                "description": "Physical sites, warehouses, stores, and site membership management.",
            },
            {
                "name": "Media & File Upload",
                "description": "Upload, stream, annotate, and manage inspection media and evidence.",
            },
            {
                "name": "Job Status & Processing",
                "description": "Asynchronous background ingestion, inference, and reporting job execution tracking.",
            },
            {
                "name": "Inspections & Evidence",
                "description": "Site visits, media evidence, detections, document extractions, and findings.",
            },
            {
                "name": "Compliance Findings",
                "description": "Compliance evaluation outcomes, severity classification, and defect tracking.",
            },
            {
                "name": "Intelligence Chat",
                "description": "Conversational assistant with multimodal query handling and grounded policy citations.",
            },
            {
                "name": "Human Review Queue",
                "description": "Human-in-the-loop verification for low-confidence detections, extractions, and findings.",
            },
            {
                "name": "Inspection Reports",
                "description": "Official inspection compliance reports compilation, export, and download.",
            },
            {
                "name": "Admin & System Audit",
                "description": "User provisioning, site assignments, system audit logs, and platform metrics.",
            },
            {
                "name": "Compliance Rules",
                "description": "Machine-readable compliance rules evaluating detections against company policies.",
            },
            {
                "name": "Zone Engine & Geometries",
                "description": "Spatial polygon clear zones and counting line configurations.",
            },
            {
                "name": "Tickets & Approvals",
                "description": "Remediation tickets with human-in-the-loop approval workflows.",
            },
            {
                "name": "Health & Diagnostics",
                "description": "System health, database connectivity checks, and readiness probes.",
            },
            {
                "name": "Platform Modules",
                "description": "Integration and orchestration status across modules M1 through M8.",
            },
        ],
    )

    _is_local_dev = settings.ENVIRONMENT.strip().lower() in {"development", "dev", "local"}
    _using_default_local_redis = (
        "REDIS_URL" not in settings.model_fields_set
        or not settings.REDIS_URL
        or settings.REDIS_URL.startswith(("redis://localhost", "redis://127.0.0.1"))
    )
    app.state.login_rate_limiter = LoginRateLimiter(
        settings.REDIS_URL,
        max_ip_attempts=settings.LOGIN_RATE_LIMIT_IP_MAX_ATTEMPTS,
        max_account_attempts=settings.LOGIN_RATE_LIMIT_ACCOUNT_MAX_ATTEMPTS,
        window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        allow_dev_fallback=_is_local_dev and _using_default_local_redis,
    )

    # Configure CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Request correlation & logging middleware
    app.add_middleware(RequestLoggingMiddleware)

    # Register centralized exception handlers
    register_exception_handlers(app)

    # Mount API v1 router
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    # Enrich OpenAPI schema with request/response examples and uniform ErrorResponse docs
    configure_openapi(app)

    # Serve agent-generated PDF reports at /reports/{filename} with auth required
    @app.get("/reports/{filename}", include_in_schema=False)
    def serve_agent_report(filename: str, _user: User = Depends(get_download_user)):
        from fastapi.responses import FileResponse
        from app.api.v1.endpoints.reports import resolve_agent_report_path
        from app.core.exceptions import ForbiddenError, NotFoundError
        if (_user.role or "").strip().lower() not in {"admin", "manager", "supervisor", "reviewer", "super_admin"}:
            raise ForbiddenError(message="Your role is not permitted to access reports.")
        safe_name = Path(filename).name
        target = resolve_agent_report_path(filename)
        if target is not None:
            media_type = "application/pdf" if target.suffix.lower() == ".pdf" else "application/octet-stream"
            return FileResponse(path=str(target), filename=safe_name, media_type=media_type)
        raise NotFoundError(message=f"Report '{safe_name}' not found.")

    # Home API page — Default opening page
    @app.get("/", response_class=PlainTextResponse, include_in_schema=False)
    def home_page():
        return "welcome to sitesense"

    return app


app = create_application()
