# SiteSense Secrets & Configuration Management (M8.1)

SiteSense centralizes **all secrets, credentials, model paths, thresholds, chunk sizes, and operational limits** in a single typed configuration module: [backend/app/config/settings.py](../backend/app/config/settings.py), with a complete environment variable template at [backend/.env.example](../backend/.env.example).

Changing any tunable value (for example `CHUNK_SIZE`, `YOLO_CONFIDENCE_THRESHOLD`, `RETRIEVAL_MIN_RERANK_SCORE`, or `OCR_REVIEW_THRESHOLD`) requires **no Python code edits**—update your `.env` file or runtime environment variables and restart (or call `reload_settings()`).

---

## 1. Secret Management Rules

1. **Never commit secrets or `.env` files to Git**:
   - `.gitignore` excludes `.env`, `.env.*` (except templates), and `backend/.env`.
   - All provider keys (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY`), database passwords (`DATABASE_URL`, `DB_PASSWORD`), JWT keys (`SECRET_KEY`), and object storage credentials (`MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`) must be injected via environment variables or a secret manager (e.g. GitHub Actions secrets, Docker/Kubernetes secrets, Cloud Secret Manager).
   - Sensitive fields are annotated with `repr=False` on `Settings` so logging or `repr(settings)` never exposes secret values.
2. **Production & Staging Enforcement**:
   - When `ENVIRONMENT` is `production`, `prod`, or `staging`, `Settings.validate_config_invariants()` **refuses startup** if:
     - `SECRET_KEY` is left at the development placeholder or is shorter than 32 characters.
     - `STORAGE_BACKEND=minio` is enabled while `MINIO_ACCESS_KEY` or `MINIO_SECRET_KEY` is still `minioadmin`.
   - `DEFAULT_DEMO_PASSWORD` bootstrap behavior is automatically disabled in production/staging unless explicitly configured.

---

## 2. Configuration Reference

### Core & Server
| Variable | Default | Description |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | Runtime environment (`development`, `staging`, `production`, `test`) |
| `DEBUG` | `True` | Debug mode flag |
| `HOST` | `0.0.0.0` | Server bind host |
| `PORT` | `8000` | Server bind port |
| `API_V1_PREFIX` | `/api/v1` | URL prefix for V1 REST endpoints |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `CORS_ORIGINS` | `[http://localhost:3000, ...]` | Allowed frontend CORS origins |

### Secrets, Auth & Database
| Variable | Default | Description |
| :--- | :--- | :--- |
| `SECRET_KEY` | Dev placeholder | JWT signing key (must be >= 32 chars non-default in prod/staging) |
| `ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Short-lived access token lifetime (minutes) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime (days) |
| `DEFAULT_DEMO_PASSWORD` | `SiteSense@2026` (dev/test only) | Bootstrap password for null-hash seed users (disabled in prod) |
| `DATABASE_URL` | `sqlite:///./sitesense.db` | PostgreSQL/Neon or SQLite connection URI |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | `None` | Discrete PostgreSQL connection fields used if `DATABASE_URL` is unset |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_PRE_PING` | `10` / `20` / `True` | SQLAlchemy connection pool tuning |
| `JOB_STALE_AFTER_SECONDS` | `21600` | Processing jobs older than this (6 hours) are marked failed by stale-job recovery |
| `JOB_RECOVERY_INTERVAL_SECONDS` | `300` | How often the backend checks for abandoned processing jobs |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` | `None` | LLM API credentials (env / secret store only) |

### Storage, Media Preprocessing & Quality Gate Limits
| Variable | Default | Description |
| :--- | :--- | :--- |
| `STORAGE_BACKEND` | `minio` | Object storage mode (`minio` or `local`) |
| `MEDIA_STORAGE_PATH` | `./media_storage` | Local directory for uploads and fallback storage |
| `MINIO_ENDPOINT`, `MINIO_BUCKET_NAME`, `MINIO_SECURE` | `localhost:9000`, `sitesense-media`, `False` | MinIO server connection settings |
| `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | `minioadmin` (dev only) | MinIO credentials (must be overridden in prod/staging) |
| `MAX_UPLOAD_SIZE_MB` | `100` | Maximum single uploaded file size (MB) |
| `DOCUMENT_RETENTION_DAYS` | `30` | Retention period (days) before uploaded `document_chunks` expire |
| `PII_REDACT_FACES` | `True` | Automatically detect and blur human faces on persisted annotated visual evidence |
| `PII_REDACT_DOCUMENTS` | `True` | Redact personal names, emails, phones, and national IDs in OCR/document outputs |
| `PII_RETENTION_DAYS` | `90` | Maximum retention days before personal capture metadata is anonymized/deactivated |
| `PREPROCESS_IMAGE_MAX_DIMENSION` | `2048` | Max long edge (px) for normalized images |
| `PREPROCESS_IMAGE_MIN_DIMENSION` | `640` | Min short edge (px) for OCR image upscaling |
| `PREPROCESS_VIDEO_SAMPLE_FPS` | `1.0` | Video frame sampling rate (frames per second) |
| `PREPROCESS_VIDEO_MAX_DIMENSION` | `1280` | Max edge (px) for sampled video frames |
| `PREPROCESS_PDF_RENDER_DPI` | `200` | DPI used when rasterizing scanned PDFs for OCR |
| `PREPROCESS_MAX_SCAN_OCR_PAGES` | `30` | Max scanned PDF pages OCR-processed per upload |
| `QUALITY_MIN_BLUR_VARIANCE` | `55.0` | Minimum Laplacian variance to pass focus quality gate |
| `QUALITY_MIN_BRIGHTNESS` | `28.0` | Minimum mean grayscale luminance (0-255) to pass darkness gate |

### Computer Vision, Video Tracking & OCR
| Variable | Default | Description |
| :--- | :--- | :--- |
| `YOLO_MODEL_PATH` | `./app/weights/best_3.pt` | Primary YOLO11s safety detector weights path |
| `YOLO_SECONDARY_MODEL_PATH` | `./models/best_2.pt` | Secondary/fallback YOLO detector weights path |
| `YOLO_CONFIDENCE_THRESHOLD` | `0.25` | Standard inspection detection confidence threshold |
| `YOLO_DIRECT_CONFIDENCE_THRESHOLD` | `0.15` | Default confidence threshold for `/media/detect-direct` |
| `YOLO_CHAT_CONFIDENCE_THRESHOLD` | `0.35` | Default confidence threshold for chat image attachments |
| `YOLO_IOU_THRESHOLD` | `0.45` | Default YOLO NMS IoU threshold |
| `YOLO_NMS_MERGE_IOU_THRESHOLD` | `0.50` | Dual-model per-class NMS merge IoU threshold |
| `VIDEO_TRACKER_IOU_THRESHOLD` | `0.30` | IoU association threshold for video multi-object tracker |
| `VIDEO_TRACKER_MAX_MISSED` | `15` | Max consecutive missed frames before dropping a track |
| `OCR_MIN_CONFIDENCE` | `0.30` | Minimum OCR recognition confidence threshold |
| `OCR_TEXT_DET_THRESH` | `0.30` | PaddleOCR text detector pixel threshold |
| `OCR_TEXT_DET_BOX_THRESH` | `0.60` | PaddleOCR text detector box threshold |
| `OCR_REVIEW_THRESHOLD` | `0.70` | OCR entity confidence below which items route to review |
| `OCR_REJECT_THRESHOLD` | `0.30` | OCR entity confidence below which items are rejected |

### GenAI Ingestion, Retrieval, Reranking & Agentic Runtime
| Variable | Default | Description |
| :--- | :--- | :--- |
| `VECTOR_STORE_DIR` | `./vector_store` | Local vector store directory |
| `CHUNK_SIZE` | `800` | Maximum characters per chunk (`genai/ingestion/chunker.py`) |
| `CHUNK_OVERLAP` | `120` | Overlap characters between chunks (must be `< CHUNK_SIZE`) |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Dense embedding model name or path |
| `EMBEDDING_BATCH_SIZE` | `32` | Batch size for embedding generation |
| `EMBEDDING_DIMENSION` | `384` | Dense vector dimension (`pgvector`) |
| `RERANKER_MODEL` | `cross-encoder/ms-marco-MiniLM-L-12-v2` | Cross-encoder reranker model |
| `RERANKER_MAX_LENGTH` | `512` | Max sequence tokens for cross-encoder reranker |
| `RETRIEVAL_TOP_K` | `5` | Default top-K passages returned by retrieval and Q&A |
| `RETRIEVAL_CANDIDATE_COUNT` | `20` | Per-retriever pool size in standard hybrid search |
| `RETRIEVAL_KEYWORD_CANDIDATE_COUNT` | `40` | Candidate pool size in keyword-focused hybrid search |
| `RETRIEVAL_RRF_K` | `60` | Reciprocal Rank Fusion smoothing constant `k` |
| `RETRIEVAL_EXPANDED_MAX_VARIANTS` | `3` | Max query expansion variants |
| `RETRIEVAL_MIN_COSINE_SIMILARITY` | `0.35` | Cosine similarity cutoff before grounded refusal |
| `RETRIEVAL_MIN_RERANK_SCORE` | `-3.0` | Cross-encoder logit cutoff before grounded refusal |
| `SEMANTIC_CACHE_THRESHOLD` | `0.95` | Cosine similarity cutoff for semantic cache hit |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Default Groq model for Q&A and extraction |
| `GROQ_ROUTER_MODEL` | `None` | Optional dedicated Groq model for query routing |
| `AGENT_MODEL` | `qwen/qwen3.8-27b` | Primary Groq model for `SiteSenseAgent` |
| `AGENT_MAX_ITERATIONS` | `6` | Max ReAct tool-calling iterations per turn |
| `AGENT_TIMEOUT_SECONDS` | `60.0` | Maximum wall-clock runtime ceiling per agent run (seconds) |
| `AGENT_MAX_COST_USD` | `0.10` | Maximum cost ceiling per agent run (USD) |
| `AGENT_COST_PER_1K_TOKENS` | `0.003` | Token pricing rate used for cost estimation and ceiling guard |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `qwen2.5:1.5b` | Offline/local Ollama LLM configuration |
| `QA_REQUEST_TIMEOUT` | `180` | LLM request timeout (seconds) |
| `QA_MAX_CONTEXT_CHARS` | `14000` | Max context prompt characters for grounded Q&A |
| `QA_MAX_TOKENS` | `1024` | Max tokens for grounded Q&A completion |
| `QA_TEMPERATURE` | `0.0` | Generation temperature across Q&A, extraction, and agent |
| `EXTRACTION_REVIEW_THRESHOLD` | `0.85` | Extraction field confidence below which human review triggers |
| `GEMINI_VLM_MODEL` / `OPENAI_VLM_MODEL` | `gemini-2.0-flash` / `gpt-4o-mini` | Vision-capable VLM models for Multimodal VQA (M3.6) |
| `GROQ_VLM_MODEL` / `OLLAMA_VLM_MODEL` | `None` | Optional Groq/Ollama vision-capable models for Multimodal VQA |
| `VLM_REQUEST_TIMEOUT` | `30` | Timeout (seconds) for vision-capable model HTTP requests |

---

## 3. Verifying Secret Hygiene & Threshold Overrides
- Automated test suite: `backend/tests/test_m8_1_secrets_and_config.py`
  - Scans git commit history across all branches (`git rev-list --all`) to verify zero secrets were ever committed.
  - Verifies `.gitignore` excludes `.env`, `.env.*`, and `backend/.env` and that no live `.env` file is tracked in git.
  - Verifies runtime overrides via environment variables (changing `CHUNK_SIZE`, `RETRIEVAL_MIN_RERANK_SCORE`, `YOLO_CONFIDENCE_THRESHOLD`, `OCR_REVIEW_THRESHOLD`) take effect without code edits.
  - Verifies production secret validation fails fast if default `SECRET_KEY` or `minioadmin` credentials remain set under `ENVIRONMENT=production`.
