"""Validation suite for SiteSense Feature 7.1 (Golden Test Sets)."""

import json
from pathlib import Path
from typing import Dict, Any

ROOT_DIR = Path(__file__).resolve().parent.parent
GOLDEN_DIR = ROOT_DIR / "evals" / "golden_sets"


def validate_all_golden_sets() -> Dict[str, Any]:
    """Verify structure, ground-truth labels, and on-disk files for all three golden sets."""
    vision_path = GOLDEN_DIR / "vision_test_set.json"
    retrieval_path = GOLDEN_DIR / "retrieval_test_set.json"
    agent_path = GOLDEN_DIR / "agent_test_set.json"

    for p in (vision_path, retrieval_path, agent_path):
        if not p.is_file():
            raise FileNotFoundError(f"Missing golden test set: {p}")

    # 1. Vision golden set (labelled images + labelled videos covering 16 classes)
    vision = json.loads(vision_path.read_text(encoding="utf-8"))
    images = vision.get("images", [])
    videos = vision.get("videos", [])
    assert len(images) >= 16, "Vision golden set must include labelled test images."
    assert len(videos) >= 2, "Vision golden set must include labelled sample videos."

    classes_seen = set()
    for img in images:
        img_file = ROOT_DIR / img["image_path"]
        lbl_file = ROOT_DIR / img["label_path"]
        assert img_file.is_file(), f"Missing labelled image: {img_file}"
        assert lbl_file.is_file(), f"Missing YOLO label file: {lbl_file}"
        assert img.get("annotations"), f"Image missing bounding-box annotations: {img['id']}"
        for ann in img["annotations"]:
            assert len(ann.get("bbox_yolo", [])) == 4
            classes_seen.add(ann["class_name"])

    for vid in videos:
        vid_file = ROOT_DIR / vid["video_path"]
        assert vid_file.is_file(), f"Missing sample video: {vid_file}"
        assert vid.get("expected_classes"), f"Video missing expected_classes: {vid['id']}"

    assert len(classes_seen) == 16, f"Expected all 16 classes covered in vision images, got {len(classes_seen)}"

    # 2. Retrieval golden set (questions + expected sources)
    retrieval = json.loads(retrieval_path.read_text(encoding="utf-8"))
    assert len(retrieval) >= 10, "Retrieval golden set must contain at least 10 questions."
    for q in retrieval:
        assert q.get("id") and q.get("question")
        assert "expected_sources" in q, f"Retrieval item {q.get('id')} missing expected_sources"
        if not q.get("should_refuse"):
            assert len(q["expected_sources"]) > 0, f"Answerable retrieval item {q['id']} needs >= 1 expected source"
            for src in q["expected_sources"]:
                assert src.get("source_file") and src.get("page_number")

    # 3. Agent golden set (questions + expected routes + expected tools + expected answers)
    agent = json.loads(agent_path.read_text(encoding="utf-8"))
    assert len(agent) >= 10, "Agent golden set must contain at least 10 evaluation questions."
    valid_routes = {"policy", "vision", "database", "hybrid", "multimodal", "general", "blocked"}
    for a in agent:
        assert a.get("id") and a.get("question")
        assert a.get("expected_route") in valid_routes
        assert isinstance(a.get("expected_tools"), list)
        assert isinstance(a.get("expected_answer"), str) and len(a["expected_answer"].strip()) >= 15
        assert isinstance(a.get("expected_key_facts"), list) and len(a["expected_key_facts"]) >= 1

    return {
        "vision_images": len(images),
        "vision_videos": len(videos),
        "vision_classes_covered": len(classes_seen),
        "retrieval_questions": len(retrieval),
        "agent_questions": len(agent),
    }


if __name__ == "__main__":
    summary = validate_all_golden_sets()
    print("Golden test sets validated:", json.dumps(summary, indent=2))
