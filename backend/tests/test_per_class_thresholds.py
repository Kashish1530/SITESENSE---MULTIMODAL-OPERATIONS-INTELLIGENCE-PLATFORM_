"""Unit tests for Feature 2.9: per-class confidence thresholds and review routing."""

from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.class_thresholds import (
    DEFAULT_REVIEW_FLOOR,
    apply_per_class_thresholds,
    classify_detection_confidence,
    clear_threshold_cache,
    get_class_conf_threshold,
    load_per_class_thresholds,
)


def test_loads_all_16_classes_from_canonical_yaml():
    clear_threshold_cache()
    thresholds = load_per_class_thresholds()
    assert len(thresholds) == 16
    assert thresholds["pallet"] == 0.35
    assert thresholds["person"] == 0.40
    assert thresholds["fire_extinguisher"] == 0.45
    assert thresholds["forklift"] == 0.45


def test_normalizes_class_names_and_falls_back_to_default():
    thresholds = {"safety_helmet": 0.40, "fire_extinguisher": 0.45}
    assert get_class_conf_threshold("safety-helmet", thresholds=thresholds) == 0.40
    assert get_class_conf_threshold("Safety Helmet", thresholds=thresholds) == 0.40
    assert get_class_conf_threshold("unknown_object", default_threshold=0.42, thresholds=thresholds) == 0.42


def test_classify_accept_review_and_drop():
    thresholds = {"pallet": 0.35, "forklift": 0.45}

    accepted = classify_detection_confidence("pallet", 0.36, thresholds=thresholds, review_floor=0.15)
    assert accepted["decision"] == "accept"
    assert accepted["needs_review"] is False
    assert accepted["review_status"] is None

    # 0.38 is accepted for pallet (>= 0.35) but routed to review for forklift (< 0.45).
    review_forklift = classify_detection_confidence("forklift", 0.38, thresholds=thresholds, review_floor=0.15)
    assert review_forklift["decision"] == "review"
    assert review_forklift["needs_review"] is True
    assert review_forklift["review_status"] == "pending_review"
    assert review_forklift["class_conf_threshold"] == 0.45
    assert "forklift" in review_forklift["review_reason"]

    dropped = classify_detection_confidence("forklift", 0.10, thresholds=thresholds, review_floor=0.15)
    assert dropped["decision"] == "drop"
    assert dropped["needs_review"] is False


def test_apply_per_class_thresholds_annotates_and_summarizes():
    detections = [
        {"class_name": "pallet", "confidence": 0.38, "bbox": [0, 0, 10, 10]},
        {"class_name": "forklift", "confidence": 0.38, "bbox": [0, 0, 20, 20]},
        {"class_name": "person", "confidence": 0.12, "bbox": [0, 0, 5, 5]},
    ]
    kept, summary = apply_per_class_thresholds(
        detections,
        default_threshold=0.40,
        review_floor=DEFAULT_REVIEW_FLOOR,
        thresholds={"pallet": 0.35, "forklift": 0.45, "person": 0.40},
    )
    assert len(kept) == 2
    by_cls = {d["class_name"]: d for d in kept}
    assert by_cls["pallet"]["needs_review"] is False
    assert by_cls["pallet"]["class_conf_threshold"] == 0.35
    assert by_cls["forklift"]["needs_review"] is True
    assert by_cls["forklift"]["review_status"] == "pending_review"
    assert by_cls["forklift"]["class_conf_threshold"] == 0.45

    assert summary["accepted_count"] == 1
    assert summary["routed_to_review_count"] == 1
    assert summary["dropped_below_floor_count"] == 1
