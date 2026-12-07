"""M4.3 Query router verification and labelled-set accuracy tests."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.eval_router import evaluate_query_router
from agentic.router import route_query


def test_query_router_covers_all_routes_including_no_retrieval_general():
    """Verify router distinguishes vision, policy, database, multimodal, hybrid, and general."""
    assert route_query("Hello! Good morning.")["route"] == "general"
    assert route_query("What does Clause 3.1 say about pallet stacking height?")["route"] == "policy"
    assert route_query("Show me all detections and bounding boxes for forklift in Zone B.")["route"] == "vision"
    assert route_query("How many sites do we currently have registered in our database?")["route"] == "database"
    assert route_query("Did Site 12 pass the walkway clearance rule this week, and show me the evidence.")["route"] == "hybrid"
    assert route_query("Is this arrangement acceptable?", has_image=True)["route"] == "multimodal"


def test_query_router_accuracy_measured_on_labelled_golden_set(monkeypatch):
    """Verify labelled golden set accuracy >= 80% both normally and in offline heuristic mode."""
    acc_default = evaluate_query_router()
    assert acc_default == 100.0

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    from app.config.settings import reload_settings

    reload_settings()
    try:
        acc_offline = evaluate_query_router()
        assert acc_offline == 100.0
    finally:
        monkeypatch.undo()
        reload_settings()
