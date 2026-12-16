"""Vision golden-set validation.

``evals/golden_sets/vision_test_set.json`` is a *configuration* file: a class
list, benchmark targets, and spatial zone names. It contains no images, no
ground-truth boxes, and no predictions, so mAP/FPS/latency cannot be measured
from it. This runner validates the dataset and explicitly reports the
benchmark metrics as unavailable rather than inventing numbers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Sequence

from evals.harness import CaseOutcome, EvalReport, FAILED, INVALID, PASSED, Timer, canonical_class_name


def _check(
    report: EvalReport,
    case_id: str,
    ok: bool,
    *,
    expected: Any = None,
    actual: Any = None,
    reason: Optional[str] = None,
) -> None:
    if ok:
        report.outcomes.append(
            CaseOutcome(case_id=case_id, status=PASSED, expected=expected, actual=actual)
        )
    else:
        report.outcomes.append(
            CaseOutcome(
                case_id=case_id,
                status=FAILED,
                expected=expected,
                actual=actual,
                reason=reason,
            )
        )


def _load_detector_classes(path: Path) -> Optional[list]:
    """Read a detector ``classes.yaml`` without requiring PyYAML at import time."""
    if not path.exists():
        return None
    try:
        import yaml  # type: ignore
    except Exception:
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(data, dict):
        data = data.get("names") or data.get("classes")
    if isinstance(data, dict):
        data = list(data.values())
    if isinstance(data, Iterable) and not isinstance(data, (str, bytes)):
        return [str(item) for item in data]
    return None


def evaluate_vision_dataset(
    data: Any,
    *,
    detector_classes_path: Optional[Path | str] = None,
    name: str = "vision_dataset",
    notes: Optional[Sequence[str]] = None,
) -> EvalReport:
    report = EvalReport(name=name, threshold=None)
    if notes:
        report.notes.extend(notes)

    with Timer(report):
        if not isinstance(data, dict):
            report.outcomes.append(
                CaseOutcome(
                    case_id="dataset_shape",
                    status=INVALID,
                    reason=f"expected object, got {type(data).__name__}",
                )
            )
            report.metrics["measured"] = False
            report.metrics["map50"] = None
            report.metrics["map50_95"] = None
            return report

        classes = data.get("classes")
        classes_list = classes if isinstance(classes, list) else []
        _check(
            report,
            "classes_present",
            bool(classes_list),
            expected="non-empty class list",
            actual=len(classes_list),
            reason="classes must be a non-empty list",
        )

        cleaned = [str(item).strip() for item in classes_list]
        duplicates = sorted({item for item in cleaned if cleaned.count(item) > 1})
        _check(
            report,
            "classes_unique",
            not duplicates,
            expected="unique class names",
            actual=duplicates,
            reason=f"duplicate class names: {duplicates}",
        )
        _check(
            report,
            "classes_non_empty",
            all(cleaned),
            expected="non-empty class names",
            actual=[item for item in cleaned if not item],
            reason="class names must be non-empty strings",
        )

        declared_total = data.get("total_classes")
        if declared_total is None:
            report.outcomes.append(
                CaseOutcome(
                    case_id="total_classes",
                    status=INVALID,
                    reason="missing total_classes",
                )
            )
        else:
            _check(
                report,
                "total_classes",
                int(declared_total) == len(classes_list),
                expected=len(classes_list),
                actual=declared_total,
                reason="total_classes does not match the class list length",
            )

        targets = data.get("benchmark_metrics_target")
        _check(
            report,
            "benchmark_targets",
            isinstance(targets, dict) and bool(targets),
            expected="object with benchmark target metrics",
            actual=type(targets).__name__,
            reason="benchmark_metrics_target must be a non-empty object",
        )
        if isinstance(targets, dict):
            for key in ("mAP50_minimum", "mAP50_95_minimum"):
                value = targets.get(key)
                _check(
                    report,
                    f"target_{key}",
                    isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0,
                    expected="number in [0, 1]",
                    actual=value,
                    reason=f"{key} must be a number between 0 and 1",
                )

        zones = data.get("spatial_zones")
        _check(
            report,
            "spatial_zones",
            isinstance(zones, list) and bool(zones),
            expected="non-empty list of zone names",
            actual=zones,
            reason="spatial_zones must be a non-empty list",
        )

        if detector_classes_path is not None:
            detector_classes = _load_detector_classes(Path(detector_classes_path))
            if detector_classes is None:
                report.outcomes.append(
                    CaseOutcome(
                        case_id="detector_classes",
                        status="skipped",
                        reason=f"detector class file unavailable: {detector_classes_path}",
                    )
                )
            else:
                # Compare canonical names: the golden set uses hyphenated/
                # plural aliases (e.g. "safety-helmet", "pallets") while the
                # detector config uses underscore/singular names. The alias
                # map in evals.harness covers these known variants.
                golden = {canonical_class_name(name) for name in cleaned}
                detector = {canonical_class_name(name) for name in detector_classes}
                only_golden = sorted(golden - detector)
                only_detector = sorted(detector - golden)
                _check(
                    report,
                    "detector_class_consistency",
                    not only_golden and not only_detector,
                    expected="same class set as detector",
                    actual={"only_in_golden": only_golden, "only_in_detector": only_detector},
                    reason="class lists differ between the golden set and the detector",
                )

    # Honest metric availability: nothing here can be measured from this file.
    report.metrics.update(
        {
            "measured": False,
            "map50": None,
            "map50_95": None,
            "inference_fps": None,
            "inference_latency_p95_ms": None,
            "metric_availability": "unavailable",
        }
    )
    report.notes.append(
        "No labelled detection ground truth or predictions are present; mAP, FPS, "
        "and latency are benchmark targets, not measured values."
    )
    return report


def evaluate_vision_golden_file(
    path: Path | str,
    *,
    detector_classes_path: Optional[Path | str] = None,
) -> EvalReport:
    import json

    file_path = Path(path)
    if not file_path.exists():
        report = EvalReport(name="vision_dataset")
        report.outcomes.append(
            CaseOutcome(
                case_id="dataset_file",
                status=INVALID,
                reason=f"dataset not found: {file_path}",
            )
        )
        report.metrics.update({"measured": False, "map50": None, "map50_95": None})
        return report
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as err:  # noqa: BLE001
        report = EvalReport(name="vision_dataset")
        report.outcomes.append(
            CaseOutcome(
                case_id="dataset_file",
                status=INVALID,
                reason=f"dataset could not be parsed: {err}",
            )
        )
        report.metrics.update({"measured": False, "map50": None, "map50_95": None})
        return report
    return evaluate_vision_dataset(data, detector_classes_path=detector_classes_path)
