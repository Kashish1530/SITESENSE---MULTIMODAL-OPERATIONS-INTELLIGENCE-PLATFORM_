"""Per-class YOLO confidence thresholds loader and review-routing helpers (Feature 2.9).

Loads canonical per-class `conf_threshold` values from `config/classes.yaml` so
detections below their class threshold are flagged for human review instead of
being silently dropped or judged solely by one global cutoff.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

# Default noise floor: detections below this value are discarded before review routing.
DEFAULT_REVIEW_FLOOR = 0.15

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_CLASSES_YAML = _REPO_ROOT / "config" / "classes.yaml"


def _normalize_class_name(name: str) -> str:
    return str(name or "").strip().lower().replace("-", "_").replace(" ", "_")


def _load_thresholds_from_path(config_path: Path) -> Dict[str, float]:
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}

    thresholds: Dict[str, float] = {}
    classes_section = data.get("classes") or {}
    if isinstance(classes_section, dict):
        for entry in classes_section.values():
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            raw_thresh = entry.get("conf_threshold")
            if name is None or raw_thresh is None:
                continue
            try:
                val = float(raw_thresh)
            except (TypeError, ValueError):
                continue
            thresholds[_normalize_class_name(str(name))] = max(0.0, min(1.0, val))
    return thresholds


@lru_cache(maxsize=4)
def _cached_thresholds(resolved_path: str) -> Dict[str, float]:
    return _load_thresholds_from_path(Path(resolved_path))


def load_per_class_thresholds(
    config_path: Optional[Path] = None,
) -> Dict[str, float]:
    """Return a mapping of normalized class name -> confidence threshold."""
    path = Path(config_path) if config_path is not None else _DEFAULT_CLASSES_YAML
    return dict(_cached_thresholds(str(path.resolve())))


def clear_threshold_cache() -> None:
    """Clear the cached YAML thresholds (useful in tests)."""
    _cached_thresholds.cache_clear()


def get_class_conf_threshold(
    class_name: str,
    *,
    default_threshold: float = 0.40,
    thresholds: Optional[Dict[str, float]] = None,
) -> float:
    """Resolve the confidence threshold for `class_name`, falling back to `default_threshold`."""
    mapping = thresholds if thresholds is not None else load_per_class_thresholds()
    key = _normalize_class_name(class_name)
    if key in mapping:
        return float(mapping[key])
    return float(default_threshold)


def classify_detection_confidence(
    class_name: str,
    confidence: float,
    *,
    default_threshold: float = 0.40,
    review_floor: float = DEFAULT_REVIEW_FLOOR,
    thresholds: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Classify a single detection into 'accept', 'review', or 'drop'.

    - `confidence >= class_threshold` -> status='accept', needs_review=False
    - `review_floor <= confidence < class_threshold` -> status='review', needs_review=True
    - `confidence < review_floor` -> status='drop', needs_review=False
    """
    conf = float(confidence or 0.0)
    class_thresh = get_class_conf_threshold(
        class_name,
        default_threshold=default_threshold,
        thresholds=thresholds,
    )
    floor = min(float(review_floor), class_thresh)

    if conf >= class_thresh:
        return {
            "decision": "accept",
            "needs_review": False,
            "review_status": None,
            "class_conf_threshold": round(class_thresh, 4),
            "review_reason": None,
        }
    if conf >= floor:
        return {
            "decision": "review",
            "needs_review": True,
            "review_status": "pending_review",
            "class_conf_threshold": round(class_thresh, 4),
            "review_reason": (
                f"Low confidence {conf:.3f} below per-class threshold "
                f"{class_thresh:.3f} for '{_normalize_class_name(class_name)}'."
            ),
        }
    return {
        "decision": "drop",
        "needs_review": False,
        "review_status": "dropped_low_confidence",
        "class_conf_threshold": round(class_thresh, 4),
        "review_reason": (
            f"Confidence {conf:.3f} below noise floor {floor:.3f} "
            f"for '{_normalize_class_name(class_name)}'."
        ),
    }


def apply_per_class_thresholds(
    detections: List[Dict[str, Any]],
    *,
    default_threshold: float = 0.40,
    review_floor: float = DEFAULT_REVIEW_FLOOR,
    thresholds: Optional[Dict[str, float]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Annotate detections with per-class threshold decisions and drop sub-floor noise.

    Returns `(kept_detections, summary_stats)`.
    """
    mapping = thresholds if thresholds is not None else load_per_class_thresholds()
    kept: List[Dict[str, Any]] = []
    accepted_count = 0
    review_count = 0
    dropped_count = 0

    for det in detections:
        cname = str(det.get("class_name") or "")
        conf = float(det.get("confidence") or 0.0)
        verdict = classify_detection_confidence(
            cname,
            conf,
            default_threshold=default_threshold,
            review_floor=review_floor,
            thresholds=mapping,
        )
        if verdict["decision"] == "drop":
            dropped_count += 1
            continue

        enriched = dict(det)
        enriched["class_conf_threshold"] = verdict["class_conf_threshold"]
        enriched["needs_review"] = verdict["needs_review"]
        if verdict["review_status"] is not None:
            enriched["review_status"] = verdict["review_status"]
        if verdict["review_reason"] is not None:
            enriched["review_reason"] = verdict["review_reason"]

        if verdict["decision"] == "review":
            review_count += 1
        else:
            accepted_count += 1
        kept.append(enriched)

    summary = {
        "accepted_count": accepted_count,
        "routed_to_review_count": review_count,
        "dropped_below_floor_count": dropped_count,
        "review_floor": round(float(review_floor), 4),
        "default_threshold": round(float(default_threshold), 4),
    }
    return kept, summary
