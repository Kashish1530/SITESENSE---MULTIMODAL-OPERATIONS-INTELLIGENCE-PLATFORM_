"""End-to-end tests for Feature 6.9: Zone Configuration Editor <-> CV/Video Pipeline."""

import io
import os
import sys
import uuid
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.system import AuditLog
from app.models.computer_vision import Detection, ZoneConfig
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding
from app.models.users_sites import Site, SiteMembership, User
from app.services.detection_service import DetectionService
from app.services.storage_service import storage_service
from app.services.video_service import VideoService
from app.services.zone_service import ZoneService

settings = get_settings()

ROOT_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src"))
if ROOT_SRC not in sys.path:
    sys.path.insert(0, ROOT_SRC)

from zone_engine import ZoneEngine


def _seed_site_users_and_media(camera_id: str):
    session: Session = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        pw = hash_password("SiteSense@2026")
        admin = User(
            name="Zone Admin",
            email=f"zadmin_{suffix}@sitesense.io",
            role="admin",
            password_hash=pw,
        )
        reviewer = User(
            name="Zone Reviewer",
            email=f"zrev_{suffix}@sitesense.io",
            role="reviewer",
            password_hash=pw,
        )
        site = Site(
            name=f"Zone Pipeline Plant {suffix}",
            type="warehouse",
            location="Dock Sector",
            active=True,
        )
        session.add_all([admin, reviewer, site])
        session.flush()
        session.add_all([
            SiteMembership(user_id=admin.id, site_id=site.id),
            SiteMembership(user_id=reviewer.id, site_id=site.id),
        ])
        insp = Inspection(
            site_id=site.id,
            user_id=admin.id,
            status="pending",
            summary="M6.9 pipeline verification",
        )
        session.add(insp)
        session.flush()

        # Save real 1280x720 frame image so PreprocessingService & PIL read exact dimensions
        rel_path = f"uploads/test_m6_9_{suffix}.jpg"
        abs_path = str(storage_service.resolve_safe_path(rel_path))
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        Image.new("RGB", (1280, 720), color=(90, 95, 100)).save(abs_path, format="JPEG")

        media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            filename=f"frame_{camera_id}.jpg",
            path=rel_path,
            type="image",
            mime_type="image/jpeg",
            uploaded_by=admin.id,
            metadata_json={"camera_id": camera_id},
        )
        session.add(media)
        session.commit()

        admin_tok = create_access_token(str(admin.id), admin.email, admin.role)
        reviewer_tok = create_access_token(str(reviewer.id), reviewer.email, reviewer.role)
        return {
            "site_id": str(site.id),
            "admin_id": str(admin.id),
            "admin_token": admin_tok,
            "reviewer_token": reviewer_tok,
            "inspection_id": str(insp.id),
            "media_id": str(media.id),
            "abs_path": abs_path,
        }
    finally:
        session.close()


def test_admin_defines_zone_and_counting_line_pipeline_uses_without_code_change(
    client: TestClient, monkeypatch
):
    camera_id = f"loading-dock-cam-{uuid.uuid4().hex[:5]}"
    seeded = _seed_site_users_and_media(camera_id)
    admin_hdr = {"Authorization": f"Bearer {seeded['admin_token']}"}

    # 1. Admin creates a polygon exclusion zone & a counting line using UI normalized (0-100) coordinates
    poly_res = client.post(
        "/api/v1/zones",
        json={
            "site_id": seeded["site_id"],
            "camera_id": camera_id,
            "name": "Crane Exclusion Zone C3",
            "zone_type": "polygon",
            "coordinates": [[10.0, 10.0], [50.0, 10.0], [50.0, 50.0], [10.0, 50.0]],
            "applicable_classes": ["demo-forklift"],
            "rules_config": {
                "coordinate_space": "normalized_100",
                "clear_required": True,
                "zone_type": "exclusion",
            },
            "is_active": True,
        },
        headers=admin_hdr,
    )
    assert poly_res.status_code == 201, poly_res.text

    line_res = client.post(
        "/api/v1/zones",
        json={
            "site_id": seeded["site_id"],
            "camera_id": camera_id,
            "name": "Bay 3 Entry Line",
            "zone_type": "counting_line",
            "coordinates": [[0.0, 60.0], [100.0, 60.0]],
            "applicable_classes": ["demo-person", "demo-forklift"],
            "rules_config": {
                "coordinate_space": "normalized_100",
                "direction": "both",
            },
            "is_active": True,
        },
        headers=admin_hdr,
    )
    assert line_res.status_code == 201, line_res.text

    # 2. Verify persisted camera config is retrievable via GET /zones
    get_res = client.get(
        f"/api/v1/zones?site_id={seeded['site_id']}&camera_id={camera_id}",
        headers=admin_hdr,
    )
    assert get_res.status_code == 200
    summary = get_res.json()
    assert len(summary["zones"]) == 1
    assert summary["zones"][0]["name"] == "Crane Exclusion Zone C3"
    assert len(summary["lines"]) == 1
    assert summary["lines"][0]["name"] == "Bay 3 Entry Line"

    # 3. Run DetectionService.detect_media on 1280x720 image with mocked detections inside [10..50%, 10..50%]
    # Pixel box [200, 150, 400, 300] has center (300, 225) -> (23.4%, 31.2%) of 1280x720.
    monkeypatch.setattr(
        DetectionService,
        "run_inference_on_file",
        classmethod(
            lambda cls, *args, **kwargs: (
                [
                    {
                        "class_id": 11,
                        "class_name": "forklift",
                        "confidence": 0.94,
                        "bbox": [200.0, 150.0, 400.0, 300.0],
                    },
                    {
                        "class_id": 5,
                        "class_name": "pallet",
                        "confidence": 0.88,
                        "bbox": [200.0, 150.0, 400.0, 300.0],
                    },
                ],
                12.5,
            )
        ),
    )

    session = SessionLocal()
    try:
        admin_user = session.query(User).filter(User.id == uuid.UUID(seeded["admin_id"])).first()
        det_res = DetectionService.detect_media(
            session,
            uuid.UUID(seeded["media_id"]),
            admin_user,
            save_annotated=False,
        )
        assert det_res["total_detections"] == 2
        by_class = {d.class_name: d for d in det_res["detections"]}
        # Forklift matches applicable_classes -> placed into configured zone
        assert by_class["forklift"].zone == "Crane Exclusion Zone C3"
        # Pallet is NOT in applicable_classes -> NOT attributed to that zone
        assert by_class["pallet"].zone == "General Site Area"

        # Finding persisted automatically using new zone name
        findings = (
            session.query(Finding)
            .filter(Finding.media_id == uuid.UUID(seeded["media_id"]), Finding.status == "fail")
            .all()
        )
        assert any("Crane Exclusion Zone C3" in f.reasoning for f in findings)

        # 4. Verify VideoService._build_zone_config_dict + ZoneEngine scales polygons & counting lines cleanly
        active_zones = ZoneService.get_active_zones_for_evaluation(
            session, uuid.UUID(seeded["site_id"]), camera_id=camera_id
        )
        cfg = VideoService._build_zone_config_dict(
            active_zones, frame_width=1280, frame_height=720
        )
        engine = ZoneEngine(config_source=cfg)
        zone_obj = next(iter(engine.zones.values()))
        assert zone_obj["name"] == "Crane Exclusion Zone C3"
        assert zone_obj["prohibited"] == {11}  # only forklift ID 11
        minx, miny, maxx, maxy = zone_obj["polygon"].bounds
        assert round(minx) == 128 and round(maxx) == 640
        assert round(miny) == 72 and round(maxy) == 360

        line_obj = next(iter(engine.counting_lines.values()))
        assert line_obj.name == "Bay 3 Entry Line"
        assert line_obj.count_classes == {0, 11}
        assert line_obj.p1.tolist() == [0.0, 432.0]
        assert line_obj.p2.tolist() == [1280.0, 432.0]

        # Track crossing line y=432 and entering polygon [128..640, 72..360]
        _, cross_1 = engine.evaluate_tracks(
            [{"track_id": 7, "class_id": 11, "confidence": 0.9, "bbox": [250, 400, 350, 500]}],
            timestamp=0.0,
            evaluate_machinery_danger=False,
        )
        assert cross_1 == []
        viol_2, cross_2 = engine.evaluate_tracks(
            [{"track_id": 7, "class_id": 11, "confidence": 0.9, "bbox": [250, 150, 350, 250]}],
            timestamp=1.0,
            evaluate_machinery_danger=False,
        )
        assert len(cross_2) == 1
        assert cross_2[0]["line_name"] == "Bay 3 Entry Line"
        assert len(viol_2) == 1
        assert viol_2[0]["zone_name"] == "Crane Exclusion Zone C3"
    finally:
        if os.path.exists(seeded["abs_path"]):
            try:
                os.remove(seeded["abs_path"])
            except OSError:
                pass
        session.close()


def test_zone_update_delete_camera_isolation_and_rbac(client: TestClient):
    seeded = _seed_site_users_and_media("cam-north")
    admin_hdr = {"Authorization": f"Bearer {seeded['admin_token']}"}
    rev_hdr = {"Authorization": f"Bearer {seeded['reviewer_token']}"}

    create_res = client.post(
        "/api/v1/zones",
        json={
            "site_id": seeded["site_id"],
            "camera_id": "cam-north",
            "name": "North Staging Zone",
            "zone_type": "polygon",
            "coordinates": [[20, 20], [80, 20], [80, 80], [20, 80]],
            "applicable_classes": ["person"],
            "rules_config": {"coordinate_space": "normalized_100"},
            "is_active": True,
        },
        headers=admin_hdr,
    )
    assert create_res.status_code == 201
    zone_id = create_res.json()["id"]

    # Non-admin cannot update or delete zones
    assert client.put(
        f"/api/v1/zones/{zone_id}",
        json={"name": "Unauthorized Edit"},
        headers=rev_hdr,
    ).status_code == 403
    assert client.delete(f"/api/v1/zones/{zone_id}", headers=rev_hdr).status_code == 403

    # Camera isolation: cam-south does not receive cam-north's zone
    session = SessionLocal()
    try:
        south_zones = ZoneService.get_active_zones_for_evaluation(
            session, uuid.UUID(seeded["site_id"]), camera_id="cam-south"
        )
        assert south_zones == []
        north_zones = ZoneService.get_active_zones_for_evaluation(
            session, uuid.UUID(seeded["site_id"]), camera_id="cam-north"
        )
        assert len(north_zones) == 1
    finally:
        session.close()

    # Admin updates zone name & deactivates it
    upd_res = client.put(
        f"/api/v1/zones/{zone_id}",
        json={
            "name": "North Staging Zone v2",
            "applicable_classes": ["forklift"],
            "is_active": False,
        },
        headers=admin_hdr,
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["name"] == "North Staging Zone v2"
    assert upd_res.json()["is_active"] is False

    # Deactivated zone is no longer evaluated
    session = SessionLocal()
    try:
        assert (
            ZoneService.get_active_zones_for_evaluation(
                session, uuid.UUID(seeded["site_id"]), camera_id="cam-north"
            )
            == []
        )
    finally:
        session.close()

    # Admin deletes zone and audit events exist
    del_res = client.delete(f"/api/v1/zones/{zone_id}", headers=admin_hdr)
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "deleted"

    session = SessionLocal()
    try:
        actions = {
            row.action
            for row in session.query(AuditLog)
            .filter(AuditLog.entity_id == uuid.UUID(str(zone_id)))
            .all()
        }
        assert {"create_zone", "update_zone", "delete_zone"}.issubset(actions)
    finally:
        if os.path.exists(seeded["abs_path"]):
            try:
                os.remove(seeded["abs_path"])
            except OSError:
                pass
        session.close()
