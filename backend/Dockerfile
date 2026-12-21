# Multi-architecture SiteSense Backend & Worker Image (FastAPI API + Celery CV/GenAI Worker)
# Supports CPU and NVIDIA GPU hosts when launched with NVIDIA Container Toolkit.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app:/app/backend:/app/src

WORKDIR /app

# System libraries required by OpenCV, PyMuPDF, Shapely, and PostgreSQL client
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    ffmpeg \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install canonical backend Python dependencies
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/backend/requirements.txt

# Copy backend application, shared modules (src, genai, agentic, evals), config, and weights
COPY backend /app/backend
COPY agentic /app/agentic
COPY genai /app/genai
COPY src /app/src
COPY evals /app/evals
COPY config /app/config
COPY resnet /app/resnet

WORKDIR /app/backend

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
