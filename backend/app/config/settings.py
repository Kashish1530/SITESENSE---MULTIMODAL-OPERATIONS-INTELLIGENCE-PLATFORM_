from functools import lru_cache
from pathlib import Path
from typing import Any, List, Optional, Union
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL
import json


class Settings(BaseSettings):
    """Application Settings loaded from environment variables and .env file."""

    # Project metadata
    PROJECT_NAME: str = Field(
        default="SiteSense - Multimodal Operations Intelligence Platform",
        description="Name of the application",
    )
    VERSION: str = Field(default="1.0.0", description="API Version")
    DESCRIPTION: str = Field(
        default="Integration and orchestration backend layer for SiteSense multimodal system.",
        description="API Description for OpenAPI docs",
    )
    ENVIRONMENT: str = Field(default="development", description="Runtime environment")
    DEBUG: bool = Field(default=True, description="Debug mode flag")

    # Server settings
    HOST: str = Field(default="0.0.0.0", description="Server host")
    PORT: int = Field(default=8000, description="Server port")
    API_V1_PREFIX: str = Field(default="/api/v1", description="URL prefix for V1 API")

    # Security & Auth (Component 3)
    SECRET_KEY: str = Field(
        default="sitesense-development-secret-key-change-in-production-use",
        repr=False,
        description="Secret key for JWT signing and verification (MUST be overridden in production)",
    )
    ALGORITHM: str = Field(default="HS256", description="Token signing algorithm")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=60, ge=1, description="Access token expiration in minutes"
    )
    LOGIN_RATE_LIMIT_IP_MAX_ATTEMPTS: int = Field(default=60, ge=1)
    LOGIN_RATE_LIMIT_ACCOUNT_MAX_ATTEMPTS: int = Field(default=10, ge=1)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1)

    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(
        default=7, ge=1, description="Refresh token expiration in days"
    )
    DEFAULT_DEMO_PASSWORD: Optional[str] = Field(
        default="SiteSense@2026",
        repr=False,
        description="Optional bootstrap password used only in dev/test for seed accounts with null hashes",
    )

    # Database Configuration (Component 2 - Supports SQLite, PostgreSQL, and Neon Serverless)
    DATABASE_URL: str = Field(
        default="sqlite:///./sitesense.db",
        description="Database connection URL (Neon PostgreSQL in production or SQLite in dev)",
    )

    # Existing project database variables. DATABASE_URL takes priority when supplied.
    DB_HOST: Optional[str] = None
    DB_NAME: Optional[str] = None
    DB_USER: Optional[str] = None
    DB_PASSWORD: Optional[str] = Field(default=None, repr=False, exclude=True)
    DB_PORT: Optional[int] = None

    DB_POOL_SIZE: int = Field(default=10, description="Database connection pool size")
    DB_MAX_OVERFLOW: int = Field(
        default=20, description="Database connection pool max overflow"
    )
    DB_POOL_PRE_PING: bool = Field(
        default=True, description="Pre-ping database connections before checkout (essential for Neon serverless)"
    )
    JOB_STALE_AFTER_SECONDS: int = Field(
        default=21600,
        ge=60,
        description="Fail processing jobs with no progress after this many seconds (default: 6 hours)",
    )
    JOB_RECOVERY_INTERVAL_SECONDS: int = Field(
        default=300,
        ge=30,
        description="How often the backend checks for abandoned processing jobs",
    )

    # CORS configuration
    CORS_ORIGINS: Union[List[str], str] = Field(
        default=[
            "http://localhost:3000",
            "http://localhost:5173",
            "http://localhost:5174",
            "http://localhost:5175",
            "http://localhost:5176",
            "http://localhost:4173",
            "http://localhost:8000",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://127.0.0.1:5175",
            "http://127.0.0.1:5176",
            "http://127.0.0.1:4173",
            "http://127.0.0.1:8000",
        ],
        description="Allowed CORS origins",
    )

    # File and media storage (Component 5 / M1 & M2)
    MEDIA_STORAGE_PATH: str = Field(
        default="./media_storage", description="Local filesystem path for media storage"
    )
    MAX_UPLOAD_SIZE_MB: int = Field(
        default=500, description="Maximum single file upload size in MB"
    )
    PREPROCESS_IMAGE_MAX_DIMENSION: int = Field(
        default=2048, description="Maximum image long-edge dimension after central normalization"
    )
    PREPROCESS_IMAGE_MIN_DIMENSION: int = Field(
        default=640, description="Minimum short-edge dimension for OCR image normalization"
    )
    PREPROCESS_VIDEO_SAMPLE_FPS: float = Field(
        default=1.0, description="Configured frame sampling rate (frames per second) for video preprocessing"
    )
    PREPROCESS_VIDEO_MAX_DIMENSION: int = Field(
        default=1280, description="Maximum edge dimension when standardising sampled video frames"
    )
    PREPROCESS_PDF_RENDER_DPI: int = Field(
        default=200, description="DPI used when rendering scanned PDF pages to images for OCR"
    )
    PREPROCESS_MAX_SCAN_OCR_PAGES: int = Field(
        default=30, description="Maximum number of scanned PDF pages to OCR per document"
    )
    QUALITY_MIN_BLUR_VARIANCE: float = Field(
        default=55.0, description="Minimum Laplacian variance on scaled image to pass focus/blur quality gate"
    )
    QUALITY_MIN_BRIGHTNESS: float = Field(
        default=28.0, description="Minimum mean grayscale luminance (0-255) to pass darkness quality gate"
    )
    STORAGE_BACKEND: str = Field(
        default="minio", description="Storage backend: local | minio"
    )
    MINIO_ENDPOINT: str = Field(
        default="localhost:9000", description="MinIO host:port"
    )
    MINIO_ACCESS_KEY: str = Field(
        default="minioadmin", repr=False, description="MinIO access key"
    )
    MINIO_SECRET_KEY: str = Field(
        default="minioadmin", repr=False, description="MinIO secret key"
    )
    MINIO_BUCKET_NAME: str = Field(
        default="sitesense-media", description="MinIO media bucket name"
    )
    MINIO_SECURE: bool = Field(
        default=False, description="Use SSL/TLS for MinIO"
    )
    # Account setup email (SMTP)
    SMTP_ENABLED: bool = Field(default=False)
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = Field(default=587)
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = Field(
        default=None, repr=False, exclude=True
    )
    SMTP_FROM_EMAIL: Optional[str] = None
    SMTP_FROM_NAME: str = Field(default="SiteSense")
    SMTP_STARTTLS: bool = Field(default=True)
    SMTP_TIMEOUT: int = Field(
        default=10,
        ge=1,
        description="SMTP connection/startTLS timeout in seconds",
    )

    FRONTEND_BASE_URL: str = Field(default="http://localhost:5173")
    ACCOUNT_SETUP_TOKEN_EXPIRE_HOURS: int = Field(default=24)

    DOCUMENT_RETENTION_DAYS: int = Field(
        default=30, ge=1, description="Retention window in days for uploaded document chunks before automated cleanup"
    )
    PII_REDACT_FACES: bool = Field(
        default=True, description="Automatically detect and blur human faces on persisted annotated visual evidence"
    )
    PII_REDACT_DOCUMENTS: bool = Field(
        default=True, description="Redact personal names, emails, phones, and IDs from OCR and extracted document text"
    )
    PII_RETENTION_DAYS: int = Field(
        default=90, ge=1, description="Maximum retention window (days) before personal/media records are anonymized or purged"
    )

    # Logging
    LOG_LEVEL: str = Field(default="INFO", description="Application logging level")
    LOG_FILE_ENABLED: bool = Field(
        default=True, description="Write categorized rotating .log files to LOG_DIR for debugging"
    )
    LOG_DIR: Optional[str] = Field(
        default=None, description="Directory for categorized .log files (defaults to <repo_root>/logs)"
    )
    LOG_FILE_MAX_BYTES: int = Field(
        default=5 * 1024 * 1024, ge=1024, description="Maximum bytes per rotating log file before rollover"
    )
    LOG_FILE_BACKUP_COUNT: int = Field(
        default=5, ge=1, description="Number of rotated backup log files retained per category"
    )

    # Redis & Celery (Async batch image queue)
    REDIS_URL: Optional[str] = Field(default="redis://localhost:6379/0", description="Redis connection URL")
    CELERY_BROKER_URL: str = Field(default="redis://localhost:6379/0", description="Celery broker URL")
    CELERY_RESULT_BACKEND: str = Field(default="redis://localhost:6379/1", description="Celery result backend URL")

    # API Provider Credentials (from environment / secret store ONLY - never commit keys)
    GEMINI_API_KEY: Optional[str] = Field(default=None, repr=False, description="Google Gemini API key")
    OPENAI_API_KEY: Optional[str] = Field(default=None, repr=False, description="OpenAI API key")
    GROQ_API_KEY: Optional[str] = Field(default=None, repr=False, description="Groq LLM API key")

    # Computer Vision & Video Tracking Models / Thresholds
    YOLO_MODEL_PATH: str = Field(default="./app/weights/best_2.pt", description="Primary YOLO weights file")
    YOLO_SECONDARY_MODEL_PATH: str = Field(
        default="./app/weights/best_3.pt", description="Secondary/fallback YOLO weights file"
    )
    YOLO_CONFIDENCE_THRESHOLD: float = Field(
        default=0.40, ge=0.05, le=0.95, description="Default YOLO detection confidence threshold"
    )
    YOLO_DIRECT_CONFIDENCE_THRESHOLD: float = Field(
        default=0.15, ge=0.05, le=0.95, description="Default YOLO confidence threshold for /media/detect-direct"
    )
    YOLO_CHAT_CONFIDENCE_THRESHOLD: float = Field(
        default=0.40, ge=0.05, le=0.95, description="Default YOLO confidence threshold for chat image attachment inspection"
    )
    YOLO_IOU_THRESHOLD: float = Field(
        default=0.45, ge=0.1, le=0.9, description="Default YOLO NMS IoU threshold"
    )
    YOLO_NMS_MERGE_IOU_THRESHOLD: float = Field(
        default=0.50, ge=0.1, le=0.95, description="Per-class NMS IoU threshold when merging dual-model detections"
    )
    VIDEO_TRACKER_IOU_THRESHOLD: float = Field(
        default=0.30, ge=0.05, le=0.95, description="IoU association threshold for video multi-object tracker"
    )
    VIDEO_TRACKER_MAX_MISSED: int = Field(
        default=15, ge=1, description="Maximum consecutive missed frames before dropping a video track"
    )
    VIDEO_PROCESSING_TIMEOUT_SECONDS: float = Field(
        default=1200.0, ge=1.0, description="Maximum wall-clock seconds allowed for processing a single video"
    )
    VIDEO_MAX_CONSECUTIVE_DECODE_ERRORS: int = Field(
        default=30, ge=1, description="Maximum consecutive frame decode failures before attempting seek recovery or ending stream"
    )
    VIDEO_MAX_DECODE_ERROR_RATIO: float = Field(
        default=0.25, ge=0.0, le=1.0, description="Maximum fraction of dropped/corrupt frames allowed before failing video processing"
    )
    VIDEO_MEMORY_CLEANUP_INTERVAL_FRAMES: int = Field(
        default=50, ge=1, description="Interval in decoded frames between periodic GC/session flush/CUDA cache cleanup"
    )
    VIDEO_PROGRESS_INTERVAL_FRAMES: int = Field(
        default=25, ge=1, description="Interval in decoded frames between progress callback updates"
    )

    # OCR Engine & Site Intelligence Thresholds
    OCR_MIN_CONFIDENCE: float = Field(
        default=0.30, ge=0.0, le=1.0, description="Minimum OCR recognition confidence threshold"
    )
    OCR_TEXT_DET_THRESH: float = Field(
        default=0.30, ge=0.0, le=1.0, description="PaddleOCR text detector pixel threshold"
    )
    OCR_TEXT_DET_BOX_THRESH: float = Field(
        default=0.60, ge=0.0, le=1.0, description="PaddleOCR text detector box score threshold"
    )
    OCR_REVIEW_THRESHOLD: float = Field(
        default=0.70, ge=0.0, le=1.0, description="OCR entity confidence below which items route to human review"
    )
    OCR_REJECT_THRESHOLD: float = Field(
        default=0.30, ge=0.0, le=1.0, description="OCR entity confidence below which extractions are rejected"
    )

    # GenAI Ingestion, Chunking, Embeddings & Vector Store
    VECTOR_STORE_DIR: str = Field(default="./vector_store", description="Vector database path")
    CHUNK_SIZE: int = Field(
        default=800, ge=100, le=4000, description="Maximum character size for policy/document chunks"
    )
    CHUNK_OVERLAP: int = Field(
        default=120, ge=0, le=1000, description="Character overlap between consecutive policy/document chunks"
    )
    EMBEDDING_MODEL: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        description="SentenceTransformer model identifier or local path for policy/document embeddings",
    )
    EMBEDDING_BATCH_SIZE: int = Field(
        default=32, ge=1, description="Batch size for dense embedding generation"
    )
    EMBEDDING_DIMENSION: int = Field(
        default=384, ge=64, description="Expected embedding vector dimensionality (pgvector schema)"
    )

    # GenAI Hybrid Retrieval, Reranking & Caching
    RERANKER_MODEL: str = Field(
        default="cross-encoder/ms-marco-MiniLM-L-12-v2",
        description="Cross-encoder model identifier or local path for passage reranking",
    )
    RERANKER_MAX_LENGTH: int = Field(
        default=512, ge=64, description="Maximum token sequence length for cross-encoder reranker"
    )
    RETRIEVAL_TOP_K: int = Field(
        default=5, ge=1, le=100, description="Default number of top passages returned by retrieval and Q&A"
    )
    RETRIEVAL_CANDIDATE_COUNT: int = Field(
        default=20, ge=1, description="Candidate pool size per retriever in standard hybrid search"
    )
    RETRIEVAL_KEYWORD_CANDIDATE_COUNT: int = Field(
        default=40, ge=1, description="Candidate pool size in keyword-focused hybrid search"
    )
    RETRIEVAL_RRF_K: int = Field(
        default=60, ge=1, description="Reciprocal Rank Fusion constant k"
    )
    RETRIEVAL_EXPANDED_MAX_VARIANTS: int = Field(
        default=3, ge=1, description="Maximum query expansion variants generated per search"
    )
    RETRIEVAL_MIN_COSINE_SIMILARITY: float = Field(
        default=0.35, ge=0.0, le=1.0, description="Minimum cosine similarity threshold before refusing out-of-scope policy queries"
    )
    RETRIEVAL_MIN_RERANK_SCORE: float = Field(
        default=-7.5, description="Minimum cross-encoder rerank logit threshold before grounded refusal"
    )
    SEMANTIC_CACHE_THRESHOLD: float = Field(
        default=0.95, ge=0.0, le=1.0, description="Cosine similarity threshold for GenAI semantic cache hits"
    )

    # GenAI LLM, Grounded Q&A, Extraction & Agentic Layer
    LLM_PROVIDER: str = Field(
        default="auto",
        description="LLM provider preference ('auto', 'ollama', 'gemini', 'groq', or comma-separated fallback order)",
    )
    GROQ_MODEL: str = Field(
        default="openai/gpt-oss-120b", description="Default Groq LLM model identifier for Q&A, extraction, and agent"
    )
    GROQ_ROUTER_MODEL: Optional[str] = Field(
        default=None, description="Optional dedicated Groq model identifier for agent query routing"
    )
    AGENT_MODEL: str = Field(
        default="openai/gpt-oss-20b", description="Primary Groq model identifier for the ReAct SiteSenseAgent loop"
    )
    GEMINI_MODEL: str = Field(
        default="gemini-3.5-flash-lite", description="Default Gemini text/tool-calling model identifier (free AI Studio fallback)"
    )
    OPENAI_MODEL: str = Field(
        default="gpt-4o-mini", description="Default OpenAI text/tool-calling model identifier"
    )
    TOON_PER_TURN_LLM_SUMMARY: bool = Field(
        default=False,
        description="When False, build_dual_memory_context uses fast extractive TOON per turn (zero LLM calls)",
    )
    AGENT_MAX_ITERATIONS: int = Field(
        default=6, ge=1, le=20, description="Maximum ReAct tool-calling iterations per agent turn"
    )
    AGENT_TIMEOUT_SECONDS: float = Field(
        default=60.0, ge=1.0, description="Maximum wall-clock runtime budget in seconds per agent run"
    )
    AGENT_MAX_COST_USD: float = Field(
        default=0.10, ge=0.0001, description="Maximum estimated LLM cost ceiling in USD per agent run"
    )
    AGENT_COST_PER_1K_TOKENS: Optional[float] = Field(
        default=0.003,
        ge=0.0,
        description="Default USD estimate per 1,000 tokens for cost tracking and run ceilings; override with the trusted rate for the configured provider.",
    )
    OLLAMA_BASE_URL: str = Field(
        default="http://localhost:11434", description="Local Ollama server URL for fallback/offline Q&A"
    )
    OLLAMA_MODEL: str = Field(
        default="qwen2.5:1.5b", description="Local Ollama model identifier"
    )
    QA_REQUEST_TIMEOUT: int = Field(
        default=180, ge=5, description="HTTP request timeout in seconds for LLM Q&A generation"
    )
    QA_MAX_CONTEXT_CHARS: int = Field(
        default=14000, ge=500, description="Maximum total context characters supplied to grounded Q&A prompt"
    )
    QA_MAX_TOKENS: int = Field(
        default=1024, ge=64, description="Maximum completion tokens for grounded Q&A responses"
    )
    QA_TEMPERATURE: float = Field(
        default=0.0, ge=0.0, le=2.0, description="Sampling temperature for grounded Q&A and extraction"
    )
    EXTRACTION_REVIEW_THRESHOLD: float = Field(
        default=0.85, ge=0.0, le=1.0, description="Structured document extraction confidence below which human review is flagged"
    )
    GEMINI_VLM_MODEL: str = Field(
        default="gemini-3.5-flash-lite", description="Vision-capable Gemini model for multimodal VQA"
    )
    OPENAI_VLM_MODEL: str = Field(
        default="gpt-4o-mini", description="Vision-capable OpenAI model for multimodal VQA"
    )
    GROQ_VLM_MODEL: Optional[str] = Field(
        default=None, description="Optional Groq vision-capable model identifier (e.g. meta-llama/llama-4-scout-17b-16e-instruct)"
    )
    OLLAMA_VLM_MODEL: Optional[str] = Field(
        default=None, description="Optional local Ollama vision model (e.g. llava, llama3.2-vision)"
    )
    VLM_REQUEST_TIMEOUT: int = Field(
        default=30, ge=5, description="HTTP request timeout in seconds for multimodal vision model calls"
    )

    # Notification Service (Email via SMTP & HTTP Webhook)
    NOTIFICATION_WEBHOOK_URL: Optional[str] = Field(
        default=None, description="Optional HTTP webhook endpoint URL for operational notification events"
    )
    NOTIFICATION_WEBHOOK_TIMEOUT: float = Field(
        default=5.0, ge=0.5, description="HTTP timeout in seconds when dispatching notification webhooks"
    )
    SMTP_HOST: Optional[str] = Field(
        default=None, description="Optional SMTP server hostname for outbound notification emails"
    )
    SMTP_PORT: int = Field(
        default=587, ge=1, le=65535, description="SMTP server port"
    )
    SMTP_USER: Optional[str] = Field(
        default=None, description="Optional SMTP authentication username"
    )
    SMTP_PASSWORD: Optional[str] = Field(
        default=None, repr=False, description="Optional SMTP authentication password"
    )
    SMTP_FROM_EMAIL: str = Field(
        default="noreply@sitesense.io", description="Sender email address for outbound notifications"
    )
    SMTP_USE_TLS: bool = Field(
        default=True, description="Whether to negotiate STARTTLS when connecting to SMTP_HOST"
    )

    # Rate Limiting & Quotas (Feature 5.6)
    RATE_LIMIT_ENABLED: bool = Field(
        default=True, description="Enable per-user and per-endpoint rate limiting and quotas"
    )
    RATE_LIMIT_WINDOW_SECONDS: int = Field(
        default=60, ge=1, description="Sliding window duration in seconds for request rate limiting"
    )
    RATE_LIMIT_GENERAL_PER_USER: int = Field(
        default=120, ge=1, description="Maximum general API requests per user per sliding window"
    )
    RATE_LIMIT_AGENT_PER_USER: int = Field(
        default=20, ge=1, description="Maximum conversational/VQA agent requests per user per sliding window"
    )
    RATE_LIMIT_UPLOAD_PER_USER: int = Field(
        default=30, ge=1, description="Maximum media/document upload requests per user per sliding window"
    )
    RATE_LIMIT_REPORT_PER_USER: int = Field(
        default=15, ge=1, description="Maximum report generation / inspection detect requests per user per window"
    )
    QUOTA_DAILY_AGENT_REQUESTS_PER_USER: int = Field(
        default=200, ge=1, description="Daily per-user quota of agent/VQA turns"
    )
    QUOTA_DAILY_UPLOAD_FILES_PER_USER: int = Field(
        default=250, ge=1, description="Daily per-user quota of uploaded files across media/chat/policies"
    )
    MAX_BATCH_UPLOAD_FILES: int = Field(
        default=25, ge=1, description="Maximum number of files accepted in a single batch upload request"
    )

    # Resolve backend/.env and project-root .env regardless of the current working directory.
    model_config = SettingsConfigDict(
        env_file=(
            Path(__file__).resolve().parents[2] / ".env",
            Path(__file__).resolve().parents[3] / ".env",
        ),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @model_validator(mode="before")
    @classmethod
    def build_database_url_from_existing_env(cls, values):
        """Use DB_* credentials when DATABASE_URL is not explicitly supplied."""
        if not isinstance(values, dict):
            return values

        explicit_url = values.get("DATABASE_URL")
        if explicit_url:
            return values

        host = values.get("DB_HOST")
        database = values.get("DB_NAME")
        username = values.get("DB_USER")
        password = values.get("DB_PASSWORD")
        port = values.get("DB_PORT") or 5432

        if all([host, database, username, password]):
            url = URL.create(
                drivername="postgresql+psycopg2",
                username=username,
                password=password,
                host=host,
                port=int(port),
                database=database,
                query={"sslmode": "require"},
            )
            values["DATABASE_URL"] = url.render_as_string(hide_password=False)

        return values

    @field_validator("DEBUG", mode="before")
    @classmethod
    def assemble_debug(cls, v: Any) -> bool:
        """Parse boolean debug flag handling non-standard env strings like 'release'."""
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            clean = v.strip().lower()
            if clean in ("true", "1", "yes", "on", "debug", "dev", "development"):
                return True
            if clean in ("false", "0", "no", "off", "release", "prod", "production"):
                return False
        return bool(v)

    @model_validator(mode="after")
    def require_explicit_shared_redis_outside_local_development(self):
        local_environments = {"development", "dev", "local", "test"}
        if (
            self.ENVIRONMENT.strip().lower() not in local_environments
            and "REDIS_URL" not in self.model_fields_set
        ):
            raise ValueError(
                "REDIS_URL must be explicitly configured outside local development"
            )
        return self

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        """Normalize database URL for SQLAlchemy compatibility (especially Neon and Heroku strings)."""
        if isinstance(v, str):
            v = v.strip()
            # Convert legacy postgres:// prefix to postgresql+psycopg2://
            if v.startswith("postgres://"):
                v = "postgresql+psycopg2://" + v[len("postgres://"):]
            elif v.startswith("postgresql://") and not v.startswith("postgresql+"):
                v = "postgresql+psycopg2://" + v[len("postgresql://"):]
        return v

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            if v.startswith("[") and v.endswith("]"):
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [i.strip() for i in v.split(",") if i.strip()]
        elif isinstance(v, list):
            return v
        return ["*"]

    @model_validator(mode="after")
    def validate_config_invariants(self) -> "Settings":
        """Enforce secret hygiene in staging/production and basic parameter invariants."""
        if self.CHUNK_OVERLAP >= self.CHUNK_SIZE:
            raise ValueError("CHUNK_OVERLAP must be strictly less than CHUNK_SIZE.")

        env = (self.ENVIRONMENT or "").strip().lower()
        if env in ("production", "prod", "staging"):
            if (
                not self.SECRET_KEY
                or self.SECRET_KEY == "sitesense-development-secret-key-change-in-production-use"
                or len(self.SECRET_KEY) < 32
            ):
                raise ValueError(
                    "Production/staging requires a strong, non-default SECRET_KEY (>= 32 chars) via environment."
                )
            if self.STORAGE_BACKEND == "minio" and (
                self.MINIO_ACCESS_KEY == "minioadmin" or self.MINIO_SECRET_KEY == "minioadmin"
            ):
                raise ValueError(
                    "Production/staging with STORAGE_BACKEND=minio must not use default 'minioadmin' credentials."
                )
            if self.DEFAULT_DEMO_PASSWORD == "SiteSense@2026":
                # Do not expose bootstrap demo password behavior in production
                self.DEFAULT_DEMO_PASSWORD = None
        return self

    @property
    def is_sqlite(self) -> bool:
        """Check if database is SQLite."""
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def database_connect_args(self) -> dict:
        """Special connect args for database engine."""
        if self.is_sqlite:
            return {"check_same_thread": False}
        return {}


@lru_cache()
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def reload_settings() -> Settings:
    """Clear cached Settings and reload fresh values from environment variables / .env files."""
    get_settings.cache_clear()
    return get_settings()
