"""End-to-end tests verifying Job tracking across CV, Reports, Policies, and Agent/GenAI Chat."""

from io import BytesIO
import uuid
from unittest.mock import MagicMock

from fastapi import UploadFile
import numpy as np
from PIL import Image
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.exceptions import ForbiddenError
from app.core.security import hash_password
from app.db.base import Base
from app.models.agent_review import ChatMessage, ChatSession
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Job, Media
from app.models.users_sites import Company, Site, User
from app.schemas.chat import ChatMessageCreate, ChatSessionCreate
from app.schemas.reports import PeriodReportGenerateRequest, ReportGenerateRequest
from app.services.chat_service import ChatService
from app.services.detection_service import DetectionService
from app.services.job_service import JobService
from app.services.policy_ingestion_service import PolicyIngestionService
from app.services.report_service import ReportService
from app.services.storage_service import storage_service


def _build_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def _seed_world(db):
    pw = hash_password("JobsTest123!")
    comp = Company(name="JobFlow Corp", code="JFC")
    db.add(comp)
    db.flush()

    site_a = Site(
        name="North Plant",
        type="warehouse",
        city="Pune",
        company_id=comp.id,
        active=True,
    )
    site_b = Site(
        name="South Plant",
        type="warehouse",
        city="Mumbai",
        company_id=comp.id,
        active=True,
    )
    db.add_all([site_a, site_b])
    db.flush()

    admin = User(
        first_name="Ada",
        last_name="Admin",
        email="jobs.admin@jfc.test",
        role="admin",
        company_id=comp.id,
        password_hash=pw,
        is_active=True,
    )
    worker_a = User(
        first_name="Wally",
        last_name="A",
        email="jobs.worker.a@jfc.test",
        role="field",
        company_id=comp.id,
        site_id=site_a.id,
        password_hash=pw,
        is_active=True,
    )
    worker_b = User(
        first_name="Wendy",
        last_name="B",
        email="jobs.worker.b@jfc.test",
        role="field",
        company_id=comp.id,
        site_id=site_b.id,
        password_hash=pw,
        is_active=True,
    )
    db.add_all([admin, worker_a, worker_b])
    db.commit()
    return {"company": comp, "site_a": site_a, "site_b": site_b, "admin": admin, "worker_a": worker_a, "worker_b": worker_b}


def _save_dummy_png(storage_root, rel_path: str) -> str:
    abs_path = storage_root / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (120, 120), color=(40, 90, 140))
    img.save(abs_path, format="PNG")
    return str(abs_path)


def test_cv_image_detection_creates_and_completes_job(tmp_path, monkeypatch):
    SessionLocal = _build_session()
    db = SessionLocal()
    orig_base = storage_service.base_dir
    try:
        storage_service.base_dir = tmp_path
        world = _seed_world(db)
        site_a = world["site_a"]
        admin = world["admin"]

        insp = Inspection(
            site_id=site_a.id,
            user_id=admin.id,
            status="pending",
            is_active=True,
        )
        db.add(insp)
        db.flush()

        rel_img = f"inspections/{insp.id}/img_test.png"
        _save_dummy_png(tmp_path, rel_img)
        media = Media(
            inspection_id=insp.id,
            site_id=site_a.id,
            uploaded_by=admin.id,
            type="image",
            filename="img_test.png",
            path=rel_img,
            mime_type="image/png",
            source="inspections",
            quality_flag="passed",
        )
        db.add(media)
        db.commit()

        monkeypatch.setattr(
            DetectionService,
            "run_parallel_detection_and_classification",
            classmethod(
                lambda cls, *args, **kwargs: (
                    [
                        {
                            "class_id": 0,
                            "class_name": "person",
                            "confidence": 0.91,
                            "bbox": [10.0, 10.0, 80.0, 110.0],
                            "model_source": "best_3.pt",
                        }
                    ],
                    0.0,
                    {"available": True, "predicted_class": "no_obstacles", "is_obstacle": False, "confidence": 0.98, "probabilities": {"no_obstacles": 0.98, "obstacles": 0.02}},
                )
            ),
        )
        res = DetectionService.detect_media(db, media.id, admin, save_annotated=False)
        assert res["job_id"] is not None

        job = db.query(Job).filter(Job.id == uuid.UUID(res["job_id"])).first()
        assert job is not None
        assert job.job_type == "cv_image_detection"
        assert job.status == "completed"
        assert job.progress == 100
        assert job.inspection_id == insp.id
        assert job.site_id == site_a.id
        assert job.user_id == admin.id
        assert (job.result_payload or {}).get("stage") == "cv_inference_completed"

        db.refresh(insp)
        assert insp.job_id == str(job.id)

        det_rec = db.query(Detection).filter(Detection.media_id == media.id).first()
        assert det_rec is not None
        assert isinstance(det_rec.metadata_json, dict)
        assert det_rec.metadata_json.get("source") == "image_detection"
        assert det_rec.metadata_json.get("file_name") == "img_test.png"
        assert "bbox" not in det_rec.metadata_json
        assert det_rec.bounding_box == [10.0, 10.0, 80.0, 110.0]

        # Also verify resolve_chat_message_id populates detections.message_id for chat media
        chat_sess = ChatSession(user_id=admin.id, site_id=site_a.id, title="Det Link Test")
        db.add(chat_sess)
        db.flush()
        cm = ChatMessage(
            session_id=chat_sess.id,
            user_id=admin.id,
            site_id=site_a.id,
            user_message="Check attached photo",
            attached_media_id=media.id,
        )
        db.add(cm)
        db.commit()

        res2 = DetectionService.detect_media(db, media.id, admin, save_annotated=False)
        assert res2["total_detections"] == 1
        det_rec2 = db.query(Detection).filter(Detection.media_id == media.id).first()
        db.refresh(media)
        assert det_rec2 is not None
        assert det_rec2.message_id == cm.id
        assert media.chat_message_id == cm.id
    finally:
        storage_service.base_dir = orig_base
        db.close()


def test_report_and_period_report_create_jobs(tmp_path, monkeypatch):
    SessionLocal = _build_session()
    db = SessionLocal()
    monkeypatch.setattr("app.services.report_service.settings.MEDIA_STORAGE_PATH", str(tmp_path))
    try:
        world = _seed_world(db)
        site_a = world["site_a"]
        admin = world["admin"]

        insp = Inspection(
            site_id=site_a.id,
            user_id=admin.id,
            status="completed",
            pass_rate=100.0,
            is_active=True,
        )
        db.add(insp)
        db.commit()

        rep = ReportService.generate_report(
            db,
            admin,
            ReportGenerateRequest(inspection_id=insp.id, format="json"),
        )
        assert rep.id is not None

        single_job = db.query(Job).filter(Job.job_type == "report_generation").first()
        assert single_job is not None
        assert single_job.status == "completed"
        assert single_job.progress == 100
        assert single_job.inspection_id == insp.id
        assert single_job.site_id == site_a.id
        assert single_job.user_id == admin.id
        assert (single_job.result_payload or {}).get("report_id") == str(rep.id)

        per_rep = ReportService.generate_period_report(
            db,
            admin,
            PeriodReportGenerateRequest(period="7d", site_id=site_a.id, format="json"),
        )
        assert per_rep.id is not None

        period_job = db.query(Job).filter(Job.job_type == "period_report_generation").first()
        assert period_job is not None
        assert period_job.status == "completed"
        assert period_job.progress == 100
        assert period_job.site_id == site_a.id
        assert period_job.user_id == admin.id
        assert (period_job.result_payload or {}).get("period") == "7d"
    finally:
        db.close()


def test_policy_ingestion_success_and_failure_record_jobs(tmp_path, monkeypatch):
    SessionLocal = _build_session()
    db = SessionLocal()
    monkeypatch.setattr("app.services.policy_ingestion_service.settings.MEDIA_STORAGE_PATH", str(tmp_path))
    try:
        world = _seed_world(db)
        comp = world["company"]
        admin = world["admin"]

        fake_embedder = MagicMock()
        fake_embedder.encode.return_value = np.ones((1, 384), dtype=np.float32)
        monkeypatch.setattr("app.services.policy_ingestion_service.get_embedding_model", lambda: fake_embedder)
        monkeypatch.setattr(
            "app.services.policy_ingestion_service.extract_pdf_text",
            lambda _path: [{"page_number": 1, "text": "Safety helmets and high visibility vests are mandatory.", "has_text": True}],
        )
        monkeypatch.setattr(
            "app.services.policy_ingestion_service.create_document_chunks",
            lambda pages, **kwargs: [
                {
                    "chunk_id": str(uuid.uuid4()),
                    "chunk_index": 0,
                    "page_number": 1,
                    "section_heading": "PPE Section",
                    "text": "Safety helmets and vests required.",
                    "chunk_text": "Safety helmets and vests required.",
                    "character_count": 34,
                }
            ],
        )
        monkeypatch.setattr("app.services.policy_ingestion_service.validate_chunks", lambda chunks: None)

        pdf_upload = UploadFile(filename="ppe_policy.pdf", file=BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"))
        out = PolicyIngestionService.ingest(
            db=db,
            company_id=comp.id,
            current_user=admin,
            upload=pdf_upload,
            title="PPE Standards",
            version="2.0",
        )
        assert out["job_id"] is not None
        ok_job = db.query(Job).filter(Job.id == uuid.UUID(out["job_id"])).first()
        assert ok_job is not None
        assert ok_job.job_type == "policy_ingestion"
        assert ok_job.status == "completed"
        assert ok_job.progress == 100
        assert ok_job.user_id == admin.id
        assert (ok_job.result_payload or {}).get("policy_id") == out["policy_id"]

        def _boom(_path):
            raise RuntimeError("Corrupted PDF stream")

        monkeypatch.setattr("app.services.policy_ingestion_service.extract_pdf_text", _boom)
        bad_upload = UploadFile(filename="broken_policy.pdf", file=BytesIO(b"%PDF-1.4\nbad"))
        with pytest.raises(RuntimeError, match="Corrupted PDF stream"):
            PolicyIngestionService.ingest(
                db=db,
                company_id=comp.id,
                current_user=admin,
                upload=bad_upload,
                title="Broken Policy",
                version="1.0",
            )

        failed_job = (
            db.query(Job)
            .filter(Job.job_type == "policy_ingestion", Job.status == "failed")
            .first()
        )
        assert failed_job is not None
        assert "Corrupted PDF stream" in (failed_job.error_message or "")
        assert failed_job.user_id == admin.id
    finally:
        db.close()


def test_chat_agent_genai_and_multimodal_tools_recorded_with_rbac(tmp_path, monkeypatch):
    SessionLocal = _build_session()
    db = SessionLocal()
    orig_base = storage_service.base_dir
    try:
        storage_service.base_dir = tmp_path
        world = _seed_world(db)
        site_a = world["site_a"]
        worker_a = world["worker_a"]
        worker_b = world["worker_b"]

        sess = ChatService.create_session(
            db,
            worker_a,
            ChatSessionCreate(title="Warehouse Safety Chat", site_id=site_a.id),
        )
        text_resp = ChatService.send_message(
            db,
            sess.id,
            worker_a,
            ChatMessageCreate(content="What are walkway clearance rules?"),
        )
        assert text_resp.assistant_message.content

        text_job = db.query(Job).filter(Job.job_type == "agent_genai_execution").first()
        assert text_job is not None
        assert text_job.status == "completed"
        assert text_job.site_id == site_a.id
        assert text_job.user_id == worker_a.id
        assert (text_job.result_payload or {}).get("message_id") == str(text_resp.user_message.id)

        # User-scoped unassigned job RBAC check
        unscoped_sess = ChatService.create_session(
            db,
            worker_a,
            ChatSessionCreate(title="Unscoped Chat", site_id=None),
        )
        ChatService.send_message(
            db,
            unscoped_sess.id,
            worker_a,
            ChatMessageCreate(content="Check general safety guidelines"),
        )
        unscoped_job = (
            db.query(Job)
            .filter(Job.job_type == "agent_genai_execution", Job.site_id.is_(None))
            .first()
        )
        assert unscoped_job is not None
        own_view = JobService.get_job(db, unscoped_job.id, current_user=worker_a)
        assert own_view.id == unscoped_job.id
        with pytest.raises(ForbiddenError):
            JobService.get_job(db, unscoped_job.id, current_user=worker_b)

        # Multimodal attachment turn records cv_image_detection + multimodal_vqa_genai into chat_messages
        rel_chat_img = "chat/sample_worker.png"
        _save_dummy_png(tmp_path, rel_chat_img)
        att_uuid = uuid.uuid4()
        storage_service.register_chat_attachment(
            relative_path=rel_chat_img,
            owner_id=worker_a.id,
            session_id=sess.id,
            filename="sample_worker.png",
            media_type="image",
            mime_type="image/png",
            attachment_id=att_uuid,
        )
        monkeypatch.setattr(
            DetectionService,
            "run_parallel_detection_and_classification",
            classmethod(
                lambda cls, *args, **kwargs: (
                    [
                        {
                            "class_id": 0,
                            "class_name": "person",
                            "confidence": 0.92,
                            "bbox": [10.0, 10.0, 70.0, 110.0],
                        }
                    ],
                    0.0,
                    {"available": True, "predicted_class": "no_obstacles", "is_obstacle": False, "confidence": 0.99, "probabilities": {"no_obstacles": 0.99, "obstacles": 0.01}},
                )
            ),
        )
        mm_resp = ChatService.send_message(
            db,
            sess.id,
            worker_a,
            ChatMessageCreate(
                content="Check PPE compliance in this attached image",
                attachments=[{"id": str(att_uuid), "name": "sample_worker.png", "type": "image"}],
            ),
        )
        assert mm_resp.tools_called
        tool_names = [t["name"] for t in mm_resp.tools_called]
        assert "cv_image_detection" in tool_names
        assert "multimodal_vqa_genai" in tool_names

        msg_row = db.query(ChatMessage).filter(ChatMessage.id == mm_resp.user_message.id).first()
        assert msg_row is not None
        assert "cv_image_detection" in (msg_row.tool_name or [])
        assert "multimodal_vqa_genai" in (msg_row.tool_name or [])
        assert msg_row.result

        filtered_items, filtered_total = JobService.list_jobs(
            db,
            current_user=worker_a,
            job_type="agent_genai_execution",
        )
        assert filtered_total == 3
        assert all(j.job_type == "agent_genai_execution" for j in filtered_items)
    finally:
        storage_service.base_dir = orig_base
        db.close()


def test_review_history_and_ui_flow_trace(caplog):
    from app.api.v1.endpoints.traces import UiEventTracePayload, record_ui_event
    from app.services.review_service import ReviewService

    SessionLocal = _build_session()
    db = SessionLocal()
    try:
        world = _seed_world(db)
        admin = world["admin"]
        items, total = ReviewService.list_history(db, limit=10, offset=0, current_user=admin)
        assert total == 0
        assert items == []

        with caplog.at_level("INFO", logger="app.flow"):
            record_ui_event(
                UiEventTracePayload(tab_name="Intelligence Chat", portal="standard"),
                current_user=admin,
            )
            record_ui_event(
                UiEventTracePayload(tab_name="Companies", portal="super_admin"),
                current_user=admin,
            )
        flow_msgs = [r.message for r in caplog.records if r.name == "app.flow"]
        assert any("User clicked : Intelligence Chat" in m for m in flow_msgs)
        assert any("User clicked on tab in nav bar : Companies" in m for m in flow_msgs)
    finally:
        db.close()


def test_chat_analysis_populates_session_id_and_site_id_fks():
    from app.models.agent_review import ChatAnalysis
    from app.services.chat_summary_service import ChatSummaryService

    SessionLocal = _build_session()
    db = SessionLocal()
    try:
        world = _seed_world(db)
        site_a = world["site_a"]
        worker_a = world["worker_a"]

        sessions = []
        for idx in range(5):
            sess = ChatService.create_session(
                db,
                worker_a,
                ChatSessionCreate(title=f"Site Safety Batch Session {idx + 1}", site_id=site_a.id),
            )
            ChatService.send_message(
                db,
                sess.id,
                worker_a,
                ChatMessageCreate(content=f"Check helmet compliance rule {idx + 1}"),
            )
            sessions.append(sess)

        ChatSummaryService.sync_user_chat_analysis_batches(db, worker_a.id)
        row = db.query(ChatAnalysis).filter(ChatAnalysis.user_id == worker_a.id).first()
        assert row is not None
        assert row.session_id == sessions[-1].id
        assert row.site_id == site_a.id
        assert row.company_id == world["company"].id
        assert str(row.session_id) in (row.session_ids or [])
        assert str(row.site_id) in (row.site_ids or [])
    finally:
        db.close()


def test_serial_no_assigned_sequentially_without_gaps_after_rollback():
    from app.models.knowledge_compliance import Rule

    SessionLocal = _build_session()
    db = SessionLocal()
    try:
        r1 = Rule(id=uuid.uuid4(), name="Rule Seq 1", description="Desc 1", rule_type="required_object", parameters={}, policy_ref="R-1", severity="low", is_active=True)
        r2 = Rule(id=uuid.uuid4(), name="Rule Seq 2", description="Desc 2", rule_type="required_object", parameters={}, policy_ref="R-2", severity="low", is_active=True)
        db.add_all([r1, r2])
        db.commit()
        assert [r1.serial_no, r2.serial_no] == [1, 2]

        # Rolled-back flush must not burn serial_no=3
        r_fail = Rule(id=uuid.uuid4(), name="Rule Rolled Back", description="Desc X", rule_type="required_object", parameters={}, policy_ref="R-X", severity="low", is_active=True)
        db.add(r_fail)
        db.flush()
        assert r_fail.serial_no == 3
        db.rollback()

        r3 = Rule(id=uuid.uuid4(), name="Rule Seq 3", description="Desc 3", rule_type="required_object", parameters={}, policy_ref="R-3", severity="low", is_active=True)
        r4 = Rule(id=uuid.uuid4(), name="Rule Seq 4", description="Desc 4", rule_type="required_object", parameters={}, policy_ref="R-4", severity="low", is_active=True)
        db.add_all([r3, r4])
        db.commit()
        assert [r3.serial_no, r4.serial_no] == [3, 4]
    finally:
        db.close()
