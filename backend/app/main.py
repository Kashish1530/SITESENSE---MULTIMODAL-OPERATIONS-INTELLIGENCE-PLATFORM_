import os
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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager to initialize logging, database, and background services."""
    # 1. Initialize logging
    setup_logging(settings.LOG_LEVEL)
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENVIRONMENT}]")

    # 2. Verify database connection
    db_status = check_database_connection()
    if db_status["connected"]:
        logger.info(
            f"Database connected successfully: {db_status['dialect']} (latency: {db_status['latency_ms']}ms)"
        )
        _ensure_media_columns()
        _ensure_classification_table()
        _ensure_platform_sync_schema()
    else:
        logger.error(f"Database connection failed on startup: {db_status.get('error')}")

    stop_event = threading.Event()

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

    if settings.ENVIRONMENT.strip().lower() != "test" and not os.getenv("PYTEST_CURRENT_TEST"):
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

    logger.info(f"API v1 endpoints mounted under {settings.API_V1_PREFIX}")
    logger.info(f"Swagger Documentation available at /docs")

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

    app.state.login_rate_limiter = LoginRateLimiter(
        settings.REDIS_URL,
        max_ip_attempts=settings.LOGIN_RATE_LIMIT_IP_MAX_ATTEMPTS,
        max_account_attempts=settings.LOGIN_RATE_LIMIT_ACCOUNT_MAX_ATTEMPTS,
        window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
        allow_dev_fallback=(
            settings.ENVIRONMENT.strip().lower() in {"development", "dev", "local"}
            and (
                not settings.REDIS_URL
                or settings.REDIS_URL.startswith(("redis://localhost", "redis://127.0.0.1"))
            )
        ),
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
        from app.core.exceptions import NotFoundError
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
