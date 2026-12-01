import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ocr_module.models import OCRTextResult
from ocr_module.postprocessing import normalize_ocr_text
from ocr_module.site_intelligence import EntityType, SiteIntelligenceExtractor


def test_safety_helmet_vest_and_machinery_classified_correctly():
    extractor = SiteIntelligenceExtractor()
    items = [
        OCRTextResult(text="safety_helmet 78%", confidence=0.99, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
        OCRTextResult(text="safety_vest 84%", confidence=0.99, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
        OCRTextResult(text="machinery 85%", confidence=0.99, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
        OCRTextResult(text="vehicle 57%", confidence=0.99, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
        OCRTextResult(text="forklift 91%", confidence=0.99, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
        OCRTextResult(text="FIRE EXTINGUISHER", confidence=0.98, bounding_box=[[0, 0], [10, 0], [10, 10], [0, 10]]),
    ]
    report = extractor.analyze(
        media_name="test.jpg",
        ocr_results=items,
        full_text="safety_helmet 78% safety_vest 84% machinery 85% vehicle 57% forklift 91% FIRE EXTINGUISHER",
        processing_time_ms=10.0,
    )

    assert report.entities[0].entity_type == EntityType.SAFETY_PPE
    assert report.entities[0].entity_type.value == "Safety_PPE"
    assert report.entities[1].entity_type == EntityType.SAFETY_PPE
    assert report.entities[2].entity_type == EntityType.MACHINERY
    assert report.entities[2].entity_type.value == "machinery"
    assert report.entities[3].entity_type == EntityType.MACHINERY
    assert report.entities[4].entity_type == EntityType.MACHINERY
    assert report.entities[5].entity_type == EntityType.SAFETY_SIGNAGE
    assert any(c.rule_id == "RULE-PPE-001" for c in report.compliance_checks)


def test_normalize_ocr_text_repairs_spelling_and_glued_percentages():
    assert normalize_ocr_text("safety_helmet38%") == "safety_helmet 38%"
    assert normalize_ocr_text("peison 75%") == "person 75%"
    assert normalize_ocr_text("/est afetv st84%") == "safety_vest 84%"
    assert normalize_ocr_text("getty mages") == "gettyimages"
    assert normalize_ocr_text("safet/_helmet 79%") == "safety_helmet 79%"
    assert normalize_ocr_text("machinary 85%") == "machinery 85%"
    assert normalize_ocr_text("vehical 57%") == "vehicle 57%"


def test_storage_service_preserves_chat_prefix_for_minio():
    _BACKEND_DIR = str(Path(__file__).resolve().parents[1])
    if _BACKEND_DIR not in sys.path:
        sys.path.insert(0, _BACKEND_DIR)
    from app.services.storage_service import StorageService

    assert StorageService._to_minio_key("chat/sess-1/raw.jpg") == "chat/sess-1/raw.jpg"
    assert StorageService._to_minio_key("chat/sess-1/annotated_1.jpg") == "chat/sess-1/annotated_1.jpg"
    assert StorageService._to_minio_key("chat/sess-1/ocr_1.json") == "chat/sess-1/ocr_1.json"
    assert StorageService._to_minio_key("insp-1/raw.jpg") == "inspections/insp-1/raw.jpg"

