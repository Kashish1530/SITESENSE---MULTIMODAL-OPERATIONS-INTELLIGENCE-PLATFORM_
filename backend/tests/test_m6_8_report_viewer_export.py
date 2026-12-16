"""Tests for Feature 6.8: Report viewer & external PDF export with intact embedded evidence images."""

import io
from pathlib import Path
import sys
import uuid

import fitz  # PyMuPDF
from fastapi.testclient import TestClient
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config.settings import get_settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Company, Site, User


def test_exported_pdf_embeds_valid_evidence_images_and_opens_intact(client: TestClient):
    """AC: Exported PDF opens cleanly elsewhere with its evidence images intact."""
    settings = get_settings()
    storage_root = Path(settings.MEDIA_STORAGE_PATH)
    storage_root.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    created_files: list[Path] = []
    try:
        company = Company(id=uuid.uuid4(), name=f"Export Co {suffix}", code=f"EXP{suffix.upper()}")
        site = Site(name=f"Export Plant {suffix}", type="warehouse", city="Austin", company_id=company.id)
        mgr = User(
            email=f"exp_mgr_{suffix}@sitesense.io",
            full_name="Export Manager",
            role="manager",
            password_hash=hash_password("SiteSense@2026"),
            company_id=company.id,
        )
        db.add(company)
        db.flush()
        db.add_all([site, mgr])
        db.flush()

        insp = Inspection(site_id=site.id, user_id=mgr.id, status="completed", pass_rate=50.0)
        db.add(insp)
        db.flush()

        insp_dir = storage_root / "inspections" / str(insp.id)
        insp_dir.mkdir(parents=True, exist_ok=True)

        # Save real raw evidence JPEG & annotated PNG on disk
        raw_rel = f"inspections/{insp.id}/raw_spill_{suffix}.jpg"
        ann_rel = f"inspections/{insp.id}/annotated_helmet_{suffix}.png"
        raw_abs = storage_root / raw_rel
        ann_abs = storage_root / ann_rel

        Image.new("RGB", (320, 200), color=(210, 80, 50)).save(raw_abs, format="JPEG")
        Image.new("RGB", (360, 220), color=(30, 140, 200)).save(ann_abs, format="PNG")
        created_files.extend([raw_abs, ann_abs])

        m_raw = Media(
            inspection_id=insp.id,
            site_id=site.id,
            uploaded_by=mgr.id,
            type="image",
            path=raw_rel,
            filename=f"raw_spill_{suffix}.jpg",
        )
        m_ann = Media(
            inspection_id=insp.id,
            site_id=site.id,
            uploaded_by=mgr.id,
            type="image",
            path=raw_rel,
            annotated_path=ann_rel,
            is_annotated=True,
            filename=f"helmet_bay_{suffix}.png",
        )
        db.add_all([m_raw, m_ann])
        db.flush()

        r_ppe = Rule(
            name="Helmet Compliance Check",
            description="Workers must wear safety helmets.",
            rule_type="ppe",
            parameters={"required": ["helmet"]},
            policy_ref="WHP-003",
            severity="high",
        )
        db.add(r_ppe)
        db.flush()

        finding = Finding(
            inspection_id=insp.id,
            rule_id=r_ppe.id,
            media_id=m_ann.id,
            status="fail",
            evidence_ids=[str(m_ann.id), str(m_raw.id)],
            reasoning="Observed missing helmet in Bay 4.",
            severity="high",
        )
        ext = Extraction(
            media_id=m_raw.id,
            field_name="bay_supervisor",
            value="Jordan Lee",
            confidence=0.94,
            status="verified",
        )
        db.add_all([finding, ext])
        db.commit()

        insp_id = str(insp.id)
        mgr_hdrs = {"Authorization": f"Bearer {create_access_token(str(mgr.id), mgr.email, 'manager')}"}
    finally:
        db.close()

    # 1. Generate PDF via API endpoint
    gen_res = client.post(
        "/api/v1/reports/generate",
        headers=mgr_hdrs,
        json={"inspection_id": insp_id, "format": "pdf"},
    )
    assert gen_res.status_code == 201
    rep_meta = gen_res.json()
    report_id = rep_meta["id"]
    pdf_disk_path = Path(rep_meta["file_path"])
    created_files.append(pdf_disk_path)

    # 2. Download exported PDF artifact externally
    dl_res = client.get(f"/api/v1/reports/{report_id}/download", headers=mgr_hdrs)
    assert dl_res.status_code == 200
    assert dl_res.headers["content-type"] == "application/pdf"
    pdf_bytes = dl_res.content
    assert pdf_bytes.startswith(b"%PDF-")

    # 3. Open exported PDF independently with PyMuPDF and verify images & content are intact
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        assert len(doc) >= 1
        full_text = "\n".join(page.get_text() for page in doc)
        assert f"Export Plant {suffix}" in full_text
        assert "Helmet Compliance Check (WHP-003)" in full_text
        assert "Jordan Lee" in full_text
        assert "5. EVIDENCE PHOTOGRAPHS & ANNOTATED FRAMES" in full_text
        assert "External Audit Deliverable" in full_text

        all_img_xrefs = []
        for page in doc:
            for img_tuple in page.get_images(full=True):
                all_img_xrefs.append(img_tuple[0])

        assert len(all_img_xrefs) >= 2, f"Expected >=2 embedded images, found {len(all_img_xrefs)}"
        for xref in all_img_xrefs:
            extracted = doc.extract_image(xref)
            assert extracted and extracted.get("image")
            with Image.open(io.BytesIO(extracted["image"])) as decoded_img:
                assert decoded_img.width > 0 and decoded_img.height > 0

    for fp in created_files:
        try:
            fp.unlink(missing_ok=True)
        except Exception:
            pass
