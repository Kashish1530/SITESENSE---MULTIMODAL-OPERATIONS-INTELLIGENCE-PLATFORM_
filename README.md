# SiteSense — Multimodal Operations Intelligence Platform

SiteSense is an end-to-end multimodal operations and safety intelligence platform for warehouses, construction sites, and industrial facilities. It combines **Computer Vision (YOLO detection, spatial zones, tracking)**, **OCR & site text intelligence**, **GenAI policy retrieval**, **Agentic workflows**, **RBAC REST APIs**, and **Observability & Evaluation harnesses** in one unified platform.

---

## 1. Architecture Overview

```text
+-----------------------------------------------------------------------------------+
|                        React 19 + Vite + Nginx Frontend (:5173)                   |
|   Dashboards | Upload | Zone Editor | Review Queue | Intelligence Chat | Traces   |
+-----------------------------------------+-----------------------------------------+
                                          | REST + SSE (/api/v1/*)
                                          v
+-----------------------------------------------------------------------------------+
|                         FastAPI Backend API (:8000)                               |
|  Auth/RBAC (JWT) | Middleware Tracing (X-Trace-ID) | Rate Limits | Audit Events   |
+--------+--------------------+----------------------+---------------------+--------+
         |                    |                      |                     |
         v                    v                      v                     v
+----------------+   +------------------+   +-----------------+   +-----------------+
| Celery Worker  |   |   GenAI / RAG    |   |  Agentic Core   |   |  Observability  |
| - YOLO best_2  |   | - Chunking/Embed |   | - Tool Registry |   | - E2E Traces    |
|   & best_3.pt  |   | - Hybrid Search  |   | - Query Router  |   | - Cost & p50/p95|
| - Video Track  |   | - Cross-Encoder  |   | - Guardrails    |   | - Drift Monitor |
| - PaddleOCR    |   | - Grounded QA    |   | - Approval Gate |   | - Golden Evals  |
| - PII FaceBlur |   | - PDF Reports    |   | - Short/LongMem |   | - CI Reg Gate   |
+--------+-------+   +--------+---------+   +--------+--------+   +--------+--------+
         |                    |                      |                     |
         +--------------------+----------------------+---------------------+
                                          |
        +---------------------------------+---------------------------------+
        v                                 v                                 v
+-------------------+         +-----------------------+         +-------------------+
| PostgreSQL 16 +   |         |    Redis 7 Broker     |         |   MinIO S3 Store  |
| pgvector (DB+Vec) |         |  Celery & RateLimits  |         |  Evidence & Docs  |
+-------------------+         +-----------------------+         +-------------------+
```

For CV/zone math details see [docs/architecture.md](docs/architecture.md).

---

## 2. Clean-Clone Setup & Deployment

### Option A: Single-Command Full-Stack Container Deployment (Docker Compose)

Brings up **PostgreSQL + pgvector (`db`)**, **Redis (`redis`)**, **MinIO (`minio`)**, **FastAPI API (`api`)**, **GPU-enabled Celery Vision/OCR Worker (`worker`)**, and **Nginx Frontend (`frontend`)** in one command:

```bash
git clone <YOUR_REPO_URL> SITESENSE
cd SITESENSE
docker compose up -d --build
```

- **Frontend UI:** http://localhost:5173
- **Swagger / OpenAPI Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/api/v1/health
- **MinIO Console:** http://localhost:9001

> **GPU Note:** The `worker` service in [docker-compose.yml](docker-compose.yml) declares NVIDIA GPU reservation (`capabilities: [gpu]`) for PyTorch/YOLO inference. On CPU-only hosts without NVIDIA Container Toolkit, comment out the `deploy.resources.reservations.devices` block in `docker-compose.yml`.

---

### Option B: Local Python + Node Development Setup

#### 1. Prerequisites
- Python **3.12** (or 3.11+)
- Node.js **18+** & npm
- Redis (or `docker compose -f backend/docker-compose.yml up -d redis`)

#### 2. Install Dependencies
```powershell
git clone <YOUR_REPO_URL> SITESENSE
cd SITESENSE

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt

cd frontend
npm ci
cd ..
```

#### 3. Environment Variables & Secrets
Copy [backend/.env.example](backend/.env.example) to `backend/.env` and set your environment values (`DATABASE_URL`, `SECRET_KEY`, `REDIS_URL`, `GROQ_API_KEY`, etc.).
- **Security invariant:** Never commit `.env` files or API keys. See [docs/configuration.md](docs/configuration.md) for every tunable threshold, model path, chunk size, and retention setting.

#### 4. Migrate Schema & Seed Demo Data (Immediate Demo Readiness)
Populate sites, RBAC users, safety policies + chunks, rules, trained YOLO weights verification, and multiple completed inspections with detections, findings, and reports:
```powershell
.\.venv\Scripts\python.exe backend/scripts/seed_demo.py
```

Default seeded demo credentials (`password`: `SiteSense@2026`):
- **Admin:** `admin@sitesense.io`
- **Manager:** `manager@sitesense.io`
- **Field Supervisor:** `field1@sitesense.io`
- **Reviewer:** `reviewer1@sitesense.io`

#### 5. Launch App
```powershell
python start.py
```

---

## 3. API Documentation

Interactive API docs and OpenAPI JSON are automatically served by the FastAPI backend:
- **Swagger UI:** http://localhost:8000/docs
- **ReDoc UI:** http://localhost:8000/redoc
- **OpenAPI Schema:** `GET /api/v1/openapi.json`

Core endpoint groups (all errors follow `{ "error": { "code", "message", "detail" } }`):
- **Auth & Quotas:** `POST /api/v1/auth/login`, `/refresh`, `/logout`, `GET /api/v1/auth/me`, `/quotas`
- **Sites & Zones:** `GET/POST/PUT/DELETE /api/v1/sites`, `GET/POST/PUT/DELETE /api/v1/zones`
- **Media & Async Jobs:** `POST /api/v1/media/upload`, `/batch-upload`, `GET /api/v1/media/{id}/download`, `/annotated`, `GET /api/v1/jobs/{job_id}`
- **Inspections, Detections, Findings & Reviews:** `GET/POST /api/v1/inspections`, `GET /api/v1/detections`, `GET /api/v1/findings`, `GET /api/v1/reviews/queue`, `POST /api/v1/reviews`
- **Policies & Rules:** `GET/POST /api/v1/policies`, `/ask`, `GET/POST/PUT /api/v1/rules`
- **Agent Chat & Reports:** `POST /api/v1/chat/sessions`, `/messages`, `/messages/stream` (SSE), `POST /api/v1/reports/generate-advanced`, `GET /api/v1/reports/site-analytics`, `GET/POST /api/v1/detections/{id}/report`
- **Observability & Admin:** `GET /api/v1/agent-runs`, `GET /api/v1/traces`, `/traces/observability/cost-latency`, `/traces/observability/drift`, `GET /api/v1/admin/audit-events`, `POST /api/v1/admin/privacy/purge`

---

## 4. Operational Guides

### How to Retrain the Vision Model
1. Prepare labelled YOLO-format training/validation images matching the 16 canonical classes in [config/classes.yaml](config/classes.yaml).
2. Inspect and balance dataset splits:
   ```powershell
   .\.venv\Scripts\python.exe scripts/validate_data.py
   .\.venv\Scripts\python.exe scripts/split_dataset.py
   ```
3. Run training (`training/train_baseline.py` or `training/train_strong_aug.py`) and evaluate against the golden vision benchmark:
   ```powershell
   .\.venv\Scripts\python.exe training/train_strong_aug.py
   .\.venv\Scripts\python.exe evals/run_evals.py --weights backend/app/weights/best_3.pt --gate --baseline evals/baseline_metrics.json
   ```
4. Place updated `.pt` weights in `backend/app/weights/` and point `YOLO_MODEL_PATH` / `YOLO_SECONDARY_MODEL_PATH` in `backend/.env` to the new file (no Python code edits required).

### How to Add a Compliance Rule
- **Via Web UI:** Sign in as `Admin` -> **Admin Settings / Rules** -> **Add Rule**.
- **Via REST API:**
  ```bash
  curl -X POST http://localhost:8000/api/v1/rules \
    -H "Authorization: Bearer <ADMIN_JWT>" \
    -H "Content-Type: application/json" \
    -d '{
      "name": "High-Visibility Vest in Loading Bay",
      "description": "Workers must wear high-visibility vests when forklifts operate nearby.",
      "rule_type": "required_object",
      "parameters": {"required_class": "safety_vest", "recommendation": "Issue vest immediately."},
      "policy_ref": "PPE-002 · High-Visibility Vests",
      "severity": "high",
      "is_active": true
    }'
  ```
- **Rule Persistence:** Automatically recorded in `rules` and audited in `audit_events` (`rule_created`).

### How to Add a Site & Spatial Zones
- **Via Web UI:** Sign in as `Admin` -> **Sites & Zones** -> **Add Site**, then open the interactive canvas under **Zone Configuration** to draw restricted polygons (`zone_type: "polygon"`) or counting lines (`zone_type: "counting_line"`).
- **Via REST API:**
  ```bash
  curl -X POST http://localhost:8000/api/v1/sites \
    -H "Authorization: Bearer <ADMIN_JWT>" \
    -H "Content-Type: application/json" \
    -d '{
      "name": "East Distribution Annex",
      "type": "warehouse",
      "city": "Atlanta",
      "state": "Georgia",
      "country": "United States"
    }'
  ```
  Then configure spatial polygons on `POST /api/v1/zones` referencing the returned `site_id`.

---

## 5. Evaluation, Security & Runbook Links

- **Runbook of Failure Modes & Recovery:** [docs/runbook.md](docs/runbook.md)
- **PII Handling, Redaction & Retention Policy:** [docs/pii_policy.md](docs/pii_policy.md)
- **Secrets & Environment Config Reference:** [docs/configuration.md](docs/configuration.md)
- **Run Automated Evaluation & CI Regression Gate:**
  ```powershell
  .\.venv\Scripts\python.exe evals/run_evals.py --offline --gate --baseline evals/baseline_metrics.json
  ```
- **Run Backend & Frontend Tests:**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest backend/tests -q
  cd frontend && npm run test:run && npm run build
  ```
