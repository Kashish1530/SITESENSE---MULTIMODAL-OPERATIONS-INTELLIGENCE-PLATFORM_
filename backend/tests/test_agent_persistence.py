"""M7.2 tests for the agent runtime's trace/honesty hooks.

Updated for the merged (harsh) runtime: the legacy ``_cost_estimate`` /
``_tool_status`` helpers and the ``persist_run`` flag were replaced by
``resolve_token_cost_breakdown`` and the ``log_run`` flag in
``agentic.core``. Tool execution status is now recorded inline by the
agent loop ("success"/"error") and is covered end-to-end by the
streaming-chat tests.
"""

from __future__ import annotations

import agentic.core as core
from agentic.core import SiteSenseAgent, resolve_token_cost_breakdown


def test_cost_breakdown_uses_configured_pricing_for_estimated_tokens():
    meta = resolve_token_cost_breakdown(
        prompt_text="What was detected at Site 7?",
        output_text="One forklift detection.",
        total_tokens=1000,
        cost_per_1k_tokens=0.003,
    )
    assert meta["total_tokens"] == 1000
    assert meta["cost_usd"] == 0.003
    assert meta["cost_source"] == "estimated"
    assert meta["token_source"] == "estimated"


def test_cost_breakdown_without_configured_rate_is_unavailable():
    meta = resolve_token_cost_breakdown(
        prompt_text="What was detected at Site 7?",
        output_text="One forklift detection.",
        total_tokens=1000,
    )
    assert meta["total_tokens"] == 1000
    assert meta["cost_usd"] is None
    assert meta["cost_source"] == "unavailable"


def test_cost_breakdown_uses_configured_pricing():
    meta = resolve_token_cost_breakdown(
        prompt_text="question",
        output_text="answer",
        total_tokens=2000,
        cost_per_1k_tokens=0.5,
    )
    assert meta["cost_usd"] == 1.0
    assert meta["cost_source"] == "estimated"


def test_zero_pricing_is_an_explicit_zero_rate():
    meta = resolve_token_cost_breakdown(
        prompt_text="question",
        output_text="answer",
        total_tokens=1000,
        cost_per_1k_tokens=0,
    )
    assert meta["cost_usd"] == 0.0


def test_zero_tokens_report_zero_cost():
    meta = resolve_token_cost_breakdown(prompt_text="", output_text="", total_tokens=0)
    assert meta["total_tokens"] == 0
    assert meta["cost_usd"] == 0.0
    assert meta["cost_source"] == "zero"


def test_provider_usage_is_reported_with_provider_provenance():
    meta = resolve_token_cost_breakdown(
        prompt_tokens=400,
        completion_tokens=600,
        total_tokens=1000,
        provider_usage_seen=True,
    )
    assert meta["prompt_tokens"] == 400
    assert meta["completion_tokens"] == 600
    assert meta["total_tokens"] == 1000
    assert meta["token_source"] == "provider"


def test_log_run_flag_controls_the_direct_neon_writer(monkeypatch):
    calls = []

    def fake_log(*args, **kwargs):
        calls.append(kwargs)
        return "run-1"

    monkeypatch.setattr(core, "log_agent_run_to_neon", fake_log)

    no_log = SiteSenseAgent().run("hello", log_run=False)
    assert no_log["route"] == "general"
    assert no_log["audit_run_id"] is None
    assert calls == []

    logged = SiteSenseAgent().run("hello", log_run=True)
    assert logged["audit_run_id"] == "run-1"
    assert len(calls) == 1
