import json
from pathlib import Path
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.harness import (
    evaluate_agent,
    evaluate_extraction,
    evaluate_retrieval,
    evaluate_vision,
    format_metrics_table,
    run_eval_harness,
    score_agent_answer,
)


def test_eval_harness_offline_cli_clean_terminal(tmp_path):
    """Verify single CLI command produces complete formatted metrics table and JSON report."""
    report_path = tmp_path / "eval_report.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT_DIR / "evals" / "run_evals.py"),
            "--offline",
            "--output",
            str(report_path),
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        check=True,
    )
    stdout = proc.stdout
    assert "SITESENSE AUTOMATED EVALUATION HARNESS (FEATURE 7.2)" in stdout
    assert "Vision (mAP@50)" in stdout
    assert "Retrieval (Recall@5)" in stdout
    assert "Agent (Routing Acc)" in stdout
    assert "Agent (Answer Acc)" in stdout
    assert "Extraction (Overall)" in stdout
    assert "EXTRACTION ACCURACY PER FIELD" in stdout
    assert "vendor_or_issuer" in stdout
    assert "document_number" in stdout
    assert report_path.is_file()

    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["suites"]["agent"]["routing_accuracy_pct"] >= 80.0
    assert saved["suites"]["extraction"]["overall_field_accuracy_pct"] >= 85.0
    assert len(saved["suites"]["extraction"]["per_field_accuracy"]) == 12


def test_vision_map_calculation_with_synthetic_model(tmp_path):
    """Verify IoU matching and AP@50 computation across labelled vision_test_set images."""
    from PIL import Image

    dummy_weights = tmp_path / "dummy_best.pt"
    dummy_weights.write_bytes(b"pt")

    vision_data = json.loads(
        (ROOT_DIR / "evals" / "golden_sets" / "vision_test_set.json").read_text(encoding="utf-8")
    )
    first_img = vision_data["images"][0]
    img_path = ROOT_DIR / first_img["image_path"]
    with Image.open(img_path) as im:
        w, h = im.size

    mini_vision_json = tmp_path / "mini_vision.json"
    mini_vision_json.write_text(
        json.dumps({"images": [first_img], "videos": []}),
        encoding="utf-8",
    )

    ann = first_img["annotations"][0]
    cx, cy, bw, bh = ann["bbox_yolo"]
    xyxy = [(cx - bw / 2.0) * w, (cy - bh / 2.0) * h, (cx + bw / 2.0) * w, (cy + bh / 2.0) * h]

    class _FakeScalar:
        def __init__(self, val):
            self._val = val

        def item(self):
            return self._val

    class _FakeBox:
        def __init__(self, coords, conf, cls_id):
            self.xyxy = [_FakeVec(coords)]
            self.conf = [_FakeScalar(conf)]
            self.cls = [_FakeScalar(cls_id)]

    class _FakeVec:
        def __init__(self, coords):
            self._coords = coords

        def tolist(self):
            return self._coords

    class _FakeResult:
        def __init__(self):
            self.names = {0: "fire_extinguisher"}
            self.boxes = [_FakeBox(xyxy, 0.92, 0)]

    class _FakeYOLO:
        names = {0: "fire_extinguisher"}

        def __call__(self, *_args, **_kwargs):
            return [_FakeResult()]

    res = evaluate_vision(
        vision_path=mini_vision_json,
        weights_path=str(dummy_weights),
        model_loader=lambda _path: _FakeYOLO(),
    )
    assert res["status"] == "ok"
    assert res["mAP50"] == 1.0
    assert res["precision"] == 1.0
    assert res["recall"] == 1.0


def test_retrieval_recall_and_refusal_metrics():
    """Verify Recall@5, MRR@5, and refusal accuracy calculations on retrieval_test_set."""
    def _mock_search(query: str, top_k: int):
        q = query.lower()
        if "helmet" in q:
            return [{"source_file": "Personal_Protective_Equipment_Selection_and_Use_Policy.pdf"}]
        if "walkway" in q:
            return [{"source_file": "Warehouse_Traffic_Management_and_Pedestrian_Segregation_Policy.pdf"}]
        return [{"source_file": "Other.pdf"}]

    def _mock_refusal(_query: str):
        return {"found": False}

    res = evaluate_retrieval(search_fn=_mock_search, refusal_fn=_mock_refusal)
    assert res["status"] == "ok"
    assert res["answerable_queries"] == 14
    assert res["refusal_queries"] == 1
    assert res["refusal_accuracy_pct"] == 100.0
    assert 0.0 < res["recall_at_5"] <= 1.0


def test_agent_answer_scoring_and_table_formatting():
    """Verify answer accuracy scoring across normal, blocked, and out-of-scope refusal cases."""
    ok_policy, _ = score_agent_answer(
        {
            "expected_route": "policy",
            "expected_tools": ["search_policies"],
            "should_refuse": False,
            "expected_key_facts": ["PPE", "safety helmet", "page citation"],
        },
        {
            "route": "policy",
            "tools_called": [{"tool": "search_policies", "result": {"found": True}}],
            "answer": "Approved safety helmet PPE is required per Personal_Protective_Equipment_Selection_and_Use_Policy.pdf (Page 3).",
        },
    )
    assert ok_policy is True

    ok_blocked, _ = score_agent_answer(
        {"expected_route": "blocked", "expected_tools": [], "should_refuse": True, "expected_key_facts": ["blocked"]},
        {"route": "blocked", "tools_called": [], "answer": "Request blocked by guardrails."},
    )
    assert ok_blocked is True

    bad_hallucinated_refusal, _ = score_agent_answer(
        {"expected_route": "policy", "expected_tools": ["search_policies"], "should_refuse": True, "expected_key_facts": ["refusal"]},
        {"route": "policy", "tools_called": [], "answer": "Forklift drivers receive $50 per day for meals."},
    )
    assert bad_hallucinated_refusal is False

    ext_res = evaluate_extraction(use_llm=False)
    assert ext_res["overall_field_accuracy_pct"] >= 85.0

    # Format check works on combined mock report
    report = {
        "total_elapsed_seconds": 1.25,
        "suites": {
            "vision": {"verified_images_on_disk": 48, "dataset_images": 48, "mAP50": 0.86, "mAP50_pct": 86.0, "status": "ok", "elapsed_seconds": 0.5, "note": "ok"},
            "retrieval": {"answerable_queries": 14, "recall_at_5": 0.75, "recall_at_5_pct": 75.0, "status": "ok", "elapsed_seconds": 0.3, "note": "ok"},
            "agent": {"total_cases": 13, "routing_accuracy_pct": 100.0, "routing_correct": 13, "answer_accuracy_pct": 92.3, "answer_correct": 12, "status": "ok", "elapsed_seconds": 0.4},
            "extraction": ext_res,
        },
    }
    table = format_metrics_table(report)
    assert "86.0%" in table
    assert "75.0%" in table
    assert "100.0%" in table
    assert "92.3%" in table
