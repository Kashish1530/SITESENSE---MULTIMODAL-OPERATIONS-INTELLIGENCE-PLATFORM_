"""
benchmark_ocr_real_world.py

SiteSense - Feature 2.5 (Real-World Signage Benchmark)
Selects 10 diverse signage crops (2 per class across all 5 classes) from the
YOLOv8 dataset at data/ocr_benchmark/signage_testt.v1i.yolov8/test/, saves them
to data/ocr_benchmark/real_world_crops/, runs the repository's OCREngine
(src/ocr_module/ocr_engine.py), and writes reports to:
  - reports/ocr_benchmark_real_world_report.json
  - reports/ocr_benchmark_real_world_report.md

If ground_truth text is populated in data/ocr_benchmark/real_world_crops/ground_truth.json,
CER, WER, and Exact Match Rate are automatically computed; otherwise it reports
text-detection rate, mean confidence, latency, and extracted text.

Usage:
    .venv\\Scripts\\python.exe scripts\\benchmark_ocr_real_world.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = BASE_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

CLASS_NAMES = [
    "electrical hazard signage",
    "entry signage",
    "exit signage",
    "ppe signage",
    "signage",
]

DEFAULT_DATASET_DIR = (
    BASE_DIR / "data" / "ocr_benchmark" / "signage_testt.v1i.yolov8" / "test"
)
DEFAULT_CROPS_DIR = BASE_DIR / "data" / "ocr_benchmark" / "real_world_crops"
DEFAULT_REPORT_JSON = BASE_DIR / "reports" / "ocr_benchmark_real_world_report.json"
DEFAULT_REPORT_MD = BASE_DIR / "reports" / "ocr_benchmark_real_world_report.md"


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().upper())


def _levenshtein(seq_a: list[Any] | str, seq_b: list[Any] | str) -> int:
    m, n = len(seq_a), len(seq_b)
    if m == 0:
        return n
    if n == 0:
        return m
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        curr = [i] + [0] * n
        a_i = seq_a[i - 1]
        for j in range(1, n + 1):
            cost = 0 if a_i == seq_b[j - 1] else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[n]


def compute_cer(reference: str, hypothesis: str) -> float:
    ref = _normalize_text(reference)
    hyp = _normalize_text(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _levenshtein(ref, hyp) / len(ref)


def compute_wer(reference: str, hypothesis: str) -> float:
    ref_words = _normalize_text(reference).split()
    hyp_words = _normalize_text(hypothesis).split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return _levenshtein(ref_words, hyp_words) / len(ref_words)


def select_and_crop_signs(
    dataset_dir: Path,
    crops_dir: Path,
    per_class: int = 2,
    pad_ratio: float = 0.08,
) -> list[dict[str, Any]]:
    images_dir = dataset_dir / "images"
    labels_dir = dataset_dir / "labels"
    crops_dir.mkdir(parents=True, exist_ok=True)

    candidates_by_class: dict[int, list[tuple[float, Path, tuple[float, float, float, float]]]] = {
        i: [] for i in range(len(CLASS_NAMES))
    }

    for lbl_path in sorted(labels_dir.glob("*.txt")):
        img_path = images_dir / f"{lbl_path.stem}.jpg"
        if not img_path.exists():
            matches = list(images_dir.glob(f"{lbl_path.stem}.*"))
            if not matches:
                continue
            img_path = matches[0]
        raw = lbl_path.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) < 5:
                continue
            cid = int(parts[0])
            xc, yc, bw, bh = map(float, parts[1:5])
            area = bw * bh
            if cid in candidates_by_class:
                candidates_by_class[cid].append((area, img_path, (xc, yc, bw, bh)))

    selected: list[dict[str, Any]] = []
    idx = 1
    used_images: set[Path] = set()

    for cid, class_name in enumerate(CLASS_NAMES):
        cands = sorted(candidates_by_class[cid], key=lambda x: x[0], reverse=True)
        picked = 0
        for area, img_path, (xc, yc, bw, bh) in cands:
            if img_path in used_images:
                continue
            img = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
            if img is None:
                continue
            h, w = img.shape[:2]
            x1 = max(0, int((xc - bw * (0.5 + pad_ratio)) * w))
            y1 = max(0, int((yc - bh * (0.5 + pad_ratio)) * h))
            x2 = min(w, int((xc + bw * (0.5 + pad_ratio)) * w))
            y2 = min(h, int((yc + bh * (0.5 + pad_ratio)) * h))
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:
                continue

            slug = re.sub(r"[^a-z0-9]+", "_", class_name.lower()).strip("_")
            out_name = f"{idx:02d}_{slug}.png"
            out_path = crops_dir / out_name
            cv2.imwrite(str(out_path), crop)

            used_images.add(img_path)
            selected.append(
                {
                    "filename": out_name,
                    "class_id": cid,
                    "category": class_name,
                    "source_image": img_path.name,
                    "crop_size": [int(crop.shape[1]), int(crop.shape[0])],
                    "bbox_area_ratio": round(area, 4),
                    "ground_truth": "",
                }
            )
            idx += 1
            picked += 1
            if picked >= per_class:
                break

    gt_path = crops_dir / "ground_truth.json"
    if not gt_path.exists():
        gt_path.write_text(json.dumps(selected, indent=2), encoding="utf-8")
    else:
        existing = {e["filename"]: e.get("ground_truth", "") for e in json.loads(gt_path.read_text(encoding="utf-8"))}
        for item in selected:
            if existing.get(item["filename"]):
                item["ground_truth"] = existing[item["filename"]]
    return selected


def build_markdown_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# OCR Benchmark Report — Real-World Signage (Feature 2.5)",
        "",
        f"- **Generated (UTC):** `{report['generated_at']}`",
        f"- **OCR Backend:** `{report['backend']}`",
        f"- **Source Dataset:** `data/ocr_benchmark/signage_testt.v1i.yolov8/test`",
        f"- **Crops Directory:** `data/ocr_benchmark/real_world_crops/`",
        f"- **Test Crops:** `{s['num_images']}` (2 largest unique crops per signage class)",
        "",
        "## Summary Metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Text Extracted Rate | **{s['text_extracted_rate_pct']:.2f}%** ({s['with_text_count']}/{s['num_images']}) |",
        f"| Mean OCR Confidence (detected text) | `{s['mean_confidence']:.4f}` |",
        f"| Latency (mean / p50 / p95) | `{s['latency_mean_ms']:.1f} ms` / `{s['latency_p50_ms']:.1f} ms` / `{s['latency_p95_ms']:.1f} ms` |",
    ]
    if s["character_accuracy_pct"] is not None:
        lines.extend(
            [
                f"| Character Accuracy (1 - mean CER) | **{s['character_accuracy_pct']:.2f}%** |",
                f"| Word Accuracy (1 - mean WER) | **{s['word_accuracy_pct']:.2f}%** |",
                f"| Exact Match Rate | **{s['exact_match_rate_pct']:.2f}%** ({s['exact_matches']}/{s['ground_truth_count']}) |",
            ]
        )
    else:
        lines.append(
            "| Character / Word Accuracy | *Pending manual `ground_truth` text in `real_world_crops/ground_truth.json` (YOLOv8 dataset only provides class boxes)* |"
        )

    lines.extend(
        [
            "",
            "## Per-Crop Results",
            "",
            "| Crop | Class | Crop Size | Predicted Text | Conf | Time (ms) |",
            "|---|---|---:|---|---:|---:|",
        ]
    )
    for r in report["results"]:
        pred = r["predicted"] if r["predicted"] else "*(no text detected)*"
        size_str = f"{r['crop_size'][0]}x{r['crop_size'][1]}"
        lines.append(
            f"| `{r['filename']}` | {r['category']} | {size_str} | {pred} | {r['mean_confidence']:.3f} | {r['latency_ms']:.1f} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="SiteSense Real-World Signage OCR Benchmark")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--crops-dir", type=Path, default=DEFAULT_CROPS_DIR)
    parser.add_argument("--per-class", type=int, default=2)
    parser.add_argument("--report-json", type=Path, default=DEFAULT_REPORT_JSON)
    parser.add_argument("--report-md", type=Path, default=DEFAULT_REPORT_MD)
    args = parser.parse_args()

    entries = select_and_crop_signs(args.dataset_dir, args.crops_dir, per_class=args.per_class)
    if not entries:
        print("No signage crops found.", file=sys.stderr)
        return 1

    from ocr_module.ocr_engine import OCREngine

    engine = OCREngine(enable_preprocessing=True)
    backend = getattr(engine, "_backend", "unknown")

    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    detected_confs: list[float] = []
    cers: list[float] = []
    wers: list[float] = []
    exact_matches = 0
    with_text_count = 0

    for entry in entries:
        crop_path = args.crops_dir / entry["filename"]
        t0 = time.perf_counter()
        resp = engine.process_image(crop_path, save_outputs=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        predicted = _normalize_text(resp.full_text or "")
        region_confs = [r.confidence for r in resp.extracted_text] if resp.extracted_text else []
        mean_conf = float(np.mean(region_confs)) if region_confs else 0.0

        if predicted:
            with_text_count += 1
            detected_confs.append(mean_conf)

        gt = entry.get("ground_truth", "")
        cer = wer = None
        exact = None
        if gt.strip():
            cer = round(compute_cer(gt, predicted), 4)
            wer = round(compute_wer(gt, predicted), 4)
            exact = _normalize_text(gt) == predicted
            cers.append(cer)
            wers.append(wer)
            if exact:
                exact_matches += 1

        latencies.append(elapsed_ms)
        results.append(
            {
                "filename": entry["filename"],
                "category": entry["category"],
                "source_image": entry["source_image"],
                "crop_size": entry["crop_size"],
                "bbox_area_ratio": entry["bbox_area_ratio"],
                "ground_truth": gt,
                "predicted": predicted,
                "cer": cer,
                "wer": wer,
                "exact_match": exact,
                "mean_confidence": round(mean_conf, 4),
                "latency_ms": round(elapsed_ms, 2),
                "success": bool(resp.success),
                "error": resp.error,
            }
        )

    lat_arr = np.asarray(latencies, dtype=np.float64)
    has_gt = len(cers) > 0
    mean_cer = float(np.mean(cers)) if has_gt else None
    mean_wer = float(np.mean(wers)) if has_gt else None

    report = {
        "feature": "2.5 - Real-World Signage OCR Benchmark",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "backend": backend,
        "dataset_dir": str(args.dataset_dir),
        "summary": {
            "num_images": len(results),
            "with_text_count": with_text_count,
            "text_extracted_rate_pct": round((with_text_count / len(results)) * 100.0, 2),
            "mean_confidence": round(float(np.mean(detected_confs)), 4) if detected_confs else 0.0,
            "latency_mean_ms": round(float(np.mean(lat_arr)), 2),
            "latency_p50_ms": round(float(np.percentile(lat_arr, 50)), 2),
            "latency_p95_ms": round(float(np.percentile(lat_arr, 95)), 2),
            "ground_truth_count": len(cers),
            "exact_matches": exact_matches if has_gt else None,
            "exact_match_rate_pct": round((exact_matches / len(cers)) * 100.0, 2) if has_gt else None,
            "mean_cer": round(mean_cer, 4) if mean_cer is not None else None,
            "character_accuracy_pct": round(max(0.0, 1.0 - mean_cer) * 100.0, 2) if mean_cer is not None else None,
            "mean_wer": round(mean_wer, 4) if mean_wer is not None else None,
            "word_accuracy_pct": round(max(0.0, 1.0 - mean_wer) * 100.0, 2) if mean_wer is not None else None,
        },
        "results": results,
    }

    args.report_json.parent.mkdir(parents=True, exist_ok=True)
    args.report_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    args.report_md.write_text(build_markdown_report(report), encoding="utf-8")

    s = report["summary"]
    print(f"Backend: {backend}")
    print(f"Crops benchmarked: {s['num_images']}")
    print(f"Text Extracted Rate: {s['text_extracted_rate_pct']:.2f}% ({s['with_text_count']}/{s['num_images']})")
    print(f"Mean Confidence: {s['mean_confidence']:.4f}")
    print(f"Mean Latency: {s['latency_mean_ms']:.1f} ms")
    print(f"Reports saved to: {args.report_json} and {args.report_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
