"""M3.7 Inspection report generation (DB-grounded claims + PDF export) tests."""

import json
from pathlib import Path
import uuid

import fitz  # PyMuPDF

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Ticket
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Company, Site, User


def test_inspection_report_pdf_and_json_grounded_in_db_with_linked_evidence(client):
    """Report reflects DB summary, per-rule results, failures with linked evidence, extractions, and actions without ungrounded claims."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        # Bind manager + site to one company (privileged fail-closed scope).
        company = Company(name=f"Report Co {suffix}", code=f"IR{suffix[:6].upper()}")
        db.add(company)
        db.flush()

        site = Site(
            name=f"Chemical Bay Facility {suffix}",
            type="warehouse",
            city="Houston",
            company_id=company.id,
        )
        manager = User(
            email=f"rep_mgr_{suffix}@sitesense.io",
            full_name="Report Manager",
            role="manager",
            company_id=company.id,
            password_hash=hash_password("ManagerPass@2026"),
        )
        db.add_all([site, manager])
        db.flush()

        inspection = Inspection(
            site_id=site.id,
            user_id=manager.id,
            status="completed",
            pass_rate=50.0,
        )
        db.add(inspection)
        db.flush()

        photo_media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="image",
            filename=f"spill_bay_{suffix}.jpg",
            file_path=f"inspections/{inspection.id}/spill_bay_{suffix}.jpg",
        )
        doc_media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="doc",
            filename=f"manifest_{suffix}.pdf",
            file_path=f"inspections/{inspection.id}/manifest_{suffix}.pdf",
        )
        db.add_all([photo_media, doc_media])
        db.flush()

        rule_fail = Rule(
            name="Chemical Spill Containment",
            rule_type="hazard",
            parameters={},
            policy_ref="CHEM-SEC-4.2",
            severity="high",
            description="Corrosive spills must be contained with drip trays.",
        )
        rule_pass = Rule(
            name="Fire Extinguisher Accessibility",
            rule_type="safety",
            parameters={},
            policy_ref="FIRE-SEC-1.1",
            severity="high",
            description="Extinguishers must remain unobstructed.",
        )
        db.add_all([rule_fail, rule_pass])
        db.flush()

        ev_uuid = f"det-spill-{suffix}"
        f_fail = Finding(
            inspection_id=inspection.id,
            rule_id=rule_fail.id,
            title="Uncontained corrosive spill detected in Bay 3",
            reasoning="Spill puddle observed without secondary containment tray.",
            severity="high",
            status="fail",
            media_id=photo_media.id,
            evidence_ids=[ev_uuid],
        )
        f_pass = Finding(
            inspection_id=inspection.id,
            rule_id=rule_pass.id,
            title="Fire extinguisher clear",
            reasoning="Extinguisher visible and unobstructed.",
            severity="high",
            status="pass",
            media_id=photo_media.id,
            evidence_ids=[f"det-ext-{suffix}"],
        )
        db.add_all([f_fail, f_pass])
        db.flush()

        ext1 = Extraction(
            media_id=doc_media.id,
            field_name="document_number",
            value="INV-2026-881",
            value_type="string",
            confidence=0.95,
            status="auto_approved",
        )
        ext2 = Extraction(
            media_id=doc_media.id,
            field_name="vendor_or_issuer",
            value="Vanguard Chemical Solutions",
            value_type="string",
            confidence=0.68,
            status="pending_review",
        )
        tck = Ticket(
            finding_id=f_fail.id,
            inspection_id=inspection.id,
            title="Clean corrosive spill in Bay 3",
            description="Deploy spill kit and secondary containment tray.",
            priority="high",
            status="proposed",
            proposed_by_agent=True,
            created_by=manager.id,
        )
        db.add_all([ext1, ext2, tck])
        db.commit()

        token = create_access_token(subject=str(manager.id), email=manager.email, role="manager")
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Generate PDF Report
        pdf_resp = client.post(
            "/api/v1/reports/generate",
            headers=headers,
            json={"inspection_id": str(inspection.id), "format": "pdf"},
        )
        assert pdf_resp.status_code == 201, pdf_resp.text
        pdf_report_id = pdf_resp.json()["id"]

        dl_pdf = client.get(f"/api/v1/reports/{pdf_report_id}/download", headers=headers)
        assert dl_pdf.status_code == 200
        assert dl_pdf.headers["content-type"].startswith("application/pdf")

        doc = fitz.open(stream=dl_pdf.content, filetype="pdf")
        pdf_text = "\n".join(page.get_text() for page in doc)
        doc.close()

        assert site.name in pdf_text
        assert "50.0%" in pdf_text
        assert "Chemical Spill Containment" in pdf_text
        assert "CHEM-SEC-4.2" in pdf_text
        assert "Fire Extinguisher Accessibility" in pdf_text
        assert ev_uuid in pdf_text
        assert f"spill_bay_{suffix}.jpg" in pdf_text
        assert "INV-2026-881" in pdf_text
        assert "Vanguard Chemical Solutions" in pdf_text
        assert "Clean corrosive spill in Bay 3" in pdf_text
        # Strictly NO hallucinated hardcoded claims unrelated to this inspection's DB findings
        assert "forklift" not in pdf_text.lower()

        # 2. Generate JSON Report
        json_resp = client.post(
            "/api/v1/reports/generate",
            headers=headers,
            json={"inspection_id": str(inspection.id), "format": "json"},
        )
        assert json_resp.status_code == 201
        json_path = Path(json_resp.json()["file_path"])
        payload = json.loads(json_path.read_text(encoding="utf-8"))

        assert payload["findings_count"] == 2
        assert payload["passed_count"] == 1
        assert payload["failed_count"] == 1
        assert len(payload["failures_with_evidence"]) == 1
        assert payload["failures_with_evidence"][0]["evidence_ids"] == [ev_uuid]
        assert len(payload["document_extractions"]) == 2
        assert any("Chemical Spill Containment" in a for a in payload["recommended_actions"])
        assert all("forklift" not in a.lower() for a in payload["recommended_actions"])
    finally:
        db.close()


def test_clean_inspection_pdf_has_no_ungrounded_failures_or_remediation(client):
    """Inspection with zero DB failures produces zero failure or remediation claims."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        company = Company(name=f"Clean Co {suffix}", code=f"CL{suffix[:6].upper()}")
        db.add(company)
        db.flush()

        site = Site(name=f"Clean Depot {suffix}", type="depot", city="Austin", company_id=company.id)
        manager = User(
            email=f"clean_mgr_{suffix}@sitesense.io",
            full_name="Clean Auditor",
            role="manager",
            company_id=company.id,
            password_hash=hash_password("ManagerPass@2026"),
        )
        db.add_all([site, manager])
        db.flush()

        inspection = Inspection(site_id=site.id, user_id=manager.id, status="completed", pass_rate=100.0)
        db.add(inspection)
        db.flush()

        rule = Rule(name="Emergency Exit Width", rule_type="clearance", parameters={}, policy_ref="EXIT-1.0", severity="medium", description="Clear exits.")
        db.add(rule)
        db.flush()

        finding = Finding(
            inspection_id=inspection.id,
            rule_id=rule.id,
            title="Exit Clear",
            reasoning="Exit pathway unobstructed.",
            severity="medium",
            status="pass",
            evidence_ids=[f"ev-{suffix}"],
        )
        db.add(finding)
        db.commit()

        token = create_access_token(subject=str(manager.id), email=manager.email, role="manager")
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.post(
            "/api/v1/reports/generate",
            headers=headers,
            json={"inspection_id": str(inspection.id), "format": "pdf"},
        )
        assert resp.status_code == 201
        dl = client.get(f"/api/v1/reports/{resp.json()['id']}/download", headers=headers)
        assert dl.status_code == 200
        doc = fitz.open(stream=dl.content, filetype="pdf")
        text = " ".join(" ".join(p.get_text() for p in doc).split())
        doc.close()

        assert "No failed findings recorded in database." in text
        assert "no remediation actions required" in text.lower()
        assert "forklift" not in text.lower()
    finally:
        db.close()
