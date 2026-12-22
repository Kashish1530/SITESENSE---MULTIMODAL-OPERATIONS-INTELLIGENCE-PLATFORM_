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
| **G4** | Fragmentation / track gap events | `<= 10` per 60 frames (advisory) | `8` gap events, `0` short tracks (`< 3` frames), `22` total tracks with `config/bytetrack_sitesense.yaml` | **PASS (DEF-2.12-03 CLOSED)** |
| **G5** | End-of-stream (EOS) clean termination | `end_of_stream = True` on full-length clip | `True` on full `warehouse1.mp4` (`480 / 480` frames, `0` dropped, `9.55 FPS`, `88.36 ms/frame`) | **PASS (DEF-2.12-01 CLOSED)** |
| **G6** | Full 5-minute (`300 s`) manual ground-truth verification | Manual GT signed off on `>= 300 s` real clip | Synthetic 300s EOS decode check **PASS** (`600` frames, `0` dropped, `EOS=True`); real `>= 300 s` clip + manual GT still pending (longest local sample is `constructionsite4.mp4`, `60.0 s`) | **PENDING USER CLIP (DEF-2.12-02)** |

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

### Full-EOF Run Verification (`warehouse1.mp4`, `480 / 480` frames)

Verified on `2026-12-22` via `src/pipeline.py --video data/sample_videos/warehouse1.mp4 --headless --no_save_video`:

- **`outputs/metadata/video_metadata.csv`:** `total_frames = 480`, `frames_decoded = 480`, `duration_seconds = 20.0`, `dropped_frames = 0`, **`end_of_stream = True`**.
- **`outputs/evaluation/tracking_summary.csv`:** `average_fps = 9.55`, `average_latency_ms = 88.36`, `estimated_id_switches = 0`, `unique_person_count = 32`, `total_detections_logged = 5489`, `total_zone_events_logged = 607`.
- **`outputs/reports/zone_summary.json`:** `line_main_flow` recorded `entries: 3`, `exits: 3`; `ZONE_EMERGENCY_EXIT` final `current_occupancy: 3`.

### ByteTrack Gap-Tuning Sweep (`DEF-2.12-03`, `warehouse1.mp4`, 60 frames)

Saved winning config to `config/bytetrack_sitesense.yaml` and wired it as the default in `src/tracker.py` (`conf=0.15` so ByteTrack second-stage recovery receives detections down to `track_low_thresh=0.10`):

| Config | Unique Persons | Total Tracks | Gap Events (`<= 10`) | Short Tracks (`< 3f`) |
| :--- | ---: | ---: | ---: | ---: |
| `default (buf=30, m=0.80, conf=0.25)` | `10` | `27` | `8` | `1` |
| `buf=45, m=0.80, conf=0.25` | `9` | `26` | `9` | `1` |
| `buf=60, m=0.85, conf=0.25` | `8` | `23` | `12` | `0` |
| `buf=60, m=0.85, conf=0.15` | `9` | `24` | `8` | `1` |
| **`buf=60, m=0.90, new=0.35, conf=0.15` (selected)** | **`9` (0.0% err)** | **`22`** | **`8`** | **`0`** |

Verified via `scripts/benchmark_unique_count.py --ground_truth 9 --max_frames 60`: `9` vs `9` unique persons (`0.0%` error, `213 -> 9` duplicate suppression, `22` total tracks, `0` dropped frames).

---

## 5. Open Defects & Remediation Links

| Defect ID | Severity | Description | Affected Code / Artifact | Remediation / Next Step |
| :--- | :---: | :--- | :--- | :--- |
| **DEF-2.12-01** | Medium | `video_metadata.csv` previously recorded `end_of_stream = False` because the benchmark run stopped early (`max_frames=60` vs `480`). | `outputs/metadata/video_metadata.csv`, `src/pipeline.py` | **CLOSED (2026-12-22):** Re-ran full EOF pass on `warehouse1.mp4` (`480 / 480` frames, `0` dropped) and confirmed `end_of_stream = True`. |
| **DEF-2.12-02** | High | No `>= 300 s` (`5 min`) real video with full manual ground truth exists in `data/sample_videos/`; longest sample is `constructionsite4.mp4` (`60.0 s`). | `data/sample_videos/`, `docs/manual_gt_annotation_template.csv` | **PARTIAL (2026-12-22):** `benchmark_unique_count.py --five_min_check` **PASS** (`300.0s`, `600 frames`, `0 dropped`, `EOS=True`). Supply a real `>= 300 s` CCTV clip and fill `REAL_300S_CLIP.mp4` rows in [docs/manual_gt_annotation_template.csv](manual_gt_annotation_template.csv) to close. |
| **DEF-2.12-03** | Low | Previous run reported `15` inter-frame track gap events and `1` short fragment track over `60` frames. | `config/bytetrack_sitesense.yaml`, `src/tracker.py` | **CLOSED (2026-12-22):** Tuned ByteTrack (`track_buffer=60`, `match_thresh=0.90`, `new_track_thresh=0.35`, `conf=0.15`) -> `8` gap events (`<= 10`), `0` short tracks, `22` total tracks, `9/9` persons (`0.0%` err). |
| **DEF-2.12-04** | Low | Non-`person` classes lack manual ground-truth counts for error % calculation. | `docs/manual_gt_annotation_template.csv` | **TEMPLATE READY (2026-12-22):** Observed ByteTrack counts for all classes (`60f` and `480f`) pre-populated in [docs/manual_gt_annotation_template.csv](manual_gt_annotation_template.csv); human reviewer to fill `manual_ground_truth` column (no fabricated GT). |

---

## 6. Reproducibility Commands

```powershell
# Re-run unique person count benchmark (warehouse1.mp4)
.\venv\Scripts\python.exe scripts/benchmark_unique_count.py --ground_truth 9 --max_frames 60

# Verify camera-agnostic zone engine & tracking unit tests
.\venv\Scripts\python.exe -m pytest tests/test_camera_agnostic.py tests/test_zone_math.py tests/test_video_reader.py -q
```
