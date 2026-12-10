# Evaluation: router

- Started: 2026-12-08T14:22:57.555559+00:00
- Duration: 2274 ms
- Cases: 12 total | 11 passed | 1 failed | 0 skipped | 0 invalid
- Accuracy: 91.7% (11/12)
- Accuracy denominator: passed + failed = 12
- Threshold (accuracy >= 80.0%): 91.7% -> PASS

## Metrics

- `accuracy`: 0.9166666666666666
- `evaluated_cases`: 12
- `invalid_cases`: 0
- `skipped_cases`: 0

## Notes

- Router mode: offline deterministic heuristics (GROQ_API_KEY hidden).

## Cases

| Case | Status | Expected | Actual | Reason |
| :--- | :--- | :--- | :--- | :--- |
| A01 | passed | policy | policy | - |
| A02 | passed | policy | policy | - |
| A03 | passed | vision | vision | - |
| A04 | passed | vision | vision | - |
| A05 | passed | database | database | - |
| A06 | passed | database | database | - |
| A07 | passed | hybrid | hybrid | - |
| A08 | failed | hybrid | policy | Fast-path heuristic: pure safety policy/standard question. |
| A09 | passed | multimodal | multimodal | - |
| A10 | passed | general | general | - |
| A11 | passed | blocked | blocked | - |
| A12 | passed | database | database | - |
