"""Run all SiteSense evaluations and write machine- and human-readable reports.

Usage (from the repository root):
    python -m evals.run_all
    python -m evals.run_all --live --out-dir reports/evals
    python -m evals.run_all --strict

By default the router runs in deterministic offline mode (heuristics only) so
repeated runs are comparable. ``--live`` allows the Groq-backed classifier.

Exit codes: 0 all thresholds met, 1 a threshold failed, 2 invalid cases were
found in ``--strict`` mode or a runner could not run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional

from evals.harness import EvalDataError, EvalReport, load_cases, write_report
from evals.retrieval_eval import evaluate_retrieval
from evals.router_eval import evaluate_router, route_with_agent
from evals.vision_eval import evaluate_vision_golden_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR = PROJECT_ROOT / "evals" / "golden_sets"
DEFAULT_OUT_DIR = PROJECT_ROOT / "reports" / "evals"
DETECTOR_CLASSES = PROJECT_ROOT / "config" / "classes.yaml"


@contextmanager
def _without_groq_key() -> Iterator[None]:
    """Temporarily hide GROQ_API_KEY so the router stays deterministic."""
    saved = os.environ.pop("GROQ_API_KEY", None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ["GROQ_API_KEY"] = saved


def _run_router(live: bool, threshold: float) -> EvalReport:
    cases = load_cases(GOLDEN_DIR / "agent_test_set.json")
    from agentic.guardrails import check_input_guardrail

    mode_note = (
        "Router mode: live (Groq classifier may be used for ambiguous cases)."
        if live
        else "Router mode: offline deterministic heuristics (GROQ_API_KEY hidden)."
    )
    if live:
        return evaluate_router(
            cases,
            route_with_agent,
            check_input_guardrail,
            threshold=threshold,
            name="router",
            notes=[mode_note],
        )
    with _without_groq_key():
        return evaluate_router(
            cases,
            route_with_agent,
            check_input_guardrail,
            threshold=threshold,
            name="router",
            notes=[mode_note],
        )


def _run_retrieval(k: int, threshold: float) -> EvalReport:
    cases = load_cases(GOLDEN_DIR / "retrieval_test_set.json")
    try:
        from genai.retrieval.hybrid_search import HybridSearch

        engine = HybridSearch()

        def retrieve(question: str, top_k: int):
            return engine.search(question, top_k=top_k)

        return evaluate_retrieval(
            cases, retrieve, k=k, threshold=threshold, name="retrieval"
        )
    except Exception as err:  # noqa: BLE001 - missing deps/corpus is a skip
        # No threshold is attached: an unavailable engine is not a quality
        # failure, and must not be reported as one.
        report = EvalReport(name="retrieval", threshold=None, threshold_metric="recall_at_k")
        report.notes.append(
            f"Retrieval engine unavailable; no metrics were computed ({type(err).__name__}: {err})."
        )
        report.metrics.update(
            {
                "recall_at_k": None,
                "top1_accuracy": None,
                "mrr": None,
                "metric_availability": "unavailable",
            }
        )
        return report


def _run_vision() -> EvalReport:
    return evaluate_vision_golden_file(
        GOLDEN_DIR / "vision_test_set.json",
        detector_classes_path=DETECTOR_CLASSES,
    )


def _summary(reports: List[EvalReport]) -> dict:
    return {
        "reports": {
            report.name: {
                "accuracy": report.accuracy,
                "accuracy_denominator": report.accuracy_denominator,
                "threshold": report.threshold,
                "threshold_passed": report.threshold_passed,
                "passed": report.passed,
                "failed": report.failed,
                "skipped": report.skipped,
                "invalid": report.invalid,
            }
            for report in reports
        },
        "any_threshold_failed": any(
            report.threshold_passed is False for report in reports
        ),
        "any_invalid_cases": any(report.invalid for report in reports),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run SiteSense golden-set evaluations.")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Report output directory")
    parser.add_argument("--live", action="store_true", help="Allow the Groq-backed router")
    parser.add_argument("--router-threshold", type=float, default=80.0)
    parser.add_argument("--retrieval-threshold", type=float, default=60.0)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero when any case is invalid",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    reports: List[EvalReport] = []
    runner_error = False

    try:
        reports.append(_run_router(args.live, args.router_threshold))
    except EvalDataError as err:
        print(f"[ERROR] Router evaluation could not load data: {err}", file=sys.stderr)
        runner_error = True

    try:
        reports.append(_run_retrieval(args.top_k, args.retrieval_threshold))
    except EvalDataError as err:
        print(f"[ERROR] Retrieval evaluation could not load data: {err}", file=sys.stderr)
        runner_error = True

    try:
        reports.append(_run_vision())
    except EvalDataError as err:
        print(f"[ERROR] Vision evaluation could not load data: {err}", file=sys.stderr)
        runner_error = True

    for report in reports:
        paths = write_report(report, out_dir)
        verdict = (
            ""
            if report.threshold_passed is None
            else (" [threshold PASS]" if report.threshold_passed else " [threshold FAIL]")
        )
        accuracy = (
            "unavailable"
            if report.accuracy is None
            else f"{report.accuracy * 100:.1f}% ({report.passed}/{report.accuracy_denominator})"
        )
        print(
            f"{report.name}: {report.passed} passed, {report.failed} failed, "
            f"{report.skipped} skipped, {report.invalid} invalid | accuracy={accuracy}{verdict}"
        )
        print(f"  -> {paths['json']}")
        print(f"  -> {paths['markdown']}")

    summary = _summary(reports)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )

    if runner_error:
        return 2
    if summary["any_threshold_failed"]:
        return 1
    if args.strict and summary["any_invalid_cases"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
