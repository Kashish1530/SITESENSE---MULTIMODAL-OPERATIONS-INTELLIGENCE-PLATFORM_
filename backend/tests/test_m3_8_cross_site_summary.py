"""Tests for Feature 3.8: Grounded Cross-Site Operations Summarisation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import uuid

from sqlalchemy import func

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.tools import registry
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User
from genai.summarisation.cross_site_summary import generate_cross_site_summary


def test_cross_site_summary_over_20_inspections_matches_direct_db_queries(client):
    """3.8 AC: Summary over latest 20 inspections matches independent DB figures and identifies worst-trending site."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    created_site_ids = []
    try:
        # Clean pre-existing inspections/findings inside test DB so latest 20 are deterministic
        db.query(Finding).delete()
        db.query(Inspection).delete()
        db.commit()

        # Privileged users fail closed without a resolvable company: bind
        # manager + all sites to one shared company (same-company scope).
        company = Company(name=f"CrossSite Co {suffix}", code=f"CS{suffix[:6].upper()}")
        db.add(company)
        db.flush()

        manager = User(
            email=f"mgr_38_{suffix}@sitesense.io",
            full_name="Cross Site Manager",
            role="manager",
            company_id=company.id,
            password_hash=hash_password("MgrPass@2026"),
        )
        field_user = User(
            email=f"fld_38_{suffix}@sitesense.io",
            full_name="Field User",
            role="field",
            password_hash=hash_password("FldPass@2026"),
        )
        site_alpha = Site(name=f"Alpha Hub {suffix}", type="warehouse", city="Austin", company_id=company.id)
        site_beta = Site(name=f"Beta Depot {suffix}", type="warehouse", city="Dallas", company_id=company.id)
        site_gamma = Site(name=f"Gamma Yard {suffix}", type="warehouse", city="Denver", company_id=company.id)
        db.add_all([manager, field_user, site_alpha, site_beta, site_gamma])
        db.flush()
        created_site_ids.extend([site_alpha.id, site_beta.id, site_gamma.id])

        rule_ppe_name = f"Hardhat Mandate {suffix}"
        rule_walkway_name = f"Walkway Clearance {suffix}"
        rule_ppe = Rule(
            name=rule_ppe_name,
            description="Workers must wear safety helmets in operational zones.",
            rule_type="ppe_presence",
            policy_ref="SHB-02",
            severity="high",
            parameters={},
        )
        rule_walkway = Rule(
            name=rule_walkway_name,
            description="Pedestrian walkways must remain clear.",
            rule_type="spatial_clear_zone",
            policy_ref="WHP-004",
            severity="medium",
            parameters={},
        )
        db.add_all([rule_ppe, rule_walkway])
        db.flush()

        base_t = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
        # Create 25 inspections (latest 20 will be analyzed):
        # First 5 (oldest, outside top 20) + next 20 across Alpha (improving), Beta (trending worse), Gamma (stable)
        for idx in range(25):
            ts = base_t + timedelta(hours=idx)
            mod = idx % 3
            if mod == 0:
                site = site_alpha
                # Alpha improves over time: fail earlier, pass recently
                statuses = ("fail", "fail") if idx < 15 else ("pass", "pass")
            elif mod == 1:
                site = site_beta
                # Beta trends worse over time: pass earlier, fail every rule recently
                statuses = ("pass", "pass") if idx < 15 else ("fail", "fail")
            else:
                site = site_gamma
                # Gamma mixed stable: 1 pass, 1 fail (with PPE rule failing)
                statuses = ("fail", "pass")

            insp = Inspection(
                site_id=site.id,
                user_id=manager.id,
                status="completed",
                created_at=ts,
            )
            db.add(insp)
            db.flush()

            db.add(
                Finding(
                    inspection_id=insp.id,
                    rule_id=rule_ppe.id,
                    title="PPE Headgear Check",
                    status=statuses[0],
                    severity="high",
                    reasoning="Verified hardhat compliance.",
                    evidence_ids=[],
                )
            )
            db.add(
                Finding(
                    inspection_id=insp.id,
                    rule_id=rule_walkway.id,
                    title="Walkway Clearance Check",
                    status=statuses[1],
                    severity="medium",
                    reasoning="Verified walkway clearance.",
                    evidence_ids=[],
                )
            )

        db.commit()
        mgr_headers = {
            "Authorization": f"Bearer {create_access_token(str(manager.id), manager.email, 'manager')}"
        }
        fld_headers = {
            "Authorization": f"Bearer {create_access_token(str(field_user.id), field_user.email, 'field')}"
        }

        # Independent direct DB ground-truth computation over latest 20 inspections
        latest_20 = (
            db.query(Inspection)
            .order_by(Inspection.created_at.desc())
            .limit(20)
            .all()
        )
        latest_20_ids = [row.id for row in latest_20]
        direct_total = (
            db.query(func.count(Finding.id))
            .filter(Finding.inspection_id.in_(latest_20_ids))
            .scalar()
        )
        direct_passed = (
            db.query(func.count(Finding.id))
            .filter(Finding.inspection_id.in_(latest_20_ids), Finding.status == "pass")
            .scalar()
        )
        direct_failed = (
            db.query(func.count(Finding.id))
            .filter(Finding.inspection_id.in_(latest_20_ids), Finding.status == "fail")
            .scalar()
        )
        direct_ppe_fails = (
            db.query(func.count(Finding.id))
            .filter(
                Finding.inspection_id.in_(latest_20_ids),
                Finding.rule_id == rule_ppe.id,
                Finding.status == "fail",
            )
            .scalar()
        )
    finally:
        db.close()

    # Field role is denied management cross-site view
    forbidden = client.get("/api/v1/reports/cross-site-summary?limit_inspections=20", headers=fld_headers)
    assert forbidden.status_code == 403

    # Manager retrieves grounded cross-site summary over 20 inspections
    resp = client.get("/api/v1/reports/cross-site-summary?limit_inspections=20", headers=mgr_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["inspections_analyzed"] == 20
    assert data["total_checks"] == direct_total == 40
    assert data["total_passed"] == direct_passed
    assert data["total_failed"] == direct_failed
    expected_pass_rate = f"{round((direct_passed / direct_total) * 100.0, 1)}%"
    assert data["overall_pass_rate"] == expected_pass_rate

    # Verify top failing rule and worst-trending site match empirical DB trends
    expected_top_rule = f"{rule_ppe_name} (SHB-02)"
    assert data["top_failing_rule"] == expected_top_rule
    assert data["rule_breakdown"][expected_top_rule] == direct_ppe_fails
    assert data["worst_trending_site"] == f"Beta Depot {suffix}"
    assert any(s["site_name"] == f"Beta Depot {suffix}" and s["trend_delta_pct"] > 0 for s in data["trending_worse_sites"])
    assert data["site_breakdown"][f"Alpha Hub {suffix}"]["trend_direction"] == "improving"
    assert data["site_breakdown"][f"Beta Depot {suffix}"]["trend_direction"] == "worsening"
    assert str(direct_passed) in data["summary_markdown"]
    assert f"Beta Depot {suffix}" in data["summary_markdown"]


def test_cross_site_agent_tool_registered_and_validates_args(monkeypatch):
    """3.8: Agent tool `summarize_cross_site` is registered and rejects out-of-range limits."""
    from agentic.security import ToolContext, reset_tool_context, set_tool_context

    assert "summarize_cross_site" in registry.list_tool_names()
    ctx_token = set_tool_context(ToolContext.create("test-admin", "admin", all_sites=True))
    try:
        bad = registry.execute("summarize_cross_site", {"limit_inspections": 0})
        assert bad["success"] is False

        import genai.summarisation.cross_site_summary as css_mod

        monkeypatch.setattr(
            css_mod,
            "generate_cross_site_summary",
            lambda limit_inspections=20: {"success": True, "inspections_analyzed": limit_inspections},
        )
        ok = registry.execute("summarize_cross_site", {"limit_inspections": 20})
        assert ok["success"] is True
        assert ok["result"]["inspections_analyzed"] == 20
    finally:
        reset_tool_context(ctx_token)


def test_standalone_generate_cross_site_summary_handles_missing_db_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    res = generate_cross_site_summary(20)
    assert res["success"] is False
