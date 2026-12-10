"""M7.2 tests for the agent runtime's trace/honesty hooks."""

from __future__ import annotations

import agentic.core as core
from agentic.core import SiteSenseAgent, _cost_estimate, _tool_status


def test_tool_status_distinguishes_success_failure_and_blocked():
    assert _tool_status({"success": True, "result": {}}) == "success"
    assert _tool_status({"success": False, "error": "boom"}) == "failure"
    assert _tool_status({"success": False, "authorization_denied": True}) == "blocked"


def test_cost_is_unavailable_without_configured_pricing(monkeypatch):
    monkeypatch.delenv("SITESENSE_MODEL_COST_PER_1K_TOKENS", raising=False)
    cost, source = _cost_estimate(1000)
    assert source == "unavailable"
    # The legacy estimate is still returned for backward compatibility.
    assert cost == 0.003


def test_cost_is_calculated_when_pricing_is_configured(monkeypatch):
    monkeypatch.setenv("SITESENSE_MODEL_COST_PER_1K_TOKENS", "0.5")
    cost, source = _cost_estimate(2000)
    assert source == "calculated"
    assert cost == 1.0


def test_invalid_pricing_falls_back_to_unavailable(monkeypatch):
    monkeypatch.setenv("SITESENSE_MODEL_COST_PER_1K_TOKENS", "not-a-number")
    _cost, source = _cost_estimate(1000)
    assert source == "unavailable"


def test_persist_run_flag_controls_the_direct_neon_writer(monkeypatch):
    calls = []

    def fake_log(*args, **kwargs):
        calls.append(kwargs)
        return "run-1"

    monkeypatch.setattr(core, "log_agent_run_to_neon", fake_log)

    no_persist = SiteSenseAgent().run("hello", persist_run=False)
    assert no_persist["route"] == "general"
    assert no_persist["audit_run_id"] is None
    assert calls == []

    persisted = SiteSenseAgent().run("hello", persist_run=True)
    assert persisted["audit_run_id"] == "run-1"
    assert len(calls) == 1
