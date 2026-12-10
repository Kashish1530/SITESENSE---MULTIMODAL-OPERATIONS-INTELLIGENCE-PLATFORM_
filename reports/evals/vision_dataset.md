# Evaluation: vision_dataset

- Started: 2026-12-08T14:22:59.837564+00:00
- Duration: 35 ms
- Cases: 9 total | 8 passed | 1 failed | 0 skipped | 0 invalid
- Accuracy: 88.9% (8/9)
- Accuracy denominator: passed + failed = 9

## Metrics

- `inference_fps`: None
- `inference_latency_p95_ms`: None
- `map50`: None
- `map50_95`: None
- `measured`: False
- `metric_availability`: unavailable

## Notes

- No labelled detection ground truth or predictions are present; mAP, FPS, and latency are benchmark targets, not measured values.

## Cases

| Case | Status | Expected | Actual | Reason |
| :--- | :--- | :--- | :--- | :--- |
| classes_present | passed | non-empty class list | 16 | - |
| classes_unique | passed | unique class names | [] | - |
| classes_non_empty | passed | non-empty class names | [] | - |
| total_classes | passed | 16 | 16 | - |
| benchmark_targets | passed | object with benchmark target metrics | dict | - |
| target_mAP50_minimum | passed | number in [0, 1] | 0.7 | - |
| target_mAP50_95_minimum | passed | number in [0, 1] | 0.45 | - |
| spatial_zones | passed | non-empty list of zone names | ['main_walkway', 'operational_floor', 'emergency_exit', 'loading_bay', 'racking_aisle', 'machinery_zone'] | - |
| detector_class_consistency | failed | same class set as detector | {'only_in_golden': ['empty-shelf', 'exit-sign', 'fire-hose', 'pallets', 'safet--fire-extinguisher', 'safety-cone', 'safe | class lists differ between the golden set and the detector |
