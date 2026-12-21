"""Tests for Feature 8.2: PII policy documentation, face blurring, document/OCR text masking, and retention purge."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import types
import uuid

import cv2
from fastapi.testclient import TestClient
import numpy as np

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Media
from app.models.users_sites import Company, Site, User
from app.services.ocr_service import OCRService
from app.services.pii_service import PIIService

BASE = get_settings().API_V1_PREFIX
PASSWORD = "SiteSense@2026"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _login(client: TestClient, email: str) -> dict:
    resp = client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_m8_2_pii_policy_documented_and_text_redaction_controls():
    policy_path = REPO_ROOT / "docs" / "pii_policy.md"
    assert policy_path.is_file()
    policy_text = policy_path.read_text(encoding="utf-8").lower()
    for term in ("face", "redaction", "retention", "deletion", "pii_retention_days", "document_retention_days"):
        assert term in policy_text

    sample = (
        "Inspector: John Doe\n"
        "Contact Ms. Jane Smith at jane.smith@example.com or +1-555-234-5678.\n"
        "Permit ID SSN 123-45-6789 approved.\n"
        "EMERGENCY EXIT KEEP CLEAR"
    )
    masked, counts = PIIService.redact_pii_text(sample)
    assert "John Doe" not in masked
    assert "Jane Smith" not in masked
    assert "jane.smith@example.com" not in masked
    assert "555-234-5678" not in masked
    assert "123-45-6789" not in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED_PHONE]" in masked
    assert "[REDACTED_ID]" in masked
    assert "[REDACTED_NAME]" in masked
    # Industrial safety signage remains intact
    assert "EMERGENCY EXIT KEEP CLEAR" in masked
    assert counts["total"] >= 5

    fields_clean, field_redactions = PIIService.redact_document_fields(
        {
            "document_number": "WP-409",
            "authorized_by": "Carlos Mendez",
            "notes": "Notify worker@factory.io immediately",
        }
    )
    assert fields_clean["document_number"] == "WP-409"
    assert fields_clean["authorized_by"] == "[REDACTED_NAME]"
    assert "[REDACTED_EMAIL]" in fields_clean["notes"]
    assert field_redactions >= 2


def test_m8_2_face_blur_redaction_and_ocr_pii_integration(tmp_path: Path, monkeypatch):
    # Create high-contrast face region image and confirm face ROI blurring mutates pixels safely
    img_path = tmp_path / "worker_face.jpg"
    img = np.full((200, 200, 3), 210, dtype=np.uint8)
    cv2.rectangle(img, (60, 40), (140, 120), (30, 30, 30), 2)
    cv2.line(img, (65, 45), (135, 115), (0, 0, 0), 3)
    cv2.line(img, (135, 45), (65, 115), (255, 255, 255), 3)
    cv2.imwrite(str(img_path), img)
    orig_roi = cv2.imread(str(img_path))[40:120, 60:140].copy()

    blur_res = PIIService.blur_faces_in_image(str(img_path), extra_boxes=[[60, 40, 140, 120]])
    assert blur_res["redacted"] is True
    assert blur_res["faces_detected"] >= 1
    blurred_roi = cv2.imread(str(img_path))[40:120, 60:140]
    assert not np.array_equal(orig_roi, blurred_roi)

    # Confirm OCRService strips personal names/emails/phones when saving OCR outputs
    monkeypatch.setattr("app.services.storage_service.storage_service.base_dir", tmp_path)
    monkeypatch.setattr("app.services.storage_service.storage_service.upload_local_file", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        OCRService,
        "_get_engine",
        classmethod(
            lambda cls: types.SimpleNamespace(
                process_image=lambda _p, save_outputs=False: types.SimpleNamespace(
                    success=True,
                    full_text="Authorized by: Alex Rivera | Phone: 555-867-5309 | EXIT",
                    extracted_text=[{"text": "EXIT", "confidence": 0.96}],
                    processing_time_ms=8.0,
                )
            )
        ),
    )
    monkeypatch.setattr(
        OCRService,
        "_translate_to_english",
        staticmethod(lambda _t: {"detected_lang": "en", "translated_text": None, "is_translated": False}),
    )
    monkeypatch.setattr(
        OCRService,
        "_get_extractor",
        classmethod(
            lambda cls: types.SimpleNamespace(
                analyze=lambda **_kw: types.SimpleNamespace(
                    inspection_id="",
                    processing_time_ms=8.0,
                    entities=[],
                    review_queue_items=[],
                    compliance_checks=[],
                    model_dump=lambda mode="json": {
                        "extracted_entities": [],
                        "compliance_checks": [],
                        "requires_human_review": False,
                    },
                )
            )
        ),
    )

    class _FakeDB:
        def query(self, *_a):
            return types.SimpleNamespace(filter=lambda *_f: types.SimpleNamespace(first=lambda: None))

        def add(self, *_a):
            return None

        def flush(self):
            return None

        def commit(self):
            return None

        def refresh(self, _obj):
            return None

    fake_media = types.SimpleNamespace(
        id=uuid.uuid4(),
        inspection_id=uuid.uuid4(),
        site_id="SITE-PII",
        uploaded_by=None,
        created_at=None,
        metadata_json={},
        filename="worker_face.jpg",
        annotated_path="worker_face.jpg",
    )
    out = OCRService.process_annotated_image(
        db=_FakeDB(),
        media=fake_media,
        annotated_image_path=str(img_path),
        site_id="SITE-PII",
    )
    assert "Alex Rivera" not in out["full_text"]
    assert "555-867-5309" not in out["full_text"]
    assert "[REDACTED_NAME]" in out["full_text"]
    assert "[REDACTED_PHONE]" in out["full_text"]
    assert "EXIT" in out["full_text"]


def test_m8_2_retention_purge_endpoint_anonymizes_expired_media_and_enforces_admin_rbac(client: TestClient):
    suffix = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        comp = Company(name=f"PII Corp {suffix}", code=f"PII{suffix[:4].upper()}")
        db.add(comp)
        db.flush()
        site = Site(name=f"PII Site {suffix}", type="warehouse", company_id=comp.id, active=True)
        db.add(site)
        db.flush()
        admin = User(
            name="PII Admin",
            email=f"pii_admin_{suffix}@sitesense.test",
            role="admin",
            company_id=comp.id,
            site_id=site.id,
            password_hash=hash_password(PASSWORD),
        )
        field = User(
            name="PII Field",
            email=f"pii_fld_{suffix}@sitesense.test",
            role="field",
            company_id=comp.id,
            site_id=site.id,
            password_hash=hash_password(PASSWORD),
        )
        db.add_all([admin, field])
        db.flush()

        insp = Inspection(site_id=site.id, user_id=field.id, status="completed")
        db.add(insp)
        db.flush()

        old_ts = datetime.now(timezone.utc) - timedelta(days=120)
        old_media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            type="image",
            path="pii/old.jpg",
            filename="old.jpg",
            mime_type="image/jpeg",
            uploaded_by=field.id,
            is_active=True,
            metadata_json={"gps": {"lat": 37.7, "lon": -122.4}, "user_agent": "MobileSafari"},
            created_at=old_ts,
        )
        db.add(old_media)
        db.commit()
        old_media_id = old_media.id
        admin_email = admin.email
        field_email = field.email
    finally:
        db.close()

    admin_hdrs = _login(client, admin_email)
    field_hdrs = _login(client, field_email)

    assert client.post(f"{BASE}/admin/privacy/purge", headers=field_hdrs).status_code == 403
    purge_resp = client.post(f"{BASE}/admin/privacy/purge", headers=admin_hdrs)
    assert purge_resp.status_code == 200, purge_resp.text
    assert purge_resp.json()["deactivated_media_records"] >= 1

    verify_db = SessionLocal()
    try:
        refreshed = (
            verify_db.query(Media)
            .execution_options(include_inactive=True)
            .filter(Media.id == old_media_id)
            .one()
        )
        assert refreshed.is_active is False
        assert "gps" not in (refreshed.metadata_json or {})
        assert "user_agent" not in (refreshed.metadata_json or {})
        assert (refreshed.metadata_json or {}).get("pii_purged_at")
    finally:
        verify_db.close()
