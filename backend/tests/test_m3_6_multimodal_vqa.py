"""M3.6 Multimodal visual question answering verification tests."""

import base64
import io
import json
from pathlib import Path
import sys
import uuid

from PIL import Image, ImageDraw

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.users_sites import User

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.core import SiteSenseAgent
from genai.qa.multimodal_vqa import MultimodalVQA


def _make_sample_warehouse_photo_bytes() -> bytes:
    """Create a realistic JPEG photo depicting pallets near a walkway for testing."""
    img = Image.new("RGB", (320, 240), (200, 120, 60))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 40, 150, 210], fill=(160, 100, 40), outline=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_multimodal_vqa_passes_image_and_question_to_vision_model_with_policy():
    """Verify image payload + question + retrieved policy are passed to a vision-capable model."""
    photo_bytes = _make_sample_warehouse_photo_bytes()
    captured = {}

    def mock_vlm(prompt: str, image_b64: str, mime_type: str) -> str:
        captured["prompt"] = prompt
        captured["image_b64"] = image_b64
        captured["mime_type"] = mime_type
        return (
            "The photograph shows wooden pallets obstructing an active pedestrian walkway "
            "(1 pallet detected). Under [Warehouse_Walkway_Policy.pdf, Page 2] (Clause 2.1), "
            "pedestrian walkways must keep at least 1.2m clear width, so this arrangement is "
            "NOT acceptable and is a compliance VIOLATION."
        )

    clauses = [
        {
            "source_file": "Warehouse_Walkway_Policy.pdf",
            "page_number": 2,
            "section_heading": "Clause 2.1 - Walkway Clearance",
            "summary": "All pedestrian walkways must remain clear to 1.2m width with zero pallets stored.",
        }
    ]
    vqa = MultimodalVQA()
    res = vqa.answer_image_question(
        question="Is this acceptable under our policy?",
        image_bytes=photo_bytes,
        include_policy=True,
        visual_detections=[{"class_name": "pallet", "confidence": 0.91, "zone": "Walkway A"}],
        policy_clauses=clauses,
        vlm_fn=mock_vlm,
    )

    assert res["vlm_used"] is True
    assert res["vision_provider"] == "custom_vlm"
    assert res["compliance_verdict"] == "VIOLATION"
    assert captured["mime_type"] == "image/jpeg"
    assert base64.b64decode(captured["image_b64"]) == photo_bytes
    assert "Is this acceptable under our policy?" in captured["prompt"]
    assert "Warehouse_Walkway_Policy.pdf" in captured["prompt"]
    assert "pallet" in res["answer"].lower()
    assert "Warehouse_Walkway_Policy.pdf" in res["answer"]
    assert len(res["policy_citations"]) == 1


class _FakeStreamResponse:
    """Minimal urllib response stand-in yielding scripted byte lines."""

    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def __iter__(self):
        return iter(self._lines)


def test_stream_openai_vision_emits_tokens_live(monkeypatch):
    """OpenAI SSE deltas are forwarded to the token callback as they arrive."""
    import genai.qa.multimodal_vqa as vqa_module

    sse_lines = [
        b'data: {"choices": [{"delta": {"content": "The pallet "}}]}\n',
        b'data: {"choices": [{"delta": {"content": "blocks the walkway."}}]}\n',
        b"data: [DONE]\n",
    ]
    monkeypatch.setattr(
        vqa_module.urllib.request, "urlopen",
        lambda req, timeout=None: _FakeStreamResponse(sse_lines),
    )

    tokens = []
    text = MultimodalVQA._stream_openai_vision(
        api_key="test-key", model="gpt-4o", prompt="Describe", image_b64="QUJD",
        mime_type="image/jpeg", temperature=0.2, max_tokens=256, timeout=5,
        token_callback=tokens.append,
    )

    assert tokens == ["The pallet ", "blocks the walkway."]
    assert text == "The pallet blocks the walkway."


def test_stream_ollama_vision_emits_tokens_live(monkeypatch):
    """Ollama NDJSON fragments are forwarded to the token callback as they arrive."""
    import genai.qa.multimodal_vqa as vqa_module

    ndjson_lines = [
        b'{"response": "A worker ", "done": false}\n',
        b'{"response": "is missing a helmet.", "done": true}\n',
    ]
    monkeypatch.setattr(
        vqa_module.urllib.request, "urlopen",
        lambda req, timeout=None: _FakeStreamResponse(ndjson_lines),
    )

    tokens = []
    text = MultimodalVQA._stream_ollama_vision(
        base_url="http://localhost:11434", model="llava", prompt="Describe",
        image_b64="QUJD", timeout=5, token_callback=tokens.append,
    )

    assert tokens == ["A worker ", "is missing a helmet."]
    assert text == "A worker is missing a helmet."


def test_multimodal_vqa_optional_image_only_mode_skips_policy():
    """Verify VQA can answer purely about what is in the picture when include_policy=False."""
    photo_bytes = _make_sample_warehouse_photo_bytes()
    vqa = MultimodalVQA()
    res = vqa.answer_image_question(
        question="What objects are visible in this picture?",
        image_bytes=photo_bytes,
        include_policy=False,
        visual_detections=[{"class_name": "forklift", "confidence": 0.89}],
    )

    assert "forklift" in res["answer"].lower()
    assert res["image_metadata"]["width"] == 320
    assert res["image_metadata"]["height"] == 240
    assert res["policy_citations"] == []


def test_agent_and_api_vqa_endpoint_combine_photo_and_policy(client, monkeypatch):
    """Verify SiteSenseAgent and POST /api/v1/chat/vqa both combine photo content and retrieved policy clause."""
    sample_policy_hits = {
        "found": True,
        "results": [
            {
                "source_file": "Warehouse_Safety_Handbook.pdf",
                "page_number": 4,
                "section_heading": "Clause 4.1 - PPE Requirements",
                "summary": "Safety helmets and high-visibility vests are mandatory inside active zones.",
            }
        ],
    }
    monkeypatch.setattr(
        "agentic.tools.search_policies.search_policies",
        lambda query, clause_id=None: sample_policy_hits,
    )

    photo_bytes = _make_sample_warehouse_photo_bytes()

    # 1. Agent direct multimodal invocation with real image_bytes
    agent = SiteSenseAgent()
    agent_res = agent.run(
        question="Is this acceptable under our policy?",
        has_image=True,
        image_bytes=photo_bytes,
        visual_detections=[
            {"class_name": "person", "confidence": 0.93},
            {"class_name": "obstacle", "confidence": 0.88},
        ],
        log_run=False,
    )
    assert agent_res["route"] == "multimodal"
    assert "obstacle" in agent_res["answer"].lower() or "person" in agent_res["answer"].lower()
    assert "Warehouse_Safety_Handbook.pdf" in agent_res["answer"]
    assert "Page 4" in agent_res["answer"]

    # 2. Authenticate user and test POST /api/v1/chat/vqa multipart endpoint
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        user = User(
            email=f"vqa_field_{suffix}@sitesense.io",
            full_name="VQA Field User",
            role="field",
            password_hash=hash_password("FieldPass@2026"),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = create_access_token(subject=str(user.id), email=user.email, role="field")
    finally:
        db.close()

    headers = {"Authorization": f"Bearer {token}"}
    resp = client.post(
        "/api/v1/chat/vqa",
        headers=headers,
        files={"image": ("site_check.jpg", photo_bytes, "image/jpeg")},
        data={"question": "Is this acceptable under our policy?", "include_policy": "true"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["image_metadata"]["width"] == 320
    assert body["image_metadata"]["height"] == 240
    assert "Warehouse_Safety_Handbook.pdf" in body["answer"]
    assert "Page 4" in body["answer"]
    assert len(body["policy_citations"]) == 1

    # 3. Chat session upload + multimodal message flow
    sess_resp = client.post("/api/v1/chat/sessions", headers=headers, json={"title": "VQA Check"})
    assert sess_resp.status_code == 201
    session_id = sess_resp.json()["id"]

    up_resp = client.post(
        "/api/v1/chat/upload-attachment",
        headers=headers,
        files={"file": ("bay_photo.jpg", photo_bytes, "image/jpeg")},
        data={"session_id": session_id},
    )
    assert up_resp.status_code == 201
    att_meta = up_resp.json()

    msg_resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        headers=headers,
        json={
            "content": "Is this acceptable under our policy?",
            "attachments": [
                {
                    "id": att_meta["id"],
                    "name": att_meta["name"],
                    "type": "image",
                    "storage_path": att_meta["path"],
                    "mime_type": att_meta["mime_type"],
                }
            ],
        },
    )
    assert msg_resp.status_code == 201, msg_resp.text
    msg_data = msg_resp.json()
    assert msg_data["route"] == "multimodal"
    assert "320x240px" in msg_data["assistant_message"]["content"]
    assert "Warehouse_Safety_Handbook.pdf" in msg_data["assistant_message"]["content"]
