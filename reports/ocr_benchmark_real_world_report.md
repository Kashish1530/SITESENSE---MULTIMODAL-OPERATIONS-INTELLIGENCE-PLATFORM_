     # OCR Benchmark Report — Real-World Signage (Feature 2.5)

- **Generated (UTC):** `2026-12-24T07:53:52.962658+00:00`
- **OCR Backend:** `paddleocr`
- **Source Dataset:** `data/ocr_benchmark/signage_testt.v1i.yolov8/test`
- **Crops Directory:** `data/ocr_benchmark/real_world_crops/`
- **Test Crops:** `10` (2 largest unique crops per signage class)

## Summary Metrics

| Metric | Value |
|---|---|
| Text Extracted Rate | **100.00%** (10/10) |
| Mean OCR Confidence (detected text) | `0.9768` |
| Latency (mean / p50 / p95) | `22034.6 ms` / `14576.5 ms` / `41927.5 ms` |
| Character / Word Accuracy | *Pending manual `ground_truth` text in `real_world_crops/ground_truth.json` (YOLOv8 dataset only provides class boxes)* |

## Per-Crop Results

| Crop | Class | Crop Size | Predicted Text | Conf | Time (ms) |
|---|---|---:|---|---:|---:|
| `01_electrical_hazard_signage.png` | electrical hazard signage | 400x294 | A DANGER | 0.921 | 14511.8 |
| `02_electrical_hazard_signage.png` | electrical hazard signage | 430x292 | A DANGER | 0.927 | 14641.3 |
| `03_entry_signage.png` | entry signage | 366x269 | CONSTRUCTION ENTRANCE | 1.000 | 12897.0 |
| `04_entry_signage.png` | entry signage | 366x269 | CONSTRUCTION ENTRANCE | 1.000 | 12780.1 |
| `05_exit_signage.png` | exit signage | 357x296 | EXIT | 0.962 | 42143.7 |
| `06_exit_signage.png` | exit signage | 357x296 | EXIT | 1.000 | 41663.3 |
| `07_ppe_signage.png` | ppe signage | 1920x1080 | NIBBI PPE REQUIREMENTS DANGER CONSTRUCTION ZONE HARD HATS CLASS 2 SAFETY_VEST SAFETY GLASSES AUTHORIZED PERSONNEL ONLY VISITORS REPO FICE CLOSED TOE SHOES HAND PROTECTIONHEARING PROTECTION | 0.985 | 27843.6 |
| `08_ppe_signage.png` | ppe signage | 1920x1080 | NIBBI PPE REQUIREMENTS DANGER CONSTRUCTION ZONE HARD HATS CLASS 2 SAFETY_VEST SAFETY GLASSES AUTHORIZED PERSONNEL ONLY VISITORS REPO FICE CLOSED TOE SHOES HAND PROTECTIONHEARING PROTECTION | 0.983 | 27874.5 |
| `09_signage.png` | signage | 940x746 | EMERGENCY SIGNAL IS THREE (3) HORN BLASTS SENAL DE EMERGENCY ES TRES RAFAGAS DE CUERNO | 0.994 | 13027.2 |
| `10_signage.png` | signage | 940x746 | EMERGENCY SIGNAL IS THREE (3) HORN BLASTS SENAL DE EMERGENCY ES TRES RAFAGAS DE CUERNO | 0.997 | 12963.8 |



