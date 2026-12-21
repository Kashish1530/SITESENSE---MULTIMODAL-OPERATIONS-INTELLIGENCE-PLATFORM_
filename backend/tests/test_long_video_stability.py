import json
import sys
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Job, Media
from app.models.users_sites import Site, User
from app.services.classification_service import ClassificationService
from app.services.detection_service import DetectionService
from app.services.ocr_service import OCRService
from app.services.storage_service import storage_service
from app.services.video_service import VideoProcessingError, VideoService, _SimpleIoUTracker
from app.workers.image_tasks import process_image_batch_task


def _seed_video_media(tmp_path: Path, filename: str, rel_subpath: str) -> dict:
    """Create a Site, User, Inspection, and Media row pointing to a file under storage_service.base_dir."""
    session = SessionLocal()
    try:
        site = Site(
            name=f"Site-{uuid.uuid4().hex[:6]}",
            type="warehouse",
            location="Test Yard",
            active=True,
        )
        session.add(site)
        session.flush()

        user = User(
            name="Video Tester",
            email=f"vid_{uuid.uuid4().hex[:8]}@example.com",
            password_hash="hashed",
            role="inspector",
            site_id=site.id,
        )
        session.add(user)
        session.flush()

        inspection = Inspection(site_id=site.id, user_id=user.id, status="processing")
        session.add(inspection)
        session.flush()

        media = Media(
            inspection_id=inspection.id,
            site_id=site.id,
            type="video",
            path=rel_subpath,
            filename=filename,
            mime_type="video/mp4",
            file_size_bytes=1024,
            uploaded_by=user.id,
            metadata_json={},
        )
        session.add(media)
        session.commit()
        return {
            "site_id": site.id,
            "user_id": user.id,
            "inspection_id": inspection.id,
            "media_id": media.id,
        }
    finally:
        session.close()


def _make_fake_yolo_models(bbox_fn):
    """Return a minimal fake YOLO model dict producing a single box per frame via bbox_fn(call_idx)."""
    state = {"calls": 0}

    class _FakeVal:
        def __init__(self, val):
            self._val = val

        def item(self):
            return self._val

        def tolist(self):
            return list(self._val)

    class _FakeBox:
        def __init__(self, xyxy, conf=0.91, cls_id=0):
            self.xyxy = [_FakeVal(xyxy)]
            self.conf = [_FakeVal(conf)]
            self.cls = [_FakeVal(cls_id)]

    class _FakeResult:
        def __init__(self, boxes):
            self.boxes = boxes

    class _FakeModel:
        names = {0: "person"}

        def __call__(self, frame, **kwargs):
            idx = state["calls"]
            state["calls"] += 1
            bbox = bbox_fn(idx)
            if bbox is None:
                return [_FakeResult([])]
            return [_FakeResult([_FakeBox(bbox)])]

    return {"best_3.pt": _FakeModel()}


def _patch_lightweight_pipeline(monkeypatch, tmp_path: Path, bbox_fn):
    monkeypatch.setattr(storage_service, "base_dir", tmp_path)
    monkeypatch.setattr(storage_service, "upload_local_file", lambda *a, **kw: None)
    monkeypatch.setattr(
        DetectionService,
        "load_models",
        classmethod(lambda cls: _make_fake_yolo_models(bbox_fn)),
    )
    monkeypatch.setattr(
        ClassificationService,
        "classify_bgr_frame",
        classmethod(
            lambda cls, frame: {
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


def test_long_video_three_minutes_plus_eos_and_tracking_continuity(tmp_path, monkeypatch):
    """Acid test: >3 minute video reaches EOS without silent truncation, records timestamps, preserves tracking."""
    # 195 seconds @ 2 fps = 390 frames (> 3 minutes)
    vid_rel = "inspections/long_walk.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(vid_abs), cv2.VideoWriter_fourcc(*"mp4v"), 2.0, (160, 120))
    assert writer.isOpened()
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    for i in range(390):
        frame[:, :] = (30, (i * 3) % 200, 100)
        writer.write(frame)
    writer.release()

    # Person moves smoothly 2px per sample across the frame — continuity must stay track_id=1
    _patch_lightweight_pipeline(
        monkeypatch,
        tmp_path,
        lambda idx: [20.0 + (idx % 40) * 1.5, 20.0, 60.0 + (idx % 40) * 1.5, 90.0],
    )
    seeded = _seed_video_media(tmp_path, "long_walk.mp4", vid_rel)

    progress_events = []
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
            sample_stride=10,  # 39 sampled frames spanning 0.0s .. 190.0s
            progress_callback=lambda pct, stage: progress_events.append((pct, stage)),
        )

        assert res["end_of_stream_reached"] is True
        assert res["frames_processed"] == 390
        assert res["dropped_frames_count"] == 0
        assert res["duration_seconds"] >= 190.0
        assert res["sampled_frames_count"] == 39
        assert len(res["sampled_timestamps"]) == 39
        assert res["sampled_timestamps"][0] == 0.0
        assert res["sampled_timestamps"][-1] == 190.0
        assert res["sampled_timestamps"] == sorted(res["sampled_timestamps"])
        assert res["unique_tracks"] == 1

        # Verify progress events start, track, and complete
        assert progress_events[0] == (5, "video_decoding_started")
        assert any(stage == "video_decoding_completed" and pct == 75 for pct, stage in progress_events)
        assert progress_events[-1] == (100, "video_processing_completed")

        # Verify detection JSON records sampled counts & timestamps
        det_json = json.loads((tmp_path / res["detection_json_path"]).read_text(encoding="utf-8"))
        assert det_json["end_of_stream_reached"] is True
        assert det_json["frames_processed"] == 390
        assert det_json["sampled_frames_count"] == 39
        assert len(det_json["sampled_timestamps"]) == 39
        assert len(det_json["sampled_frames"]) == 39

        # Verify Media.metadata_json records summary
        media = session.query(Media).filter(Media.id == seeded["media_id"]).first()
        vp = media.metadata_json["video_processing"]
        assert vp["status"] == "completed"
        assert vp["end_of_stream_reached"] is True
        assert vp["sampled_frames_count"] == 39
        assert len(vp["sampled_timestamps"]) == 39
    finally:
        session.close()


def test_dropped_frames_and_underestimated_frame_count_resync_and_continue(tmp_path, monkeypatch):
    """Underestimated CAP_PROP_FRAME_COUNT + mid-stream dropped frames must not truncate or break tracking."""
    vid_rel = "inspections/dropped_test.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"stub")

    # Simulate 20-frame stream where CAP_PROP_FRAME_COUNT underestimates as 10,
    # and frames 4 (a planned sample!) and 13 fail to decode.
    class _FakeCapture:
        def __init__(self, _path):
            self.idx = 0

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 2.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return 10  # underestimated! actual stream has 20 frames
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 160
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 120
            return 0

        def read(self):
            if self.idx >= 20:
                return False, None
            cur = self.idx
            self.idx += 1
            if cur in (4, 13):
                return False, None  # dropped/corrupt frame mid-stream
            return True, np.full((120, 160, 3), 80, dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _FakeCapture)
    _patch_lightweight_pipeline(
        monkeypatch,
        tmp_path,
        lambda idx: [30.0, 30.0, 80.0, 100.0],
    )
    seeded = _seed_video_media(tmp_path, "dropped_test.mp4", vid_rel)

    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
            sample_stride=4,
        )
        assert res["end_of_stream_reached"] is True
        assert res["frames_processed"] == 18
        assert res["dropped_frames_count"] == 2
        # Planned samples: 0, 4(dropped->resync to 5), 8, 12, 16 -> all 5 sampled!
        assert res["sampled_frames_count"] == 5
        assert res["unique_tracks"] == 1
    finally:
        session.close()


def test_decode_tracking_and_timeout_failures_surfaced_with_reason(tmp_path, monkeypatch):
    """Corrupt/empty streams, tracking errors, and timeouts surface VideoProcessingError + persist failure reason."""
    vid_rel = "inspections/bad_video.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"not-a-valid-video")

    class _EmptyCapture:
        def __init__(self, _path):
            pass

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 25.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return 100
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 160
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 120
            return 0

        def read(self):
            return False, None

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _EmptyCapture)
    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: None)
    seeded = _seed_video_media(tmp_path, "bad_video.mp4", vid_rel)

    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        with pytest.raises(VideoProcessingError) as exc_info:
            VideoService.process_video(db=session, media_id=seeded["media_id"], current_user=user)
        assert exc_info.value.stage == "decoding"
        assert "decode" in exc_info.value.reason.lower()

        media = session.query(Media).filter(Media.id == seeded["media_id"]).first()
        assert media.metadata_json["video_processing"]["status"] == "failed"
        assert media.metadata_json["video_processing"]["failure_stage"] == "decoding"
        assert media.metadata_json["video_processing"]["failure_reason"] == exc_info.value.reason

        insp = session.query(Inspection).filter(Inspection.id == seeded["inspection_id"]).first()
        assert insp.status == "failed"
    finally:
        session.close()

    # Now test tracking failure & timeout surfacing via real 10-frame video
    ok_rel = "inspections/ok_10f.mp4"
    ok_abs = tmp_path / ok_rel
    monkeypatch.undo()
    writer = cv2.VideoWriter(str(ok_abs), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 120))
    assert writer.isOpened()
    for _ in range(10):
        writer.write(np.full((120, 160, 3), 90, dtype=np.uint8))
    writer.release()

    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: [10.0, 10.0, 50.0, 50.0])
    seeded_trk = _seed_video_media(tmp_path, "ok_10f.mp4", ok_rel)

    def _boom_tracker(self, detections, frame_idx, timestamp=None):
        raise ValueError("simulated tracker state corruption")

    monkeypatch.setattr(_SimpleIoUTracker, "update", _boom_tracker)
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded_trk["user_id"]).first()
        with pytest.raises(VideoProcessingError) as trk_exc:
            VideoService.process_video(db=session, media_id=seeded_trk["media_id"], current_user=user)
        assert trk_exc.value.stage == "tracking"
        assert "simulated tracker state corruption" in trk_exc.value.reason
    finally:
        session.close()

    # Test timeout surfacing through batch job worker
    monkeypatch.undo()
    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: [10.0, 10.0, 50.0, 50.0])
    seeded_to = _seed_video_media(tmp_path, "ok_10f.mp4", ok_rel)
    from app.services import video_service as vs_mod

    monkeypatch.setattr(vs_mod.settings, "VIDEO_PROCESSING_TIMEOUT_SECONDS", 0.0001, raising=False)
    # Also ensure get_settings returns an object with tiny timeout
    orig_get_settings = vs_mod.get_settings

    class _TinyTimeoutSettings:
        def __getattr__(self, name):
            if name == "VIDEO_PROCESSING_TIMEOUT_SECONDS":
                return 0.00001
            return getattr(orig_get_settings(), name)

    monkeypatch.setattr(vs_mod, "get_settings", lambda: _TinyTimeoutSettings())

    session = SessionLocal()
    try:
        job = Job(
            id=uuid.uuid4(),
            inspection_id=seeded_to["inspection_id"],
            job_type="vision_ocr_batch",
            status="queued",
            progress=0,
        )
        session.add(job)
        session.commit()
        job_id_str = str(job.id)
    finally:
        session.close()

    payload = process_image_batch_task.run(
        job_id_str, [str(seeded_to["media_id"])], str(seeded_to["user_id"])
    )
    assert payload["stage"] == "failed"
    assert payload["errors"][0]["stage"] == "timeout"
    assert "timed out" in payload["errors"][0]["reason"].lower()

    session = SessionLocal()
    try:
        job_row = session.query(Job).filter(Job.id == uuid.UUID(job_id_str)).first()
        assert job_row.status == "failed"
        assert "timed out" in (job_row.error_message or "").lower()
    finally:
        session.close()


def test_zone_engine_evicts_stale_tracks():
    """ZoneEngine.evict_tracks cleans up CountingLine.prev_positions and dwell_tracker."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    src_dir = str(repo_root / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    from zone_engine import ZoneEngine

    ze = ZoneEngine(
        config_source={
            "zones": {
                "z1": {
                    "zone_id": "z1",
                    "zone_name": "Exclusion",
                    "zone_type": "exclusion",
                    "alert_severity": "HIGH",
                    "coordinates": [[0, 0], [100, 0], [100, 100], [0, 100]],
                    "prohibited_classes": [0],
                    "blockage_threshold_seconds": 0.0,
                }
            },
            "counting_lines": {
                "l1": {
                    "line_id": "l1",
                    "name": "Gate",
                    "coordinates": [[0, 50], [100, 50]],
                    "count_classes": [0],
                }
            },
        }
    )
    ze.evaluate_tracks(
        [{"track_id": 7, "class_id": 0, "confidence": 0.9, "bbox": [10, 10, 30, 40]}],
        timestamp=1.0,
        evaluate_machinery_danger=False,
    )
    assert 7 in ze.counting_lines["l1"].prev_positions
    assert (7, "z1") in ze.dwell_tracker

    ze.evict_tracks([7])
    assert 7 not in ze.counting_lines["l1"].prev_positions
    assert (7, "z1") not in ze.dwell_tracker


def test_open_video_writer_uses_browser_playable_h264(tmp_path):
    """Annotated video writer prefers H.264 (avc1/h264) over legacy mp4v."""
    out_path = tmp_path / "annotated_probe.mp4"
    writer = VideoService._open_video_writer(str(out_path), 10.0, 160, 120)
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    for _ in range(5):
        writer.write(frame)
    writer.release()

    assert out_path.exists() and out_path.stat().st_size > 0
    cap = cv2.VideoCapture(str(out_path))
    assert cap.isOpened()
    fourcc = VideoService._decode_fourcc_str(cap.get(cv2.CAP_PROP_FOURCC)).lower()
    cap.release()
    assert fourcc in {"avc1", "h264", "x264", "avc3"}


def test_ensure_browser_playable_mp4_transcodes_legacy_mp4v(tmp_path):
    """Legacy FMP4/mp4v annotated MP4s are transcoded in-place to H.264 once."""
    vid_path = tmp_path / "legacy_annotated.mp4"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    assert writer.isOpened()
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    frame[:, :] = (20, 140, 220)
    for _ in range(6):
        writer.write(frame)
    writer.release()

    cap_before = cv2.VideoCapture(str(vid_path))
    before_fourcc = VideoService._decode_fourcc_str(cap_before.get(cv2.CAP_PROP_FOURCC)).lower()
    cap_before.release()
    assert before_fourcc not in {"avc1", "h264", "x264", "avc3"}

    changed = VideoService.ensure_browser_playable_mp4(vid_path)
    assert changed is True

    cap_after = cv2.VideoCapture(str(vid_path))
    after_fourcc = VideoService._decode_fourcc_str(cap_after.get(cv2.CAP_PROP_FOURCC)).lower()
    frames_after = int(cap_after.get(cv2.CAP_PROP_FRAME_COUNT))
    cap_after.release()
    assert after_fourcc in {"avc1", "h264", "x264", "avc3"}
    assert frames_after == 6

    # Subsequent calls are a fast no-op
    assert VideoService.ensure_browser_playable_mp4(vid_path) is False


def test_five_minute_plus_video_adaptive_sampling_and_batched_inference(tmp_path, monkeypatch):
    """Videos >5 min use cap.grab() for unsampled frames, adaptive sampling, imgsz=640, and batched inference."""
    vid_rel = "inspections/six_min_video.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"stub")

    total_frames = 10800  # 6 minutes at 30 fps

    class _FakeGrabCapture:
        def __init__(self, _path):
            self.idx = 0
            self.grab_calls = 0
            self.read_calls = 0

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 30.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return total_frames
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 640
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 480
            return 0

        def grab(self):
            if self.idx >= total_frames:
                return False
            self.idx += 1
            self.grab_calls += 1
            return True

        def retrieve(self):
            return True, np.full((480, 640, 3), 90, dtype=np.uint8)

        def read(self):
            if self.idx >= total_frames:
                return False, None
            self.idx += 1
            self.read_calls += 1
            return True, np.full((480, 640, 3), 90, dtype=np.uint8)

        def release(self):
            pass

    fake_cap = _FakeGrabCapture(str(vid_abs))
    monkeypatch.setattr(cv2, "VideoCapture", lambda _p: fake_cap)
    _patch_lightweight_pipeline(
        monkeypatch,
        tmp_path,
        lambda idx: [40.0, 40.0, 100.0, 160.0],
    )

    batch_sizes_seen = []
    imgsz_seen = []

    class _FakeBox:
        def __init__(self, xyxy):
            class _V:
                def __init__(self, v):
                    self._v = v
                def item(self):
                    return self._v
                def tolist(self):
                    return list(self._v)
            self.xyxy = [_V(xyxy)]
            self.conf = [_V(0.92)]
            self.cls = [_V(0)]

    class _FakeResult:
        def __init__(self, boxes):
            self.boxes = boxes

    class _BatchedModel:
        names = {0: "person"}

        def __call__(self, frames_or_frame, **kwargs):
            imgsz_seen.append(kwargs.get("imgsz"))
            if isinstance(frames_or_frame, list):
                batch_sizes_seen.append(len(frames_or_frame))
                return [_FakeResult([_FakeBox([40.0, 40.0, 100.0, 160.0])]) for _ in frames_or_frame]
            batch_sizes_seen.append(1)
            return [_FakeResult([_FakeBox([40.0, 40.0, 100.0, 160.0])])]

    monkeypatch.setattr(
        DetectionService,
        "load_models",
        classmethod(lambda cls: {"best_3.pt": _BatchedModel()}),
    )

    seeded = _seed_video_media(tmp_path, "six_min_video.mp4", vid_rel)
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
        )
        assert res["end_of_stream_reached"] is True
        assert res["frames_processed"] == total_frames
        # Adaptive sampling for >5 min video: 0.35 fps capped at 120 sampled frames
        assert 80 <= res["sampled_frames_count"] <= 125
        # Unsampled frames used grab() instead of full read() decode
        assert fake_cap.grab_calls > 10000
        assert fake_cap.read_calls <= 245
        # Batched YOLO inference and 640px accuracy resolution used
        assert any(bs > 1 for bs in batch_sizes_seen)
        assert all(sz == 640 for sz in imgsz_seen)
    finally:
        session.close()


def test_five_minute_clip_unique_person_count_within_error(tmp_path, monkeypatch):
    """Feature 2.3: A 5-minute (300s) clip reports unique_person_count within <= 15% of manual ground truth."""
    vid_rel = "inspections/five_min_persons.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"stub-5min-persons")

    fps = 2.0
    total_frames = 600  # 300.0 seconds = 5 minutes
    manual_person_count = 4

    class _FiveMinPersonCapture:
        def __init__(self, _path):
            self.idx = 0

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return fps
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return total_frames
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 640
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 480
            return 0

        def grab(self):
            if self.idx >= total_frames:
                return False
            self.idx += 1
            return True

        def retrieve(self):
            return True, np.full((480, 640, 3), 85, dtype=np.uint8)

        def read(self):
            if self.idx >= total_frames:
                return False, None
            self.idx += 1
            return True, np.full((480, 640, 3), 85, dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _FiveMinPersonCapture)

    # 4 distinct, well-separated people walking across the 5-minute clip
    person_boxes = [
        [20.0, 40.0, 70.0, 140.0],
        [150.0, 40.0, 200.0, 140.0],
        [290.0, 40.0, 340.0, 140.0],
        [430.0, 40.0, 480.0, 140.0],
    ]
    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: person_boxes[0])

    class _FakeBox:
        def __init__(self, xyxy):
            class _V:
                def __init__(self, v):
                    self._v = v

                def item(self):
                    return self._v

                def tolist(self):
                    return list(self._v)

            self.xyxy = [_V(xyxy)]
            self.conf = [_V(0.91)]
            self.cls = [_V(0)]

    class _FakeResult:
        def __init__(self, boxes):
            self.boxes = boxes

    class _FourPersonModel:
        names = {0: "person"}

        def __call__(self, frames_or_frame, **kwargs):
            boxes = [_FakeBox(b) for b in person_boxes]
            if isinstance(frames_or_frame, list):
                return [_FakeResult(boxes) for _ in frames_or_frame]
            return [_FakeResult(boxes)]

    monkeypatch.setattr(
        DetectionService,
        "load_models",
        classmethod(lambda cls: {"best_3.pt": _FourPersonModel()}),
    )

    seeded = _seed_video_media(tmp_path, "five_min_persons.mp4", vid_rel)
    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
        )
        assert res["end_of_stream_reached"] is True
        assert res["duration_seconds"] >= 300.0
        assert res["frames_processed"] == total_frames
        # Without persistent tracking, 105+ sampled frames * 4 persons = 420+ detections;
        # with persistent tracking, unique_person_count must match manual count (4) within <= 15%
        assert res["total_detections"] > 100
        err_pct = abs(res["unique_person_count"] - manual_person_count) / manual_person_count * 100.0
        assert err_pct <= 15.0
        assert res["unique_person_count"] == manual_person_count
    finally:
        session.close()


def test_overestimated_frame_count_early_eof_completes_cleanly(tmp_path, monkeypatch):
    """VFR / overestimated CAP_PROP_FRAME_COUNT (e.g. EOF at ~36% of header count) must finalize decoded frames."""
    vid_rel = "inspections/vfr_early_eof.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"stub")

    class _EarlyEofCapture:
        def __init__(self, _path):
            self.idx = 0

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 30.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return 500  # header overestimates; stream ends at 100 (~20%)
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 160
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 120
            return 0

        def set(self, prop, value):
            if prop == cv2.CAP_PROP_POS_FRAMES:
                self.idx = int(value)
                return True
            return False

        def grab(self):
            if self.idx >= 100:
                return False
            self.idx += 1
            return True

        def read(self):
            if self.idx >= 100:
                return False, None
            self.idx += 1
            return True, np.full((120, 160, 3), 90, dtype=np.uint8)

        def retrieve(self):
            return True, np.full((120, 160, 3), 90, dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _EarlyEofCapture)
    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: [20.0, 20.0, 70.0, 90.0])
    seeded = _seed_video_media(tmp_path, "vfr_early_eof.mp4", vid_rel)

    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
            sample_stride=10,
        )
        assert res["end_of_stream_reached"] is True
        assert res["frames_processed"] == 100
        assert res["sampled_frames_count"] >= 10
    finally:
        session.close()


def test_midstream_consecutive_decode_errors_recover_via_seek(tmp_path, monkeypatch):
    """A mid-stream corrupt GOP (>30 consecutive decode errors) recovers by seeking past the gap."""
    vid_rel = "inspections/corrupt_gop.mp4"
    vid_abs = tmp_path / vid_rel
    vid_abs.parent.mkdir(parents=True, exist_ok=True)
    vid_abs.write_bytes(b"stub")

    class _CorruptGopCapture:
        def __init__(self, _path):
            self.idx = 0

        def isOpened(self):
            return True

        def get(self, prop):
            if prop == cv2.CAP_PROP_FPS:
                return 30.0
            if prop == cv2.CAP_PROP_FRAME_COUNT:
                return 400
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return 160
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return 120
            return 0

        def set(self, prop, value):
            if prop == cv2.CAP_PROP_POS_FRAMES:
                self.idx = int(value)
                return True
            return False

        def grab(self):
            if self.idx >= 400:
                return False
            cur = self.idx
            self.idx += 1
            if 50 <= cur < 90:
                return False
            return True

        def read(self):
            if self.idx >= 400:
                return False, None
            cur = self.idx
            self.idx += 1
            if 50 <= cur < 90:
                return False, None
            return True, np.full((120, 160, 3), 90, dtype=np.uint8)

        def retrieve(self):
            return True, np.full((120, 160, 3), 90, dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _CorruptGopCapture)
    _patch_lightweight_pipeline(monkeypatch, tmp_path, lambda idx: [20.0, 20.0, 70.0, 90.0])
    seeded = _seed_video_media(tmp_path, "corrupt_gop.mp4", vid_rel)

    session = SessionLocal()
    try:
        user = session.query(User).filter(User.id == seeded["user_id"]).first()
        res = VideoService.process_video(
            db=session,
            media_id=seeded["media_id"],
            current_user=user,
            sample_stride=10,
        )
        assert res["end_of_stream_reached"] is True
        # Decoded frames before (0..49) and after the corrupt GOP (90..199)
        assert res["frames_processed"] > 100
    finally:
        session.close()
