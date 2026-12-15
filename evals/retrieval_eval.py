"""Retrieval quality evaluation for the policy golden set.

Metrics are computed only over valid, evaluated cases:
* ``top1_accuracy`` - expected clause is the first retrieved clause.
* ``recall_at_k``   - expected clause appears anywhere in the top-k.
* ``mrr``           - mean reciprocal rank of the expected clause.
* ``policy_match_rate`` - expected policy appears in any retrieved hit (when
  the case declares ``expected_policy``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from evals.harness import (
    CaseOutcome,
    EvalReport,
    FAILED,
    INVALID,
    PASSED,
    SKIPPED,
    Timer,
    validate_case,
)

RetrieveFn = Callable[[str, int], Sequence[Any]]


def _normalise(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _normalise_clause(value: Any) -> str:
    text = _normalise(value)
    if text.startswith("clause "):
        text = text[len("clause "):].strip()
    return text


def _clause_id(hit: Any) -> Optional[str]:
    if isinstance(hit, dict):
        for key in ("clause_id", "clause", "id"):
            if hit.get(key):
                return _normalise_clause(hit[key])
        return None
    return _normalise_clause(hit)


def _policy(hit: Any) -> Optional[str]:
    if isinstance(hit, dict):
        for key in ("expected_policy", "policy", "policy_document", "document", "document_title"):
            if hit.get(key):
                return _normalise(hit[key])
    return None


def _source_key(source_file: Any, section_heading: Any, page_number: Any) -> str:
    return "|".join(
        [
            _normalise(Path(str(source_file or "")).name),
            _normalise(section_heading),
            str(page_number or "").strip(),
        ]
    )


def _hit_source_key(hit: Any) -> Optional[str]:
    if not isinstance(hit, dict):
        return None
    if not (hit.get("source_file") or hit.get("file_path")):
        return None
    return _source_key(
        hit.get("source_file") or hit.get("file_path"),
        hit.get("section_heading"),
        hit.get("page_number"),
    )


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

            expected_clause = _normalise_clause(case.get("expected_clause_id"))
            if not expected_clause:
                if case.get("should_refuse"):
                    # Refusal behaviour is a QA-layer property; top-k retrieval
                    # always returns candidates, so this case is not evaluable
                    # here. Skip (excluded from the denominator) rather than
                    # marking the golden case invalid.
                    report.outcomes.append(
                        CaseOutcome(
                            case_id=case_id,
                            status=SKIPPED,
                            reason="refusal case (should_refuse); not evaluable by retrieval top-k harness",
                        )
                    )
                    continue
                report.outcomes.append(
                    CaseOutcome(
                        case_id=case_id,
                        status=INVALID,
                        reason="missing required field: expected_clause_id",
                    )
                )
                continue

            expected_sources = {
                _source_key(src.get("source_file"), src.get("section_heading"), src.get("page_number"))
                for src in (case.get("expected_sources") or [])
                if isinstance(src, dict)
            }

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
            # The indexed corpus stores no clause ids on hits (only chunk_id,
            # source_file, section_heading, page_number), so fall back to
            # matching the case's expected_sources against hit identity.
            source_keys = [_hit_source_key(hit) for hit in hits]
            rank = None
            for position, hit in enumerate(hits, start=1):
                cid = _clause_id(hit)
                skey = source_keys[position - 1]
                if cid == expected_clause or (skey is not None and skey in expected_sources):
                    rank = position
                    break
            if not clause_ids:
                clause_ids = [skey for skey in source_keys if skey]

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
