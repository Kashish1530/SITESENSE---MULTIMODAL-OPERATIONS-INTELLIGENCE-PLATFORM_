"""Tests for Intelligence Chat low-confidence human review ticket dispatch and Reviewer/Manager RBAC."""

import uuid

from PIL import Image

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.users_sites import Site, User
from app.schemas.chat import ChatSessionResponse
from app.services.chat_service import ChatService
from app.services.storage_service import storage_service


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        email=user.email,
        role=user.role,
        token_version=getattr(user, "token_version", 0) or 0,
    )
    return {"Authorization": f"Bearer {token}"}


def test_low_confidence_chat_ticket_dispatch_and_reviewer_manager_only_review(client):
    """Low-confidence detection in chat raises a ticket; approving dispatches it with evidence image to Reviewer/Manager Review Queue only."""
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        site = Site(name=f"Chat Review Site {suffix}", type="construction", city="Denver")
        field_user = User(
            email=f"field_{suffix}@sitesense.io",
            full_name="Sam Field",
            role="field",
            password_hash=hash_password("Pass@2026"),
        )
        reviewer = User(
            email=f"reviewer_{suffix}@sitesense.io",
            full_name="Priya Reviewer",
            role="reviewer",
            password_hash=hash_password("Pass@2026"),
        )
        manager = User(
            email=f"manager_{suffix}@sitesense.io",
            full_name="Alex Manager",
            role="manager",
            password_hash=hash_password("Pass@2026"),
        )
        admin = User(
            email=f"admin_{suffix}@sitesense.io",
            full_name="Diana Admin",
            role="admin",
            password_hash=hash_password("Pass@2026"),
        )
        db.add_all([site, field_user, reviewer, manager, admin])
        db.flush()
        reviewer.site_id = site.id
        manager.site_id = site.id
        field_user.site_id = site.id
        db.flush()

        inspection = Inspection(site_id=site.id, user_id=field_user.id, status="processing")
        db.add(inspection)
        db.flush()

        rel_path = f"chat/{inspection.id}/evidence_{suffix}.jpg"
        abs_path = storage_service.resolve_safe_path(rel_path)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (240, 160), color=(40, 90, 140)).save(abs_path)

        annotated_rel = f"chat/{inspection.id}/annotated_{suffix}.jpg"
        annotated_abs = storage_service.resolve_safe_path(annotated_rel)
        Image.new("RGB", (240, 160), color=(140, 40, 40)).save(annotated_abs)

        media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="image",
            filename=f"evidence_{suffix}.jpg",
            file_path=rel_path,
            annotated_path=annotated_rel,
            uploaded_by=field_user.id,
        )
        db.add(media)
        db.flush()

        low_det = Detection(
            media_id=media.id,
            site_id=site.id,
            class_name="safety_vest",
            confidence=0.48,
            zone="Zone B",
            metadata_json={"bbox": [12, 18, 120, 140]},
        )
        db.add(low_det)
        db.commit()

        session_obj = ChatSessionResponse(
            id=uuid.uuid4(),
            user_id=field_user.id,
            site_id=site.id,
            title="Low Confidence Audit",
        )
        proposed = ChatService._propose_human_review_ticket_for_low_confidence(
            db,
            user=field_user,
            session_obj=session_obj,
            chat_inspection_id=inspection.id,
            media_ids=[media.id],
        )
        assert proposed is not None
        assert proposed["ticket_type"] == "human_review"
        ticket_id = proposed["ticket_id"]

        # Before approval, detection is gated out of Review Queue
        pre_q = client.get("/api/v1/reviews/queue?limit=100", headers=_auth_header(reviewer))
        assert pre_q.status_code == 200
        assert all(item["id"] != str(low_det.id) for item in pre_q.json()["items"])

        # Approve ticket in Intelligence Chat
        approve_res = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            headers=_auth_header(admin),
            json={"approved": True, "resolution_notes": "Dispatch for human review"},
        )
        assert approve_res.status_code == 200
        approve_body = approve_res.json()
        assert approve_body["status"] == "approved"
        assert approve_body["routed_to_review_queue"] is True
        assert approve_body["dispatched_to"]
        assert "Priya Reviewer" in approve_body["dispatched_to"] or "Alex Manager" in approve_body["dispatched_to"]

        # Reviewer and Manager see the dispatched item with evidence image & ticket content
        for role_user in (reviewer, manager):
            q_res = client.get("/api/v1/reviews/queue?item_type=detection&limit=100", headers=_auth_header(role_user))
            assert q_res.status_code == 200
            body = q_res.json()
            matched = [i for i in body["items"] if i["id"] == str(low_det.id)]
            assert len(matched) == 1, f"role={role_user.role}, total={body.get('total')}, ids={[i['id'] for i in body['items'][:5]]}"
            item = matched[0]
            assert item["media_url"] == f"/api/v1/media/{media.id}/download"
            assert item["original_payload"]["bbox"] == [12, 18, 120, 140]
            assert item["original_payload"]["ticket_code"] == proposed["code"]
            assert item["original_payload"]["ticket_description"]
            assert item["original_payload"]["dispatched_to"]

        # Admin does NOT see the chat-dispatched human review item in their queue
        admin_q = client.get("/api/v1/reviews/queue?limit=100", headers=_auth_header(admin))
        assert admin_q.status_code == 200
        assert all(i["id"] != str(low_det.id) for i in admin_q.json()["items"])

        # Admin is forbidden from submitting a review decision on the chat-dispatched item
        admin_submit = client.post(
            "/api/v1/reviews",
            headers=_auth_header(admin),
            json={
                "item_type": "detection",
                "item_id": str(low_det.id),
                "inspection_id": str(inspection.id),
                "action": "accepted",
            },
        )
        assert admin_submit.status_code == 403

        # Reviewer CAN approve/accept the dispatched human review item
        rev_submit = client.post(
            "/api/v1/reviews",
            headers=_auth_header(reviewer),
            json={
                "item_type": "detection",
                "item_id": str(low_det.id),
                "inspection_id": str(inspection.id),
                "action": "accepted",
                "reviewer_notes": "Verified safety vest in evidence image.",
            },
        )
        assert rev_submit.status_code == 201
        assert rev_submit.json()["action"] == "accepted"

        # Linked human-review ticket is automatically resolved and assigned_to is populated
        from app.models.agent_review import Ticket

        db.expire_all()
        resolved_ticket = db.query(Ticket).filter(Ticket.id == uuid.UUID(ticket_id)).first()
        assert resolved_ticket is not None
        assert resolved_ticket.assigned_to == reviewer.id
        assert resolved_ticket.status == "resolved"
        assert "Verified safety vest in evidence image." in (resolved_ticket.resolution_notes or "")

        # A second reviewer (Manager) cannot overwrite an already-reviewed item
        dup_submit = client.post(
            "/api/v1/reviews",
            headers=_auth_header(manager),
            json={
                "item_type": "detection",
                "item_id": str(low_det.id),
                "inspection_id": str(inspection.id),
                "action": "rejected",
            },
        )
        assert dup_submit.status_code == 409
    finally:
        db.close()


def test_human_review_ticket_dispatches_only_to_same_site_reviewer(client):
    """A field user's ticket on Heaven Hill must dispatch ONLY to Heaven Hill's reviewer, never to another site's reviewer."""
    from app.models.agent_review import Ticket
    from app.models.system import Notification
    from app.models.users_sites import Company

    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        company = Company(name=f"HSM Test {suffix}", code=f"HSM-{suffix}")
        db.add(company)
        db.flush()

        site_heaven = Site(name=f"Heaven Hill {suffix}", type="construction", city="Pune", company_id=company.id)
        site_other = Site(name=f"Urban Rise {suffix}", type="construction", city="Pune", company_id=company.id)
        db.add_all([site_heaven, site_other])
        db.flush()

        field_heaven = User(
            email=f"field_hh_{suffix}@sitesense.io",
            full_name="Field Heaven Hill",
            role="field",
            company_id=company.id,
            site_id=site_heaven.id,
            password_hash=hash_password("Pass@2026"),
        )
        reviewer_heaven = User(
            email=f"rev_hh_{suffix}@sitesense.io",
            full_name="Reviewer Heaven Hill",
            role="reviewer",
            company_id=company.id,
            site_id=site_heaven.id,
            password_hash=hash_password("Pass@2026"),
        )
        reviewer_other = User(
            email=f"rev_ur_{suffix}@sitesense.io",
            full_name="Reviewer Urban Rise",
            role="reviewer",
            company_id=company.id,
            site_id=site_other.id,
            password_hash=hash_password("Pass@2026"),
        )
        manager_heaven = User(
            email=f"mgr_hh_{suffix}@sitesense.io",
            full_name="Manager Heaven Hill",
            role="manager",
            company_id=company.id,
            site_id=site_heaven.id,
            password_hash=hash_password("Pass@2026"),
        )
        db.add_all([field_heaven, reviewer_heaven, reviewer_other, manager_heaven])
        db.flush()

        inspection = Inspection(site_id=site_heaven.id, user_id=field_heaven.id, status="processing")
        db.add(inspection)
        db.flush()

        rel_path = f"chat/{inspection.id}/hh_{suffix}.jpg"
        abs_path = storage_service.resolve_safe_path(rel_path)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (160, 120), color=(30, 80, 120)).save(abs_path)

        media = Media(
            inspection_id=inspection.id,
            site_id=site_heaven.id,
            type="image",
            filename=f"hh_{suffix}.jpg",
            file_path=rel_path,
            uploaded_by=field_heaven.id,
        )
        db.add(media)
        db.flush()

        low_det = Detection(
            media_id=media.id,
            site_id=site_heaven.id,
            class_name="safety_helmet",
            confidence=0.42,
            zone="Zone A",
            bounding_box=[10, 10, 80, 90],
        )
        db.add(low_det)
        db.commit()

        session_obj = ChatSessionResponse(
            id=uuid.uuid4(),
            user_id=field_heaven.id,
            site_id=site_heaven.id,
            title="Heaven Hill Check",
        )
        proposed = ChatService._propose_human_review_ticket_for_low_confidence(
            db,
            user=field_heaven,
            session_obj=session_obj,
            chat_inspection_id=inspection.id,
            media_ids=[media.id],
        )
        assert proposed is not None
        ticket_id = proposed["ticket_id"]

        approve_res = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            headers=_auth_header(field_heaven),
            json={"approved": True},
        )
        assert approve_res.status_code == 200
        body = approve_res.json()
        assert "Reviewer Heaven Hill" in (body["dispatched_to"] or "")
        assert "Reviewer Urban Rise" not in (body["dispatched_to"] or "")

        db.expire_all()
        t_row = db.query(Ticket).filter(Ticket.id == uuid.UUID(ticket_id)).first()
        assert t_row is not None
        assert t_row.site_id == site_heaven.id
        assert t_row.assigned_to == reviewer_heaven.id

        # Notification must go ONLY to Heaven Hill reviewer, never to Urban Rise reviewer
        tck_code = f"TCK-{ticket_id[:8].upper()}"
        notifs = db.query(Notification).filter(Notification.notification_type == "review_needed").all()
        ticket_notifs = [n for n in notifs if tck_code in (n.title or "") or tck_code in (n.message or "")]
        recipient_ids = {n.user_id for n in ticket_notifs}
        assert reviewer_heaven.id in recipient_ids
        assert reviewer_other.id not in recipient_ids

        # Heaven Hill reviewer sees item in queue; Urban Rise reviewer does NOT
        q_hh = client.get("/api/v1/reviews/queue?item_type=detection&limit=100", headers=_auth_header(reviewer_heaven))
        assert q_hh.status_code == 200
        assert any(i["id"] == str(low_det.id) for i in q_hh.json()["items"])

        q_other = client.get("/api/v1/reviews/queue?item_type=detection&limit=100", headers=_auth_header(reviewer_other))
        assert q_other.status_code == 200
        assert all(i["id"] != str(low_det.id) for i in q_other.json()["items"])

        # Urban Rise reviewer is forbidden from submitting a review on Heaven Hill's item
        forbidden_res = client.post(
            "/api/v1/reviews",
            headers=_auth_header(reviewer_other),
            json={
                "item_type": "detection",
                "item_id": str(low_det.id),
                "inspection_id": str(inspection.id),
                "action": "accepted",
            },
        )
        assert forbidden_res.status_code == 403
    finally:
        db.close()


def test_chat_ticket_media_download_falls_back_to_inline_preview_when_disk_missing(client, tmp_path):
    """Reviewer can view a chat-originated ticket image via DB inline preview fallback even when disk/MinIO lack the file."""
    from PIL import Image
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.users_sites import Company, Site, User
    from app.schemas.chat import ChatSessionResponse
    from app.services.chat_service import ChatService
    from app.services.storage_service import StorageService

    sample_png = tmp_path / "chat_evidence.png"
    Image.new("RGB", (120, 90), color=(240, 120, 40)).save(sample_png, format="PNG")
    inline_b64 = StorageService.build_inline_preview_b64(sample_png, "image")
    ann_b64 = StorageService.build_inline_preview_b64(sample_png, "image")
    assert inline_b64 and ann_b64

    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        company = Company(name=f"Preview Co {suffix}", code=f"PREV-{suffix}")
        other_company = Company(name=f"Other Co {suffix}", code=f"OTHR-{suffix}")
        db.add_all([company, other_company])
        db.flush()

        site = Site(
            name=f"Preview Site {suffix}",
            type="construction",
            city="Pune",
            company_id=company.id,
        )
        db.add(site)
        db.flush()

        field_user = User(
            email=f"field-prev-{suffix}@sitesense.io",
            full_name="Field User",
            role="field",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password("Pass@2026"),
        )
        reviewer = User(
            email=f"rev-prev-{suffix}@sitesense.io",
            full_name="Preview Reviewer",
            role="reviewer",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password("Pass@2026"),
        )
        outsider = User(
            email=f"out-prev-{suffix}@sitesense.io",
            full_name="Outsider Reviewer",
            role="reviewer",
            company_id=other_company.id,
            password_hash=hash_password("Pass@2026"),
        )
        db.add_all([field_user, reviewer, outsider])
        db.flush()

        inspection = Inspection(site_id=site.id, user_id=field_user.id, status="processing", summary=f"Chat Session Preview {suffix}")
        db.add(inspection)
        db.flush()

        media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            uploaded_by=field_user.id,
            source="chat_messages",
            type="image",
            path=f"chat/remote-host-{suffix}/missing_evidence.png",
            filename="missing_evidence.png",
            mime_type="image/png",
            file_size_bytes=2048,
            metadata_json={
                "source": "chat_messages",
                "inline_preview_jpeg_b64": inline_b64,
                "annotated_path": f"chat/remote-host-{suffix}/annotated_missing.jpg",
                "annotated_preview_jpeg_b64": ann_b64,
            },
        )
        db.add(media)
        db.flush()

        low_det = Detection(
            media_id=media.id,
            site_id=site.id,
            class_name="safety_helmet",
            confidence=0.49,
            zone="General Site Area",
            bounding_box=[10, 15, 60, 75],
        )
        db.add(low_det)
        db.commit()

        session_obj = ChatSessionResponse(id=uuid.uuid4(), user_id=field_user.id, site_id=site.id, title="Preview Chat")
        proposed = ChatService._propose_human_review_ticket_for_low_confidence(
            db,
            user=field_user,
            session_obj=session_obj,
            chat_inspection_id=inspection.id,
            media_ids=[media.id],
        )
        assert proposed is not None

        approve_res = client.post(
            f"/api/v1/tickets/{proposed['ticket_id']}/approve",
            headers=_auth_header(field_user),
            json={"approved": True},
        )
        assert approve_res.status_code == 200

        q_res = client.get("/api/v1/reviews/queue?item_type=detection&limit=100", headers=_auth_header(reviewer))
        assert q_res.status_code == 200
        matched = next(i for i in q_res.json()["items"] if i["id"] == str(low_det.id))
        assert matched["media_url"] == f"/api/v1/media/{media.id}/download"
        assert matched["annotated_media_url"] == f"/api/v1/media/{media.id}/annotated"

        dl_res = client.get(matched["media_url"], headers=_auth_header(reviewer))
        assert dl_res.status_code == 200
        assert dl_res.headers["content-type"].startswith("image/jpeg")
        assert len(dl_res.content) > 100

        ann_res = client.get(matched["annotated_media_url"], headers=_auth_header(reviewer))
        assert ann_res.status_code == 200
        assert ann_res.headers["content-type"].startswith("image/jpeg")

        assert client.get(matched["media_url"], headers=_auth_header(outsider)).status_code == 403
    finally:
        db.close()
