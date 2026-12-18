"""Tests for M1.7: Multi-Site Database Model, Site Ownership, and Lossless Migration."""

import json
import os
import tempfile
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.system import Report
from app.models.users_sites import Company, Site, User
from app.schemas.findings import FindingCreate
from app.schemas.reports import ReportGenerateRequest
from app.schemas.reviews import ReviewCreate
from app.services.detection_service import DetectionService
from app.services.finding_service import FindingService
from app.services.migration_service import MultiSiteMigrationService
from app.services.report_service import ReportService
from app.services.review_service import ReviewService
from app.services.site_service import SiteService
from app.services.storage_service import storage_service


def test_two_sites_store_and_isolate_all_site_owned_records(monkeypatch):
    """Verify two sites store inspections, media, detections, findings, reports & reviews in one shared DB with exact site_id and relationships."""
    session: Session = SessionLocal()
    created_paths = []
    try:
        suffix = uuid.uuid4().hex[:6]
        pw = hash_password("SiteSense@2026")
        company = Company(
            name=f"MultiSite Co {suffix}", code=f"MS{suffix.upper()}", is_active=True
        )
        session.add(company)
        session.flush()
        admin = User(
            name="MultiSite Admin",
            email=f"ms_admin_{suffix}@sitesense.io",
            role="admin",
            password_hash=pw,
            company_id=company.id,
            company_name=company.name,
        )
        sup_a = User(
            name="Supervisor A",
            email=f"ms_supa_{suffix}@sitesense.io",
            role="field",
            password_hash=pw,
            company_id=company.id,
            company_name=company.name,
        )
        site_a = Site(
            name=f"Site Alpha {suffix}",
            type="warehouse",
            location="North Bay",
            company_id=company.id,
            active=True,
        )
        site_b = Site(
            name=f"Site Beta {suffix}",
            type="construction",
            location="South Yard",
            company_id=company.id,
            active=True,
        )
        session.add_all([admin, sup_a, site_a, site_b])
        session.flush()
        sup_a.site_id = site_a.id

        insp_a = Inspection(site_id=site_a.id, user_id=sup_a.id, status="pending", summary="Alpha Audit")
        insp_b = Inspection(site_id=site_b.id, user_id=admin.id, status="pending", summary="Beta Audit")
        session.add_all([insp_a, insp_b])
        session.flush()

        for label, insp, site in [("alpha", insp_a, site_a), ("beta", insp_b, site_b)]:
            rel = f"uploads/ms_{label}_{suffix}.jpg"
            abs_p = str(storage_service.resolve_safe_path(rel))
            os.makedirs(os.path.dirname(abs_p), exist_ok=True)
            Image.new("RGB", (640, 480), color=(90, 90, 90)).save(abs_p, format="JPEG")
            created_paths.append(abs_p)
            session.add(
                Media(
                    inspection_id=insp.id,
                    site_id=site.id,
                    filename=f"{label}.jpg",
                    path=rel,
                    type="image",
                    mime_type="image/jpeg",
                    uploaded_by=admin.id,
                )
            )
        session.commit()

        media_a = session.query(Media).filter(Media.inspection_id == insp_a.id).first()
        media_b = session.query(Media).filter(Media.inspection_id == insp_b.id).first()

        # Mock YOLO inference so both sites create detections and findings cleanly
        monkeypatch.setattr(
            DetectionService,
            "run_inference_on_file",
            classmethod(
                lambda cls, *args, **kwargs: (
                    [
                        {
                            "class_id": 0,
                            "class_name": "person",
                            "confidence": 0.91,
                            "bbox": [100.0, 100.0, 220.0, 320.0],
                        }
                    ],
                    8.0,
                )
            ),
        )

        DetectionService.detect_media(session, media_a.id, admin, save_annotated=False)
        DetectionService.detect_media(session, media_b.id, admin, save_annotated=False)

        rule = session.query(Rule).first() or Rule(
            name=f"PPE Rule {suffix}",
            description="Mandatory helmet check",
            rule_type="required_object",
            parameters={"required": "safety_helmet"},
            policy_ref="PPE-001 · Head Protection",
            severity="high",
        )
        if rule.id is None:
            session.add(rule)
            session.flush()

        extra_finding_a = FindingService.create_finding(
            session,
            FindingCreate(
                inspection_id=insp_a.id,
                rule_id=rule.id,
                status="fail",
                evidence_ids=[str(media_a.id)],
                reasoning="Missing PPE at Alpha",
                severity="high",
            ),
            current_user=admin,
        )
        extra_finding_b = FindingService.create_finding(
            session,
            FindingCreate(
                inspection_id=insp_b.id,
                rule_id=rule.id,
                status="fail",
                evidence_ids=[str(media_b.id)],
                reasoning="Missing PPE at Beta",
                severity="high",
            ),
            current_user=admin,
        )

        report_a = ReportService.generate_report(
            session, admin, ReportGenerateRequest(inspection_id=insp_a.id, format="json")
        )
        report_b = ReportService.generate_report(
            session, admin, ReportGenerateRequest(inspection_id=insp_b.id, format="json")
        )
        created_paths.extend([report_a.file_path, report_b.file_path])

        rev_a = ReviewService.submit_review(
            session,
            admin,
            ReviewCreate(
                item_type="finding",
                item_id=extra_finding_a.id,
                inspection_id=insp_a.id,
                action="accepted",
                reviewer_notes="Verified Alpha",
            ),
        )
        rev_b = ReviewService.submit_review(
            session,
            admin,
            ReviewCreate(
                item_type="finding",
                item_id=extra_finding_b.id,
                inspection_id=insp_b.id,
                action="corrected",
                corrected_value={"status": "pass"},
                reviewer_notes="Verified Beta",
            ),
        )

        # Assert explicit site_id on every site-owned entity & relationship traversal
        session.expire_all()
        reloaded_a = session.query(Site).filter(Site.id == site_a.id).first()
        reloaded_b = session.query(Site).filter(Site.id == site_b.id).first()

        assert len(reloaded_a.inspections) == 1 and reloaded_a.inspections[0].id == insp_a.id
        assert len(reloaded_b.inspections) == 1 and reloaded_b.inspections[0].id == insp_b.id

        assert len(reloaded_a.media_items) == 1 and reloaded_a.media_items[0].site_id == site_a.id
        assert len(reloaded_b.media_items) == 1 and reloaded_b.media_items[0].site_id == site_b.id

        assert len(reloaded_a.detections) >= 1 and all(d.site_id == site_a.id for d in reloaded_a.detections)
        assert len(reloaded_b.detections) >= 1 and all(d.site_id == site_b.id for d in reloaded_b.detections)

        assert len(reloaded_a.findings) >= 1 and all(f.site_id == site_a.id for f in reloaded_a.findings)
        assert len(reloaded_b.findings) >= 1 and all(f.site_id == site_b.id for f in reloaded_b.findings)

        # Report generation may also persist per-detection agent reports for
        # the same inspection. Validate ownership and the requested report,
        # without assuming one report row per inspection.
        assert reloaded_a.reports
        assert all(report.site_id == site_a.id for report in reloaded_a.reports)
        assert any(report.id == report_a.id for report in reloaded_a.reports)
        assert reloaded_b.reports
        assert all(report.site_id == site_b.id for report in reloaded_b.reports)
        assert any(report.id == report_b.id for report in reloaded_b.reports)

        assert len(reloaded_a.reviews) == 1 and reloaded_a.reviews[0].site_id == site_a.id
        assert len(reloaded_b.reviews) == 1 and reloaded_b.reviews[0].site_id == site_b.id

        assert report_a.site_id == site_a.id
        assert report_b.site_id == site_b.id
        assert rev_a.site_id == site_a.id
        assert rev_b.site_id == site_b.id

        # Site-scoped service queries enforce separation
        sup_findings, _ = FindingService.list_findings(session, current_user=sup_a)
        assert all(f.site_id == site_a.id for f in sup_findings)
        rev_a_hist, _ = ReviewService.list_history(session, site_id=site_a.id)
        assert [r.id for r in rev_a_hist] == [rev_a.id]
    finally:
        for p in created_paths:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        session.close()


def test_in_place_migration_adds_and_backfills_site_ids_without_loss(tmp_path):
    """Simulate a pre-M1.7 DB lacking site_id on media, detections, findings, reports, reviews and verify lossless backfill."""
    db_path = tmp_path / "pre_m1_7.db"
    eng = create_engine(f"sqlite:///{db_path}")

    site_1 = str(uuid.uuid4())
    site_2 = str(uuid.uuid4())
    user_1 = str(uuid.uuid4())
    insp_1 = str(uuid.uuid4())
    insp_2 = str(uuid.uuid4())
    med_1 = str(uuid.uuid4())
    med_2 = str(uuid.uuid4())
    det_1 = str(uuid.uuid4())
    det_2 = str(uuid.uuid4())
    ext_1 = str(uuid.uuid4())
    find_1 = str(uuid.uuid4())
    find_2 = str(uuid.uuid4())
    rep_1 = str(uuid.uuid4())
    rep_2 = str(uuid.uuid4())
    rev_1 = str(uuid.uuid4())
    rev_2 = str(uuid.uuid4())
    rev_ext = str(uuid.uuid4())

    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE sites (site_id CHAR(36) PRIMARY KEY, name VARCHAR(255))"))
        conn.execute(text("CREATE TABLE users (user_id CHAR(36) PRIMARY KEY, email VARCHAR(255))"))
        conn.execute(text("CREATE TABLE inspections (inspection_id CHAR(36) PRIMARY KEY, site_id CHAR(36) NOT NULL)"))
        conn.execute(text("CREATE TABLE media (media_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36) NOT NULL)"))
        # Merged Detection PK column is detection_id (not id).
        conn.execute(text("CREATE TABLE detections (detection_id CHAR(36) PRIMARY KEY, media_id CHAR(36) NOT NULL)"))
        conn.execute(text("CREATE TABLE extractions (id CHAR(36) PRIMARY KEY, media_id CHAR(36) NOT NULL)"))
        conn.execute(text("CREATE TABLE findings (findings_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36) NOT NULL)"))
        conn.execute(text("CREATE TABLE reports (reports_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36) NOT NULL)"))
        conn.execute(text(
            "CREATE TABLE reviews (id CHAR(36) PRIMARY KEY, item_type VARCHAR(50), item_id CHAR(36), inspection_id CHAR(36))"
        ))

        conn.execute(text("INSERT INTO sites VALUES (:id, :n)"), [{"id": site_1, "n": "Site 1"}, {"id": site_2, "n": "Site 2"}])
        conn.execute(text("INSERT INTO users VALUES (:id, :e)"), {"id": user_1, "e": "u@test.io"})
        conn.execute(text("INSERT INTO inspections VALUES (:id, :s)"), [{"id": insp_1, "s": site_1}, {"id": insp_2, "s": site_2}])
        conn.execute(text("INSERT INTO media VALUES (:id, :i)"), [{"id": med_1, "i": insp_1}, {"id": med_2, "i": insp_2}])
        conn.execute(text("INSERT INTO detections VALUES (:id, :m)"), [{"id": det_1, "m": med_1}, {"id": det_2, "m": med_2}])
        conn.execute(text("INSERT INTO extractions VALUES (:id, :m)"), {"id": ext_1, "m": med_2})
        conn.execute(text("INSERT INTO findings VALUES (:id, :i)"), [{"id": find_1, "i": insp_1}, {"id": find_2, "i": insp_2}])
        conn.execute(text("INSERT INTO reports VALUES (:id, :i)"), [{"id": rep_1, "i": insp_1}, {"id": rep_2, "i": insp_2}])
        conn.execute(
            text("INSERT INTO reviews VALUES (:id, :t, :item, :i)"),
            [
                {"id": rev_1, "t": "finding", "item": find_1, "i": None},
                {"id": rev_2, "t": "detection", "item": det_2, "i": None},
                {"id": rev_ext, "t": "extraction", "item": ext_1, "i": None},
            ],
        )

    res = MultiSiteMigrationService.ensure_multi_site_schema_and_backfill(eng)
    assert set(res["added_columns"]) == {
        "sites.company_id",
        "users.is_active",
        "media.site_id",
        "detections.site_id",
        "findings.site_id",
        "reports.site_id",
        "reviews.site_id",
    }
    assert res["backfilled"]["media"] == 2
    assert res["backfilled"]["detections"] == 2
    assert res["backfilled"]["findings"] == 2
    assert res["backfilled"]["reports"] == 2
    assert res["backfilled"]["reviews"] == 3

    with eng.connect() as conn:
        assert conn.execute(text("SELECT site_id FROM detections WHERE detection_id = :d"), {"d": det_1}).scalar() == site_1
        assert conn.execute(text("SELECT site_id FROM detections WHERE detection_id = :d"), {"d": det_2}).scalar() == site_2
        assert conn.execute(text("SELECT site_id FROM findings WHERE findings_id = :f"), {"f": find_1}).scalar() == site_1
        assert conn.execute(text("SELECT site_id FROM reports WHERE reports_id = :r"), {"r": rep_2}).scalar() == site_2
        assert conn.execute(text("SELECT site_id FROM reviews WHERE id = :r"), {"r": rev_1}).scalar() == site_1
        assert conn.execute(text("SELECT site_id FROM reviews WHERE id = :r"), {"r": rev_2}).scalar() == site_2
        assert conn.execute(text("SELECT site_id FROM reviews WHERE id = :r"), {"r": rev_ext}).scalar() == site_2

    # Second run is a no-op (idempotent)
    res_again = MultiSiteMigrationService.ensure_multi_site_schema_and_backfill(eng)
    assert res_again["added_columns"] == []
    eng.dispose()


def _create_legacy_single_site_db(db_path: str, site_label: str) -> str:
    url = f"sqlite:///{db_path}"
    eng = create_engine(url)
    user_id = str(uuid.uuid4())
    rule_id = str(uuid.uuid4())
    insp_id = str(uuid.uuid4())
    media_id = str(uuid.uuid4())
    det_id = str(uuid.uuid4())
    find_id = str(uuid.uuid4())
    rep_id = str(uuid.uuid4())
    rev_id = str(uuid.uuid4())

    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE users (user_id CHAR(36) PRIMARY KEY, email VARCHAR(255), full_name VARCHAR(255), role VARCHAR(50), password_hash VARCHAR(255))"
        ))
        conn.execute(text(
            "CREATE TABLE rules (rules_id CHAR(36) PRIMARY KEY, rule_name VARCHAR(255), rule_type VARCHAR(50), policy_reference VARCHAR(255), severity VARCHAR(50))"
        ))
        # Single-site legacy setup: tables lack site_id entirely (except implicit ownership of this DB)
        conn.execute(text(
            "CREATE TABLE inspections (inspection_id CHAR(36) PRIMARY KEY, user_id CHAR(36), status VARCHAR(50), summary TEXT, created_at VARCHAR(64))"
        ))
        conn.execute(text(
            "CREATE TABLE media (media_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36), file_name VARCHAR(255), file_path TEXT, media_type VARCHAR(50), uploaded_by CHAR(36), created_at VARCHAR(64))"
        ))
        conn.execute(text(
            "CREATE TABLE detections (id CHAR(36) PRIMARY KEY, media_id CHAR(36), class_name VARCHAR(100), bbox TEXT, confidence FLOAT, zone VARCHAR(100), created_at VARCHAR(64))"
        ))
        conn.execute(text(
            "CREATE TABLE findings (findings_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36), rule_id CHAR(36), media_id CHAR(36), status VARCHAR(50), severity VARCHAR(50), description TEXT, evidence_reference TEXT, created_at VARCHAR(64))"
        ))
        conn.execute(text(
            "CREATE TABLE reports (reports_id CHAR(36) PRIMARY KEY, inspection_id CHAR(36), generated_by CHAR(36), report_type VARCHAR(20), file_path TEXT, status VARCHAR(50), created_at VARCHAR(64))"
        ))
        conn.execute(text(
            "CREATE TABLE reviews (id CHAR(36) PRIMARY KEY, item_type VARCHAR(50), item_id CHAR(36), inspection_id CHAR(36), original_value TEXT, corrected_value TEXT, action VARCHAR(50), reviewer_id CHAR(36), reviewer_notes TEXT, created_at VARCHAR(64))"
        ))

        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            text("INSERT INTO users VALUES (:id, :email, :name, 'field', 'hash')"),
            {"id": user_id, "email": f"{site_label.lower()}_{uuid.uuid4().hex[:4]}@legacy.io", "name": f"{site_label} User"},
        )
        conn.execute(
            text("INSERT INTO rules VALUES (:id, 'Legacy Clear Walkway', 'clear_zone', 'WHP-004 Walkway Clearance', 'high')"),
            {"id": rule_id},
        )
        conn.execute(
            text("INSERT INTO inspections VALUES (:id, :u, 'completed', :sum, :dt)"),
            {"id": insp_id, "u": user_id, "sum": f"{site_label} Inspection", "dt": now_iso},
        )
        conn.execute(
            text("INSERT INTO media VALUES (:id, :i, :fn, :fp, 'image', :u, :dt)"),
            {"id": media_id, "i": insp_id, "fn": f"{site_label}.jpg", "fp": f"uploads/{site_label}.jpg", "u": user_id, "dt": now_iso},
        )
        conn.execute(
            text("INSERT INTO detections VALUES (:id, :m, 'pallet', :bbox, 0.92, 'Walkway', :dt)"),
            {"id": det_id, "m": media_id, "bbox": json.dumps([10, 10, 80, 80]), "dt": now_iso},
        )
        conn.execute(
            text("INSERT INTO findings VALUES (:id, :i, :r, :m, 'fail', 'high', :desc, :ev, :dt)"),
            {
                "id": find_id,
                "i": insp_id,
                "r": rule_id,
                "m": media_id,
                "desc": f"{site_label} blockage",
                "ev": json.dumps([det_id]),
                "dt": now_iso,
            },
        )
        conn.execute(
            text("INSERT INTO reports VALUES (:id, :i, :u, 'pdf', :fp, 'completed', :dt)"),
            {"id": rep_id, "i": insp_id, "u": user_id, "fp": f"reports/{site_label}.pdf", "dt": now_iso},
        )
        conn.execute(
            text("INSERT INTO reviews VALUES (:id, 'finding', :item, :i, :orig, NULL, 'accepted', :u, :notes, :dt)"),
            {
                "id": rev_id,
                "item": find_id,
                "i": insp_id,
                "orig": json.dumps({"status": "fail"}),
                "u": user_id,
                "notes": f"{site_label} reviewed",
                "dt": now_iso,
            },
        )
    eng.dispose()
    return url


def test_consolidate_two_legacy_single_site_dbs_into_shared_db(tmp_path):
    """Migrate two legacy one-DB-per-site databases into the shared DB with zero loss and preserved relationships."""
    db1_url = _create_legacy_single_site_db(str(tmp_path / "site_east.db"), "EastDepot")
    db2_url = _create_legacy_single_site_db(str(tmp_path / "site_west.db"), "WestPlant")

    session: Session = SessionLocal()
    try:
        res1 = MultiSiteMigrationService.migrate_legacy_site_database(
            db1_url, session, default_site_name="East Legacy Depot"
        )
        res2 = MultiSiteMigrationService.migrate_legacy_site_database(
            db2_url, session, default_site_name="West Legacy Plant"
        )

        sid1 = uuid.UUID(res1["target_site_id"])
        sid2 = uuid.UUID(res2["target_site_id"])
        assert sid1 != sid2

        for res in (res1, res2):
            counts = res["migrated_counts"]
            assert counts["sites"] == 1
            assert counts["inspections"] == 1
            assert counts["media"] == 1
            assert counts["detections"] == 1
            assert counts["findings"] == 1
            assert counts["reports"] == 1
            assert counts["reviews"] == 1

        # Verify every record kept exact site ownership & relationships across both sites
        for sid, label in [(sid1, "EastDepot"), (sid2, "WestPlant")]:
            site = session.query(Site).filter(Site.id == sid).first()
            assert site is not None
            assert len(site.inspections) == 1
            assert site.inspections[0].summary == f"{label} Inspection"
            assert len(site.media_items) == 1 and site.media_items[0].inspection_id == site.inspections[0].id
            assert len(site.detections) == 1 and site.detections[0].media_id == site.media_items[0].id
            assert len(site.findings) == 1 and site.findings[0].inspection_id == site.inspections[0].id
            assert len(site.reports) == 1 and site.reports[0].inspection_id == site.inspections[0].id
            assert len(site.reviews) == 1 and site.reviews[0].inspection_id == site.inspections[0].id
    finally:
        session.close()


def test_five_companies_three_sites_hierarchy_and_cross_site_reporting():
    """Verify 5 companies x 3 sites (15 sites), site-level isolation, and authorized cross-site analysis."""
    session: Session = SessionLocal()
    try:
        # Cross-company reporting requires a super_admin (a company admin is
        # legitimately scoped to a single company under tenant isolation).
        admin = session.query(User).filter(User.role == "super_admin").first()
        if not admin:
            admin = User(
                name="Hierarchy Admin",
                email=f"hier_admin_{uuid.uuid4().hex[:6]}@sitesense.io",
                role="super_admin",
                password_hash=hash_password("SiteSense@2026"),
            )
            session.add(admin)
            session.commit()

        seed_res = MultiSiteMigrationService.seed_multi_company_hierarchy(
            session, create_sample_records=True
        )
        assert seed_res["companies_total"] >= 5
        assert seed_res["sites_total"] >= 15

        # Scope to the seeded topology: other tests share this DB and may
        # legitimately have created their own companies.
        seeded_codes = {"APEX", "SKYLINE", "VANGUARD", "METRO", "CFD"}
        companies = (
            session.query(Company)
            .filter(Company.code.in_(seeded_codes))
            .order_by(Company.code)
            .all()
        )
        assert len(companies) == 5

        all_seeded_sites = []
        for comp in companies:
            assert comp.industry in {"construction", "warehouse"}
            assert len(comp.sites) == 3, f"{comp.name} expected 3 sites, got {len(comp.sites)}"
            for site in comp.sites:
                all_seeded_sites.append(site)
                assert site.type in {"construction", "warehouse"}
                assert site.company_id == comp.id
                assert len(site.inspections) >= 1
                assert len(site.media_items) >= 1
                assert len(site.detections) >= 1
                assert len(site.findings) >= 1
                assert len(site.reports) >= 1
                assert len(site.reviews) >= 1
                assert all(d.site_id == site.id for d in site.detections)
                assert all(f.site_id == site.id for f in site.findings)
                assert all(r.site_id == site.id for r in site.reports)
                assert all(rv.site_id == site.id for rv in site.reviews)

        assert len(all_seeded_sites) == 15

        # Field operator at Apex Site 1 sees ONLY Apex Site 1 data (strict site separation)
        apex_op = session.query(User).filter(User.email == "inspector_apex_s1@sitesense.io").first()
        assert apex_op is not None
        op_sites, op_site_total = SiteService.list_sites(session, apex_op)
        assert op_site_total == 1
        assert op_sites[0].id == apex_op.site_id

        op_findings, _ = FindingService.list_findings(session, current_user=apex_op)
        assert len(op_findings) >= 1
        assert all(f.site_id == apex_op.site_id for f in op_findings)

        op_reports, _ = ReportService.list_reports(session, current_user=apex_op)
        assert len(op_reports) >= 1
        assert all(r.site_id == apex_op.site_id for r in op_reports)

        # Admin sees cross-site reporting spanning multiple sites without losing per-site breakdown
        cross_summary = ReportService.get_cross_site_summary(
            session, current_user=admin, limit_inspections=50
        )
        assert cross_summary.success is True
        assert cross_summary.inspections_analyzed >= 15
        assert len(cross_summary.site_breakdown) >= 5
    finally:
        session.close()
