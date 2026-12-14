import logging
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.exceptions import NotFoundError
from app.core.tracing import trace_span
from app.models.computer_vision import Detection, ObstacleClassification, TrackingResult, ZoneConfig
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding
from app.models.users_sites import User
from app.services.classification_service import ClassificationService
from app.services.detection_service import DetectionService
from app.services.ocr_service import OCRService
from app.services.preprocessing_service import PreprocessingService
from app.services.storage_service import storage_service

logger = logging.getLogger("app.video")
settings = get_settings()

# Ensure <repo_root>/src is importable for ZoneEngine & VisualAnnotator
_SERVICE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SERVICE_DIR.parent.parent.parent
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)


class _SimpleIoUTracker:
    """Lightweight persistent IoU tracker for merged best_3.pt + best_2.pt detections."""

    def __init__(self, iou_threshold: float = 0.30, max_missed: int = 15):
        self.iou_threshold = iou_threshold
        self.max_missed = max_missed
        self.next_id = 1
        self.tracks: Dict[int, Dict[str, Any]] = {}

    def update(self, detections: List[Dict[str, Any]], frame_idx: int) -> List[Dict[str, Any]]:
        matched_track_ids = set()
        results: List[Dict[str, Any]] = []

        for det in detections:
            bbox = det["bbox"]
            cls_name = det["class_name"]
            best_tid = None
            best_iou = self.iou_threshold

            for tid, trk in self.tracks.items():
                if tid in matched_track_ids or trk["class_name"] != cls_name:
                    continue
                iou = DetectionService._calculate_iou(bbox, trk["bbox"])
                if iou >= best_iou:
                    best_iou = iou
                    best_tid = tid

            if best_tid is None:
                best_tid = self.next_id
                self.next_id += 1
                self.tracks[best_tid] = {
                    "track_id": best_tid,
                    "class_id": det["class_id"],
                    "class_name": cls_name,
                    "bbox": bbox,
                    "start_frame": frame_idx,
                    "end_frame": frame_idx,
                    "missed": 0,
                    "trajectory": [],
                }

            trk = self.tracks[best_tid]
            trk["bbox"] = bbox
            trk["end_frame"] = frame_idx
            trk["missed"] = 0
            cx = round((bbox[0] + bbox[2]) / 2.0, 1)
            cy = round((bbox[1] + bbox[3]) / 2.0, 1)
            trk["trajectory"].append([cx, cy, frame_idx])
            if len(trk["trajectory"]) > 120:
                trk["trajectory"] = trk["trajectory"][-120:]

            matched_track_ids.add(best_tid)
            results.append({
                "track_id": best_tid,
                "class_id": det["class_id"],
                "class_name": cls_name,
                "confidence": det["confidence"],
                "bbox": [int(round(v)) for v in bbox],
            })

        stale = []
        for tid, trk in self.tracks.items():
            if tid not in matched_track_ids:
                trk["missed"] += 1
                if trk["missed"] > self.max_missed:
                    stale.append(tid)
        for tid in stale:
            del self.tracks[tid]

        return results


class VideoService:
    """
    Processes uploaded videos end-to-end:
    1. Detection (ONLY best_3.pt + best_2.pt with NMS) + persistent tracking + ZoneEngine analysis
    2. Saves annotated video to local storage + MinIO + Neon (media.annotated_path)
    3. Captures violation/alert evidence snapshots -> uploads to MinIO
    4. Runs OCR extraction + English translation on all evidence snapshots -> Neon 5 OCR tables
    """

    @staticmethod
    def _build_zone_config_dict(
        zones: List[ZoneConfig],
        frame_width: int = 640,
        frame_height: int = 480,
    ) -> Dict[str, Any]:
        """Convert Neon ZoneConfig rows into the pixel-scaled dictionary format expected by ZoneEngine."""
        from app.services.zone_service import ZoneService

        zones_dict: Dict[str, Any] = {}
        lines_dict: Dict[str, Any] = {}

        for z in zones:
            if getattr(z, "is_active", True) is False:
                continue

            rules_cfg = z.rules_config if isinstance(z.rules_config, dict) else {}
            scaled_pts = ZoneService.scale_coordinates_to_pixels(
                z.coordinates, frame_width, frame_height, rules_cfg
            )
            clean_coords: List[List[int]] = [
                [int(round(pt[0])), int(round(pt[1]))] for pt in scaled_pts
            ]
            class_ids = ZoneService.class_names_to_ids(getattr(z, "applicable_classes", None))

            if z.zone_type == "counting_line" and len(clean_coords) >= 2:
                lines_dict[str(z.id)] = {
                    "line_id": str(z.id),
                    "name": z.name,
                    "coordinates": clean_coords[:2],
                    "count_classes": class_ids or [0, 11, 12],
                    "direction": rules_cfg.get("direction", "both"),
                }
            elif len(clean_coords) >= 3:
                default_dwell = 0.0 if rules_cfg.get("clear_required", True) else 2.0
                dwell_raw = rules_cfg.get(
                    "blockage_threshold_seconds",
                    rules_cfg.get("max_dwell_time_seconds", default_dwell),
                )
                zones_dict[str(z.id)] = {
                    "zone_id": str(z.id),
                    "zone_name": z.name,
                    "zone_type": rules_cfg.get("zone_type", "exclusion"),
                    "alert_severity": str(rules_cfg.get("alert_severity", "HIGH")).upper(),
                    "coordinates": clean_coords,
                    "prohibited_classes": class_ids or rules_cfg.get("prohibited_classes", [0, 11, 12, 14]),
                    "blockage_threshold_seconds": float(dwell_raw),
                    "description": f"Site zone: {z.name}",
                }

        return {
            "camera_id": "CAM-UPLOAD",
            "zones": zones_dict,
            "counting_lines": lines_dict,
            "dynamic_danger_zones": {
                "enabled": True,
                "machinery_classes": [11, 12, 14],
                "target_classes": [0],
                "danger_radius_px": 180.0,
                "warning_radius_px": 260.0,
                "alert_severity": "CRITICAL",
            },
        }

    @classmethod
    def process_video(
        cls,
        db: Session,
        media_id: uuid.UUID,
        current_user: User,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
        sample_stride: Optional[int] = None,
        max_ocr_snapshots: int = 5,
        progress_callback=None,
    ) -> Dict[str, Any]:
        """Run full video detection, tracking, zone analysis, evidence snapshots, and OCR."""
        import torch
        from annotator import VisualAnnotator
        from zone_engine import ZoneEngine
        active_settings = get_settings()
        if conf_threshold is None:
            conf_threshold = active_settings.YOLO_CONFIDENCE_THRESHOLD
        if iou_threshold is None:
            iou_threshold = active_settings.YOLO_IOU_THRESHOLD

        t0 = time.time()
        media = db.query(Media).filter(Media.id == media_id).first()
        if not media:
            raise NotFoundError(message=f"Media {media_id} not found.")

        inspection = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection {media.inspection_id} not found.")

        from app.services.job_service import JobService

        vid_job = None
        if not JobService.has_active_job():
            vid_job = JobService.start_job(
                db,
                job_type="cv_video_tracking",
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                user_id=media.uploaded_by or getattr(current_user, "id", None),
                stage="video_tracking_started",
                progress=5,
                result_payload={"media_id": str(media.id)},
            )
            inspection.job_id = str(vid_job.id)
            db.flush()

        try:
            return cls._execute_process_video(
                db=db,
                media=media,
                inspection=inspection,
                current_user=current_user,
                active_settings=active_settings,
                t0=t0,
                conf_threshold=conf_threshold,
                iou_threshold=iou_threshold,
                sample_stride=sample_stride,
                max_ocr_snapshots=max_ocr_snapshots,
                progress_callback=progress_callback,
                vid_job=vid_job,
            )
        except Exception as exc:
            if vid_job is not None:
                db.rollback()
                JobService.fail_job(
                    db,
                    vid_job,
                    error_message=str(exc),
                    stage="video_tracking_failed",
                    commit=True,
                )
            raise

    @classmethod
    def _execute_process_video(
        cls,
        *,
        db: Session,
        media: Media,
        inspection: Inspection,
        current_user: User,
        active_settings: Any,
        t0: float,
        conf_threshold: float,
        iou_threshold: float,
        sample_stride: Optional[int],
        max_ocr_snapshots: int,
        progress_callback=None,
        vid_job: Optional[Any] = None,
    ) -> Dict[str, Any]:
        import torch
        from annotator import VisualAnnotator
        from zone_engine import ZoneEngine

        abs_video_path = str(storage_service.get_absolute_path(media.path))
        storage_root = str(storage_service.base_dir)
        models = DetectionService.load_models()

        cap = cv2.VideoCapture(abs_video_path)
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open video file: {abs_video_path}")

        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        if fps <= 0 or fps > 120:
            fps = 25.0
        total_frames_est = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480)

        # Use centralized frame sampling rate (PREPROCESS_VIDEO_SAMPLE_FPS or explicit stride)
        use_cuda = torch.cuda.is_available()
        infer_imgsz = 640 if use_cuda else 480
        sample_plan = PreprocessingService.compute_video_sample_indices(
            total_frames=total_frames_est,
            source_fps=fps,
            sample_fps=settings.PREPROCESS_VIDEO_SAMPLE_FPS if sample_stride is None else None,
            sample_stride=sample_stride,
        )
        sampled_indices = set(sample_plan["indices"])
        snapshot_persist_step = max(1, len(sample_plan["indices"]) // 12)
        sampled_counter = 0

        video_dir = os.path.dirname(abs_video_path)
        annotated_video_name = f"annotated_{media.id}.mp4"
        annotated_video_abs = os.path.join(video_dir, annotated_video_name)
        evidence_dir = os.path.join(video_dir, f"ev_{str(media.id)[:8]}")
        os.makedirs(evidence_dir, exist_ok=True)

        def _write_snapshot(path: str, img_arr: np.ndarray) -> bool:
            ok, buf = cv2.imencode(".jpg", img_arr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                return False
            with open(path, "wb") as f_out:
                f_out.write(buf.tobytes())
            return True

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(annotated_video_abs, fourcc, fps, (width, height))

        from app.services.zone_service import ZoneService

        camera_id = media.metadata_json.get("camera_id") if isinstance(media.metadata_json, dict) else None
        site_zones = ZoneService.get_active_zones_for_evaluation(
            db, inspection.site_id, camera_id=camera_id
        )
        zone_engine = ZoneEngine(
            config_source=cls._build_zone_config_dict(
                site_zones, frame_width=width, frame_height=height
            )
        )
        tracker = _SimpleIoUTracker(
            iou_threshold=active_settings.VIDEO_TRACKER_IOU_THRESHOLD,
            max_missed=active_settings.VIDEO_TRACKER_MAX_MISSED,
        )

        # Clear any prior detections / tracking / classifications for idempotency
        db.query(Detection).filter(Detection.media_id == media.id).delete()
        db.query(TrackingResult).filter(TrackingResult.media_id == media.id).delete()
        db.query(ObstacleClassification).filter(ObstacleClassification.media_id == media.id).delete()

        all_tracks_history: Dict[int, Dict[str, Any]] = {}
        class_counts: Dict[str, int] = {}
        evidence_snapshots: List[Dict[str, Any]] = []
        captured_alert_sigs = set()
        captured_snapshot_frames = set()
        violations_list: List[Dict[str, Any]] = []
        sampled_detections_log: List[Dict[str, Any]] = []
        persisted_video_detections: List[Detection] = []
        frame_classifications_log: List[Dict[str, Any]] = []
        line_crossings_count = 0
        total_detections_count = 0

        last_tracked: List[Dict[str, Any]] = []
        last_violations: List[Dict[str, Any]] = []
        fallback_frame_path: Optional[str] = None
        frame_idx = 0

        _vid_cm = trace_span(
            "cv",
            "cv.yolo_video_inference",
            {"media_id": str(media.id), "sampled_frames": len(sampled_indices), "imgsz": infer_imgsz},
        )
        vid_span = _vid_cm.__enter__()
        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                timestamp = frame_idx / fps

                if frame_idx in sampled_indices and models:
                    sampled_counter += 1
                    raw_all: List[Dict[str, Any]] = []
                    std_frame = PreprocessingService.standardize_video_frame(frame)
                    sh, sw = std_frame.shape[:2]
                    scale_x = float(width) / float(sw) if sw else 1.0
                    scale_y = float(height) / float(sh) if sh else 1.0
                    active_name, active_model = next(iter(models.items()))

                    def _run_yolo_frame():
                        nonlocal models, active_name, active_model
                        try:
                            with torch.inference_mode():
                                return active_model(
                                    std_frame,
                                    conf=conf_threshold,
                                    iou=iou_threshold,
                                    imgsz=infer_imgsz,
                                    verbose=False,
                                )
                        except Exception as primary_exc:
                            logger.warning(f"Primary model '{active_name}' failed on frame {frame_idx} ({primary_exc}); switching to best_2.pt fallback.")
                            fb_models = DetectionService.get_fallback_models()
                            if fb_models:
                                models = fb_models
                                active_name, active_model = next(iter(models.items()))
                                with torch.inference_mode():
                                    return active_model(
                                        std_frame,
                                        conf=conf_threshold,
                                        iou=iou_threshold,
                                        imgsz=infer_imgsz,
                                        verbose=False,
                                    )
                            return []

                    with ThreadPoolExecutor(max_workers=2) as pool:
                        yolo_future = pool.submit(_run_yolo_frame)
                        cls_future = pool.submit(ClassificationService.classify_bgr_frame, std_frame)
                        results = yolo_future.result()
                        frame_cls = cls_future.result()

                    frame_classifications_log.append({
                        "frame_no": frame_idx,
                        "timestamp_sec": round(timestamp, 2),
                        **frame_cls,
                    })

                    if results and len(results) > 0:
                        for box in results[0].boxes:
                            xyxy = box.xyxy[0].tolist()
                            scaled_xyxy = [
                                round(xyxy[0] * scale_x, 1),
                                round(xyxy[1] * scale_y, 1),
                                round(xyxy[2] * scale_x, 1),
                                round(xyxy[3] * scale_y, 1),
                            ]
                            conf = float(box.conf[0].item())
                            cls_id = int(box.cls[0].item())
                            cname = active_model.names.get(cls_id, f"class_{cls_id}")
                            raw_all.append({
                                "bbox": scaled_xyxy,
                                "confidence": round(conf, 4),
                                "class_id": cls_id,
                                "class_name": cname,
                                "source_model": active_name,
                            })

                    tracked = tracker.update(raw_all, frame_idx)
                    last_tracked = tracked

                    for trk_obj in tracked:
                        tid = trk_obj["track_id"]
                        cname = trk_obj["class_name"]
                        class_counts[cname] = class_counts.get(cname, 0) + 1
                        total_detections_count += 1
                        sampled_detections_log.append({
                            "frame_no": frame_idx,
                            "timestamp_sec": round(timestamp, 2),
                            "track_id": tid,
                            "class_name": cname,
                            "confidence": trk_obj["confidence"],
                            "bbox": trk_obj["bbox"],
                        })

                        if tid in tracker.tracks:
                            all_tracks_history[tid] = dict(tracker.tracks[tid])

                        # Persist sampled detection row with matched ZoneEngine zone name
                        if sampled_counter % snapshot_persist_step == 0:
                            matched_zone_name = "Video Tracked Zone"
                            g_pt = zone_engine.get_ground_contact_point(trk_obj["bbox"])
                            for z_meta in zone_engine.zones.values():
                                if z_meta["polygon"].contains(g_pt):
                                    matched_zone_name = z_meta["name"]
                                    break
                            raw_bbox = trk_obj.get("bbox")
                            bbox_coords = (
                                [round(float(v), 2) for v in raw_bbox]
                                if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4
                                else None
                            )
                            det_ts = round(float(timestamp), 2)
                            resolved_vid_msg_id = DetectionService.resolve_chat_message_id(db, media)
                            det_meta = {
                                "source": "video_tracking",
                                "file_name": media.filename,
                                "class_id": trk_obj.get("class_id"),
                                "timestamp_sec": det_ts,
                                "frame_no": int(frame_idx),
                                "track_id": int(tid) if tid is not None else 0,
                                "zone_matched": matched_zone_name,
                            }
                            if bbox_coords is not None:
                                det_meta["bbox"] = bbox_coords
                            det_rec = Detection(
                                media_id=media.id,
                                site_id=media.site_id or inspection.site_id,
                                message_id=resolved_vid_msg_id,
                                user_id=media.uploaded_by or (inspection.user_id if inspection else (current_user.id if current_user else None)),
                                class_name=cname,
                                confidence=trk_obj["confidence"],
                                bounding_box=bbox_coords,
                                timestamp_seconds=det_ts,
                                zone=matched_zone_name,
                                frame_no=int(frame_idx),
                                track_id=int(tid) if tid is not None else 0,
                                model_version="yolo_best3_best2_ensemble",
                                metadata_json=det_meta,
                            )
                            db.add(det_rec)
                            persisted_video_detections.append(det_rec)

                    violations, crossings = zone_engine.evaluate_tracks(tracked, timestamp)
                    prox_alerts, _ = zone_engine.evaluate_dynamic_machinery_danger_zones(tracked, timestamp)
                    combined_alerts = list(violations) + [
                        {
                            "zone_id": "dynamic_machinery",
                            "zone_name": "Machinery Proximity Zone",
                            "track_id": a.get("person_id", 0),
                            "class_id": 0,
                            "class_name": "person",
                            "severity": a.get("severity", "CRITICAL"),
                            "dwell_time_seconds": 0.0,
                            "alert_type": "machinery_proximity",
                        }
                        for a in prox_alerts
                    ]
                    # Also flag fire / spill hazards in frame
                    for trk_obj in tracked:
                        if trk_obj["class_name"] in ("fire", "spill"):
                            combined_alerts.append({
                                "zone_id": f"hazard_{trk_obj['class_name']}",
                                "zone_name": "Active Hazard",
                                "track_id": trk_obj["track_id"],
                                "class_id": trk_obj["class_id"],
                                "class_name": trk_obj["class_name"],
                                "severity": "CRITICAL",
                                "dwell_time_seconds": 0.0,
                                "alert_type": f"{trk_obj['class_name']}_detected",
                            })

                    if frame_cls.get("available") and frame_cls.get("is_obstacle") and float(frame_cls.get("confidence", 0.0)) >= 0.65:
                        combined_alerts.append({
                            "zone_id": "resnet_obstacle",
                            "zone_name": "Obstacle Clearance Zone",
                            "track_id": 0,
                            "class_id": 13,
                            "class_name": "obstacle",
                            "severity": "HIGH",
                            "dwell_time_seconds": 0.0,
                            "alert_type": "obstacle_classified",
                        })

                    # Also flag PPE violations (person missing safety_helmet or safety_vest)
                    persons_in_frame = [t for t in tracked if t["class_name"] == "person"]
                    helmets_in_frame = [t for t in tracked if t["class_name"] == "safety_helmet"]
                    vests_in_frame = [t for t in tracked if t["class_name"] == "safety_vest"]
                    for p in persons_in_frame:
                        px1, py1, px2, py2 = p["bbox"]
                        pw = max(1, px2 - px1)
                        ph = max(1, py2 - py1)
                        head_top, head_bottom = py1 - 0.1 * ph, py1 + 0.35 * ph
                        has_h = any(
                            hx1 < px2 and hx2 > px1 and hy2 >= head_top and hy1 <= head_bottom
                            for h in helmets_in_frame
                            for hx1, hy1, hx2, hy2 in [h["bbox"]]
                        )
                        torso_top, torso_bottom = py1 + 0.15 * ph, py1 + 0.70 * ph
                        has_v = any(
                            vx1 < px2 and vx2 > px1 and vy2 >= torso_top and vy1 <= torso_bottom
                            for v in vests_in_frame
                            for vx1, vy1, vx2, vy2 in [v["bbox"]]
                        )
                        if not has_h:
                            combined_alerts.append({
                                "zone_id": "ppe_helmet",
                                "zone_name": "PPE Compliance (Missing Helmet)",
                                "track_id": p["track_id"],
                                "class_id": p["class_id"],
                                "class_name": "person",
                                "severity": "HIGH",
                                "dwell_time_seconds": 0.0,
                                "alert_type": "ppe_missing_helmet",
                            })
                        if not has_v:
                            combined_alerts.append({
                                "zone_id": "ppe_vest",
                                "zone_name": "PPE Compliance (Missing Vest)",
                                "track_id": p["track_id"],
                                "class_id": p["class_id"],
                                "class_name": "person",
                                "severity": "HIGH",
                                "dwell_time_seconds": 0.0,
                                "alert_type": "ppe_missing_vest",
                            })

                    last_violations = combined_alerts
                    line_crossings_count += len(crossings)

                active_viol_zones = {v["zone_id"] for v in last_violations if v.get("zone_id")}
                annotated_frame = frame.copy()
                annotated_frame = VisualAnnotator.draw_zones(annotated_frame, zone_engine.zones, active_viol_zones)
                annotated_frame = VisualAnnotator.draw_counting_lines(annotated_frame, zone_engine.counting_lines)
                annotated_frame = VisualAnnotator.draw_tracked_objects(annotated_frame, last_tracked, last_violations)
                annotated_frame = VisualAnnotator.draw_hud(
                    annotated_frame, frame_idx, timestamp, last_violations, len(last_tracked), zone_engine.counting_lines
                )

                # Save a fallback keyframe snapshot (first frame with detections or frame 0)
                if fallback_frame_path is None and (last_tracked or frame_idx == 0):
                    fb_path = os.path.join(evidence_dir, f"snap_f{frame_idx}.jpg")
                    if _write_snapshot(fb_path, annotated_frame):
                        fallback_frame_path = fb_path

                # Capture at most ONE evidence snapshot per unique frame with new alerts
                for viol in last_violations:
                    sig = f"{viol.get('zone_id')}_{viol.get('track_id')}_{viol.get('alert_type', 'zone')}"
                    if sig not in captured_alert_sigs:
                        captured_alert_sigs.add(sig)
                        violations_list.append(viol)
                        if frame_idx not in captured_snapshot_frames:
                            captured_snapshot_frames.add(frame_idx)
                            snap_name = f"f{frame_idx}_{len(evidence_snapshots) + 1}.jpg"
                            snap_abs = os.path.join(evidence_dir, snap_name)
                            if _write_snapshot(snap_abs, annotated_frame):
                                rel_snap = os.path.relpath(snap_abs, storage_root).replace("\\", "/")
                                storage_service.upload_local_file(snap_abs, rel_snap, content_type="image/jpeg")
                                evidence_snapshots.append({
                                    "path": snap_abs,
                                    "relative_path": rel_snap,
                                    "frame_no": frame_idx,
                                    "timestamp_sec": round(timestamp, 1),
                                    "alert": viol,
                                })

                writer.write(annotated_frame)
                frame_idx += 1
                if progress_callback and frame_idx % 25 == 0:
                    pct = min(75, 10 + int((frame_idx / total_frames_est) * 65))
                    progress_callback(pct, f"video_tracking_frame_{frame_idx}_of_{total_frames_est}")
        finally:
            cap.release()
            writer.release()
            if vid_span is not None:
                vid_span.set_attribute("frames_processed", frame_idx)
                vid_span.set_attribute("total_detections", total_detections_count)
                vid_span.set_attribute("violations_detected", len(violations_list))
            _vid_cm.__exit__(*sys.exc_info())

        # If no violation snapshots were triggered, use fallback annotated frame so OCR still inspects keyframe
        if not evidence_snapshots and fallback_frame_path and os.path.exists(fallback_frame_path):
            rel_fb = os.path.relpath(fallback_frame_path, storage_root).replace("\\", "/")
            storage_service.upload_local_file(fallback_frame_path, rel_fb, content_type="image/jpeg")
            evidence_snapshots.append({
                "path": fallback_frame_path,
                "relative_path": rel_fb,
                "frame_no": 0,
                "timestamp_sec": 0.0,
                "alert": {"zone_name": "Keyframe Evidence", "severity": "INFO"},
            })

        # Upload annotated video to MinIO & update Media in Neon
        rel_annotated_video = os.path.relpath(annotated_video_abs, storage_root).replace("\\", "/")
        media.annotated_path = rel_annotated_video
        media.is_annotated = True
        storage_service.upload_local_file(annotated_video_abs, rel_annotated_video, content_type="video/mp4")

        # Persist TrackingResult rows in Neon
        for tid, trk in all_tracks_history.items():
            dwell_s = round((trk["end_frame"] - trk["start_frame"]) / fps, 2)
            db.add(
                TrackingResult(
                    media_id=media.id,
                    track_id=tid,
                    class_name=trk["class_name"],
                    start_frame=trk["start_frame"],
                    end_frame=trk["end_frame"],
                    dwell_time_seconds=dwell_s,
                    trajectory=trk["trajectory"],
                    counting_line_crossed=line_crossings_count > 0,
                )
            )

        # Persist Finding rows for video violations/alerts
        if violations_list:
            rule_video = DetectionService._get_or_create_rule(
                db, "Video Zone & Proximity Safety", "clear_zone", "Site Safety Manual Sec 5.3", "high"
            )
            for v in violations_list[:10]:
                db.add(
                    Finding(
                        inspection_id=inspection.id,
                        site_id=inspection.site_id,
                        rule_id=rule_video.id,
                        media_id=media.id,
                        status="fail",
                        severity=str(v.get("severity", "high")).lower(),
                        reasoning=f"Video alert in {v.get('zone_name', 'Site Zone')} (Track {v.get('track_id')}, class={v.get('class_name')}).",
                        evidence_ids=[s["relative_path"] for s in evidence_snapshots] or [str(media.id)],
                    )
                )

        # Run OCR + English translation on up to max_ocr_snapshots representative evidence snapshots -> JSON + 5 Neon OCR tables
        ocr_reports: List[Dict[str, Any]] = []
        ocr_targets = evidence_snapshots[:max_ocr_snapshots]
        for s_idx, snap in enumerate(ocr_targets, start=1):
            if progress_callback:
                pct = 75 + int((s_idx / max(1, len(ocr_targets))) * 22)
                progress_callback(min(97, pct), f"ocr_snapshot_{s_idx}_of_{len(ocr_targets)}")
            try:
                ocr_res = OCRService.process_annotated_image(
                    db=db,
                    media=media,
                    annotated_image_path=snap["path"],
                    site_id=str(inspection.site_id),
                )
                ocr_reports.append({
                    "report_id": ocr_res.get("report_id"),
                    "snapshot_path": snap["relative_path"],
                    "json_path": ocr_res.get("json_path"),
                    "full_text": ocr_res.get("full_text", ""),
                    "translated_text": ocr_res.get("translated_text"),
                    "is_translated": ocr_res.get("is_translated", False),
                    "entities_count": ocr_res.get("entities_count", 0),
                })
            except Exception as ocr_exc:
                logger.warning(f"OCR failed on video snapshot {snap['path']}: {ocr_exc}")

        # Save BOTH video detection JSON and video classification JSON, then persist classifications to Neon
        detection_json_path = ClassificationService.save_json_artifact(
            payload={
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "site_id": str(media.site_id or inspection.site_id),
                "model_version": "yolo_best3_best2_ensemble",
                "frames_processed": frame_idx,
                "sampled_frames_count": len(sampled_indices),
                "total_detections": total_detections_count,
                "class_counts": class_counts,
                "detections": sampled_detections_log,
            },
            output_dir=video_dir,
            filename=f"video_detections_{media.id}.json",
        )

        obstacle_frames = [fc for fc in frame_classifications_log if fc.get("is_obstacle")]
        total_cls_frames = len(frame_classifications_log)
        avg_obs_prob = round(
            sum(float((fc.get("probabilities") or {}).get("obstacles", 0.0)) for fc in frame_classifications_log)
            / max(1, total_cls_frames),
            4,
        ) if total_cls_frames else 0.0
        avg_no_obs_prob = round(max(0.0, 1.0 - avg_obs_prob), 4) if total_cls_frames else 0.0
        video_is_obstacle = len(obstacle_frames) > 0
        video_pred_class = "obstacles" if video_is_obstacle else "no_obstacles"
        video_cls_conf = (
            round(max(float(fc.get("confidence", 0.0)) for fc in obstacle_frames), 4)
            if obstacle_frames
            else (round(max(float(fc.get("confidence", 0.0)) for fc in frame_classifications_log), 4) if frame_classifications_log else 0.0)
        )
        video_cls_summary: Dict[str, Any] = {
            "available": any(fc.get("available") for fc in frame_classifications_log),
            "predicted_class": video_pred_class,
            "is_obstacle": video_is_obstacle,
            "confidence": video_cls_conf,
            "probabilities": {"no_obstacles": avg_no_obs_prob, "obstacles": avg_obs_prob},
            "model_version": "resnet50_obstacle_v1",
            "total_frames_classified": total_cls_frames,
            "obstacle_frames_count": len(obstacle_frames),
        }
        classification_json_path = ClassificationService.save_json_artifact(
            payload={
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "site_id": str(media.site_id or inspection.site_id),
                **video_cls_summary,
                "frame_predictions": frame_classifications_log,
            },
            output_dir=video_dir,
            filename=f"video_classification_{media.id}.json",
        )
        video_cls_summary["json_path"] = classification_json_path

        for fc in frame_classifications_log:
            ClassificationService.persist_classification_record(
                db=db,
                media=media,
                classification=fc,
                json_path=classification_json_path,
                site_id=media.site_id or inspection.site_id,
                frame_no=int(fc.get("frame_no", 0)),
                metadata_extra={"timestamp_sec": fc.get("timestamp_sec")},
                clear_existing=False,
                commit=False,
            )

        video_single_summary = DetectionService.build_detection_summary(
            persisted_video_detections,
            obstacle_classification=video_cls_summary,
            violations_count=len(violations_list),
            is_video=True,
            frames_processed=frame_idx,
            tracks_count=len(all_tracks_history),
        )

        meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
        meta["evidence_snapshots"] = [s["relative_path"] for s in evidence_snapshots]
        meta["ocr_report_ids"] = [r["report_id"] for r in ocr_reports if r.get("report_id")]
        meta["detection_summary_text"] = video_single_summary
        meta["detection_json_path"] = detection_json_path
        meta["classification_json_path"] = classification_json_path
        meta["obstacle_classification"] = video_cls_summary
        media.metadata_json = meta

        for det_rec in persisted_video_detections:
            det_rec.summary = video_single_summary
            det_meta = dict(det_rec.metadata_json) if isinstance(det_rec.metadata_json, dict) else {}
            if detection_json_path:
                det_meta["detection_json_path"] = detection_json_path
            if classification_json_path:
                det_meta["classification_json_path"] = classification_json_path
            det_rec.metadata_json = det_meta

        from app.services.inspection_service import InspectionService
        from app.services.job_service import JobService

        InspectionService.recompute_pass_rate(db, inspection, default_clean_rate=100.0)
        inspection.status = "completed"
        JobService.complete_job(
            db,
            vid_job,
            result_payload={
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "frames_processed": frame_idx,
                "unique_tracks": len(all_tracks_history),
                "total_detections": total_detections_count,
                "violations_detected": len(violations_list),
            },
            stage="video_tracking_completed",
            commit=False,
        )
        db.commit()
        db.refresh(media)

        try:
            from app.services.notification_service import NotificationService

            NotificationService.notify_inspection_completed(
                db, inspection, actor=current_user
            )
        except Exception:
            pass

        severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
        violation_snapshots = [
            s for s in evidence_snapshots
            if str((s.get("alert") or {}).get("severity", "INFO")).upper() != "INFO"
        ]
        violation_snapshots_sorted = sorted(
            violation_snapshots,
            key=lambda s: (
                severity_rank.get(str((s.get("alert") or {}).get("severity", "HIGH")).upper(), 3),
                s.get("frame_no", 0),
            ),
        )
        top_violation_snapshots = [
            {
                "relative_path": s["relative_path"],
                "frame_no": s.get("frame_no", 0),
                "timestamp_sec": s.get("timestamp_sec", 0.0),
                "alert": s.get("alert", {}),
            }
            for s in violation_snapshots_sorted[:3]
        ]

        elapsed_ms = round((time.time() - t0) * 1000.0, 2)
        return {
            "media_id": str(media.id),
            "filename": media.filename,
            "media_type": "video",
            "annotated_path": media.annotated_path,
            "annotated_media_url": f"{settings.API_V1_PREFIX}/media/{media.id}/annotated",
            "frames_processed": frame_idx,
            "sampled_frames_count": len(sampled_indices),
            "configured_sample_fps": sample_plan["sample_fps"],
            "unique_tracks": len(all_tracks_history),
            "total_detections": total_detections_count,
            "class_counts": class_counts,
            "violations_detected": len(violations_list),
            "evidence_snapshots_count": len(evidence_snapshots),
            "evidence_snapshots": [s["relative_path"] for s in evidence_snapshots],
            "top_violation_snapshots": top_violation_snapshots,
            "ocr_reports_count": len(ocr_reports),
            "ocr_reports": ocr_reports,
            "obstacle_classification": video_cls_summary,
            "detection_json_path": detection_json_path,
            "classification_json_path": classification_json_path,
            "processing_time_ms": elapsed_ms,
            "job_id": str(vid_job.id) if vid_job is not None else inspection.job_id,
        }
