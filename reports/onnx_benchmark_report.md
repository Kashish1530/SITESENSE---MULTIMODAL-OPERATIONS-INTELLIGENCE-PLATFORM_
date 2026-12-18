# ONNX Export & Latency Benchmark Report (Feature 2.10)

- **Generated (UTC):** `2026-12-18T12:59:30Z`
- **Command:** `'C:\Users\Desktop\SITESENSE---MULTIMODAL-OPERATIONS-INTELLIGENCE-PLATFORM_\venv\Scripts\python.exe' 'scripts\benchmark_onnx.py' --skip-export`

## 1. Hardware & Runtime Environment

| Parameter | Value |
| :--- | :--- |
| OS | `Windows-10-10.0.19045-SP0` |
| CPU | `Intel(R) Core(TM) i5-9400F CPU @ 2.90GHz` (6 logical cores) |
| Device Tested | `cpu` (CUDA available: `False`) |
| Python / PyTorch | `3.12.1` / `2.15.0+cpu` |
| ONNX Runtime | `1.32.0` (Providers: `AzureExecutionProvider, CPUExecutionProvider`) |

## 2. Model Export Summary

| Artifact | Path | Size (MB) | Details |
| :--- | :--- | ---: | :--- |
| PyTorch Weights | `C:\Users\Desktop\SITESENSE---MULTIMODAL-OPERATIONS-INTELLIGENCE-PLATFORM_\backend\app\weights\best_2.pt` | 21.46 | Input `640x640` |
| ONNX Export | `C:\Users\Desktop\SITESENSE---MULTIMODAL-OPERATIONS-INTELLIGENCE-PLATFORM_\backend\app\weights\best_2.onnx` | 42.70 | Opset `17`, simplified=`True`, export=0.00s |

## 3. Inference Latency Benchmark (50 images, warmup=5)

| Runtime | p50 (ms) | p95 (ms) | p99 (ms) | Mean (ms) | Min / Max (ms) | Throughput (FPS) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| PyTorch (`.pt`) | 107.354 | 147.955 | 164.947 | 109.869 | 77.909 / 178.697 | 9.10 |
| ONNX Runtime (`.onnx`) | 96.528 | 148.326 | 171.142 | 105.450 | 91.125 / 186.616 | 9.48 |

- **Speedup (ONNX Runtime vs PyTorch):** `1.11x` at p50, `1.00x` at p95, `1.04x` mean FPS.

## 4. Accuracy & Detection Parity

### Dataset Validation (`test` split)

| Runtime | Precision | Recall | mAP@50 | mAP@50-95 |
| :--- | ---: | ---: | ---: | ---: |
| PyTorch (`.pt`) | 0.9107 | 0.7876 | 0.8006 | 0.6214 |
| ONNX Runtime (`.onnx`) | 0.8835 | 0.7912 | 0.7912 | 0.6062 |
| Delta (ONNX - PyTorch) | -0.0272 | +0.0036 | -0.0094 | -0.0152 |

### Per-Image Detection Parity (50 images)

| Metric | Value |
| :--- | :--- |
| Total Detections (PyTorch / ONNX) | 67 / 58 (diff: -9) |
| Same-Class IoU >= 0.50 Match Rate | 77.61% (52/67) |
| Mean Matched Bounding-Box IoU | 0.9861 |
| Mean Abs Confidence Delta | 0.04542 |

## 5. 40 Sites/Day Capacity Projection (300 frames/site = 12000 frames/day)

| Runtime | Per-Site Time @ p50 / p95 | 40 Sites Total @ p50 / p95 | Max Sites in 8h Shift (p95) | Fits 8h / 24h on 1 Worker? |
| :--- | ---: | ---: | ---: | :--- |
| PyTorch (`.pt`) | 32.21s / 44.39s | 0.358h / 0.493h | 648 | True / True |
| ONNX Runtime (`.onnx`) | 28.96s / 44.50s | 0.322h / 0.494h | 647 | True / True |
