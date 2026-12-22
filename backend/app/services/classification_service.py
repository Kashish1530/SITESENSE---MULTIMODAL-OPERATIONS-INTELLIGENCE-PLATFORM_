"""ResNet-50 binary obstacle classification service (obstacles vs no_obstacles)."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image
from sqlalchemy.orm import Session

from app.core.tracing import log_flow_step, trace_span
from app.models.computer_vision import ObstacleClassification
from app.models.inspections_media import Media
from app.services.storage_service import storage_service

logger = logging.getLogger("app.classification")


class ClassificationService:
    """Runs trained ResNet-50 obstacle classification, writes JSON artifacts, and persists to Neon."""

    _lock = threading.Lock()
    _model: Any = None
    _classes: List[str] = ["no_obstacles", "obstacles"]
    _transform: Any = None
    _device: Any = None
    _weights_path: Optional[str] = None
    _model_version: str = "resnet50_obstacle_v1"

    @classmethod
    def get_checkpoint_path(cls) -> Optional[str]:
        """Resolve the absolute path to resnet50_best.pth."""
        if cls._weights_path and os.path.exists(cls._weights_path):
            return cls._weights_path

        service_dir = Path(__file__).resolve().parent
        repo_root = service_dir.parent.parent.parent
        env_path = os.getenv("RESNET_MODEL_PATH", "").strip()

        candidates = [
            Path(env_path) if env_path else None,
            repo_root / "resnet" / "outputs" / "resnet50_best.pth",
            service_dir.parent / "weights" / "resnet50_best.pth",
            repo_root / "models" / "resnet50_best.pth",
            Path.cwd() / "resnet" / "outputs" / "resnet50_best.pth",
        ]
        for cand in candidates:
            if cand is not None and cand.exists() and cand.is_file():
                cls._weights_path = str(cand.resolve())
                return cls._weights_path
        return None

    @classmethod
    def load_model(cls) -> Tuple[Any, List[str], Any, Any]:
        """Thread-safely load and cache the ResNet-50 obstacle classifier."""
        if cls._model is not None and cls._transform is not None:
            return cls._model, cls._classes, cls._transform, cls._device

        with cls._lock:
            if cls._model is not None and cls._transform is not None:
                return cls._model, cls._classes, cls._transform, cls._device

            ckpt_path = cls.get_checkpoint_path()
            if not ckpt_path:
                logger.warning("ResNet-50 checkpoint resnet50_best.pth not found; obstacle classification disabled.")
                return None, cls._classes, None, None

            import torch
            import torch.nn as nn
            from torchvision import models, transforms

            from app.core.torch_device import resolve_torch_device

            device = torch.device(resolve_torch_device())
            ckpt = torch.load(ckpt_path, map_location=device, weights_only=True)
            classes: List[str] = list(ckpt.get("classes") or ["no_obstacles", "obstacles"])
            image_size: int = int(ckpt.get("image_size", 224))
            dropout: float = float(ckpt.get("dropout", 0.3))
            mean = tuple(ckpt.get("imagenet_mean", (0.485, 0.456, 0.406)))
            std = tuple(ckpt.get("imagenet_std", (0.229, 0.224, 0.225)))

            model = models.resnet50(weights=None)
            model.fc = nn.Sequential(
                nn.Dropout(p=dropout),
                nn.Linear(model.fc.in_features, len(classes)),
            )
            model.load_state_dict(ckpt["model_state_dict"])
            model.to(device)
            model.eval()

            transform = transforms.Compose(
                [
                    transforms.Resize(int(image_size * 256 / 224)),
                    transforms.CenterCrop(image_size),
                    transforms.ToTensor(),
                    transforms.Normalize(mean, std),
                ]
            )

            cls._model = model
            cls._classes = classes
            cls._transform = transform
            cls._device = device
            logger.info("Loaded ResNet-50 obstacle classifier from %s on %s", ckpt_path, device)
            return cls._model, cls._classes, cls._transform, cls._device

    @classmethod
    def classify_pil_image(cls, img_pil: Image.Image) -> Dict[str, Any]:
        """Run ResNet-50 obstacle classification on a PIL RGB image."""
        start_t = time.perf_counter()
        model, classes, transform, device = cls.load_model()
        if model is None or transform is None or device is None:
            return {
                "available": False,
                "predicted_class": "no_obstacles",
                "is_obstacle": False,
                "confidence": 0.0,
                "probabilities": {c: 0.0 for c in classes},
                "model_version": cls._model_version,
                "inference_time_ms": round((time.perf_counter() - start_t) * 1000.0, 2),
            }

        import torch

        rgb = img_pil.convert("RGB")
        tensor = transform(rgb).unsqueeze(0)

        with torch.inference_mode():
            if device.type == "cuda":
                stream = torch.cuda.Stream(device=device)
                with torch.cuda.stream(stream):
                    tensor = tensor.to(device, non_blocking=True)
                    logits = model(tensor)
                    probs_tensor = torch.softmax(logits, dim=1).squeeze(0)
                stream.synchronize()
            else:
                tensor = tensor.to(device)
                logits = model(tensor)
                probs_tensor = torch.softmax(logits, dim=1).squeeze(0)
            probs = probs_tensor.cpu().tolist()

        pred_idx = max(range(len(probs)), key=lambda i: probs[i])
        pred_class = classes[pred_idx]
        confidence = round(float(probs[pred_idx]), 4)
        prob_map = {c: round(float(p), 4) for c, p in zip(classes, probs)}
        latency_ms = round((time.perf_counter() - start_t) * 1000.0, 2)

        return {
            "available": True,
            "predicted_class": pred_class,
            "is_obstacle": pred_class == "obstacles",
            "confidence": confidence,
            "probabilities": prob_map,
            "model_version": cls._model_version,
            "inference_time_ms": latency_ms,
        }

    @classmethod
    def classify_image_file(cls, file_path: str) -> Dict[str, Any]:
        """Run ResNet-50 obstacle classification on an image file path."""
        with trace_span(
            "cv",
            "cv.resnet_classification",
            {"file": os.path.basename(file_path or "")},
        ) as span:
            if not file_path or not os.path.exists(file_path):
                log_flow_step(
                    "CLASSIFY",
                    "image file missing for ResNet classification",
                    level="warning",
                    file=os.path.basename(file_path or ""),
                )
                return {
                    "available": False,
                    "predicted_class": "no_obstacles",
                    "is_obstacle": False,
                    "confidence": 0.0,
                    "probabilities": {"no_obstacles": 0.0, "obstacles": 0.0},
                    "model_version": cls._model_version,
                    "inference_time_ms": 0.0,
                }
            with Image.open(file_path) as img:
                result = cls.classify_pil_image(img)
            log_flow_step(
                "CLASSIFY",
                "ResNet classification completed",
                file=os.path.basename(file_path or ""),
                predicted=result["predicted_class"],
                confidence=result["confidence"],
                latency_ms=result["inference_time_ms"],
            )
            if span is not None:
                span.set_attribute("predicted_class", result["predicted_class"])
                span.set_attribute("confidence", result["confidence"])
                span.set_attribute("is_obstacle", result["is_obstacle"])
            return result

    @classmethod
    def classify_bgr_frame(cls, frame_bgr: np.ndarray) -> Dict[str, Any]:
        """Run ResNet-50 obstacle classification on an OpenCV BGR ndarray frame."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        return cls.classify_pil_image(Image.fromarray(rgb))

    @classmethod
    def save_json_artifact(
        cls,
        payload: Dict[str, Any],
        output_dir: str,
        filename: str,
    ) -> Optional[str]:
        """Persist a JSON artifact locally under storage_root and upload to MinIO if configured."""
        try:
            os.makedirs(output_dir, exist_ok=True)
            abs_path = os.path.join(output_dir, filename)
            with open(abs_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False, default=str)

            storage_root = str(storage_service.base_dir)
            try:
                rel_path = os.path.relpath(abs_path, storage_root).replace("\\", "/")
            except ValueError:
                rel_path = filename
            if rel_path.startswith(".."):
                rel_path = f"json_artifacts/{filename}"
                storage_service.upload_local_file(abs_path, rel_path, content_type="application/json")
            else:
                storage_service.upload_local_file(abs_path, rel_path, content_type="application/json")
            return rel_path
        except Exception as exc:
            logger.warning("Failed to save JSON artifact '%s': %s", filename, exc)
            return None

    @classmethod
    def persist_classification_record(
        cls,
        db: Session,
        media: Media,
        classification: Dict[str, Any],
        json_path: Optional[str] = None,
        site_id: Optional[uuid.UUID] = None,
        frame_no: Optional[int] = None,
        metadata_extra: Optional[Dict[str, Any]] = None,
        clear_existing: bool = False,
        commit: bool = False,
    ) -> ObstacleClassification:
        """Persist an obstacle classification result into the `obstacle_classifications` table."""
        if clear_existing:
            db.query(ObstacleClassification).filter(ObstacleClassification.media_id == media.id).delete()

        resolved_site_id = site_id or media.site_id
        record = ObstacleClassification(
            media_id=media.id,
            inspection_id=media.inspection_id,
            site_id=resolved_site_id,
            predicted_class=str(classification.get("predicted_class", "no_obstacles")),
            is_obstacle=bool(classification.get("is_obstacle", False)),
            confidence=float(classification.get("confidence", 0.0)),
            probabilities=dict(classification.get("probabilities") or {}),
            frame_no=frame_no,
            model_version=str(classification.get("model_version") or cls._model_version),
            json_path=json_path,
            inference_time_ms=float(classification.get("inference_time_ms") or 0.0),
            metadata_json=metadata_extra,
        )
        db.add(record)
        db.flush()
        if commit:
            db.commit()
        return record
