import ctypes
import gc
import logging
import math
import os
import shutil
import subprocess
import sys
import threading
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
from app.core.tracing import log_flow_step, trace_span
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

_BROWSER_PLAYABLE_MP4_FOURCCS = {"avc1", "h264", "x264", "avc3", "hev1", "hvc1"}
_TRANSCODE_LOCKS: Dict[str, threading.Lock] = {}
_TRANSCODE_LOCKS_GUARD = threading.Lock()

# Ensure <repo_root>/src is importable for ZoneEngine & VisualAnnotator
_SERVICE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SERVICE_DIR.parent.parent.parent
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)


def _resolve_ffmpeg_exe() -> Optional[str]:
    """Return path to an ffmpeg executable via imageio-ffmpeg or system PATH."""
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


class _FFmpegH264VideoWriter:
    """Drop-in cv2.VideoWriter replacement that encodes browser-playable H.264 MP4 via ffmpeg."""

    def __init__(self, output_path: str, fps: float, width: int, height: int, ffmpeg_exe: str) -> None:
        self._output_path = str(output_path)
        self._width = max(2, int(width))
        self._height = max(2, int(height))
        safe_fps = float(fps) if (math.isfinite(fps) and fps > 0.0) else 25.0
        cmd = [
            ffmpeg_exe,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{self._width}x{self._height}",
            "-r",
            f"{safe_fps:.6f}",
            "-i",
            "-",
            "-an",
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            "-movflags",
            "+faststart",
            self._output_path,
        ]
        self._proc: Optional[subprocess.Popen] = None
        self._closed = False
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except Exception as exc:
            logger.warning(f"Failed to launch ffmpeg H.264 writer ({ffmpeg_exe}): {exc}")
            self._proc = None

    def isOpened(self) -> bool:
        return (
            not self._closed
            and self._proc is not None
            and self._proc.poll() is None
            and self._proc.stdin is not None
        )

    def write(self, frame: np.ndarray) -> None:
        if not self.isOpened() or frame is None:
            return
        arr = frame
        if arr.shape[1] != self._width or arr.shape[0] != self._height:
            arr = cv2.resize(arr, (self._width, self._height))
        if arr.ndim == 2:
            arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        arr = np.ascontiguousarray(arr)
        try:
            assert self._proc is not None and self._proc.stdin is not None
            self._proc.stdin.write(arr.tobytes())
        except (BrokenPipeError, OSError):
            pass

    def release(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            _, stderr_bytes = proc.communicate(timeout=60)
            if proc.returncode not in (0, None):
                err_msg = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
                logger.warning(
                    f"ffmpeg H.264 writer exited with code {proc.returncode} for {self._output_path}: {err_msg}"
                )
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
        except Exception:
            pass


class VideoProcessingError(RuntimeError):
    """Structured exception raised when video decoding, tracking, or timeout fails."""

    def __init__(
        self,
        reason: str,
        *,
        stage: str = "video_processing",
        frames_decoded: int = 0,
        sampled_frames: int = 0,
        dropped_frames: int = 0,
        elapsed_seconds: float = 0.0,
    ) -> None:
        self.reason = reason
        self.stage = stage
        self.frames_decoded = frames_decoded
        self.sampled_frames = sampled_frames
        self.dropped_frames = dropped_frames
        self.elapsed_seconds = round(float(elapsed_seconds), 3)
        super().__init__(f"[{stage}] {reason}")


class _SimpleIoUTracker:
    """Lightweight persistent IoU + centroid-fallback tracker for long-video sampled frames."""

    def __init__(self, iou_threshold: float = 0.30, max_missed: int = 15):
        self.iou_threshold = iou_threshold
        self.max_missed = max_missed
        self.next_id = 1
        self.tracks: Dict[int, Dict[str, Any]] = {}
        self.last_evicted_ids: List[int] = []

    @staticmethod
    def _is_valid_bbox(bbox: Any) -> bool:
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            return False
        return all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in bbox)

    @staticmethod
    def _bbox_center_and_diag(bbox: List[float]) -> Tuple[float, float, float]:
        w = max(0.0, float(bbox[2]) - float(bbox[0]))
        h = max(0.0, float(bbox[3]) - float(bbox[1]))
        cx = (float(bbox[0]) + float(bbox[2])) / 2.0
        cy = (float(bbox[1]) + float(bbox[3])) / 2.0
        diag = math.hypot(w, h)
        return cx, cy, diag

    def update(
        self,
        detections: List[Dict[str, Any]],
        frame_idx: int,
        timestamp: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        valid_dets = [d for d in detections if self._is_valid_bbox(d.get("bbox"))]
        matched_det_indices = set()
        matched_track_ids = set()
        det_to_tid: Dict[int, int] = {}

        # Pass 1: Optimal-order 1-to-1 IoU matching (highest IoU first)
        iou_candidates: List[Tuple[float, int, int]] = []
        for det_idx, det in enumerate(valid_dets):
            bbox = det["bbox"]
            cls_name = det["class_name"]
            for tid, trk in self.tracks.items():
                if trk["class_name"] != cls_name:
                    continue
                iou = DetectionService._calculate_iou(bbox, trk["bbox"])
                if iou >= self.iou_threshold:
                    iou_candidates.append((iou, det_idx, tid))

        iou_candidates.sort(key=lambda item: item[0], reverse=True)
        for _iou, det_idx, tid in iou_candidates:
            if det_idx in matched_det_indices or tid in matched_track_ids:
                continue
            matched_det_indices.add(det_idx)
            matched_track_ids.add(tid)
            det_to_tid[det_idx] = tid

        # Pass 2: Centroid-distance fallback for sparse/1fps sampling when objects move cleanly
        dist_candidates: List[Tuple[float, int, int]] = []
        for det_idx, det in enumerate(valid_dets):
            if det_idx in matched_det_indices:
                continue
            bbox = det["bbox"]
            cls_name = det["class_name"]
            dcx, dcy, ddiag = self._bbox_center_and_diag(bbox)
            for tid, trk in self.tracks.items():
                if tid in matched_track_ids or trk["class_name"] != cls_name:
                    continue
                tcx, tcy, tdiag = self._bbox_center_and_diag(trk["bbox"])
                max_dist = max(ddiag, tdiag) * 1.25
                if max_dist <= 0.0:
                    continue
                dist = math.hypot(dcx - tcx, dcy - tcy)
                if dist <= max_dist:
                    dist_candidates.append((dist, det_idx, tid))

        dist_candidates.sort(key=lambda item: item[0])
        for _dist, det_idx, tid in dist_candidates:
            if det_idx in matched_det_indices or tid in matched_track_ids:
                continue
            matched_det_indices.add(det_idx)
            matched_track_ids.add(tid)
            det_to_tid[det_idx] = tid

        results: List[Dict[str, Any]] = []
        ts_val = round(float(timestamp), 3) if timestamp is not None else None
        for det_idx, det in enumerate(valid_dets):
            bbox = det["bbox"]
            cls_name = det["class_name"]
            best_tid = det_to_tid.get(det_idx)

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
                    "start_timestamp_sec": ts_val,
                    "end_timestamp_sec": ts_val,
                    "hits": 0,
                    "missed": 0,
                    "trajectory": [],
                }

            trk = self.tracks[best_tid]
            trk["bbox"] = bbox
            trk["end_frame"] = frame_idx
            if ts_val is not None:
                trk["end_timestamp_sec"] = ts_val
            trk["hits"] = trk.get("hits", 0) + 1
            trk["missed"] = 0
            cx = round((bbox[0] + bbox[2]) / 2.0, 1)
            cy = round((bbox[1] + bbox[3]) / 2.0, 1)
            trk["trajectory"].append([cx, cy, frame_idx])
            if len(trk["trajectory"]) > 120:
                trk["trajectory"] = trk["trajectory"][-120:]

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
        self.last_evicted_ids = stale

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

    @staticmethod
    def _trim_process_memory() -> None:
        """Run Python GC and ask glibc to return freed heap pages to the OS."""
        gc.collect()
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass

    @staticmethod
    def _open_video_writer(output_path: str, fps: float, width: int, height: int) -> Any:
        """Open an MP4/AVI VideoWriter preferring browser-playable H.264 codecs before legacy fallbacks."""
        h264_candidates: List[Tuple[Optional[int], str]] = []
        if os.name == "nt" and hasattr(cv2, "CAP_MSMF"):
            # Windows Media Foundation writes standard Constrained Baseline H.264 (avc1) without OpenH264 DLL issues
            h264_candidates.extend([(cv2.CAP_MSMF, "avc1"), (cv2.CAP_MSMF, "H264")])
        for codec in ("avc1", "H264", "X264", "h264"):
            h264_candidates.append((None, codec))

        for api_preference, codec in h264_candidates:
            fourcc = cv2.VideoWriter_fourcc(*codec)
            writer = (
                cv2.VideoWriter(output_path, api_preference, fourcc, fps, (width, height))
                if api_preference is not None
                else cv2.VideoWriter(output_path, fourcc, fps, (width, height))
            )
            if writer.isOpened():
                return writer
            writer.release()

        # Cross-platform H.264 fallback via ffmpeg/libx264 (works on headless OpenCV, Windows, Linux, Docker)
        ffmpeg_exe = _resolve_ffmpeg_exe()
        if ffmpeg_exe:
            ff_writer = _FFmpegH264VideoWriter(output_path, fps, width, height, ffmpeg_exe)
            if ff_writer.isOpened():
                return ff_writer
            ff_writer.release()

        for codec in ("mp4v", "XVID"):
            fourcc = cv2.VideoWriter_fourcc(*codec)
            writer = cv2.VideoWriter(output_path, fourcc, fps, (width, height))
            if writer.isOpened():
                return writer
            writer.release()

        raise VideoProcessingError(
            f"Unable to initialize VideoWriter for {output_path} ({width}x{height} @ {fps:.2f}fps).",
            stage="video_writer_init",
        )

    @staticmethod
    def _decode_fourcc_str(raw_fourcc: float) -> str:
        """Decode OpenCV CAP_PROP_FOURCC integer into a 4-character codec tag."""
        val = int(raw_fourcc or 0)
        if val <= 0:
            return ""
        return "".join(chr((val >> (8 * idx)) & 0xFF) for idx in range(4)).strip("\x00 ")

    @classmethod
    def _get_transcode_lock(cls, path_key: str) -> threading.Lock:
        with _TRANSCODE_LOCKS_GUARD:
            lock = _TRANSCODE_LOCKS.get(path_key)
            if lock is None:
                lock = threading.Lock()
                _TRANSCODE_LOCKS[path_key] = lock
            return lock

    @classmethod
    def ensure_browser_playable_mp4(
        cls,
        video_path: Path | str,
        relative_path: Optional[str] = None,
    ) -> bool:
        """
        Ensure an existing MP4 file uses a browser-decodable H.264 codec (avc1/h264).
        Transcodes legacy MPEG-4 Part 2 (mp4v/FMP4) annotated videos once in place and
        syncs the updated file back to MinIO when configured. Returns True if transcoded.
        """
        abs_path = Path(video_path).resolve()
        if not abs_path.exists() or abs_path.suffix.lower() != ".mp4":
            return False

        with cls._get_transcode_lock(str(abs_path)):
            cap = cv2.VideoCapture(str(abs_path))
            if not cap.isOpened():
                cap.release()
                return False

            try:
                fourcc_tag = cls._decode_fourcc_str(cap.get(cv2.CAP_PROP_FOURCC))
                if fourcc_tag.lower() in _BROWSER_PLAYABLE_MP4_FOURCCS:
                    return False

                fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
                if not math.isfinite(fps) or fps <= 0.0:
                    fps = 24.0
                width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                if width <= 0 or height <= 0:
                    ok_first, first_frame = cap.read()
                    if not ok_first or first_frame is None:
                        return False
                    height, width = first_frame.shape[:2]
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

                tmp_path = abs_path.with_name(f".{abs_path.stem}.h264_tmp.mp4")
                writer: Optional[cv2.VideoWriter] = None
                frames_written = 0
                try:
                    writer = cls._open_video_writer(str(tmp_path), fps, width, height)
                    while True:
                        ok_frame, frame = cap.read()
                        if not ok_frame or frame is None:
                            break
                        writer.write(frame)
                        frames_written += 1
                finally:
                    if writer is not None:
                        writer.release()
                    cap.release()

                if frames_written == 0 or not tmp_path.exists() or tmp_path.stat().st_size == 0:
                    if tmp_path.exists():
                        tmp_path.unlink()
                    return False

                verify_cap = cv2.VideoCapture(str(tmp_path))
                out_fourcc = ""
                if verify_cap.isOpened():
                    out_fourcc = cls._decode_fourcc_str(verify_cap.get(cv2.CAP_PROP_FOURCC))
                verify_cap.release()

                if out_fourcc.lower() not in _BROWSER_PLAYABLE_MP4_FOURCCS:
                    tmp_path.unlink(missing_ok=True)
                    logger.warning(
                        f"Skipping in-place transcode for {abs_path.name}: output codec '{out_fourcc}' is not H.264."
                    )
                    return False

                os.replace(tmp_path, abs_path)
                if relative_path:
                    storage_service.upload_local_file(abs_path, relative_path, content_type="video/mp4")
                logger.info(
                    f"Transcoded legacy annotated video '{abs_path.name}' from '{fourcc_tag or 'unknown'}' "
                    f"to '{out_fourcc}' ({frames_written} frames)."
                )
                return True
            except Exception as exc:
                logger.warning(f"Failed to transcode legacy annotated video '{abs_path}': {exc}")
                return False
            finally:
                try:
                    cap.release()
                except Exception:
                    pass
                tmp_cleanup = abs_path.with_name(f".{abs_path.stem}.h264_tmp.mp4")
                if tmp_cleanup.exists():
                    try:
                        tmp_cleanup.unlink()
                    except Exception:
                        pass

    @staticmethod
    def _persist_failure_state(
        db: Session,
        media: Media,
        inspection: Inspection,
        err: VideoProcessingError,
    ) -> None:
        """Safely persist failure metadata and reason on Media and Inspection without masking the exception."""
        try:
            db.rollback()
            m = db.query(Media).filter(Media.id == media.id).first()
            insp = db.query(Inspection).filter(Inspection.id == inspection.id).first()
            if m is not None:
                meta = dict(m.metadata_json) if isinstance(m.metadata_json, dict) else {}
                meta["video_processing"] = {
                    "status": "failed",
                    "failure_stage": err.stage,
                    "failure_reason": err.reason,
                    "frames_processed": err.frames_decoded,
                    "sampled_frames_count": err.sampled_frames,
                    "dropped_frames_count": err.dropped_frames,
                    "elapsed_seconds": err.elapsed_seconds,
                }
                m.metadata_json = meta
            if insp is not None:
                insp.status = "failed"
            db.commit()
        except Exception as persist_exc:
            logger.warning(f"Failed to persist video failure state for media {media.id}: {persist_exc}")
            try:
                db.rollback()
            except Exception:
                pass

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
        timeout_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Run full video detection, tracking, zone analysis, evidence snapshots, and OCR."""
        active_settings = get_settings()
        if conf_threshold is None:
            conf_threshold = active_settings.YOLO_CONFIDENCE_THRESHOLD
        if iou_threshold is None:
            iou_threshold = active_settings.YOLO_IOU_THRESHOLD
        effective_timeout = float(
            timeout_seconds
            if timeout_seconds is not None
            else getattr(active_settings, "VIDEO_PROCESSING_TIMEOUT_SECONDS", 600.0)
        )
        max_consec_errors = int(getattr(active_settings, "VIDEO_MAX_CONSECUTIVE_DECODE_ERRORS", 30))
        max_decode_err_ratio = float(getattr(active_settings, "VIDEO_MAX_DECODE_ERROR_RATIO", 0.25))
        cleanup_interval = int(getattr(active_settings, "VIDEO_MEMORY_CLEANUP_INTERVAL_FRAMES", 50))
        progress_interval = int(getattr(active_settings, "VIDEO_PROGRESS_INTERVAL_FRAMES", 25))

        t0 = time.time()
        loop_t0 = time.monotonic()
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

        log_flow_step(
            "VIDEO",
            "starting video processing pipeline",
            media_id=str(media.id),
            inspection_id=str(inspection.id),
            conf=conf_threshold,
            iou=iou_threshold,
            timeout_s=effective_timeout,
        )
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
                loop_t0=loop_t0,
                effective_timeout=effective_timeout,
                max_consec_errors=max_consec_errors,
                max_decode_err_ratio=max_decode_err_ratio,
                cleanup_interval=cleanup_interval,
                progress_interval=progress_interval,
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

    @staticmethod
    def _persist_tracking_results(
        db,
        *,
        media: Media,
        inspection: Inspection,
        tracks: Dict[int, Dict[str, Any]],
        fps: float,
        line_crossings_count: int,
    ) -> None:
        """Persist track summaries with the authoritative media/inspection site."""
        site_id = media.site_id or inspection.site_id
        for track_id, track in tracks.items():
            dwell_seconds = round((track["end_frame"] - track["start_frame"]) / fps, 2)
            db.add(
                TrackingResult(
                    media_id=media.id,
                    site_id=site_id,
                    track_id=track_id,
                    class_name=track["class_name"],
                    start_frame=track["start_frame"],
                    end_frame=track["end_frame"],
                    dwell_time_seconds=dwell_seconds,
                    trajectory=track["trajectory"],
                    counting_line_crossed=line_crossings_count > 0,
                )
            )

    @staticmethod
    def _is_valid_frame(ret: Any, frame: Any) -> bool:
        """Return True when OpenCV decoded a non-empty 2D/3D frame array."""
        return bool(
            ret
            and frame is not None
            and isinstance(frame, np.ndarray)
            and frame.size > 0
            and frame.ndim >= 2
            and frame.shape[0] > 0
            and frame.shape[1] > 0
        )

    @classmethod
    def _try_recover_decode_stream(
        cls,
        cap: Any,
        frame_idx: int,
        raw_frame_count: int,
        fps: float,
    ) -> Tuple[bool, int, Any]:
        """
        Attempt to seek past a mid-stream corrupt GOP/keyframe gap.
        Returns (recovered, new_frame_idx, decoded_frame).
        """
        if not hasattr(cap, "set") or raw_frame_count <= 0 or frame_idx >= raw_frame_count - 1:
            return False, frame_idx, None

        step_short = max(30, int(round(fps))) if fps > 0 else 30
        step_long = max(150, int(round(fps * 5))) if fps > 0 else 150
        candidates = []
        for step in (step_short, step_long):
            probe = min(raw_frame_count - 1, frame_idx + step)
            if probe > frame_idx and probe not in candidates:
                candidates.append(probe)

        for probe_idx in candidates:
            try:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(probe_idx))
                ret, frame = cap.read()
                if not cls._is_valid_frame(ret, frame):
                    continue
                actual_pos = None
                if hasattr(cap, "get"):
                    try:
                        pos_val = float(cap.get(cv2.CAP_PROP_POS_FRAMES))
                        if math.isfinite(pos_val) and pos_val > 0:
                            actual_pos = int(round(pos_val))
                    except Exception:
                        actual_pos = None
                # Guard against truncated/EOF streams where FFmpeg silently clamps seeks
                # back to the last readable frame instead of advancing past frame_idx.
                if actual_pos is not None and actual_pos <= frame_idx:
                    continue
                resolved_idx = (actual_pos - 1) if (actual_pos is not None and actual_pos > frame_idx) else probe_idx
                return True, resolved_idx, frame
            except Exception:
                continue
        return False, frame_idx, None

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
        loop_t0: Optional[float] = None,
        effective_timeout: float = 600.0,
        max_consec_errors: int = 30,
        max_decode_err_ratio: float = 0.25,
        cleanup_interval: int = 50,
        progress_interval: int = 25,
    ) -> Dict[str, Any]:
        import torch
        from annotator import VisualAnnotator
        from zone_engine import ZoneEngine

        if loop_t0 is None:
            loop_t0 = time.monotonic()

        abs_video_path = str(storage_service.get_absolute_path(media.path))
        storage_root = str(storage_service.base_dir)
        models = DetectionService.load_models()

        cap = cv2.VideoCapture(abs_video_path)
        if not cap.isOpened():
            err = VideoProcessingError(
                f"Cannot open video file: {abs_video_path}",
                stage="video_open",
            )
            cls._persist_failure_state(db, media, inspection, err)
            raise err

        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        fps = raw_fps if (math.isfinite(raw_fps) and 0.0 < raw_fps <= 120.0) else 25.0
        raw_frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        total_frames_est = max(1, raw_frame_count)
        width = max(1, int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640))
        height = max(1, int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 480))

        # Use centralized frame sampling rate (PREPROCESS_VIDEO_SAMPLE_FPS or explicit stride)
        from app.core.torch_device import is_cuda_runtime_error, is_cuda_usable

        use_cuda = is_cuda_usable()
        if not use_cuda:
            try:
                torch.set_num_threads(min(6, max(4, (os.cpu_count() or 4) - 1)))
            except Exception:
                pass
        infer_device = "cuda" if use_cuda else "cpu"
        infer_imgsz = 640
        infer_batch_size = 4
        duration_est = total_frames_est / fps if fps > 0 else 0.0
        if sample_stride is None:
            base_sample_fps = float(active_settings.PREPROCESS_VIDEO_SAMPLE_FPS or 1.0)
            if duration_est > 300.0:
                effective_cfg_fps = min(base_sample_fps, 0.35)
                adaptive_max_samples: Optional[int] = 120
            elif duration_est >= 240.0:
                effective_cfg_fps = min(base_sample_fps, 0.5)
                adaptive_max_samples = 150
            else:
                effective_cfg_fps = base_sample_fps
                adaptive_max_samples = None
        else:
            effective_cfg_fps = None
            adaptive_max_samples = None

        sample_plan = PreprocessingService.compute_video_sample_indices(
            total_frames=total_frames_est,
            source_fps=fps,
            sample_fps=effective_cfg_fps,
            sample_stride=sample_stride,
            max_samples=adaptive_max_samples,
        )
        sampled_indices = set(sample_plan["indices"])
        effective_sample_fps = float(sample_plan["sample_fps"] or 1.0)
        fallback_step_frames = (
            int(sample_stride)
            if (sample_stride is not None and int(sample_stride) >= 1)
            else max(1, int(round(fps / effective_sample_fps)))
        )
        snapshot_persist_step = max(1, len(sample_plan["indices"]) // 12)
        cls_sample_step = 3 if len(sample_plan["indices"]) > 30 else 1
        max_evidence_snapshots = 20
        effective_progress_interval = max(int(progress_interval or 25), total_frames_est // 12)
        last_reported_pct = -1
        sampled_counter = 0
        resolved_vid_msg_id = DetectionService.resolve_chat_message_id(db, media)
        can_grab = hasattr(cap, "grab") and hasattr(cap, "retrieve")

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

        writer_fps = max(1.0, effective_sample_fps)
        try:
            writer = cls._open_video_writer(annotated_video_abs, writer_fps, width, height)
        except VideoProcessingError as writer_err:
            cap.release()
            cls._persist_failure_state(db, media, inspection, writer_err)
            raise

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
        unique_person_ids = set()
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
        sampled_timestamps: List[float] = []
        sampled_frames_log: List[Dict[str, Any]] = []
        frame_idx = 0
        frames_decoded = 0
        dropped_frames_count = 0
        consecutive_decode_errors = 0
        resync_sample_pending = False
        end_of_stream_reached = False

        if progress_callback:
            progress_callback(5, "video_decoding_started")

        _vid_cm = trace_span(
            "cv",
            "cv.yolo_video_inference",
            {"media_id": str(media.id), "sampled_frames": len(sampled_indices), "imgsz": infer_imgsz},
        )
        vid_span = _vid_cm.__enter__()
        inference_pool = ThreadPoolExecutor(max_workers=2)
        pending_batch: List[Dict[str, Any]] = []
        effective_cleanup_interval = max(int(cleanup_interval or 50), 250)

        def _run_yolo_batch(batch_imgs: List[np.ndarray]) -> List[Any]:
            nonlocal models, use_cuda, infer_device
            active_name, active_model = next(iter(models.items()))

            def _invoke(imgs: Any, dev: str) -> Any:
                with torch.inference_mode():
                    return active_model(
                        imgs,
                        conf=conf_threshold,
                        iou=iou_threshold,
                        imgsz=infer_imgsz,
                        device=dev,
                        half=dev != "cpu",
                        verbose=False,
                    )

            try:
                res = _invoke(batch_imgs if len(batch_imgs) > 1 else batch_imgs[0], infer_device)
            except Exception as primary_exc:
                if infer_device != "cpu" and is_cuda_runtime_error(primary_exc):
                    logger.warning(f"CUDA error during batch inference ({primary_exc}); switching video inference to CPU.")
                    use_cuda = False
                    infer_device = "cpu"
                    res = _invoke(batch_imgs if len(batch_imgs) > 1 else batch_imgs[0], "cpu")
                else:
                    logger.warning(f"Primary model '{active_name}' failed ({primary_exc}); switching to best_2.pt fallback.")
                    fb_models = DetectionService.get_fallback_models()
                    if not fb_models:
                        raise RuntimeError(f"Primary and fallback detection models failed: {primary_exc}") from primary_exc
                    models = fb_models
                    active_name, active_model = next(iter(models.items()))
                    res = _invoke(batch_imgs if len(batch_imgs) > 1 else batch_imgs[0], infer_device)

            if len(batch_imgs) > 1 and (not isinstance(res, (list, tuple)) or len(res) != len(batch_imgs)):
                return [_invoke(img, infer_device)[0] for img in batch_imgs]
            return list(res) if isinstance(res, (list, tuple)) else [res]

        def _flush_sampled_batch() -> None:
            nonlocal last_tracked, last_violations, fallback_frame_path
            nonlocal line_crossings_count, total_detections_count
            if not pending_batch:
                return
            batch_items = list(pending_batch)
            pending_batch.clear()

            batch_results: List[Any] = [None] * len(batch_items)
            batch_cls: List[Dict[str, Any]] = []
            if models:
                batch_imgs = [item["std_frame"] for item in batch_items]
                cls_indices = [
                    i for i, item in enumerate(batch_items)
                    if (item["sampled_no"] - 1) % cls_sample_step == 0
                ]
                default_cls = {"available": False, "is_obstacle": False, "confidence": 0.0}
                try:
                    if use_cuda:
                        yolo_future = inference_pool.submit(_run_yolo_batch, batch_imgs)
                        cls_futures = {
                            i: inference_pool.submit(ClassificationService.classify_bgr_frame, batch_imgs[i])
                            for i in cls_indices
                        }
                        batch_results = yolo_future.result()
                        batch_cls = [
                            cls_futures[i].result() if i in cls_futures else default_cls
                            for i in range(len(batch_items))
                        ]
                    else:
                        batch_results = _run_yolo_batch(batch_imgs)
                        batch_cls = [
                            ClassificationService.classify_bgr_frame(batch_imgs[i]) if i in cls_indices else default_cls
                            for i in range(len(batch_items))
                        ]
                except Exception as infer_exc:
                    first_item = batch_items[0]
                    log_flow_step(
                        "VIDEO",
                        "video batch inference failed",
                        level="error",
                        frame_idx=first_item["frame_idx"],
                        timestamp_s=round(first_item["timestamp"], 2),
                        frames_decoded=frames_decoded,
                        error=str(infer_exc),
                    )
                    raise VideoProcessingError(
                        f"Inference failed at frame {first_item['frame_idx']} ({first_item['timestamp']:.2f}s): {infer_exc}",
                        stage="inference",
                        frames_decoded=frames_decoded,
                        sampled_frames=sampled_counter,
                        dropped_frames=dropped_frames_count,
                        elapsed_seconds=time.monotonic() - loop_t0,
                    ) from infer_exc

            active_name, active_model = next(iter(models.items())) if models else ("none", None)
            for idx_in_batch, item in enumerate(batch_items):
                b_frame = item["frame"]
                b_std = item["std_frame"]
                b_fidx = item["frame_idx"]
                b_ts = item["timestamp"]
                b_sample_no = item["sampled_no"]
                sh, sw = b_std.shape[:2]
                scale_x = float(width) / float(sw) if sw else 1.0
                scale_y = float(height) / float(sh) if sh else 1.0

                if models:
                    raw_all: List[Dict[str, Any]] = []
                    frame_cls = batch_cls[idx_in_batch]
                    if frame_cls.get("available"):
                        frame_classifications_log.append({
                            "frame_no": b_fidx,
                            "timestamp_sec": round(b_ts, 2),
                            **frame_cls,
                        })

                    res_obj = batch_results[idx_in_batch]
                    if res_obj is not None and getattr(res_obj, "boxes", None) is not None:
                        for box in res_obj.boxes:
                            xyxy = box.xyxy[0].tolist()
                            scaled_xyxy = [
                                round(xyxy[0] * scale_x, 1),
                                round(xyxy[1] * scale_y, 1),
                                round(xyxy[2] * scale_x, 1),
                                round(xyxy[3] * scale_y, 1),
                            ]
                            conf = float(box.conf[0].item())
                            cls_id = int(box.cls[0].item())
                            cname = active_model.names.get(cls_id, f"class_{cls_id}") if active_model else f"class_{cls_id}"
                            raw_all.append({
                                "bbox": scaled_xyxy,
                                "confidence": round(conf, 4),
                                "class_id": cls_id,
                                "class_name": cname,
                                "source_model": active_name,
                            })

                    try:
                        tracked = tracker.update(raw_all, b_fidx, timestamp=b_ts)
                        zone_engine.evict_tracks(tracker.last_evicted_ids)
                        last_tracked = tracked
                    except Exception as trk_exc:
                        raise VideoProcessingError(
                            f"Tracker state update failed at frame {b_fidx} ({b_ts:.2f}s): {trk_exc}",
                            stage="tracking",
                            frames_decoded=frames_decoded,
                            sampled_frames=sampled_counter,
                            dropped_frames=dropped_frames_count,
                            elapsed_seconds=time.monotonic() - loop_t0,
                        ) from trk_exc

                    for trk_obj in tracked:
                        tid = trk_obj["track_id"]
                        cname = trk_obj["class_name"]
                        class_counts[cname] = class_counts.get(cname, 0) + 1
                        total_detections_count += 1
                        sampled_detections_log.append({
                            "frame_no": b_fidx,
                            "timestamp_sec": round(b_ts, 2),
                            "track_id": tid,
                            "class_name": cname,
                            "confidence": trk_obj["confidence"],
                            "bbox": trk_obj["bbox"],
                        })

                        if str(cname).strip().lower() == "person" or int(trk_obj.get("class_id", -1)) == 0:
                            unique_person_ids.add(int(tid))

                        if tid in tracker.tracks:
                            trk_snap = dict(tracker.tracks[tid])
                            trk_snap["trajectory"] = list(tracker.tracks[tid]["trajectory"])
                            all_tracks_history[tid] = trk_snap

                        if b_sample_no % snapshot_persist_step == 0 and float(trk_obj.get("confidence") or 0.0) >= float(conf_threshold):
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
                            det_ts = round(float(b_ts), 2)
                            vid_provenance = DetectionService.build_media_provenance(
                                media, site_id=media.site_id or inspection.site_id
                            )
                            det_meta = {
                                "source": "video_tracking",
                                "file_name": media.filename,
                                "class_id": trk_obj.get("class_id"),
                                "site_id": vid_provenance["site_id"],
                                "uploaded_by": vid_provenance["uploaded_by"],
                                "captured_at": vid_provenance["captured_at"],
                                "device_type": vid_provenance["device_type"],
                                "gps": vid_provenance["gps"],
                            }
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
                                frame_no=int(b_fidx),
                                track_id=int(tid) if tid is not None else 0,
                                model_version="yolo_best3_best2_ensemble",
                                metadata_json=det_meta,
                            )
                            db.add(det_rec)
                            persisted_video_detections.append(det_rec)

                    violations, crossings = zone_engine.evaluate_tracks(tracked, b_ts)
                    prox_alerts, _ = zone_engine.evaluate_dynamic_machinery_danger_zones(tracked, b_ts)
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

                    persons_in_frame = [t for t in tracked if t["class_name"] == "person"]
                    helmets_in_frame = [t for t in tracked if t["class_name"] == "safety_helmet"]
                    vests_in_frame = [t for t in tracked if t["class_name"] == "safety_vest"]
                    for p in persons_in_frame:
                        px1, py1, px2, py2 = p["bbox"]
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
                annotated_frame = b_frame if b_frame.shape[:2] == (height, width) else cv2.resize(b_frame, (width, height))
                annotated_frame = VisualAnnotator.draw_zones(annotated_frame, zone_engine.zones, active_viol_zones)
                annotated_frame = VisualAnnotator.draw_counting_lines(annotated_frame, zone_engine.counting_lines)
                annotated_frame = VisualAnnotator.draw_tracked_objects(annotated_frame, last_tracked, last_violations)
                annotated_frame = VisualAnnotator.draw_hud(
                    annotated_frame, b_fidx, b_ts, last_violations, len(last_tracked), zone_engine.counting_lines
                )

                if fallback_frame_path is None and (last_tracked or b_fidx == 0):
                    fb_path = os.path.join(evidence_dir, f"snap_f{b_fidx}.jpg")
                    if _write_snapshot(fb_path, annotated_frame):
                        fallback_frame_path = fb_path

                for viol in last_violations:
                    sig = f"{viol.get('zone_id')}_{viol.get('track_id')}_{viol.get('alert_type', 'zone')}"
                    if sig not in captured_alert_sigs:
                        captured_alert_sigs.add(sig)
                        violations_list.append(viol)
                        if b_fidx not in captured_snapshot_frames and len(evidence_snapshots) < max_evidence_snapshots:
                            captured_snapshot_frames.add(b_fidx)
                            snap_name = f"f{b_fidx}_{len(evidence_snapshots) + 1}.jpg"
                            snap_abs = os.path.join(evidence_dir, snap_name)
                            if _write_snapshot(snap_abs, annotated_frame):
                                rel_snap = os.path.relpath(snap_abs, storage_root).replace("\\", "/")
                                storage_service.upload_local_file(snap_abs, rel_snap, content_type="image/jpeg")
                                evidence_snapshots.append({
                                    "path": snap_abs,
                                    "relative_path": rel_snap,
                                    "frame_no": b_fidx,
                                    "timestamp_sec": round(b_ts, 1),
                                    "alert": viol,
                                })

                writer.write(annotated_frame)
                del annotated_frame

        try:
            while True:
                elapsed_s = time.monotonic() - loop_t0
                if effective_timeout > 0 and elapsed_s > effective_timeout:
                    raise VideoProcessingError(
                        f"Video processing timed out after {elapsed_s:.2f}s (limit {effective_timeout:.1f}s) at frame {frame_idx}.",
                        stage="timeout",
                        frames_decoded=frames_decoded,
                        sampled_frames=sampled_counter,
                        dropped_frames=dropped_frames_count,
                        elapsed_seconds=elapsed_s,
                    )

                is_planned_sample = (
                    (frame_idx in sampled_indices)
                    if frame_idx < total_frames_est
                    else (frame_idx % fallback_step_frames == 0)
                )
                should_sample = is_planned_sample or resync_sample_pending

                # Fast-skip unsampled frames using cap.grab() to avoid YUV->BGR decode & per-frame re-encode
                recovered_frame = None
                if not should_sample and can_grab:
                    grabbed = bool(cap.grab())
                    if grabbed:
                        consecutive_decode_errors = 0
                        frames_decoded += 1
                        frame_idx += 1
                        if frames_decoded % effective_cleanup_interval == 0:
                            db.flush()
                        if progress_callback and frame_idx % effective_progress_interval == 0:
                            effective_total = max(total_frames_est, frame_idx)
                            pct = min(75, 10 + int((frame_idx / effective_total) * 65))
                            if pct >= last_reported_pct + 5:
                                last_reported_pct = pct
                                progress_callback(pct, f"video_tracking_frame_{frame_idx}_of_{effective_total}")
                        continue
                    dropped_frames_count += 1
                    consecutive_decode_errors += 1
                else:
                    ret, frame = cap.read()
                    if not cls._is_valid_frame(ret, frame):
                        dropped_frames_count += 1
                        consecutive_decode_errors += 1
                        if is_planned_sample:
                            resync_sample_pending = True
                    else:
                        recovered_frame = frame

                if recovered_frame is None:
                    # Clean end-of-stream once we've reached/passed container frame count and confirmed >=2 consecutive EOF reads
                    if raw_frame_count > 0 and frame_idx >= raw_frame_count and consecutive_decode_errors >= 2:
                        dropped_frames_count = max(0, dropped_frames_count - consecutive_decode_errors)
                        end_of_stream_reached = True
                        break

                    if consecutive_decode_errors > max_consec_errors:
                        if frames_decoded == 0:
                            raise VideoProcessingError(
                                f"Failed to decode any frames after {consecutive_decode_errors} consecutive decode errors.",
                                stage="decoding",
                                frames_decoded=frames_decoded,
                                sampled_frames=sampled_counter,
                                dropped_frames=dropped_frames_count,
                                elapsed_seconds=time.monotonic() - loop_t0,
                            )
                        recovered, new_idx, seek_frame = cls._try_recover_decode_stream(
                            cap, frame_idx, raw_frame_count, fps
                        )
                        if recovered and seek_frame is not None:
                            logger.warning(
                                "Recovered video decode by seeking from frame %d to %d/%d after %d consecutive decode errors.",
                                frame_idx,
                                new_idx,
                                raw_frame_count,
                                consecutive_decode_errors,
                            )
                            dropped_frames_count += max(0, new_idx - frame_idx)
                            frame_idx = new_idx
                            consecutive_decode_errors = 0
                            resync_sample_pending = True
                            should_sample = True
                            recovered_frame = seek_frame
                        else:
                            # Stream has no remaining decodable frames (e.g. VFR / overestimated container frame count)
                            dropped_frames_count = max(0, dropped_frames_count - consecutive_decode_errors)
                            logger.warning(
                                "Video stream ended early at frame %d/%d after %d valid frames (%d trailing decode errors); finalizing decoded segment.",
                                frame_idx,
                                raw_frame_count,
                                frames_decoded,
                                consecutive_decode_errors,
                            )
                            end_of_stream_reached = True
                            break

                    if recovered_frame is None:
                        frame_idx += 1
                        continue

                frame = recovered_frame
                consecutive_decode_errors = 0
                frames_decoded += 1
                timestamp = frame_idx / fps

                if should_sample:
                    resync_sample_pending = False
                    sampled_counter += 1
                    ts_rounded = round(timestamp, 3)
                    sampled_timestamps.append(ts_rounded)
                    sampled_frames_log.append({
                        "frame_no": frame_idx,
                        "timestamp_sec": ts_rounded,
                    })
                    std_frame = PreprocessingService.standardize_video_frame(frame)
                    pending_batch.append({
                        "frame": frame,
                        "std_frame": std_frame,
                        "frame_idx": frame_idx,
                        "timestamp": timestamp,
                        "sampled_no": sampled_counter,
                    })
                    if len(pending_batch) >= infer_batch_size:
                        _flush_sampled_batch()
                else:
                    del frame

                frame_idx += 1
                if frames_decoded % effective_cleanup_interval == 0:
                    db.flush()
                    cls._trim_process_memory()
                    if use_cuda:
                        torch.cuda.empty_cache()
                if progress_callback and frame_idx % effective_progress_interval == 0:
                    effective_total = max(total_frames_est, frame_idx)
                    pct = min(75, 10 + int((frame_idx / effective_total) * 65))
                    if pct >= last_reported_pct + 5:
                        last_reported_pct = pct
                        progress_callback(pct, f"video_tracking_frame_{frame_idx}_of_{effective_total}")

            _flush_sampled_batch()
        except VideoProcessingError as v_err:
            cls._persist_failure_state(db, media, inspection, v_err)
            raise
        except Exception as exc:
            v_err = VideoProcessingError(
                f"Unexpected video processing error at frame {frame_idx}: {exc}",
                stage="video_processing",
                frames_decoded=frames_decoded,
                sampled_frames=sampled_counter,
                dropped_frames=dropped_frames_count,
                elapsed_seconds=time.monotonic() - loop_t0,
            )
            cls._persist_failure_state(db, media, inspection, v_err)
            raise v_err from exc
        finally:
            inference_pool.shutdown(wait=True)
            cap.release()
            writer.release()
            if vid_span is not None:
                vid_span.set_attribute("frames_processed", frames_decoded)
                vid_span.set_attribute("dropped_frames", dropped_frames_count)
                vid_span.set_attribute("sampled_frames", sampled_counter)
                vid_span.set_attribute("total_detections", total_detections_count)
                vid_span.set_attribute("violations_detected", len(violations_list))
            _vid_cm.__exit__(*sys.exc_info())

        if frames_decoded == 0:
            v_err = VideoProcessingError(
                "No decodable frames found in video stream (0 frames decoded).",
                stage="decoding",
                frames_decoded=0,
                sampled_frames=sampled_counter,
                dropped_frames=dropped_frames_count,
                elapsed_seconds=time.monotonic() - loop_t0,
            )
            cls._persist_failure_state(db, media, inspection, v_err)
            raise v_err

        total_attempts = frames_decoded + dropped_frames_count
        if total_attempts > 0 and (dropped_frames_count / float(total_attempts)) > max_decode_err_ratio:
            ratio = dropped_frames_count / float(total_attempts)
            v_err = VideoProcessingError(
                f"Excessive decode failures: {dropped_frames_count} dropped frames out of {total_attempts} ({ratio:.1%}).",
                stage="decoding",
                frames_decoded=frames_decoded,
                sampled_frames=sampled_counter,
                dropped_frames=dropped_frames_count,
                elapsed_seconds=time.monotonic() - loop_t0,
            )
            cls._persist_failure_state(db, media, inspection, v_err)
            raise v_err

        end_of_stream_reached = True
        # Release PyTorch YOLO/ResNet models on CPU before PaddleOCR loads so both never share RAM at once
        models = None
        if not use_cuda:
            try:
                DetectionService._models.clear()
                ClassificationService._model = None
                ClassificationService._transform = None
            except Exception:
                pass
        cls._trim_process_memory()
        if progress_callback:
            progress_callback(75, "video_decoding_completed")

        elapsed_before_ocr = time.monotonic() - loop_t0
        if effective_timeout > 0 and elapsed_before_ocr > effective_timeout:
            v_err = VideoProcessingError(
                f"Video processing timed out before OCR after {elapsed_before_ocr:.2f}s (limit {effective_timeout:.1f}s).",
                stage="timeout",
                frames_decoded=frames_decoded,
                sampled_frames=sampled_counter,
                dropped_frames=dropped_frames_count,
                elapsed_seconds=elapsed_before_ocr,
            )
            cls._persist_failure_state(db, media, inspection, v_err)
            raise v_err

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

        # Persist site-scoped track summaries in Neon.
        cls._persist_tracking_results(
            db,
            media=media,
            inspection=inspection,
            tracks=all_tracks_history,
            fps=fps,
            line_crossings_count=line_crossings_count,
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
                "model_version": "yolo_sitesense_best2",
                "frames_processed": frames_decoded,
                "dropped_frames_count": dropped_frames_count,
                "end_of_stream_reached": end_of_stream_reached,
                "duration_seconds": round(frame_idx / fps, 3),
                "source_fps": round(fps, 4),
                "sampled_frames_count": sampled_counter,
                "planned_sampled_frames_count": len(sampled_indices),
                "sampled_timestamps": sampled_timestamps,
                "sampled_frames": sampled_frames_log,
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

        video_processing_summary = {
            "status": "completed",
            "frames_processed": frames_decoded,
            "dropped_frames_count": dropped_frames_count,
            "end_of_stream_reached": end_of_stream_reached,
            "duration_seconds": round(frame_idx / fps, 3),
            "source_fps": round(fps, 4),
            "sampled_frames_count": sampled_counter,
            "planned_sampled_frames_count": len(sampled_indices),
            "sampled_timestamps": sampled_timestamps,
            "unique_tracks": len(all_tracks_history),
            "unique_person_count": len(unique_person_ids),
            "processing_time_ms": round((time.time() - t0) * 1000.0, 2),
        }

        video_single_summary = DetectionService.build_detection_summary(
            persisted_video_detections,
            obstacle_classification=video_cls_summary,
            violations_count=len(violations_list),
            is_video=True,
            frames_processed=frames_decoded,
            tracks_count=len(all_tracks_history),
        )
        meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
        meta["evidence_snapshots"] = [s["relative_path"] for s in evidence_snapshots]
        meta["ocr_report_ids"] = [r["report_id"] for r in ocr_reports if r.get("report_id")]
        meta["detection_summary_text"] = video_single_summary
        meta["detection_json_path"] = detection_json_path
        meta["classification_json_path"] = classification_json_path
        meta["obstacle_classification"] = video_cls_summary
        meta["video_processing"] = video_processing_summary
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
        is_assigned_task_in_progress = (
            getattr(inspection, "assigned_to_user_id", None) is not None
            and (inspection.status or "").strip().lower() in ("pending", "scheduled", "in_progress")
        )
        if is_assigned_task_in_progress:
            inspection.status = "in_progress"
        else:
            inspection.status = "completed"
        JobService.complete_job(
            db,
            vid_job,
            result_payload={
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "frames_processed": frame_idx,
                "unique_tracks": len(all_tracks_history),
                "unique_person_count": len(unique_person_ids),
                "total_detections": total_detections_count,
                "violations_detected": len(violations_list),
            },
            stage="video_tracking_completed",
            commit=False,
        )
        db.commit()
        db.refresh(media)
        if progress_callback:
            progress_callback(100, "video_processing_completed")

        try:
            from app.services.notification_service import NotificationService

            if is_assigned_task_in_progress:
                NotificationService.notify_if_pending_review(db, inspection)
            else:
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
            "frames_processed": frames_decoded,
            "dropped_frames_count": dropped_frames_count,
            "end_of_stream_reached": end_of_stream_reached,
            "duration_seconds": round(frame_idx / fps, 3),
            "source_fps": round(fps, 4),
            "sampled_frames_count": sampled_counter,
            "planned_sampled_frames_count": len(sampled_indices),
            "sampled_timestamps": sampled_timestamps,
            "configured_sample_fps": sample_plan["sample_fps"],
            "unique_tracks": len(all_tracks_history),
            "unique_person_count": len(unique_person_ids),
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
