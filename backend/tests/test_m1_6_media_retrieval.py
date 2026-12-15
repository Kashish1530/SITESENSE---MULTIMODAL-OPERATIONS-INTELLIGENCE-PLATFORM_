import uuid

import cv2
import numpy as np

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models import Inspection, Site, User
from app.models.users_sites import Company
from app.services.detection_service import DetectionService
from app.services.media_service import MediaService


def _sharp_png_bytes() -> bytes:
    img = np.full((240, 360, 3), 210, dtype=np.uint8)
    cv2.rectangle(img, (25, 30), (140, 180), (40, 90, 200), 3)
    cv2.putText(img, "ZONE 1 ENTRY", (35, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (15, 15, 15), 2)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_m1_6_original_and_annotated_retrieval_with_cross_site_rbac(client, monkeypatch):
    monkeypatch.setattr(MediaService, "_enqueue_image_job", classmethod(lambda cls, **kwargs: None))

    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        pw = hash_password("SiteSense@2026")

        # Privileged users fail closed without a resolvable company (deps
        # semantics): bind admin + both sites to one shared company so the
        # admin retains legitimate same-company cross-site access.
        company = Company(name=f"M16 Co {suffix}", code=f"M16{suffix.upper()}")
        db.add(company)
        db.flush()

        admin = User(id=uuid.uuid4(), name="M16 Admin", email=f"m16_admin_{suffix}@sitesense.io", role="admin", company_id=company.id, password_hash=pw)
        field_a = User(id=uuid.uuid4(), name="M16 Field A", email=f"m16_fa_{suffix}@sitesense.io", role="field", password_hash=pw)
        field_b = User(id=uuid.uuid4(), name="M16 Field B", email=f"m16_fb_{suffix}@sitesense.io", role="field", password_hash=pw)
        reviewer_b = User(id=uuid.uuid4(), name="M16 Reviewer B", email=f"m16_rb_{suffix}@sitesense.io", role="reviewer", password_hash=pw)

        site_a = Site(id=uuid.uuid4(), name=f"M16 Site A {suffix}", type="warehouse", location="North", company_id=company.id, active=True)
        site_b = Site(id=uuid.uuid4(), name=f"M16 Site B {suffix}", type="factory", location="South", company_id=company.id, active=True)
        db.add_all([admin, field_a, field_b, reviewer_b, site_a, site_b])
        db.flush()

        field_a.site_id = site_a.id
        field_b.site_id = site_b.id
        reviewer_b.site_id = site_b.id

        insp_a = Inspection(site_id=site_a.id, user_id=field_a.id, status="pending", summary="Site A Evidence")
        insp_b = Inspection(site_id=site_b.id, user_id=field_b.id, status="pending", summary="Site B Evidence")
        db.add_all([insp_a, insp_b])
        db.commit()

        admin_h = {"Authorization": f"Bearer {create_access_token(admin.id, admin.email, admin.role)}"}
        field_a_h = {"Authorization": f"Bearer {create_access_token(field_a.id, field_a.email, field_a.role)}"}
        field_b_h = {"Authorization": f"Bearer {create_access_token(field_b.id, field_b.email, field_b.role)}"}
        rev_b_h = {"Authorization": f"Bearer {create_access_token(reviewer_b.id, reviewer_b.email, reviewer_b.role)}"}
        site_a_id = str(site_a.id)
        insp_a_id = str(insp_a.id)
        insp_b_id = str(insp_b.id)

    # 1. Field user on Site A uploads an image (and another unannotated image on Site A)
    png_bytes = _sharp_png_bytes()
    up_res = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_a_id},
        files={"file": ("bay_cam.png", png_bytes, "image/png")},
        headers=field_a_h,
    )
    assert up_res.status_code == 201
    media_id = up_res.json()["media"]["id"]

    # Unannotated media -> /annotated returns 404 rather than leaking unannotated bytes
    assert client.get(f"/api/v1/media/{media_id}/annotated", headers=field_a_h).status_code == 404

    # 2. Generate annotated artifact on Site A's PNG upload (outputs annotated_<id>.jpg)
    monkeypatch.setattr(
        DetectionService,
        "run_inference_on_file",
        classmethod(
            lambda cls, path, conf_threshold=0.25, iou_threshold=0.45: (
                [{"class_name": "person", "confidence": 0.91, "bbox": [20.0, 20.0, 120.0, 160.0]}],
                9.5,
            )
        ),
    )
    det_res = client.post(
        f"/api/v1/media/{media_id}/detect",
        json={"confidence_threshold": 0.25, "iou_threshold": 0.45, "save_annotated": True},
        headers=field_a_h,
    )
    assert det_res.status_code == 200
    assert det_res.json()["annotated_media_url"] == f"/api/v1/media/{media_id}/annotated"

    # Also create a Site B media item so Site B user's list contains something non-empty
    up_b = client.post(
        "/api/v1/media/upload",
        data={"inspection_id": insp_b_id},
        files={"file": ("site_b_doc.txt", b"Site B safety log", "text/plain")},
        headers=field_b_h,
    )
    assert up_b.status_code == 201
    site_b_media_id = up_b.json()["media"]["id"]

    # 3. Permitted user (Site A field user) retrieves metadata, original PNG, and annotated JPG
    meta_a = client.get(f"/api/v1/media/{media_id}", headers=field_a_h)
    assert meta_a.status_code == 200
    assert meta_a.json()["is_annotated"] is True
    assert meta_a.json()["annotated_url"] == f"/api/v1/media/{media_id}/annotated"

    orig_a = client.get(f"/api/v1/media/{media_id}/download", headers=field_a_h)
    assert orig_a.status_code == 200
    assert "image/png" in orig_a.headers["content-type"]
    assert orig_a.content == png_bytes

    ann_a = client.get(f"/api/v1/media/{media_id}/annotated", headers=field_a_h)
    assert ann_a.status_code == 200
    assert "image/jpeg" in ann_a.headers["content-type"]
    assert len(ann_a.content) > 0 and ann_a.content != png_bytes

    insp_list_a = client.get(f"/api/v1/inspections/{insp_a_id}/media", headers=field_a_h)
    assert insp_list_a.status_code == 200
    assert any(item["id"] == media_id and item["annotated_url"] for item in insp_list_a.json())

    # 4. Users from Site B (both field & reviewer roles) CANNOT retrieve any Site A media
    for forbidden_headers in (field_b_h, rev_b_h):
        assert client.get(f"/api/v1/media/{media_id}", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/media/{media_id}/download", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/media/{media_id}/file", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/media/{media_id}/annotated", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/media/{media_id}/ocr", headers=forbidden_headers).status_code == 403
        assert client.post(f"/api/v1/media/{media_id}/ocr", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/inspections/{insp_a_id}/media", headers=forbidden_headers).status_code == 403
        assert client.get(f"/api/v1/media?site_id={site_a_id}", headers=forbidden_headers).status_code == 403

        scoped_list = client.get("/api/v1/media", headers=forbidden_headers)
        assert scoped_list.status_code == 200
        returned_ids = {item["id"] for item in scoped_list.json()["items"]}
        assert media_id not in returned_ids
        assert site_b_media_id in returned_ids

    # 5. Admin retains legitimate cross-site retrieval access
    assert client.get(f"/api/v1/media/{media_id}/annotated", headers=admin_h).status_code == 200
    assert client.get(f"/api/v1/media/{site_b_media_id}/download", headers=admin_h).status_code == 200
