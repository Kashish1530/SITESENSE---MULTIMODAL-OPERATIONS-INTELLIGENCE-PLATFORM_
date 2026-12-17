"""Tests for Feature 4.1: Central Tool Registry, Typed JSON Schemas & Argument Validation."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft7Validator, SchemaError

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agentic.security import ToolContext, reset_tool_context, set_tool_context
from agentic.tools import registry
from agentic.tools.registry import ToolRegistry


def test_central_registry_has_at_least_six_valid_domain_tools():
    tool_names = registry.list_tool_names()
    schemas = registry.get_all_schemas()

    core_tools = {
        "search_policies",
        "analyse_media",
        "query_database",
        "generate_report",
        "raise_ticket",
        "review_extractions",
    }
    assert len(tool_names) >= 6
    assert core_tools.issubset(set(tool_names))
    assert len(schemas) == len(tool_names)

    for schema in schemas:
        assert schema["type"] == "function"
        fn = schema["function"]
        assert isinstance(fn["name"], str) and fn["name"]
        assert isinstance(fn["description"], str) and len(fn["description"].strip()) >= 10
        params = fn["parameters"]
        assert params["type"] == "object"
        assert isinstance(params["properties"], dict)
        Draft7Validator.check_schema(params)


def test_registry_rejects_invalid_registration_schemas():
    local_reg = ToolRegistry()

    with pytest.raises(ValueError):
        local_reg.register(name="", description="desc", parameters={"type": "object", "properties": {}})

    with pytest.raises(ValueError):
        local_reg.register(name="t1", description="   ", parameters={"type": "object", "properties": {}})

    with pytest.raises(ValueError):
        local_reg.register(name="t2", description="desc", parameters={"type": "string"})

    with pytest.raises(SchemaError):
        local_reg.register(
            name="t3",
            description="desc",
            parameters={"type": "object", "properties": {"x": {"type": "not_a_json_type"}}},
        )


def test_registry_validates_arguments_before_executing_tool():
    # Merged registry authorizes before validation; an authenticated admin
    # context is required to reach argument validation at all.
    token = set_tool_context(
        ToolContext.create(user_id="admin-1", role="admin", all_sites=True)
    )
    try:
        _validate_arguments()
    finally:
        reset_tool_context(token)


def _validate_arguments():
    # Missing required field
    res_missing = registry.execute("query_database", {})
    assert res_missing["success"] is False
    assert "validation failed" in res_missing["error"].lower()

    res_missing_ticket = registry.execute("raise_ticket", {"finding_id": "abc"})
    assert res_missing_ticket["success"] is False
    assert "validation failed" in res_missing_ticket["error"].lower()

    # Wrong parameter type
    res_bad_type = registry.execute("search_policies", {"query": 999})
    assert res_bad_type["success"] is False
    assert "validation failed" in res_bad_type["error"].lower()

    res_bad_bool = registry.execute("generate_report", {"inspection_id": "123", "export_pdf": "yes"})
    assert res_bad_bool["success"] is False
    assert "validation failed" in res_bad_bool["error"].lower()

    # Unknown parameter rejected
    res_extra = registry.execute("search_policies", {"query": "helmet", "unknown_arg": True})
    assert res_extra["success"] is False
    assert "validation failed" in res_extra["error"].lower()

    # Non-dict args rejected
    res_nondict = registry.execute("search_policies", ["helmet"])  # type: ignore[arg-type]
    assert res_nondict["success"] is False
    assert "expected object" in res_nondict["error"].lower()


def test_adding_new_tool_requires_no_changes_to_agent_core(monkeypatch):
    import agentic.core as core_mod

    @registry.register(
        name="check_sensor_calibration",
        description="Checks whether a facility IoT calibration badge is current for a given site.",
        parameters={
            "type": "object",
            "properties": {
                "site_code": {"type": "string", "description": "Facility identifier such as Site 7."},
                "include_history": {"type": "boolean", "description": "Whether to return prior calibration dates."},
            },
            "required": ["site_code"],
        },
    )
    def check_sensor_calibration(site_code: str, include_history: bool = False):
        return {"site_code": site_code, "calibrated": True, "include_history": include_history}

    try:
        assert "check_sensor_calibration" in registry.list_tool_names()
        seen_tools_sent_to_llm = []
        call_counter = {"n": 0}

        class _FakeCompletions:
            def create(self, **kwargs):
                if "tools" in kwargs:
                    seen_tools_sent_to_llm.extend(s["function"]["name"] for s in kwargs["tools"])
                    call_counter["n"] += 1
                    if call_counter["n"] == 1:
                        return SimpleNamespace(
                            usage=SimpleNamespace(total_tokens=20),
                            choices=[
                                SimpleNamespace(
                                    message=SimpleNamespace(
                                        content="",
                                        tool_calls=[
                                            SimpleNamespace(
                                                id="call_new_tool_1",
                                                function=SimpleNamespace(
                                                    name="check_sensor_calibration",
                                                    arguments=json.dumps({"site_code": "Site 7", "include_history": True}),
                                                ),
                                            )
                                        ],
                                    )
                                )
                            ],
                        )
                return SimpleNamespace(
                    usage=SimpleNamespace(total_tokens=15),
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="Sensor calibration for Site 7 is current.",
                                tool_calls=None,
                            )
                        )
                    ],
                )

        class _FakeGroq:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=_FakeCompletions())

        monkeypatch.setattr(core_mod, "Groq", _FakeGroq)
        # LLM clients are built in genai.llm_client (multi-provider fallback layer).
        monkeypatch.setattr("genai.llm_client._make_groq_client", lambda *a, **kw: _FakeGroq())
        monkeypatch.setattr(core_mod, "route_query", lambda *a, **kw: {"route": "database", "confidence": 0.99})
        monkeypatch.setattr(core_mod, "has_indexed_knowledge_pdfs", lambda: True)

        agent = core_mod.SiteSenseAgent()
        agent.api_key = "test-groq-key"
        out = agent.run(
            "Check sensor calibration for Site 7",
            user_id="admin-1",
            user_role="admin",
            use_cache=False,
            log_run=False,
        )

        assert "check_sensor_calibration" in seen_tools_sent_to_llm
        assert [t["tool"] for t in out["tools_called"]] == ["check_sensor_calibration"]
        assert out["tools_called"][0]["result"] == {
            "site_code": "Site 7",
            "calibrated": True,
            "include_history": True,
        }
        assert "current" in out["answer"].lower()
    finally:
        registry.unregister("check_sensor_calibration")
