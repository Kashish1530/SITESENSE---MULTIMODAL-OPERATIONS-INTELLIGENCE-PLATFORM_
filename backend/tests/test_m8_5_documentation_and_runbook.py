"""Tests for Feature 8.5: Documentation & Operational Runbook completeness."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_m8_5_readme_and_runbook_cover_all_required_guides():
    readme_path = REPO_ROOT / "README.md"
    runbook_path = REPO_ROOT / "docs" / "runbook.md"
    assert readme_path.is_file()
    assert runbook_path.is_file()
    assert (REPO_ROOT / "docs" / "pii_policy.md").is_file()
    assert (REPO_ROOT / "docs" / "configuration.md").is_file()

    readme = readme_path.read_text(encoding="utf-8").lower()
    runbook = runbook_path.read_text(encoding="utf-8").lower()

    for topic in (
        "architecture",
        "docker compose up",
        "seed_demo.py",
        "/docs",
        "openapi",
        "retrain",
        "how to add a compliance rule",
        "how to add a site",
        "docs/runbook.md",
    ):
        assert topic in readme, f"README missing section/reference for '{topic}'"

    for failure_mode in (
        "postgresql",
        "redis",
        "minio",
        "stuck",
        "cuda",
        "rate limit",
        "regression gate",
        "pii",
    ):
        assert failure_mode in runbook, f"Runbook missing recovery procedure for '{failure_mode}'"
