"""Tests for Feature 5.6: Per-user and per-endpoint rate limiting & daily quotas."""

import io
from pathlib import Path
import sys
import uuid

from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import settings as settings_mod
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection
from app.models.users_sites import Company, Site, User
from app.services.rate_limit_service import RateLimitService


def _make_jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color=(180, 180, 180)).save(buf, format="JPEG")
    return buf.getvalue()


def test_agent_endpoint_per_user_and_per_endpoint_rate_limit(client: TestClient, monkeypatch):
    """Exceeding agent limit returns 429 with clear error + headers without affecting other users or endpoints."""
    RateLimitService.reset()
    s = settings_mod.get_settings()
    monkeypatch.setattr(s, "RATE_LIMIT_AGENT_PER_USER", 2)
    monkeypatch.setattr(s, "QUOTA_DAILY_AGENT_REQUESTS_PER_USER", 10)
    monkeypatch.setattr(s, "RATE_LIMIT_GENERAL_PER_USER", 100)

    db = SessionLocal()
    try:
        _suffix = uuid.uuid4().hex[:6]
        company = Company(name=f"Rate Limit Co {_suffix}", code=f"RLC{_suffix.upper()}")
        db.add(company)
        db.flush()
        site = Site(name=f"Rate Limit Agent Site {_suffix}", type="warehouse", location="Bay 1", company_id=company.id)
        user_a = User(
            email=f"rla_{_suffix}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Rate User A",
            role="manager",
            company_id=company.id,
        )
        user_b = User(
            email=f"rlb_{_suffix}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Rate User B",
            role="manager",
            company_id=company.id,
        )
        db.add_all([site, user_a, user_b])
        db.commit()
        db.refresh(site)
        db.refresh(user_a)
        db.refresh(user_b)

        hdrs_a = {"Authorization": f"Bearer {create_access_token(str(user_a.id), user_a.email, 'manager')}"}
        hdrs_b = {"Authorization": f"Bearer {create_access_token(str(user_b.id), user_b.email, 'manager')}"}
        site_id = str(site.id)
    finally:
        db.close()

    sess_a = client.post("/api/v1/chat/sessions", headers=hdrs_a, json={"title": "RL A", "site_id": site_id})
    sess_b = client.post("/api/v1/chat/sessions", headers=hdrs_b, json={"title": "RL B", "site_id": site_id})
    assert sess_a.status_code == 201
    assert sess_b.status_code == 201
    sid_a = sess_a.json()["id"]
    sid_b = sess_b.json()["id"]

    # 1 & 2 succeed with rate-limit headers
    r1 = client.post(f"/api/v1/chat/sessions/{sid_a}/messages", headers=hdrs_a, json={"content": "PPE policy?"})
    assert r1.status_code == 201
    assert r1.headers.get("X-RateLimit-Limit") == "2"
    assert r1.headers.get("X-RateLimit-Remaining") == "1"

    r2 = client.post(f"/api/v1/chat/sessions/{sid_a}/messages", headers=hdrs_a, json={"content": "Walkway rule?"})
    assert r2.status_code == 201
    assert r2.headers.get("X-RateLimit-Remaining") == "0"

    # 3rd agent request for User A exceeds per-user agent limit -> clear 429 error
    r3 = client.post(f"/api/v1/chat/sessions/{sid_a}/messages", headers=hdrs_a, json={"content": "One too many"})
    assert r3.status_code == 429
    err_body = r3.json()["error"]
    assert err_body["code"] == "RATE_LIMIT_EXCEEDED"
    assert "rate limit exceeded" in err_body["message"].lower()
    assert r3.headers.get("Retry-After") is not None

    # Service NOT degraded for User B (per-user isolation)
    rb = client.post(f"/api/v1/chat/sessions/{sid_b}/messages", headers=hdrs_b, json={"content": "PPE policy?"})
    assert rb.status_code == 201

    # User A can still call non-agent endpoints & inspect quota snapshot (per-endpoint isolation)
    sites_a = client.get("/api/v1/sites", headers=hdrs_a)
    assert sites_a.status_code == 200
    quotas_a = client.get("/api/v1/auth/quotas", headers=hdrs_a)
    assert quotas_a.status_code == 200
    assert quotas_a.json()["buckets"]["agent"]["window_remaining"] == 0
    assert quotas_a.json()["buckets"]["agent"]["daily_used"] == 2

    RateLimitService.reset()


def test_upload_rate_limit_batch_limit_and_daily_quota(client: TestClient, monkeypatch):
    """Upload endpoints enforce per-user rate limit, max batch size, and daily file quota."""
    RateLimitService.reset()
    s = settings_mod.get_settings()
    monkeypatch.setattr(s, "RATE_LIMIT_UPLOAD_PER_USER", 5)
    monkeypatch.setattr(s, "QUOTA_DAILY_UPLOAD_FILES_PER_USER", 3)
    monkeypatch.setattr(s, "MAX_BATCH_UPLOAD_FILES", 2)
    monkeypatch.setattr(s, "RATE_LIMIT_GENERAL_PER_USER", 100)

    db = SessionLocal()
    try:
        site = Site(name="Upload Quota Site", type="warehouse", location="Dock 9")
        user = User(
            email=f"upq_{uuid.uuid4().hex[:6]}@sitesense.io",
            hashed_password=hash_password("SiteSense@2026"),
            full_name="Quota Uploader",
            role="field",
        )
        db.add_all([site, user])
        db.flush()
        user.site_id = site.id
        insp = Inspection(site_id=site.id, user_id=user.id, status="pending")
        db.add(insp)
        db.commit()

        insp_id = str(insp.id)
        hdrs = {"Authorization": f"Bearer {create_access_token(str(user.id), user.email, 'field')}"}
    finally:
        db.close()

    img_bytes = _make_jpeg_bytes()

    # 1. Batch exceeding MAX_BATCH_UPLOAD_FILES (2) returns 429 cleanly
    oversized_batch = [
        ("files", ("f1.jpg", img_bytes, "image/jpeg")),
        ("files", ("f2.jpg", img_bytes, "image/jpeg")),
        ("files", ("f3.jpg", img_bytes, "image/jpeg")),
    ]
    b_res = client.post(
        "/api/v1/media/batch-upload",
        headers=hdrs,
        data={"inspection_id": insp_id},
        files=oversized_batch,
    )
    assert b_res.status_code == 429
    assert b_res.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert "batch upload limit exceeded" in b_res.json()["error"]["message"].lower()

    # Reset after batch request (which consumed 1 rate/quota slot before upload_batch check) and test daily quota=3
    RateLimitService.reset()

    for idx in range(3):
        u_res = client.post(
            "/api/v1/chat/upload-attachment",
            headers=hdrs,
            files={"file": (f"att_{idx}.jpg", img_bytes, "image/jpeg")},
        )
        assert u_res.status_code == 201

    # 4th upload hits daily quota limit (3 files/day)
    q_res = client.post(
        "/api/v1/chat/upload-attachment",
        headers=hdrs,
        files={"file": ("att_4.jpg", img_bytes, "image/jpeg")},
    )
    assert q_res.status_code == 429
    assert q_res.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert "daily" in q_res.json()["error"]["message"].lower()
    assert q_res.headers.get("X-Quota-Limit") == "3"
    assert q_res.headers.get("X-Quota-Remaining") == "0"

    RateLimitService.reset()
