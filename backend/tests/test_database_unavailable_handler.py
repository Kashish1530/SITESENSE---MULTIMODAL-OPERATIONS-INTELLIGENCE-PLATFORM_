from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.handlers import register_exception_handlers


def _make_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom-db")
    def boom_db():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    return app


def test_database_connection_error_returns_503():
    client = TestClient(_make_app(), raise_server_exceptions=False)

    response = client.get("/boom-db")

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "DATABASE_UNAVAILABLE"
    assert "unavailable" in body["error"]["message"].lower()
    assert body["error"]["detail"] is None
