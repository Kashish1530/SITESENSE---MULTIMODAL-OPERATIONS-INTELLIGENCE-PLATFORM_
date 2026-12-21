"""Tests for Feature 8.4: Idempotent single-command demo seed script."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import SessionLocal  # noqa: E402
from scripts.seed_demo import run_demo_seed, verify_trained_models  # noqa: E402


def test_m8_4_seed_demo_populates_sites_users_policies_models_and_completed_inspections(tmp_path: Path):
    model_info = verify_trained_models()
    assert model_info["models_found"] >= 1
    assert model_info["primary_ready"] is True

    db = SessionLocal()
    try:
        res1 = run_demo_seed(
            db,
            storage_dir=tmp_path / "storage",
            reports_dir=tmp_path / "reports",
        )
        assert res1["sites_count"] >= 3
        assert res1["users_count"] >= 4
        assert res1["policies_count"] >= 2
        assert res1["policy_chunks_count"] >= 4
        assert res1["rules_count"] >= 2
        assert res1["completed_inspections_count"] >= 4
        assert res1["trained_models"]["primary_ready"] is True

        # Idempotent re-run must not duplicate rows or fail
        res2 = run_demo_seed(
            db,
            storage_dir=tmp_path / "storage",
            reports_dir=tmp_path / "reports",
        )
        assert res2["completed_inspections_count"] == res1["completed_inspections_count"]
    finally:
        db.close()
