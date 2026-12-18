"""Exercise the schema repair revision against a small SQLite legacy schema."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import runpy
import uuid

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_schema_repair_backfills_site_and_uploader_and_fails_stale_jobs():
    engine = create_engine("sqlite://")
    site_id = str(uuid.uuid4())
    company_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    inspection_id = str(uuid.uuid4())
    media_id = str(uuid.uuid4())
    old_job_id = str(uuid.uuid4())
    recent_job_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    old_started = (now - timedelta(hours=8)).isoformat()
    recent_started = (now - timedelta(minutes=10)).isoformat()

    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE companies (company_id CHAR(36) PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE sites (site_id CHAR(36) PRIMARY KEY, company_id CHAR(36))"
        )
        conn.exec_driver_sql("CREATE TABLE users (user_id CHAR(36) PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE password_reset_tokens (id CHAR(36) PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE policies (policy_id CHAR(36) PRIMARY KEY, company_id CHAR(36), site_id CHAR(36))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE inspections (inspection_id CHAR(36) PRIMARY KEY, site_id CHAR(36), user_id CHAR(36))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE media (media_id CHAR(36) PRIMARY KEY, site_id CHAR(36), inspection_id CHAR(36), uploaded_by CHAR(36))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE tracking_results (id CHAR(36) PRIMARY KEY, media_id CHAR(36), site_id CHAR(36))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE jobs (job_id CHAR(36) PRIMARY KEY, status VARCHAR(32), progress INTEGER, error TEXT, completed_at TIMESTAMP, started_at TIMESTAMP, created_at TIMESTAMP)"
        )
        conn.execute(
            text("INSERT INTO companies (company_id) VALUES (:company_id)"),
            {"company_id": company_id},
        )
        conn.execute(
            text("INSERT INTO sites (site_id, company_id) VALUES (:site_id, :company_id)"),
            {"site_id": site_id, "company_id": company_id},
        )
        conn.execute(text("INSERT INTO users (user_id) VALUES (:user_id)"), {"user_id": user_id})
        conn.execute(
            text("INSERT INTO inspections (inspection_id, site_id, user_id) VALUES (:id, :site, :user)"),
            {"id": inspection_id, "site": site_id, "user": user_id},
        )
        conn.execute(
            text("INSERT INTO media (media_id, site_id, inspection_id) VALUES (:id, NULL, :inspection)"),
            {"id": media_id, "inspection": inspection_id},
        )
        conn.execute(
            text("INSERT INTO tracking_results (id, media_id, site_id) VALUES (:id, :media, NULL)"),
            {"id": str(uuid.uuid4()), "media": media_id},
        )
        conn.execute(
            text("INSERT INTO policies (policy_id, company_id, site_id) VALUES (:id, NULL, :site)"),
            {"id": str(uuid.uuid4()), "site": site_id},
        )
        conn.execute(
            text("INSERT INTO jobs (job_id, status, progress, started_at, created_at) VALUES (:id, 'processing', 30, :started, :started)"),
            {"id": old_job_id, "started": old_started},
        )
        conn.execute(
            text("INSERT INTO jobs (job_id, status, progress, started_at, created_at) VALUES (:id, 'processing', 30, :started, :started)"),
            {"id": recent_job_id, "started": recent_started},
        )

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "a3b4c5d6e7f8_repair_job_and_site_ownership.py"
    )
    migration = runpy.run_path(str(migration_path))
    try:
        with engine.begin() as conn:
            context = MigrationContext.configure(conn)
            with Operations.context(context):
                migration["upgrade"]()

        with engine.connect() as conn:
            assert conn.execute(text("SELECT site_id FROM tracking_results")).scalar_one() == site_id
            assert conn.execute(text("SELECT uploaded_by FROM media")).scalar_one() == user_id
            assert conn.execute(text("SELECT company_id FROM policies")).scalar_one() == company_id
            assert "site_id" not in {col["name"] for col in inspect(conn).get_columns("policies")}
            assert conn.execute(
                text("SELECT status FROM jobs WHERE job_id=:id"), {"id": old_job_id}
            ).scalar_one() == "failed"
            assert conn.execute(
                text("SELECT status FROM jobs WHERE job_id=:id"), {"id": recent_job_id}
            ).scalar_one() == "processing"
            assert inspect(conn).has_table("password_reset_requests")
    finally:
        engine.dispose()
