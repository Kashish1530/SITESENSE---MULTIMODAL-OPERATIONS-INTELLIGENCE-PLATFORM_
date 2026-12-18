"""Tests for Feature 5.2: Authentication, 4-Role RBAC Matrix, and Site-Scoped Access Control."""

import io
import uuid
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import Site, User


def _login(client: TestClient, email: str, password: str = "SiteSense@2026") -> dict:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_four_role_rbac_and_site_scoping_enforced_at_api(client: TestClient, tmp_path):
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        pw_hash = hash_password("SiteSense@2026")

        admin = User(name="R52 Admin", email=f"r52_admin_{suffix}@sitesense.io", role="admin", password_hash=pw_hash)
        manager = User(name="R52 Manager", email=f"r52_mgr_{suffix}@sitesense.io", role="manager", password_hash=pw_hash)
        reviewer = User(name="R52 Reviewer", email=f"r52_rev_{suffix}@sitesense.io", role="reviewer", password_hash=pw_hash)
        field_a = User(name="R52 Field A", email=f"r52_fielda_{suffix}@sitesense.io", role="field", password_hash=pw_hash)

        site_a = Site(name=f"Site Alpha {suffix}", type="warehouse", location="North Wing")
        site_b = Site(name=f"Site Beta {suffix}", type="warehouse", location="South Wing")
        db.add_all([admin, manager, reviewer, field_a, site_a, site_b])
        db.flush()

        field_a.site_id = site_a.id
        reviewer.site_id = site_a.id

        rule = Rule(
            name=f"Helmet Rule {suffix}",
            description="Helmets required",
            rule_type="required_object",
            parameters={"required": ["helmet"]},
            policy_ref="WHP-003",
            severity="high",
        )
        db.add(rule)
        db.flush()

        insp_a = Inspection(site_id=site_a.id, user_id=field_a.id, status="completed")
        insp_b = Inspection(site_id=site_b.id, user_id=admin.id, status="completed")
        db.add_all([insp_a, insp_b])
        db.flush()

        finding_a = Finding(
            inspection_id=insp_a.id,
            rule_id=rule.id,
            status="pass",
            severity="low",
            evidence_ids=["det-a"],
        )
        finding_b = Finding(
            inspection_id=insp_b.id,
            rule_id=rule.id,
            status="fail",
            severity="high",
            evidence_ids=["det-b"],
        )
        db.add_all([finding_a, finding_b])
        db.flush()

        rep_a_path = tmp_path / f"rep_a_{suffix}.json"
        rep_b_path = tmp_path / f"rep_b_{suffix}.json"
        rep_a_path.write_text('{"site":"A"}', encoding="utf-8")
        rep_b_path.write_text('{"site":"B"}', encoding="utf-8")

        report_a = Report(
            inspection_id=insp_a.id,
            format="json",
            file_path=str(rep_a_path),
            file_size_bytes=12,
            summary="Site A Report",
            generated_by=manager.id,
        )
        report_b = Report(
            inspection_id=insp_b.id,
            format="json",
            file_path=str(rep_b_path),
            file_size_bytes=12,
            summary="Site B Report",
            generated_by=manager.id,
        )
        db.add_all([report_a, report_b])
        db.commit()

        ids = {
            "site_a": str(site_a.id),
            "site_b": str(site_b.id),
            "rule_id": str(rule.id),
            "insp_a": str(insp_a.id),
            "insp_b": str(insp_b.id),
            "finding_a": str(finding_a.id),
            "finding_b": str(finding_b.id),
            "report_a": str(report_a.id),
            "report_b": str(report_b.id),
        }
        emails = {
            "admin": admin.email,
            "manager": manager.email,
            "reviewer": reviewer.email,
            "field": field_a.email,
        }
    finally:
        db.close()

    admin_hdr = _login(client, emails["admin"])
    mgr_hdr = _login(client, emails["manager"])
    rev_hdr = _login(client, emails["reviewer"])
    field_hdr = _login(client, emails["field"])

    # 1. Unauthenticated requests are rejected (401)
    assert client.post(
        "/api/v1/media/detect-direct",
        files={"file": ("bay.jpg", io.BytesIO(b"fake"), "image/jpeg")},
    ).status_code == 401
    assert client.get("/api/v1/reports/files/nonexistent.pdf").status_code == 401
    assert client.get("/reports/nonexistent.pdf").status_code == 401

    # 2. Field user is refused ALL manager-only, reviewer-only, and admin-only endpoints (403)
    manager_or_reviewer_or_admin_calls = [
        ("get", "/api/v1/auth/rbac-test/manager-only", None),
        ("get", "/api/v1/auth/rbac-test/admin-only", None),
        ("get", "/api/v1/admin/stats", None),
        ("get", "/api/v1/admin/users", None),
        ("get", "/api/v1/rules", None),
        ("get", "/api/v1/tickets", None),
        ("post", "/api/v1/tickets", {"finding_id": ids["finding_a"], "description": "Fix PPE issue"}),
        ("post", "/api/v1/reports/generate", {"inspection_id": ids["insp_a"], "format": "json"}),
        ("patch", f"/api/v1/findings/{ids['finding_a']}", {"status": "review"}),
        ("get", "/api/v1/reviews/queue", None),
        ("post", "/api/v1/sites", {"name": "Unauthorized Site", "type": "warehouse", "location": "X"}),
        ("post", "/api/v1/zones", {"site_id": ids["site_a"], "zone_name": "Z1", "polygon": [[0, 0], [1, 0], [1, 1]], "target_classes": ["pallet"]}),
        ("delete", f"/api/v1/inspections/{ids['insp_a']}", None),
    ]
    for method, url, payload in manager_or_reviewer_or_admin_calls:
        res = getattr(client, method)(url, headers=field_hdr, **({"json": payload} if payload is not None else {}))
        assert res.status_code == 403, f"Expected 403 for field on {method.upper()} {url}, got {res.status_code}"
        assert res.json()["error"]["code"] == "FORBIDDEN"

    # 3. Reviewer can access review queue, but is refused manager-only and admin-only endpoints
    assert client.get("/api/v1/reviews/queue", headers=rev_hdr).status_code == 200
    for method, url in [
        ("get", "/api/v1/auth/rbac-test/manager-only"),
        ("get", "/api/v1/admin/stats"),
        ("get", "/api/v1/rules"),
        ("get", "/api/v1/tickets"),
        ("get", "/api/v1/admin/users"),
    ]:
        res = getattr(client, method)(url, headers=rev_hdr)
        assert res.status_code == 403, f"Expected 403 for reviewer on {method.upper()} {url}, got {res.status_code}"

    # Reviewers can read and download reports for their assigned sites.
    assert client.get(f"/api/v1/reports/{ids['report_a']}", headers=rev_hdr).status_code == 200
    # The fixture artifact is outside the configured download roots, so the
    # authorized request reaches artifact lookup and returns 404 (not 403).
    assert client.get(f"/api/v1/reports/{ids['report_a']}/download", headers=rev_hdr).status_code == 404
    reviewer_reports = client.get("/api/v1/reports", headers=rev_hdr)
    assert reviewer_reports.status_code == 200
    reviewer_report_ids = {item["id"] for item in reviewer_reports.json()["items"]}
    assert ids["report_a"] in reviewer_report_ids and ids["report_b"] not in reviewer_report_ids

    # 4. Manager can access manager endpoints, but is refused admin-only endpoints
    assert client.get("/api/v1/admin/stats", headers=mgr_hdr).status_code == 200
    assert client.get("/api/v1/rules", headers=mgr_hdr).status_code == 200
    assert client.get("/api/v1/tickets", headers=mgr_hdr).status_code == 200
    assert client.get("/api/v1/reviews/queue", headers=mgr_hdr).status_code == 200
    for method, url, payload in [
        ("get", "/api/v1/admin/users", None),
        ("post", "/api/v1/sites", {"name": "Mgr Blocked Site", "type": "warehouse", "location": "X"}),
        ("delete", f"/api/v1/inspections/{ids['insp_a']}", None),
    ]:
        res = getattr(client, method)(url, headers=mgr_hdr, **({"json": payload} if payload is not None else {}))
        assert res.status_code == 403, f"Expected 403 for manager on {method.upper()} {url}, got {res.status_code}"

    # 5. Admin succeeds on admin-only endpoints
    assert client.get("/api/v1/admin/users", headers=admin_hdr).status_code == 200
    assert client.get("/api/v1/auth/rbac-test/admin-only", headers=admin_hdr).status_code == 200

    # 6. Site-scoped access control for Field user across findings, reports, and zones
    assert client.get(f"/api/v1/zones?site_id={ids['site_a']}", headers=field_hdr).status_code == 200
    assert client.get(f"/api/v1/zones?site_id={ids['site_b']}", headers=field_hdr).status_code == 403

    assert client.get(f"/api/v1/findings/{ids['finding_a']}", headers=field_hdr).status_code == 200
    assert client.get(f"/api/v1/findings/{ids['finding_b']}", headers=field_hdr).status_code == 403
    assert client.post(
        "/api/v1/findings",
        headers=field_hdr,
        json={"inspection_id": ids["insp_b"], "rule_id": ids["rule_id"], "status": "fail", "severity": "high"},
    ).status_code == 403

    list_f = client.get("/api/v1/findings", headers=field_hdr)
    assert list_f.status_code == 200
    f_ids = {item["id"] for item in list_f.json()["items"]}
    assert ids["finding_a"] in f_ids and ids["finding_b"] not in f_ids

    assert client.get(f"/api/v1/reports/{ids['report_a']}", headers=field_hdr).status_code == 403
    assert client.get(f"/api/v1/reports/{ids['report_b']}", headers=field_hdr).status_code == 403
    assert client.get(f"/api/v1/reports/{ids['report_a']}/download", headers=field_hdr).status_code == 403
    assert client.get(f"/api/v1/reports/{ids['report_b']}/download", headers=field_hdr).status_code == 403

    list_r = client.get("/api/v1/reports", headers=field_hdr)
    assert list_r.status_code == 403
