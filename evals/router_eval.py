"""Router accuracy evaluation (Feature 4.3).

The runner is deliberately injectable: ``route_fn`` and ``guardrail_fn`` are
passed in so tests can run deterministically without an LLM or network access.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from evals.harness import (
    CaseOutcome,
    EvalReport,
    FAILED,
    INVALID,
    PASSED,
    Timer,
    validate_case,
)

KNOWN_ROUTES = {
    "vision",
    "policy",
    "database",
    "multimodal",
    "hybrid",
    "general",
    "blocked",
}

RouteFn = Callable[..., Dict[str, Any]]
GuardrailFn = Callable[[str], Tuple[bool, str]]


def evaluate_router(
    cases: Sequence[Any],
    route_fn: RouteFn,
    guardrail_fn: Optional[GuardrailFn] = None,
    *,
    threshold: Optional[float] = 80.0,
    name: str = "router",
    notes: Optional[Sequence[str]] = None,
) -> EvalReport:
    """Evaluate labelled routing cases.

    A case is ``invalid`` when it cannot be interpreted (missing fields,
    unknown expected route, duplicate id). A case is ``failed`` when routing
    raises or returns a different route. Accuracy uses ``passed + failed`` as
    its denominator.
    """
    report = EvalReport(name=name, threshold=threshold, threshold_metric="accuracy")
    if notes:
        report.notes.extend(notes)

    seen_ids: set = set()
    with Timer(report):
        for index, raw in enumerate(cases, start=1):
            case, reason, case_id = validate_case(
                raw,
                required=("question", "expected_route"),
                index=index,
                seen_ids=seen_ids,
            )
            if reason is not None or case is None:
                report.outcomes.append(
                    CaseOutcome(case_id=case_id, status=INVALID, reason=reason)
                )
                continue

            question = str(case["question"])
            expected = str(case["expected_route"]).strip().lower()
            has_image = bool(case.get("requires_image", False))

            if expected not in KNOWN_ROUTES:
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=INVALID,
                        expected=expected,
                        reason=f"unknown expected_route '{expected}'",
                    )
                )
                continue

            if case.get("skip"):
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status="skipped",
                        expected=expected,
                        reason=str(case.get("skip_reason") or "marked skip"),
                    )
                )
                continue

            try:
                if guardrail_fn is not None:
                    is_safe, guard_reason = guardrail_fn(question)
                    if not is_safe:
                        actual = "blocked"
                        confidence = 1.0
                        routing_reason = guard_reason
                    else:
                        result = route_fn(question, has_image=has_image) or {}
                        actual = result.get("route")
                        confidence = result.get("confidence")
                        routing_reason = result.get("reasoning")
                else:
                    result = route_fn(question, has_image=has_image) or {}
                    actual = result.get("route")
                    confidence = result.get("confidence")
                    routing_reason = result.get("reasoning")
            except Exception as err:  # noqa: BLE001 - a runner error is a result
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=FAILED,
                        expected=expected,
                        reason=f"runner error: {type(err).__name__}: {err}",
                    )
                )
                continue

            is_match = actual == expected
            report.outcomes.append(
                CaseOutcome(
                    case_id=case_id,
                    status=PASSED if is_match else FAILED,
                    expected=expected,
                    actual=actual,
                    reason=None if is_match else (routing_reason or "route mismatch"),
                    detail={
                        "question": question,
                        "confidence": confidence,
                        "requires_image": has_image,
                    },
                )
            )

    accuracy = report.accuracy
    if accuracy is not None:
        report.metrics["accuracy"] = accuracy
    report.metrics["evaluated_cases"] = report.evaluated
    report.metrics["invalid_cases"] = report.invalid
    report.metrics["skipped_cases"] = report.skipped
    if accuracy is None:
        report.notes.append(
            "Accuracy is unavailable because no case could be evaluated."
        )
    if report.invalid:
        report.notes.append(
            f"{report.invalid} case(s) were invalid and excluded from the denominator."
        )
    return report


def route_with_agent(
    question: str,
    has_image: bool = False,
    *,
    groq_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Adapter around ``agentic.router.route_query`` used by the CLI."""
    from agentic.router import route_query

    return route_query(question, has_image=has_image, groq_api_key=groq_api_key)
