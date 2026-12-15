import uuid
from PIL import Image

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction
from app.models.users_sites import Site, User
from app.services.storage_service import storage_service


def test_human_review_queue_media_corrections_and_attribution(client):
    """6.6: Queue exposes low-confidence extractions/detections with media, and corrections persist with reviewer attribution."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        site = Site(
            name=f"Review Bay Site {suffix}",
            type="warehouse",
            city="Austin",
        )
        reviewer = User(
            email=f"reviewer_m66_{suffix}@sitesense.io",
            full_name="Priya Nair",
            role="reviewer",
            password_hash=hash_password("ReviewerPass@2026"),
        )
        other_user = User(
            email=f"inspector_m66_{suffix}@sitesense.io",
            full_name="Alex Mercer",
            role="field",
            password_hash=hash_password("FieldPass@2026"),
        )
        db.add_all([site, reviewer, other_user])
        db.flush()
        # Reviewer is assigned to the site under test (queue scoping is
        # assignment based via users.site_id; without an assignment the
        # queue is empty). SiteMembership was dropped in the harsh schema.
        reviewer.site_id = site.id
        db.flush()

        inspection = Inspection(site_id=site.id, user_id=other_user.id, status="completed")
        db.add(inspection)
        db.flush()

        photo_media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="image",
            filename=f"bay7_{suffix}.jpg",
            file_path=f"inspections/{inspection.id}/bay7_{suffix}.jpg",
            uploaded_by=other_user.id,
        )
        doc_media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="doc",
            filename=f"manifest_{suffix}.pdf",
            file_path=f"inspections/{inspection.id}/manifest_{suffix}.pdf",
            uploaded_by=other_user.id,
        )
        db.add_all([photo_media, doc_media])
        db.flush()

        # Write real local files so annotated_media_url resolves cleanly
        orig_abs = storage_service.resolve_safe_path(photo_media.path)
        orig_abs.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (200, 120), color=(30, 80, 120)).save(orig_abs)

        annotated_rel = f"inspections/{inspection.id}/annotated_{photo_media.id}.jpg"
        annotated_abs = storage_service.resolve_safe_path(annotated_rel)
        Image.new("RGB", (200, 120), color=(120, 40, 40)).save(annotated_abs)

        low_det = Detection(
            media_id=photo_media.id,
            class_name="no_helmet",
            bbox=[10.0, 15.0, 90.0, 95.0],
            confidence=0.41,
            zone="Bay 7",
        )
        rejected_det = Detection(
            media_id=photo_media.id,
            class_name="pallet",
            bbox=[100.0, 20.0, 180.0, 100.0],
            confidence=0.38,
            zone="Bay 7",
        )
        low_ext = Extraction(
            media_id=doc_media.id,
            field_name="vendor_or_issuer",
            value="Approx ??? Freight",
            confidence=0.46,
            status="pending_review",
        )
        rejected_ext = Extraction(
            media_id=doc_media.id,
            field_name="total_amount",
            value="??? 00",
            confidence=0.32,
            status="pending_review",
        )
        db.add_all([low_det, rejected_det, low_ext, rejected_ext])
        db.commit()

        token = create_access_token(
            subject=str(reviewer.id),
            email=reviewer.email,
            role="reviewer",
        )
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Fetch filtered queue and assert media links & proposed values are included
        q_res = client.get(f"/api/v1/reviews/queue?site_id={site.id}&limit=100", headers=headers)
        assert q_res.status_code == 200
        q_items = q_res.json()["items"]
        q_by_id = {item["id"]: item for item in q_items}

        assert str(low_ext.id) in q_by_id
        assert str(low_det.id) in q_by_id

        ext_item = q_by_id[str(low_ext.id)]
        assert ext_item["item_type"] == "extraction"
        assert ext_item["media_id"] == str(doc_media.id)
        assert ext_item["media_url"] == f"/api/v1/media/{doc_media.id}/download"
        assert ext_item["field_label"] == "vendor_or_issuer"
        assert ext_item["proposed_value"] == "Approx ??? Freight"
        assert ext_item["site_name"] == site.name

        det_item = q_by_id[str(low_det.id)]
        assert det_item["item_type"] == "detection"
        assert det_item["media_id"] == str(photo_media.id)
        assert det_item["media_url"] == f"/api/v1/media/{photo_media.id}/download"
        assert det_item["annotated_media_url"] == f"/api/v1/media/{photo_media.id}/annotated"
        assert det_item["field_label"] == "Detected Object"
        assert det_item["proposed_value"] == "no_helmet"

        # 2. Reviewer corrects the low-confidence extraction
        corr_ext_res = client.post(
            "/api/v1/reviews",
            headers=headers,
            json={
                "item_type": "extraction",
                "item_id": str(low_ext.id),
                "inspection_id": str(inspection.id),
                "original_value": ext_item["original_payload"],
                "corrected_value": {"value": "Summit Freight Logistics"},
                "action": "corrected",
                "reviewer_notes": "Confirmed vendor stamp on invoice scan.",
            },
        )
        assert corr_ext_res.status_code == 201
        corr_ext_body = corr_ext_res.json()
        assert corr_ext_body["reviewer_id"] == str(reviewer.id)
        assert corr_ext_body["reviewer_name"] == "Priya Nair"
        assert corr_ext_body["reviewer_email"] == reviewer.email
        assert corr_ext_body["corrected_value"] == {"value": "Summit Freight Logistics"}

        # 3. Reviewer corrects the low-confidence detection class & zone
        corr_det_res = client.post(
            "/api/v1/reviews",
            headers=headers,
            json={
                "item_type": "detection",
                "item_id": str(low_det.id),
                "inspection_id": str(inspection.id),
                "original_value": det_item["original_payload"],
                "corrected_value": {"class_name": "safety_helmet", "zone": "Loading Bay A"},
                "action": "corrected",
                "reviewer_notes": "Hard hat is visible under overhang shadow.",
            },
        )
        assert corr_det_res.status_code == 201
        assert corr_det_res.json()["reviewer_name"] == "Priya Nair"

        # 4. Reviewer rejects false extraction and false detection
        rej_ext_res = client.post(
            "/api/v1/reviews",
            headers=headers,
            json={
                "item_type": "extraction",
                "item_id": str(rejected_ext.id),
                "action": "rejected",
                "reviewer_notes": "Illegible watermark artifact.",
            },
        )
        assert rej_ext_res.status_code == 201

        rej_det_res = client.post(
            "/api/v1/reviews",
            headers=headers,
            json={
                "item_type": "detection",
                "item_id": str(rejected_det.id),
                "action": "rejected",
                "reviewer_notes": "Shadow artifact, not a pallet.",
            },
        )
        assert rej_det_res.status_code == 201

        # 5. Verify persistence in DB & removal from pending queue
        db.expire_all()
        ext_db = db.query(Extraction).filter(Extraction.id == low_ext.id).first()
        assert ext_db.status == "corrected"
        assert ext_db.value == "Summit Freight Logistics"
        assert ext_db.reviewed_by == reviewer.id

        rej_ext_db = db.query(Extraction).filter(Extraction.id == rejected_ext.id).first()
        assert rej_ext_db.status == "rejected"
        assert rej_ext_db.reviewed_by == reviewer.id

        det_db = db.query(Detection).filter(Detection.id == low_det.id).first()
        assert det_db.class_name == "safety_helmet"
        assert det_db.zone == "Loading Bay A"
        assert det_db.metadata_json["review_status"] == "corrected"
        assert det_db.metadata_json["reviewed_by"] == str(reviewer.id)
        assert det_db.metadata_json["original_class_name"] == "no_helmet"

        q_after = client.get(f"/api/v1/reviews/queue?site_id={site.id}&limit=100", headers=headers)
        assert q_after.status_code == 200
        remaining_ids = {item["id"] for item in q_after.json()["items"]}
        assert str(low_ext.id) not in remaining_ids
        assert str(rejected_ext.id) not in remaining_ids
        assert str(low_det.id) not in remaining_ids
        assert str(rejected_det.id) not in remaining_ids

        # 6. Verify persisted history carries reviewer attribution
        hist_res = client.get("/api/v1/reviews/history?limit=20", headers=headers)
        assert hist_res.status_code == 200
        hist_by_item = {h["item_id"]: h for h in hist_res.json()["items"]}
        assert hist_by_item[str(low_ext.id)]["reviewer_name"] == "Priya Nair"
        assert hist_by_item[str(low_ext.id)]["corrected_value"]["value"] == "Summit Freight Logistics"
        assert hist_by_item[str(low_det.id)]["reviewer_id"] == str(reviewer.id)

        # Verify Review rows count
        assert db.query(Review).filter(Review.reviewer_id == reviewer.id).count() >= 4
    finally:
        db.close()
