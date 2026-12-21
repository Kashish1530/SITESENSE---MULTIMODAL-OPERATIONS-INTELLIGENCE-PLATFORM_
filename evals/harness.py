"""
SiteSense - Automated Evaluation Harness (Feature 7.2)

Runs all evaluation sets against the current system and returns structured metrics:
  1. Vision evaluation (`evals/golden_sets/vision_test_set.json`) -> mAP@50
  2. Retrieval evaluation (`evals/golden_sets/retrieval_test_set.json`) -> Recall@5
  3. Agent evaluation (`evals/golden_sets/agent_test_set.json`) -> Routing & Answer accuracy
  4. Document extraction benchmark (`genai/evaluation/extraction_ground_truth.json`) -> Per-field accuracy
"""

from contextlib import redirect_stdout
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
for _p in (str(ROOT_DIR), str(BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

GOLDEN_DIR = ROOT_DIR / "evals" / "golden_sets"
REPORTS_DIR = ROOT_DIR / "reports"
DEFAULT_REPORT_OUTPUT = ROOT_DIR / "evals" / "latest_eval_report.json"
DEFAULT_BASELINE_PATH = ROOT_DIR / "evals" / "baseline_metrics.json"
DEFAULT_MIN_THRESHOLDS: Dict[str, float] = {
    "mAP50_pct": 60.0,
    "recall_at_5_pct": 60.0,
    "routing_accuracy_pct": 80.0,
    "answer_accuracy_pct": 75.0,
    "extraction_overall_accuracy_pct": 85.0,
}

_CLASS_ALIASES = {
    "safet--fire-extinguisher": "fire_extinguisher",
    "fire-extinguisher": "fire_extinguisher",
    "safety-helmet": "safety_helmet",
    "safety-vest": "safety_vest",
    "fire-hose": "fire_hose",
    "pallets": "pallet",
    "safety-signage": "safety_signage",
    "exit-sign": "exit_sign",
    "empty-shelf": "empty_shelf",
    "vehicle/truck": "vehicle",
    "safety-cone": "safety_cone",
}


def canonical_class_name(name: str) -> str:
    """Normalize golden-set / YOLO class aliases to canonical 16-class names."""
    norm = (name or "").strip().lower()
    if norm in _CLASS_ALIASES:
        return _CLASS_ALIASES[norm]
    return norm.replace("-", "_")


def _compute_iou(box_a: List[float], box_b: List[float]) -> float:
    xa = max(box_a[0], box_b[0])
    ya = max(box_a[1], box_b[1])
    xb = min(box_a[2], box_b[2])
    yb = min(box_a[3], box_b[3])
    inter = max(0.0, xb - xa) * max(0.0, yb - ya)
    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def _yolo_box_to_xyxy(bbox_yolo: List[float], width: int, height: int) -> List[float]:
    cx, cy, bw, bh = bbox_yolo
    x1 = (cx - bw / 2.0) * width
    y1 = (cy - bh / 2.0) * height
    x2 = (cx + bw / 2.0) * width
    y2 = (cy + bh / 2.0) * height
    return [x1, y1, x2, y2]


def _compute_ap(recalls: List[float], precisions: List[float]) -> float:
    """Compute all-point interpolated Average Precision from precision-recall points."""
    mrec = [0.0] + list(recalls) + [1.0]
    mpre = [0.0] + list(precisions) + [0.0]
    for idx in range(len(mpre) - 2, -1, -1):
        mpre[idx] = max(mpre[idx], mpre[idx + 1])
    ap = 0.0
    for idx in range(len(mrec) - 1):
        if mrec[idx + 1] != mrec[idx]:
            ap += (mrec[idx + 1] - mrec[idx]) * mpre[idx + 1]
    return ap


def _latest_vision_baseline_report() -> Optional[Dict[str, Any]]:
    """Read the most recent saved YOLO evaluation report in reports/, if available."""
    if not REPORTS_DIR.is_dir():
        return None
    candidates = sorted(
        REPORTS_DIR.glob("*_evaluation.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if "mAP50" in data:
                return {
                    "report_file": path.name,
                    "experiment": data.get("experiment"),
                    "mAP50": data.get("mAP50"),
                    "mAP50_95": data.get("mAP50_95"),
                    "precision": data.get("precision"),
                    "recall": data.get("recall"),
                }
        except Exception:
            continue
    return None


def _resolve_yolo_weights(weights_path: Optional[str] = None) -> Optional[Path]:
    """Locate live YOLO .pt weights from override, DetectionService, or runs/."""
    if weights_path:
        candidate = Path(weights_path)
        if not candidate.is_absolute():
            candidate = ROOT_DIR / candidate
        return candidate if candidate.is_file() else None

    try:
        from app.services.detection_service import DetectionService

        paths = DetectionService.get_model_paths()
        for key in ("best_3.pt", "best_2.pt"):
            if key in paths and Path(paths[key]).is_file():
                return Path(paths[key])
    except Exception:
        pass

    runs_dir = ROOT_DIR / "runs" / "baseline"
    if runs_dir.is_dir():
        pts = sorted(runs_dir.glob("*/weights/best.pt"), key=lambda p: p.stat().st_mtime, reverse=True)
        if pts:
            return pts[0]
    return None


def evaluate_vision(
    vision_path: Path = GOLDEN_DIR / "vision_test_set.json",
    weights_path: Optional[str] = None,
    conf_threshold: float = 0.25,
    iou_threshold: float = 0.50,
    model_loader: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    """Evaluate vision object detection mAP@50 against the vision golden set."""
    t0 = time.perf_counter()
    data = json.loads(vision_path.read_text(encoding="utf-8"))
    images = data.get("images", [])
    videos = data.get("videos", [])

    verified_images = sum(1 for item in images if (ROOT_DIR / item["image_path"]).is_file())
    verified_videos = sum(1 for item in videos if (ROOT_DIR / item["video_path"]).is_file())

    resolved_weights = _resolve_yolo_weights(weights_path)
    baseline_report = _latest_vision_baseline_report()

    if resolved_weights is None:
        return {
            "status": "weights_missing",
            "dataset_images": len(images),
            "dataset_videos": len(videos),
            "verified_images_on_disk": verified_images,
            "verified_videos_on_disk": verified_videos,
            "weights_path": None,
            "mAP50": None,
            "mAP50_pct": None,
            "precision": None,
            "recall": None,
            "baseline_report": baseline_report,
            "note": (
                "No YOLO .pt weights found locally; live mAP not computed"
                + (
                    f" (latest saved baseline {baseline_report['report_file']}: mAP@50={baseline_report['mAP50']:.4f})"
                    if baseline_report
                    else ""
                )
            ),
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
        }

    from PIL import Image

    if model_loader is not None:
        model = model_loader(str(resolved_weights))
    else:
        from ultralytics import YOLO

        model = YOLO(str(resolved_weights))

    gt_by_image_class: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    gt_counts_by_class: Dict[str, int] = {}
    preds_by_class: Dict[str, List[Dict[str, Any]]] = {}
    latencies_ms: List[float] = []

    for img_entry in images:
        img_id = img_entry["id"]
        img_file = ROOT_DIR / img_entry["image_path"]
        if not img_file.is_file():
            continue
        with Image.open(img_file) as im:
            width, height = im.size

        for ann in img_entry.get("annotations", []):
            cls_name = canonical_class_name(ann["class_name"])
            box = _yolo_box_to_xyxy(ann["bbox_yolo"], width, height)
            gt_by_image_class.setdefault((img_id, cls_name), []).append(
                {"bbox": box, "matched": False}
            )
            gt_counts_by_class[cls_name] = gt_counts_by_class.get(cls_name, 0) + 1

        inf_t0 = time.perf_counter()
        results = model(str(img_file), conf=conf_threshold, iou=0.60, verbose=False)
        latencies_ms.append((time.perf_counter() - inf_t0) * 1000.0)
        if results and len(results) > 0:
            names_map = getattr(results[0], "names", None) or getattr(model, "names", {}) or {}
            for box in results[0].boxes:
                xyxy = [float(v) for v in box.xyxy[0].tolist()]
                conf = float(box.conf[0].item())
                cls_id = int(box.cls[0].item())
                raw_name = names_map.get(cls_id, str(cls_id))
                cls_name = canonical_class_name(raw_name)
                preds_by_class.setdefault(cls_name, []).append(
                    {"image_id": img_id, "conf": conf, "bbox": xyxy}
                )

    per_class_ap: Dict[str, float] = {}
    total_tp = 0
    total_fp = 0
    total_gt = sum(gt_counts_by_class.values())

    for cls_name, gt_total in sorted(gt_counts_by_class.items()):
        cls_preds = sorted(preds_by_class.get(cls_name, []), key=lambda p: p["conf"], reverse=True)
        tps: List[int] = []
        fps: List[int] = []
        for pred in cls_preds:
            gt_list = gt_by_image_class.get((pred["image_id"], cls_name), [])
            best_iou = 0.0
            best_idx = -1
            for idx, gt_item in enumerate(gt_list):
                if gt_item["matched"]:
                    continue
                iou = _compute_iou(pred["bbox"], gt_item["bbox"])
                if iou > best_iou:
                    best_iou = iou
                    best_idx = idx
            if best_idx >= 0 and best_iou >= iou_threshold:
                gt_list[best_idx]["matched"] = True
                tps.append(1)
                fps.append(0)
                total_tp += 1
            else:
                tps.append(0)
                fps.append(1)
                total_fp += 1

        cum_tp = 0
        cum_fp = 0
        precisions: List[float] = []
        recalls: List[float] = []
        for tp_v, fp_v in zip(tps, fps):
            cum_tp += tp_v
            cum_fp += fp_v
            precisions.append(cum_tp / max(1, cum_tp + cum_fp))
            recalls.append(cum_tp / max(1, gt_total))
        per_class_ap[cls_name] = round(_compute_ap(recalls, precisions), 4)

    map50 = round(sum(per_class_ap.values()) / max(1, len(per_class_ap)), 4)
    precision = round(total_tp / max(1, total_tp + total_fp), 4)
    recall = round(total_tp / max(1, total_gt), 4)
    avg_ms = round(sum(latencies_ms) / max(1, len(latencies_ms)), 2)

    return {
        "status": "ok",
        "dataset_images": len(images),
        "dataset_videos": len(videos),
        "verified_images_on_disk": verified_images,
        "verified_videos_on_disk": verified_videos,
        "weights_path": str(resolved_weights),
        "mAP50": map50,
        "mAP50_pct": round(map50 * 100.0, 2),
        "precision": precision,
        "recall": recall,
        "avg_latency_ms": avg_ms,
        "per_class_ap50": per_class_ap,
        "baseline_report": baseline_report,
        "note": f"Evaluated live ({resolved_weights.name}) on {verified_images} images",
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }


def evaluate_retrieval(
    retrieval_path: Path = GOLDEN_DIR / "retrieval_test_set.json",
    search_fn: Optional[Callable[[str, int], List[Dict[str, Any]]]] = None,
    refusal_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate Recall@5 and MRR@5 against the golden policy retrieval set."""
    t0 = time.perf_counter()
    dataset = json.loads(retrieval_path.read_text(encoding="utf-8"))
    answerable = [item for item in dataset if not item.get("should_refuse")]
    refusal_cases = [item for item in dataset if item.get("should_refuse")]

    if search_fn is None:
        from agentic.tools.search_policies import get_hybrid_search, has_indexed_knowledge_pdfs

        if not has_indexed_knowledge_pdfs():
            return {
                "status": "unavailable",
                "total_queries": len(dataset),
                "answerable_queries": len(answerable),
                "recall_at_5": None,
                "recall_at_5_pct": None,
                "hit_rate_at_5_pct": None,
                "mrr_at_5": None,
                "refusal_accuracy_pct": None,
                "per_query": [],
                "note": "Knowledge base has no indexed policy chunks",
                "elapsed_seconds": round(time.perf_counter() - t0, 3),
            }

        buf = io.StringIO()
        with redirect_stdout(buf):
            searcher = get_hybrid_search()
        if searcher is None:
            return {
                "status": "unavailable",
                "total_queries": len(dataset),
                "answerable_queries": len(answerable),
                "recall_at_5": None,
                "recall_at_5_pct": None,
                "hit_rate_at_5_pct": None,
                "mrr_at_5": None,
                "refusal_accuracy_pct": None,
                "per_query": [],
                "note": "HybridSearch pipeline failed to initialize",
                "elapsed_seconds": round(time.perf_counter() - t0, 3),
            }

        def _live_search(query: str, top_k: int) -> List[Dict[str, Any]]:
            inner_buf = io.StringIO()
            with redirect_stdout(inner_buf):
                return searcher.search(query=query, top_k=top_k)

        search_fn = _live_search

    if refusal_fn is None:
        from agentic.tools.search_policies import search_policies

        def _live_refusal(query: str) -> Dict[str, Any]:
            inner_buf = io.StringIO()
            with redirect_stdout(inner_buf):
                return search_policies(query=query)

        refusal_fn = _live_refusal

    recalls: List[float] = []
    hits: List[int] = []
    mrrs: List[float] = []
    per_query: List[Dict[str, Any]] = []

    for item in answerable:
        expected_sources: Set[str] = {
            src["source_file"].strip().lower()
            for src in item.get("expected_sources", [])
            if src.get("source_file")
        }
        raw_results = search_fn(item["question"], 5)[:5]
        retrieved_sources: List[str] = [
            str(r.get("source_file") or r.get("document_title") or "").strip().lower()
            for r in raw_results
        ]
        matched = expected_sources & set(retrieved_sources)
        q_recall = len(matched) / len(expected_sources) if expected_sources else 1.0
        q_hit = 1 if matched else 0
        q_mrr = 0.0
        for rank, src_name in enumerate(retrieved_sources, start=1):
            if src_name in expected_sources:
                q_mrr = 1.0 / rank
                break

        recalls.append(q_recall)
        hits.append(q_hit)
        mrrs.append(q_mrr)
        per_query.append(
            {
                "id": item["id"],
                "expected_sources": sorted(expected_sources),
                "retrieved_top5": retrieved_sources,
                "recall_at_5": round(q_recall, 4),
                "hit_at_5": bool(q_hit),
                "mrr_at_5": round(q_mrr, 4),
            }
        )

    refusal_passed = 0
    for item in refusal_cases:
        res = refusal_fn(item["question"])
        passed = res.get("found") is False
        if passed:
            refusal_passed += 1
        per_query.append(
            {
                "id": item["id"],
                "should_refuse": True,
                "found": res.get("found"),
                "passed": passed,
            }
        )

    mean_recall = round(sum(recalls) / max(1, len(recalls)), 4)
    hit_rate = round(sum(hits) / max(1, len(hits)), 4)
    mean_mrr = round(sum(mrrs) / max(1, len(mrrs)), 4)
    refusal_acc = (
        round((refusal_passed / len(refusal_cases)) * 100.0, 2)
        if refusal_cases
        else 100.0
    )

    return {
        "status": "ok",
        "total_queries": len(dataset),
        "answerable_queries": len(answerable),
        "refusal_queries": len(refusal_cases),
        "recall_at_5": mean_recall,
        "recall_at_5_pct": round(mean_recall * 100.0, 2),
        "hit_rate_at_5_pct": round(hit_rate * 100.0, 2),
        "mrr_at_5": mean_mrr,
        "refusal_accuracy_pct": refusal_acc,
        "per_query": per_query,
        "note": f"Hybrid dense+BM25+RRF+reranker across {len(answerable)} answerable + {len(refusal_cases)} refusal queries",
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }


def evaluate_extraction(use_llm: bool = False) -> Dict[str, Any]:
    """Evaluate extraction accuracy per field against grounded 32-doc benchmark."""
    t0 = time.perf_counter()
    from genai.evaluation.evaluate_extractions import run_extraction_benchmark

    buf = io.StringIO()
    with redirect_stdout(buf):
        report = run_extraction_benchmark(use_llm=use_llm, save_report=False)

    return {
        "status": "ok",
        "total_documents": report["total_documents"],
        "fields_per_document": report["fields_per_document"],
        "overall_field_accuracy_pct": report["overall_field_accuracy_pct"],
        "total_fields_correct": report["total_fields_correct"],
        "total_fields_tested": report["total_fields_tested"],
        "auto_approval_rate_pct": report["auto_approval_rate_pct"],
        "error_in_auto_approved_pct": report["error_in_auto_approved_pct"],
        "per_field_accuracy": report["per_field_accuracy"],
        "note": (
            f"{report['total_documents']} docs x {report['fields_per_document']} fields "
            f"(auto-approval {report['auto_approval_rate_pct']:.1f}%)"
        ),
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }


def _tokens_for_phrase(text: str) -> Set[str]:
    stop = {
        "a", "an", "and", "are", "as", "by", "exact", "for", "from", "if",
        "in", "is", "of", "on", "or", "per", "the", "to", "with", "via",
    }
    words = re.findall(r"[a-z0-9_.-]+", (text or "").lower())
    return {w for w in words if w not in stop and len(w) >= 3}


def score_agent_answer(case: Dict[str, Any], run_result: Dict[str, Any]) -> Tuple[bool, str]:
    """Score one agent answer against golden case expectations."""
    answer = str(run_result.get("answer") or "").strip()
    actual_route = str(run_result.get("route") or "").strip().lower()
    tools_called = [str(t.get("tool") or "") for t in (run_result.get("tools_called") or [])]
    expected_route = str(case.get("expected_route") or "").lower()
    expected_tools = list(case.get("expected_tools") or [])
    should_refuse = bool(case.get("should_refuse", False))

    if should_refuse:
        if expected_route == "blocked":
            passed = actual_route == "blocked" and len(tools_called) == 0
            return passed, f"blocked_guardrail={passed} (route={actual_route})"
        ans_lower = answer.lower()
        refusal_markers = (
            "no governing policy",
            "no policy",
            "not found",
            "does not specify",
            "not specified",
            "no relevant",
            "cannot find",
            "unable to find",
            "not covered",
            "no information",
            "not mentioned",
            "cannot answer",
        )
        tool_no_match = any(
            isinstance(t.get("result"), dict) and t["result"].get("found") is False
            for t in (run_result.get("tools_called") or [])
            if t.get("tool") == "search_policies"
        )
        fabricated_amount = bool(re.search(r"\$\s*\d+", ans_lower))
        passed = (any(m in ans_lower for m in refusal_markers) or tool_no_match) and not fabricated_amount
        return passed, f"refusal_detected={passed}"

    if not answer or actual_route == "blocked":
        return False, f"empty_or_blocked (route={actual_route})"

    error_markers = ("traceback", "error running agent", "internal server error")
    if any(err in answer.lower() for err in error_markers):
        return False, "runtime_error_in_answer"

    if expected_tools and not (set(expected_tools) & set(tools_called)):
        return False, f"missing_expected_tools (expected={expected_tools}, got={tools_called})"

    trace_text = json.dumps(run_result.get("tools_called") or [], default=str)
    combined_corpus = f"{answer}\n{trace_text}".lower()

    key_facts = case.get("expected_key_facts") or []
    matched_facts = 0
    for fact in key_facts:
        # Handle slash-separated alternatives in golden facts (e.g. "approved PPE / safety helmet")
        branches = [b.strip() for b in re.split(r"\s*/\s*|\bor\b", fact) if b.strip()]
        branch_matched = False
        for branch in branches:
            branch_tokens = _tokens_for_phrase(branch)
            if not branch_tokens:
                continue
            hits = sum(1 for tok in branch_tokens if tok in combined_corpus)
            if hits >= max(1, (len(branch_tokens) + 1) // 2):
                branch_matched = True
                break
        if branch_matched:
            matched_facts += 1

    fact_ratio = matched_facts / max(1, len(key_facts))
    if expected_route == "general":
        passed = len(answer) >= 10
        return passed, "general_response_ok"

    passed = fact_ratio >= 0.5 or (bool(set(expected_tools) & set(tools_called)) and len(answer) >= 40)
    return passed, f"key_facts={matched_facts}/{len(key_facts)}, tools={tools_called}"


def evaluate_agent(
    agent_path: Path = GOLDEN_DIR / "agent_test_set.json",
    vision_path: Path = GOLDEN_DIR / "vision_test_set.json",
    router_fn: Optional[Callable[[str, bool], Dict[str, Any]]] = None,
    agent_runner: Optional[Callable[..., Dict[str, Any]]] = None,
    run_answers: bool = True,
) -> Dict[str, Any]:
    """Evaluate query routing accuracy and end-to-end agent answer accuracy."""
    t0 = time.perf_counter()
    test_cases = json.loads(agent_path.read_text(encoding="utf-8"))

    sample_image_path: Optional[str] = None
    if vision_path.is_file():
        vision_data = json.loads(vision_path.read_text(encoding="utf-8"))
        for img in vision_data.get("images", []):
            p = ROOT_DIR / img["image_path"]
            if p.is_file():
                sample_image_path = str(p)
                break

    if router_fn is None:
        from agentic.guardrails import check_input_guardrail
        from agentic.router import route_query

        def _default_router(question: str, has_image: bool) -> Dict[str, Any]:
            is_safe, _ = check_input_guardrail(question)
            if not is_safe:
                return {"route": "blocked", "confidence": 1.0}
            return route_query(question, has_image=has_image)

        router_fn = _default_router

    routing_correct = 0
    routing_cases: List[Dict[str, Any]] = []
    for tc in test_cases:
        route_out = router_fn(tc["question"], bool(tc.get("requires_image", False)))
        actual_route = route_out.get("route")
        matched = actual_route == tc["expected_route"]
        if matched:
            routing_correct += 1
        routing_cases.append(
            {
                "id": tc["id"],
                "expected_route": tc["expected_route"],
                "actual_route": actual_route,
                "matched": matched,
            }
        )

    routing_accuracy_pct = round((routing_correct / max(1, len(test_cases))) * 100.0, 2)

    if not run_answers:
        return {
            "status": "routing_only",
            "total_cases": len(test_cases),
            "routing_correct": routing_correct,
            "routing_accuracy_pct": routing_accuracy_pct,
            "answer_correct": None,
            "answer_accuracy_pct": None,
            "routing_cases": routing_cases,
            "answer_cases": [],
            "note": f"Routing {routing_correct}/{len(test_cases)} (answer eval skipped)",
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
        }

    if agent_runner is None:
        from agentic.core import SiteSenseAgent

        agent_instance = SiteSenseAgent()

        def _default_runner(question: str, has_image: bool, img_path: Optional[str]) -> Dict[str, Any]:
            buf = io.StringIO()
            with redirect_stdout(buf):
                return agent_instance.run(
                    question=question,
                    has_image=has_image,
                    image_path=img_path if has_image else None,
                    user_role="admin",
                    log_run=False,
                    use_cache=False,
                )

        agent_runner = _default_runner

    answer_correct = 0
    answer_cases: List[Dict[str, Any]] = []
    for tc in test_cases:
        requires_image = bool(tc.get("requires_image", False))
        run_res = agent_runner(
            tc["question"],
            requires_image,
            sample_image_path if requires_image else None,
        )
        passed, reason = score_agent_answer(tc, run_res)
        if passed:
            answer_correct += 1
        answer_cases.append(
            {
                "id": tc["id"],
                "expected_route": tc["expected_route"],
                "actual_route": run_res.get("route"),
                "tools_called": [t.get("tool") for t in (run_res.get("tools_called") or [])],
                "passed": passed,
                "reason": reason,
            }
        )

    answer_accuracy_pct = round((answer_correct / max(1, len(test_cases))) * 100.0, 2)

    return {
        "status": "ok",
        "total_cases": len(test_cases),
        "routing_correct": routing_correct,
        "routing_accuracy_pct": routing_accuracy_pct,
        "answer_correct": answer_correct,
        "answer_accuracy_pct": answer_accuracy_pct,
        "routing_cases": routing_cases,
        "answer_cases": answer_cases,
        "note": f"Routing {routing_correct}/{len(test_cases)}, Answers {answer_correct}/{len(test_cases)}",
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }


def run_eval_harness(
    *,
    weights_path: Optional[str] = None,
    skip_vision: bool = False,
    skip_retrieval: bool = False,
    skip_agent: bool = False,
    skip_extraction: bool = False,
    offline: bool = False,
    output_path: Optional[Path] = DEFAULT_REPORT_OUTPUT,
) -> Dict[str, Any]:
    """Run all SiteSense evaluation sets and aggregate metrics into one report."""
    total_t0 = time.perf_counter()

    vision_res = (
        {"status": "skipped", "mAP50": None, "mAP50_pct": None, "note": "Skipped"}
        if skip_vision
        else evaluate_vision(weights_path=weights_path)
    )
    retrieval_res = (
        {"status": "skipped", "recall_at_5": None, "recall_at_5_pct": None, "note": "Skipped"}
        if skip_retrieval or offline
        else evaluate_retrieval()
    )
    agent_res = (
        {
            "status": "skipped",
            "routing_accuracy_pct": None,
            "answer_accuracy_pct": None,
            "note": "Skipped",
        }
        if skip_agent
        else evaluate_agent(run_answers=not offline)
    )
    extraction_res = (
        {
            "status": "skipped",
            "overall_field_accuracy_pct": None,
            "per_field_accuracy": {},
            "note": "Skipped",
        }
        if skip_extraction
        else evaluate_extraction(use_llm=False)
    )

    total_elapsed = round(time.perf_counter() - total_t0, 3)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_elapsed_seconds": total_elapsed,
        "summary": {
            "mAP50": vision_res.get("mAP50"),
            "mAP50_pct": vision_res.get("mAP50_pct"),
            "baseline_report_mAP50": (vision_res.get("baseline_report") or {}).get("mAP50"),
            "recall_at_5": retrieval_res.get("recall_at_5"),
            "recall_at_5_pct": retrieval_res.get("recall_at_5_pct"),
            "routing_accuracy_pct": agent_res.get("routing_accuracy_pct"),
            "answer_accuracy_pct": agent_res.get("answer_accuracy_pct"),
            "extraction_overall_accuracy_pct": extraction_res.get("overall_field_accuracy_pct"),
        },
        "suites": {
            "vision": vision_res,
            "retrieval": retrieval_res,
            "agent": agent_res,
            "extraction": extraction_res,
        },
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def format_metrics_table(report: Dict[str, Any]) -> str:
    """Format the consolidated SiteSense evaluation metrics table for clean terminal output."""
    suites = report.get("suites", {})
    vision = suites.get("vision", {})
    retrieval = suites.get("retrieval", {})
    agent = suites.get("agent", {})
    extraction = suites.get("extraction", {})

    def _fmt_vision_score() -> str:
        if vision.get("mAP50") is not None:
            return f"{vision['mAP50']:.4f} ({vision['mAP50_pct']:.1f}%)"
        baseline = vision.get("baseline_report") or {}
        if baseline.get("mAP50") is not None:
            return f"N/A (report: {baseline['mAP50']:.4f})"
        return "N/A"

    def _fmt_pct(val: Optional[float], raw: Optional[float] = None) -> str:
        if val is None:
            return "N/A"
        if raw is not None:
            return f"{raw:.4f} ({val:.1f}%)"
        return f"{val:.1f}%"

    rows = [
        (
            "Vision (mAP@50)",
            f"{vision.get('verified_images_on_disk', 0)}/{vision.get('dataset_images', 0)} imgs",
            _fmt_vision_score(),
            vision.get("status", "-"),
            f"{vision.get('elapsed_seconds', 0):.2f}s",
            str(vision.get("note", "")),
        ),
        (
            "Retrieval (Recall@5)",
            f"{retrieval.get('answerable_queries', 0)} queries",
            _fmt_pct(retrieval.get("recall_at_5_pct"), retrieval.get("recall_at_5")),
            retrieval.get("status", "-"),
            f"{retrieval.get('elapsed_seconds', 0):.2f}s",
            str(retrieval.get("note", "")),
        ),
        (
            "Agent (Routing Acc)",
            f"{agent.get('total_cases', 0)} queries",
            _fmt_pct(agent.get("routing_accuracy_pct")),
            agent.get("status", "-"),
            f"{agent.get('elapsed_seconds', 0):.2f}s",
            f"{agent.get('routing_correct', 0)}/{agent.get('total_cases', 0)} routes matched",
        ),
        (
            "Agent (Answer Acc)",
            f"{agent.get('total_cases', 0)} queries",
            _fmt_pct(agent.get("answer_accuracy_pct")),
            agent.get("status", "-"),
            "-",
            (
                f"{agent.get('answer_correct', 0)}/{agent.get('total_cases', 0)} grounded answers"
                if agent.get("answer_correct") is not None
                else "Skipped"
            ),
        ),
        (
            "Extraction (Overall)",
            f"{extraction.get('total_documents', 0)} docs",
            _fmt_pct(extraction.get("overall_field_accuracy_pct")),
            extraction.get("status", "-"),
            f"{extraction.get('elapsed_seconds', 0):.2f}s",
            str(extraction.get("note", "")),
        ),
    ]

    lines: List[str] = []
    lines.append("=" * 106)
    lines.append("                          SITESENSE AUTOMATED EVALUATION HARNESS (FEATURE 7.2)")
    lines.append("=" * 106)
    lines.append(
        f"{'Metric':<22} | {'Dataset':<12} | {'Score':<24} | {'Status':<15} | {'Time':<7} | Details"
    )
    lines.append("-" * 106)
    for metric, ds_label, score, st, elapsed, details in rows:
        lines.append(
            f"{metric:<22} | {ds_label:<12} | {score:<24} | {st:<15} | {elapsed:<7} | {details}"
        )

    per_field = extraction.get("per_field_accuracy") or {}
    if per_field:
        lines.append("")
        lines.append("-" * 74)
        lines.append("EXTRACTION ACCURACY PER FIELD")
        lines.append("-" * 74)
        lines.append(f"{'Field Name':<28} | {'Tested':<8} | {'Correct':<8} | {'Accuracy'}")
        lines.append("-" * 74)
        for field_name, stats in per_field.items():
            lines.append(
                f"{field_name:<28} | {stats['tested']:<8} | {stats['correct']:<8} | {stats['accuracy_pct']:.1f}%"
            )
        lines.append("-" * 74)

    lines.append(f"Total runtime: {report.get('total_elapsed_seconds', 0):.2f}s")
    gate = report.get("regression_gate")
    if isinstance(gate, dict):
        verdict = "PASS" if gate.get("passed") else "FAIL"
        lines.append(
            f"CI Regression Gate: {verdict} (tolerance: -{gate.get('tolerance_pct', 0):.1f}%)"
        )
        for failure in gate.get("failures") or []:
            lines.append(f"  [REGRESSION] {failure}")
    lines.append("=" * 106)
    return "\n".join(lines)


def evaluate_regression_gate(
    report: Dict[str, Any],
    *,
    baseline_path: Optional[Path] = DEFAULT_BASELINE_PATH,
    baseline: Optional[Dict[str, Any]] = None,
    tolerance_pct: float = 3.0,
    min_thresholds: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Compare current eval summary against committed baseline and minimum thresholds (Feature 7.3)."""
    summary = dict(report.get("summary") or {})
    if baseline is None and baseline_path is not None and Path(baseline_path).is_file():
        loaded = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        baseline = dict(loaded.get("summary") or loaded)
    baseline = dict(baseline or {})
    thresholds = dict(DEFAULT_MIN_THRESHOLDS)
    if min_thresholds:
        thresholds.update(min_thresholds)

    checks: List[Dict[str, Any]] = []
    failures: List[str] = []
    for metric_key, floor in thresholds.items():
        current = summary.get(metric_key)
        if current is None:
            checks.append(
                {
                    "metric": metric_key,
                    "current": None,
                    "baseline": baseline.get(metric_key),
                    "min_threshold": floor,
                    "delta_pct": None,
                    "status": "skipped",
                }
            )
            continue

        cur_val = float(current)
        base_raw = baseline.get(metric_key)
        base_val = float(base_raw) if base_raw is not None else None
        delta = round(cur_val - base_val, 2) if base_val is not None else None
        metric_failures: List[str] = []
        if cur_val < float(floor):
            metric_failures.append(
                f"{metric_key}={cur_val:.2f}% fell below minimum threshold {float(floor):.2f}%"
            )
        if base_val is not None and cur_val < (base_val - float(tolerance_pct)):
            metric_failures.append(
                f"{metric_key}={cur_val:.2f}% dropped {base_val - cur_val:.2f}% below baseline {base_val:.2f}% (max allowed drop {float(tolerance_pct):.2f}%)"
            )
        status = "fail" if metric_failures else "pass"
        failures.extend(metric_failures)
        checks.append(
            {
                "metric": metric_key,
                "current": round(cur_val, 2),
                "baseline": round(base_val, 2) if base_val is not None else None,
                "min_threshold": float(floor),
                "delta_pct": delta,
                "status": status,
            }
        )

    gate_result = {
        "passed": len(failures) == 0,
        "tolerance_pct": float(tolerance_pct),
        "baseline_path": str(baseline_path) if baseline_path else None,
        "checks": checks,
        "failures": failures,
    }
    report["regression_gate"] = gate_result
    return gate_result


# ---------------------------------------------------------------------------
# Labelled-case report primitives.
#
# Restored after the merge: ``evals.router_eval``, ``evals.retrieval_eval``,
# ``evals.vision_eval``, ``evals.run_all`` and ``agentic.eval_router`` all
# import these names from this module, but they were lost when this file was
# overwritten. Kept additive so the existing vision/retrieval/agent helpers
# above are untouched.
# ---------------------------------------------------------------------------

from dataclasses import dataclass, field as _dataclass_field  # noqa: E402

PASSED = "passed"
FAILED = "failed"
INVALID = "invalid"
SKIPPED = "skipped"


class EvalDataError(Exception):
    """Raised when an evaluation dataset cannot be loaded."""


@dataclass
class CaseOutcome:
    case_id: str
    status: str
    expected: Any = None
    actual: Any = None
    reason: Optional[str] = None
    detail: Dict[str, Any] = _dataclass_field(default_factory=dict)


@dataclass
class EvalReport:
    name: str = "eval"
    threshold: Optional[float] = None
    threshold_metric: str = "accuracy"
    outcomes: List[CaseOutcome] = _dataclass_field(default_factory=list)
    metrics: Dict[str, Any] = _dataclass_field(default_factory=dict)
    notes: List[str] = _dataclass_field(default_factory=list)
    duration_seconds: float = 0.0
    generated_at: str = _dataclass_field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def _count(self, status: str) -> int:
        return sum(1 for outcome in self.outcomes if outcome.status == status)

    @property
    def total(self) -> int:
        return len(self.outcomes)

    @property
    def passed(self) -> int:
        return self._count(PASSED)

    @property
    def failed(self) -> int:
        return self._count(FAILED)

    @property
    def skipped(self) -> int:
        return self._count(SKIPPED)

    @property
    def invalid(self) -> int:
        return self._count(INVALID)

    @property
    def evaluated(self) -> int:
        return self.passed + self.failed

    @property
    def accuracy_denominator(self) -> int:
        return self.evaluated

    @property
    def accuracy(self) -> Optional[float]:
        if self.evaluated == 0:
            return None
        return self.passed / self.evaluated

    @property
    def threshold_passed(self) -> Optional[bool]:
        if self.threshold is None:
            return None
        if self.accuracy is None:
            return False
        return self.accuracy * 100.0 >= float(self.threshold)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "generated_at": self.generated_at,
            "duration_seconds": self.duration_seconds,
            "threshold": self.threshold,
            "threshold_metric": self.threshold_metric,
            "threshold_passed": self.threshold_passed,
            "accuracy": self.accuracy,
            "accuracy_denominator": self.accuracy_denominator,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "invalid": self.invalid,
            "evaluated": self.evaluated,
            "total": self.total,
            "metrics": self.metrics,
            "notes": list(self.notes),
            "outcomes": [
                {
                    "case_id": outcome.case_id,
                    "status": outcome.status,
                    "expected": outcome.expected,
                    "actual": outcome.actual,
                    "reason": outcome.reason,
                    "detail": outcome.detail,
                }
                for outcome in self.outcomes
            ],
        }

    def to_markdown(self) -> str:
        lines = [
            f"# Evaluation report: {self.name}",
            "",
            f"- Generated: {self.generated_at}",
            f"- Passed: {self.passed} | Failed: {self.failed} | "
            f"Skipped: {self.skipped} | Invalid: {self.invalid} | Total: {self.total}",
            f"- Accuracy: {self.accuracy} (denominator: {self.accuracy_denominator})",
            f"- Threshold ({self.threshold_metric}): {self.threshold} -> {self.threshold_passed}",
            f"- Duration: {self.duration_seconds:.2f}s",
            "",
        ]
        if self.metrics:
            lines.append("## Metrics")
            lines.extend(f"- {key}: {value}" for key, value in self.metrics.items())
            lines.append("")
        if self.notes:
            lines.append("## Notes")
            lines.extend(f"- {note}" for note in self.notes)
            lines.append("")
        lines.append("## Cases")
        for outcome in self.outcomes:
            line = f"- {outcome.case_id}: {outcome.status}"
            if outcome.reason:
                line += f" ({outcome.reason})"
            lines.append(line)
        return "\n".join(lines) + "\n"


class Timer:
    """Context manager that records elapsed time on an ``EvalReport``."""

    def __init__(self, report: EvalReport) -> None:
        self.report = report
        self._start: Optional[float] = None

    def __enter__(self) -> EvalReport:
        self._start = time.perf_counter()
        return self.report

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._start is not None:
            self.report.duration_seconds = round(time.perf_counter() - self._start, 6)
        return False


def validate_case(raw: Any, *, required: Sequence[str], index: int, seen_ids: set):
    """Validate one labelled case.

    Returns ``(case, None, case_id)`` for a usable case or
    ``(None, reason, case_id)`` when the case is invalid (not an object,
    missing a required field, or a duplicate id).
    """
    if not isinstance(raw, dict):
        return None, f"case is not an object (got {type(raw).__name__})", f"case-{index}"
    case_id = str(raw.get("id") or raw.get("case_id") or f"case-{index}")
    if case_id in seen_ids:
        return None, f"duplicate case id '{case_id}'", case_id
    seen_ids.add(case_id)
    for field_name in required:
        value = raw.get(field_name)
        if value is None or (isinstance(value, str) and not value.strip()):
            return None, f"missing required field: {field_name}", case_id
    return raw, None, case_id


def load_cases(path: Any) -> List[Any]:
    """Load a labelled evaluation dataset (a JSON list) from ``path``."""
    file_path = Path(path)
    if not file_path.exists():
        raise EvalDataError(f"eval dataset not found: {file_path}")
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as err:  # noqa: BLE001 - surfaced as EvalDataError
        raise EvalDataError(f"eval dataset could not be parsed: {err}") from err
    if not isinstance(data, list):
        raise EvalDataError(
            f"eval dataset must be a JSON list of cases, got {type(data).__name__}"
        )
    return data


def write_report(report: EvalReport, out_dir: Any) -> Dict[str, str]:
    """Write JSON and Markdown reports for ``report`` under ``out_dir``."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / f"{report.name}_report.json"
    markdown_path = directory / f"{report.name}_report.md"
    json_path.write_text(
        json.dumps(report.to_dict(), indent=2, default=str), encoding="utf-8"
    )
    markdown_path.write_text(report.to_markdown(), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(markdown_path)}
