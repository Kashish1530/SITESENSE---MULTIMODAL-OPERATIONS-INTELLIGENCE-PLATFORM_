"""Tests for Intelligence Chat low-confidence detection human-review tickets and Review Queue routing."""

import uuid

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import ChatMessage, ChatSession
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.users_sites import Site, User
from app.schemas.chat import ChatSessionResponse
from app.services.chat_service import ChatService


def _make_user(db, *, role: str, email: str, full_name: str) -> User:
    u = User(
        id=uuid.uuid4(),
        email=email,
        full_name=full_name,
        role=role,
        password_hash=hash_password("TestPass123!"),
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u


def _auth_headers(user: User) -> dict:
    token = create_access_token(subject=str(user.id), email=user.email, role=user.role)
    return {"Authorization": f"Bearer {token}"}


def test_low_confidence_chat_ticket_approve_routes_to_reviewer_queue_and_locks(client):
    """Field user approves low-confidence human-review ticket -> routes to reviewer queue -> cannot re-click."""
    db = SessionLocal()
    try:
        site = Site(
            id=uuid.uuid4(),
            name=f"Chat Review Site {uuid.uuid4().hex[:6]}",
            type="warehouse",
            location="Bay 4",
        )
        db.add(site)
        db.flush()

        field_user = _make_user(
            db, role="employee", email=f"field_{uuid.uuid4().hex[:6]}@sitesense.io", full_name="Field Operator"
        )
        reviewer = _make_user(
            db, role="reviewer", email=f"rev_{uuid.uuid4().hex[:6]}@sitesense.io", full_name="Human Reviewer"
        )
        field_user.site_id = site.id
        reviewer.site_id = site.id

        insp = Inspection(site_id=site.id, user_id=field_user.id, status="processing", summary="Chat Session Test")
        db.add(insp)
        db.flush()

        media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            type="image",
            path="chat/test_low_conf.jpg",
            filename="test_low_conf.jpg",
            mime_type="image/jpeg",
            file_size_bytes=1234,
        )
        db.add(media)
        db.flush()

        low_det = Detection(
            media_id=media.id,
            site_id=site.id,
            class_name="safety_helmet",
            confidence=0.42,
            zone="Bay 4",
            model_version="yolo11s_sitesense_best3",
        )
        db.add(low_det)
        db.flush()

        chat_sess = ChatSession(user_id=field_user.id, site_id=site.id, title="Low Conf Chat")
        db.add(chat_sess)
        db.commit()
        db.refresh(chat_sess)

        session_resp = ChatSessionResponse.model_validate(chat_sess)

        # 1. Propose human review ticket for low-confidence detection
        proposed = ChatService._propose_human_review_ticket_for_low_confidence(
            db,
            user=field_user,
            session_obj=session_resp,
            chat_inspection_id=insp.id,
            media_ids=[media.id],
        )
        assert proposed is not None
        assert proposed["ticket_type"] == "human_review"
        assert proposed["status"] == "proposed"
        ticket_id = proposed["ticket_id"]

        # Persist an assistant chat message referencing the ticket so we can verify history hydration
        msg = ChatMessage(
            session_id=chat_sess.id,
            user_id=field_user.id,
            site_id=site.id,
            user_message="Check this photo",
            assistant_response=(
                f"Low confidence detection found.\n\n"
                f"- **Proposed Human Review Ticket:** `{proposed['code']}` (Ticket ID: `{ticket_id}`) — "
                f"**Status: PROPOSED (Awaiting Approval for Human Review Queue)**."
            ),
        )
        db.add(msg)
        db.commit()

        # 2. BEFORE approval: Reviewer's Review Queue must NOT contain the held chat detection
        q_before = client.get("/api/v1/reviews/queue?item_type=detection", headers=_auth_headers(reviewer))
        assert q_before.status_code == 200
        ids_before = [item["id"] for item in q_before.json()["items"]]
        assert str(low_det.id) not in ids_before

        # 3. Field user approves the human-review ticket
        approve_res = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            json={"approved": True, "resolution_notes": "Send to reviewer for verification"},
            headers=_auth_headers(field_user),
        )
        assert approve_res.status_code == 200, approve_res.text
        approve_body = approve_res.json()
        assert approve_body["status"] == "approved"
        assert approve_body["ticket_type"] == "human_review"
        assert approve_body["routed_to_review_queue"] is True
        assert approve_body["approver_name"] == "Field Operator"

        # 4. AFTER approval: Reviewer's Review Queue MUST contain the detection for human review verification
        q_after = client.get("/api/v1/reviews/queue?item_type=detection", headers=_auth_headers(reviewer))
        assert q_after.status_code == 200
        after_items = q_after.json()["items"]
        matched = [item for item in after_items if item["id"] == str(low_det.id)]
        assert len(matched) == 1
        assert "intelligence chat" in matched[0]["flagged_reason"].lower()

        # 5. Re-approving or rejecting the already-approved ticket is blocked (409 Conflict)
        dup_approve = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            json={"approved": True},
            headers=_auth_headers(field_user),
        )
        assert dup_approve.status_code == 409

        dup_reject = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            json={"approved": False},
            headers=_auth_headers(field_user),
        )
        assert dup_reject.status_code == 409

        # 6. Chat message history hydrates live 'approved' status so UI stays locked across reloads
        hist_res = client.get(
            f"/api/v1/chat/sessions/{chat_sess.id}/messages",
            headers=_auth_headers(field_user),
        )
        assert hist_res.status_code == 200
        asst_msgs = [m for m in hist_res.json()["items"] if m["role"] == "assistant"]
        assert len(asst_msgs) == 1
        att_meta = asst_msgs[0].get("attachment_metadata") or []
        tck_meta = [a for a in att_meta if a.get("kind") == "ticket"]
        assert len(tck_meta) == 1
        assert tck_meta[0]["ticket_id"] == ticket_id
        assert tck_meta[0]["status"] == "approved"
        assert tck_meta[0]["ticket_type"] == "human_review"
        assert tck_meta[0]["approver_name"] == "Field Operator"
    finally:
        db.close()


def test_low_confidence_chat_ticket_reject_stays_out_of_reviewer_queue(client):
    """Manager or Admin rejecting low-confidence human-review ticket keeps it out of Reviewer Queue and locks it."""
    db = SessionLocal()
    try:
        site = Site(
            id=uuid.uuid4(),
            name=f"Reject Review Site {uuid.uuid4().hex[:6]}",
            type="warehouse",
            location="Bay 5",
        )
        db.add(site)
        db.flush()

        manager = _make_user(
            db, role="manager", email=f"mgr_{uuid.uuid4().hex[:6]}@sitesense.io", full_name="Site Manager"
        )
        reviewer = _make_user(
            db, role="reviewer", email=f"rev2_{uuid.uuid4().hex[:6]}@sitesense.io", full_name="Reviewer Two"
        )
        manager.site_id = site.id
        reviewer.site_id = site.id

        insp = Inspection(site_id=site.id, user_id=manager.id, status="processing", summary="Chat Reject Test")
        db.add(insp)
        db.flush()

        media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            type="image",
            path="chat/test_reject.jpg",
            filename="test_reject.jpg",
            mime_type="image/jpeg",
            file_size_bytes=512,
        )
        db.add(media)
        db.flush()

        low_det = Detection(
            media_id=media.id,
            site_id=site.id,
            class_name="safety_vest",
            confidence=0.38,
            zone="Bay 5",
            model_version="yolo11s_sitesense_best3",
        )
        db.add(low_det)
        db.flush()

        chat_sess = ChatSession(user_id=manager.id, site_id=site.id, title="Reject Low Conf")
        db.add(chat_sess)
        db.commit()
        db.refresh(chat_sess)

        proposed = ChatService._propose_human_review_ticket_for_low_confidence(
            db,
            user=manager,
            session_obj=ChatSessionResponse.model_validate(chat_sess),
            chat_inspection_id=insp.id,
            media_ids=[media.id],
        )
        assert proposed is not None
        ticket_id = proposed["ticket_id"]

        # Reject the ticket
        rej_res = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            json={"approved": False, "resolution_notes": "False alarm"},
            headers=_auth_headers(manager),
        )
        assert rej_res.status_code == 200
        assert rej_res.json()["status"] == "rejected"
        assert rej_res.json()["routed_to_review_queue"] is False

        # Detection must NOT appear in Reviewer Queue
        q_after = client.get("/api/v1/reviews/queue?item_type=detection", headers=_auth_headers(reviewer))
        assert q_after.status_code == 200
        ids_after = [item["id"] for item in q_after.json()["items"]]
        assert str(low_det.id) not in ids_after

        # Cannot approve after rejection (409 Conflict)
        retry = client.post(
            f"/api/v1/tickets/{ticket_id}/approve",
            json={"approved": True},
            headers=_auth_headers(manager),
        )
        assert retry.status_code == 409
    finally:
        db.close()
