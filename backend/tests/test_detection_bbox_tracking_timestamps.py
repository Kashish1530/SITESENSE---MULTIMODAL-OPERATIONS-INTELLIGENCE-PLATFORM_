"""Tests guaranteeing Detection bounding_box (no []), frame_no, track_id, and timestamp_seconds invariants."""

import os
import uuid
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.security import hash_password
from app.db.base import Base
from app.models.computer_vision import Detection, TrackingResult
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User
from app.services.detection_service import DetectionService
from app.services.inspection_service import InspectionService
from app.services.media_service import MediaService
from app.services.storage_service import storage_service
from app.services.video_service import VideoService


def _make_sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return TestingSession()


def test_detection_orm_normalizes_empty_bbox_and_defaults_tracking_timestamps():
    session = _make_sqlite_session()
    try:
        site = Site(
            name=f"BBox Site {uuid.uuid4().hex[:6]}",
            type="warehouse",
            location="Mumbai",
        )
        session.add(site)
        session.flush()

        insp = Inspection(
            site_id=site.id,
            status="pending",
            summary="ORM invariant test",
        )
        session.add(insp)
        session.flush()

        med = Media(
            inspection_id=insp.id,
            site_id=site.id,
            filename="frame.jpg",
            path=f"uploads/{uuid.uuid4().hex}/frame.jpg",
            type="image",
            mime_type="image/jpeg",
        )
        session.add(med)
        session.flush()

        det_empty = Detection(
            media_id=med.id,
            site_id=site.id,
            class_name="pallet",
            confidence=0.81,
            bounding_box=[],
            frame_no=None,
            track_id=None,
            timestamp_seconds=None,
        )
        det_valid = Detection(
            media_id=med.id,
            site_id=site.id,
            class_name="person",
            confidence=0.92,
            bbox=[10, 20.129, 100, 200],
            frame_no=3,
            track_id=2,
            timestamp_sec=1.5,
        )
        session.add_all([det_empty, det_valid])
        session.commit()
        session.refresh(det_empty)
        session.refresh(det_valid)

        assert det_empty.bounding_box is None
        assert det_empty.frame_no == 0
        assert det_empty.track_id == 0
        assert det_empty.timestamp_seconds == 0.0
        assert det_empty.created_at is not None

        assert det_valid.bounding_box == [10.0, 20.13, 100.0, 200.0]
        assert det_valid.frame_no == 3
        assert det_valid.track_id == 2
        assert det_valid.timestamp_seconds == 1.5
        assert det_valid.created_at is not None
    finally:
        session.close()


def test_video_tracking_rows_inherit_site_from_media_or_inspection():
    session = _make_sqlite_session()
    try:
        site = Site(name=f"Tracking Site {uuid.uuid4().hex[:6]}", type="warehouse")
        session.add(site)
        session.flush()
        inspection = Inspection(site_id=site.id, status="pending")
        session.add(inspection)
        session.flush()
        media = Media(
            inspection_id=inspection.id,
            site_id=None,
            filename="tracking.mp4",
            path=f"uploads/{uuid.uuid4().hex}/tracking.mp4",
            type="video",
        )
        session.add(media)
        session.flush()

        VideoService._persist_tracking_results(
            session,
            media=media,
            inspection=inspection,
            tracks={
                7: {
                    "class_name": "forklift",
                    "start_frame": 5,
                    "end_frame": 65,
                    "trajectory": [[4.0, 5.0, 5], [8.0, 9.0, 65]],
                }
            },
            fps=30.0,
            line_crossings_count=1,
        )
        session.commit()

        row = session.query(TrackingResult).filter(TrackingResult.media_id == media.id).one()
        assert row.site_id == site.id
        assert row.track_id == 7
        assert row.dwell_time_seconds == 2.0
        assert row.counting_line_crossed is True
    finally:
        session.close()


def test_detect_media_populates_bbox_track_id_frame_no_and_timestamps(monkeypatch):
    session = _make_sqlite_session()
    rel_path = f"test_detect_{uuid.uuid4().hex[:8]}/sample.jpg"
    abs_path = storage_service.base_dir / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), color=(200, 200, 200)).save(abs_path, format="JPEG")

    try:
        _suffix = uuid.uuid4().hex[:6]
        company = Company(name=f"Detect Co {_suffix}", code=f"DTF{_suffix.upper()}")
        session.add(company)
        session.flush()
        user = User(
            name="Detector Tester",
            email=f"det_{_suffix}@example.com",
            role="admin",
            password_hash=hash_password("TestPass123!"),
            company_id=company.id,
        )
        session.add(user)
        session.flush()

        site = Site(name=f"Detect Flow Site {_suffix}", type="warehouse", location="Pune", company_id=company.id)
        session.add(site)
        session.flush()

        insp = Inspection(site_id=site.id, user_id=user.id, status="pending", summary="Pipeline test")
        session.add(insp)
        session.flush()

        med = Media(
            inspection_id=insp.id,
            site_id=site.id,
            uploaded_by=user.id,
            filename="sample.jpg",
            path=rel_path,
            type="image",
            mime_type="image/jpeg",
        )
        session.add(med)
        session.commit()

        monkeypatch.setattr(
            DetectionService,
            "run_parallel_detection_and_classification",
            classmethod(
                lambda cls, file_path, conf_threshold=None, iou_threshold=None: (
                    [
                        {
                            "bbox": [50.25, 60.5, 180.75, 400.0],
                            "confidence": 0.91,
                            "class_id": 0,
                            "class_name": "person",
                            "source_model": "best_3.pt",
                        },
                        {
                            "bbox": [80.0, 62.0, 140.0, 110.0],
                            "confidence": 0.88,
                            "class_id": 1,
                            "class_name": "safety_helmet",
                            "source_model": "best_3.pt",
                        },
                    ],
                    12.5,
                    {"available": False},
                )
            ),
        )

        res = DetectionService.detect_media(
            db=session,
            media_id=med.id,
            current_user=user,
            save_annotated=False,
        )
        assert res["total_detections"] == 2

        rows = (
            session.query(Detection)
            .filter(Detection.media_id == med.id)
            .order_by(Detection.track_id.asc())
            .all()
        )
        assert len(rows) == 2
        for idx, row in enumerate(rows, start=1):
            assert isinstance(row.bounding_box, list) and len(row.bounding_box) == 4
            assert row.track_id == idx
            assert row.frame_no == 0
            assert row.timestamp_seconds == 0.0
            assert row.created_at is not None
            assert row.summary
    finally:
        session.close()
        if abs_path.exists():
            os.remove(abs_path)
            try:
                abs_path.parent.rmdir()
            except OSError:
                pass


def test_enqueue_image_job_links_inspection_job_id_and_pass_rate(monkeypatch):
    session = _make_sqlite_session()
    try:
        user = User(
            name="Job Link Tester",
            email=f"job_{uuid.uuid4().hex[:6]}@example.com",
            role="admin",
            password_hash=hash_password("TestPass123!"),
        )
        session.add(user)
        session.flush()

        site = Site(name=f"Job Site {uuid.uuid4().hex[:6]}", type="warehouse", location="Delhi")
        session.add(site)
        session.flush()

        insp = Inspection(site_id=site.id, user_id=user.id, status="pending", summary="Async test")
        session.add(insp)
        session.commit()

        # Avoid spawning a background thread against global SessionLocal
        monkeypatch.setattr(MediaService, "_is_redis_reachable", classmethod(lambda cls, _url: False))

        class _NoopThread:
            def __init__(self, *args, **kwargs):
                pass
            def start(self):
                pass

        import threading
        monkeypatch.setattr(threading, "Thread", _NoopThread)

        job = MediaService._enqueue_image_job(
            db=session,
            inspection_id=insp.id,
            media_ids=[str(uuid.uuid4())],
            user_id=str(user.id),
        )
        assert job is not None
        session.refresh(insp)
        assert insp.job_id == str(getattr(job, "_cached_id", None) or job.id)

        # Clean default pass_rate when 0 findings exist
        assert InspectionService.recompute_pass_rate(session, insp, default_clean_rate=100.0) == 100.0

        # Mixed pass/fail findings recompute accurately across the inspection
        rule = Rule(
            name=f"Rule {uuid.uuid4().hex[:6]}",
            description="Safety rule",
            rule_type="required_object",
            parameters={},
            policy_ref="OSHA",
            severity="high",
            is_active=True,
        )
        session.add(rule)
        session.flush()
        session.add_all([
            Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="pass", severity="low", reasoning="OK", evidence_ids=[]),
            Finding(inspection_id=insp.id, site_id=site.id, rule_id=rule.id, status="fail", severity="high", reasoning="Violation", evidence_ids=[]),
        ])
        assert InspectionService.recompute_pass_rate(session, insp) == 50.0
    finally:
        session.close()


def test_chat_attachment_links_media_and_chat_message_bidirectionally():
    from app.models.agent_review import ChatMessage, ChatSession
    from app.schemas.chat import ChatAttachmentItem, ChatMessageCreate
    from app.services.chat_service import ChatService

    session = _make_sqlite_session()
    rel_path = f"chat/test_{uuid.uuid4().hex[:8]}/evidence.jpg"
    abs_path = storage_service.base_dir / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 240), color=(180, 180, 180)).save(abs_path, format="JPEG")

    try:
        _suffix = uuid.uuid4().hex[:6]
        company = Company(name=f"Chat Detect Co {_suffix}", code=f"CDC{_suffix.upper()}")
        session.add(company)
        session.flush()
        user = User(
            name="Chat Upload Tester",
            email=f"chat_{_suffix}@example.com",
            role="admin",
            password_hash=hash_password("TestPass123!"),
            company_id=company.id,
        )
        session.add(user)
        session.flush()

        site = Site(name=f"Chat Site {_suffix}", type="warehouse", location="Delhi", company_id=company.id)
        session.add(site)
        session.flush()

        chat_sess = ChatSession(user_id=user.id, site_id=site.id, title="New Conversation")
        session.add(chat_sess)
        session.flush()

        med_id = uuid.uuid4()
        media_row = Media(
            id=med_id,
            site_id=site.id,
            uploaded_by=user.id,
            source="chat_messages",
            type="image",
            path=rel_path,
            filename="evidence.jpg",
            mime_type="image/jpeg",
            file_size_bytes=abs_path.stat().st_size,
            metadata_json={"source": "chat_messages", "chat_session_id": str(chat_sess.id)},
        )
        session.add(media_row)
        session.commit()

        payload = ChatMessageCreate(
            content="Check this warehouse photo",
            attached_media_id=med_id,
            attachments=[
                ChatAttachmentItem(
                    id=str(med_id),
                    name="evidence.jpg",
                    type="image",
                    size=abs_path.stat().st_size,
                )
            ],
        )
        resp = ChatService.send_message(session, chat_sess.id, user, payload)
        assert resp.user_message.attached_media_id == med_id

        msg_db = session.query(ChatMessage).filter(ChatMessage.session_id == chat_sess.id).one()
        med_db = session.query(Media).filter(Media.id == med_id).one()
        assert msg_db.attached_media_id == med_id
        assert med_db.chat_message_id == msg_db.id
        assert med_db.source == "chat_messages"
    finally:
        session.close()
        if abs_path.exists():
            os.remove(abs_path)
            try:
                abs_path.parent.rmdir()
            except OSError:
                pass


def test_detection_strips_redundant_metadata_and_filters_low_confidence():
    from app.config.settings import get_settings

    s = get_settings()
    assert s.YOLO_CONFIDENCE_THRESHOLD == 0.40
    assert s.YOLO_CHAT_CONFIDENCE_THRESHOLD == 0.40

    det = Detection(
        media_id=uuid.uuid4(),
        class_name="safety_helmet",
        confidence=0.82,
        bounding_box=[10, 20, 30, 40],
        frame_no=3,
        track_id=5,
        timestamp_seconds=1.25,
        zone="Zone A",
        metadata_json={
            "source": "image_detection",
            "class_id": 1,
            "detection_json_path": "x/detections.json",
            "bbox": [10, 20, 30, 40],
            "frame_no": 3,
            "track_id": 5,
            "timestamp_sec": 1.25,
            "zone_matched": "Zone A",
        },
    )
    assert det.metadata_json == {
        "source": "image_detection",
        "class_id": 1,
        "detection_json_path": "x/detections.json",
    }
