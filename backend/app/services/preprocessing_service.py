"""Centralized preprocessing pipeline normalizing images, video frames, and scanned PDFs before AI analysis."""

from __future__ import annotations

import logging
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.config.settings import get_settings

logger = logging.getLogger("app.preprocessing")
settings = get_settings()

_EXIF_ORIENTATION_TAG = 274  # Standard EXIF Orientation tag ID


class PreprocessingService:
    """Single centralized preprocessing entry point shared across detection, OCR, video, and ingestion."""

    # ------------------------------------------------------------------
    # Internal image normalization & orientation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_exif_orientation(img: Image.Image) -> Optional[int]:
        try:
            exif = img.getexif()
            if exif and _EXIF_ORIENTATION_TAG in exif:
                return int(exif[_EXIF_ORIENTATION_TAG])
        except Exception:
            pass
        return None

    @staticmethod
    def _to_rgb_pil(img: Image.Image) -> Tuple[Image.Image, bool]:
        """Convert any Pillow color mode (RGBA/P/LA/CMYK/L) cleanly to RGB."""
        converted = False
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            return bg, True
        if img.mode != "RGB":
            return img.convert("RGB"), True
        return img, converted

    @staticmethod
    def resize_bgr(
        img: np.ndarray,
        max_dimension: Optional[int] = None,
        min_dimension: int = 0,
    ) -> Tuple[np.ndarray, bool]:
        """Resize BGR array keeping aspect ratio within [min_dimension, max_dimension]."""
        h, w = img.shape[:2]
        if h <= 0 or w <= 0:
            return img, False

        max_dim = max_dimension if max_dimension and max_dimension > 0 else None
        long_edge = max(h, w)
        short_edge = min(h, w)

        scale = 1.0
        if max_dim and long_edge > max_dim:
            scale = max_dim / float(long_edge)
        elif min_dimension > 0 and short_edge < min_dimension:
            candidate_scale = min_dimension / float(short_edge)
            if max_dim and (long_edge * candidate_scale) > max_dim:
                candidate_scale = max_dim / float(long_edge)
            scale = candidate_scale

        if abs(scale - 1.0) < 1e-4:
            return img, False

        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        if new_w == w and new_h == h:
            return img, False

        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
        resized = cv2.resize(img, (new_w, new_h), interpolation=interp)
        return resized, True

    @staticmethod
    def _foreground_text_mask(img_bgr: np.ndarray) -> np.ndarray:
        """Create binary mask where ink/foreground pixels are non-zero (1) and background is 0."""
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
        _, thresh_inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        # Ensure foreground (text/features) is minority vs background
        if np.count_nonzero(thresh_inv) > (thresh_inv.size * 0.55):
            thresh_inv = cv2.bitwise_not(thresh_inv)
        return (thresh_inv > 0).astype(np.uint8)

    @staticmethod
    def _rotate_bound_white(img_bgr: np.ndarray, angle_deg: float) -> np.ndarray:
        """Rotate BGR image around center preserving full bounds with white margin fill."""
        h, w = img_bgr.shape[:2]
        cx, cy = w / 2.0, h / 2.0
        mat = cv2.getRotationMatrix2D((cx, cy), angle_deg, 1.0)
        cos_v = abs(mat[0, 0])
        sin_v = abs(mat[0, 1])
        new_w = int(round((h * sin_v) + (w * cos_v)))
        new_h = int(round((h * cos_v) + (w * sin_v)))
        mat[0, 2] += (new_w / 2.0) - cx
        mat[1, 2] += (new_h / 2.0) - cy
        return cv2.warpAffine(
            img_bgr,
            mat,
            (new_w, new_h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255, 255, 255),
        )

    @classmethod
    def _estimate_fine_skew_angle(cls, mask: np.ndarray) -> float:
        """Estimate fine skew angle in degrees [-15, +15] via projection-profile variance."""
        h, w = mask.shape[:2]
        if h < 40 or w < 40 or np.count_nonzero(mask) < 50:
            return 0.0

        # Downscale mask for fast sweep (<3ms)
        max_side = 500.0
        scale = min(1.0, max_side / float(max(h, w)))
        small = (
            cv2.resize(mask, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_NEAREST)
            if scale < 1.0
            else mask
        )
        sh, sw = small.shape[:2]
        center = (sw / 2.0, sh / 2.0)

        def _score(angle: float) -> float:
            if abs(angle) < 1e-4:
                rot = small
            else:
                mat = cv2.getRotationMatrix2D(center, angle, 1.0)
                rot = cv2.warpAffine(small, mat, (sw, sh), flags=cv2.INTER_NEAREST, borderValue=0)
            row_sums = rot.sum(axis=1, dtype=np.float64)
            return float(np.var(row_sums))

        best_angle = 0.0
        best_score = _score(0.0)
        for coarse in np.arange(-15.0, 15.5, 2.5):
            sc = _score(float(coarse))
            if sc > best_score:
                best_score = sc
                best_angle = float(coarse)

        # Refine around coarse peak
        for fine in np.arange(best_angle - 2.0, best_angle + 2.25, 0.5):
            sc = _score(float(fine))
            if sc > best_score:
                best_score = sc
                best_angle = float(fine)

        # Ignore tiny jitter < 1.0 degree unless significantly sharper than 0
        if abs(best_angle) < 1.0:
            return 0.0
        return round(best_angle, 2)

    @classmethod
    def correct_document_orientation(
        cls,
        img_bgr: np.ndarray,
        allow_90_alignment: bool = True,
        enable_deskew: bool = True,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        """Align rotated scanned pages so text lines are horizontal and deskew slight tilt."""
        steps: List[str] = []
        working = img_bgr
        rotated_90 = False
        deskew_angle = 0.0

        mask = cls._foreground_text_mask(working)
        if np.count_nonzero(mask) < 40:
            return working, {"rotated_90_aligned": False, "deskew_angle": 0.0, "steps": steps}

        if allow_90_alignment:
            row_var = float(np.var(mask.sum(axis=1, dtype=np.float64)))
            col_var = float(np.var(mask.sum(axis=0, dtype=np.float64)))
            if col_var > (row_var * 1.25):
                working = cv2.rotate(working, cv2.ROTATE_90_CLOCKWISE)
                mask = cv2.rotate(mask, cv2.ROTATE_90_CLOCKWISE)
                rotated_90 = True
                steps.append("rotate_90_horizontal_align")

        if enable_deskew:
            angle = cls._estimate_fine_skew_angle(mask)
            if abs(angle) >= 1.0:
                working = cls._rotate_bound_white(working, angle)
                deskew_angle = angle
                steps.append(f"deskew_{angle:.1f}deg")

        return working, {
            "rotated_90_aligned": rotated_90,
            "deskew_angle": deskew_angle,
            "steps": steps,
        }

    @staticmethod
    def enhance_for_ocr(img_bgr: np.ndarray, denoise: bool = False) -> Tuple[np.ndarray, List[str]]:
        """Apply OCR contrast normalization (CLAHE on LAB L-channel) and gentle sharpening."""
        steps: List[str] = []
        working = img_bgr
        if denoise:
            working = cv2.GaussianBlur(working, (3, 3), sigmaX=0.5)
            steps.append("denoise")

        lab = cv2.cvtColor(working, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_ch = clahe.apply(l_ch)
        working = cv2.cvtColor(cv2.merge([l_ch, a_ch, b_ch]), cv2.COLOR_LAB2BGR)
        steps.append("contrast_clahe")

        blurred = cv2.GaussianBlur(working, (5, 5), sigmaX=1.0)
        working = cv2.addWeighted(working, 1.5, blurred, -0.5, 0)
        steps.append("sharpen")
        return working, steps

    # ------------------------------------------------------------------
    # Public centralized image preprocessing API
    # ------------------------------------------------------------------

    @classmethod
    def preprocess_image_array(
        cls,
        img_bgr: np.ndarray,
        *,
        max_dimension: Optional[int] = None,
        min_dimension: int = 0,
        correct_document_orientation_flag: bool = False,
        enable_deskew: bool = False,
        enhance_for_ocr_flag: bool = False,
        denoise: bool = False,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        """Normalize an in-memory BGR image array centrally."""
        if img_bgr is None or img_bgr.size == 0:
            raise ValueError("Empty image array cannot be preprocessed.")

        original_shape = img_bgr.shape[:2]
        working = np.ascontiguousarray(img_bgr)
        if working.ndim == 2:
            working = cv2.cvtColor(working, cv2.COLOR_GRAY2BGR)
        elif working.shape[2] == 4:
            working = cv2.cvtColor(working, cv2.COLOR_BGRA2BGR)

        steps: List[str] = ["standardize_bgr"]
        max_dim = max_dimension if max_dimension is not None else settings.PREPROCESS_IMAGE_MAX_DIMENSION
        working, was_resized = cls.resize_bgr(working, max_dimension=max_dim, min_dimension=min_dimension)
        if was_resized:
            steps.append("resize")

        rotated_90_aligned = False
        deskew_angle = 0.0
        if correct_document_orientation_flag or enable_deskew:
            working, orient_meta = cls.correct_document_orientation(
                working,
                allow_90_alignment=correct_document_orientation_flag,
                enable_deskew=enable_deskew,
            )
            rotated_90_aligned = orient_meta["rotated_90_aligned"]
            deskew_angle = orient_meta["deskew_angle"]
            steps.extend(orient_meta["steps"])

        if enhance_for_ocr_flag:
            working, ocr_steps = cls.enhance_for_ocr(working, denoise=denoise)
            steps.extend(ocr_steps)

        return working, {
            "original_shape": original_shape,
            "final_shape": working.shape[:2],
            "rotated_90_aligned": rotated_90_aligned,
            "deskew_angle": deskew_angle,
            "steps_applied": steps,
        }

    @classmethod
    def preprocess_image(
        cls,
        image_path: Union[str, Path],
        *,
        max_dimension: Optional[int] = None,
        min_dimension: int = 0,
        correct_document_orientation_flag: bool = False,
        enable_deskew: bool = False,
        enhance_for_ocr_flag: bool = False,
        denoise: bool = False,
        target_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Load image from disk with EXIF orientation correction, standardize, and optionally save."""
        src_path = Path(image_path)
        if not src_path.exists() or not src_path.is_file():
            raise FileNotFoundError(f"Image not found: {src_path}")

        steps: List[str] = ["load"]
        exif_orientation: Optional[int] = None
        exif_transposed = False

        try:
            with Image.open(src_path) as pil_img:
                orig_pil_size = (pil_img.height, pil_img.width)
                exif_orientation = cls._extract_exif_orientation(pil_img)
                if exif_orientation and exif_orientation != 1:
                    pil_img = ImageOps.exif_transpose(pil_img)
                    exif_transposed = True
                    steps.append(f"exif_transpose_{exif_orientation}")
                rgb_img, converted = cls._to_rgb_pil(pil_img)
                if converted:
                    steps.append("convert_rgb")
                img_bgr = cv2.cvtColor(np.array(rgb_img), cv2.COLOR_RGB2BGR)
        except Exception:
            # OpenCV fallback if Pillow cannot decode an exotic variant
            img_bgr = cv2.imread(str(src_path), cv2.IMREAD_COLOR)
            if img_bgr is None:
                raise IOError(f"Could not decode image: {src_path}")
            orig_pil_size = img_bgr.shape[:2]

        processed, arr_meta = cls.preprocess_image_array(
            img_bgr,
            max_dimension=max_dimension,
            min_dimension=min_dimension,
            correct_document_orientation_flag=correct_document_orientation_flag,
            enable_deskew=enable_deskew,
            enhance_for_ocr_flag=enhance_for_ocr_flag,
            denoise=denoise,
        )
        steps.extend(arr_meta["steps_applied"])

        saved_path_str: Optional[str] = None
        if target_path is not None:
            out_p = Path(target_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            ext = out_p.suffix.lower() or ".jpg"
            encode_ext = ".png" if ext == ".png" else ".jpg"
            params = [int(cv2.IMWRITE_JPEG_QUALITY), 95] if encode_ext == ".jpg" else []
            ok, buf = cv2.imencode(encode_ext, processed, params)
            if not ok:
                raise IOError(f"Failed to encode normalized image to {out_p}")
            out_p.write_bytes(buf.tobytes())
            saved_path_str = str(out_p)
            steps.append("write_standardized")

        return {
            "image": processed,
            "output_path": saved_path_str,
            "original_shape": orig_pil_size,
            "final_shape": processed.shape[:2],
            "exif_orientation": exif_orientation,
            "exif_transposed": exif_transposed,
            "rotated_90_aligned": arr_meta["rotated_90_aligned"],
            "deskew_angle": arr_meta["deskew_angle"],
            "steps_applied": steps,
        }

    @classmethod
    def prepare_image_for_inference(
        cls,
        image_path: Union[str, Path],
        *,
        max_dimension: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return a normalized image path ready for YOLO/vision inference without redundant writes."""
        src = Path(image_path)
        max_dim = max_dimension if max_dimension is not None else settings.PREPROCESS_IMAGE_MAX_DIMENSION
        needs_rewrite = False
        exif_orientation: Optional[int] = None

        try:
            with Image.open(src) as pil_img:
                exif_orientation = cls._extract_exif_orientation(pil_img)
                if exif_orientation and exif_orientation != 1:
                    needs_rewrite = True
                if pil_img.mode != "RGB":
                    needs_rewrite = True
                if max(pil_img.width, pil_img.height) > max_dim:
                    needs_rewrite = True
                if src.suffix.lower() not in (".jpg", ".jpeg", ".png"):
                    needs_rewrite = True
                orig_shape = (pil_img.height, pil_img.width)
        except Exception:
            needs_rewrite = True
            orig_shape = (0, 0)

        if not needs_rewrite:
            return {
                "path": str(src),
                "cleanup_required": False,
                "original_shape": orig_shape,
                "final_shape": orig_shape,
                "exif_orientation": exif_orientation,
                "steps_applied": ["validated_passthrough"],
            }

        fd, tmp_name = tempfile.mkstemp(prefix="sitesense_norm_", suffix=".jpg")
        os.close(fd)
        res = cls.preprocess_image(
            src,
            max_dimension=max_dim,
            min_dimension=0,
            correct_document_orientation_flag=False,
            enable_deskew=False,
            enhance_for_ocr_flag=False,
            target_path=tmp_name,
        )
        return {
            "path": res["output_path"] or tmp_name,
            "cleanup_required": True,
            "original_shape": res["original_shape"],
            "final_shape": res["final_shape"],
            "exif_orientation": res["exif_orientation"],
            "steps_applied": res["steps_applied"],
        }

    # ------------------------------------------------------------------
    # Video frame sampling at configured rate
    # ------------------------------------------------------------------

    @staticmethod
    def compute_video_sample_indices(
        total_frames: int,
        source_fps: float,
        sample_fps: Optional[float] = None,
        sample_stride: Optional[int] = None,
        max_samples: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compute deterministic frame indices for a video at the configured sampling rate."""
        safe_total = max(1, int(total_frames or 1))
        raw_fps = float(source_fps) if source_fps is not None else 25.0
        safe_fps = raw_fps if (math.isfinite(raw_fps) and 0.0 < raw_fps <= 120.0) else 25.0

        duration_seconds = safe_total / safe_fps

        if sample_stride is not None and int(sample_stride) >= 1:
            stride = int(sample_stride)
            indices = list(range(0, safe_total, stride))
            effective_sample_fps = safe_fps / float(stride)
        else:
            configured_fps = float(
                sample_fps if sample_fps is not None else settings.PREPROCESS_VIDEO_SAMPLE_FPS
            )
            if configured_fps <= 0:
                configured_fps = 1.0
            effective_sample_fps = min(safe_fps, configured_fps)
            expected_count = max(1, min(safe_total, int(round(duration_seconds * effective_sample_fps))))
            indices = []
            seen = set()
            for k in range(expected_count):
                idx = min(safe_total - 1, int(round(k * safe_fps / effective_sample_fps)))
                if idx not in seen:
                    seen.add(idx)
                    indices.append(idx)

        if max_samples is not None and max_samples > 0 and len(indices) > max_samples:
            chosen = np.linspace(0, len(indices) - 1, num=max_samples, dtype=int)
            indices = [indices[int(i)] for i in chosen]

        return {
            "total_frames": safe_total,
            "source_fps": round(safe_fps, 4),
            "duration_seconds": round(duration_seconds, 3),
            "sample_fps": round(effective_sample_fps, 4),
            "expected_samples": len(indices),
            "indices": indices,
        }

    @classmethod
    def standardize_video_frame(
        cls,
        frame_bgr: np.ndarray,
        max_dimension: Optional[int] = None,
    ) -> np.ndarray:
        """Standardize a sampled video frame to contiguous uint8 BGR bounded by max_dimension."""
        target_max = max_dimension if max_dimension is not None else settings.PREPROCESS_VIDEO_MAX_DIMENSION
        working = np.ascontiguousarray(frame_bgr)
        if working.ndim == 2:
            working = cv2.cvtColor(working, cv2.COLOR_GRAY2BGR)
        resized, _ = cls.resize_bgr(working, max_dimension=target_max, min_dimension=0)
        return resized

    @classmethod
    def iter_sampled_video_frames(
        cls,
        video_path: Union[str, Path],
        *,
        sample_fps: Optional[float] = None,
        sample_stride: Optional[int] = None,
        max_samples: Optional[int] = None,
        max_dimension: Optional[int] = None,
    ) -> Tuple[Dict[str, Any], Iterator[Tuple[int, float, np.ndarray]]]:
        """Open video cleanly and return sampling metadata + sequential generator yielding standardized sampled frames."""
        abs_path = str(video_path)
        cap = cv2.VideoCapture(abs_path)
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open video file: {abs_path}")

        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        fps = raw_fps if (math.isfinite(raw_fps) and 0.0 < raw_fps <= 120.0) else 25.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        plan = cls.compute_video_sample_indices(
            total_frames=max(1, total_frames),
            source_fps=fps,
            sample_fps=sample_fps,
            sample_stride=sample_stride,
            max_samples=max_samples,
        )
        safe_fps = plan["source_fps"]
        planned_set = set(plan["indices"])
        effective_sample_fps = plan["sample_fps"] or 1.0
        step_frames = (
            int(sample_stride)
            if (sample_stride is not None and int(sample_stride) >= 1)
            else max(1, int(round(safe_fps / effective_sample_fps)))
        )
        max_consec_errors = getattr(settings, "VIDEO_MAX_CONSECUTIVE_DECODE_ERRORS", 10)

        def _generator() -> Iterator[Tuple[int, float, np.ndarray]]:
            frame_idx = 0
            consec_errors = 0
            resync_pending = False
            yielded_count = 0
            try:
                while True:
                    is_planned = (
                        (frame_idx in planned_set)
                        if frame_idx < plan["total_frames"]
                        else (max_samples is None and (frame_idx % step_frames == 0))
                    )
                    should_sample = (is_planned or resync_pending) and (
                        max_samples is None or yielded_count < max_samples
                    )

                    if should_sample:
                        ret, frame = cap.read()
                        if not ret or frame is None or frame.size == 0:
                            consec_errors += 1
                            if is_planned:
                                resync_pending = True
                            if consec_errors > max_consec_errors or (
                                total_frames > 0 and frame_idx >= total_frames and consec_errors >= 2
                            ):
                                break
                            frame_idx += 1
                            continue
                        consec_errors = 0
                        resync_pending = False
                        std_frame = cls.standardize_video_frame(frame, max_dimension=max_dimension)
                        yielded_count += 1
                        yield frame_idx, frame_idx / safe_fps, std_frame
                    else:
                        grabbed = cap.grab()
                        if not grabbed:
                            consec_errors += 1
                            if consec_errors > max_consec_errors or (
                                total_frames > 0 and frame_idx >= total_frames and consec_errors >= 2
                            ):
                                break
                        else:
                            consec_errors = 0
                    frame_idx += 1
            finally:
                cap.release()

        return plan, _generator()

    # ------------------------------------------------------------------
    # Scanned PDF -> Image -> Orientation Correction -> OCR
    # ------------------------------------------------------------------

    @classmethod
    def ocr_array_with_orientation_fallback(
        cls,
        img_bgr: np.ndarray,
        ocr_runner: Callable[[np.ndarray], Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Run OCR and recover cleanly from 180-degree or 90/270 rotated scans using confidence scoring."""
        def _mean_conf(res: Dict[str, Any]) -> float:
            confs = res.get("confidences") or []
            if not confs:
                return 0.0
            return sum(float(c) for c in confs) / len(confs)

        def _text_score(res: Dict[str, Any]) -> Tuple[int, float]:
            txt = (res.get("text") or "").strip()
            alnum_len = sum(1 for ch in txt if ch.isalnum())
            return alnum_len, _mean_conf(res)

        best_res = ocr_runner(img_bgr)
        best_res["orientation_angle_applied"] = 0
        best_len, best_conf = _text_score(best_res)

        # Fast-path exit when initial upright scan is clearly confident
        if best_len >= 6 and best_conf >= 0.72:
            return best_res

        # Try 180 (upside down) first, then 90 / 270
        candidates = [
            (180, cv2.ROTATE_180),
            (90, cv2.ROTATE_90_CLOCKWISE),
            (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
        ]
        for angle_deg, rot_code in candidates:
            rotated = cv2.rotate(img_bgr, rot_code)
            cand_res = ocr_runner(rotated)
            cand_res["orientation_angle_applied"] = angle_deg
            cand_len, cand_conf = _text_score(cand_res)
            if (cand_conf > best_conf + 0.08 and cand_len >= 3) or (best_len < 4 and cand_len > best_len):
                best_res = cand_res
                best_len, best_conf = cand_len, cand_conf
                if best_len >= 6 and best_conf >= 0.80:
                    break

        return best_res

    @classmethod
    def extract_scanned_pdf_pages_via_ocr(
        cls,
        pdf_path: Union[str, Path],
        *,
        dpi: Optional[int] = None,
        max_pages: Optional[int] = None,
        existing_pages: Optional[List[Dict[str, Any]]] = None,
        ocr_runner: Optional[Callable[[np.ndarray], Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Render scanned PDF pages to standardized oriented images and extract text via OCR."""
        import pymupdf

        src = Path(pdf_path)
        render_dpi = dpi if dpi is not None else settings.PREPROCESS_PDF_RENDER_DPI
        page_cap = max_pages if max_pages is not None else settings.PREPROCESS_MAX_SCAN_OCR_PAGES

        if ocr_runner is None:
            from app.services.ocr_service import OCRService

            engine = OCRService._get_engine()

            def _default_ocr(arr: np.ndarray) -> Dict[str, Any]:
                resp = engine.process_image_array(arr, image_name=src.name, save_outputs=False)
                return {
                    "text": resp.full_text if resp.success else "",
                    "confidences": [item.confidence for item in (resp.extracted_text or [])],
                }

            ocr_runner = _default_ocr

        existing_map: Dict[int, str] = {}
        for item in existing_pages or []:
            pno = int(item.get("page_number") or 0)
            txt = (item.get("text") or "").strip()
            if pno > 0 and txt:
                existing_map[pno] = txt

        output_pages: List[Dict[str, Any]] = []
        ocr_pages_processed = 0

        with pymupdf.open(str(src)) as doc:
            for idx in range(len(doc)):
                page_number = idx + 1
                if page_number in existing_map:
                    output_pages.append({
                        "page_number": page_number,
                        "text": existing_map[page_number],
                        "has_text": True,
                        "ocr_applied": False,
                    })
                    continue

                if ocr_pages_processed >= page_cap:
                    output_pages.append({
                        "page_number": page_number,
                        "text": "",
                        "has_text": False,
                        "ocr_applied": False,
                    })
                    continue

                ocr_pages_processed += 1
                page = doc[idx]
                direct_txt = (page.get_text() or "").strip()
                if direct_txt:
                    output_pages.append({
                        "page_number": page_number,
                        "text": direct_txt,
                        "has_text": True,
                        "ocr_applied": False,
                    })
                    continue

                pix = page.get_pixmap(dpi=render_dpi, alpha=False)
                arr_rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                img_bgr = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2BGR)

                pre_arr, pre_meta = cls.preprocess_image_array(
                    img_bgr,
                    max_dimension=settings.PREPROCESS_IMAGE_MAX_DIMENSION,
                    min_dimension=settings.PREPROCESS_IMAGE_MIN_DIMENSION,
                    correct_document_orientation_flag=True,
                    enable_deskew=True,
                    enhance_for_ocr_flag=True,
                )
                ocr_res = cls.ocr_array_with_orientation_fallback(pre_arr, ocr_runner)
                txt = (ocr_res.get("text") or "").strip()
                output_pages.append({
                    "page_number": page_number,
                    "text": txt,
                    "has_text": bool(txt),
                    "ocr_applied": True,
                    "orientation_angle_applied": ocr_res.get("orientation_angle_applied", 0),
                    "rotated_90_aligned": pre_meta["rotated_90_aligned"],
                    "deskew_angle": pre_meta["deskew_angle"],
                })

        return output_pages
