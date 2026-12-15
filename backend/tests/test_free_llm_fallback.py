"""Tests for 100% free multi-provider LLM fallback and zero-cost turn optimizations."""

from pathlib import Path
import sys
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import agentic.router as router_mod
from agentic.core import SiteSenseAgent
from agentic.memory import ConversationMemory
from app.config.settings import reload_settings
from genai.llm_client import (
    LLMTarget,
    build_llm_targets,
    call_chat_completion,
    select_ollama_models,
)


def _fake_completion(text: str, tokens: int = 40):
    msg = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg)],
        usage=SimpleNamespace(total_tokens=tokens),
    )


def test_select_ollama_models_prefers_configured_and_tool_capable_models():
    installed = ["gemma4:12b", "qwen3.5:4b", "llama3.1:latest"]
    ordered = select_ollama_models(None, installed)
    assert ordered[0] == "llama3.1:latest"
    assert set(ordered) == set(installed)

    ordered_pref = select_ollama_models("qwen3.5:4b", installed)
    assert ordered_pref[0] == "qwen3.5:4b"


def test_build_llm_targets_and_failover_from_groq_429_to_gemini_or_ollama(monkeypatch):
    monkeypatch.setattr(
        "genai.llm_client.probe_ollama_models",
        lambda base_url=None, timeout=0.6: ["llama3.1:latest"],
    )
    monkeypatch.setattr(
        "genai.llm_client._make_groq_client",
        lambda key, timeout: SimpleNamespace(kind="groq", key=key),
    )
    monkeypatch.setattr(
        "genai.llm_client._make_openai_client",
        lambda key, base_url=None, timeout=45.0: SimpleNamespace(
            kind="gemini" if (base_url and "generativelanguage" in base_url) else "ollama",
            base_url=base_url,
        ),
    )

    targets = build_llm_targets(
        groq_api_key="gsk_test",
        groq_models=["openai/gpt-oss-20b"],
        gemini_api_key="AIza_test",
        gemini_models=["gemini-3.5-flash-lite"],
        ollama_base_url="http://localhost:11434",
        provider_order="auto",
    )
    assert [t.provider for t in targets] == ["groq", "gemini", "ollama"]

    targets_ollama_first = build_llm_targets(
        groq_api_key="gsk_test",
        groq_models=["openai/gpt-oss-20b"],
        gemini_api_key="AIza_test",
        gemini_models=["gemini-3.5-flash-lite"],
        ollama_base_url="http://localhost:11434",
        provider_order="ollama",
    )
    assert targets_ollama_first[0].provider == "ollama"

    calls = []

    class _RateLimitedGroq:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    calls.append(("groq", kwargs["model"]))
                    raise RuntimeError("Error code: 429 - rate_limit_exceeded on RPD")

    class _DeprecatedGemini404:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    calls.append(("gemini", kwargs["model"]))
                    raise RuntimeError("Error code: 404 - NOT_FOUND: model no longer available")

    class _WorkingOllama:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    calls.append(("ollama", kwargs["model"]))
                    return _fake_completion("Recovered cleanly on local Ollama.")

    manual_targets = [
        LLMTarget(
            provider="groq",
            model="openai/gpt-oss-20b",
            span_name="model.groq.openai/gpt-oss-20b",
            client=_RateLimitedGroq(),
        ),
        LLMTarget(
            provider="gemini",
            model="gemini-2.5-flash",
            span_name="model.gemini.gemini-2.5-flash",
            client=_DeprecatedGemini404(),
        ),
        LLMTarget(
            provider="ollama",
            model="llama3.1:latest",
            span_name="model.ollama.llama3.1:latest",
            client=_WorkingOllama(),
        ),
    ]
    resp, used_target = call_chat_completion(
        manual_targets,
        messages=[{"role": "user", "content": "hi"}],
    )
    assert used_target.provider == "ollama"
    assert resp.choices[0].message.content == "Recovered cleanly on local Ollama."
    assert calls == [
        ("groq", "openai/gpt-oss-20b"),
        ("gemini", "gemini-2.5-flash"),
        ("ollama", "llama3.1:latest"),
    ]


def test_agent_fails_over_from_groq_429_to_free_fallback_provider(monkeypatch):
    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: False)
    monkeypatch.setattr("agentic.core.log_agent_run_to_neon", lambda *a, **kw: None)

    class _Groq429:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("Error code: 429 - Rate limit reached (RPD)")

    class _OllamaOK:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return _fake_completion("Answered cleanly via local Ollama after Groq 429.", tokens=55)

    fake_targets = [
        LLMTarget(
            provider="groq",
            model="openai/gpt-oss-20b",
            span_name="model.groq.openai/gpt-oss-20b",
            client=_Groq429(),
        ),
        LLMTarget(
            provider="ollama",
            model="llama3.1:latest",
            span_name="model.ollama.llama3.1:latest",
            client=_OllamaOK(),
        ),
    ]
    monkeypatch.setattr("agentic.core.build_llm_targets", lambda **kw: list(fake_targets))

    agent = SiteSenseAgent(max_iterations=2)
    out = agent.run(
        "Explain site audit workflow briefly",
        session_id="test_free_failover",
        use_cache=False,
        log_run=False,
    )
    assert "local Ollama" in out["answer"]


def test_router_fast_path_covers_entity_lists_without_llm(monkeypatch):
    def _fail_if_called(*args, **kwargs):
        raise AssertionError("Router LLM call should not fire on fast-path queries")

    monkeypatch.setattr(router_mod, "build_llm_targets", _fail_if_called)

    assert router_mod.route_query("list of user of my company")["route"] == "database"
    assert router_mod.route_query("show all sites in my company")["route"] == "database"
    assert router_mod.route_query("list of required PPE in warehouse")["route"] == "policy"


def test_dual_memory_uses_extractive_toon_by_default_with_zero_llm_calls(monkeypatch):
    monkeypatch.setenv("TOON_PER_TURN_LLM_SUMMARY", "false")
    reload_settings()
    seen_use_llm = []

    def _spy_toon(turns, **kwargs):
        seen_use_llm.append(kwargs.get("use_llm"))
        return {"success": True, "toon": "turns[1]", "summary": "The user has discussed about safety.", "method": "toon_extractive"}

    monkeypatch.setattr("agentic.memory.summarize_session_with_toon", _spy_toon)
    mem = ConversationMemory()
    monkeypatch.setattr(mem, "get_user_long_term_memory", lambda *a, **kw: [])
    monkeypatch.setattr(mem, "build_memory_context_block", lambda **kw: "")

    mem.build_dual_memory_context(
        session_id="s1",
        user_id="u1",
        question="and last week?",
        session_history=[
            {"role": "user", "content": "How many inspections passed?"},
            {"role": "assistant", "content": "3 inspections passed."},
        ],
    )
    assert seen_use_llm == [False]
    monkeypatch.undo()
    reload_settings()


def test_auto_mode_skips_oversized_ollama_models_when_free_ram_low(monkeypatch):
    monkeypatch.setattr("genai.llm_client._free_ram_gb", lambda: 3.5)
    monkeypatch.setattr(
        "genai.llm_client.probe_ollama_models",
        lambda base_url=None, timeout=0.6: ["llama3.1:latest", "gemma4:12b", "qwen2.5:1.5b"],
    )
    monkeypatch.setattr(
        "genai.llm_client.probe_ollama_models_with_sizes",
        lambda base_url=None, timeout=0.6: [
            ("llama3.1:latest", 4.9),
            ("gemma4:12b", 8.0),
            ("qwen2.5:1.5b", 1.0),
        ],
    )
    monkeypatch.setattr(
        "genai.llm_client._make_openai_client",
        lambda key, base_url=None, timeout=45.0: SimpleNamespace(kind="ollama", timeout=timeout),
    )

    auto_targets = build_llm_targets(
        groq_api_key="",
        gemini_api_key="",
        ollama_base_url="http://localhost:11434",
        provider_order="auto",
        include_groq=False,
    )
    assert [t.model for t in auto_targets] == ["qwen2.5:1.5b"]
    assert auto_targets[0].client.timeout <= 20.0

    explicit_targets = build_llm_targets(
        groq_api_key="",
        gemini_api_key="",
        ollama_base_url="http://localhost:11434",
        provider_order="ollama",
        include_groq=False,
    )
    assert "llama3.1:latest" in [t.model for t in explicit_targets]


def test_agent_never_caches_timeout_and_recovers_policy_queries(monkeypatch):
    from agentic.tools import registry
    from genai.caching.cache_manager import cache_manager

    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr("agentic.core.log_agent_run_to_neon", lambda *a, **kw: None)
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, args: {
            "success": True,
            "result": {
                "found": True,
                "results": [
                    {
                        "source_file": "Warehouse_Policy.pdf",
                        "page_number": 3,
                        "section_heading": "PPE",
                        "summary": "Helmets and high-visibility vests are mandatory.",
                    }
                ],
            },
        },
    )

    class _SlowFailLLM:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("429 Rate limit exceeded")

    fake_targets = [
        LLMTarget(
            provider="groq",
            model="openai/gpt-oss-20b",
            span_name="model.groq.openai/gpt-oss-20b",
            client=_SlowFailLLM(),
        )
    ]
    monkeypatch.setattr("agentic.core.build_llm_targets", lambda **kw: list(fake_targets))
    cache_manager.clear()

    agent = SiteSenseAgent(max_iterations=2, timeout_seconds=10.0)
    out = agent.run(
        "what are my company policies?",
        session_id="test_policy_recovery",
        user_id="user_1",
        company_id="comp_1",
        use_cache=True,
        log_run=False,
    )
    assert "Warehouse_Policy.pdf" in out["answer"]
    assert "Agent stopped due to timeout" not in out["answer"]
    cache_manager.clear()


def test_agent_preserves_gemini_thought_signature_across_tool_turns(monkeypatch):
    from agentic.tools import registry

    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr("agentic.core.log_agent_run_to_neon", lambda *a, **kw: None)
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, args: {"success": True, "result": {"count": 15}},
    )

    seen_turn2_extra = []

    class _GeminiThinkingLLM:
        def __init__(self):
            self.calls = 0

        class _Chat:
            def __init__(self, outer):
                self.completions = outer._Completions(outer)

        class _Completions:
            def __init__(self, outer):
                self.outer = outer

            def create(self, **kwargs):
                self.outer.calls += 1
                if self.outer.calls == 1:
                    tc = SimpleNamespace(
                        id="call_gem_1",
                        function=SimpleNamespace(name="query_database", arguments='{"sql":"SELECT count(*) FROM sites"}'),
                        extra_content={"google": {"thought_signature": "sig_abc_123"}},
                    )
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[tc]))],
                        usage=SimpleNamespace(total_tokens=50),
                    )
                for m in kwargs["messages"]:
                    if m.get("role") == "assistant" and m.get("tool_calls"):
                        seen_turn2_extra.append(m["tool_calls"][0].get("extra_content"))
                return _fake_completion("There are 15 sites in the database.", tokens=60)

        @property
        def chat(self):
            return self._Chat(self)

    gem_client = _GeminiThinkingLLM()
    monkeypatch.setattr(
        "agentic.core.build_llm_targets",
        lambda **kw: [
            LLMTarget(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                span_name="model.gemini.gemini-3.5-flash-lite",
                client=gem_client,
            )
        ],
    )

    agent = SiteSenseAgent(max_iterations=3)
    out = agent.run(
        "How many sites are in the database?",
        session_id="test_gemini_sig",
        user_id="user_1",
        user_role="admin",
        company_id="comp_1",
        use_cache=False,
        log_run=False,
    )
    assert out["answer"] == "There are 15 sites in the database."
    assert seen_turn2_extra == [{"google": {"thought_signature": "sig_abc_123"}}]


def test_agent_injects_skip_thought_signature_on_groq_to_gemini_midloop_failover(monkeypatch):
    from agentic.tools import registry

    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr("agentic.core.log_agent_run_to_neon", lambda *a, **kw: None)
    monkeypatch.setattr(
        registry,
        "execute",
        lambda name, args: {"success": True, "result": {"count": 15}},
    )

    seen_gemini_extra = []

    class _GroqFirstThen429:
        def __init__(self):
            self.calls = 0

        @property
        def chat(self):
            outer = self

            class _Completions:
                @staticmethod
                def create(**kwargs):
                    outer.calls += 1
                    if outer.calls == 1:
                        tc = SimpleNamespace(
                            id="call_groq_1",
                            function=SimpleNamespace(name="query_database", arguments='{"sql":"SELECT count(*) FROM sites"}'),
                        )
                        return SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
                            usage=SimpleNamespace(total_tokens=40),
                        )
                    raise RuntimeError("Error code: 429 - Rate limit reached (TPM)")

            return SimpleNamespace(completions=_Completions)

    class _GeminiBackup:
        @property
        def chat(self):
            class _Completions:
                @staticmethod
                def create(**kwargs):
                    for m in kwargs["messages"]:
                        if m.get("role") == "assistant" and m.get("tool_calls"):
                            seen_gemini_extra.append(m["tool_calls"][0].get("extra_content"))
                    return _fake_completion("Recovered mid-loop on Gemini: 15 sites.", tokens=50)

            return SimpleNamespace(completions=_Completions)

    monkeypatch.setattr(
        "agentic.core.build_llm_targets",
        lambda **kw: [
            LLMTarget(
                provider="groq",
                model="openai/gpt-oss-120b",
                span_name="model.groq.openai/gpt-oss-120b",
                client=_GroqFirstThen429(),
            ),
            LLMTarget(
                provider="gemini",
                model="gemini-3.5-flash-lite",
                span_name="model.gemini.gemini-3.5-flash-lite",
                client=_GeminiBackup(),
            ),
        ],
    )

    agent = SiteSenseAgent(max_iterations=3)
    out = agent.run(
        "how many sites?",
        session_id="test_groq_to_gemini_sig",
        user_id="user_1",
        user_role="admin",
        company_id="comp_1",
        use_cache=False,
        log_run=False,
    )
    assert out["answer"] == "Recovered mid-loop on Gemini: 15 sites."
    assert seen_gemini_extra == [{"google": {"thought_signature": "skip_thought_signature_validator"}}]
