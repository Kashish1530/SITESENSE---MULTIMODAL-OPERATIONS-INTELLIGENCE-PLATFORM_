import time
import uuid

import cv2
import numpy as np

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models import Company, Finding, Inspection, Site, User
from app.workers import image_tasks


def _setup_site_and_inspection():
    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        company = Company(
            id=uuid.uuid4(),
            name=f"M15 Co {suffix}",
            code=f"M15{suffix.upper()}",
        )
        admin = User(
            id=uuid.uuid4(),
            name="M15 Admin",
            email=f"m15_admin_{suffix}@sitesense.io",
            role="admin",
            password_hash=hash_password("SiteSense@2026"),
            company_id=company.id,
        )
        site = Site(
            id=uuid.uuid4(),
            name=f"M15 Quality Gate Site {suffix}",
            type="warehouse",
            location="Dock 4",
            active=True,
            company_id=company.id,
        )
        db.add(company)
        db.flush()
        db.add_all([admin, site])
        db.flush()
        insp = Inspection(site_id=site.id, user_id=admin.id, status="pending", summary="M1.5 Quality Gate Audit")
        db.add(insp)
        db.commit()
        return {
            "headers": {"Authorization": f"Bearer {create_access_token(admin.id, admin.email, admin.role)}"},
            "insp_id": str(insp.id),
        }


def _sharp_scene_jpg_bytes() -> bytes:
    img = np.full((320, 480, 3), 210, dtype=np.uint8)
    for x in range(20, 460, 40):
        cv2.rectangle(img, (x, 30), (x + 22, 170), (30, 60, 180), 3)
    cv2.putText(img, "SAFETY HELMET ZONE", (35, 250), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (15, 15, 15), 3)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def _blurred_scene_jpg_bytes() -> bytes:
    sharp = cv2.imdecode(np.frombuffer(_sharp_scene_jpg_bytes(), np.uint8), cv2.IMREAD_COLOR)
    blurred = cv2.GaussianBlur(sharp, (35, 35), sigmaX=10.0)
    ok, buf = cv2.imencode(".jpg", blurred, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def _dark_jpg_bytes() -> bytes:
    dark = np.full((240, 320, 3), 6, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", dark, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    assert ok
    return buf.tobytes()


def test_m1_5_flags_blurred_corrupt_dark_and_duplicate_and_blocks_silent_analysis(client, monkeypatch):
    ctx = _setup_site_and_inspection()
    headers = ctx["headers"]
    insp_id = ctx["insp_id"]

    analyzed_media_ids: list[str] = []

    def tracking_pipeline(db, media_id, current_user, progress_callback=None, **kwargs):
        analyzed_media_ids.append(str(media_id))
        return {"media_id": str(media_id), "total_doc_chunks": 0, "total_detections": 1, "ocr_reports_count": 0}

    monkeypatch.setattr(image_tasks, "run_single_media_pipeline", tracking_pipeline)

    sharp_bytes = _sharp_scene_jpg_bytes()
    blurred_bytes = _blurred_scene_jpg_bytes()
    dark_bytes = _dark_jpg_bytes()
    corrupt_bytes = b"NOT_A_VALID_JPEG_BINARY_CORRUPT_DATA_12345"

    # 1. Deliberately blurred single upload -> flagged ('blurry'), job_id=None, not processed silently
    up_blur = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_id},
        files={"file": ("blurry_site.jpg", blurred_bytes, "image/jpeg")},
        headers=headers,
    )
    assert up_blur.status_code == 201
    blur_body = up_blur.json()
    assert blur_body["job_id"] is None
    assert blur_body["media"]["quality_flag"] == "blurry"
    assert "blurry" in (blur_body["media"]["quality_reason"] or "").lower()
    assert blur_body["media"]["id"] not in analyzed_media_ids

    # Manual /detect on flagged blurry image refuses to emit misleading compliant findings
    det_blur = client.post(
        f"/api/v1/media/{blur_body['media']['id']}/detect",
        json={"confidence_threshold": 0.25, "iou_threshold": 0.45, "save_annotated": False},
        headers=headers,
    )
    assert det_blur.status_code == 200
    assert det_blur.json()["skipped_by_quality_gate"] is True
    assert det_blur.json()["quality_flag"] == "blurry"

    # 2. Corrupt file single upload -> flagged ('corrupt'), persisted in metadata, job_id=None
    up_corrupt = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_id},
        files={"file": ("corrupt_capture.jpg", corrupt_bytes, "image/jpeg")},
        headers=headers,
    )
    assert up_corrupt.status_code == 201
    corrupt_body = up_corrupt.json()
    assert corrupt_body["job_id"] is None
    assert corrupt_body["media"]["quality_flag"] == "corrupt"
    assert "corrupt" in (corrupt_body["media"]["quality_reason"] or "").lower()

    got_corrupt = client.get(f"/api/v1/media/{corrupt_body['media']['id']}", headers=headers)
    assert got_corrupt.status_code == 200
    assert got_corrupt.json()["quality_flag"] == "corrupt"

    # 3. Too dark single upload -> flagged ('too_dark'), job_id=None
    up_dark = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_id},
        files={"file": ("dark_tunnel.jpg", dark_bytes, "image/jpeg")},
        headers=headers,
    )
    assert up_dark.status_code == 201
    dark_body = up_dark.json()
    assert dark_body["job_id"] is None
    assert dark_body["media"]["quality_flag"] == "too_dark"
    assert "dark" in (dark_body["media"]["quality_reason"] or "").lower()

    # 4. Mixed batch upload: 1 sharp + 1 blurry + 1 corrupt + 1 duplicate-of-sharp
    # Only the 1 sharp image enters the async analysis job; the others are flagged & withheld
    batch_res = client.post(
        "/api/v1/media/batch-upload",
        data={"inspection_id": insp_id},
        files=[
            ("files", ("sharp_ok.jpg", sharp_bytes, "image/jpeg")),
            ("files", ("dup_sharp.jpg", sharp_bytes, "image/jpeg")),
            ("files", ("batch_blur.jpg", blurred_bytes, "image/jpeg")),
            ("files", ("batch_corrupt.pdf", b"corrupt-pdf-bytes-no-header", "application/pdf")),
        ],
        headers=headers,
    )
    assert batch_res.status_code == 201
    batch_body = batch_res.json()
    assert batch_body["total_uploaded"] == 4
    assert batch_body["flagged_count"] == 3
    flagged_flags = {f["filename"]: f["quality_flag"] for f in batch_body["flagged"]}
    assert flagged_flags == {
        "dup_sharp.jpg": "duplicate",
        "batch_blur.jpg": "blurry",
        "batch_corrupt.pdf": "corrupt",
    }

    job_id = batch_body["job_id"]
    assert job_id is not None
    final_job = None
    for _ in range(40):
        poll = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert poll.status_code == 200
        if poll.json()["status"] == "completed":
            final_job = poll.json()
            break
        time.sleep(0.05)
    assert final_job is not None
    assert final_job["result_payload"]["processed_count"] == 1
    sharp_id = next(u["id"] for u in batch_body["uploaded"] if u["filename"] == "sharp_ok.jpg")
    assert analyzed_media_ids == [sharp_id]

    # Verify no silent Finding rows were written for any flagged blurry/corrupt/dark media
    with SessionLocal() as db:
        flagged_findings = (
            db.query(Finding)
            .filter(Finding.media_id == uuid.UUID(blur_body["media"]["id"]))
            .count()
        )
        assert flagged_findings == 0
