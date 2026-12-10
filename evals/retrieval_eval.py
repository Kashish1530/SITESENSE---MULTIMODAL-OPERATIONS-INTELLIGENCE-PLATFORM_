"""Retrieval quality evaluation for the policy golden set.

Metrics are computed only over valid, evaluated cases:
* ``top1_accuracy`` - expected clause is the first retrieved clause.
* ``recall_at_k``   - expected clause appears anywhere in the top-k.
* ``mrr``           - mean reciprocal rank of the expected clause.
* ``policy_match_rate`` - expected policy appears in any retrieved hit (when
  the case declares ``expected_policy``).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from evals.harness import (
    CaseOutcome,
    EvalReport,
    FAILED,
    INVALID,
    PASSED,
    Timer,
    validate_case,
)

RetrieveFn = Callable[[str, int], Sequence[Any]]


def _normalise(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _clause_id(hit: Any) -> Optional[str]:
    if isinstance(hit, dict):
        for key in ("clause_id", "clause", "id"):
            if hit.get(key):
                return _normalise(hit[key])
        return None
    return _normalise(hit)


def _policy(hit: Any) -> Optional[str]:
    if isinstance(hit, dict):
        for key in ("expected_policy", "policy", "policy_document", "document"):
            if hit.get(key):
                return _normalise(hit[key])
    return None


def evaluate_retrieval(
    cases: Sequence[Any],
    retrieve_fn: RetrieveFn,
    *,
    k: int = 5,
    threshold: Optional[float] = 60.0,
    name: str = "retrieval",
    notes: Optional[Sequence[str]] = None,
) -> EvalReport:
    report = EvalReport(name=name, threshold=threshold, threshold_metric="recall_at_k")
    if notes:
        report.notes.extend(notes)

    reciprocal_ranks: List[float] = []
    policy_checks: List[bool] = []
    seen_ids: set = set()

    with Timer(report):
        for index, raw in enumerate(cases, start=1):
            case, reason, case_id = validate_case(
                raw,
                required=("question",),
                index=index,
                seen_ids=seen_ids,
            )
            if reason is not None or case is None:
                report.outcomes.append(
                    CaseOutcome(case_id=case_id, status=INVALID, reason=reason)
                )
                continue

            expected_clause = _normalise(case.get("expected_clause_id"))
            if not expected_clause:
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=INVALID,
                        reason="missing required field: expected_clause_id",
                    )
                )
                continue

            question = str(case["question"])
            expected_policy = _normalise(case.get("expected_policy")) or None

            try:
                hits = list(retrieve_fn(question, k) or [])[:k]
            except Exception as err:  # noqa: BLE001
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=FAILED,
                        expected=expected_clause,
                        reason=f"runner error: {type(err).__name__}: {err}",
                    )
                )
                continue

            clause_ids = [cid for cid in (_clause_id(hit) for hit in hits) if cid]
            rank = None
            for position, cid in enumerate(clause_ids, start=1):
                if cid == expected_clause:
                    rank = position
                    break

            if expected_policy is not None:
                policy_found = any(
                    expected_policy in (policy or "") for policy in (_policy(h) for h in hits)
                )
                policy_checks.append(policy_found)

            if rank is not None:
                reciprocal_ranks.append(1.0 / rank)
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=PASSED,
                        expected=expected_clause,
                        actual=clause_ids,
                        detail={"rank": rank, "question": question},
                    )
                )
            else:
                reciprocal_ranks.append(0.0)
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=FAILED,
                        expected=expected_clause,
                        actual=clause_ids,
                        reason="expected clause not found in top-k",
                        detail={"question": question},
                    )
                )

    evaluated = report.evaluated
    top1 = sum(1 for rr in reciprocal_ranks if rr == 1.0)
    report.metrics.update(
        {
            "recall_at_k": (len([rr for rr in reciprocal_ranks if rr > 0]) / evaluated)
            if evaluated
            else None,
            "top1_accuracy": (top1 / evaluated) if evaluated else None,
            "mrr": (sum(reciprocal_ranks) / evaluated) if evaluated else None,
            "policy_match_rate": (
                sum(1 for ok in policy_checks if ok) / len(policy_checks)
                if policy_checks
                else None
            ),
            "k": k,
            "evaluated_cases": evaluated,
            "invalid_cases": report.invalid,
        }
    )
    if evaluated == 0:
        report.notes.append("No valid retrieval cases were evaluated.")
    if report.invalid:
        report.notes.append(
            f"{report.invalid} case(s) were invalid and excluded from the denominator."
        )
    return report
