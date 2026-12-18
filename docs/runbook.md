# SiteSense Operations Runbook — Failure Modes & Recovery (M8.5)

This runbook documents production/local failure modes, diagnostic signals, and step-by-step recovery procedures so any operator can run SiteSense without tribal knowledge.

---

## 1. Quick Health Diagnostics

1. **System Health Probe**:
   ```bash
   curl -s http://localhost:8000/api/v1/health | python -m json.tool
   ```
   Verify `"status": "healthy"` and `"database.connected": true`.
2. **Trace & Error Lookup**:
   - Every response includes `X-Trace-ID` and `X-Request-ID` headers.
   - Query `GET /api/v1/traces?status=error` or `GET /api/v1/traces/{trace_id}` to inspect failing spans (`api -> service -> agent -> router -> tool -> model/db`).
   - Query `GET /api/v1/traces/observability/cost-latency` and `/traces/observability/drift` for p95 latency spikes or anomalous model/refusal batches.

---

## 2. Failure Modes & Recovery Steps

### Mode A: PostgreSQL / Neon Database Connection Failure or Schema Drift
- **Symptoms**: `/api/v1/health` returns `503 Service Unavailable`; SQLAlchemy logs `OperationalError` or `UndefinedColumn` / `UndefinedTable`.
- **Cause**: Database container down, expired Neon credentials in `DATABASE_URL`, or pending Alembic migrations.
- **Recovery**:
  1. Check `db` container / Neon status (`docker compose ps db` or `pg_isready`).
  2. Verify `DATABASE_URL` in `backend/.env` or environment secrets.
  3. Apply pending migrations safely:
     ```bash
     cd backend
     alembic upgrade head
     ```
  4. Verify multi-site schema & backfill integrity:
     ```bash
     python backend/scripts/seed_demo.py
     ```

### Mode B: Redis Unavailable (`503 SERVICE_UNAVAILABLE` on Login or Celery Dispatch Fallback)
- **Symptoms**: Login endpoints return `503` outside local development (`LoginRateLimiter` fails closed); worker logs warn `Celery/Redis dispatch unavailable; running batch job in background thread`.
- **Recovery**:
  1. Start/restart Redis:
     ```bash
     docker compose up -d redis
     ```
  2. Confirm `REDIS_URL=redis://localhost:6379/0` (or `redis://redis:6379/0` in Compose) is reachable via `redis-cli ping`.

### Mode C: MinIO Object Storage Unavailable
- **Symptoms**: Backend logs `MinIO not running at ...; using local storage fallback`; uploads succeed to `MEDIA_STORAGE_PATH` locally while remote object sync skips.
- **Recovery**:
  1. Start/restart MinIO:
     ```bash
     docker compose up -d minio
     ```
  2. Ensure `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` match the container environment and run bucket health check (`http://localhost:9000/minio/health/live`).
  3. Note: Original uploads stored locally in `media_storage/` remain served seamlessly via `StorageService` fallback.

### Mode D: Stuck or Timed-Out Async Processing Jobs (`processing` > 6 hours)
- **Symptoms**: A media upload job remains stuck in `queued` or `processing` after a worker crash or host restart.
- **Recovery**:
  1. `JobRecoveryService` automatically marks stale `processing` jobs older than `JOB_STALE_AFTER_SECONDS` (default `21600s` = 6h) as `failed` every `JOB_RECOVERY_INTERVAL_SECONDS` (`300s`).
  2. Inspect the failing job and exact error trace:
     ```bash
     curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/jobs/<job_id>
     ```
  3. Restart `worker` (`docker compose restart worker`) and re-upload or retry per-detection report generation (`POST /api/v1/detections/{detection_id}/report`).

### Mode E: GPU Out-of-Memory (CUDA OOM) or Missing GPU Drivers in Vision Service
- **Symptoms**: Video/image YOLO inference logs `CUDA error during batch inference; switching video inference to CPU` or worker crashes on large frame batches.
- **Recovery**:
  1. Verify NVIDIA Container Toolkit on the Docker host (`nvidia-smi`), or temporarily switch worker to CPU inference (`CUDA_VISIBLE_DEVICES=""`) while lowering `PREPROCESS_VIDEO_SAMPLE_FPS` (e.g. `0.5`) or `PREPROCESS_IMAGE_MAX_DIMENSION` (`1280`) in env config without code edits.

### Mode F: LLM Provider Rate Limit (`429`) or Outage (`Groq` / `Gemini` / `OpenAI`)
- **Symptoms**: Agent/QA logs `HTTP/1.1 429 Too Many Requests` or timeout from `api.groq.com`.
- **Recovery**:
  1. SiteSense automatically falls back across configured providers (`GROQ_API_KEY` -> `GEMINI_API_KEY` / `OPENAI_API_KEY` -> local Ollama `OLLAMA_BASE_URL`) and serves grounded evidence from cached/DB responses.
  2. Check user/org rate limits (`GET /api/v1/auth/quotas`) and adjust `RATE_LIMIT_AGENT_PER_USER` or `QUOTA_DAILY_AGENT_REQUESTS_PER_USER` in env configuration.

### Mode G: CI Evaluation Regression Gate Failure (Feature 7.3)
- **Symptoms**: `evals/run_evals.py --gate` exits with code `1` showing `[REGRESSION]` (e.g. `answer_accuracy_pct` or `routing_accuracy_pct` dropped > 3% below `evals/baseline_metrics.json`).
- **Recovery**:
  1. Inspect `reports/evals/ci_eval_report.json` or Git diff of `genai/prompts/*.txt`.
  2. Revert or refine the prompt / retriever / weight change, re-run:
     ```bash
     python evals/run_evals.py --offline --gate --baseline evals/baseline_metrics.json
     ```
  3. Merge only when `CI Regression Gate: PASS`.

### Mode H: PII Retention Purge or Emergency Redaction
- **Symptoms**: Audit requires immediate cleanup of expired capture telemetry (`gps`, `user_agent`, expired document chunks).
- **Recovery**:
  - Run `POST /api/v1/admin/privacy/purge` with an Admin Bearer token (see [PII Policy](pii_policy.md)).
