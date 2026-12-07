"""Tests for Feature 7.1: Golden Test Sets (Vision, Retrieval, Agent)."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.validate_golden_sets import validate_all_golden_sets


def test_all_three_golden_sets_are_complete_and_valid():
    summary = validate_all_golden_sets()
    assert summary["vision_images"] == 48
    assert summary["vision_videos"] == 6
    assert summary["vision_classes_covered"] == 16
    assert summary["retrieval_questions"] == 15
    assert summary["agent_questions"] == 13
