"""End-to-end acceptance tests for M1.1 (Multi-format 15+1+1 batch upload), M1.2 (Metadata capture & pipeline provenance), and M1.8 (Site-scoped query & worker isolation)."""

import io
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models import Company, Detection, Finding, Inspection, Job, Media, Report, Rule, Site, User
from app.services.detection_service import DetectionService
from app.services.media_service import MediaService
from app.services.storage_service import storage_service
from app.workers import image_tasks

settings = get_settings()


def _sharp_jpeg_bytes(seed: int = 0) -> bytes:
    """Create a distinct sharp JPEG image that passes the quality gate."""
    img = np.full((240, 360, 3), 210, dtype=np.uint8)
    for x in range(15, 340, 35):
        cv2.rectangle(img, (x, 25), (x + 18, 150), (30 + (seed % 70), 80, 180), 3)
    cv2.putText(img, f"SITE CAM {seed}", (25, 205), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (15, 15, 15), 2)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
    assert ok
    return buf.tobytes()


def _tiny_mp4_bytes(tmp_path) -> bytes:
    """Create a valid tiny MP4 video payload."""
    vid_path = tmp_path / "sample_site.mp4"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 2.0, (160, 120))
    assert writer.isOpened()
    for idx in range(4):
        frame = np.full((120, 160, 3), 40 + idx * 35, dtype=np.uint8)
        cv2.putText(frame, f"F{idx}", (20, 65), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        writer.write(frame)
    writer.release()
    return vid_path.read_bytes()


def _tiny_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _tiny_docx_bytes(text_body: str = "Daily PPE safety permit log") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/contentTypes">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text_body}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def _setup_two_site_context():
    with SessionLocal() as db:
        suffix = uuid.uuid4().hex[:6]
        pw = hash_password("SiteSense@2026")
        company = Company(name=f"M1 Acc Co {suffix}", code=f"M1A{suffix.upper()}")
        db.add(company)
        db.flush()

        site_a = Site(name=f"Alpha Plant {suffix}", type="warehouse", location="North", company_id=company.id, active=True)
        site_b = Site(name=f"Beta Plant {suffix}", type="construction", location="South", company_id=company.id, active=True)
        db.add_all([site_a, site_b])
        db.flush()

        user_a = User(
            name="Field Alpha",
            email=f"m1_fa_{suffix}@sitesense.io",
            role="field",
            company_id=company.id,
            site_id=site_a.id,
            password_hash=pw,
        )
        user_b = User(
            name="Field Beta",
            email=f"m1_fb_{suffix}@sitesense.io",
            role="field",
            company_id=company.id,
            site_id=site_b.id,
            password_hash=pw,
        )
        mgr = User(
            name="Mgr M1",
            email=f"m1_mgr_{suffix}@sitesense.io",
            role="manager",
            company_id=company.id,
            password_hash=pw,
        )
        rule = Rule(
            name=f"Helmet Policy {suffix}",
            description="Mandatory helmet check",
            rule_type="required_object",
            parameters={"required": ["safety_helmet"]},
            policy_ref="SAF-M1",
            severity="high",
        )
        db.add_all([user_a, user_b, mgr, rule])
        db.flush()

        insp_a = Inspection(site_id=site_a.id, user_id=user_a.id, status="pending", summary="Alpha Audit")
        insp_b = Inspection(site_id=site_b.id, user_id=user_b.id, status="pending", summary="Beta Audit")
        db.add_all([insp_a, insp_b])
        db.commit()

        return {
            "site_a_id": str(site_a.id),
            "site_b_id": str(site_b.id),
            "user_a_id": str(user_a.id),
            "user_b_id": str(user_b.id),
            "insp_a_id": str(insp_a.id),
            "insp_b_id": str(insp_b.id),
            "rule_id": str(rule.id),
            "user_a_headers": {"Authorization": f"Bearer {create_access_token(user_a.id, user_a.email, user_a.role)}"},
            "user_b_headers": {"Authorization": f"Bearer {create_access_token(user_b.id, user_b.email, user_b.role)}"},
            "mgr_headers": {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.email, mgr.role)}"},
        }


def test_m1_1_single_submission_15_images_1_video_1_pdf_and_docx(client: TestClient, tmp_path, monkeypatch):
    """Acceptance 1.1: Upload 15 images, 1 video, 1 PDF (+ DOCX) in one submission; all register in media with retrievable paths."""
    monkeypatch.setattr(
        image_tasks,
        "run_single_media_pipeline",
        lambda db, media_id, current_user, progress_callback=None, **kwargs: {
            "media_id": str(media_id),
            "total_detections": 0,
            "ocr_reports_count": 0,
            "total_doc_chunks": 0,
        },
    )
    ctx = _setup_two_site_context()

    files = [
        ("files", (f"bay_{idx:02d}.jpg", _sharp_jpeg_bytes(idx + 1), "image/jpeg"))
        for idx in range(15)
    ]
    files.append(("files", ("walkthrough.mp4", _tiny_mp4_bytes(tmp_path), "video/mp4")))
    files.append(("files", ("safety_log.pdf", _tiny_pdf_bytes(), "application/pdf")))
    files.append(("files", ("shift_notes.docx", _tiny_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")))

    res = client.post(
        f"{settings.API_V1_PREFIX}/media/batch-upload",
        headers=ctx["user_a_headers"],
        data={
            "inspection_id": ctx["insp_a_id"],
            "device_type": "Mobile Field Device",
            "gps_latitude": "19.0760",
            "gps_longitude": "72.8777",
        },
        files=files,
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["total_uploaded"] == 18
    assert body["errors"] == []
    assert body["flagged"] == []

    type_counts = {"image": 0, "video": 0, "doc": 0}
    for item in body["uploaded"]:
        type_counts[item["type"]] += 1
        assert storage_service.file_exists(item["path"]) is True
        dl = client.get(
            f"{settings.API_V1_PREFIX}/media/{item['id']}/download",
            headers=ctx["user_a_headers"],
        )
        assert dl.status_code == 200
        assert len(dl.content) > 0

    assert type_counts == {"image": 15, "video": 1, "doc": 2}

    with SessionLocal() as db:
        rows = db.query(Media).filter(Media.inspection_id == uuid.UUID(ctx["insp_a_id"])).all()
        assert len(rows) == 18
        assert all(str(row.site_id) == ctx["site_a_id"] for row in rows)


def test_m1_2_metadata_capture_filtering_and_pipeline_traceability(client: TestClient, monkeypatch):
    """Acceptance 1.2: Site, user, timestamp, device_type, GPS stored, queryable by site+date range, and traced to detections & findings."""
    monkeypatch.setattr(MediaService, "_enqueue_image_job", classmethod(lambda cls, **kwargs: None))
    ctx = _setup_two_site_context()

    captured_iso = "2026-12-10T09:15:00+00:00"
    up_res = client.post(
        f"{settings.API_V1_PREFIX}/media/upload",
        headers=ctx["user_a_headers"],
        data={
            "inspection_id": ctx["insp_a_id"],
            "device_type": "Drone",
            "gps_latitude": "21.1458",
            "gps_longitude": "79.0882",
            "captured_at": captured_iso,
        },
        files={"file": ("drone_bay.jpg", _sharp_jpeg_bytes(99), "image/jpeg")},
    )
    assert up_res.status_code == 201, up_res.text
    media_payload = up_res.json()["media"]
    media_id = media_payload["id"]
    assert media_payload["site_id"] == ctx["site_a_id"]
    assert media_payload["uploaded_by"] == ctx["user_a_id"]
    assert media_payload["metadata"]["device_type"] == "Drone"
    assert media_payload["metadata"]["captured_at"] == captured_iso
    assert media_payload["metadata"]["gps"] == {
        "latitude": 21.1458,
        "longitude": 79.0882,
        "source": "client",
    }

    # Date + site filter returns uploaded media
    today = datetime.now(timezone.utc).date().isoformat()
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    past_start = "2020-01-01"
    past_end = "2020-01-02"

    list_match = client.get(
        f"{settings.API_V1_PREFIX}/media?site_id={ctx['site_a_id']}&start_date={today}&end_date={tomorrow}",
        headers=ctx["user_a_headers"],
    )
    assert list_match.status_code == 200
    assert any(item["id"] == media_id for item in list_match.json()["items"])

    list_empty = client.get(
        f"{settings.API_V1_PREFIX}/media?site_id={ctx['site_a_id']}&start_date={past_start}&end_date={past_end}",
        headers=ctx["user_a_headers"],
    )
    assert list_empty.status_code == 200
    assert all(item["id"] != media_id for item in list_empty.json()["items"])

    # Run detection -> verifies metadata propagates to Detection and Finding responses
    monkeypatch.setattr(
        DetectionService,
        "run_parallel_detection_and_classification",
        classmethod(
            lambda cls, path, conf_threshold=0.25, iou_threshold=0.45: (
                [{"class_name": "person", "confidence": 0.94, "bbox": [20.0, 20.0, 120.0, 180.0], "class_id": 0}],
                8.2,
                {"predicted_class": "clear", "is_obstacle": False, "confidence": 0.95},
            )
        ),
    )
    det_res = client.post(
        f"{settings.API_V1_PREFIX}/media/{media_id}/detect",
        json={"confidence_threshold": 0.25, "iou_threshold": 0.45, "save_annotated": True},
        headers=ctx["user_a_headers"],
    )
    assert det_res.status_code == 200, det_res.text
    det_body = det_res.json()
    assert det_body["media_metadata"]["site_id"] == ctx["site_a_id"]
    assert det_body["media_metadata"]["uploaded_by"] == ctx["user_a_id"]
    assert det_body["media_metadata"]["device_type"] == "Drone"
    assert det_body["media_metadata"]["gps"]["latitude"] == 21.1458
    assert det_body["media_metadata"]["gps"]["longitude"] == 79.0882

    det_list = client.get(
        f"{settings.API_V1_PREFIX}/detections?site_id={ctx['site_a_id']}",
        headers=ctx["user_a_headers"],
    )
    assert det_list.status_code == 200, det_list.text
    assert any(
        d["media_id"] == media_id
        and d["media_metadata"]["device_type"] == "Drone"
        and d["media_metadata"]["gps"]["latitude"] == 21.1458
        and d["media_metadata"]["gps"]["longitude"] == 79.0882
        for d in det_list.json()["items"]
    )

    find_list = client.get(
        f"{settings.API_V1_PREFIX}/findings?site_id={ctx['site_a_id']}",
        headers=ctx["user_a_headers"],
    )
    assert find_list.status_code == 200, find_list.text
    assert any(
        f.get("media_id") == media_id
        and f["media_metadata"]["device_type"] == "Drone"
        and f["media_metadata"]["uploaded_by"] == ctx["user_a_id"]
        and f["media_metadata"]["gps"]["latitude"] == 21.1458
        and f["media_metadata"]["gps"]["longitude"] == 79.0882
        for f in find_list.json()["items"]
    )


def test_m1_8_site_scoped_queries_and_worker_isolation(client: TestClient, monkeypatch):
    """Acceptance 1.8: Site A queries & background worker processes cannot read or mutate Site B records across media, inspections, detections, findings, and reports."""
    monkeypatch.setattr(MediaService, "_enqueue_image_job", classmethod(lambda cls, **kwargs: None))
    ctx = _setup_two_site_context()

    # Create records in Site B owned by User B
    up_b = client.post(
        f"{settings.API_V1_PREFIX}/media/upload",
        headers=ctx["user_b_headers"],
        data={"inspection_id": ctx["insp_b_id"], "device_type": "SiteB Cam"},
        files={"file": ("site_b_cam.jpg", _sharp_jpeg_bytes(77), "image/jpeg")},
    )
    assert up_b.status_code == 201
    media_b_id = up_b.json()["media"]["id"]

    with SessionLocal() as db:
        det_b = Detection(
            media_id=uuid.UUID(media_b_id),
            site_id=uuid.UUID(ctx["site_b_id"]),
            user_id=uuid.UUID(ctx["user_b_id"]),
            class_name="forklift",
            confidence=0.91,
            bounding_box=[10.0, 10.0, 80.0, 80.0],
        )
        finding_b = Finding(
            inspection_id=uuid.UUID(ctx["insp_b_id"]),
            site_id=uuid.UUID(ctx["site_b_id"]),
            media_id=uuid.UUID(media_b_id),
            rule_id=uuid.UUID(ctx["rule_id"]),
            status="fail",
            severity="high",
            evidence_ids=[media_b_id],
            reasoning="Site B confidential finding",
        )
        report_b = Report(
            inspection_id=uuid.UUID(ctx["insp_b_id"]),
            site_id=uuid.UUID(ctx["site_b_id"]),
            file_path="storage/reports/site_b_only.pdf",
            format="pdf",
            status="completed",
            summary="Site B Confidential Report",
        )
        job_a = Job(
            inspection_id=uuid.UUID(ctx["insp_a_id"]),
            site_id=uuid.UUID(ctx["site_a_id"]),
            user_id=uuid.UUID(ctx["user_a_id"]),
            job_type="image_batch",
            status="queued",
            progress=0,
        )
        db.add_all([det_b, finding_b, report_b, job_a])
        db.commit()
        finding_b_id = str(finding_b.id)
        report_b_id = str(report_b.id)
        job_a_id = str(job_a.id)

    # 1. User A cannot filter/read Site B via any list or detail endpoint
    assert client.get(f"{settings.API_V1_PREFIX}/media?site_id={ctx['site_b_id']}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/media/{media_b_id}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/inspections?site_id={ctx['site_b_id']}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/inspections/{ctx['insp_b_id']}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/detections?site_id={ctx['site_b_id']}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/findings?site_id={ctx['site_b_id']}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/findings/{finding_b_id}", headers=ctx["user_a_headers"]).status_code == 403
    assert client.get(f"{settings.API_V1_PREFIX}/reports/{report_b_id}", headers=ctx["mgr_headers"]).status_code == 200
    assert client.get(f"{settings.API_V1_PREFIX}/reports?site_id={ctx['site_b_id']}", headers=ctx["user_a_headers"]).status_code == 403

    # Unfiltered list queries for User A never leak Site B records
    assert all(r["id"] != media_b_id for r in client.get(f"{settings.API_V1_PREFIX}/media", headers=ctx["user_a_headers"]).json()["items"])
    assert all(r["id"] != ctx["insp_b_id"] for r in client.get(f"{settings.API_V1_PREFIX}/inspections", headers=ctx["user_a_headers"]).json()["items"])
    assert all(r["media_id"] != media_b_id for r in client.get(f"{settings.API_V1_PREFIX}/detections", headers=ctx["user_a_headers"]).json()["items"])
    assert all(r["id"] != finding_b_id for r in client.get(f"{settings.API_V1_PREFIX}/findings", headers=ctx["user_a_headers"]).json()["items"])

    # Site-filtered queries return only selected site's records
    site_a_findings = client.get(f"{settings.API_V1_PREFIX}/findings?site_id={ctx['site_a_id']}", headers=ctx["mgr_headers"]).json()["items"]
    assert all(f["site_id"] == ctx["site_a_id"] for f in site_a_findings)
    site_b_findings = client.get(f"{settings.API_V1_PREFIX}/findings?site_id={ctx['site_b_id']}", headers=ctx["mgr_headers"]).json()["items"]
    assert any(f["id"] == finding_b_id for f in site_b_findings)
    assert all(f["site_id"] == ctx["site_b_id"] for f in site_b_findings)

    # 2. Background worker enforces site boundary: Site A job/user cannot process Site B media
    import pytest

    with pytest.raises(Exception):
        image_tasks.process_image_batch_task.run(
            job_id=job_a_id,
            media_ids=[media_b_id],
            user_id=ctx["user_a_id"],
        )

    with SessionLocal() as db:
        user_a = db.query(User).filter(User.id == uuid.UUID(ctx["user_a_id"])).first()
        with pytest.raises(Exception):
            image_tasks.run_single_media_pipeline(db, uuid.UUID(media_b_id), user_a)
