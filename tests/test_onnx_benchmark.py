"""
Unit tests for scripts/benchmark_onnx.py (Feature 2.10).
"""

import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.benchmark_onnx import (
    compare_detection_lists,
    compute_box_iou,
    compute_latency_stats,
    project_daily_capacity,
    render_markdown_report,
)


def test_compute_latency_stats_percentiles_and_fps():
    latencies = [10.0, 20.0, 30.0, 40.0, 100.0]
    stats = compute_latency_stats(latencies)
    assert stats["count"] == 5
    assert stats["p50_ms"] == 30.0
    assert stats["p95_ms"] == pytest.approx(88.0, abs=0.01)
    assert stats["mean_ms"] == 40.0
    assert stats["fps"] == 25.0


def test_compute_latency_stats_empty_raises():
    with pytest.raises(ValueError):
        compute_latency_stats([])


def test_compute_box_iou():
    assert compute_box_iou([0, 0, 10, 10], [0, 0, 10, 10]) == pytest.approx(1.0)
    assert compute_box_iou([0, 0, 10, 10], [20, 20, 30, 30]) == pytest.approx(0.0)
    assert compute_box_iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(50.0 / 150.0)


def test_compare_detection_lists_parity():
    pt_preds = [
        [{"cls": 0, "conf": 0.90, "xyxy": [10, 10, 50, 50]}],
        [{"cls": 2, "conf": 0.80, "xyxy": [0, 0, 20, 20]}],
    ]
    onnx_preds = [
        [{"cls": 0, "conf": 0.89, "xyxy": [10, 10, 50, 50]}],
        [{"cls": 2, "conf": 0.81, "xyxy": [1, 0, 21, 20]}],
    ]
    parity = compare_detection_lists(pt_preds, onnx_preds, iou_threshold=0.50)
    assert parity["pytorch_detections"] == 2
    assert parity["onnx_detections"] == 2
    assert parity["matched_detections"] == 2
    assert parity["match_rate_vs_pytorch"] == 1.0
    assert parity["mean_abs_conf_delta"] == pytest.approx(0.01, abs=1e-4)


def test_project_daily_capacity_40_sites():
    cap = project_daily_capacity(p50_ms=50.0, p95_ms=80.0, sites_per_day=40, frames_per_site=300)
    assert cap["total_daily_frames"] == 12000
    assert cap["total_40_sites_p50_hours"] == pytest.approx(0.167, abs=0.001)
    assert cap["total_40_sites_p95_hours"] == pytest.approx(0.267, abs=0.001)
    assert cap["fits_8h_shift_single_worker"] is True
    assert cap["fits_24h_day_single_worker"] is True


def test_render_markdown_report_contains_required_sections():
    sample_report = {
        "generated_at_utc": "2026-12-18T12:00:00Z",
        "command": "python scripts/benchmark_onnx.py",
        "hardware": {
            "os": "Windows",
            "cpu_model": "Test CPU",
            "logical_cores": 8,
            "device_tested": "cpu",
            "cuda_available": False,
            "python": "3.12.0",
            "torch_version": "2.15.0+cpu",
            "onnxruntime_version": "1.32.0",
            "onnxruntime_providers": ["CPUExecutionProvider"],
        },
        "export": {
            "weights_path": "backend/app/weights/best_2.pt",
            "onnx_path": "backend/app/weights/best_2.onnx",
            "pt_size_mb": 21.46,
            "onnx_size_mb": 42.10,
            "imgsz": 640,
            "opset": 17,
            "simplified": True,
            "export_time_sec": 3.5,
        },
        "benchmark_config": {"warmup": 5},
        "latency": {
            "pytorch": {"count": 50, "p50_ms": 100.0, "p95_ms": 120.0, "p99_ms": 130.0, "mean_ms": 102.0, "min_ms": 90.0, "max_ms": 135.0, "fps": 9.8},
            "onnx_runtime": {"count": 50, "p50_ms": 50.0, "p95_ms": 60.0, "p99_ms": 65.0, "mean_ms": 51.0, "min_ms": 45.0, "max_ms": 70.0, "fps": 19.6},
            "speedup": {"p50_x": 2.0, "p95_x": 2.0, "fps_x": 2.0},
        },
        "detection_parity": {
            "pytorch_detections": 100,
            "onnx_detections": 100,
            "detection_count_diff": 0,
            "matched_detections": 99,
            "match_rate_vs_pytorch": 0.99,
            "mean_matched_iou": 0.995,
            "mean_abs_conf_delta": 0.0012,
        },
        "validation_accuracy": {
            "split": "test",
            "pytorch": {"precision": 0.85, "recall": 0.80, "mAP50": 0.84, "mAP50_95": 0.62},
            "onnx_runtime": {"precision": 0.85, "recall": 0.80, "mAP50": 0.84, "mAP50_95": 0.62},
            "delta_onnx_minus_pt": {"precision": 0.0, "recall": 0.0, "mAP50": 0.0, "mAP50_95": 0.0},
        },
        "capacity_40_sites_per_day": {
            "pytorch": project_daily_capacity(100.0, 120.0),
            "onnx_runtime": project_daily_capacity(50.0, 60.0),
        },
    }
    md = render_markdown_report(sample_report)
    assert "ONNX Export & Latency Benchmark Report" in md
    assert "p50 (ms)" in md
    assert "p95 (ms)" in md
    assert "mAP@50" in md
    assert "40 Sites/Day Capacity Projection" in md
