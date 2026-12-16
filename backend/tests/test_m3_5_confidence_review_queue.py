"""M3.5 Extraction confidence and human review queue verification tests."""

from pathlib import Path
import sys
import uuid

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction
from app.models.users_sites import Site, User

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from genai.evaluation.evaluate_extractions import (
    run_extraction_benchmark,
    tune_confidence_threshold,
)
from genai.extraction.document_extractor import DocumentExtractor


def test_per_field_confidence_routes_only_low_confidence_fields():
    """High-confidence clean docs auto-approve; noisy/incomplete docs route weak fields to review."""
    extractor = DocumentExtractor(review_threshold=0.85)

    clean_permit = (
        "SafeWork Compliance Ltd\n"
        "DOCUMENT: WORK PERMIT\n"
        "Permit ID: WP-2026-8801\n"
        "Date: 2026-11-18\n"
        "Site: Site 7 - Construction Facility\n"
        "Authorized By: Chief Safety Officer\n"
        "Status: approved\n"
        "Items Count: 4 harnesses\n"
        "Hazard Classification: working_at_height\n"
        "EHS Safety Signoff: YES\n"
        "Non-billable operational permit"
    )
    clean_res = extractor.extract_from_text(clean_permit, use_llm=False)
    assert clean_res["success"] is True
    assert clean_res["auto_approved"] is True
    assert clean_res["low_confidence_fields"] == []
    assert all(d["status"] == "auto_approved" for d in clean_res["field_details"].values())

    noisy_invoice = (
        "Vendor: Approx ??? Carriers\n"
        "DOCUMENT: INVOICE\n"
        "Date: 2026-11-19\n"
        "Items: 5 units\n"
        "Hazard: none\n"
        "Safety Signoff: YES\n"
        "Total Amount: approx $980.00"
    )
    noisy_res = extractor.extract_from_text(noisy_invoice, use_llm=False)
    assert noisy_res["success"] is True
    assert noisy_res["auto_approved"] is False
    for flagged in ("document_number", "vendor_or_issuer", "site_id_or_name", "total_amount"):
        assert flagged in noisy_res["low_confidence_fields"]
        assert noisy_res["field_details"][flagged]["needs_review"] is True
        assert noisy_res["field_details"][flagged]["status"] == "pending_review"
    assert noisy_res["field_details"]["date"]["status"] == "auto_approved"


def test_extraction_review_queue_db_and_api_end_to_end(client):
    """Persist extractions to DB, expose low-confidence fields on /reviews/queue, and approve/correct via API."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        site = Site(
            name=f"Extraction Review Site {suffix}",
            type="warehouse",
            city="Chicago",
        )
        reviewer = User(
            email=f"ext_reviewer_{suffix}@sitesense.io",
            full_name="Extraction Reviewer",
            role="reviewer",
            password_hash=hash_password("ReviewerPass@2026"),
        )
        db.add_all([site, reviewer])
        db.flush()
        reviewer.site_id = site.id
        db.flush()

        reviewer.site_id = site.id
        inspection = Inspection(site_id=site.id, user_id=reviewer.id, status="pending")
        db.add(inspection)
        db.flush()

        media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="doc",
            filename=f"noisy_invoice_{suffix}.pdf",
            file_path=f"inspections/{inspection.id}/noisy_invoice_{suffix}.pdf",
        )
        db.add(media)
        db.commit()
        db.refresh(media)
        db.refresh(reviewer)

        extractor = DocumentExtractor(review_threshold=0.85)
        res = extractor.extract_from_text(
            (
                "Vendor: Approx ??? Freight\n"
                "DOCUMENT: INVOICE\n"
                "Invoice ID: INV-2026-7712\n"
                "Date: 2026-11-22\n"
                "Site: Harbor Freight Depot\n"
                "Authorized By: Elena Rostova\n"
                "Status: approved\n"
                "Items: 6 crates\n"
                "Hazard: none\n"
                "Safety Signoff: YES\n"
                "Total Amount: approx $1,200.00 USD"
            ),
            use_llm=False,
        )
        stats = extractor.save_to_db(db, media.id, res)
        db.commit()
        assert stats["queued_for_review"] >= 2
        assert stats["auto_approved_fields"] >= 8

        reviewer_token = create_access_token(
            subject=str(reviewer.id),
            email=reviewer.email,
            role="reviewer",
        )
        headers = {"Authorization": f"Bearer {reviewer_token}"}

        q_resp = client.get("/api/v1/reviews/queue?limit=100", headers=headers)
        assert q_resp.status_code == 200
        items = q_resp.json()["items"]
        media_items = [
            it
            for it in items
            if it["item_type"] == "extraction"
            and (it.get("original_payload") or {}).get("media_id") == str(media.id)
        ]
        queued_fields = {it["original_payload"]["field_name"] for it in media_items}
        assert "vendor_or_issuer" in queued_fields
        assert "total_amount" in queued_fields
        assert "document_number" not in queued_fields

        target_item = next(
            it for it in media_items if it["original_payload"]["field_name"] == "vendor_or_issuer"
        )
        act_resp = client.post(
            "/api/v1/reviews",
            headers=headers,
            json={
                "item_type": "extraction",
                "item_id": target_item["id"],
                "inspection_id": str(inspection.id),
                "original_value": target_item["original_payload"],
                "corrected_value": {"value": "Metro Cold-Chain Carriers"},
                "action": "corrected",
                "reviewer_notes": "Verified against vendor seal on scan.",
            },
        )
        assert act_resp.status_code == 201

        db.expire_all()
        updated_ext = db.query(Extraction).filter(Extraction.id == uuid.UUID(target_item["id"])).first()
        assert updated_ext is not None
        assert updated_ext.status == "corrected"
        assert updated_ext.value == "Metro Cold-Chain Carriers"
        assert updated_ext.reviewed_by == reviewer.id
    finally:
        db.close()


def test_threshold_tuning_measures_auto_approval_and_error_rate():
    """Verify ground-truth threshold tuning measures auto-approval rate vs auto-approved error rate."""
    tuning = tune_confidence_threshold(use_llm=False, save_report=True)
    assert tuning["total_calibration_documents"] == 38
    assert tuning["clean_documents"] == 32
    assert tuning["noisy_ambiguous_documents"] == 6

    by_t = {row["threshold"]: row for row in tuning["sweep"]}
    # Naive low threshold approves flawed docs (error rate > 0), while tuned threshold eliminates errors
    assert by_t[0.50]["auto_approval_rate_pct"] > by_t[0.85]["auto_approval_rate_pct"]
    assert by_t[0.50]["error_in_auto_approved_pct"] > 0.0
    assert by_t[0.85]["error_in_auto_approved_pct"] == 0.0
    assert by_t[0.85]["review_queue_rate_pct"] == 15.79
    assert tuning["selected_threshold"] == 0.85

    benchmark = run_extraction_benchmark(use_llm=False, save_report=True)
    assert benchmark["auto_approval_rate_pct"] == 100.0
    assert benchmark["error_in_auto_approved_pct"] == 0.0
