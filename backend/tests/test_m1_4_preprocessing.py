import io
import sys
import uuid
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw

from app.config.settings import get_settings
from app.db.session import SessionLocal
from app.models import Company, Inspection, Media, Site, User
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.policy_ingestion_service import PolicyIngestionService
from app.services.preprocessing_service import PreprocessingService

settings = get_settings()

# Ensure src/ocr_module is importable when running standalone test
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ocr_module.preprocessing import preprocess_image as ocr_preprocess_image


def _make_text_scan_bgr(lines: list[str], width: int = 900, height: int = 420) -> np.ndarray:
    """Render clean high-contrast synthetic document text on white paper."""
    canvas = np.full((height, width, 3), 255, dtype=np.uint8)
    y = 70
    for line in lines:
        cv2.putText(
            canvas,
            line,
            (50, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.15,
            (15, 15, 15),
            3,
            cv2.LINE_AA,
        )
        y += 85
    return canvas


def test_m1_4_image_resize_standardization_and_exif_orientation(tmp_path):
    # 1. Oversized RGBA PNG -> standardized RGB <= max_dimension
    big_rgba = Image.new("RGBA", (3200, 1600), (20, 100, 200, 180))
    big_path = tmp_path / "oversized_alpha.png"
    big_rgba.save(big_path)

    prep = PreprocessingService.prepare_image_for_inference(big_path, max_dimension=1024)
    try:
        assert prep["cleanup_required"] is True
        assert prep["final_shape"] == (512, 1024)
        with Image.open(prep["path"]) as normalized:
            assert normalized.mode == "RGB"
            assert max(normalized.size) == 1024
    finally:
        if prep["cleanup_required"]:
            Path(prep["path"]).unlink(missing_ok=True)

    # 2. Already compliant RGB JPEG -> fast passthrough without rewrite
    ok_rgb = Image.new("RGB", (800, 600), (40, 80, 120))
    ok_path = tmp_path / "compliant.jpg"
    ok_rgb.save(ok_path, format="JPEG")
    pass_res = PreprocessingService.prepare_image_for_inference(ok_path, max_dimension=1024)
    assert pass_res["cleanup_required"] is False
    assert pass_res["steps_applied"] == ["validated_passthrough"]

    # 3. EXIF Orientation=6 (90 deg CW rotation needed) -> transposed upright before OCR/YOLO
    raw_landscape = Image.new("RGB", (600, 300), (240, 240, 240))
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 CW (270 CCW stored)
    exif_path = tmp_path / "rotated_exif.jpg"
    raw_landscape.save(exif_path, format="JPEG", exif=exif)

    res = PreprocessingService.preprocess_image(exif_path)
    assert res["exif_orientation"] == 6
    assert res["exif_transposed"] is True
    # After transposing 600x300 with tag 6, output becomes portrait 300x600 (shape H=600, W=300)
    assert res["final_shape"] == (600, 300)


def test_m1_4_rotated_scan_and_skew_correction_and_ocr_module_sharing(tmp_path):
    upright = _make_text_scan_bgr(
        [
            "SAFETY INSPECTION REPORT 2026",
            "HELMET AND HARNESS MANDATORY",
            "ZONE ALPHA CLEARANCE VERIFIED",
        ]
    )
    # Rotate 90 deg CCW without EXIF so text lines run vertically
    rotated_90 = cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE)
    scan_path = tmp_path / "rotated_scan.png"
    cv2.imwrite(str(scan_path), rotated_90)

    # Shared ocr_module.preprocessing delegates centrally and fixes 90-degree alignment + contrast
    processed, meta = ocr_preprocess_image(scan_path)
    assert meta["rotated_90_aligned"] is True
    assert processed.shape[1] > processed.shape[0]  # Back to landscape horizontal text layout
    assert "rotate_90_horizontal_align" in meta["steps_applied"]

    # Skewed by -8 degrees -> central deskew rotates back toward horizontal
    skewed = PreprocessingService._rotate_bound_white(upright, -8.0)
    skew_res_img, skew_meta = PreprocessingService.preprocess_image_array(
        skewed,
        correct_document_orientation_flag=True,
        enable_deskew=True,
        enhance_for_ocr_flag=True,
    )
    assert abs(skew_meta["deskew_angle"]) >= 5.0
    assert skew_res_img.shape[0] > 0 and skew_res_img.shape[1] > 0

    # Upside-down 180-deg fallback picks orientation with highest confidence
    upside_down = cv2.rotate(upright, cv2.ROTATE_180)

    def mock_ocr_runner(arr: np.ndarray) -> dict:
        # Score upright much higher than upside-down by comparing top-half vs bottom-half or template match
        diff_upright = float(np.mean(np.abs(arr.astype(np.float32) - cv2.resize(upright, (arr.shape[1], arr.shape[0])).astype(np.float32))))
        if diff_upright < 10.0:
            return {"text": "SAFETY INSPECTION REPORT 2026", "confidences": [0.96]}
        return {"text": "?", "confidences": [0.21]}

    fallback_res = PreprocessingService.ocr_array_with_orientation_fallback(upside_down, mock_ocr_runner)
    assert fallback_res["orientation_angle_applied"] == 180
    assert "SAFETY INSPECTION" in fallback_res["text"]


def test_m1_4_three_minute_video_sampling_configured_rate(tmp_path, monkeypatch):
    # Deterministic plan check for 3-minute (180s) videos at configured sampling rates
    plan_1fps = PreprocessingService.compute_video_sample_indices(
        total_frames=5400, source_fps=30.0, sample_fps=1.0
    )
    assert plan_1fps["duration_seconds"] == 180.0
    assert plan_1fps["expected_samples"] == 180
    assert len(plan_1fps["indices"]) == 180

    plan_2fps = PreprocessingService.compute_video_sample_indices(
        total_frames=4500, source_fps=25.0, sample_fps=2.0
    )
    assert plan_2fps["duration_seconds"] == 180.0
    assert plan_2fps["expected_samples"] == 360

    # Real 3-minute (180s @ 2fps = 360 frames) synthetic MP4 sampled at configured 0.5 fps -> 90 frames
    vid_path = tmp_path / "three_minute_site_walk.mp4"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 2.0, (160, 120))
    assert writer.isOpened()
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    for idx in range(360):
        frame[:, :] = (idx % 200, 60, 120)
        writer.write(frame)
    writer.release()

    from app.services import preprocessing_service as pre_mod

    monkeypatch.setattr(pre_mod.settings, "PREPROCESS_VIDEO_SAMPLE_FPS", 0.5)
    plan, iterator = PreprocessingService.iter_sampled_video_frames(vid_path, max_dimension=128)
    sampled = list(iterator)
    assert plan["duration_seconds"] == 180.0
    assert plan["sample_fps"] == 0.5
    assert len(sampled) == 90
    # Each sampled frame is standardized to max_dimension=128 (128x96)
    assert sampled[0][2].shape == (96, 128, 3)


def test_m1_4_scanned_pdf_converted_to_oriented_images_and_ingested(tmp_path, monkeypatch):
    # Create an image-only PDF (NO embedded text layer) containing a 90-deg rotated scanned image
    upright = _make_text_scan_bgr(["HARD HAT REQUIRED IN ZONE 4"])
    rotated_scan = cv2.rotate(upright, cv2.ROTATE_90_COUNTERCLOCKWISE)
    scan_png = tmp_path / "scan_page.png"
    cv2.imwrite(str(scan_png), rotated_scan)

    pdf_path = tmp_path / "scanned_safety_checklist.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=900)
    page.insert_image(page.rect, filename=str(scan_png))
    doc.save(str(pdf_path))
    doc.close()

    # Confirm the raw PDF truly has zero embedded text before preprocessing
    with pymupdf.open(str(pdf_path)) as raw_doc:
        assert raw_doc[0].get_text().strip() == ""

    seen_shapes: list[tuple[int, int]] = []

    def fake_ocr_runner(arr: np.ndarray) -> dict:
        seen_shapes.append(arr.shape[:2])
        # After 90-degree alignment, width > height (horizontal text orientation)
        assert arr.shape[1] > arr.shape[0]
        return {"text": "HARD HAT REQUIRED IN ZONE 4", "confidences": [0.95]}

    ocr_pages = PreprocessingService.extract_scanned_pdf_pages_via_ocr(
        pdf_path, dpi=150, ocr_runner=fake_ocr_runner
    )
    assert len(seen_shapes) == 1
    assert len(ocr_pages) == 1
    assert ocr_pages[0]["has_text"] is True
    assert ocr_pages[0]["ocr_applied"] is True
    assert ocr_pages[0]["rotated_90_aligned"] is True
    assert "HARD HAT REQUIRED IN ZONE 4" in ocr_pages[0]["text"]

    # Also verify PolicyIngestionService accepts scanned PDFs instead of raising 'need OCR support'
    monkeypatch.setattr(
        PreprocessingService,
        "extract_scanned_pdf_pages_via_ocr",
        staticmethod(lambda *a, **kw: ocr_pages),
    )

    class _DummyEmbedModel:
        def encode(self, texts, **kwargs):
            return [[0.01] * 384 for _ in texts]

    monkeypatch.setattr("app.services.policy_ingestion_service.get_embedding_model", lambda: _DummyEmbedModel())
    monkeypatch.setattr("genai.embeddings.embedding_services.generate_embeddings", lambda model, chunks: [[0.01] * 384 for _ in chunks])
    monkeypatch.setattr(
        "genai.embeddings.embedding_services.build_embedding_records",
        lambda chunks, vecs: [{"embedding": v} for v in vecs],
    )

    class _FakeUpload:
        def __init__(self, file_path: Path):
            self.filename = file_path.name
            self.file = io.BytesIO(file_path.read_bytes())

    # Verify DocumentIngestionService scanned-PDF path calls centralized OCR extraction too
    from app.services.document_ingestion_service import _extract_pages_for_file

    extracted_doc_pages = _extract_pages_for_file(pdf_path)
    assert len(extracted_doc_pages) == 1
    assert "HARD HAT REQUIRED IN ZONE 4" in extracted_doc_pages[0]["text"]

    with SessionLocal() as db:
        company = db.query(Company).first()
        if not company:
            company = Company(
                id=uuid.uuid4(),
                name="M14 Scan Corp",
                code="M14SCAN",
            )
            db.add(company)
            db.flush()
        site = db.query(Site).first()
        if not site:
            site = Site(id=uuid.uuid4(), name="M14 Scan Site", type="warehouse", location="Plant B", active=True, company_id=company.id)
            db.add(site)
            db.flush()
        admin = db.query(User).filter(User.role == "admin").first()
        if not admin:
            admin = User(
                id=uuid.uuid4(),
                name="M14 Admin",
                email="m14-admin@example.com",
                password_hash="x",
                role="admin",
                company_id=company.id,
            )
            db.add(admin)
            db.flush()
        db.commit()

        policy_res = PolicyIngestionService.ingest(
            db=db,
            company_id=company.id,
            current_user=admin,
            upload=_FakeUpload(pdf_path),
            title="Scanned Policy PDF",
            version="1.0",
        )
        assert policy_res["chunks_created"] >= 1
        assert policy_res["pages_extracted"] == 1
