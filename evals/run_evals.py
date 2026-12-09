"""
Single-command CLI runner for SiteSense Feature 7.2 (Automated eval harness).

Usage from repo root:
    python evals/run_evals.py
"""

import argparse
import json
from pathlib import Path
import sys
import warnings

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Keep clean terminal metrics output free of upstream deprecation noise.
warnings.filterwarnings("ignore", category=FutureWarning, module="fitz")

from evals.harness import (  # noqa: E402
    DEFAULT_REPORT_OUTPUT,
    format_metrics_table,
    run_eval_harness,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run SiteSense vision, retrieval, agent, and extraction evaluation suites."
    )
    parser.add_argument(
        "--weights",
        type=str,
        default=None,
        help="Optional path to YOLO .pt weights for live vision mAP scoring.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(DEFAULT_REPORT_OUTPUT),
        help="Path to write full JSON metrics report.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Also print JSON report after the metrics table.",
    )
    parser.add_argument("--skip-vision", action="store_true", help="Skip vision mAP suite.")
    parser.add_argument("--skip-retrieval", action="store_true", help="Skip retrieval Recall@5 suite.")
    parser.add_argument("--skip-agent", action="store_true", help="Skip routing + answer suite.")
    parser.add_argument("--skip-extraction", action="store_true", help="Skip per-field extraction suite.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Offline smoke mode: skips DB/LLM calls (runs vision dataset check, router accuracy, and extraction benchmark).",
    )
    args = parser.parse_args()

    out_path = Path(args.output) if args.output else None
    report = run_eval_harness(
        weights_path=args.weights,
        skip_vision=args.skip_vision,
        skip_retrieval=args.skip_retrieval,
        skip_agent=args.skip_agent,
        skip_extraction=args.skip_extraction,
        offline=args.offline,
        output_path=out_path,
    )
    print(format_metrics_table(report))
    if out_path is not None:
        print(f"Saved detailed metrics JSON to: {out_path}")
    if args.json:
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
