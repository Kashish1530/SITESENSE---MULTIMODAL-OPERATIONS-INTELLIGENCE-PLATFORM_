from datetime import timedelta
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.endpoints import reports as reports_endpoint
from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.system import Report
from app.models.users_sites import Company, Site, User

REPORT_BYTES = b"%PDF-1.4 test report content"


@pytest.fixture
def report_download_env(tmp_path, monkeypatch):
    """Seed a site, inspection, report row, and users with differing access."""
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    password = hash_password("ReportDownloadTest123!")

    # Privileged users fail closed without a resolvable company: bind the
    # manager and main site to one shared company (same-company access).
    company = Company(name=f"Report Co {suffix}", code=f"RC{suffix[:6].upper()}")
    session.add(company)
    session.flush()

    site = Site(name=f"Report Site {suffix}", type="warehouse", company_id=company.id, active=True)
    other_site = Site(name=f"Other Site {suffix}", type="construction", active=True)
    session.add_all([site, other_site])
    session.flush()

    member = User(
        name="Report Member",
        email=f"report-member-{suffix}@sitesense.test",
        role="reviewer",
        company_id=company.id,
        password_hash=password,
    )
    outsider = User(
        name="Report Outsider",
        email=f"report-outsider-{suffix}@sitesense.test",
        role="reviewer",
        company_id=company.id,
        password_hash=password,
    )
    field_user = User(
        name="Report Field",
        email=f"report-field-{suffix}@sitesense.test",
        role="field",
        company_id=company.id,
        password_hash=password,
    )
    manager = User(
        name="Report Manager",
        email=f"report-manager-{suffix}@sitesense.test",
        role="manager",
        company_id=company.id,
        password_hash=password,
    )
    session.add_all([member, outsider, field_user, manager])
    session.flush()

    member.site_id = site.id
    field_user.site_id = site.id

    inspection = Inspection(
        site_id=site.id,
        user_id=member.id,
        status="completed",
        summary="Report download test inspection",
    )
    session.add(inspection)
    session.flush()

    reports_dir = tmp_path / "storage" / "reports"
    reports_dir.mkdir(parents=True)
    report_file = reports_dir / "agent-report.pdf"
    report_file.write_bytes(REPORT_BYTES)

    report = Report(
        inspection_id=inspection.id,
        generated_by=member.id,
        format="pdf",
        file_path=str(report_file),
    )
    session.add(report)
    session.commit()

    env = SimpleNamespace(
        tmp_path=tmp_path,
        site_id=site.id,
        other_site_id=other_site.id,
        inspection_id=inspection.id,
        report_id=report.id,
        report_file=report_file,
        member_id=member.id,
        member_email=member.email,
        outsider_id=outsider.id,
        outsider_email=outsider.email,
        field_id=field_user.id,
        field_email=field_user.email,
        manager_id=manager.id,
        manager_email=manager.email,
    )
    session.close()

    # Both the /api/v1/reports/files and /reports routes resolve reports here.
    monkeypatch.setattr(reports_endpoint, "_PROJECT_ROOT", tmp_path)

    yield env

    cleanup = SessionLocal()
    cleanup.query(Report).filter(Report.id == env.report_id).delete()
    cleanup.query(Inspection).filter(Inspection.id == env.inspection_id).delete()
    cleanup.query(User).filter(
        User.id.in_([env.member_id, env.outsider_id, env.field_id, env.manager_id])
    ).update({User.site_id: None}, synchronize_session=False)
    cleanup.query(Site).filter(Site.id.in_([env.site_id, env.other_site_id])).delete(
        synchronize_session=False
    )
    cleanup.query(User).filter(
        User.id.in_([env.member_id, env.outsider_id, env.field_id, env.manager_id])
    ).delete(synchronize_session=False)
    cleanup.commit()
    cleanup.close()


def _token(user_id, email, role="reviewer", expires_delta=None):
    return create_access_token(
        subject=user_id,
        email=email,
        role=role,
        expires_delta=expires_delta,
    )


def _url(route, env):
    if route == "api-files":
        return f"/api/v1/reports/files/{env.report_file.name}"
    if route == "root-files":
        return f"/reports/{env.report_file.name}"
    return f"/api/v1/reports/{env.report_id}/download"


ROUTES = ["api-files", "root-files", "report-id"]


def _create_report(env, stored_path, inspection_id=None):
    session: Session = SessionLocal()
    report = Report(
        inspection_id=inspection_id or env.inspection_id,
        generated_by=env.member_id,
        format="pdf",
        file_path=str(stored_path),
    )
    session.add(report)
    session.commit()
    report_id = report.id
    session.close()
    return report_id


def _delete_report(report_id):
    session: Session = SessionLocal()
    session.query(Report).filter(Report.id == report_id).delete()
    session.commit()
    session.close()


@pytest.mark.parametrize("route", ROUTES)
def test_report_download_routes_reject_missing_and_invalid_tokens(
    client: TestClient, route, report_download_env
):
    missing = client.get(_url(route, report_download_env))
    invalid = client.get(
        _url(route, report_download_env),
        headers={"Authorization": "Bearer not-a-valid-token"},
    )

    assert missing.status_code == 401
    assert invalid.status_code == 401


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("user_state", ["inactive", "expired"])
def test_report_download_routes_reject_inactive_and_stale_tokens(
    client: TestClient, route, user_state, report_download_env
):
    if user_state == "expired":
        token = _token(
            report_download_env.member_id,
            report_download_env.member_email,
            expires_delta=timedelta(seconds=-10),
        )
    else:
        token = _token(report_download_env.member_id, report_download_env.member_email)
        session: Session = SessionLocal()
        session.query(User).filter(User.id == report_download_env.member_id).update({"password_hash": None})
        session.commit()
        session.close()

    response = client.get(
        _url(route, report_download_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


@pytest.mark.parametrize("route", ROUTES)
def test_site_member_can_download_report_file(
    client: TestClient, route, report_download_env
):
    token = _token(report_download_env.member_id, report_download_env.member_email)

    response = client.get(
        _url(route, report_download_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.content == REPORT_BYTES


@pytest.mark.parametrize("route", ROUTES)
def test_query_string_token_unlocks_browser_downloads(
    client: TestClient, route, report_download_env
):
    token = _token(report_download_env.member_id, report_download_env.member_email)

    response = client.get(_url(route, report_download_env), params={"token": token})

    assert response.status_code == 200
    assert response.content == REPORT_BYTES


@pytest.mark.parametrize("route", ROUTES)
def test_field_user_denied_report_downloads(
    client: TestClient, route, report_download_env
):
    token = _token(
        report_download_env.field_id,
        report_download_env.field_email,
        role="field",
    )

    response = client.get(
        _url(route, report_download_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_report_id_download_enforces_site_authorization(
    client: TestClient, report_download_env
):
    token = _token(
        report_download_env.outsider_id, report_download_env.outsider_email
    )

    response = client.get(
        _url("report-id", report_download_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


def test_manager_can_download_report_from_own_company_site(
    client: TestClient, report_download_env
):
    token = _token(
        report_download_env.manager_id,
        report_download_env.manager_email,
        role="manager",
    )

    response = client.get(
        _url("report-id", report_download_env),
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.content == REPORT_BYTES


@pytest.mark.parametrize("route", ["api-files", "root-files"])
@pytest.mark.parametrize(
    "traversal",
    [
        "..%2Fsecret-report.pdf",
        "%2E%2E%2Fsecret-report.pdf",
        "..%5Csecret-report.pdf",
    ],
)
def test_agent_report_routes_block_path_traversal(
    client: TestClient, route, traversal, report_download_env
):
    # A file exists one level above the reports directory; traversal must not reach it.
    secret = report_download_env.tmp_path / "secret-report.pdf"
    secret.write_bytes(b"top secret")
    token = _token(report_download_env.member_id, report_download_env.member_email)

    prefix = "/api/v1/reports/files" if route == "api-files" else "/reports"
    response = client.get(
        f"{prefix}/{traversal}",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert b"top secret" not in response.content


@pytest.mark.parametrize("missing_field", ["inspection_id", "inspection_row"])
def test_report_download_fails_closed_without_inspection_authorization(
    client: TestClient, missing_field, report_download_env, monkeypatch
):
    token = _token(report_download_env.member_id, report_download_env.member_email)
    report_file = report_download_env.report_file

    if missing_field == "inspection_id":
        stub = SimpleNamespace(file_path=str(report_file))
    else:
        stub = SimpleNamespace(
            inspection_id=uuid.uuid4(), file_path=str(report_file)
        )

    monkeypatch.setattr(
        reports_endpoint.ReportService,
        "get_report",
        lambda db, requested_id: stub,
    )

    response = client.get(
        f"/api/v1/reports/{uuid.uuid4()}/download",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert REPORT_BYTES not in response.content


def test_agent_report_resolver_rejects_symlink_escape(
    client: TestClient, report_download_env
):
    reports_dir = report_download_env.report_file.parent
    secret = report_download_env.tmp_path / "outside-symlink-secret.pdf"
    secret.write_bytes(b"top secret symlink")
    link = reports_dir / "escape-link.pdf"

    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not permitted on this platform")

    token = _token(report_download_env.member_id, report_download_env.member_email)
    for url in (
        f"/api/v1/reports/files/{link.name}",
        f"/reports/{link.name}",
    ):
        response = client.get(url, headers={"Authorization": f"Bearer {token}"})

        assert response.status_code == 404
        assert b"top secret symlink" not in response.content


def test_report_id_download_rejects_path_outside_storage_root(
    client: TestClient, report_download_env
):
    secret = report_download_env.tmp_path / "outside-db-secret.pdf"
    secret.write_bytes(b"top secret db path")
    # Express the path with traversal segments that resolve outside approved roots.
    traversing_path = (
        report_download_env.report_file.parent / ".." / ".." / secret.name
    )
    report_id = _create_report(report_download_env, traversing_path)
    token = _token(report_download_env.member_id, report_download_env.member_email)

    try:
        response = client.get(
            f"/api/v1/reports/{report_id}/download",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 404
        assert b"top secret db path" not in response.content
    finally:
        _delete_report(report_id)


def test_report_inside_media_storage_root_downloads(
    client: TestClient, report_download_env
):
    media_reports = Path(get_settings().MEDIA_STORAGE_PATH).resolve() / "reports"
    media_reports.mkdir(parents=True, exist_ok=True)
    stored_file = media_reports / "stored-report.pdf"
    stored_file.write_bytes(REPORT_BYTES)
    report_id = _create_report(report_download_env, stored_file)
    token = _token(report_download_env.member_id, report_download_env.member_email)

    try:
        response = client.get(
            f"/api/v1/reports/{report_id}/download",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 200
        assert response.content == REPORT_BYTES
    finally:
        _delete_report(report_id)

