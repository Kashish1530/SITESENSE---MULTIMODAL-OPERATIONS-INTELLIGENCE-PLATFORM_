"""Tests for Feature 8.3: Single-command containerisation with pgvector, API, GPU worker, Redis, MinIO, Frontend."""

from pathlib import Path
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_m8_3_docker_compose_covers_full_stack_and_gpu_worker():
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file()
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose.get("services") or {}

    for required in ("db", "redis", "minio", "api", "worker", "frontend"):
        assert required in services, f"Missing compose service '{required}'"

    # pgvector acts as relational DB + vector store
    assert "pgvector" in str(services["db"].get("image", "")).lower()

    # Worker declares NVIDIA GPU support for vision inference
    gpu_devices = (
        services["worker"]
        .get("deploy", {})
        .get("resources", {})
        .get("reservations", {})
        .get("devices", [])
    )
    assert any(
        d.get("driver") == "nvidia" and "gpu" in (d.get("capabilities") or [])
        for d in gpu_devices
    ), "Worker service must include NVIDIA GPU device reservation"

    # Dockerfiles exist and only reference existing repo paths
    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    frontend_df = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    nginx_conf = (REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")

    assert "uvicorn app.main:app" in backend_df
    assert "COPY models /app/models" not in backend_df
    for needed_dir in ("backend", "agentic", "genai", "src", "evals", "config", "resnet"):
        assert (REPO_ROOT / needed_dir).is_dir()

    assert "npm run build" in frontend_df
    assert "proxy_pass http://api:8000/api/" in nginx_conf
    assert ".env" in dockerignore
    assert "backend/.env" in dockerignore
