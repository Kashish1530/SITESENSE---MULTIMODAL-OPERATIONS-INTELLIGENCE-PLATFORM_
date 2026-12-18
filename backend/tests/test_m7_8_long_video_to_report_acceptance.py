"""Feature 7.8: Long-video-to-report (>3 minute) end-to-end product workflow acceptance."""

from pathlib import Path
import time
import uuid

import cv2
from fastapi.testclient import TestClient
import numpy as np

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Job, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import Company, Site, User
from app.services.classification_service import ClassificationService
from app.services.detection_service import DetectionService
from app.services.ocr_service import OCRService
from app.services.storage_service import storage_service

BASE = get_settings().API_V1_PREFIX
PASSWORD = "SiteSense@2026"


def _login(client: TestClient, email: str) -> dict:
    resp = client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _wait_terminal_job(client: TestClient, headers: dict, job_id: str) -> dict:
    for _ in range(100):
        resp = client.get(f"{BASE}/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not reach terminal state")


def _make_three_minute_plus_mp4(dest: Path, *, tint: int = 110) -> bytes:
    """Write a valid >3 minute video (195s = 390 frames @ 2 fps) with sharp textures so quality gate passes."""
    writer = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"mp4v"), 2.0, (160, 120))
    assert writer.isOpened()
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    for idx in range(390):
        frame[:, :] = (tint, 130, 150)
        cv2.rectangle(frame, (15, 15), (90, 100), (240, 240, 240), 2)
        cv2.rectangle(frame, (95, 15), (140, 75), (20, 220, 40), 2)
        cv2.line(frame, (0, idx % 120), (159, (idx * 3) % 120), (255, 80, 30), 2)
        writer.write(frame)
    writer.release()
    return dest.read_bytes()


def test_m7_8_long_video_to_report_and_failure_traceability(client: TestClient, tmp_path: Path, monkeypatch):
    """7.8: >3 min video -> upload -> preprocessing/detection/tracking -> confidence review -> per-detection & site report -> failure trace."""
    suffix = uuid.uuid4().hex[:8]
    db = SessionLocal()
    try:
        company = Company(name=f"M78 Video Corp {suffix}", code=f"M78{suffix[:5].upper()}")
        db.add(company)
        db.flush()

        site = Site(name=f"M78 Video Site {suffix}", type="warehouse", company_id=company.id, active=True)
        db.add(site)
        db.flush()

        manager = User(
            name=f"M78 Manager {suffix}",
            email=f"m78_mgr_{suffix}@sitesense.test",
            role="manager",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password(PASSWORD),
        )
        reviewer = User(
            name=f"M78 Reviewer {suffix}",
            email=f"m78_rev_{suffix}@sitesense.test",
            role="reviewer",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password(PASSWORD),
        )
        rule_ppe = Rule(
            name=f"M78 Video PPE {suffix}",
            description="Workers observed on camera must wear safety helmets.",
            rule_type="ppe",
            parameters={"recommendation": "Dispatch PPE audit to Loading Dock."},
            policy_ref="PPE-001 · Video Monitoring",
            severity="high",
            is_active=True,
        )
        db.add_all([manager, reviewer, rule_ppe])
        db.commit()

        ids = {
            "site_id": str(site.id),
            "manager_email": manager.email,
            "reviewer_email": reviewer.email,
            "rule_id": rule_ppe.id,
        }
    finally:
        db.close()

    # Deterministic YOLO model producing tracked detections across frames (including one low-confidence <0.70 item)
    class _FakeVal:
        def __init__(self, val):
            self._val = val

        def item(self):
            return self._val

        def tolist(self):
            return list(self._val)

    class _FakeBox:
        def __init__(self, xyxy, conf, cls_id):
            self.xyxy = [_FakeVal(xyxy)]
            self.conf = [_FakeVal(conf)]
            self.cls = [_FakeVal(cls_id)]

    class _FakeResult:
        def __init__(self, boxes):
            self.boxes = boxes

    class _FakeYOLO:
        names = {0: "person", 1: "safety_helmet"}

        def __call__(self, frames_or_img, **_kwargs):
            def _make_one():
                return _FakeResult(
                    [
                        _FakeBox([20.0, 20.0, 90.0, 100.0], 0.93, 0),
                        _FakeBox([95.0, 15.0, 130.0, 45.0], 0.62, 1),
                    ]
                )

            if isinstance(frames_or_img, list):
                return [_make_one() for _ in frames_or_img]

            return [_make_one()]

    monkeypatch.setattr(storage_service, "base_dir", tmp_path)
    monkeypatch.setattr(storage_service, "upload_local_file", lambda *a, **kw: None)
    monkeypatch.setattr(DetectionService, "load_models", classmethod(lambda cls: {"best_3.pt": _FakeYOLO()}))
    monkeypatch.setattr(
        ClassificationService,
        "classify_bgr_frame",
        classmethod(
            lambda cls, _frame: {
                "available": True,
                "predicted_class": "no_obstacles",
                "is_obstacle": False,
                "confidence": 0.95,
                "probabilities": {"no_obstacles": 0.95, "obstacles": 0.05},
            }
        ),
    )
    monkeypatch.setattr(
        OCRService,
        "process_annotated_image",
        classmethod(lambda cls, **kw: {"report_id": None, "full_text": "", "entities_count": 0}),
    )

    from agentic.tools import registry

    monkeypatch.setattr(
        "agentic.tools.analyse_media.analyse_media",
        lambda site_id=None, inspection_id=None, class_name=None, media_id=None: {
            "success": True,
            "found": True,
            "count": 2,
            "detections": [{"site_id": site_id, "inspection_id": inspection_id}],
        },
    )
    monkeypatch.setattr(
        "agentic.tools.search_policies.search_policies",
        lambda query, clause_id=None, policy_type=None: {
            "found": True,
            "count": 1,
            "results": [
                {
                    "source_file": "Warehouse_Safety_Handbook.pdf",
                    "page_number": 4,
                    "section_heading": "PPE-001",
                    "summary": "Workers must wear helmets in operational bays.",
                }
            ],
        },
    )
    monkeypatch.setitem(
        registry._tools,
        "analyse_media",
        lambda site_id=None, inspection_id=None, class_name=None, media_id=None: {
            "success": True,
            "found": True,
            "count": 2,
            "detections": [{"site_id": site_id, "inspection_id": inspection_id}],
        },
    )
    monkeypatch.setitem(
        registry._tools,
        "search_policies",
        lambda query, clause_id=None, policy_type=None: {
            "found": True,
            "count": 1,
            "results": [
                {
                    "source_file": "Warehouse_Safety_Handbook.pdf",
                    "page_number": 4,
                    "section_heading": "PPE-001",
                    "summary": "Workers must wear helmets in operational bays.",
                }
            ],
        },
    )

    mgr_hdrs = _login(client, ids["manager_email"])
    rev_hdrs = _login(client, ids["reviewer_email"])

    # 1. Create inspection and upload >3 minute video (195 seconds)
    insp_resp = client.post(
        f"{BASE}/inspections",
        headers=mgr_hdrs,
        json={"title": "M7.8 Long Video E2E Inspection", "site_id": ids["site_id"]},
    )
    assert insp_resp.status_code == 201, insp_resp.text
    insp_id = insp_resp.json()["id"]

    video_bytes = _make_three_minute_plus_mp4(tmp_path / "long_3m15s.mp4")
    up_resp = client.post(
        f"{BASE}/media/upload",
        headers=mgr_hdrs,
        data={"inspection_id": insp_id, "site_id": ids["site_id"]},
        files={"file": ("long_walk_195s.mp4", video_bytes, "video/mp4")},
    )
    assert up_resp.status_code == 201, up_resp.text
    assert up_resp.json()["media"]["quality_flag"] == "passed", up_resp.json()["media"]
    job_id = up_resp.json()["job_id"]
    media_id = up_resp.json()["media"]["id"]

    # 2. Poll async job until terminal 'completed' state
    term_job = _wait_terminal_job(client, mgr_hdrs, job_id)
    assert term_job["status"] == "completed", term_job
    assert term_job["progress"] == 100

    # Verify video duration > 3 minutes, tracks & detections persisted, and seed finding linked to tracked high-conf detection
    dets_resp = client.get(
        f"{BASE}/detections",
        params={"site_id": ids["site_id"], "inspection_id": insp_id, "media_id": media_id},
        headers=mgr_hdrs,
    )
    assert dets_resp.status_code == 200, dets_resp.text
    dets = dets_resp.json()["items"]
    assert len(dets) >= 2
    assert any(d.get("track_id") is not None for d in dets)
    high_det = max(dets, key=lambda d: d["confidence"])
    low_det = min(dets, key=lambda d: d["confidence"])
    assert low_det["confidence"] < 0.70

    verify_db = SessionLocal()
    try:
        med_row = verify_db.query(Media).filter(Media.id == uuid.UUID(media_id)).one()
        vp = (med_row.metadata_json or {}).get("video_processing") or {}
        assert vp.get("end_of_stream_reached") is True
        assert float(vp.get("duration_seconds") or 0.0) >= 180.0
        # Ensure a finding links to high_det for per-detection report generation if video worker did not already create one
        existing_finding = verify_db.query(Finding).filter(Finding.inspection_id == uuid.UUID(insp_id)).first()
        if existing_finding is None:
            verify_db.add(
                Finding(
                    inspection_id=uuid.UUID(insp_id),
                    site_id=uuid.UUID(ids["site_id"]),
                    media_id=uuid.UUID(media_id),
                    rule_id=ids["rule_id"],
                    title="Long Video PPE Violation",
                    reasoning="Observed worker in tracked video frame missing compliant PPE.",
                    status="fail",
                    severity="high",
                    evidence_ids=[high_det["id"]],
                )
            )
            verify_db.commit()
    finally:
        verify_db.close()

    # 3. Confidence routing: low-confidence video detection appears in Review Queue
    queue_resp = client.get(
        f"{BASE}/reviews/queue",
        params={"site_id": ids["site_id"], "item_type": "detection"},
        headers=rev_hdrs,
    )
    assert queue_resp.status_code == 200, queue_resp.text
    assert any(item["id"] == low_det["id"] for item in queue_resp.json()["items"])

    # 4. Per-detection agent report generation + evidence/policy links
    det_rep_resp = client.post(
        f"{BASE}/inspections/{insp_id}/detections/{high_det['id']}/report",
        headers=mgr_hdrs,
        json={"export_pdf": True},
    )
    assert det_rep_resp.status_code == 201, det_rep_resp.text
    det_rep_body = det_rep_resp.json()
    assert det_rep_body["status"] == "generated"
    assert det_rep_body["evidence"]["media_id"] == media_id
    assert det_rep_body["policy_reference"]

    get_det_rep = client.get(f"{BASE}/detections/{high_det['id']}/report", headers=mgr_hdrs)
    assert get_det_rep.status_code == 200, get_det_rep.text
    assert get_det_rep.json()["report_id"] == det_rep_body["report_id"]

    # 5. Site reporting & analytics
    site_rep = client.post(
        f"{BASE}/reports/generate-advanced",
        headers=mgr_hdrs,
        json={"report_kind": "comprehensive", "format": "json", "scope": "site", "site_id": ids["site_id"]},
    )
    assert site_rep.status_code == 201, site_rep.text
    site_analytics = client.get(
        f"{BASE}/reports/site-analytics",
        params={"site_id": ids["site_id"]},
        headers=mgr_hdrs,
    )
    assert site_analytics.status_code == 200, site_analytics.text
    assert site_analytics.json()["total_detections"] == len(dets)

    # 6. Human review decision completes cleanly
    rev_dec = client.post(
        f"{BASE}/reviews",
        headers=rev_hdrs,
        json={
            "item_type": "detection",
            "item_id": low_det["id"],
            "inspection_id": insp_id,
            "action": "accepted",
            "reviewer_notes": "Confirmed video frame detection",
        },
    )
    assert rev_dec.status_code == 201, rev_dec.text

    # 7. Failure traceability:
    # (a) Corrupt stream is flagged at quality gate with explicit reason
    corrupt_up = client.post(
        f"{BASE}/media/upload",
        headers=mgr_hdrs,
        data={"inspection_id": insp_id, "site_id": ids["site_id"]},
        files={"file": ("corrupt_video.mp4", b"not-a-valid-mp4-stream", "video/mp4")},
    )
    assert corrupt_up.status_code == 201, corrupt_up.text
    assert corrupt_up.json()["media"]["quality_flag"] == "corrupt"
    assert corrupt_up.json()["media"]["quality_reason"]

    # (b) Runtime video failure transitions background job to 'failed' with error_message & trace record
    from app.services.video_service import VideoService

    monkeypatch.setattr(
        VideoService,
        "process_video",
        classmethod(lambda cls, **_kw: (_ for _ in ()).throw(RuntimeError("Simulated video decode failure at frame 120"))),
    )
    fail_video_bytes = _make_three_minute_plus_mp4(tmp_path / "runtime_fail_3m15s.mp4", tint=165)
    bad_up = client.post(
        f"{BASE}/media/upload",
        headers=mgr_hdrs,
        data={"inspection_id": insp_id, "site_id": ids["site_id"]},
        files={"file": ("runtime_fail_video.mp4", fail_video_bytes, "video/mp4")},
    )
    assert bad_up.status_code == 201, bad_up.text
    assert bad_up.json()["job_id"]
    bad_job = _wait_terminal_job(client, mgr_hdrs, bad_up.json()["job_id"])
    assert bad_job["status"] == "failed"
    assert "Simulated video decode failure at frame 120" in (bad_job.get("error_message") or "")

    traces_resp = client.get(
        f"{BASE}/traces",
        params={"path_contains": "/media/upload"},
        headers=mgr_hdrs,
    )
    assert traces_resp.status_code == 200, traces_resp.text
    assert traces_resp.json()["total"] >= 1
