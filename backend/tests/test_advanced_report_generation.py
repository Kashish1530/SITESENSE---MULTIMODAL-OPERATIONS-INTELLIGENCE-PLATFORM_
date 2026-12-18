"""Comprehensive tests for Advanced Report Generation (5 report types x 3 formats, scopes, business rules, RBAC)."""

from io import BytesIO
import json
from pathlib import Path
import sys
import uuid

import fitz  # PyMuPDF
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review, Ticket
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Job, Media
from app.models.knowledge_compliance import Finding, Policy, Rule
from app.models.users_sites import Company, Site, User


def _seed_reporting_fixture():
    settings = get_settings()
    storage_root = Path(settings.MEDIA_STORAGE_PATH)
    storage_root.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    created_files: list[Path] = []
    try:
        co_a = Company(id=uuid.uuid4(), name=f"Alpha Safety Co {suffix}", code=f"ALF{suffix}".upper())
        co_b = Company(id=uuid.uuid4(), name=f"Beta Rival Co {suffix}", code=f"BET{suffix}".upper())
        db.add_all([co_a, co_b])
        db.flush()

        site_a1 = Site(name=f"Alpha Plant 1 {suffix}", type="warehouse", city="Austin", company_id=co_a.id)
        site_a2 = Site(name=f"Alpha Plant 2 {suffix}", type="construction", city="Dallas", company_id=co_a.id)
        site_b1 = Site(name=f"Beta Yard {suffix}", type="warehouse", city="Miami", company_id=co_b.id)
        db.add_all([site_a1, site_a2, site_b1])
        db.flush()

        admin_a = User(
            email=f"adv_admin_{suffix}@alpha.io",
            first_name="Alice",
            last_name="Admin",
            role="admin",
            company_id=co_a.id,
            company_name=co_a.name,
            password_hash=hash_password("SiteSense@2026"),
        )
        mgr_a = User(
            email=f"adv_mgr_{suffix}@alpha.io",
            first_name="Mark",
            last_name="Manager",
            role="manager",
            company_id=co_a.id,
            company_name=co_a.name,
            site_id=site_a1.id,
            password_hash=hash_password("SiteSense@2026"),
        )
        outsider_b = User(
            email=f"adv_b_{suffix}@beta.io",
            first_name="Bob",
            last_name="Outsider",
            role="admin",
            company_id=co_b.id,
            company_name=co_b.name,
            site_id=site_b1.id,
            password_hash=hash_password("SiteSense@2026"),
        )
        db.add_all([admin_a, mgr_a, outsider_b])
        db.flush()

        site_a1.user_id = mgr_a.id

        # Policies & Rules (including 1 rule with empty policy_ref to test missing policy reference warning)
        pol_a = Policy(
            title=f"SiteSense PPE Standard {suffix}",
            version="v2026.2",
            source_file=f"policies/{suffix}/ppe_standard.pdf",
            company_id=co_a.id,
        )
        db.add(pol_a)
        db.flush()

        rule_ppe = Rule(
            name=f"Helmet Mandate {suffix}",
            description="Workers must wear safety helmets in active zones.",
            rule_type="ppe",
            parameters={"required": ["helmet"]},
            policy_ref="PPE-4.1",
            severity="high",
            policy_id=pol_a.id,
        )
        rule_missing_ref = Rule(
            name=f"Unlinked Zone Rule {suffix}",
            description="Zone check with blank policy ref.",
            rule_type="clear_zone",
            parameters={},
            policy_ref="",
            severity="medium",
        )
        db.add_all([rule_ppe, rule_missing_ref])
        db.flush()

        # 1) Full Inspection with 2 detections linked to ONE finding, plus 1 REVIEW finding, plus pending job
        insp_full = Inspection(
            site_id=site_a1.id,
            user_id=mgr_a.id,
            assigned_to_user_id=mgr_a.id,
            status="completed",
            pass_rate=50.0,
            summary="Full Zone 1 Compliance Audit",
        )
        # 2) Detections-only inspection (0 confirmed findings)
        insp_dets_only = Inspection(
            site_id=site_a2.id,
            user_id=admin_a.id,
            status="completed",
            summary="Zone 2 Detection Scan Only",
        )
        # 3) No detections & pending processing inspection
        insp_pending = Inspection(
            site_id=site_a1.id,
            user_id=mgr_a.id,
            status="pending",
            summary="Pending Upload Batch",
        )
        db.add_all([insp_full, insp_dets_only, insp_pending])
        db.flush()

        insp_dir = storage_root / "inspections" / str(insp_full.id)
        insp_dir.mkdir(parents=True, exist_ok=True)
        img_rel = f"inspections/{insp_full.id}/zone1_{suffix}.jpg"
        ann_rel = f"inspections/{insp_full.id}/zone1_ann_{suffix}.png"
        Image.new("RGB", (240, 160), color=(200, 60, 40)).save(storage_root / img_rel, format="JPEG")
        Image.new("RGB", (240, 160), color=(25, 130, 195)).save(storage_root / ann_rel, format="PNG")
        created_files.extend([storage_root / img_rel, storage_root / ann_rel])

        m_full = Media(
            inspection_id=insp_full.id,
            site_id=site_a1.id,
            uploaded_by=mgr_a.id,
            type="image",
            path=f"https://minio.local/bucket/{img_rel}?X-Amz-Signature=SECRET123",
            annotated_path=ann_rel,
            is_annotated=True,
            filename=f"zone1_{suffix}.jpg",
            metadata_json={"minio_object_key": img_rel, "annotated_path": ann_rel},
        )
        m_dets_only = Media(
            inspection_id=insp_dets_only.id,
            site_id=site_a2.id,
            uploaded_by=admin_a.id,
            type="image",
            path=f"inspections/{insp_dets_only.id}/scan.jpg",
            filename="scan.jpg",
        )
        db.add_all([m_full, m_dets_only])
        db.flush()

        det_1 = Detection(
            media_id=m_full.id,
            site_id=site_a1.id,
            class_name="person_without_helmet",
            confidence=0.91,
            bounding_box=[12.0, 22.0, 120.0, 150.0],
            zone="Loading Bay A",
            model_version="YOLO11s",
        )
        det_2 = Detection(
            media_id=m_full.id,
            site_id=site_a1.id,
            class_name="safety_vest",
            confidence=0.87,
            bounding_box=[30.0, 40.0, 110.0, 145.0],
            zone="Loading Bay A",
            model_version="YOLO11s",
        )
        det_only = Detection(
            media_id=m_dets_only.id,
            site_id=site_a2.id,
            class_name="forklift",
            confidence=0.88,
            bounding_box=[10.0, 10.0, 90.0, 90.0],
            zone="Dock 2",
        )
        db.add_all([det_1, det_2, det_only])
        db.flush()

        # Multiple detections linked to ONE confirmed violation finding
        find_fail = Finding(
            inspection_id=insp_full.id,
            site_id=site_a1.id,
            rule_id=rule_ppe.id,
            media_id=m_full.id,
            status="fail",
            severity="high",
            title="Helmet Violation in Loading Bay A",
            evidence_ids=[str(det_1.id), str(det_2.id), str(m_full.id)],
            reasoning="Confirmed helmet violation linked to two CV detections.",
        )
        find_review = Finding(
            inspection_id=insp_full.id,
            site_id=site_a1.id,
            rule_id=rule_missing_ref.id,
            media_id=m_full.id,
            status="review",
            severity="medium",
            title="Clear Zone Needs Verification",
            evidence_ids=[str(m_full.id)],
            reasoning="Needs human review check.",
        )
        db.add_all([find_fail, find_review])
        db.flush()

        ticket = Ticket(
            finding_id=find_fail.id,
            inspection_id=insp_full.id,
            site_id=site_a1.id,
            title="Issue Hardhat in Loading Bay A",
            description="Assign helmet to dock crew",
            status="proposed",
            created_by=mgr_a.id,
        )
        job_pending = Job(
            inspection_id=insp_pending.id,
            site_id=site_a1.id,
            user_id=mgr_a.id,
            job_type="inspection_ingestion",
            status="processing",
            progress=40,
        )
        review_rec = Review(
            item_type="detection",
            item_id=det_1.id,
            inspection_id=insp_full.id,
            site_id=site_a1.id,
            reviewer_id=mgr_a.id,
            original_value={"class_name": "person_without_helmet"},
            action="accepted",
            reviewer_notes="Verified visual capture",
        )
        db.add_all([ticket, job_pending, review_rec])
        db.commit()

        return {
            "admin_hdrs": {"Authorization": f"Bearer {create_access_token(str(admin_a.id), admin_a.email, 'admin')}"},
            "mgr_hdrs": {"Authorization": f"Bearer {create_access_token(str(mgr_a.id), mgr_a.email, 'manager')}"},
            "outsider_hdrs": {"Authorization": f"Bearer {create_access_token(str(outsider_b.id), outsider_b.email, 'admin')}"},
            "site_a1_id": str(site_a1.id),
            "site_a2_id": str(site_a2.id),
            "insp_full_id": str(insp_full.id),
            "insp_dets_only_id": str(insp_dets_only.id),
            "insp_pending_id": str(insp_pending.id),
            "created_files": created_files,
        }
    finally:
        db.close()


def test_five_report_types_three_formats_and_critical_business_rules(client: TestClient):
    data = _seed_reporting_fixture()
    try:
        # 1. Comprehensive report for single inspection across PDF, XLSX, and JSON
        for fmt in ("pdf", "xlsx", "json"):
            res = client.post(
                "/api/v1/reports/generate-advanced",
                headers=data["mgr_hdrs"],
                json={
                    "report_kind": "comprehensive",
                    "format": fmt,
                    "scope": "inspection",
                    "inspection_id": data["insp_full_id"],
                },
            )
            assert res.status_code == 201, res.text
            rep = res.json()
            assert rep["format"] == fmt
            assert rep["report_kind"] == "comprehensive"

            dl = client.get(f"/api/v1/reports/{rep['id']}/download", headers=data["mgr_hdrs"])
            assert dl.status_code == 200
            if fmt == "pdf":
                doc = fitz.open(stream=dl.content, filetype="pdf")
                assert len(doc) >= 1
                assert any(len(doc[p].get_images()) >= 1 for p in range(len(doc)))
                txt = "\n".join(doc[p].get_text() for p in range(len(doc)))
                assert "Page 1 of" in txt
                doc.close()
            elif fmt == "xlsx":
                wb = load_workbook(BytesIO(dl.content))
                assert "Executive Summary" in wb.sheetnames
                assert "Detections" in wb.sheetnames
                assert "Findings & Compliance" in wb.sheetnames
                assert wb["Executive Summary"].freeze_panes == "A2"
            else:
                parsed = json.loads(dl.content.decode("utf-8"))
                # Critical business logic: 2 detections linked to 1 FAIL finding -> 1 confirmed violation, not 2
                assert parsed["executive_summary"]["total_ai_detections"] == 2
                assert parsed["executive_summary"]["confirmed_violations"] == 1
                assert parsed["executive_summary"]["review_findings"] == 1
                assert any("missing a governing policy clause" in w.lower() for w in parsed["warnings"])

        # 2. Individual report types: inspection, detection_evidence, compliance_findings, storage_manifest
        for kind in ("inspection", "detection_evidence", "compliance_findings", "storage_manifest"):
            r_kind = client.post(
                "/api/v1/reports/generate-advanced",
                headers=data["mgr_hdrs"],
                json={
                    "report_kind": kind,
                    "format": "json",
                    "scope": "inspection",
                    "inspection_id": data["insp_full_id"],
                },
            )
            assert r_kind.status_code == 201, r_kind.text
            dl_k = client.get(f"/api/v1/reports/{r_kind.json()['id']}/download", headers=data["mgr_hdrs"])
            payload = json.loads(dl_k.content.decode("utf-8"))
            assert payload["report_kind"] == kind
            if kind == "storage_manifest":
                # Must strip signed URL tokens/credentials!
                manifest_text = json.dumps(payload["storage_manifest"])
                assert "X-Amz-Signature" not in manifest_text
                assert "SECRET123" not in manifest_text

        # 3. Detections with NO confirmed findings
        prev_dets_only = client.post(
            "/api/v1/reports/preview",
            headers=data["admin_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": "json",
                "scope": "inspection",
                "inspection_id": data["insp_dets_only_id"],
            },
        )
        assert prev_dets_only.status_code == 200
        pd = prev_dets_only.json()
        assert pd["detections_count"] == 1
        assert pd["confirmed_violations_count"] == 0
        assert any("detections alone are not treated as violations" in w.lower() for w in pd["warnings"])

        # 4. Pending media processing + zero detections
        prev_pending = client.post(
            "/api/v1/reports/preview",
            headers=data["mgr_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": "json",
                "scope": "inspection",
                "inspection_id": data["insp_pending_id"],
            },
        )
        assert prev_pending.status_code == 200
        pp = prev_pending.json()
        assert pp["detections_count"] == 0
        assert pp["pending_processing_count"] >= 1
        assert any("pending" in w.lower() for w in pp["warnings"])

        # 5. Site-level aggregation + Report History verification
        site_res = client.post(
            "/api/v1/reports/generate-advanced",
            headers=data["admin_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": "json",
                "scope": "site",
                "site_id": data["site_a1_id"],
            },
        )
        assert site_res.status_code == 201, site_res.text

        hist = client.get("/api/v1/reports", headers=data["mgr_hdrs"])
        assert hist.status_code == 200
        assert hist.json()["total"] >= 5

        # 6. Cross-company and non-admin company scope blocks
        cross_co = client.post(
            "/api/v1/reports/preview",
            headers=data["outsider_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": "json",
                "scope": "inspection",
                "inspection_id": data["insp_full_id"],
            },
        )
        assert cross_co.status_code == 403

        mgr_co = client.post(
            "/api/v1/reports/generate-advanced",
            headers=data["mgr_hdrs"],
            json={
                "report_kind": "comprehensive",
                "format": "pdf",
                "scope": "company",
            },
        )
        assert mgr_co.status_code == 403
    finally:
        for p in data["created_files"]:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass
