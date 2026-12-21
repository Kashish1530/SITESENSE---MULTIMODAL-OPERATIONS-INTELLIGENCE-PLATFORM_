"""
benchmark_onnx.py

SiteSense - Feature 2.10: ONNX Export & PyTorch vs ONNX Runtime Benchmark
Exports a trained YOLO .pt model to .onnx, benchmarks PyTorch vs ONNX Runtime
on the same hardware (recording p50, p95, mean latency and FPS), measures
accuracy parity (test-split mAP50 / mAP50-95 / precision / recall plus
per-image detection agreement & mean IoU), and projects daily capacity for
40 sites/day.

Outputs:
  - Exported ONNX model next to the weights (or at --onnx-path)
  - reports/onnx_benchmark_report.json
  - reports/onnx_benchmark_report.md

Usage:
    .\\venv\\Scripts\\python.exe scripts\\benchmark_onnx.py
    .\\venv\\Scripts\\python.exe scripts\\benchmark_onnx.py --weights backend\\app\\weights\\best_2.pt --num-images 50 --warmup 5
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WEIGHTS = BASE_DIR / "backend" / "app" / "weights" / "best_2.pt"
DEFAULT_DATA_YAML = BASE_DIR / "data" / "processed" / "data.yaml"
DEFAULT_IMAGE_DIR = BASE_DIR / "data" / "processed" / "test" / "images"
DEFAULT_REPORT_MD = BASE_DIR / "reports" / "onnx_benchmark_report.md"
DEFAULT_REPORT_JSON = BASE_DIR / "reports" / "onnx_benchmark_report.json"


def compute_latency_stats(latencies_ms: list[float]) -> dict[str, float]:
    """Compute p50, p95, p99, mean, min, max latency (ms) and FPS."""
    if not latencies_ms:
        raise ValueError("latencies_ms must not be empty")
    arr = np.asarray(latencies_ms, dtype=np.float64)
    mean_ms = float(np.mean(arr))
    return {
        "count": int(arr.size),
        "p50_ms": round(float(np.percentile(arr, 50)), 3),
        "p95_ms": round(float(np.percentile(arr, 95)), 3),
        "p99_ms": round(float(np.percentile(arr, 99)), 3),
        "mean_ms": round(mean_ms, 3),
        "min_ms": round(float(np.min(arr)), 3),
        "max_ms": round(float(np.max(arr)), 3),
        "fps": round(1000.0 / mean_ms, 2) if mean_ms > 0 else 0.0,
    }


def compute_box_iou(box_a: list[float], box_b: list[float]) -> float:
    """Compute IoU between two [x1, y1, x2, y2] bounding boxes."""
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])
    inter_w = max(0.0, x2 - x1)
    inter_h = max(0.0, y2 - y1)
    inter = inter_w * inter_h
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
    area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def compare_detection_lists(
    pt_preds: list[list[dict[str, Any]]],
    onnx_preds: list[list[dict[str, Any]]],
    iou_threshold: float = 0.50,
) -> dict[str, Any]:
    """Compare per-image detections between PyTorch and ONNX Runtime."""
    total_pt = 0
    total_onnx = 0
    matched = 0
    matched_ious: list[float] = []
    conf_deltas: list[float] = []
    pt_confs: list[float] = []
    onnx_confs: list[float] = []

    for pt_dets, onnx_dets in zip(pt_preds, onnx_preds):
        total_pt += len(pt_dets)
        total_onnx += len(onnx_dets)
        pt_confs.extend(d["conf"] for d in pt_dets)
        onnx_confs.extend(d["conf"] for d in onnx_dets)

        used_onnx: set[int] = set()
        for pt_det in pt_dets:
            best_idx = -1
            best_iou = 0.0
            for idx, onnx_det in enumerate(onnx_dets):
                if idx in used_onnx or onnx_det["cls"] != pt_det["cls"]:
                    continue
                iou = compute_box_iou(pt_det["xyxy"], onnx_det["xyxy"])
                if iou >= iou_threshold and iou > best_iou:
                    best_iou = iou
                    best_idx = idx
            if best_idx >= 0:
                used_onnx.add(best_idx)
                matched += 1
                matched_ious.append(best_iou)
                conf_deltas.append(abs(pt_det["conf"] - onnx_dets[best_idx]["conf"]))

    return {
        "pytorch_detections": total_pt,
        "onnx_detections": total_onnx,
        "detection_count_diff": total_onnx - total_pt,
        "matched_detections": matched,
        "match_rate_vs_pytorch": round(matched / total_pt, 4) if total_pt > 0 else 1.0,
        "mean_matched_iou": round(statistics.mean(matched_ious), 4) if matched_ious else 1.0,
        "mean_abs_conf_delta": round(statistics.mean(conf_deltas), 5) if conf_deltas else 0.0,
        "pytorch_mean_conf": round(statistics.mean(pt_confs), 4) if pt_confs else 0.0,
        "onnx_mean_conf": round(statistics.mean(onnx_confs), 4) if onnx_confs else 0.0,
    }


def project_daily_capacity(
    p50_ms: float,
    p95_ms: float,
    sites_per_day: int = 40,
    frames_per_site: int = 300,
) -> dict[str, Any]:
    """Project compute time and daily site capacity from p50 and p95 latency."""
    total_frames = sites_per_day * frames_per_site
    p50_hours = (total_frames * p50_ms) / 1000.0 / 3600.0
    p95_hours = (total_frames * p95_ms) / 1000.0 / 3600.0
    site_p50_sec = (frames_per_site * p50_ms) / 1000.0
    site_p95_sec = (frames_per_site * p95_ms) / 1000.0
    max_sites_8h_p95 = int((8.0 * 3600.0) // site_p95_sec) if site_p95_sec > 0 else 0
    max_sites_24h_p95 = int((24.0 * 3600.0) // site_p95_sec) if site_p95_sec > 0 else 0
    return {
        "sites_per_day": sites_per_day,
        "frames_per_site": frames_per_site,
        "total_daily_frames": total_frames,
        "per_site_time_p50_sec": round(site_p50_sec, 2),
        "per_site_time_p95_sec": round(site_p95_sec, 2),
        "total_40_sites_p50_hours": round(p50_hours, 3),
        "total_40_sites_p95_hours": round(p95_hours, 3),
        "max_sites_8h_shift_single_worker_p95": max_sites_8h_p95,
        "max_sites_24h_day_single_worker_p95": max_sites_24h_p95,
        "fits_8h_shift_single_worker": p95_hours <= 8.0,
        "fits_24h_day_single_worker": p95_hours <= 24.0,
    }


def collect_hardware_info(device: str) -> dict[str, Any]:
    """Collect CPU, OS, and runtime library versions for reproducibility."""
    import onnxruntime as ort
    import torch

    cpu_name = platform.processor() or "unknown"
    if platform.system() == "Windows":
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)"],
                text=True,
                timeout=5,
            ).strip()
            if out:
                cpu_name = out
        except Exception:
            pass

    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_model": cpu_name,
        "logical_cores": os.cpu_count() or 1,
        "device_tested": device,
        "torch_version": torch.__version__,
        "cuda_available": bool(torch.cuda.is_available()),
        "onnxruntime_version": ort.__version__,
        "onnxruntime_providers": ort.get_available_providers(),
    }


def export_to_onnx(
    weights_path: Path,
    onnx_path: Path,
    imgsz: int,
    opset: int,
    simplify: bool = True,
) -> dict[str, Any]:
    """Export YOLO .pt weights to ONNX and return metadata."""
    from ultralytics import YOLO

    model = YOLO(str(weights_path))
    t0 = time.perf_counter()
    exported = Path(
        model.export(
            format="onnx",
            imgsz=imgsz,
            opset=opset,
            simplify=simplify,
            dynamic=False,
        )
    )
    export_sec = time.perf_counter() - t0

    if exported.resolve() != onnx_path.resolve():
        onnx_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(exported), str(onnx_path))

    return {
        "weights_path": str(weights_path),
        "onnx_path": str(onnx_path),
        "pt_size_mb": round(weights_path.stat().st_size / (1024 * 1024), 2),
        "onnx_size_mb": round(onnx_path.stat().st_size / (1024 * 1024), 2),
        "imgsz": imgsz,
        "opset": opset,
        "simplified": simplify,
        "export_time_sec": round(export_sec, 2),
    }


def load_benchmark_images(image_dir: Path, limit: int) -> list[tuple[str, np.ndarray]]:
    """Deterministically load up to `limit` images into memory before timing."""
    import cv2

    exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
    paths = sorted(p for p in image_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not paths:
        raise FileNotFoundError(f"No images found in {image_dir}")
    selected = paths[:limit]
    loaded: list[tuple[str, np.ndarray]] = []
    for p in selected:
        img = cv2.imread(str(p))
        if img is not None:
            loaded.append((p.name, img))
    if not loaded:
        raise RuntimeError(f"Failed to decode any images from {image_dir}")
    return loaded


def benchmark_model_inference(
    model_path: Path,
    images: list[tuple[str, np.ndarray]],
    imgsz: int,
    conf: float,
    iou: float,
    device: str,
    warmup: int,
) -> tuple[dict[str, float], list[list[dict[str, Any]]]]:
    """Warm up and benchmark per-image inference latency, returning stats and detections."""
    from ultralytics import YOLO

    model = YOLO(str(model_path), task="detect")
    warmup_imgs = [img for _, img in images[: min(warmup, len(images))]]
    for img in warmup_imgs:
        model.predict(img, imgsz=imgsz, conf=conf, iou=iou, device=device, verbose=False)

    latencies_ms: list[float] = []
    predictions: list[list[dict[str, Any]]] = []

    for _, img in images:
        t0 = time.perf_counter()
        results = model.predict(img, imgsz=imgsz, conf=conf, iou=iou, device=device, verbose=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        dets: list[dict[str, Any]] = []
        if results and results[0].boxes is not None:
            boxes = results[0].boxes
            xyxys = boxes.xyxy.cpu().tolist()
            confs = boxes.conf.cpu().tolist()
            clss = boxes.cls.cpu().tolist()
            for xyxy, c_val, cls_val in zip(xyxys, confs, clss):
                dets.append({
                    "cls": int(cls_val),
                    "conf": float(c_val),
                    "xyxy": [float(v) for v in xyxy],
                })
        predictions.append(dets)

    return compute_latency_stats(latencies_ms), predictions


def evaluate_val_metrics(
    weights_path: Path,
    onnx_path: Path,
    data_yaml: Path,
    split: str,
    imgsz: int,
    conf: float,
    iou: float,
    device: str,
) -> dict[str, Any]:
    """Run Ultralytics validation on a resolved local data.yaml for both .pt and .onnx."""
    import yaml
    from ultralytics import YOLO

    with open(data_yaml, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    # Resolve dataset root locally without modifying the tracked YAML file.
    local_root = data_yaml.resolve().parent
    cfg["path"] = str(local_root).replace("\\", "/")

    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as tmp:
        yaml.safe_dump(cfg, tmp, sort_keys=False)
        tmp_yaml = Path(tmp.name)

    try:
        pt_model = YOLO(str(weights_path), task="detect")
        pt_res = pt_model.val(
            data=str(tmp_yaml),
            split=split,
            imgsz=imgsz,
            batch=1,
            conf=conf,
            iou=iou,
            device=device,
            plots=False,
            verbose=False,
        )

        onnx_model = YOLO(str(onnx_path), task="detect")
        onnx_res = onnx_model.val(
            data=str(tmp_yaml),
            split=split,
            imgsz=imgsz,
            batch=1,
            conf=conf,
            iou=iou,
            device=device,
            plots=False,
            verbose=False,
        )

        def _extract(res: Any) -> dict[str, float]:
            return {
                "precision": round(float(res.box.mp), 4),
                "recall": round(float(res.box.mr), 4),
                "mAP50": round(float(res.box.map50), 4),
                "mAP50_95": round(float(res.box.map), 4),
            }

        pt_m = _extract(pt_res)
        onnx_m = _extract(onnx_res)
        deltas = {k: round(onnx_m[k] - pt_m[k], 4) for k in pt_m}
        return {
            "split": split,
            "pytorch": pt_m,
            "onnx_runtime": onnx_m,
            "delta_onnx_minus_pt": deltas,
        }
    finally:
        tmp_yaml.unlink(missing_ok=True)


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render a reproducible Markdown benchmark table and capacity summary."""
    hw = report["hardware"]
    exp = report["export"]
    pt_lat = report["latency"]["pytorch"]
    ort_lat = report["latency"]["onnx_runtime"]
    speedup = report["latency"]["speedup"]
    parity = report["detection_parity"]
    cap_pt = report["capacity_40_sites_per_day"]["pytorch"]
    cap_ort = report["capacity_40_sites_per_day"]["onnx_runtime"]
    val_metrics = report.get("validation_accuracy")

    lines = [
        "# ONNX Export & Latency Benchmark Report (Feature 2.10)",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Command:** `{report['command']}`",
        "",
        "## 1. Hardware & Runtime Environment",
        "",
        "| Parameter | Value |",
        "| :--- | :--- |",
        f"| OS | `{hw['os']}` |",
        f"| CPU | `{hw['cpu_model']}` ({hw['logical_cores']} logical cores) |",
        f"| Device Tested | `{hw['device_tested']}` (CUDA available: `{hw['cuda_available']}`) |",
        f"| Python / PyTorch | `{hw['python']}` / `{hw['torch_version']}` |",
        f"| ONNX Runtime | `{hw['onnxruntime_version']}` (Providers: `{', '.join(hw['onnxruntime_providers'])}`) |",
        "",
        "## 2. Model Export Summary",
        "",
        "| Artifact | Path | Size (MB) | Details |",
        "| :--- | :--- | ---: | :--- |",
        f"| PyTorch Weights | `{exp['weights_path']}` | {exp['pt_size_mb']:.2f} | Input `{exp['imgsz']}x{exp['imgsz']}` |",
        f"| ONNX Export | `{exp['onnx_path']}` | {exp['onnx_size_mb']:.2f} | Opset `{exp['opset']}`, simplified=`{exp['simplified']}`, export={exp['export_time_sec']:.2f}s |",
        "",
        f"## 3. Inference Latency Benchmark ({pt_lat['count']} images, warmup={report['benchmark_config']['warmup']})",
        "",
        "| Runtime | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) | Min / Max (ms) | Throughput (FPS) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| PyTorch (`.pt`) | {pt_lat['p50_ms']:.3f} | {pt_lat['p95_ms']:.3f} | {pt_lat['p99_ms']:.3f} | {pt_lat['mean_ms']:.3f} | {pt_lat['min_ms']:.3f} / {pt_lat['max_ms']:.3f} | {pt_lat['fps']:.2f} |",
        f"| ONNX Runtime (`.onnx`) | {ort_lat['p50_ms']:.3f} | {ort_lat['p95_ms']:.3f} | {ort_lat['p99_ms']:.3f} | {ort_lat['mean_ms']:.3f} | {ort_lat['min_ms']:.3f} / {ort_lat['max_ms']:.3f} | {ort_lat['fps']:.2f} |",
        "",
        f"- **Speedup (ONNX Runtime vs PyTorch):** `{speedup['p50_x']:.2f}x` at p50, `{speedup['p95_x']:.2f}x` at p95, `{speedup['fps_x']:.2f}x` mean FPS.",
        "",
        "## 4. Accuracy & Detection Parity",
        "",
    ]

    if val_metrics:
        pt_v = val_metrics["pytorch"]
        ort_v = val_metrics["onnx_runtime"]
        d_v = val_metrics["delta_onnx_minus_pt"]
        lines.extend([
            f"### Dataset Validation (`{val_metrics['split']}` split)",
            "",
            "| Runtime | Precision | Recall | mAP@50 | mAP@50-95 |",
            "| :--- | ---: | ---: | ---: | ---: |",
            f"| PyTorch (`.pt`) | {pt_v['precision']:.4f} | {pt_v['recall']:.4f} | {pt_v['mAP50']:.4f} | {pt_v['mAP50_95']:.4f} |",
            f"| ONNX Runtime (`.onnx`) | {ort_v['precision']:.4f} | {ort_v['recall']:.4f} | {ort_v['mAP50']:.4f} | {ort_v['mAP50_95']:.4f} |",
            f"| Delta (ONNX - PyTorch) | {d_v['precision']:+.4f} | {d_v['recall']:+.4f} | {d_v['mAP50']:+.4f} | {d_v['mAP50_95']:+.4f} |",
            "",
        ])

    lines.extend([
        f"### Per-Image Detection Parity ({pt_lat['count']} images)",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| Total Detections (PyTorch / ONNX) | {parity['pytorch_detections']} / {parity['onnx_detections']} (diff: {parity['detection_count_diff']:+d}) |",
        f"| Same-Class IoU >= 0.50 Match Rate | {parity['match_rate_vs_pytorch'] * 100:.2f}% ({parity['matched_detections']}/{parity['pytorch_detections']}) |",
        f"| Mean Matched Bounding-Box IoU | {parity['mean_matched_iou']:.4f} |",
        f"| Mean Abs Confidence Delta | {parity['mean_abs_conf_delta']:.5f} |",
        "",
        f"## 5. 40 Sites/Day Capacity Projection ({cap_ort['frames_per_site']} frames/site = {cap_ort['total_daily_frames']} frames/day)",
        "",
        "| Runtime | Per-Site Time @ p50 / p95 | 40 Sites Total @ p50 / p95 | Max Sites in 8h Shift (p95) | Fits 8h / 24h on 1 Worker? |",
        "| :--- | ---: | ---: | ---: | :--- |",
        f"| PyTorch (`.pt`) | {cap_pt['per_site_time_p50_sec']:.2f}s / {cap_pt['per_site_time_p95_sec']:.2f}s | {cap_pt['total_40_sites_p50_hours']:.3f}h / {cap_pt['total_40_sites_p95_hours']:.3f}h | {cap_pt['max_sites_8h_shift_single_worker_p95']} | {cap_pt['fits_8h_shift_single_worker']} / {cap_pt['fits_24h_day_single_worker']} |",
        f"| ONNX Runtime (`.onnx`) | {cap_ort['per_site_time_p50_sec']:.2f}s / {cap_ort['per_site_time_p95_sec']:.2f}s | {cap_ort['total_40_sites_p50_hours']:.3f}h / {cap_ort['total_40_sites_p95_hours']:.3f}h | {cap_ort['max_sites_8h_shift_single_worker_p95']} | {cap_ort['fits_8h_shift_single_worker']} / {cap_ort['fits_24h_day_single_worker']} |",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export YOLO model to ONNX and benchmark PyTorch vs ONNX Runtime.")
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS, help="Path to trained .pt weights")
    parser.add_argument("--onnx-path", type=Path, default=None, help="Output .onnx path (defaults alongside weights)")
    parser.add_argument("--image-dir", type=Path, default=DEFAULT_IMAGE_DIR, help="Directory of test images for latency benchmark")
    parser.add_argument("--data-yaml", type=Path, default=DEFAULT_DATA_YAML, help="Dataset YAML for mAP validation")
    parser.add_argument("--split", type=str, default="test", choices=["val", "test"], help="Dataset split for accuracy validation")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference image size")
    parser.add_argument("--opset", type=int, default=17, help="ONNX opset version")
    parser.add_argument("--conf", type=float, default=0.25, help="Confidence threshold")
    parser.add_argument("--iou", type=float, default=0.60, help="NMS IoU threshold")
    parser.add_argument("--device", type=str, default="cpu", help="Device to benchmark on (e.g. 'cpu' or '0')")
    parser.add_argument("--num-images", type=int, default=50, help="Number of images for latency & parity benchmark")
    parser.add_argument("--warmup", type=int, default=5, help="Warmup iterations before timing")
    parser.add_argument("--frames-per-site", type=int, default=300, help="Frames per site for 40-sites/day projection")
    parser.add_argument("--skip-export", action="store_true", help="Reuse existing .onnx file instead of re-exporting")
    parser.add_argument("--skip-val", action="store_true", help="Skip full dataset mAP validation")
    parser.add_argument("--report-md", type=Path, default=DEFAULT_REPORT_MD, help="Markdown output path")
    parser.add_argument("--report-json", type=Path, default=DEFAULT_REPORT_JSON, help="JSON output path")
    args = parser.parse_args()

    weights_path = args.weights if args.weights.is_absolute() else (BASE_DIR / args.weights)
    if not weights_path.exists():
        raise FileNotFoundError(f"Weights not found: {weights_path}")

    onnx_path = args.onnx_path or weights_path.with_suffix(".onnx")
    if not onnx_path.is_absolute():
        onnx_path = BASE_DIR / onnx_path

    image_dir = args.image_dir if args.image_dir.is_absolute() else (BASE_DIR / args.image_dir)
    data_yaml = args.data_yaml if args.data_yaml.is_absolute() else (BASE_DIR / args.data_yaml)

    if args.skip_export and onnx_path.exists():
        print(f"[1/4] Reusing existing ONNX model at {onnx_path}...")
        export_meta = {
            "weights_path": str(weights_path),
            "onnx_path": str(onnx_path),
            "pt_size_mb": round(weights_path.stat().st_size / (1024 * 1024), 2),
            "onnx_size_mb": round(onnx_path.stat().st_size / (1024 * 1024), 2),
            "imgsz": args.imgsz,
            "opset": args.opset,
            "simplified": True,
            "export_time_sec": 0.0,
        }
    else:
        print(f"[1/4] Exporting {weights_path} -> {onnx_path} (imgsz={args.imgsz}, opset={args.opset})...")
        export_meta = export_to_onnx(weights_path, onnx_path, imgsz=args.imgsz, opset=args.opset, simplify=True)
    gc.collect()

    print(f"[2/4] Loading {args.num_images} images from {image_dir}...")
    images = load_benchmark_images(image_dir, limit=args.num_images)

    print(f"[3/4] Benchmarking PyTorch vs ONNX Runtime on device='{args.device}' ({len(images)} images, warmup={args.warmup})...")
    pt_stats, pt_preds = benchmark_model_inference(
        weights_path, images, imgsz=args.imgsz, conf=args.conf, iou=args.iou, device=args.device, warmup=args.warmup
    )
    ort_stats, ort_preds = benchmark_model_inference(
        onnx_path, images, imgsz=args.imgsz, conf=args.conf, iou=args.iou, device=args.device, warmup=args.warmup
    )
    parity = compare_detection_lists(pt_preds, ort_preds, iou_threshold=0.50)

    val_metrics = None
    if not args.skip_val and data_yaml.exists():
        print(f"[4/4] Running validation accuracy comparison on '{args.split}' split ({data_yaml})...")
        val_metrics = evaluate_val_metrics(
            weights_path, onnx_path, data_yaml, split=args.split, imgsz=args.imgsz, conf=args.conf, iou=args.iou, device=args.device
        )
    else:
        print("[4/4] Skipping dataset mAP validation.")

    speedup = {
        "p50_x": round(pt_stats["p50_ms"] / ort_stats["p50_ms"], 3) if ort_stats["p50_ms"] > 0 else 0.0,
        "p95_x": round(pt_stats["p95_ms"] / ort_stats["p95_ms"], 3) if ort_stats["p95_ms"] > 0 else 0.0,
        "fps_x": round(ort_stats["fps"] / pt_stats["fps"], 3) if pt_stats["fps"] > 0 else 0.0,
    }

    report = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "command": " ".join(shlex.quote(a) for a in [sys.executable, *sys.argv]),
        "hardware": collect_hardware_info(args.device),
        "export": export_meta,
        "benchmark_config": {
            "image_dir": str(image_dir),
            "num_images": len(images),
            "warmup": args.warmup,
            "imgsz": args.imgsz,
            "conf": args.conf,
            "iou": args.iou,
        },
        "latency": {
            "pytorch": pt_stats,
            "onnx_runtime": ort_stats,
            "speedup": speedup,
        },
        "detection_parity": parity,
        "validation_accuracy": val_metrics,
        "capacity_40_sites_per_day": {
            "pytorch": project_daily_capacity(pt_stats["p50_ms"], pt_stats["p95_ms"], 40, args.frames_per_site),
            "onnx_runtime": project_daily_capacity(ort_stats["p50_ms"], ort_stats["p95_ms"], 40, args.frames_per_site),
        },
    }

    args.report_json.parent.mkdir(parents=True, exist_ok=True)
    args.report_md.parent.mkdir(parents=True, exist_ok=True)
    args.report_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    args.report_md.write_text(render_markdown_report(report), encoding="utf-8")
    print(f"Done. Reports written to:\n  - {args.report_md}\n  - {args.report_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
