"""Tests for parallel YOLO detection + ResNet-50 obstacle classification, JSON artifacts, DB tables, and Intelligence Chat."""

from __future__ import annotations

import io
import json
import os
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agentic.tools.analyse_media import analyse_media
from agentic.tools.query_database import question_to_read_only_sql, validate_read_only_sql
from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import ObstacleClassification
from app.models.inspections_media import Inspection
from app.models.users_sites import Company, Site, User
from app.services.classification_service import ClassificationService
from app.services.detection_service import DetectionService
from app.services.storage_service import storage_service

settings = get_settings()


def _sample_test_image(label_dir: str) -> Path | None:
    folder = _ROOT / "resnet" / "data" / "classification_dataset" / "test" / label_dir
    if not folder.exists():
        return None
    for p in sorted(folder.iterdir()):
        if p.is_file():
            return p
    return None


def test_resnet_classification_and_parallel_pipeline(tmp_path):
    """Verify ResNet-50 loads resnet50_best.pth and runs in parallel with YOLO."""
    ckpt = ClassificationService.get_checkpoint_path()
    assert ckpt is not None and os.path.exists(ckpt)

    obs_img = _sample_test_image("obstacles")
    clear_img = _sample_test_image("no_obstacles")

    if obs_img is not None:
        res_obs = ClassificationService.classify_image_file(str(obs_img))
        assert res_obs["available"] is True
        assert res_obs["predicted_class"] == "obstacles"
        assert res_obs["is_obstacle"] is True
        assert res_obs["confidence"] > 0.5

    if clear_img is not None:
        res_clr = ClassificationService.classify_image_file(str(clear_img))
        assert res_clr["available"] is True
        assert res_clr["predicted_class"] == "no_obstacles"
        assert res_clr["is_obstacle"] is False

    test_img_path = str(obs_img) if obs_img is not None else str(tmp_path / "blank.jpg")
    if obs_img is None:
        Image.new("RGB", (640, 480), color=(90, 90, 90)).save(test_img_path)

    dets, latency_ms, cls_res = DetectionService.run_parallel_detection_and_classification(test_img_path)
    assert isinstance(dets, list)
    assert latency_ms >= 0.0
    assert cls_res["available"] is True
    assert cls_res["predicted_class"] in ("obstacles", "no_obstacles")
    assert set(cls_res["probabilities"].keys()) == {"no_obstacles", "obstacles"}


def test_parallel_detection_and_classification_saves_json_and_db_table(client: TestClient):
    """Verify detect_media stores BOTH detection & classification JSONs and persists to separate DB tables."""
    db: Session = SessionLocal()
    default_pw = hash_password("SiteSense@2026")
    _suffix = uuid.uuid4().hex[:6]
    company = Company(name=f"Classification Co {_suffix}", code=f"CLS{_suffix.upper()}")
    db.add(company)
    db.flush()
    manager = User(
        name="Classification Manager",
        email=f"cls_mgr_{_suffix}@sitesense.io",
        role="manager",
        password_hash=default_pw,
        company_id=company.id,
    )
    db.add(manager)
    db.flush()

    site = Site(name=f"Classification Test Site {_suffix}", type="warehouse", location="Bay 4", active=True, company_id=company.id)
    db.add(site)
    db.flush()

    manager.site_id = site.id
    insp = Inspection(site_id=site.id, user_id=manager.id, status="pending", summary="Parallel CV test")
    db.add(insp)
    db.commit()

    manager_email = manager.email
    insp_id = str(insp.id)
    db.close()

    login_res = client.post(
        f"{settings.API_V1_PREFIX}/auth/login",
        json={"email": manager_email, "password": "SiteSense@2026"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['token']}"}

    obs_img = _sample_test_image("obstacles")
    if obs_img is not None:
        img_bytes = obs_img.read_bytes()
        filename = obs_img.name
    else:
        buf = io.BytesIO()
        Image.new("RGB", (640, 480), color=(110, 110, 110)).save(buf, format="JPEG")
        img_bytes = buf.getvalue()
        filename = "aisle_check.jpg"

    upload_res = client.post(
        f"{settings.API_V1_PREFIX}/inspections/{insp_id}/media",
        files={"file": (filename, io.BytesIO(img_bytes), "image/jpeg")},
        headers=headers,
    )
    assert upload_res.status_code == 201
    media_id = upload_res.json()["media"]["id"]

    detect_res = client.post(f"{settings.API_V1_PREFIX}/media/{media_id}/detect", headers=headers)
    assert detect_res.status_code == 200
    data = detect_res.json()

    assert data["obstacle_classification"] is not None
    assert data["obstacle_classification"]["predicted_class"] in ("obstacles", "no_obstacles")
    assert data["detection_json_path"]
    assert data["classification_json_path"]

    det_json_abs = storage_service.get_absolute_path(data["detection_json_path"])
    cls_json_abs = storage_service.get_absolute_path(data["classification_json_path"])
    assert det_json_abs.exists()
    assert cls_json_abs.exists()

    det_payload = json.loads(det_json_abs.read_text(encoding="utf-8"))
    cls_payload = json.loads(cls_json_abs.read_text(encoding="utf-8"))
    assert det_payload["media_id"] == media_id
    assert "detections" in det_payload
    assert cls_payload["media_id"] == media_id
    assert cls_payload["predicted_class"] == data["obstacle_classification"]["predicted_class"]

    # Verify separate obstacle_classifications table row & endpoint
    cls_get = client.get(f"{settings.API_V1_PREFIX}/media/{media_id}/classification", headers=headers)
    assert cls_get.status_code == 200
    cls_body = cls_get.json()
    assert cls_body["media_id"] == media_id
    assert len(cls_body["records"]) == 1
    assert cls_body["records"][0]["predicted_class"] == cls_payload["predicted_class"]

    verify_db: Session = SessionLocal()
    try:
        rows = (
            verify_db.query(ObstacleClassification)
            .filter(ObstacleClassification.media_id == uuid.UUID(media_id))
            .all()
        )
        assert len(rows) == 1
        assert rows[0].json_path == data["classification_json_path"]
    finally:
        verify_db.close()


def test_intelligence_chat_vqa_and_tools_include_obstacle_classification(client: TestClient):
    """Verify Intelligence Chat (/chat/vqa, analyse_media, query_database) integrates ResNet-50 classification."""
    db: Session = SessionLocal()
    user = User(
        name="Chat Tester",
        email=f"chat_cls_{uuid.uuid4().hex[:6]}@sitesense.io",
        role="admin",
        password_hash=hash_password("SiteSense@2026"),
    )
    db.add(user)
    db.commit()
    user_id = str(user.id)
    user_email = user.email
    db.close()

    login_res = client.post(
        f"{settings.API_V1_PREFIX}/auth/login",
        json={"email": user_email, "password": "SiteSense@2026"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['token']}"}

    obs_img = _sample_test_image("obstacles")
    if obs_img is not None:
        img_bytes = obs_img.read_bytes()
        img_path_str = str(obs_img)
    else:
        buf = io.BytesIO()
        Image.new("RGB", (320, 240), color=(140, 100, 60)).save(buf, format="JPEG")
        img_bytes = buf.getvalue()
        img_path_str = ""

    vqa_res = client.post(
        f"{settings.API_V1_PREFIX}/chat/vqa",
        files={"image": ("walkway.jpg", io.BytesIO(img_bytes), "image/jpeg")},
        data={"question": "Are there any obstacles blocking this walkway?", "include_policy": "false"},
        headers=headers,
    )
    assert vqa_res.status_code == 200
    vqa_json = vqa_res.json()
    assert vqa_json["obstacle_classification"] is not None
    assert vqa_json["obstacle_classification"]["available"] is True
    assert vqa_json["obstacle_classification"]["predicted_class"] in ("obstacles", "no_obstacles")

    if img_path_str:
        from agentic.security import ToolContext, reset_tool_context, set_tool_context

        ctx_token = set_tool_context(
            ToolContext.create(user_id=user_id, role="admin", all_sites=True)
        )
        try:
            tool_res = analyse_media(image_path=img_path_str)
        finally:
            reset_tool_context(ctx_token)
        assert tool_res["success"] is True
        assert tool_res["obstacle_classification"]["available"] is True
        assert tool_res["obstacle_classification"]["predicted_class"] == "obstacles"

    sql = question_to_read_only_sql("Show latest obstacle classification results")
    assert "obstacle_classifications" in sql
    assert validate_read_only_sql(sql) is True
