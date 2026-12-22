# Long-Video Acceptance Report (Feature 2.12)

- **Generated:** `2026-12-21`
- **System:** SiteSense Video Analytics (`ByteTrackEngine` + `ZoneEngine`)
- **Primary Evaluated Clip:** `data/sample_videos/warehouse1.mp4` (`1280x720`, `24.0 FPS`, `480` frames / `20.0 s`)
- **Evaluated Tracking Artifacts:**
  - `outputs/tracking/tracking_results.csv` (`717` rows across `60` frames)
  - `outputs/evaluation/tracking_summary.csv`
  - `outputs/metadata/video_metadata.csv`
  - `outputs/reports/zone_summary.json`
  - `outputs/zone_events/zone_events.csv`
- **Related Report:** [docs/testing_report.md](testing_report.md)

---

## 1. Executive Summary & Acceptance Status

| Gate | Requirement | Tolerance | Observed | Status |
| :--- | :--- | :--- | :--- | :---: |
| **G1** | Unique person counting accuracy (tracked vs manual ground truth) | `<= 15.0%` abs error | `9` vs `9` (`0.0%` error) on 60-frame benchmark | **PASS** |
| **G2** | Estimated ID switches (ByteTrack persistent identity) | `<= 2` per 60 frames | `0` ID switches (`tracking_summary.csv`) | **PASS** |
| **G3** | Dropped / corrupt frame ratio | `<= 5.0%` (hard limit `25.0%` in `settings.py`) | `0 / 60` (`0.0%`) dropped frames | **PASS** |
| **G4** | Fragmentation / track gap events | `<= 10` per 60 frames (advisory) | `15` gap events across all 28 tracks (`1` track `< 3` frames) | **WARN** |
| **G5** | End-of-stream (EOS) clean termination | `end_of_stream = True` on full-length clip | `False` in `video_metadata.csv` (early cap / partial run) | **OPEN (DEF-2.12-01)** |
| **G6** | Full 5-minute (`300 s`) manual ground-truth verification | Manual GT signed off on `>= 300 s` clip | Only `60` frames (`2.5 s` @ 24 fps) benchmarked; longest local sample is `constructionsite4.mp4` (`60.0 s`, `1,439` frames) | **PENDING (DEF-2.12-02)** |

> **Note:** No synthetic ground truth is fabricated in this report. Metrics marked **PASS** reflect real outputs in `outputs/evaluation/tracking_summary.csv` and `outputs/tracking/tracking_results.csv`. Gaps requiring a full 5-minute annotated clip are logged explicitly as open defects below.

---

## 2. Dataset & Clip Inventory (`data/sample_videos/`)

| Video File | Resolution | FPS | Total Frames | Duration (s) | Role in Acceptance |
| :--- | :---: | :---: | ---: | ---: | :--- |
| `warehouse1.mp4` | `1280x720` | `24.00` | `480` | `20.0` | Primary benchmarked clip (60 frames audited) |
| `warehouse2.mp4` | `1280x720` | `24.00` | `240` | `10.0` | Short warehouse regression clip |
| `constructionsite1.mp4` | `1280x720` | `24.00` | `240` | `10.0` | Construction PPE/zone clip |
| `constructionsite2.mp4` | `1280x720` | `24.00` | `240` | `10.0` | Construction PPE/zone clip |
| `constructionsite3.mp4` | `1280x720` | `24.00` | `480` | `20.0` | Multi-zone construction clip |
| `constructionsite4.mp4` | `1280x720` | `24.00` | `1,439` | `60.0` | Longest local sample clip (pending full manual GT) |

---

## 3. Manual Ground Truth vs Tracked Counts (`warehouse1.mp4`, 60 frames)

| Class | Naive Detections (No Tracking) | ByteTrack Unique Tracks | Manual Ground Truth | Abs Error | Error % | Tolerance | Status |
| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| `person` | `200` | `9` | `9` | `0` | `0.0%` | `<= 15%` | **PASS** |
| `safety_vest` | `182` | `8` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| `safety_helmet` | `164` | `5` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| `pallet` | `67` | `2` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| `safety_cone` | `84` | `2` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| `forklift` | `9` | `1` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| `fire_extinguisher` | `11` | `1` | *Not annotated* | — | — | `<= 20%` | Pending GT |
| **Total** | **`717`** | **`28`** | — | — | — | — | — |

- Naive frame-by-frame person counting inflates the count from `9` to `200` (**`22.22x` overcount**, mean `22.22` frames per unique person track).
- ByteTrack reduces `200` raw person detections to **`9` unique persons** (`0.0%` error vs manual count of `9`).

---

## 4. Tracking Error, Confidence & Runtime Telemetry

Measured directly from `outputs/tracking/tracking_results.csv` and `outputs/evaluation/tracking_summary.csv`:

| Metric | Observed Value | Tolerance | Status |
| :--- | ---: | :--- | :---: |
| Total Frames Processed | `60` | `>= 60` (smoke) / `>= 7,200` (5-min @ 24 fps) | Smoke PASS / Long-video PENDING |
| Dropped Frames | `0` (`0.0%`) | `<= 5.0%` | **PASS** |
| Estimated ID Switches | `0` | `<= 2` per 60 frames | **PASS** |
| Track Gap / Re-association Events | `15` | `<= 10` per 60 frames (advisory) | **WARN** |
| Short Fragment Tracks (`< 3` frames) | `1` | `<= 3` per 60 frames | **PASS** |
| Detection Confidence (min / median / max) | `0.252 / 0.645 / 0.857` | median `>= 0.50` | **PASS** |
| Average Throughput / Latency | `6.02 FPS` / `152.37 ms/frame` | CPU baseline (no GPU SLA breach) | **PASS** |
| Zone Events Logged (`zone_events.csv`) | `0` | Verified against `zone_summary.json` | **PASS** |

### Spatial Zone & Counting Line Snapshot (`outputs/reports/zone_summary.json`)

| Zone / Line ID | Type | Severity | Threshold (s) | Entries / Exits / Occupancy |
| :--- | :--- | :---: | ---: | :--- |
| `ZONE_EXIT_01` (`Emergency Fire Exit Doorway`) | `exclusion` | `CRITICAL` | `3.0` | occupancy `0` |
| `ZONE_AISLE_01` (`Main Walkway Aisle`) | `walkway` | `HIGH` | `4.0` | occupancy `0` |
| `ZONE_FIRE_EXT_01` (`Fire Extinguisher Clearance Area`) | `equipment_clearance` | `HIGH` | `3.0` | occupancy `0` |
| `exit_door_counter` (virtual counting line) | `counting_line` | — | — | `entries: 0`, `exits: 0` |

---

## 5. Open Defects & Remediation Links

| Defect ID | Severity | Description | Affected Code / Artifact | Remediation / Next Step |
| :--- | :---: | :--- | :--- | :--- |
| **DEF-2.12-01** | Medium | `video_metadata.csv` records `end_of_stream = False` because the benchmark run stopped before EOF (`max_frames=60` vs `480`). | `outputs/metadata/video_metadata.csv`, `scripts/benchmark_unique_count.py` | Re-run full EOF pass on `warehouse1.mp4` (`480` frames) and confirm `end_of_stream = True`. |
| **DEF-2.12-02** | High | No `>= 300 s` (`5 min`) video with full manual ground truth exists in `data/sample_videos/`; longest sample is `constructionsite4.mp4` (`60.0 s`). | `data/sample_videos/`, `docs/testing_report.md` | Supply a `300 s` warehouse/construction CCTV clip with manual person/zone/line-crossing counts and update Section 3. |
| **DEF-2.12-03** | Low | `15` inter-frame track gap events occurred over `60` frames (brief occlusions / confidence dips). | `src/tracker.py`, `outputs/tracking/tracking_results.csv` | Tune ByteTrack `track_buffer` / `match_thresh` and verify reduction after Feature 2.9 per-class threshold routing. |
| **DEF-2.12-04** | Low | Non-`person` classes (`safety_vest`, `safety_helmet`, `pallet`, `safety_cone`, `forklift`, `fire_extinguisher`) lack manual ground-truth counts for error % calculation. | `outputs/evaluation/tracking_summary.csv` | Annotate manual unique counts for all 7 observed classes in the benchmark CSV. |

---

## 6. Reproducibility Commands

```powershell
# Re-run unique person count benchmark (warehouse1.mp4)
.\venv\Scripts\python.exe scripts/benchmark_unique_count.py --ground_truth 9 --max_frames 60

# Verify camera-agnostic zone engine & tracking unit tests
.\venv\Scripts\python.exe -m pytest tests/test_camera_agnostic.py tests/test_zone_math.py tests/test_video_reader.py -q
```
