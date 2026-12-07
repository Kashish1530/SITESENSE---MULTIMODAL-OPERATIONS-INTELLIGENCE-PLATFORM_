"""Tests for Feature 5.1: REST API Surface, OpenAPI Examples, and Consistent Error Shapes."""

from datetime import datetime, timezone
import io
import uuid
from fastapi.testclient import TestClient


def test_openapi_covers_all_required_domains_with_examples_and_uniform_errors(client: TestClient):
    res = client.get("/api/v1/openapi.json")
    assert res.status_code == 200
    spec = res.json()

    paths = spec.get("paths", {})
    required_prefixes = [
        "/api/v1/auth/",
        "/api/v1/sites",
        "/api/v1/media/upload",
        "/api/v1/jobs",
        "/api/v1/inspections",
        "/api/v1/findings",
        "/api/v1/chat/",
        "/api/v1/reviews",
        "/api/v1/reports",
        "/api/v1/admin/",
    ]
    for prefix in required_prefixes:
        assert any(p.startswith(prefix) for p in paths), f"Missing REST API surface for {prefix}"

    schemas = spec.get("components", {}).get("schemas", {})
    assert "ErrorResponse" in schemas
    assert "HTTPValidationError" not in schemas

    checked_ops = 0
    for path, methods in paths.items():
        for method, op in methods.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete"):
                continue
            checked_ops += 1

            # Request body example present when requestBody exists
            if "requestBody" in op:
                rb_content = op["requestBody"].get("content", {})
                assert rb_content, f"Empty requestBody content on {method.upper()} {path}"
                for ct, cobj in rb_content.items():
                    assert "example" in cobj or "examples" in cobj, (
                        f"Missing request example for {method.upper()} {path} ({ct})"
                    )

            # 2xx response example present on every endpoint
            responses = op.get("responses", {})
            has_2xx = False
            for code, robj in responses.items():
                if str(code).startswith("2"):
                    has_2xx = True
                    content = robj.get("content", {})
                    assert content, f"Missing response content on {method.upper()} {path} -> {code}"
                    for ct, cobj in content.items():
                        assert "example" in cobj or "examples" in cobj, (
                            f"Missing 2xx response example for {method.upper()} {path} -> {code} ({ct})"
                        )
            assert has_2xx, f"No 2xx response documented on {method.upper()} {path}"

            # All documented 4xx/5xx error responses use uniform ErrorResponse with example
            for code, robj in responses.items():
                if str(code).startswith(("4", "5")):
                    err_obj = robj["content"]["application/json"]
                    assert err_obj["schema"]["$ref"] == "#/components/schemas/ErrorResponse"
                    assert "error" in err_obj["example"]
                    assert {"code", "message", "detail"}.issubset(err_obj["example"]["error"].keys())

    assert checked_ops >= 80


def test_docs_and_redoc_endpoints_accessible(client: TestClient):
    docs_res = client.get("/docs")
    redoc_res = client.get("/redoc")
    assert docs_res.status_code == 200
    assert redoc_res.status_code == 200


def test_runtime_error_shapes_uniform_across_all_status_codes(client: TestClient, monkeypatch):
    from app.core.security import create_access_token, hash_password
    from app.db.session import SessionLocal
    from app.models.inspections_media import Inspection
    from app.models.users_sites import Site, SiteMembership, User

    session = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        field_user = User(
            name="M51 Field",
            email=f"m51_field_{suffix}@sitesense.io",
            role="field",
            password_hash=hash_password("SiteSense@2026"),
        )
        site = Site(name=f"M51 Site {suffix}", type="warehouse", location="Dock 1")
        session.add_all([field_user, site])
        session.flush()
        session.add(SiteMembership(user_id=field_user.id, site_id=site.id))
        inspection = Inspection(site_id=site.id, user_id=field_user.id, status="pending")
        session.add(inspection)
        session.commit()
        session.refresh(field_user)
        inspection_id = str(inspection.id)
        field_token = create_access_token(
            subject=field_user.id,
            email=field_user.email,
            role=field_user.role,
        )
    finally:
        session.close()

    field_headers = {"Authorization": f"Bearer {field_token}"}

    def _assert_uniform_error(resp, expected_status: int, expected_code: str):
        assert resp.status_code == expected_status
        body = resp.json()
        assert "error" in body
        err = body["error"]
        assert err["code"] == expected_code
        assert isinstance(err["message"], str) and err["message"]
        assert "detail" in err

    # 401 Unauthorized
    _assert_uniform_error(client.get("/api/v1/sites"), 401, "UNAUTHORIZED")

    # 403 Forbidden
    _assert_uniform_error(client.get("/api/v1/admin/users", headers=field_headers), 403, "FORBIDDEN")

    # 404 Not Found
    _assert_uniform_error(client.get(f"/api/v1/jobs/{uuid.uuid4()}", headers=field_headers), 404, "NOT_FOUND")

    # 405 Method Not Allowed
    _assert_uniform_error(client.delete("/api/v1/health"), 405, "METHOD_NOT_ALLOWED")

    # 422 Validation Error
    _assert_uniform_error(
        client.post("/api/v1/jobs", headers=field_headers, json={"job_type": 12345}),
        422,
        "VALIDATION_ERROR",
    )

    # 400 Bad Request (unsupported file extension rejected uniformly)
    _assert_uniform_error(
        client.post(
            "/api/v1/media/upload",
            headers=field_headers,
            data={"inspection_id": inspection_id},
            files={"file": ("malware.exe", io.BytesIO(b"MZ"), "application/octet-stream")},
        ),
        400,
        "BAD_REQUEST",
    )

    # 503 Service Unavailable (health probe when DB disconnected)
    from app.services.health_service import HealthService
    from app.schemas.common import DatabaseHealth, HealthResponse

    monkeypatch.setattr(
        HealthService,
        "check_health",
        staticmethod(
            lambda: HealthResponse(
                status="unhealthy",
                timestamp=datetime.now(timezone.utc),
                environment="test",
                version="1.0.0",
                database=DatabaseHealth(
                    status="disconnected",
                    connected=False,
                    dialect="postgresql",
                    latency_ms=0.0,
                    error="down",
                ),
                uptime_seconds=1.0,
            )
        ),
    )
    _assert_uniform_error(client.get("/api/v1/health"), 503, "SERVICE_UNAVAILABLE")
    _assert_uniform_error(client.get("/api/v1/health/ready"), 503, "SERVICE_UNAVAILABLE")
