"""Unified zero-cost multi-provider LLM client & fallback helper for SiteSense.

Supports:
  - Groq API (free or paid key, fail-fast on 429 / quota errors)
  - Google Gemini OpenAI-compatible endpoint (free AI Studio tier via GEMINI_API_KEY)
  - Local Ollama OpenAI-compatible endpoint (100% free & offline via OLLAMA_BASE_URL)
  - OpenAI API (optional via OPENAI_API_KEY)
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import urllib.request

_DEFAULT_LLM_LOGGER = logging.getLogger("genai.llm_client")
_ROOT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = str(_ROOT_DIR / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

try:
    from agentic.tracing_bridge import trace_span
except Exception:
    from contextlib import nullcontext

    def trace_span(*args: Any, **kwargs: Any):  # type: ignore[misc]
        return nullcontext(None)


GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

_PREFERRED_OLLAMA_PREFIXES = (
    "llama3.1",
    "llama3.2",
    "llama3.3",
    "qwen3.5",
    "qwen2.5",
    "qwen3",
    "gemma4",
    "gemma3",
    "mistral",
)

_RECOVERABLE_ERROR_TOKENS = (
    "429",
    "413",
    "404",
    "rate_limit",
    "rate limit",
    "tokens per minute",
    "request too large",
    "payload too large",
    "entity too large",
    "context_length_exceeded",
    "resource_exhausted",
    "quota",
    "tool_use_failed",
    "tool call validation failed",
    "failed_generation",
    "thought_signature",
    "model_not_found",
    "not_found",
    "not found",
    "no longer available",
    "does not exist",
    "decommissioned",
    "connection",
    "connecterror",
    "timed out",
    "timeout",
    "503",
    "502",
    "500",
    "overloaded",
    "unavailable",
)


def is_size_limit_error(err: Exception) -> bool:
    """Return True when err indicates payload / token-per-minute request size overflow (e.g. HTTP 413)."""
    err_lower = f"{type(err).__name__}: {err}".lower()
    return any(
        tok in err_lower
        for tok in (
            "413",
            "request too large",
            "payload too large",
            "entity too large",
            "tokens per minute",
            "context_length_exceeded",
        )
    )


def compact_messages_for_limit(
    messages: Sequence[Dict[str, Any]],
    max_total_chars: int = 12000,
) -> List[Dict[str, Any]]:
    """Compact conversation/observation payload to fit tight provider TPM limits (e.g. Groq 413)."""
    if not messages:
        return []

    total_chars = sum(len(str(m.get("content") or "")) for m in messages if isinstance(m, dict))
    if total_chars <= max_total_chars:
        return [dict(m) if isinstance(m, dict) else m for m in messages]

    compacted: List[Dict[str, Any]] = []
    n = len(messages)
    for idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        m_copy = dict(msg)
        role = str(m_copy.get("role") or "")
        content = m_copy.get("content")
        if isinstance(content, str):
            if role == "system":
                limit = min(4500, max(2200, max_total_chars // 3))
            elif idx >= n - 2:
                limit = max(2500, max_total_chars // 2)
            elif role == "tool":
                limit = 1200
            else:
                limit = 600
            if len(content) > limit:
                m_copy["content"] = content[:limit] + "\n...[truncated for size limit]"
        compacted.append(m_copy)

    # Drop older middle turns (keep system + latest 3 messages) if still above budget
    while len(compacted) > 4 and sum(len(str(m.get("content") or "")) for m in compacted) > max_total_chars:
        drop_idx = 1 if str(compacted[0].get("role") or "") == "system" else 0
        compacted.pop(drop_idx)

    return compacted


@dataclass(frozen=True)
class LLMTarget:
    """Resolved provider + model + SDK client candidate."""

    provider: str
    model: str
    span_name: str
    client: Any
    supports_json_mode: bool = True


def _safe_settings() -> Any:
    try:
        from app.config.settings import get_settings

        return get_settings()
    except Exception:
        return None


def _env_or_setting(name: str, default: Any = None) -> Any:
    env_val = os.getenv(name)
    if env_val is not None and str(env_val).strip() != "":
        return env_val
    s = _safe_settings()
    if s is not None:
        val = getattr(s, name, None)
        if val is not None and str(val).strip() != "":
            return val
    return default


def is_recoverable_llm_error(err: Exception) -> bool:
    """Return True if err is a quota/rate-limit/model/transient error safe to fail over."""
    err_lower = f"{type(err).__name__}: {err}".lower()
    return any(tok in err_lower for tok in _RECOVERABLE_ERROR_TOKENS)


def _free_ram_gb() -> Optional[float]:
    """Return currently available system RAM in GiB when detectable."""
    try:
        if os.name == "nt":
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return float(stat.ullAvailPhys) / (1024.0 ** 3)
        else:
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemAvailable:"):
                        kb = float(line.split()[1])
                        return kb / (1024.0 ** 2)
    except Exception:
        pass
    return None


def probe_ollama_models_with_sizes(
    base_url: Optional[str] = None, timeout: float = 0.6
) -> List[Tuple[str, float]]:
    """Return (model_name, size_gb) tuples if the local Ollama server is reachable."""
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("SITESENSE_ALLOW_LIVE_OLLAMA_IN_TESTS") != "1":
        return []
    url_base = (base_url or _env_or_setting("OLLAMA_BASE_URL", "http://localhost:11434") or "").strip().rstrip("/")
    if not url_base:
        return []
    try:
        req = urllib.request.Request(f"{url_base}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = payload.get("models") or []
        out: List[Tuple[str, float]] = []
        for m in models:
            if not isinstance(m, dict):
                continue
            name = str(m.get("name") or "").strip()
            size_bytes = float(m.get("size") or 0.0)
            if name:
                out.append((name, size_bytes / (1024.0 ** 3)))
        return out
    except Exception:
        return []


def probe_ollama_models(base_url: Optional[str] = None, timeout: float = 0.6) -> List[str]:
    """Return installed Ollama model names if the local Ollama server is reachable."""
    return [name for name, _size_gb in probe_ollama_models_with_sizes(base_url=base_url, timeout=timeout)]


def select_ollama_models(
    configured_model: Optional[str],
    installed_models: Sequence[str],
) -> List[str]:
    """Order installed Ollama models with configured/tool-capable models first."""
    installed = [m for m in installed_models if m]
    if not installed:
        return []

    ordered: List[str] = []
    if configured_model:
        cfg = configured_model.strip()
        for cand in installed:
            if cand == cfg or cand.split(":", 1)[0] == cfg.split(":", 1)[0]:
                if cand not in ordered:
                    ordered.append(cand)

    for prefix in _PREFERRED_OLLAMA_PREFIXES:
        for cand in installed:
            if cand.lower().startswith(prefix) and cand not in ordered:
                ordered.append(cand)

    for cand in installed:
        if cand not in ordered:
            ordered.append(cand)
    return ordered


def _parse_provider_order(raw_order: Optional[str] = None) -> List[str]:
    val = (raw_order or _env_or_setting("LLM_PROVIDER", "auto") or "auto").strip().lower()
    if "," in val:
        parts = [p.strip() for p in val.split(",") if p.strip()]
        for fallback in ("groq", "gemini", "ollama", "openai"):
            if fallback not in parts:
                parts.append(fallback)
        return parts
    if val == "ollama":
        if str(_env_or_setting("LLM_CLOUD_FALLBACK", "true")).strip().lower() in {"0", "false", "no"}:
            return ["ollama"]
        return ["ollama", "gemini", "groq", "openai"]
    if val == "gemini":
        return ["gemini", "ollama", "groq", "openai"]
    if val == "groq":
        return ["groq", "gemini", "ollama", "openai"]
    if val == "openai":
        return ["openai", "gemini", "ollama", "groq"]
    return ["groq", "gemini", "ollama", "openai"]


def _make_groq_client(api_key: str, timeout: float) -> Any:
    from groq import Groq

    return Groq(api_key=api_key, timeout=timeout, max_retries=0)


def _make_openai_client(api_key: str, *, base_url: Optional[str], timeout: float) -> Any:
    from openai import OpenAI

    kwargs: Dict[str, Any] = {
        "api_key": api_key,
        "timeout": timeout,
        "max_retries": 0,
    }
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)


def build_llm_targets(
    *,
    groq_api_key: Optional[str] = None,
    groq_models: Optional[Sequence[Optional[str]]] = None,
    gemini_api_key: Optional[str] = None,
    gemini_models: Optional[Sequence[Optional[str]]] = None,
    openai_api_key: Optional[str] = None,
    openai_models: Optional[Sequence[Optional[str]]] = None,
    ollama_base_url: Optional[str] = None,
    ollama_model: Optional[str] = None,
    provider_order: Optional[str] = None,
    timeout: float = 45.0,
    include_groq: bool = True,
    allow_ollama: bool = True,
) -> List[LLMTarget]:
    """Build ordered fallback targets across Groq, Gemini, local Ollama, and OpenAI."""
    order = _parse_provider_order(provider_order)

    # Test isolation: never pick up real cloud API keys from .env during pytest
    # (avoids non-deterministic tests and burning free-tier quota). Explicit
    # key arguments still work; opt in with SITESENSE_ALLOW_LIVE_LLM_IN_TESTS=1.
    _block_implicit_keys = bool(os.getenv("PYTEST_CURRENT_TEST")) and os.getenv("SITESENSE_ALLOW_LIVE_LLM_IN_TESTS") != "1"

    def _implicit_key(name: str) -> Any:
        return None if _block_implicit_keys else _env_or_setting(name)

    resolved_groq_key = groq_api_key if groq_api_key is not None else _implicit_key("GROQ_API_KEY")
    resolved_gemini_key = gemini_api_key if gemini_api_key is not None else _implicit_key("GEMINI_API_KEY")
    resolved_openai_key = openai_api_key if openai_api_key is not None else _implicit_key("OPENAI_API_KEY")
    resolved_ollama_url = (ollama_base_url or _env_or_setting("OLLAMA_BASE_URL", "http://localhost:11434") or "").strip()

    default_groq = [
        _env_or_setting("GROQ_MODEL"),
        _env_or_setting("AGENT_MODEL"),
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
    ]
    g_models = list(dict.fromkeys(m for m in (groq_models or default_groq) if m))

    default_gemini = [
        _env_or_setting("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        "gemini-3.5-flash-lite",
        "gemini-flash-lite-latest",
    ]
    gem_models = list(dict.fromkeys(m for m in (gemini_models or default_gemini) if m))

    default_openai = [_env_or_setting("OPENAI_MODEL", "gpt-4o-mini")]
    oai_models = list(dict.fromkeys(m for m in (openai_models or default_openai) if m))

    targets: List[LLMTarget] = []
    client_cache: Dict[str, Any] = {}

    for provider in order:
        if provider == "groq" and include_groq and resolved_groq_key and g_models:
            try:
                client = client_cache.get("groq") or _make_groq_client(str(resolved_groq_key), timeout)
                client_cache["groq"] = client
                for m in g_models:
                    targets.append(
                        LLMTarget(
                            provider="groq",
                            model=m,
                            span_name=f"model.groq.{m}",
                            client=client,
                            supports_json_mode=True,
                        )
                    )
            except Exception:
                pass

        elif provider == "gemini" and resolved_gemini_key and gem_models:
            try:
                client = client_cache.get("gemini") or _make_openai_client(
                    str(resolved_gemini_key),
                    base_url=GEMINI_OPENAI_BASE_URL,
                    timeout=timeout,
                )
                client_cache["gemini"] = client
                for m in gem_models:
                    targets.append(
                        LLMTarget(
                            provider="gemini",
                            model=m,
                            span_name=f"model.gemini.{m}",
                            client=client,
                            supports_json_mode=True,
                        )
                    )
            except Exception:
                pass

        elif provider == "ollama" and allow_ollama and resolved_ollama_url:
            installed_names = probe_ollama_models(resolved_ollama_url)
            # In 'auto' mode, skip multi-GB local models that won't fit in free RAM and stall CPU inference.
            mode_val = (provider_order or _env_or_setting("LLM_PROVIDER", "auto") or "auto").strip().lower()
            if mode_val != "ollama" and installed_names:
                free_gb = _free_ram_gb()
                if free_gb is not None:
                    sized = dict(probe_ollama_models_with_sizes(resolved_ollama_url))
                    max_auto_gb = max(2.2, free_gb - 0.6)
                    installed_names = [
                        n for n in installed_names
                        if sized.get(n, 0.0) <= 0.0 or sized[n] <= max_auto_gb
                    ]
            ol_models = select_ollama_models(
                ollama_model or _env_or_setting("OLLAMA_MODEL"),
                installed_names,
            )
            if ol_models:
                try:
                    ol_timeout = float(_env_or_setting("OLLAMA_REQUEST_TIMEOUT", 20.0))
                    client = client_cache.get("ollama") or _make_openai_client(
                        "ollama",
                        base_url=f"{resolved_ollama_url.rstrip('/')}/v1",
                        timeout=min(max(timeout, 12.0), ol_timeout),
                    )
                    client_cache["ollama"] = client
                    for m in ol_models:
                        targets.append(
                            LLMTarget(
                                provider="ollama",
                                model=m,
                                span_name=f"model.ollama.{m}",
                                client=client,
                                supports_json_mode=True,
                            )
                        )
                except Exception:
                    pass

        elif provider == "openai" and resolved_openai_key and oai_models:
            try:
                client = client_cache.get("openai") or _make_openai_client(
                    str(resolved_openai_key),
                    base_url=None,
                    timeout=timeout,
                )
                client_cache["openai"] = client
                for m in oai_models:
                    targets.append(
                        LLMTarget(
                            provider="openai",
                            model=m,
                            span_name=f"model.openai.{m}",
                            client=client,
                            supports_json_mode=True,
                        )
                    )
            except Exception:
                pass

    return targets


def call_chat_completion(
    targets: Sequence[LLMTarget],
    *,
    messages: List[Dict[str, Any]],
    temperature: float = 0.0,
    max_tokens: Optional[int] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = None,
    response_format: Optional[Dict[str, Any]] = None,
    stream: bool = False,
    trace_phase: Optional[str] = None,
    trace_attrs: Optional[Dict[str, Any]] = None,
) -> Tuple[Any, LLMTarget]:
    """Execute chat.completions.create across targets, failing over on recoverable errors."""
    last_err: Optional[Exception] = None
    for target in targets:
        kwargs: Dict[str, Any] = {
            "model": target.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if tools:
            kwargs["tools"] = tools
            if tool_choice:
                kwargs["tool_choice"] = tool_choice
        if response_format and target.supports_json_mode:
            kwargs["response_format"] = response_format
        if stream:
            kwargs["stream"] = True

        try:
            attrs = {"model": target.model, "provider": target.provider}
            if trace_phase:
                attrs["phase"] = trace_phase
            if trace_attrs:
                attrs.update(trace_attrs)

            with trace_span("model", target.span_name, attrs) as model_span:
                resp = target.client.chat.completions.create(**kwargs)
                if not stream and model_span is not None and hasattr(resp, "usage") and resp.usage:
                    total = getattr(resp.usage, "total_tokens", None)
                    if total is not None:
                        model_span.set_attribute("tokens", total)
            return resp, target
        except Exception as err:
            # Retry once with compacted context if payload triggered 413 / TPM size overflow
            if is_size_limit_error(err):
                compact_msgs = compact_messages_for_limit(messages, max_total_chars=8500)
                if compact_msgs != messages:
                    retry_kwargs = dict(kwargs)
                    retry_kwargs["messages"] = compact_msgs
                    try:
                        resp = target.client.chat.completions.create(**retry_kwargs)
                        return resp, target
                    except Exception as retry_err:
                        err = retry_err
            # Retry once without response_format if a local model rejects json_object schema.
            if response_format and "response_format" in kwargs and "response_format" in str(err).lower():
                kwargs.pop("response_format", None)
                try:
                    resp = target.client.chat.completions.create(**kwargs)
                    return resp, target
                except Exception as retry_err:
                    err = retry_err
            last_err = err
            if is_recoverable_llm_error(err):
                _DEFAULT_LLM_LOGGER.warning(
                    "LLM recoverable error on %s/%s (%s): %s; trying next fallback target.",
                    target.provider,
                    target.model,
                    type(err).__name__,
                    err,
                )
                continue
            _DEFAULT_LLM_LOGGER.error(
                "LLM non-recoverable failure on %s/%s (%s): %s",
                target.provider,
                target.model,
                type(err).__name__,
                err,
            )
            raise err

    if last_err is not None:
        _DEFAULT_LLM_LOGGER.error(
            "All LLM fallback targets exhausted (%s): %s",
            type(last_err).__name__,
            last_err,
        )
        raise last_err
    _DEFAULT_LLM_LOGGER.error("No available LLM targets configured.")
    raise RuntimeError("No available LLM targets configured.")
