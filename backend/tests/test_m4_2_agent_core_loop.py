"""M4.2 Agent core loop (ReAct 3-sequential-tool trace, caps, timeout, cost ceiling) tests."""

import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agentic.core import SiteSenseAgent
from agentic.tools import registry


def _make_tool_response(tool_name: str, args: dict, thought: str = "", tokens: int = 250):
    call = SimpleNamespace(
        id=f"call_{tool_name}_{args.get('step', 'x')}",
        function=SimpleNamespace(name=tool_name, arguments=json.dumps(args)),
    )
    msg = SimpleNamespace(content=thought, tool_calls=[call])
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg)],
        usage=SimpleNamespace(total_tokens=tokens),
    )


def _make_text_response(text: str, tokens: int = 150):
    msg = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg)],
        usage=SimpleNamespace(total_tokens=tokens),
    )


def test_agent_core_loop_runs_three_sequential_tools_with_full_trace(monkeypatch):
    """Verify Reason-Act-Observe executes 3 sequential tools and exposes every step in trace."""
    monkeypatch.setattr(
        "agentic.tools.search_policies.search_policies",
        lambda query, clause_id=None: {
            "found": True,
            "count": 1,
            "results": [
                {
                    "source_file": "Warehouse_Walkway_Policy.pdf",
                    "page_number": 2,
                    "section_heading": "Clause 2.1",
                    "summary": "Walkways must keep 1.2m clear clearance.",
                }
            ],
        },
    )
    monkeypatch.setattr(
        "agentic.tools.analyse_media.analyse_media",
        lambda site_id=None, inspection_id=None, class_name=None: {
            "success": True,
            "found": True,
            "count": 1,
            "detections": [
                {
                    "site": "Site 7",
                    "class_name": "pallet",
                    "zone": "Walkway A",
                    "confidence": 0.94,
                    "annotated_evidence_url": "/media/123?annotated=true",
                }
            ],
        },
    )

    @registry.register(
        name="_m42_raise_ticket_probe",
        description="Test remediation ticket tool.",
        parameters={
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    )
    def _m42_raise_ticket_probe(reason: str):
        return {"ticket_id": "TCK-M42-001", "status": "proposed", "reason": reason}

    observed_tool_messages_per_turn = []

    class SequentialThreeToolLLM:
        def __init__(self):
            self.turn = 0

        @property
        def chat(self):
            outer = self

            class Completions:
                def create(self, **kwargs):
                    outer.turn += 1
                    msgs = kwargs.get("messages", [])
                    tool_msgs = [m for m in msgs if m.get("role") == "tool"]
                    observed_tool_messages_per_turn.append([m["name"] for m in tool_msgs])

                    if outer.turn == 1:
                        return _make_tool_response(
                            "search_policies",
                            {"query": "walkway clearance rule"},
                            thought="First check the walkway clearance policy.",
                        )
                    if outer.turn == 2:
                        assert tool_msgs[-1]["name"] == "search_policies"
                        return _make_tool_response(
                            "analyse_media",
                            {"site_id": "Site 7", "class_name": "pallet"},
                            thought="Next inspect visual detections at Site 7.",
                        )
                    if outer.turn == 3:
                        assert tool_msgs[-1]["name"] == "analyse_media"
                        return _make_tool_response(
                            "_m42_raise_ticket_probe",
                            {"reason": "Pallet in Walkway A at Site 7 violates Clause 2.1"},
                            thought="Violation confirmed; propose remediation ticket.",
                        )
                    assert [m["name"] for m in tool_msgs] == [
                        "search_policies",
                        "analyse_media",
                        "_m42_raise_ticket_probe",
                    ]
                    return _make_text_response(
                        "Site 7 violated [Warehouse_Walkway_Policy.pdf, Page 2] (pallet detected in Walkway A). "
                        "Proposed ticket TCK-M42-001 has been queued for approval."
                    )

            return SimpleNamespace(completions=Completions())

    try:
        agent = SiteSenseAgent(
            max_iterations=6,
            timeout_seconds=30.0,
            max_cost_usd=0.25,
            llm_client=SequentialThreeToolLLM(),
        )
        res = agent.run(
            question="Check the walkway policy, inspect Site 7 pallet detections, and raise a remediation ticket.",
            user_id="admin-1",
            user_role="admin",
            use_cache=False,
            log_run=False,
        )

        assert res["stop_reason"] == "completed"
        assert res["iterations"] == 4
        trace = res["tools_called"]
        assert [t["tool"] for t in trace] == [
            "search_policies",
            "analyse_media",
            "_m42_raise_ticket_probe",
        ]
        assert [t["step"] for t in trace] == [1, 2, 3]
        assert [t["iteration"] for t in trace] == [1, 2, 3]
        assert all(t["status"] == "success" for t in trace)
        assert all(t["thought"] for t in trace)
        assert all(isinstance(t["latency_ms"], float) for t in trace)
        assert observed_tool_messages_per_turn == [
            [],
            ["search_policies"],
            ["search_policies", "analyse_media"],
            ["search_policies", "analyse_media", "_m42_raise_ticket_probe"],
        ]
        assert "Warehouse_Walkway_Policy.pdf" in res["answer"]
        assert "TCK-M42-001" in res["answer"]
    finally:
        registry.unregister("_m42_raise_ticket_probe")


def test_agent_core_loop_enforces_iteration_cap_timeout_and_cost_ceiling():
    """Verify iteration cap, runtime timeout, and cost ceiling each stop the loop cleanly."""

    @registry.register(
        name="_m42_slow_echo",
        description="Echo tool with optional delay for loop limit testing.",
        parameters={
            "type": "object",
            "properties": {"delay": {"type": "number"}},
        },
    )
    def _m42_slow_echo(delay: float = 0.0):
        if delay > 0:
            time.sleep(delay)
        return {"ok": True}

    def make_infinite_loop_client(delay: float = 0.0, tokens_per_turn: int = 200):
        class LoopLLM:
            @property
            def chat(self):
                class Completions:
                    def create(self, **kwargs):
                        return _make_tool_response(
                            "_m42_slow_echo",
                            {"delay": delay},
                            thought="Keep probing.",
                            tokens=tokens_per_turn,
                        )

                return SimpleNamespace(completions=Completions())

        return LoopLLM()

    try:
        # 1. Iteration cap
        cap_agent = SiteSenseAgent(
            max_iterations=2,
            timeout_seconds=30.0,
            max_cost_usd=1.0,
            llm_client=make_infinite_loop_client(),
        )
        cap_res = cap_agent.run("Run loop probe", use_cache=False, log_run=False)
        assert cap_res["stop_reason"] == "iteration_cap"
        assert cap_res["iterations"] == 2
        assert len(cap_res["tools_called"]) == 2

        # 2. Cost ceiling ($0.005 max with 2000 tokens * $0.003/1k = $0.006 on step 1)
        cost_agent = SiteSenseAgent(
            max_iterations=6,
            timeout_seconds=30.0,
            max_cost_usd=0.005,
            cost_per_1k_tokens=0.003,
            llm_client=make_infinite_loop_client(tokens_per_turn=2000),
        )
        cost_res = cost_agent.run("Run cost probe", use_cache=False, log_run=False)
        assert cost_res["stop_reason"] == "cost_ceiling"
        assert cost_res["iterations"] == 1
        assert cost_res["cost"] >= 0.005

        # 3. Wall-clock timeout (0.08s ceiling with 0.06s tool sleep)
        timeout_agent = SiteSenseAgent(
            max_iterations=10,
            timeout_seconds=0.08,
            max_cost_usd=1.0,
            llm_client=make_infinite_loop_client(delay=0.06),
        )
        timeout_res = timeout_agent.run("Run timeout probe", use_cache=False, log_run=False)
        assert timeout_res["stop_reason"] == "timeout"
        assert timeout_res["iterations"] < 10
    finally:
        registry.unregister("_m42_slow_echo")
