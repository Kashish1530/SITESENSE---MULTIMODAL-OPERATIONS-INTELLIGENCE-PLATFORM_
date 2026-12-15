"""Tests for Feature 6.7: Cross-Site Management Dashboard matching direct DB queries."""

from datetime import datetime, timedelta
from pathlib import Path
import sys
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Company, Site, User


def test_management_dashboard_matches_direct_database_queries_with_filters(client: TestClient):
    """AC: Dashboard figures match direct SQL queries across all sites and with site/date filters."""
    db = SessionLocal()
    try:
        # Clean prior test records so independent SQL checks isolate seeded dashboard dataset deterministically
        # Use a dedicated date window (2025-09-01 .. 2025-10-31) AND check unfiltered DB totals via SQL too.
        oct_dt = datetime(2025, 10, 12, 10, 0, 0)
        sep_dt = datetime(2025, 9, 15, 9, 0, 0)

        _suffix = uuid.uuid4().hex[:6]
        company = Company(id=uuid.uuid4(), name=f"Dashboard Co {_suffix}", code=f"DASH{_suffix.upper()}")
        mgr = User(
            email=f"dash_mgr_{_suffix}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Dashboard Manager",
            role="manager",
            company_id=company.id,
        )
        fld = User(
            email=f"dash_fld_{_suffix}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Dashboard Field",
            role="field",
            company_id=company.id,
        )
        s_north = Site(name="Risky North Plant", type="manufacturing", location="North Wing", company_id=company.id)
        s_south = Site(name="Steady South Depot", type="warehouse", location="South Wing", company_id=company.id)

        r_ppe = Rule(
            name="Helmet Mandatory",
            description="Wear hard hat",
            rule_type="ppe",
            parameters={"req": ["helmet"]},
            policy_ref="WHP-003",
            severity="high",
        )
        r_exit = Rule(
            name="Clear Emergency Exit",
            description="Keep exit clear",
            rule_type="clearance",
            parameters={"min_m": 1.2},
            policy_ref="WHP-004",
            severity="critical",
        )
        db.add(company)
        db.flush()
        db.add_all([mgr, fld, s_north, s_south, r_ppe, r_exit])
        db.flush()

        # North inspections: 2 completed in Oct (both failed), 1 completed in Sep (passed)
        i_n1 = Inspection(site_id=s_north.id, user_id=fld.id, status="completed", pass_rate=50.0, created_at=oct_dt)
        i_n2 = Inspection(site_id=s_north.id, user_id=fld.id, status="completed", pass_rate=0.0, created_at=oct_dt + timedelta(days=2))
        i_n3 = Inspection(site_id=s_north.id, user_id=fld.id, status="completed", pass_rate=100.0, created_at=sep_dt)
        # South inspection: 1 completed in Oct (passed), 1 pending (overdue) in Sep
        i_s1 = Inspection(site_id=s_south.id, user_id=fld.id, status="completed", pass_rate=100.0, created_at=oct_dt + timedelta(days=3))
        i_s2 = Inspection(site_id=s_south.id, user_id=fld.id, status="pending", created_at=sep_dt)
        db.add_all([i_n1, i_n2, i_n3, i_s1, i_s2])
        db.flush()

        m_n1 = Media(inspection_id=i_n1.id, site_id=s_north.id, type="doc", path="dash/n1.jpg", filename="n1.jpg", created_at=oct_dt)
        m_s1 = Media(inspection_id=i_s1.id, site_id=s_south.id, type="image", path="dash/s1.jpg", filename="s1.jpg", created_at=oct_dt)
        db.add_all([m_n1, m_s1])
        db.flush()

        # Pending review items created in Oct window
        ext_pending = Extraction(
            media_id=m_n1.id,
            field_name="permit_id",
            value="PRM-404",
            confidence=0.58,
            status="pending_review",
            created_at=oct_dt,
        )
        det_low = Detection(
            media_id=m_s1.id,
            class_name="pallet",
            bbox=[1.0, 2.0, 30.0, 40.0],
            confidence=0.51,
            created_at=oct_dt,
        )
        db.add_all([ext_pending, det_low])

        # Findings: Helmet failed 2x, Exit failed 1x, Passed 2x
        ev = [str(uuid.uuid4())]
        f_list = [
            Finding(inspection_id=i_n1.id, rule_id=r_ppe.id, status="fail", evidence_ids=ev, reasoning="No helmet", severity="high", created_at=oct_dt),
            Finding(inspection_id=i_n1.id, rule_id=r_exit.id, status="fail", evidence_ids=ev, reasoning="Blocked exit", severity="critical", created_at=oct_dt),
            Finding(inspection_id=i_n2.id, rule_id=r_ppe.id, status="fail", evidence_ids=ev, reasoning="No helmet 2", severity="high", created_at=oct_dt),
            Finding(inspection_id=i_n3.id, rule_id=r_ppe.id, status="pass", evidence_ids=ev, reasoning="Compliant", severity="low", created_at=sep_dt),
            Finding(inspection_id=i_s1.id, rule_id=r_ppe.id, status="pass", evidence_ids=ev, reasoning="Compliant", severity="low", created_at=oct_dt),
        ]
        db.add_all(f_list)
        db.flush()

        db.add(Ticket(finding_id=f_list[0].id, inspection_id=i_n1.id, title="Fix PPE", status="proposed"))
        db.commit()

        mgr_hdrs = {"Authorization": f"Bearer {create_access_token(str(mgr.id), mgr.email, 'manager')}"}
        fld_hdrs = {"Authorization": f"Bearer {create_access_token(str(fld.id), fld.email, 'field')}"}
        north_id = str(s_north.id)
        south_id = str(s_south.id)
    finally:
        db.close()

    # 1. RBAC: Field role cannot access management dashboard
    assert client.get("/api/v1/admin/dashboard", headers=fld_hdrs).status_code == 403

    # 2. Query dashboard for Sep..Oct 2025 across all sites and compare against direct SQL queries
    dash_res = client.get(
        "/api/v1/admin/dashboard?from_date=2025-09-01&to_date=2025-10-31",
        headers=mgr_hdrs,
    )
    assert dash_res.status_code == 200
    d = dash_res.json()

    verify_db = SessionLocal()
    try:
        sql_total = verify_db.execute(
            text("SELECT COUNT(*) FROM inspections WHERE created_at >= '2025-09-01' AND created_at <= '2025-10-31 23:59:59'")
        ).scalar()
        sql_completed = verify_db.execute(
            text("SELECT COUNT(*) FROM inspections WHERE status = 'completed' AND created_at >= '2025-09-01' AND created_at <= '2025-10-31 23:59:59'")
        ).scalar()
        sql_failed_findings = verify_db.execute(
            text("""
                SELECT r.rule_name, COUNT(*) AS cnt
                FROM findings f
                JOIN rules r ON r.rules_id = f.rule_id
                JOIN inspections i ON i.inspection_id = f.inspection_id
                WHERE f.status = 'fail'
                  AND i.created_at >= '2025-09-01' AND i.created_at <= '2025-10-31 23:59:59'
                GROUP BY r.rule_name
                ORDER BY cnt DESC, r.rule_name ASC
            """)
        ).fetchall()
    finally:
        verify_db.close()

    assert d["total"] == sql_total == 5
    assert d["completed"] == sql_completed == 4
    assert d["passed"] == 2
    assert d["failed"] == 2
    assert d["pass_rate"] == 50.0
    assert d["failure_rate"] == 50.0
    assert d["overdue"] == 1
    assert d["pending_reviews"] == 2
    assert [(r["rule_name"], r["count"]) for r in d["failed_rules"]] == [(row[0], row[1]) for row in sql_failed_findings]
    assert d["failed_rules"][0]["rule_name"] == "Helmet Mandatory"
    assert d["failed_rules"][0]["count"] == 2
    assert [t["month"] for t in d["trend"]] == ["2025-09", "2025-10"]
    assert d["trend"][0]["created"] == 2 and d["trend"][0]["completed"] == 1
    assert d["trend"][1]["created"] == 3 and d["trend"][1]["completed"] == 3
    # Risky North Plant must rank #1 above Steady South Depot
    assert d["site_risks"][0]["site_id"] == north_id
    assert d["site_risks"][1]["site_id"] == south_id
    assert d["site_risks"][0]["score"] > d["site_risks"][1]["score"]

    # 3. Filter by site_id + narrow Oct date range -> matches North Oct DB slice directly
    north_oct = client.get(
        f"/api/v1/admin/dashboard?site_id={north_id}&from_date=2025-10-01&to_date=2025-10-31",
        headers=mgr_hdrs,
    )
    assert north_oct.status_code == 200
    no_d = north_oct.json()
    assert no_d["total"] == 2
    assert no_d["completed"] == 2
    assert no_d["failed"] == 2
    assert no_d["passed"] == 0
    assert no_d["pass_rate"] == 0.0
    assert no_d["failure_rate"] == 100.0
    assert no_d["pending_reviews"] == 1
    assert len(no_d["site_risks"]) == 1
    assert no_d["site_risks"][0]["site_id"] == north_id
