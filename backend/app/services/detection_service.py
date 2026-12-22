import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import and_, false, func, or_
from sqlalchemy.orm import Session
from app.api.deps import (
    _resolve_user_company_id,
    get_accessible_site_ids,
    get_manager_team_user_ids,
    get_other_company_manager_ids,
    verify_site_access,
)
from app.config.settings import get_settings
from app.core.exceptions import InternalServerError, NotFoundError
from app.core.tracing import log_flow_step, trace_span
from app.models.computer_vision import Detection, ZoneConfig
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import User
from app.schemas.inspections import DetectionItem, FindingItem

logger = logging.getLogger(__name__)
settings = get_settings()

# Model class map for best_3.pt (YOLO11s)
MODEL_CLASSES = {
    0: 'person',
    1: 'safety_helmet',
    2: 'safety_vest',
    3: 'fire_extinguisher',
    4: 'fire_hose',
    5: 'pallet',
    6: 'fire',
    7: 'spill',
    8: 'safety_signage',
    9: 'exit_sign',
    10: 'empty_shelf',
    11: 'forklift',
    12: 'vehicle',
    13: 'obstacle',
    14: 'machinery',
    15: 'safety_cone',
}

CLASS_COLORS = {
    'person': (59, 130, 246),         # Blue
    'safety_helmet': (16, 185, 129),   # Emerald green
    'safety_vest': (245, 158, 11),     # Amber
    'fire_extinguisher': (239, 68, 68),# Red
    'fire_hose': (220, 38, 38),        # Dark red
    'pallet': (168, 85, 247),          # Purple
    'fire': (239, 68, 68),             # Red / Hazard
    'spill': (249, 115, 22),           # Orange / Hazard
    'safety_signage': (6, 182, 212),   # Cyan
    'exit_sign': (34, 197, 94),        # Green
    'empty_shelf': (100, 116, 139),    # Slate
    'forklift': (234, 88, 12),         # Deep orange
    'vehicle': (14, 165, 233),         # Sky blue
    'obstacle': (225, 29, 72),         # Rose
    'machinery': (217, 119, 6),        # Amber dark
    'safety_cone': (251, 146, 60),     # Orange cone
}


def point_in_polygon(x: float, y: float, poly: List[List[float]]) -> bool:
    """Ray-casting algorithm to test if (x, y) is inside polygon vertices."""
    if not poly or len(poly) < 3:
        return False
    n = len(poly)
    inside = False
    p1x, p1y = poly[0]
    for i in range(n + 1):
        p2x, p2y = poly[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x if p1y != p2y else p1x
                    if p1x == p2x or x <= xinters:
                        inside = not inside
        p1x, p1y = p2x, p2y
    return inside


class DetectionService:
    """Detection Service powering AI inference with ONLY best_3.pt and best_2.pt."""

    _models: Dict[str, Any] = {}
    _weights_paths: Dict[str, str] = {}

    @classmethod
    def get_model_paths(cls) -> Dict[str, str]:
        """Resolve absolute paths to ONLY best_3.pt and best_2.pt."""
        if cls._weights_paths:
            return {k: v for k, v in cls._weights_paths.items() if os.path.exists(v)}

        service_dir = os.path.dirname(os.path.abspath(__file__))
        # backend/app/services -> repo root is 3 levels up
        repo_root = os.path.abspath(os.path.join(service_dir, "..", "..", ".."))
        weights_dir = os.path.abspath(os.path.join(service_dir, "..", "weights"))

        resolved: Dict[str, str] = {}
        active_settings = get_settings()
        primary_cfg = active_settings.YOLO_MODEL_PATH
        secondary_cfg = active_settings.YOLO_SECONDARY_MODEL_PATH
        primary_name = os.path.basename(primary_cfg) or "best_2.pt"
        secondary_name = os.path.basename(secondary_cfg) or "best_3.pt"
        if secondary_name == primary_name:
            secondary_name = "best_3.pt" if primary_name == "best_2.pt" else "best_2.pt"

        def _candidates_for(name: str, cfg_path: str) -> List[str]:
            return [
                cfg_path,
                os.path.join(os.path.dirname(weights_dir), cfg_path.lstrip("./")),
                os.path.join(repo_root, cfg_path.lstrip("./")),
                os.path.join(weights_dir, name),
                os.path.join(repo_root, "models", name),
                os.path.abspath(os.path.join(os.getcwd(), "models", name)),
                os.path.abspath(os.path.join(os.getcwd(), "..", "..", "models", name)),
            ]

        model_candidates = {
            primary_name: _candidates_for(primary_name, primary_cfg),
            secondary_name: _candidates_for(secondary_name, secondary_cfg),
        }
        for model_name, candidates in model_candidates.items():
            for p in candidates:
                if p and os.path.exists(p):
                    resolved[model_name] = os.path.abspath(p)
                    break

        cls._weights_paths = resolved
        return resolved

    @classmethod
    def get_weights_path(cls) -> str:
        """Return primary resolved weights file path (configured YOLO_MODEL_PATH or fallback)."""
        paths = cls.get_model_paths()
        active_settings = get_settings()
        primary_name = os.path.basename(active_settings.YOLO_MODEL_PATH) or "best_2.pt"
        secondary_name = os.path.basename(active_settings.YOLO_SECONDARY_MODEL_PATH) or "best_3.pt"
        if primary_name in paths:
            return paths[primary_name]
        if secondary_name in paths:
            return paths[secondary_name]
        return next(iter(paths.values()), os.path.abspath(active_settings.YOLO_MODEL_PATH))

    @classmethod
    def load_models(cls) -> Dict[str, Any]:
        """Load configured primary YOLO model (default best_2.pt), falling back to secondary if unavailable."""
        if cls._models:
            return cls._models

        paths = cls.get_model_paths()
        if not paths:
            logger.warning("Neither primary nor secondary YOLO weights found. Inference will return empty detections.")
            return {}

        active_settings = get_settings()
        primary_name = os.path.basename(active_settings.YOLO_MODEL_PATH) or "best_2.pt"
        secondary_name = os.path.basename(active_settings.YOLO_SECONDARY_MODEL_PATH) or "best_3.pt"
        ordered_names = [primary_name] + ([secondary_name] if secondary_name != primary_name else [])

        from ultralytics import YOLO
        for name in ordered_names:
            weights = paths.get(name)
            if not weights:
                continue
            try:
                cls._models[name] = YOLO(weights)
                logger.info(f"Loaded YOLO model '{name}' from {weights}")
                break  # Use primary model; only load secondary as fallback
            except Exception as e:
                logger.warning(f"Failed to load YOLO model '{name}' ({e}); trying fallback...")

        return cls._models

    @classmethod
    def get_fallback_models(cls) -> Dict[str, Any]:
        """Load secondary fallback YOLO model if primary fails at runtime."""
        active_settings = get_settings()
        secondary_name = os.path.basename(active_settings.YOLO_SECONDARY_MODEL_PATH) or "best_3.pt"
        if secondary_name in cls._models:
            return {secondary_name: cls._models[secondary_name]}
        paths = cls.get_model_paths()
        w2 = paths.get(secondary_name)
        if w2 and os.path.exists(w2):
            try:
                from ultralytics import YOLO
                cls._models[secondary_name] = YOLO(w2)
                logger.info(f"Loaded fallback YOLO model '{secondary_name}' from {w2}")
                return {secondary_name: cls._models[secondary_name]}
            except Exception as e:
                logger.error(f"Failed to load fallback model {secondary_name}: {e}")
        return {}

    @staticmethod
    def _calculate_iou(box_a: List[float], box_b: List[float]) -> float:
        """Compute Intersection over Union for two [x1, y1, x2, y2] boxes."""
        xa = max(box_a[0], box_b[0])
        ya = max(box_a[1], box_b[1])
        xb = min(box_a[2], box_b[2])
        yb = min(box_a[3], box_b[3])
        inter = max(0.0, xb - xa) * max(0.0, yb - ya)
        area_a = max(0.0, box_a[2] - box_a[0]) * max(0.0, box_a[3] - box_a[1])
        area_b = max(0.0, box_b[2] - box_b[0]) * max(0.0, box_b[3] - box_b[1])
        union = area_a + area_b - inter
        return inter / union if union > 0 else 0.0

    @classmethod
    def _merge_detections_nms(
        cls, detections: List[Dict[str, Any]], iou_threshold: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """Merge detections from best_3.pt and best_2.pt using per-class NMS."""
        if iou_threshold is None:
            iou_threshold = get_settings().YOLO_NMS_MERGE_IOU_THRESHOLD
        ordered = sorted(detections, key=lambda d: d["confidence"], reverse=True)
        kept: List[Dict[str, Any]] = []
        for det in ordered:
            if not any(
                d["class_name"] == det["class_name"]
                and cls._calculate_iou(d["bbox"], det["bbox"]) >= iou_threshold
                for d in kept
            ):
                kept.append(det)
        if ordered:
            log_flow_step(
                "DETECT",
                "YOLO NMS merge completed",
                before=len(ordered),
                after=len(kept),
                suppressed=len(ordered) - len(kept),
                iou=iou_threshold,
            )
        return kept

    @classmethod
    def run_inference_on_file(
        cls,
        file_path: str,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
    ) -> Tuple[List[Dict[str, Any]], float]:
        """Run primary best_3.pt inference on an image file, falling back to best_2.pt if primary fails."""
        with trace_span(
            "cv",
            "cv.yolo_inference",
            {"file": os.path.basename(file_path)},
        ) as span:
            active_settings = get_settings()
            if conf_threshold is None:
                conf_threshold = active_settings.YOLO_CONFIDENCE_THRESHOLD
            if iou_threshold is None:
                iou_threshold = active_settings.YOLO_IOU_THRESHOLD
            start_time = time.time()
            models = cls.load_models()

            if not models or not os.path.exists(file_path):
                latency = (time.time() - start_time) * 1000
                if span is not None:
                    span.set_attribute("detection_count", 0)
                    span.set_attribute("weights_loaded", bool(models))
                return [], latency

            from app.core.torch_device import is_cuda_runtime_error, resolve_torch_device

            infer_device = resolve_torch_device()

            def _predict_with(model_dict: Dict[str, Any], dev: str = infer_device) -> List[Dict[str, Any]]:
                out: List[Dict[str, Any]] = []
                for model_name, model in model_dict.items():
                    try:
                        results = model(file_path, conf=conf_threshold, iou=iou_threshold, device=dev, verbose=False)
                    except Exception as dev_exc:
                        if dev != "cpu" and is_cuda_runtime_error(dev_exc):
                            logger.warning(f"CUDA inference failed ({dev_exc}); retrying on CPU.")
                            results = model(file_path, conf=conf_threshold, iou=iou_threshold, device="cpu", verbose=False)
                        else:
                            raise
                    if results and len(results) > 0:
                        for box in results[0].boxes:
                            xyxy = box.xyxy[0].tolist()
                            conf = float(box.conf[0].item())
                            cls_id = int(box.cls[0].item())
                            class_name = MODEL_CLASSES.get(cls_id, model.names.get(cls_id, f"class_{cls_id}"))
                            out.append({
                                "bbox": [round(coord, 1) for coord in xyxy],
                                "confidence": round(conf, 4),
                                "class_id": cls_id,
                                "class_name": class_name,
                                "source_model": model_name,
                            })
                    break
                return out

            try:
                parsed = _predict_with(models)
                latency = (time.time() - start_time) * 1000
                if span is not None:
                    span.set_attribute("detection_count", len(parsed))
                    span.set_attribute("weights_loaded", True)
                return parsed, latency
            except Exception as e:
                logger.warning(f"Primary model inference failed on {file_path} ({e}); falling back to best_2.pt...")
                fallback = cls.get_fallback_models()
                if fallback:
                    try:
                        parsed = _predict_with(fallback)
                        latency = (time.time() - start_time) * 1000
                        if span is not None:
                            span.set_attribute("detection_count", len(parsed))
                            span.set_attribute("fallback_model", "best_2.pt")
                        return parsed, latency
                    except Exception as e2:
                        logger.error(f"Fallback model best_2.pt also failed: {e2}")
                latency = (time.time() - start_time) * 1000
                return [], latency

    @classmethod
    def run_parallel_detection_and_classification(
        cls,
        file_path: str,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
    ) -> Tuple[List[Dict[str, Any]], float, Dict[str, Any]]:
        """Run YOLO detection and ResNet-50 obstacle classification in parallel on the same image."""
        from app.services.classification_service import ClassificationService

        with ThreadPoolExecutor(max_workers=2) as pool:
            det_future = pool.submit(
                cls.run_inference_on_file,
                file_path,
                conf_threshold,
                iou_threshold,
            )
            cls_future = pool.submit(ClassificationService.classify_image_file, file_path)
            raw_detections, latency_ms = det_future.result()
            obstacle_classification = cls_future.result()
        return raw_detections, latency_ms, obstacle_classification

    @classmethod
    def detect_direct_file(
        cls,
        file_bytes: bytes,
        filename: str,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Runs best_3.pt and best_2.pt directly on uploaded file bytes and returns merged detections + base64 annotated image."""
        import tempfile, base64
        active_settings = get_settings()
        if conf_threshold is None:
            conf_threshold = active_settings.YOLO_DIRECT_CONFIDENCE_THRESHOLD
        if iou_threshold is None:
            iou_threshold = active_settings.YOLO_IOU_THRESHOLD

        ext = os.path.splitext(filename)[1] or ".jpg"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        try:
            from app.services.preprocessing_service import PreprocessingService

            prep = PreprocessingService.prepare_image_for_inference(tmp_path)
            infer_path = prep["path"]
            with Image.open(infer_path) as img:
                orig_w, orig_h = img.size

            merged, latency, obstacle_classification = cls.run_parallel_detection_and_classification(
                infer_path, conf_threshold=conf_threshold, iou_threshold=iou_threshold
            )

            class_counts: Dict[str, int] = {}
            parsed = []
            for i, det in enumerate(merged, 1):
                cname = det["class_name"]
                class_counts[cname] = class_counts.get(cname, 0) + 1
                parsed.append({
                    "id": f"det-{i}",
                    "className": cname,
                    "bbox": det["bbox"],
                    "confidence": det["confidence"],
                    "zone": "Active Work Zone",
                })

            annotated_tmp = tmp_path + "_annotated.jpg"
            annotated_data_url = ""
            try:
                if cls.annotate_and_save_image(infer_path, annotated_tmp, merged):
                    with open(annotated_tmp, "rb") as f:
                        b64_str = base64.b64encode(f.read()).decode("utf-8")
                    annotated_data_url = f"data:image/jpeg;base64,{b64_str}"
                    try:
                        os.remove(annotated_tmp)
                    except OSError:
                        pass
            finally:
                if prep.get("cleanup_required") and infer_path != tmp_path:
                    try:
                        os.remove(infer_path)
                    except OSError:
                        pass

            return {
                "image_width": orig_w,
                "image_height": orig_h,
                "total_detections": len(parsed),
                "class_counts": class_counts,
                "detections": parsed,
                "obstacle_classification": obstacle_classification,
                "annotated_image_url": annotated_data_url,
                "inference_time_ms": round(latency, 2),
            }
        except Exception as e:
            logger.error(f"Direct detection failed: {e}")
            return {
                "image_width": 1200,
                "image_height": 800,
                "total_detections": 0,
                "class_counts": {},
                "detections": [],
                "annotated_image_url": "",
                "inference_time_ms": 0.0,
            }
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    @staticmethod
    def _load_annotation_font(font_size: int) -> ImageFont.ImageFont:
        """Load a clean TrueType font for crisp OCR-friendly bounding-box labels."""
        for candidate in ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
            try:
                return ImageFont.truetype(candidate, size=font_size)
            except Exception:
                continue
        try:
            return ImageFont.load_default(size=font_size)
        except TypeError:
            return ImageFont.load_default()

    @classmethod
    def annotate_and_save_image(
        cls,
        original_abs_path: str,
        output_abs_path: str,
        detections: List[Dict[str, Any]],
    ) -> bool:
        """Renders bounding boxes and high-contrast, non-overlapping class badges onto original image."""
        if not os.path.exists(original_abs_path):
            return False

        try:
            with Image.open(original_abs_path) as img:
                img = img.convert("RGB")
                img_w, img_h = img.size
                draw = ImageDraw.Draw(img)
                font_size = max(13, min(18, img_w // 42))
                font = cls._load_annotation_font(font_size)
                placed_label_boxes: List[Tuple[float, float, float, float]] = []

                def _overlaps(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
                    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])

                # Pass 1: Draw all bounding box outlines so lines never cut across label badges
                for det in detections:
                    bbox = det["bbox"]
                    x1, y1, x2, y2 = bbox
                    class_name = det["class_name"]
                    color = CLASS_COLORS.get(class_name, (16, 185, 129))
                    draw.rectangle([x1, y1, x2, y2], outline=color, width=3)

                # Pass 2: Draw non-overlapping, high-contrast label badges on top of all boxes
                for det in detections:
                    bbox = det["bbox"]
                    x1, y1, x2, y2 = bbox
                    class_name = det["class_name"]
                    conf = det["confidence"]
                    color = CLASS_COLORS.get(class_name, (16, 185, 129))

                    label_text = f"{class_name} {int(conf * 100)}%"
                    tb = draw.textbbox((0, 0), label_text, font=font)
                    text_w = tb[2] - tb[0]
                    text_h = tb[3] - tb[1]
                    pad_x, pad_y = 6, 4
                    label_w = text_w + pad_x * 2
                    label_h = text_h + pad_y * 2

                    lx1 = max(0.0, min(float(x1), float(max(0, img_w - label_w))))
                    ly1 = max(0.0, float(y1) - label_h)
                    cand = (lx1, ly1, lx1 + label_w, ly1 + label_h)

                    # Shift vertically if overlapping a previously placed label badge
                    for _ in range(8):
                        if not any(_overlaps(cand, prev) for prev in placed_label_boxes):
                            break
                        next_y1 = cand[3] + 2
                        if next_y1 + label_h <= img_h:
                            cand = (lx1, next_y1, lx1 + label_w, next_y1 + label_h)
                        else:
                            break
                    placed_label_boxes.append(cand)

                    # Choose dark text on bright badges (amber/cyan/green/orange), white on dark
                    luminance = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
                    text_fill = (15, 23, 42) if luminance > 150 else (255, 255, 255)

                    draw.rectangle(list(cand), fill=color)
                    draw.text((cand[0] + pad_x, cand[1] + pad_y - tb[1]), label_text, fill=text_fill, font=font)

                os.makedirs(os.path.dirname(output_abs_path), exist_ok=True)
                img.save(output_abs_path, format="JPEG", quality=95)
                return True
        except Exception as e:
            logger.error(f"Failed to annotate image: {e}")
            return False

    @staticmethod
    def _get_image_dimensions(image_path: str) -> Tuple[int, int]:
        """Return (width, height) of the inference image, falling back to (640, 480)."""
        if image_path and os.path.exists(image_path):
            try:
                with Image.open(image_path) as img:
                    return int(img.width), int(img.height)
            except Exception:
                pass
        return 640, 480

    @classmethod
    def evaluate_spatial_zones(
        cls,
        detections: List[Dict[str, Any]],
        zones: List[ZoneConfig],
        image_width: int = 640,
        image_height: int = 480,
    ) -> List[Dict[str, Any]]:
        """Assigns zone names to detections based on active polygon inclusion and applicable classes."""
        from app.services.zone_service import ZoneService

        for det in detections:
            raw_bbox = det.get("bbox")
            if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) < 4:
                det["zone"] = det.get("zone") or "General Site Area"
                det.pop("zone_config_id", None)
                det.pop("zone_rules", None)
                continue
            x1, y1, x2, y2 = raw_bbox[:4]
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            det["zone"] = None
            det.pop("zone_config_id", None)
            det.pop("zone_rules", None)

            det_cnames = ZoneService.normalize_class_names([det.get("class_name")])
            det_cname = det_cnames[0] if det_cnames else str(det.get("class_name") or "").lower()

            for z in zones:
                if getattr(z, "is_active", True) is False:
                    continue
                if getattr(z, "zone_type", "polygon") == "counting_line":
                    continue

                applicable = ZoneService.normalize_class_names(getattr(z, "applicable_classes", None))
                if applicable and det_cname not in applicable:
                    continue

                rules_cfg = z.rules_config if isinstance(z.rules_config, dict) else None
                clean_poly = ZoneService.scale_coordinates_to_pixels(
                    z.coordinates, image_width, image_height, rules_cfg
                )
                if len(clean_poly) >= 3 and point_in_polygon(cx, cy, clean_poly):
                    det["zone"] = z.name
                    det["zone_config_id"] = str(z.id)
                    det["zone_rules"] = dict(rules_cfg) if rules_cfg else {}
                    break

            if not det["zone"]:
                det["zone"] = "General Site Area"

        return detections

    @classmethod
    def _get_or_create_rule(
        cls,
        db: Session,
        name: str,
        rule_type: str = "required_object",
        policy_ref: str = "Company Safety Policy",
        severity: str = "high",
        parameters: Optional[Dict[str, Any]] = None,
    ) -> Rule:
        """Finds or seeds a rule to ensure valid foreign keys on Findings."""
        rule = db.query(Rule).filter(Rule.name == name).first()
        if not rule:
            rule = Rule(
                name=name,
                description=f"Automated compliance rule for {name}",
                rule_type=rule_type,
                parameters=parameters or {},
                policy_ref=policy_ref,
                severity=severity,
                is_active=True,
            )
            db.add(rule)
            db.flush()
        return rule

    @classmethod
    def evaluate_ppe_and_safety_rules(
        cls,
        db: Session,
        inspection: Inspection,
        detections: List[Dict[str, Any]],
        media_id: Optional[uuid.UUID] = None,
        obstacle_classification: Optional[Dict[str, Any]] = None,
    ) -> List[Finding]:
        """Evaluates compliance rules based on detected objects and binds every Finding to its source media."""
        findings: List[Finding] = []
        rules = db.query(Rule).filter(Rule.is_active == True).all()
        rule_map = {r.name: r for r in rules}

        persons = [d for d in detections if d["class_name"] == "person"]
        helmets = [d for d in detections if d["class_name"] == "safety_helmet"]
        vests = [d for d in detections if d["class_name"] == "safety_vest"]
        forklifts = [d for d in detections if d["class_name"] in ("forklift", "machinery", "vehicle")]
        fires = [d for d in detections if d["class_name"] == "fire"]
        spills = [d for d in detections if d["class_name"] == "spill"]

        # 1. Hardhat rule check
        rule_ppe1 = rule_map.get("Hardhat Mandate on Active Site") or cls._get_or_create_rule(
            db, "Hardhat Mandate on Active Site", "required_object", "PPE-001 · Head Protection", "critical"
        )

        if persons:
            unhelmeted = []
            for p in persons:
                p_bbox = p.get("bbox")
                if not isinstance(p_bbox, (list, tuple)) or len(p_bbox) < 4:
                    continue
                px1, py1, px2, py2 = p_bbox[:4]
                head_top = py1
                head_bottom = py1 + (py2 - py1) * 0.35
                has_helmet = any(
                    (hx1 < px2 and hx2 > px1 and hy2 >= head_top and hy1 <= head_bottom)
                    for h in helmets
                    if isinstance(h.get("bbox"), (list, tuple)) and len(h["bbox"]) >= 4
                    for hx1, hy1, hx2, hy2 in [h["bbox"][:4]]
                )
                if not has_helmet:
                    unhelmeted.append(p)

            if unhelmeted:
                f = Finding(
                    inspection_id=inspection.id,
                    site_id=inspection.site_id,
                    rule_id=rule_ppe1.id,
                    media_id=media_id,
                    status="fail",
                    severity="critical",
                    reasoning=f"{len(unhelmeted)} of {len(persons)} detected worker(s) observed without mandatory safety helmet.",
                    evidence_ids=[str(p["id"]) for p in unhelmeted if p.get("id")] or ([str(media_id)] if media_id else []),
                )
                findings.append(f)
            else:
                f = Finding(
                    inspection_id=inspection.id,
                    site_id=inspection.site_id,
                    rule_id=rule_ppe1.id,
                    media_id=media_id,
                    status="pass",
                    severity="critical",
                    reasoning=f"All {len(persons)} detected worker(s) are compliant with safety helmets.",
                    evidence_ids=[str(p["id"]) for p in persons if p.get("id")] or ([str(media_id)] if media_id else []),
                )
                findings.append(f)

        # 2. Fire and Spill hazard detection
        rule_hazard = rule_map.get("Hazard Elimination & Fire Safety") or cls._get_or_create_rule(
            db, "Hazard Elimination & Fire Safety", "forbidden_object", "SAF-002 · Fire & Hazard Safety", "critical"
        )

        if fires:
            findings.append(Finding(
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                rule_id=rule_hazard.id,
                media_id=media_id,
                status="fail",
                severity="critical",
                reasoning="CRITICAL SAFETY HAZARD: Active fire detected in camera field of view.",
                evidence_ids=[str(f["id"]) for f in fires if f.get("id")] or ([str(media_id)] if media_id else []),
            ))

        if spills:
            findings.append(Finding(
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                rule_id=rule_hazard.id,
                media_id=media_id,
                status="fail",
                severity="high",
                reasoning="Slip and fall hazard: Industrial liquid spill detected on surface.",
                evidence_ids=[str(s["id"]) for s in spills if s.get("id")] or ([str(media_id)] if media_id else []),
            ))

        # 3. Machinery in pedestrian clear corridors & configured restricted spatial zones
        rule_clear_zone = rule_map.get("Vehicle & Pedestrian Spatial Separation") or cls._get_or_create_rule(
            db, "Vehicle & Pedestrian Spatial Separation", "clear_zone", "Site Safety Manual Sec 5.3", "high"
        )
        flagged_zone_keys = set()

        for fl in forklifts:
            z_name = (fl.get("zone") or "").lower()
            if "pedestrian" in z_name or "walkway" in z_name:
                flagged_zone_keys.add((fl.get("id"), fl.get("zone")))
                findings.append(Finding(
                    inspection_id=inspection.id,
                    site_id=inspection.site_id,
                    rule_id=rule_clear_zone.id,
                    media_id=media_id,
                    status="fail",
                    severity="high",
                    reasoning=f"Spatial clear zone violation: {fl['class_name']} detected operating inside {fl['zone']}.",
                    evidence_ids=[str(fl["id"])] if fl.get("id") else ([str(media_id)] if media_id else []),
                ))

        # 3b. Dynamic violations for admin-configured polygon zones from Site/Zone Editor
        configured_zone_dets = [d for d in detections if d.get("zone_config_id")]
        if configured_zone_dets:
            rule_custom_zone = rule_map.get("Configured Spatial Zone Policy") or cls._get_or_create_rule(
                db, "Configured Spatial Zone Policy", "clear_zone", "Site Zone Configuration", "high"
            )
            for det in configured_zone_dets:
                zone_name = det.get("zone") or "Configured Zone"
                if (det.get("id"), zone_name) in flagged_zone_keys:
                    continue
                z_rules = det.get("zone_rules") if isinstance(det.get("zone_rules"), dict) else {}
                if z_rules.get("clear_required") is False or z_rules.get("enforce") is False:
                    continue
                severity = str(z_rules.get("alert_severity", "high")).lower()
                if severity not in ("critical", "high", "medium", "low"):
                    severity = "high"
                findings.append(Finding(
                    inspection_id=inspection.id,
                    site_id=inspection.site_id,
                    rule_id=rule_custom_zone.id,
                    media_id=media_id,
                    status="fail",
                    severity=severity,
                    reasoning=(
                        f"Configured zone '{zone_name}' violation: "
                        f"'{det['class_name']}' detected inside restricted zone."
                    ),
                    evidence_ids=[str(det["id"])] if det.get("id") else ([str(media_id)] if media_id else []),
                ))

        # 4. Obstacle & Walkway Clearance (YOLO obstacle detections + ResNet-50 scene classifier)
        obstacles = [d for d in detections if d["class_name"] == "obstacle"]
        cls_is_obstacle = bool(
            obstacle_classification
            and obstacle_classification.get("available")
            and obstacle_classification.get("is_obstacle")
            and float(obstacle_classification.get("confidence", 0.0)) >= 0.65
        )
        if obstacles or cls_is_obstacle:
            rule_obstacle = rule_map.get("Obstacle & Walkway Clearance") or cls._get_or_create_rule(
                db, "Obstacle & Walkway Clearance", "clear_zone", "WHP-004 Clause 4.2", "high"
            )
            cls_conf = float((obstacle_classification or {}).get("confidence", 0.0))
            cls_label = (obstacle_classification or {}).get("predicted_class", "no_obstacles")
            if obstacles and cls_is_obstacle:
                reason = (
                    f"Confirmed obstacle hazard: YOLO detected {len(obstacles)} obstacle(s) "
                    f"and ResNet-50 classifier confirmed '{cls_label}' ({cls_conf:.1%} confidence)."
                )
            elif obstacles:
                reason = (
                    f"Potential obstacle detected by YOLO ({len(obstacles)} bounding box(es)); "
                    f"ResNet-50 scene classifier predicted '{cls_label}' ({cls_conf:.1%})."
                )
            else:
                reason = (
                    f"Scene-level obstacle detected by ResNet-50 classifier "
                    f"('{cls_label}', {cls_conf:.1%} confidence) requiring walkway clearance verification."
                )
            findings.append(Finding(
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                rule_id=rule_obstacle.id,
                media_id=media_id,
                status="fail",
                severity="high",
                reasoning=reason,
                evidence_ids=[str(o["id"]) for o in obstacles if o.get("id")] or ([str(media_id)] if media_id else []),
            ))

        return findings

    @classmethod
    def detect_media(
        cls,
        db: Session,
        media_id: uuid.UUID,
        current_user: User,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
        save_annotated: bool = True,
        allow_flagged: bool = False,
    ) -> Dict[str, Any]:
        """Executes full detection workflow on a single media file."""
        active_settings = get_settings()
        if conf_threshold is None:
            conf_threshold = active_settings.YOLO_CONFIDENCE_THRESHOLD
        if iou_threshold is None:
            iou_threshold = active_settings.YOLO_IOU_THRESHOLD
        media = db.query(Media).filter(Media.id == media_id).first()
        if not media:
            raise NotFoundError(message=f"Media {media_id} not found.")

        inspection = db.query(Inspection).filter(Inspection.id == media.inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection {media.inspection_id} not found.")

        verify_site_access(inspection.site_id, current_user, db)

        from app.services.quality_gate_service import FLAGGED_QUALITY_STATES

        if not allow_flagged and (media.quality_flag or "passed") in FLAGGED_QUALITY_STATES:
            log_flow_step(
                "DETECT",
                "detection skipped by quality gate",
                level="warning",
                media_id=str(media.id),
                inspection_id=str(inspection.id),
                quality_flag=media.quality_flag,
            )
            existing_meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
            return {
                "media_id": media.id,
                "inspection_id": inspection.id,
                "model_version": "quality_gate_blocked",
                "total_detections": 0,
                "detections": [],
                "class_counts": {},
                "violations_detected": 0,
                "annotated_media_url": None,
                "annotated_abs_path": None,
                "inference_time_ms": 0.0,
                "skipped_by_quality_gate": True,
                "quality_flag": media.quality_flag,
                "quality_reason": media.quality_reason,
                "media_metadata": existing_meta,
            }

        log_flow_step(
            "DETECT",
            "starting image detection pipeline",
            media_id=str(media.id),
            inspection_id=str(inspection.id),
            conf=conf_threshold,
            iou=iou_threshold,
        )
        # Resolve storage path (supports MinIO retrieval if missing locally)
        from app.services.job_service import JobService

        cv_job = None
        if not JobService.has_active_job():
            cv_job = JobService.start_job(
                db,
                job_type="cv_image_detection",
                inspection_id=inspection.id,
                site_id=inspection.site_id,
                user_id=media.uploaded_by or getattr(current_user, "id", None),
                stage="yolo_resnet_inference",
                progress=10,
                result_payload={"media_id": str(media.id)},
            )
            inspection.job_id = str(cv_job.id)
            db.flush()

        try:
            return cls._execute_detect_media(
                db=db,
                media=media,
                inspection=inspection,
                current_user=current_user,
                conf_threshold=conf_threshold,
                iou_threshold=iou_threshold,
                save_annotated=save_annotated,
                cv_job=cv_job,
            )
        except Exception as exc:
            if cv_job is not None:
                db.rollback()
                JobService.fail_job(
                    db,
                    cv_job,
                    error_message=str(exc),
                    stage="cv_inference_failed",
                    commit=True,
                )
            raise

    @classmethod
    def _execute_detect_media(
        cls,
        *,
        db: Session,
        media: Media,
        inspection: Inspection,
        current_user: User,
        conf_threshold: float,
        iou_threshold: float,
        save_annotated: bool,
        cv_job: Optional[Any] = None,
    ) -> Dict[str, Any]:
        log_flow_step(
            "DETECT",
            "starting image detection pipeline",
            media_id=str(media.id),
            inspection_id=str(inspection.id),
            conf=conf_threshold,
            iou=iou_threshold,
        )
        # Resolve storage path (supports MinIO retrieval if missing locally)
        from app.services.preprocessing_service import PreprocessingService
        from app.services.storage_service import storage_service
        abs_media_path = str(storage_service.get_absolute_path(media.path))
        storage_root = str(storage_service.base_dir)

        prep = PreprocessingService.prepare_image_for_inference(abs_media_path) if os.path.exists(abs_media_path) else {
            "path": abs_media_path,
            "cleanup_required": False,
            "steps_applied": [],
        }
        infer_path = prep["path"]

        try:
            from app.services.class_thresholds import (
                DEFAULT_REVIEW_FLOOR,
                apply_per_class_thresholds,
            )
            from app.services.classification_service import ClassificationService

            # 1. Run YOLO detection (using review floor so borderline detections can be routed to review) + ResNet-50 in parallel
            inference_floor = min(float(conf_threshold), float(DEFAULT_REVIEW_FLOOR))
            raw_detections, latency_ms, obstacle_classification = cls.run_parallel_detection_and_classification(
                infer_path,
                conf_threshold=inference_floor,
                iou_threshold=iou_threshold,
            )

            # 2. Fetch active site/camera spatial zones & evaluate with exact image pixel scaling
            from app.services.zone_service import ZoneService

            camera_id = media.metadata_json.get("camera_id") if isinstance(media.metadata_json, dict) else None
            zones = ZoneService.get_active_zones_for_evaluation(
                db, inspection.site_id, camera_id=camera_id
            )
            infer_w, infer_h = cls._get_image_dimensions(infer_path)
            evaluated_dets = cls.evaluate_spatial_zones(
                raw_detections, zones, image_width=infer_w, image_height=infer_h
            )

            # Apply per-class confidence thresholds from config/classes.yaml:
            # >= class_threshold -> accepted, [review_floor, class_threshold) -> pending_review, < review_floor -> dropped.
            evaluated_dets, threshold_summary = apply_per_class_thresholds(
                evaluated_dets,
                default_threshold=float(conf_threshold),
                review_floor=inference_floor,
            )

            # 3. Enrich detections with deterministic tracking, frame, and timestamp fields & save JSON artifacts
            artifact_dir = os.path.dirname(abs_media_path) if os.path.dirname(abs_media_path) else storage_root
            pre_class_counts: Dict[str, int] = {}
            for det_idx, det in enumerate(evaluated_dets, start=1):
                cname = det["class_name"]
                pre_class_counts[cname] = pre_class_counts.get(cname, 0) + 1
                raw_bbox = det.get("bbox")
                if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4:
                    det["bbox"] = [round(float(v), 2) for v in raw_bbox]
                else:
                    det["bbox"] = None
                det["frame_no"] = int(det.get("frame_no")) if det.get("frame_no") is not None else 0
                det["track_id"] = int(det.get("track_id")) if det.get("track_id") is not None else det_idx
                raw_ts = det.get("timestamp_seconds")
                if raw_ts is None:
                    raw_ts = det.get("timestamp_sec")
                det["timestamp_seconds"] = round(float(raw_ts), 2) if raw_ts is not None else 0.0

            detection_json_payload = {
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "site_id": str(media.site_id or inspection.site_id),
                "model_version": "yolo_sitesense_best2",
                "total_detections": len(evaluated_dets),
                "threshold_summary": threshold_summary,
                "class_counts": pre_class_counts,
                "inference_time_ms": round(latency_ms, 2),
                "detections": evaluated_dets,
            }
            detection_json_path = ClassificationService.save_json_artifact(
                payload=detection_json_payload,
                output_dir=artifact_dir,
                filename=f"detections_{media.id}.json",
            )

            classification_json_payload = {
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "site_id": str(media.site_id or inspection.site_id),
                **obstacle_classification,
            }
            classification_json_path = ClassificationService.save_json_artifact(
                payload=classification_json_payload,
                output_dir=artifact_dir,
                filename=f"classification_{media.id}.json",
            )

            # 4. Clean up existing detections & classifications for idempotency
            db.query(Detection).filter(Detection.media_id == media.id).delete()

            # 5. Persist detections into `detections` table and classification into `obstacle_classifications` table
            created_items: List[DetectionItem] = []
            created_records: List[Detection] = []
            class_counts: Dict[str, int] = {}
            resolved_uploader_id = media.uploaded_by or (inspection.user_id if inspection else (current_user.id if current_user else None))
            resolved_msg_id = cls.resolve_chat_message_id(db, media)
            media_provenance = cls.build_media_provenance(
                media, site_id=media.site_id or inspection.site_id
            )

            for det_idx, det in enumerate(evaluated_dets, start=1):
                cname = det["class_name"]
                class_counts[cname] = class_counts.get(cname, 0) + 1
                det_bbox = det.get("bbox")
                det_frame_no = int(det.get("frame_no")) if det.get("frame_no") is not None else 0
                det_track_id = int(det.get("track_id")) if det.get("track_id") is not None else det_idx
                det_ts = round(float(det.get("timestamp_seconds") or 0.0), 2)
                det_meta = {
                    "source": "image_detection",
                    "file_name": media.filename,
                    "class_id": det.get("class_id"),
                    "model_source": det.get("model_source"),
                    "site_id": media_provenance["site_id"],
                    "uploaded_by": media_provenance["uploaded_by"],
                    "captured_at": media_provenance["captured_at"],
                    "device_type": media_provenance["device_type"],
                    "gps": media_provenance["gps"],
                    "class_conf_threshold": det.get("class_conf_threshold"),
                    "needs_review": bool(det.get("needs_review", False)),
                }
                if det.get("review_status") is not None:
                    det_meta["review_status"] = det.get("review_status")
                if det.get("review_reason") is not None:
                    det_meta["review_reason"] = det.get("review_reason")
                if detection_json_path:
                    det_meta["detection_json_path"] = detection_json_path
                if classification_json_path:
                    det_meta["classification_json_path"] = classification_json_path

                record = Detection(
                    media_id=media.id,
                    site_id=media.site_id or inspection.site_id,
                    message_id=resolved_msg_id,
                    user_id=resolved_uploader_id,
                    class_name=cname,
                    confidence=det["confidence"],
                    bounding_box=det_bbox,
                    timestamp_seconds=det_ts,
                    zone=det["zone"],
                    frame_no=det_frame_no,
                    track_id=det_track_id,
                    model_version="yolo_sitesense_best2" if det.get("source_model") == "best_2.pt" else "yolo11s_sitesense_best3",
                    metadata_json=det_meta,
                )
                db.add(record)
                db.flush()
                det["id"] = str(record.id)
                created_records.append(record)

                created_items.append(DetectionItem(
                    id=record.id,
                    media_id=record.media_id,
                    site_id=record.site_id,
                    message_id=record.message_id,
                    user_id=record.user_id,
                    class_name=record.class_name,
                    bbox=record.bounding_box,
                    confidence=record.confidence,
                    zone=record.zone,
                    frame_no=record.frame_no,
                    track_id=record.track_id,
                    timestamp_seconds=record.timestamp_seconds,
                    created_at=record.created_at,
                    media_metadata=media_provenance,
                ))

            cls_record = ClassificationService.persist_classification_record(
                db=db,
                media=media,
                classification=obstacle_classification,
                json_path=classification_json_path,
                site_id=media.site_id or inspection.site_id,
                clear_existing=True,
                commit=False,
            )
            obstacle_classification_out = {
                **obstacle_classification,
                "classification_id": str(cls_record.id),
                "json_path": classification_json_path,
            }

            # 5. Visual annotation (save locally + upload to MinIO) using the same oriented frame
            annotated_url = None
            annotated_abs_path = None
            if save_annotated and os.path.exists(infer_path):
                dir_name = os.path.dirname(abs_media_path)
                annotated_abs_path = os.path.join(dir_name, f"annotated_{media.id}.jpg")
                if cls.annotate_and_save_image(infer_path, annotated_abs_path, evaluated_dets):
                    if get_settings().PII_REDACT_FACES:
                        from app.services.pii_service import PIIService

                        PIIService.blur_faces_in_image(annotated_abs_path)
                    rel_annotated = os.path.relpath(annotated_abs_path, storage_root).replace("\\", "/")
                    media.annotated_path = rel_annotated
                    media.is_annotated = True
                    storage_service.upload_local_file(annotated_abs_path, rel_annotated, content_type="image/jpeg")
                    ann_preview_b64 = storage_service.build_inline_preview_b64(annotated_abs_path, "image")
                    if ann_preview_b64:
                        merged_meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
                        merged_meta["annotated_path"] = rel_annotated
                        merged_meta["annotated_preview_jpeg_b64"] = ann_preview_b64
                        media.metadata_json = merged_meta
                    annotated_url = f"{settings.API_V1_PREFIX}/media/{media.id}/annotated"
        finally:
            if prep.get("cleanup_required") and infer_path != abs_media_path:
                try:
                    os.remove(infer_path)
                except OSError:
                    pass

        # 6. Evaluate findings & propagate capture metadata through the pipeline
        findings = cls.evaluate_ppe_and_safety_rules(
            db,
            inspection,
            evaluated_dets,
            media_id=media.id,
            obstacle_classification=obstacle_classification_out,
        )
        for f in findings:
            db.add(f)

        existing_meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
        media_provenance = cls.build_media_provenance(
            media, site_id=media.site_id or inspection.site_id
        )
        violations_count = sum(1 for f in findings if f.status == "fail")
        single_detection_summary = cls.build_detection_summary(
            evaluated_dets,
            obstacle_classification=obstacle_classification_out,
            violations_count=violations_count,
        )
        for rec in created_records:
            rec.summary = single_detection_summary
        for item in created_items:
            item.summary = single_detection_summary

        existing_meta["total_detections"] = len(created_items)
        existing_meta["violations_detected"] = violations_count
        existing_meta["detection_summary_text"] = single_detection_summary
        existing_meta["detection_json_path"] = detection_json_path
        existing_meta["classification_json_path"] = classification_json_path
        existing_meta["obstacle_classification"] = obstacle_classification_out
        media.metadata_json = existing_meta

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
            cv_job,
            result_payload={
                "media_id": str(media.id),
                "inspection_id": str(inspection.id),
                "total_detections": len(created_items),
                "violations_detected": violations_count,
                "class_counts": class_counts,
            },
            stage="cv_inference_completed",
            commit=False,
        )

        db.commit()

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

        return {
            "media_id": media.id,
            "inspection_id": inspection.id,
            "model_version": "yolo_sitesense_best2",
            "total_detections": len(created_items),
            "detections": created_items,
            "class_counts": class_counts,
            "detection_summary_text": single_detection_summary,
            "violations_detected": violations_count,
            "annotated_media_url": annotated_url,
            "annotated_abs_path": annotated_abs_path,
            "inference_time_ms": round(latency_ms, 2),
            "obstacle_classification": obstacle_classification_out,
            "detection_json_path": detection_json_path,
            "classification_json_path": classification_json_path,
            "media_metadata": media_provenance,
            "job_id": str(cv_job.id) if cv_job is not None else inspection.job_id,
        }

    @staticmethod
    def resolve_chat_message_id(db: Session, media: Media) -> Optional[uuid.UUID]:
        """Resolve owning ChatMessage UUID for chat-originated media and sync media.chat_message_id."""
        if getattr(media, "chat_message_id", None) is not None:
            return media.chat_message_id
        try:
            from app.models.agent_review import ChatMessage

            direct = (
                db.query(ChatMessage.id)
                .filter(ChatMessage.attached_media_id == media.id)
                .order_by(ChatMessage.started_at.desc())
                .first()
            )
            if direct is not None and direct[0] is not None:
                media.chat_message_id = direct[0]
                return direct[0]

            raw_path = (getattr(media, "path", None) or "").replace("\\", "/").lstrip("/")
            if raw_path.startswith("chat/"):
                parts = raw_path.split("/")
                if len(parts) >= 2:
                    try:
                        sess_uuid = uuid.UUID(parts[1])
                    except (ValueError, TypeError):
                        sess_uuid = None
                    if sess_uuid is not None:
                        q = db.query(ChatMessage.id).filter(ChatMessage.session_id == sess_uuid)
                        if getattr(media, "uploaded_by", None) is not None:
                            q = q.filter(ChatMessage.user_id == media.uploaded_by)
                        in_sess = q.order_by(ChatMessage.started_at.desc()).first()
                        if in_sess is not None and in_sess[0] is not None:
                            media.chat_message_id = in_sess[0]
                            return in_sess[0]
        except Exception:
            pass
        return None

    @staticmethod
    def build_detection_summary(
        detections: Sequence[Any],
        *,
        obstacle_classification: Optional[Dict[str, Any]] = None,
        violations_count: Optional[int] = None,
        is_video: bool = False,
        frames_processed: Optional[int] = None,
        tracks_count: Optional[int] = None,
    ) -> str:
        """Build one consolidated human-readable summary across all detections for a media item."""
        stats: Dict[str, Dict[str, Any]] = {}
        zones: List[str] = []
        seen_zones: set[str] = set()
        total = 0

        for det in detections or []:
            total += 1
            if isinstance(det, dict):
                cname = str(det.get("class_name") or "object")
                conf = float(det.get("confidence") or 0.0)
                zone = str(det.get("zone") or "").strip()
            else:
                cname = str(getattr(det, "class_name", None) or "object")
                conf = float(getattr(det, "confidence", None) or 0.0)
                zone = str(getattr(det, "zone", None) or "").strip()
            entry = stats.setdefault(cname, {"count": 0, "min_c": conf, "max_c": conf})
            entry["count"] += 1
            entry["min_c"] = min(entry["min_c"], conf)
            entry["max_c"] = max(entry["max_c"], conf)
            if zone and zone not in seen_zones:
                seen_zones.add(zone)
                zones.append(zone)

        subject = "video frames" if is_video else "image"
        if total == 0:
            base = f"No safety objects detected in {subject}"
        else:
            breakdown = ", ".join(
                (
                    f"{info['count']} {cname.replace('_', ' ')} "
                    f"(conf {info['min_c']:.2f})"
                    if round(info["min_c"], 2) == round(info["max_c"], 2)
                    else f"{info['count']} {cname.replace('_', ' ')} (conf {info['min_c']:.2f}-{info['max_c']:.2f})"
                )
                for cname, info in sorted(stats.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
            )
            obj_word = "object" if total == 1 else "objects"
            base = f"Detected {total} {obj_word} ({breakdown})"
            if zones:
                base += f" in {', '.join(zones)}"

        extras: List[str] = []
        if is_video and (frames_processed or tracks_count):
            v_bits = []
            if frames_processed:
                v_bits.append(f"{frames_processed} frames")
            if tracks_count is not None:
                v_bits.append(f"{tracks_count} tracked objects")
            if v_bits:
                extras.append(", ".join(v_bits))
        if violations_count is not None and violations_count > 0:
            extras.append(f"{violations_count} violation{'s' if violations_count != 1 else ''} flagged")
        if obstacle_classification and obstacle_classification.get("available"):
            pred = str(obstacle_classification.get("predicted_class") or "unknown").replace("_", " ")
            obs_conf = float(obstacle_classification.get("confidence") or 0.0)
            extras.append(f"scene classifier: {pred} ({obs_conf:.1%})")

        if extras:
            return f"{base}; {'; '.join(extras)}."
        return f"{base}."

    @classmethod
    def detect_inspection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
        conf_threshold: Optional[float] = None,
        iou_threshold: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Runs best_3.pt detection across all images and videos belonging to an inspection."""
        active_settings = get_settings()
        if conf_threshold is None:
            conf_threshold = active_settings.YOLO_CONFIDENCE_THRESHOLD
        if iou_threshold is None:
            iou_threshold = active_settings.YOLO_IOU_THRESHOLD
        inspection = db.query(Inspection).filter(Inspection.id == inspection_id).first()
        if not inspection:
            raise NotFoundError(message=f"Inspection {inspection_id} not found.")

        verify_site_access(inspection.site_id, current_user, db)

        media_records = db.query(Media).filter(Media.inspection_id == inspection_id).all()
        total_latency = 0.0
        all_detections: List[DetectionItem] = []
        aggregated_classes: Dict[str, int] = {}

        processed = 0
        for m in media_records:
            if m.type in ("image", "video"):
                res = cls.detect_media(
                    db,
                    m.id,
                    current_user,
                    conf_threshold=conf_threshold,
                    iou_threshold=iou_threshold,
                )
                processed += 1
                total_latency += res.get("inference_time_ms", 0.0)
                all_detections.extend(res.get("detections", []))
                for c, count in res.get("class_counts", {}).items():
                    aggregated_classes[c] = aggregated_classes.get(c, 0) + count

        db.refresh(inspection)
        findings = db.query(Finding).filter(Finding.inspection_id == inspection_id).all()
        media_lookup = {m.id: m for m in media_records}
        finding_items = [
            FindingItem(
                id=f.id,
                inspection_id=f.inspection_id,
                site_id=f.site_id or inspection.site_id,
                media_id=f.media_id,
                rule_id=f.rule_id,
                status=f.status,
                evidence_ids=f.evidence_ids or [],
                reasoning=f.reasoning,
                severity=f.severity,
                media_metadata=cls.build_media_provenance(
                    media_lookup[f.media_id], site_id=f.site_id or inspection.site_id
                )
                if f.media_id and f.media_id in media_lookup
                else None,
            )
            for f in findings
        ]

        total_violations = sum(1 for f in findings if f.status == "fail")

        return {
            "inspection_id": inspection.id,
            "media_processed": processed,
            "total_detections": len(all_detections),
            "total_violations": total_violations,
            "new_findings_count": len(findings),
            "pass_rate": inspection.pass_rate,
            "status": inspection.status,
            "detections": all_detections,
            "findings": finding_items,
            "class_counts": aggregated_classes,
            "total_latency_ms": round(total_latency, 2),
        }

    @staticmethod
    def build_media_provenance(
        media: Media, *, site_id: Optional[uuid.UUID] = None
    ) -> Dict[str, Any]:
        """Build canonical provenance payload tracing detections and findings back to source media."""
        meta = dict(media.metadata_json) if isinstance(media.metadata_json, dict) else {}
        resolved_site = site_id or media.site_id
        return {
            "media_id": str(media.id),
            "site_id": str(resolved_site) if resolved_site else None,
            "uploaded_by": str(media.uploaded_by) if media.uploaded_by else None,
            "captured_at": meta.get("captured_at") or (
                media.created_at.isoformat() if media.created_at else None
            ),
            "uploaded_at": meta.get("uploaded_at") or (
                media.created_at.isoformat() if media.created_at else None
            ),
            "device_type": meta.get("device_type"),
            "gps": meta.get("gps"),
        }

    @classmethod
    def list_detections(
        cls,
        db: Session,
        *,
        current_user: User,
        site_id: Optional[uuid.UUID] = None,
        inspection_id: Optional[uuid.UUID] = None,
        media_id: Optional[uuid.UUID] = None,
        class_name: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[DetectionItem], int]:
        """Query detections scoped by site access and optional site/inspection/media filters."""
        if site_id is not None:
            verify_site_access(site_id, current_user, db)

        query = (
            db.query(Detection)
            .join(Media, Detection.media_id == Media.id)
            .outerjoin(Inspection, Media.inspection_id == Inspection.id)
            .filter(Media.is_active.is_(True), or_(Inspection.id.is_(None), Inspection.is_active.is_(True)))
        )

        role_low = (current_user.role or "").lower()
        effective_site = func.coalesce(Detection.site_id, Media.site_id, Inspection.site_id)
        if role_low != "super_admin":
            member_site_ids = get_accessible_site_ids(db, current_user) or []
            if role_low in ("admin", "manager", "supervisor") and _resolve_user_company_id(db, current_user) is None:
                member_site_ids = []
            if role_low == "manager":
                team_ids = get_manager_team_user_ids(db, current_user)
                other_mgr_ids = get_other_company_manager_ids(db, current_user)
                scope_clauses = []
                if team_ids:
                    scope_clauses.append(Inspection.user_id.in_(team_ids))
                if member_site_ids:
                    site_conds = [effective_site.in_(member_site_ids)]
                    if other_mgr_ids:
                        site_conds.append(
                            or_(Inspection.user_id.is_(None), Inspection.user_id.notin_(other_mgr_ids))
                        )
                    scope_clauses.append(and_(*site_conds))
                query = query.filter(or_(*scope_clauses) if scope_clauses else false())
            else:
                query = query.filter(effective_site.in_(member_site_ids) if member_site_ids else false())

        if site_id is not None:
            query = query.filter(effective_site == site_id)
        if inspection_id is not None:
            query = query.filter(Media.inspection_id == inspection_id)
        if media_id is not None:
            query = query.filter(Detection.media_id == media_id)
        if class_name:
            query = query.filter(Detection.class_name == class_name.strip().lower())

        total = query.count()
        rows = query.order_by(Detection.created_at.desc()).offset(offset).limit(limit).all()

        media_ids = list({d.media_id for d in rows if d.media_id})
        media_by_id = (
            {m.id: m for m in db.query(Media).filter(Media.id.in_(media_ids)).all()}
            if media_ids
            else {}
        )
        items: List[DetectionItem] = []
        for d in rows:
            d_meta = d.metadata_json if isinstance(d.metadata_json, dict) else {}
            m_obj = media_by_id.get(d.media_id)
            items.append(
                DetectionItem(
                    id=d.id,
                    media_id=d.media_id,
                    site_id=d.site_id or (m_obj.site_id if m_obj else None),
                    message_id=d.message_id,
                    user_id=d.user_id,
                    class_name=d.class_name,
                    bbox=d.bounding_box if (isinstance(d.bounding_box, list) and len(d.bounding_box) == 4) else None,
                    confidence=d.confidence,
                    zone=d.zone,
                    frame_no=int(d.frame_no) if d.frame_no is not None else 0,
                    track_id=int(d.track_id) if d.track_id is not None else 0,
                    timestamp_seconds=round(float(d.timestamp_seconds), 2) if d.timestamp_seconds is not None else 0.0,
                    created_at=d.created_at,
                    summary=d.summary,
                    review_status=d_meta.get("review_status"),
                    reviewer_name=d_meta.get("reviewer_name"),
                    reviewer_notes=d_meta.get("reviewer_notes"),
                    reviewed_at=d_meta.get("reviewed_at"),
                    media_metadata=cls.build_media_provenance(m_obj, site_id=d.site_id) if m_obj else None,
                )
            )
        return items, total
