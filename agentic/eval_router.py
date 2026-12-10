"""
SITESENSE - Query Router Benchmark (Feature 4.3)
Acceptance Criteria:
"Routing accuracy measured on a labelled question set, reported as its own number."

This module is a thin CLI wrapper around :mod:`evals.router_eval`. The harness
validates every case, reports passed/failed/skipped/invalid separately, and uses
an explicit accuracy denominator (passed + failed).

Set ``SITESENSE_EVAL_LIVE=1`` to allow the Groq-backed classifier. By default the
router runs in deterministic offline mode so repeated runs are comparable.
"""

import os
import sys
from contextlib import nullcontext
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from evals.harness import load_cases, write_report  # noqa: E402
from evals.router_eval import evaluate_router, route_with_agent  # noqa: E402
from evals.run_all import _without_groq_key  # noqa: E402
from agentic.guardrails import check_input_guardrail  # noqa: E402

TEST_SET_PATH = PROJECT_ROOT / "evals" / "golden_sets" / "agent_test_set.json"
REPORT_DIR = PROJECT_ROOT / "reports" / "evals"


def evaluate_query_router(threshold: float = 80.0, live: bool = None):
    print("=" * 80)
    print("         SITESENSE - QUERY ROUTER ACCURACY BENCHMARK (FEATURE 4.3)")
    print("=" * 80)

    cases = load_cases(TEST_SET_PATH)
    if live is None:
        live = os.getenv("SITESENSE_EVAL_LIVE") == "1"

    mode_note = (
        "Router mode: live (Groq classifier may be used for ambiguous cases)."
        if live
        else "Router mode: offline deterministic heuristics (GROQ_API_KEY hidden)."
    )

    context = nullcontext() if live else _without_groq_key()
    with context:
        report = evaluate_router(
            cases,
            route_with_agent,
            check_input_guardrail,
            threshold=threshold,
            name="router",
            notes=[mode_note],
        )

    print(report.to_markdown())
    paths = write_report(report, REPORT_DIR)
    print(f"Machine-readable report: {paths['json']}")

    accuracy = (report.accuracy or 0.0) * 100.0
    assert report.threshold_passed, (
        f"Router accuracy {accuracy:.1f}% is below the {threshold:.1f}% threshold "
        f"(passed={report.passed}, failed={report.failed}, "
        f"skipped={report.skipped}, invalid={report.invalid})."
    )
    print("-> ACCEPTANCE CRITERIA FOR FEATURE 4.3 PASSED!\n")
    return accuracy


if __name__ == "__main__":
    evaluate_query_router()
