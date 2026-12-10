# SiteSense — Multimodal Operations Intelligence Platform

SiteSense is an end-to-end multimodal operations and safety intelligence platform for warehouses, construction sites, and industrial facilities. It combines **Computer Vision (YOLO detection & spatial zone tracking)**, **OCR & site text intelligence**, **GenAI policy retrieval**, and an **Agentic AI assistant** inside a role-based web application.

---

## Key Capabilities

- **Computer Vision & Spatial Zones (`models/`, `src/`, `backend/`)**:
  - Safety object detection (`best_3.pt` / `best_2.pt` via Ultralytics YOLO) on uploaded images and videos.
  - Persistent multi-object tracking, polygon clear-zone intrusion monitoring, counting lines, and dynamic machinery danger-zone evaluation (`src/zone_engine.py`, `src/annotator.py`).
- **OCR & Site Text Intelligence (`src/ocr_module/`)**:
  - Text extraction from safety signage, equipment plates, carton labels, and inspection tags (PaddleOCR / EasyOCR + QR/barcode decoding), with structured persistence and translation support.
- **Policy Knowledge & GenAI (`genai/`)**:
  - PDF policy ingestion, chunking, embeddings, hybrid retrieval, and grounded Q&A with source citations.
- **Agentic Intelligence Chat & Reporting (`agentic/`)**:
  - ReAct agent loop (`SiteSenseAgent`) with query routing, guardrails, database querying, media analysis, ticket raising, and PDF inspection report generation (`/reports/{filename}`).
- **FastAPI Backend & RBAC (`backend/`)**:
  - Versioned `/api/v1` REST API with JWT access/refresh token rotation, role-based access control (`admin`, `manager`, `field`, `reviewer`), SQLAlchemy 2.0 + Alembic migrations, and MinIO / local media storage.
- **React + Vite Web Dashboard (`frontend/`)**:
  - Role-scoped dashboards, inspection & evidence uploader, lightbox media viewer (images, videos, documents), interactive zone drawing editor, human review queue, policy manager, and Intelligence Chat.

---

## Project Structure

```text
.
├── start.py                 # Single-command launcher for FastAPI backend (:8000) & Vite frontend (:5173)
├── backend/                 # FastAPI app, SQLAlchemy models, Alembic migrations, workers, & API tests
│   ├── app/
│   ├── alembic/
│   ├── tests/
│   ├── .env.example
│   └── run.py
├── frontend/                # React 19 + TypeScript + Tailwind + Vite 8 web UI
│   ├── src/
│   ├── tests/
│   ├── vite.config.ts
│   └── package.json
├── agentic/                 # ReAct agent, tool registry, router, guardrails, memory, compliance engine
├── genai/                   # Policy ingestion, chunking, embeddings, retrieval, QA & summarization
├── src/                     # Shared CV tracking, ZoneEngine, VisualAnnotator, and ocr_module package
├── models/                  # Trained YOLO weights (e.g., best_3.pt, best.pt)
├── config/                  # Zone configuration schemas and sample site camera/zone JSONs
├── training/                # YOLO training and evaluation scripts
├── reports/                 # Model evaluation reports and summaries
├── evals/                   # Golden evaluation datasets
├── data/                    # Datasets, sample videos, and mock detection feeds
├── docs/                    # Architecture, output, testing, and zone contract documentation
├── scripts/                 # Demo video generation and alert verification utilities
├── tests/                   # Root CV / zone / API unit tests
├── legacy/                  # Standalone archived SQL scripts (database_sql/) & vision_service/
├── requirements.txt         # Unified Python dependencies
└── requirements-dev.txt     # Python development dependencies
```

---

## Tech Stack

- **Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS v4, Three.js, Lucide Icons, Vitest + Testing Library
- **Backend:** Python, FastAPI, Uvicorn, SQLAlchemy 2.0, Alembic, Pydantic v2, Celery + Redis, MinIO, PyJWT, bcrypt
- **AI / CV / OCR:** Ultralytics YOLO, OpenCV, Shapely, PaddleOCR / EasyOCR, PyMuPDF (`fitz`) / `pypdf`, Groq LLM API
- **Database:** PostgreSQL (e.g., Neon Serverless with `pgvector`) or SQLite for local development

---

## Getting Started

### 1. Prerequisites
- **Python 3.11+**
- **Node.js 18+ & npm**
- *(Optional)* PostgreSQL / Neon DB, MinIO, Redis, and Groq/Gemini API keys depending on enabled features.

### 2. Backend Setup
Create and activate a virtual environment, then install Python dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r backend/requirements.txt
```

Configure backend environment variables by copying [backend/.env.example](backend/.env.example) to `backend/.env` and updating values as needed (`DATABASE_URL`, `SECRET_KEY`, MinIO credentials, LLM API keys, etc.).

### 3. Frontend Setup
```powershell
cd frontend
npm install
cd ..
```

---

## Running the Application

Start the local Redis dependency before the backend. Redis binds to host loopback only and is not exposed through the ngrok tunnel:

```powershell
docker compose -f backend/docker-compose.yml up -d redis
```

Set `REDIS_URL=redis://localhost:6379/0` in `backend/.env` (the local value in `backend/.env.example`). Login limits are shared through Redis: 60 attempts per IP and 10 per normalized account per 60-second window. Non-local deployments must explicitly provide a reachable shared Redis URL; login fails closed with HTTP 503 if Redis cannot be reached.

Start both the **Backend (`http://localhost:8000`)** and **Frontend (`http://localhost:5173`)** with one command from the repository root:

```powershell
python start.py
```

- **Web App:** http://localhost:5173
- **Backend API Base:** http://localhost:8000/api/v1
- **Swagger UI:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/api/v1/health

### Demo Accounts (Seeded DB)
See [backend/README.md](backend/README.md) for full auth/RBAC documentation. Default seeded accounts use password `SiteSense@2026`:
- `admin@sitesense.io` (`admin`)
- `manager@sitesense.io` (`manager`)
- `field1@sitesense.io` (`field`)
- `reviewer1@sitesense.io` (`reviewer`)

---

## Sharing Online with `ngrok`

The Vite dev server in [frontend/vite.config.ts](frontend/vite.config.ts) is configured with `allowedHosts: true` and proxies `/api` and `/reports` to `http://localhost:8000`. With `VITE_API_BASE_URL=/api/v1` set in `frontend/.env.local`, you only need a single tunnel:

1. Start the app locally:
   ```powershell
   python start.py
   ```
2. In a second terminal, expose the frontend port:
   ```powershell
   ngrok http 5173
   ```
3. Share the generated `https://....ngrok-free.app` URL.

The tunnel exposes Vite on port 5173 only; do not tunnel Redis. Ngrok appends the observed visitor IP to forwarded headers, and Vite appends its upstream peer. The backend trusts forwarded headers only from loopback, so Uvicorn resolves the visitor address into `request.client.host` without trusting an arbitrary client-supplied address.

---

## Running Tests

### Backend Tests
```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
```

### Frontend Typecheck & Unit Tests
```powershell
cd frontend
npx tsc --noEmit
npm run test:run
```

---

## Additional Documentation
- [Backend Architecture & API Reference](backend/README.md)
- [Frontend Notes](frontend/README.md)
- [System Architecture](docs/architecture.md)
- [Zone Contract Spec](docs/zone_contract_spec.md)
- [Output Spec](docs/output_spec.md)
- [Testing Report](docs/testing_report.md)
