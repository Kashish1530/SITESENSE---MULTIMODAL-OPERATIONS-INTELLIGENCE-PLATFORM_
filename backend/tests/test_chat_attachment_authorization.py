import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import ChatSession
from app.models.users_sites import User
from app.services.storage_service import storage_service


@pytest.fixture(scope="module")
def chat_attachment_setup():
    """Create two independent users and one chat session each."""
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]

    user_a = User(
        name="Attachment Owner A",
        email=f"attachments-a-{suffix}@sitesense.test",
        role="field",
        password_hash=hash_password("AttachmentPasswordA!"),
    )
    user_b = User(
        name="Attachment Owner B",
        email=f"attachments-b-{suffix}@sitesense.test",
        role="field",
        password_hash=hash_password("AttachmentPasswordB!"),
    )
    session.add_all([user_a, user_b])
    session.flush()

    session_a = ChatSession(user_id=user_a.id, title="Owner A Session")
    session_b = ChatSession(user_id=user_b.id, title="Owner B Session")
    session.add_all([session_a, session_b])
    session.commit()

    data = {
        "user_a_id": user_a.id,
        "user_b_id": user_b.id,
        "session_a_id": session_a.id,
        "session_b_id": session_b.id,
        "token_a": create_access_token(user_a.id, user_a.email, user_a.role),
        "token_b": create_access_token(user_b.id, user_b.email, user_b.role),
    }
    session.close()
    return data


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _upload_attachment(
    client: TestClient,
    token: str,
    session_id,
    filename: str,
    content: bytes,
    content_type: str = "text/csv",
):
    return client.post(
        "/api/v1/chat/upload-attachment",
        headers=_headers(token),
        data={"session_id": str(session_id)} if session_id else {},
        files={"file": (filename, content, content_type)},
    )


def test_user_a_cannot_upload_into_user_b_session(
    client: TestClient, chat_attachment_setup
):
    response = _upload_attachment(
        client,
        chat_attachment_setup["token_a"],
        chat_attachment_setup["session_b_id"],
        "owned-by-a.csv",
        b"name,value\na,1\n",
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_user_a_cannot_download_user_b_attachment_by_guessing_id(
    client: TestClient, chat_attachment_setup
):
    uploaded = _upload_attachment(
        client,
        chat_attachment_setup["token_b"],
        chat_attachment_setup["session_b_id"],
        "b-secret.csv",
        b"name,value\nsecret,2\n",
    )
    assert uploaded.status_code == 201

    guessed = client.get(
        f"/api/v1/chat/attachments/{uploaded.json()['id']}",
        headers=_headers(chat_attachment_setup["token_a"]),
    )

    assert guessed.status_code == 404
    assert guessed.json()["error"]["code"] == "NOT_FOUND"


def test_client_supplied_path_cannot_bypass_attachment_ownership(
    client: TestClient, chat_attachment_setup
):
    a_upload = _upload_attachment(
        client,
        chat_attachment_setup["token_a"],
        chat_attachment_setup["session_a_id"],
        "a-visible.csv",
        b"name,value\na-content,1\n",
    )
    b_upload = _upload_attachment(
        client,
        chat_attachment_setup["token_b"],
        chat_attachment_setup["session_b_id"],
        "b-hidden.csv",
        b"name,value\nb-content,2\n",
    )
    assert a_upload.status_code == 201
    assert b_upload.status_code == 201

    # B's ID remains inaccessible even when A supplies B's path or its own path.
    b_by_id = client.get(
        f"/api/v1/chat/attachments/{b_upload.json()['id']}",
        params={"path": b_upload.json()["path"]},
        headers=_headers(chat_attachment_setup["token_a"]),
    )
    assert b_by_id.status_code == 404

    b_by_a_path = client.get(
        f"/api/v1/chat/attachments/{b_upload.json()['id']}",
        params={"path": a_upload.json()["path"]},
        headers=_headers(chat_attachment_setup["token_a"]),
    )
    assert b_by_a_path.status_code == 404

    # A's own ID with an attacker-supplied path still returns A's stored file.
    a_with_foreign_path = client.get(
        f"/api/v1/chat/attachments/{a_upload.json()['id']}",
        params={"path": b_upload.json()["path"]},
        headers=_headers(chat_attachment_setup["token_a"]),
    )
    assert a_with_foreign_path.status_code == 200
    assert b"a-content" in a_with_foreign_path.content
    assert b"b-content" not in a_with_foreign_path.content


def test_unknown_attachment_id_is_rejected(
    client: TestClient, chat_attachment_setup
):
    response = client.get(
        f"/api/v1/chat/attachments/{uuid.uuid4()}",
        headers=_headers(chat_attachment_setup["token_a"]),
    )

    assert response.status_code == 404


def test_attachment_bound_to_unowned_session_is_rejected(
    client: TestClient, chat_attachment_setup
):
    uploaded = _upload_attachment(
        client,
        chat_attachment_setup["token_a"],
        chat_attachment_setup["session_a_id"],
        "rebound.csv",
        b"name,value\nrebound,1\n",
    )
    assert uploaded.status_code == 201

    attachment_id = uuid.UUID(uploaded.json()["id"])
    record_path = storage_service._chat_attachment_record_path(attachment_id)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["session_id"] = str(chat_attachment_setup["session_b_id"])
    record_path.write_text(json.dumps(record), encoding="utf-8")

    response = client.get(
        f"/api/v1/chat/attachments/{attachment_id}",
        headers=_headers(chat_attachment_setup["token_a"]),
    )

    assert response.status_code == 404


def test_message_submission_rejects_arbitrary_storage_path(
    client: TestClient, chat_attachment_setup
):
    response = client.post(
        f"/api/v1/chat/sessions/{chat_attachment_setup['session_a_id']}/messages",
        headers=_headers(chat_attachment_setup["token_a"]),
        json={
            "content": "Review this",
            "attachments": [
                {
                    "name": "injected.csv",
                    "type": "doc",
                    "storage_path": "../../../outside-storage.csv",
                }
            ],
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_message_submission_rejects_another_users_attachment(
    client: TestClient, chat_attachment_setup
):
    uploaded = _upload_attachment(
        client,
        chat_attachment_setup["token_b"],
        chat_attachment_setup["session_b_id"],
        "b-for-message.csv",
        b"name,value\nb-message,1\n",
    )
    assert uploaded.status_code == 201

    response = client.post(
        f"/api/v1/chat/sessions/{chat_attachment_setup['session_a_id']}/messages",
        headers=_headers(chat_attachment_setup["token_a"]),
        json={
            "content": "Process this",
            "attachments": [
                {
                    "id": uploaded.json()["id"],
                    "name": "b-for-message.csv",
                    "type": "doc",
                    "storage_path": uploaded.json()["path"],
                }
            ],
        },
    )

    assert response.status_code == 404


def test_message_submission_ignores_tampered_path_for_own_attachment(
    client: TestClient, chat_attachment_setup
):
    uploaded = _upload_attachment(
        client,
        chat_attachment_setup["token_a"],
        chat_attachment_setup["session_a_id"],
        "own-for-message.csv",
        b"name,value\nown-message,1\n",
    )
    assert uploaded.status_code == 201

    response = client.post(
        f"/api/v1/chat/sessions/{chat_attachment_setup['session_a_id']}/messages",
        headers=_headers(chat_attachment_setup["token_a"]),
        json={
            "content": "Process my file",
            "attachments": [
                {
                    "id": uploaded.json()["id"],
                    "name": "own-for-message.csv",
                    "type": "doc",
                    "storage_path": "chat/another-user/secret.csv",
                }
            ],
        },
    )

    assert response.status_code == 201
    metadata = response.json()["user_message"]["attachment_metadata"]
    assert metadata[0]["id"] == uploaded.json()["id"]
    assert metadata[0]["storage_path"] == uploaded.json()["path"]


def test_legitimate_owner_can_upload_download_and_process_attachment(
    client: TestClient, chat_attachment_setup
):
    uploaded = _upload_attachment(
        client,
        chat_attachment_setup["token_a"],
        chat_attachment_setup["session_a_id"],
        "legitimate.csv",
        b"name,value\nlegit,1\n",
    )
    assert uploaded.status_code == 201
    body = uploaded.json()
    assert set(body) == {
        "id",
        "name",
        "type",
        "mime_type",
        "size",
        "path",
        "download_url",
    }
    assert body["path"].startswith("chat/")
    assert "?path=" not in body["download_url"]

    downloaded = client.get(
        f"/api/v1/chat/attachments/{body['id']}",
        headers=_headers(chat_attachment_setup["token_a"]),
    )
    assert downloaded.status_code == 200
    assert b"legit,1" in downloaded.content

    processed = client.post(
        f"/api/v1/chat/sessions/{chat_attachment_setup['session_a_id']}/messages",
        headers=_headers(chat_attachment_setup["token_a"]),
        json={
            "content": "Review my own attachment",
            "attachments": [
                {
                    "id": body["id"],
                    "name": body["name"],
                    "type": body["type"],
                    "storage_path": body["path"],
                }
            ],
        },
    )
    assert processed.status_code == 201
    assert processed.json()["route"] == "multimodal"


def test_text_only_chat_remains_functional(
    client: TestClient, chat_attachment_setup
):
    response = client.post(
        f"/api/v1/chat/sessions/{chat_attachment_setup['session_a_id']}/messages",
        headers=_headers(chat_attachment_setup["token_a"]),
        json={"content": "What are the walkway clearance rules?"},
    )

    assert response.status_code == 201
    assert response.json()["route"] == "policy"
    assert response.json()["assistant_message"]["content"]


def test_chat_path_resolution_rejects_traversal_and_non_chat_roots():
    with pytest.raises(BadRequestError):
        storage_service.resolve_chat_attachment_path("../outside.csv")
    with pytest.raises(BadRequestError):
        storage_service.resolve_chat_attachment_path("chat/../../outside.csv")
    with pytest.raises(BadRequestError):
        storage_service.resolve_chat_attachment_path("inspections/elsewhere/photo.jpg")


def test_chat_path_resolution_rejects_symlink_escape(tmp_path):
    chat_root = storage_service.base_dir / "chat"
    chat_root.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-secret.csv"
    outside.write_text("secret,1\n", encoding="utf-8")
    link = chat_root / f"escape-{uuid.uuid4().hex[:8]}.csv"

    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is not permitted on this platform.")

    try:
        with pytest.raises(BadRequestError):
            storage_service.resolve_chat_attachment_path(f"chat/{link.name}")
    finally:
        try:
            link.unlink(missing_ok=True)
        except OSError:
            pass
