"""
SiteSense Operations Agent - Core Runtime.

Orchestrates the ReAct (Reason-Act-Observe) loop using Groq function calling,
delegates tasks to registered domain tools, and records full audit traces
with each turn in the Postgres 'chat_messages' table.
"""

import os
import re
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, Iterable, List, Optional, Callable, Set, Tuple
from dotenv import load_dotenv
from groq import Groq
import psycopg2

# Load environment configuration (root .env and backend/.env) & centralized Settings
_ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT_DIR / "backend" / ".env")
load_dotenv(_ROOT_DIR / ".env")
import sys
_BACKEND_DIR = str(_ROOT_DIR / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
from app.config.settings import get_settings as _get_settings

from agentic.tools import registry
from agentic.tools.search_policies import has_indexed_knowledge_pdfs
from agentic.router import route_query
from agentic.tools.query_database import get_db_url
from genai.llm_client import (
    LLMTarget,
    build_llm_targets,
    compact_messages_for_limit,
    is_recoverable_llm_error,
    is_size_limit_error,
)
from agentic.guardrails import (
    check_input_guardrail,
    enforce_least_privilege_tool,
    sanitize_untrusted_content,
    validate_output_guardrail,
)


def _sanitize_nested_strings(value: Any) -> Any:
    """Recursively neutralizes untrusted prompt-injection strings while preserving JSON structure."""
    if isinstance(value, str):
        return sanitize_untrusted_content(value, source="tool_output")
    if isinstance(value, list):
        return [_sanitize_nested_strings(v) for v in value]
    if isinstance(value, dict):
        return {k: _sanitize_nested_strings(v) for k, v in value.items()}
    return value
from agentic.memory import memory
from agentic.security import (
    ToolContext,
    is_authorized,
    reset_tool_context,
    set_tool_context,
)
from agentic.tracing_bridge import (
    ensure_root_trace,
    get_current_trace,
    link_agent_run,
    log_flow_step,
    trace_span,
)

# Integration with GenAI Module 3 (Prompt Management & Semantic Caching)
from genai.prompts.prompt_manager import prompt_manager

AGENT_PROMPT = prompt_manager.get_prompt("agent_system")

try:
    from genai.caching.cache_manager import cache_manager
except Exception:
    cache_manager = None


def resolve_token_cost_breakdown(
    *,
    prompt_text: str = "",
    output_text: str = "",
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    cost_usd: Optional[float] = None,
    cost_per_1k_tokens: Optional[float] = None,
    provider_usage_seen: bool = False,
) -> Dict[str, Any]:
    """Compute non-null prompt/completion/total token counts, cost_usd, and provenance labels."""
    pt_in = int(prompt_tokens) if prompt_tokens is not None and int(prompt_tokens) >= 0 else None
    ct_in = int(completion_tokens) if completion_tokens is not None and int(completion_tokens) >= 0 else None
    tt_in = int(total_tokens) if total_tokens is not None and int(total_tokens) >= 0 else None

    if provider_usage_seen and pt_in is not None and ct_in is not None and (pt_in > 0 or ct_in > 0):
        pt = pt_in
        ct = ct_in
        tt = tt_in if (tt_in is not None and tt_in >= pt + ct) else (pt + ct)
        token_source = "provider"
    elif pt_in is not None and ct_in is not None and (pt_in > 0 or ct_in > 0):
        pt = pt_in
        ct = ct_in
        tt = tt_in if (tt_in is not None and tt_in >= pt + ct) else (pt + ct)
        token_source = "provider" if provider_usage_seen else "estimated"
    elif tt_in is not None and tt_in > 0:
        tt = tt_in
        out_chars = max(len((output_text or "").strip()), 1)
        in_chars = max(len((prompt_text or "").strip()), 1)
        raw_ct = max(1, round(out_chars / 4))
        if raw_ct < tt:
            ct = raw_ct
            pt = tt - ct
        elif tt == 1:
            pt, ct = 0, 1
        else:
            pt = max(1, min(tt - 1, round(tt * (in_chars / (in_chars + out_chars)))))
            ct = tt - pt
        token_source = "estimated"
    else:
        has_text = bool((prompt_text or "").strip() or (output_text or "").strip())
        if has_text and tt_in is None:
            pt = max(1, round(len((prompt_text or "").strip()) / 4)) if (prompt_text or "").strip() else 0
            ct = max(1, round(len((output_text or "").strip()) / 4)) if (output_text or "").strip() else 0
            tt = pt + ct
            token_source = "estimated"
        else:
            pt, ct, tt = 0, 0, 0
            token_source = "zero"

    if cost_usd is not None:
        final_cost = round(float(cost_usd), 6)
        cost_source = "estimated"
    elif tt > 0 and cost_per_1k_tokens is not None:
        final_cost = round((tt / 1000.0) * float(cost_per_1k_tokens), 6)
        cost_source = "estimated"
    elif tt == 0:
        final_cost = 0.0
        cost_source = "zero"
    else:
        # No provider cost and no explicitly configured rate: report cost as
        # unavailable instead of inventing an estimate from a default rate.
        final_cost = None
        cost_source = "unavailable"
    return {
        "prompt_tokens": int(pt),
        "completion_tokens": int(ct),
        "total_tokens": int(tt),
        "token_source": token_source,
        "cost_usd": float(final_cost) if final_cost is not None else None,
        "cost_source": cost_source,
    }


def deduplicate_tool_results(calls: List[Dict[str, Any]]) -> Tuple[List[str], List[Any]]:
    """Deduplicate repeated tool calls by tool_name, merging results cleanly."""
    grouped: Dict[str, List[Any]] = {}
    order: List[str] = []
    for call in calls or []:
        if not isinstance(call, dict):
            continue
        name = str(call.get("tool_name") or call.get("tool") or call.get("name") or "agent_tool")[:100]
        if name not in grouped:
            grouped[name] = []
            order.append(name)
        grouped[name].append(call.get("result"))

    dedup_names: List[str] = []
    dedup_results: List[Any] = []
    for name in order:
        res_list = grouped[name]
        if len(res_list) == 1:
            merged = res_list[0]
        elif name == "query_database":
            merged_rows: List[Any] = []
            seen_rows: Set[str] = set()
            last_dict: Optional[Dict[str, Any]] = None
            for res in res_list:
                if isinstance(res, dict):
                    if res.get("success", True):
                        last_dict = res
                    for r in (res.get("rows") or []):
                        key = json.dumps(r, sort_keys=True, default=str)
                        if key not in seen_rows:
                            seen_rows.add(key)
                            merged_rows.append(r)
            if last_dict is not None:
                merged = dict(last_dict)
                merged["rows"] = merged_rows
                merged["row_count"] = len(merged_rows)
            else:
                merged = res_list[-1]
        elif name == "search_policies":
            merged_hits: List[Any] = []
            seen_hits: Set[str] = set()
            any_found = False
            last_dict = None
            for res in res_list:
                if isinstance(res, dict):
                    last_dict = res
                    if res.get("found"):
                        any_found = True
                    for h in (res.get("results") or res.get("hits") or []):
                        if isinstance(h, dict):
                            key = f"{h.get('source_file')}|{h.get('page_number')}|{h.get('section_heading')}|{str(h.get('summary') or '')[:60]}"
                        else:
                            key = str(h)
                        if key not in seen_hits:
                            seen_hits.add(key)
                            merged_hits.append(h)
            if last_dict is not None:
                merged = dict(last_dict)
                merged["found"] = any_found or bool(merged_hits)
                if merged_hits:
                    merged["results"] = merged_hits
                    merged["count"] = len(merged_hits)
            else:
                merged = res_list[-1]
        else:
            non_none = [r for r in res_list if r is not None]
            merged = non_none[-1] if non_none else None

        dedup_names.append(name)
        dedup_results.append(merged)
    return dedup_names, dedup_results


def log_agent_run_to_neon(
    user_id: Optional[str],
    question: str,
    route: str,
    tools_called: List[Dict[str, Any]],
    tokens: int,
    cost: float,
    latency: float,
    session_id: Optional[str] = None,
    output: Optional[str] = None,
    status: Optional[str] = None,
    error: Optional[str] = None,
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    token_source: Optional[str] = None,
    cost_source: Optional[str] = None,
    memory_used: bool = False,
    memory_type: Optional[str] = None,
) -> Optional[str]:
    """Persist standalone agent runs as rows in chat_messages."""
    db_url = get_db_url()
    if not db_url:
        return None

    def _valid_uuid(value: Optional[str]) -> Optional[str]:
        try:
            return str(uuid.UUID(str(value))) if value else None
        except (ValueError, TypeError, AttributeError):
            return None

    user_uuid = _valid_uuid(user_id)
    session_uuid = _valid_uuid(session_id)
    chat_message_id = str(uuid.uuid4())
    completed_at = datetime.now(timezone.utc)
    latency_ms = round(float(latency or 0.0) * 1000.0, 2)
    started_at = completed_at - timedelta(seconds=max(0.0, float(latency or 0.0)))
    calls = []
    for step, call in enumerate(tools_called or [], start=1):
        if not isinstance(call, dict):
            continue
        raw_args = call.get("arguments")
        raw_result = call.get("result")
        calls.append({
            "id": str(uuid.uuid4()),
            "step_index": step,
            "tool_name": str(call.get("tool") or call.get("name") or "agent_tool")[:100],
            "arguments": raw_args if isinstance(raw_args, dict) else {"raw_arguments": raw_args},
            "result": raw_result if isinstance(raw_result, (dict, list, str, int, float, bool)) else None,
            "status": str(call.get("status") or "success")[:50],
            "latency_ms": float(call.get("latency_ms") or 0.0),
            "created_at": completed_at.isoformat(),
        })
    # Preserve the ordered call records verbatim for the audit trail. Tool
    # outputs may be aggregated for answer synthesis, but audit storage must
    # retain each call's arguments, status, result, and latency.
    tool_names = [call["tool_name"] for call in calls]
    results = calls
    tool_latency_ms = round(sum(call["latency_ms"] for call in calls), 2)
    final_output = output or f"Completed via {route} route ({len(calls)} tools, {tokens} tokens)."
    usage_meta = resolve_token_cost_breakdown(
        prompt_text=question,
        output_text=final_output,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=int(tokens or 0),
        cost_usd=float(cost) if cost is not None else None,
        provider_usage_seen=(token_source == "provider"),
    )
    resolved_token_source = token_source or usage_meta["token_source"]
    resolved_cost_source = cost_source or usage_meta["cost_source"]

    try:
        with psycopg2.connect(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO public.chat_messages (
                        chat_message_id, user_message, assistant_response,
                        memory_used, memory_type,
                        started_at, completed_at, route,
                        total_tokens, prompt_tokens, completion_tokens,
                        agent_tool_calls_latency_ms, total_latency_ms,
                        token_source, cost_usd, cost_source, tool_name,
                        result, user_id, session_id
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s::jsonb, %s::jsonb, %s, %s
                    ) RETURNING chat_message_id
                """, (
                    chat_message_id, question, final_output,
                    bool(memory_used), memory_type,
                    started_at, completed_at, (route or "multimodal")[:50],
                    usage_meta["total_tokens"], usage_meta["prompt_tokens"], usage_meta["completion_tokens"],
                    tool_latency_ms, latency_ms,
                    resolved_token_source, usage_meta["cost_usd"], resolved_cost_source,
                    json.dumps(tool_names),
                    json.dumps(results, default=str), user_uuid, session_uuid,
                ))
                persisted_id = str(cur.fetchone()[0])
                if session_uuid:
                    cur.execute("""
                        UPDATE public.chat_sessions
                        SET updated_at = %s, summary_status = 'pending'
                        WHERE session_id = %s
                    """, (completed_at, session_uuid))
                return persisted_id
    except Exception as exc:
        print(f"[Agent Audit Warning] Could not persist consolidated chat turn: {exc}")
        return None


class SiteSenseAgent:
    """Core ReAct controller for the SiteSense platform."""

    def __init__(
        self,
        model_name: Optional[str] = None,
        max_iterations: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        max_cost_usd: Optional[float] = None,
        cost_per_1k_tokens: Optional[float] = None,
        llm_client: Optional[Any] = None,
    ):
        s = _get_settings()
        self.model_name = model_name or os.getenv("GROQ_MODEL") or s.AGENT_MODEL
        self.max_iterations = s.AGENT_MAX_ITERATIONS if max_iterations is None else max_iterations
        self.timeout_seconds = (
            s.AGENT_TIMEOUT_SECONDS if timeout_seconds is None else float(timeout_seconds)
        )
        self.max_cost_usd = s.AGENT_MAX_COST_USD if max_cost_usd is None else float(max_cost_usd)
        configured_rate = (
            s.AGENT_COST_PER_1K_TOKENS if cost_per_1k_tokens is None else float(cost_per_1k_tokens)
        )
        self.cost_per_1k_tokens = float(configured_rate) if configured_rate is not None else None
        self.api_key = s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
        self._had_api_key_at_init = bool(self.api_key)
        self.temperature = s.QA_TEMPERATURE
        self.llm_client = llm_client

    def run(
        self,
        question: str,
        session_id: str = "default_session",
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        has_image: bool = False,
        use_cache: bool = True,
        user_role: Optional[str] = "admin",
        log_run: bool = True,
        image_path: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        visual_detections: Optional[List[Dict[str, Any]]] = None,
        policy_clauses: Optional[List[Dict[str, Any]]] = None,
        max_iterations: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        max_cost_usd: Optional[float] = None,
        event_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        tool_context: Optional[ToolContext] = None,
        site_ids: Optional[Iterable[Any]] = None,
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute SiteSenseAgent under an end-to-end trace and attach span timings."""
        if tool_context is None:
            tool_context = ToolContext.create(
                user_id,
                user_role,
                site_ids=site_ids,
                company_id=company_id,
            )

        token = set_tool_context(tool_context)
        try:
            with ensure_root_trace(
                "agent.run",
                service="agent",
                attributes={"has_image": has_image, "user_role": user_role},
            ) as (active_trace, _created_root):
                with trace_span(
                    "agent",
                    "agent.orchestrator",
                    {"has_image": has_image, "user_role": user_role},
                ) as agent_span:
                    result = self._run(
                        question=question,
                        session_id=session_id,
                        user_id=user_id,
                        site_id=site_id,
                        has_image=has_image,
                        use_cache=use_cache,
                        user_role=user_role,
                        log_run=log_run,
                        image_path=image_path,
                        image_bytes=image_bytes,
                        visual_detections=visual_detections,
                        policy_clauses=policy_clauses,
                        max_iterations=max_iterations,
                        timeout_seconds=timeout_seconds,
                        max_cost_usd=max_cost_usd,
                        event_callback=event_callback,
                        tool_context=tool_context,
                    )
                    if agent_span is not None and isinstance(result, dict):
                        agent_span.set_attribute("route", result.get("route"))
                        agent_span.set_attribute("tokens", result.get("tokens"))
                        agent_span.set_attribute("tools_count", len(result.get("tools_called") or []))
                    if active_trace is not None and isinstance(result, dict):
                        if result.get("audit_run_id"):
                            link_agent_run(str(result["audit_run_id"]))
                        result.setdefault("trace_id", active_trace.trace_id)
                        result["trace_spans"] = active_trace.get_spans()
                    return result
        finally:
            reset_tool_context(token)

    def _run(
        self,
        question: str,
        session_id: str = "default_session",
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        has_image: bool = False,
        use_cache: bool = True,
        user_role: Optional[str] = "admin",
        log_run: bool = True,
        image_path: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        visual_detections: Optional[List[Dict[str, Any]]] = None,
        policy_clauses: Optional[List[Dict[str, Any]]] = None,
        max_iterations: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        max_cost_usd: Optional[float] = None,
        event_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        tool_context: Optional[ToolContext] = None,
    ) -> Dict[str, Any]:
        """Delegate execution to _run_inner while preserving patchable _run hook."""
        return self._run_inner(
            question=question,
            session_id=session_id,
            user_id=user_id,
            site_id=site_id,
            has_image=has_image,
            use_cache=use_cache,
            user_role=user_role,
            log_run=log_run,
            image_path=image_path,
            image_bytes=image_bytes,
            visual_detections=visual_detections,
            policy_clauses=policy_clauses,
            max_iterations=max_iterations,
            timeout_seconds=timeout_seconds,
            max_cost_usd=max_cost_usd,
            event_callback=event_callback,
            tool_context=tool_context,
        )

    def _run_inner(
        self,
        question: str,
        session_id: str = "default_session",
        user_id: Optional[str] = None,
        site_id: Optional[str] = None,
        has_image: bool = False,
        use_cache: bool = True,
        user_role: Optional[str] = "admin",
        log_run: bool = True,
        image_path: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        visual_detections: Optional[List[Dict[str, Any]]] = None,
        policy_clauses: Optional[List[Dict[str, Any]]] = None,
        max_iterations: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        max_cost_usd: Optional[float] = None,
        event_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        tool_context: Optional[ToolContext] = None,
    ) -> Dict[str, Any]:
        """
        Executes the agentic Reason-Act-Observe workflow with iteration caps,
        wall-clock timeout guards, per-run cost ceiling enforcement, and optional
        real-time streaming event callback (`route`, `tool`, `token`).
        """
        start_time = time.time()
        tool_trace: List[Dict[str, Any]] = []
        total_tokens = 0
        prompt_tokens_acc = 0
        completion_tokens_acc = 0
        provider_usage_seen = False

        def _record_usage(usage_obj: Any) -> None:
            nonlocal total_tokens, prompt_tokens_acc, completion_tokens_acc, provider_usage_seen
            if not usage_obj:
                return
            u_tot = getattr(usage_obj, "total_tokens", None)
            u_pt = getattr(usage_obj, "prompt_tokens", None)
            u_ct = getattr(usage_obj, "completion_tokens", None)
            if u_pt is not None:
                prompt_tokens_acc += int(u_pt)
                provider_usage_seen = True
            if u_ct is not None:
                completion_tokens_acc += int(u_ct)
                provider_usage_seen = True
            if u_tot is not None:
                total_tokens += int(u_tot)
            elif u_pt is not None or u_ct is not None:
                total_tokens += int(u_pt or 0) + int(u_ct or 0)
        run_max_iterations = self.max_iterations if max_iterations is None else int(max_iterations)
        run_timeout = self.timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        run_max_cost = self.max_cost_usd if max_cost_usd is None else float(max_cost_usd)
        stop_reason = "completed"
        streamed_answer_live = False

        def _usage_fields(
            output_text: str,
            *,
            tokens_override: Optional[int] = None,
            cost_override: Optional[float] = None,
        ) -> Dict[str, Any]:
            if tokens_override is not None:
                return resolve_token_cost_breakdown(
                    prompt_text=question,
                    output_text=output_text,
                    total_tokens=tokens_override,
                    cost_usd=cost_override,
                    cost_per_1k_tokens=self.cost_per_1k_tokens,
                    provider_usage_seen=False,
                )
            return resolve_token_cost_breakdown(
                prompt_text=question,
                output_text=output_text,
                prompt_tokens=prompt_tokens_acc if provider_usage_seen else None,
                completion_tokens=completion_tokens_acc if provider_usage_seen else None,
                total_tokens=total_tokens,
                cost_usd=cost_override,
                cost_per_1k_tokens=self.cost_per_1k_tokens,
                provider_usage_seen=provider_usage_seen,
            )

        def _emit(evt: Dict[str, Any]) -> None:
            if event_callback is None:
                return
            try:
                event_callback(evt)
            except Exception:
                pass

        def _emit_text_tokens(text: str) -> None:
            if event_callback is None or not text:
                return
            parts = re.findall(r'\S+\s*|\n+', text)
            if not parts:
                _emit({"type": "token", "text": text})
                return
            buf: List[str] = []
            for part in parts:
                buf.append(part)
                if len(buf) >= 2:
                    _emit({"type": "token", "text": "".join(buf)})
                    buf.clear()
            if buf:
                _emit({"type": "token", "text": "".join(buf)})

        # Safety filter
        with trace_span("guardrail", "agent.input_guardrail") as guard_span:
            is_safe, guard_reason = check_input_guardrail(question)
            if guard_span is not None:
                guard_span.set_attribute("passed", is_safe)
                if not is_safe:
                    guard_span.status = "blocked"
        if not is_safe:
            blocked_ans = f"Request blocked by safety guardrails: {guard_reason}"
            _emit({"type": "route", "route": "blocked"})
            _emit_text_tokens(blocked_ans)
            elapsed = time.time() - start_time
            blocked_usage = _usage_fields(blocked_ans, tokens_override=0, cost_override=0.0)
            run_id = (
                log_agent_run_to_neon(
                    user_id=user_id,
                    question=question,
                    route="blocked",
                    tools_called=[],
                    tokens=blocked_usage["total_tokens"],
                    cost=blocked_usage["cost_usd"],
                    latency=elapsed,
                    session_id=session_id,
                    output=blocked_ans,
                    status="blocked",
                    error=guard_reason,
                    prompt_tokens=blocked_usage["prompt_tokens"],
                    completion_tokens=blocked_usage["completion_tokens"],
                    token_source=blocked_usage["token_source"],
                    cost_source=blocked_usage["cost_source"],
                )
                if log_run
                else None
            )
            return {
                "answer": blocked_ans,
                "route": "blocked",
                "tools_called": [],
                "tokens": blocked_usage["total_tokens"],
                "prompt_tokens": blocked_usage["prompt_tokens"],
                "completion_tokens": blocked_usage["completion_tokens"],
                "token_source": blocked_usage["token_source"],
                "cost": blocked_usage["cost_usd"],
                "cost_source": blocked_usage["cost_source"],
                "latency": round(elapsed, 3),
                "audit_run_id": run_id,
            }

        # Role-Based Access Control (RBAC): Database queries restricted to Admin, Supervisor, and Super Admin
        role_clean = (user_role or "field").lower().strip()
        allowed_db_roles = {"admin", "super_admin", "supervisor", "manager"}
        db_keywords = ["database", "audit_log", "audit log", "table", "sql query", "select from", "records from", "show me data", "give me data", "data of"]

        def _deny_db_access() -> Dict[str, Any]:
            refusal_msg = (
                f"### Access Denied: Database Access Restricted\n\n"
                f"🔒 **Permission Required:** Direct database inspection, table queries, and audit log retrieval are strictly restricted to **Admin**, **Supervisor**, and **Super Admin** personnel.\n\n"
                f"Your current account role is `{user_role or 'field'}`. Access to database tables and raw system records is denied."
            )
            elapsed = time.time() - start_time
            _emit({"type": "route", "route": "blocked"})
            _emit_text_tokens(refusal_msg)
            refusal_usage = _usage_fields(refusal_msg, tokens_override=25, cost_override=0.0001)
            run_id = log_agent_run_to_neon(
                user_id, question, "blocked", [], refusal_usage["total_tokens"], refusal_usage["cost_usd"], elapsed,
                session_id=session_id, output=refusal_msg, status="blocked",
                prompt_tokens=refusal_usage["prompt_tokens"],
                completion_tokens=refusal_usage["completion_tokens"],
                token_source=refusal_usage["token_source"],
                cost_source=refusal_usage["cost_source"],
            ) if log_run else None
            return {
                "answer": refusal_msg,
                "route": "blocked",
                "tools_called": [],
                "tokens": refusal_usage["total_tokens"],
                "prompt_tokens": refusal_usage["prompt_tokens"],
                "completion_tokens": refusal_usage["completion_tokens"],
                "token_source": refusal_usage["token_source"],
                "cost": refusal_usage["cost_usd"],
                "cost_source": refusal_usage["cost_source"],
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
            }

        if any(kw in question.lower() for kw in db_keywords) and role_clean not in allowed_db_roles:
            return _deny_db_access()

        pdfs_available = has_indexed_knowledge_pdfs()

        # Load short-term conversation memory (hydrated from DB if restarted) & detect contextual follow-ups
        session_history = memory.get_history(session_id)
        is_followup = memory.is_followup_question(question, session_history)
        effective_use_cache = bool(use_cache and not is_followup)

        # Derive fail-closed tenant/site cache scope from verified ToolContext (Feature 3.10 + SEC)
        cache_scope = None
        if tool_context is not None and tool_context.authenticated:
            scoped_namespace = tool_context.cache_scope(require_company=True)
            if scoped_namespace:
                cache_scope = f"{scoped_namespace}|image={int(bool(has_image))}"

        # Check GenAI Semantic / Exact Request Cache (Feature 3.10) — enforce RBAC, active PDF check, tenant scope & follow-up bypass
        query_embedding = None
        if effective_use_cache and cache_manager and cache_scope and not has_image and image_path is None and image_bytes is None:
            with trace_span("cache", "cache.lookup") as cache_span:
                if hasattr(cache_manager, "embed_text"):
                    query_embedding = cache_manager.embed_text(question)
                    hit, cached_data, match_type = cache_manager.get(
                        question, query_embedding=query_embedding, scope=cache_scope
                    )
                else:
                    hit, cached_data, match_type = cache_manager.get(question, scope=cache_scope)
                if cache_span is not None:
                    cache_span.set_attribute("hit", bool(hit))
                    cache_span.set_attribute("match_type", match_type)
                if hit and cached_data:
                    cached_stop = cached_data.get("stop_reason")
                    cached_answer = cached_data.get("answer", "")
                    if (cached_stop and cached_stop != "completed") or "agent stopped due to" in str(cached_answer).lower():
                        cached_data = None
                    else:
                        cached_route = cached_data.get("route", "cached")
                        if cached_route == "policy" and not pdfs_available:
                            cached_data = None
                        elif cached_route != "database" or role_clean in allowed_db_roles:
                            _emit({"type": "route", "route": cached_route})
                            _emit_text_tokens(cached_answer)
                            return {
                                "answer": cached_answer,
                                "route": cached_route,
                                "tools_called": cached_data.get("tools_called", []),
                                "tokens": 0,
                                "prompt_tokens": 0,
                                "completion_tokens": 0,
                                "token_source": "cache",
                                "cost": 0.0,
                                "cost_source": "cache",
                                "latency": 0.002,
                                "audit_run_id": cached_data.get("audit_run_id"),
                                "cache_hit": True,
                                "cache_match_type": match_type
                            }

        # Route query (passing prior session turns so short follow-ups resolve topic/route)
        _emit({"type": "status", "stage": "routing", "label": "Classifying query route..."})
        with trace_span("router", "agent.query_router", {"has_image": has_image, "history_turns": len(session_history) // 2}) as route_span:
            routing = route_query(
                question,
                has_image=has_image,
                groq_api_key=self.api_key,
                history=session_history,
            )
            route = routing.get("route", "general")
            if route_span is not None:
                route_span.set_attribute("route", route)
                route_span.set_attribute("confidence", routing.get("confidence"))
        _emit({"type": "route", "route": route})

        # Load long_term_memory (chat_analysis) + short_term_memory (turns, new-session summary, TOON)
        with trace_span("memory", "memory.context_load", {"history_turns": len(session_history) // 2}) as mem_span:
            mem_plan = memory.build_dual_memory_context(
                session_id=session_id,
                user_id=user_id,
                site_id=site_id,
                question=question,
                session_history=session_history,
            )
            long_term_block = mem_plan["combined_system_context"]
            memory_used = bool(mem_plan["memory_used"])
            memory_type = mem_plan["memory_type"]
            if mem_span is not None:
                mem_span.set_attribute("has_long_term", bool(mem_plan["has_long_term"]))
                mem_span.set_attribute("has_short_term", bool(mem_plan["has_short_term"]))
                mem_span.set_attribute("memory_type", memory_type or "none")

        is_db_query = route == "database" or any(kw in question.lower() for kw in db_keywords)

        if is_db_query and role_clean not in allowed_db_roles:
            return _deny_db_access()

        # Early exit strictly for literal greetings (e.g. 'hi', 'hello', 'hey')
        q_clean = question.lower().strip().rstrip("!?.,")
        pure_greetings = {"hi", "hello", "hey", "good morning", "good afternoon", "good evening", "howdy", "greetings"}
        if route == "general" and q_clean in pure_greetings:
            greeting = (
                "Hello! I am the SiteSense Operations Agent. I can assist you with policy clauses, "
                "site inspection findings, visual detections, and compliance reports. How can I help you today?"
            )
            elapsed = time.time() - start_time
            _emit_text_tokens(greeting)
            greet_usage = _usage_fields(greeting, tokens_override=35, cost_override=0.0001)
            run_id = log_agent_run_to_neon(
                user_id, question, route, [], greet_usage["total_tokens"], greet_usage["cost_usd"], elapsed,
                session_id=session_id, output=greeting,
                prompt_tokens=greet_usage["prompt_tokens"],
                completion_tokens=greet_usage["completion_tokens"],
                token_source=greet_usage["token_source"],
                cost_source=greet_usage["cost_source"],
                memory_used=memory_used,
                memory_type=memory_type,
            ) if log_run else None
            return {
                "answer": greeting,
                "route": route,
                "tools_called": [],
                "tokens": greet_usage["total_tokens"],
                "prompt_tokens": greet_usage["prompt_tokens"],
                "completion_tokens": greet_usage["completion_tokens"],
                "token_source": greet_usage["token_source"],
                "cost": greet_usage["cost_usd"],
                "cost_source": greet_usage["cost_source"],
                "latency": round(elapsed, 3),
                "audit_run_id": run_id,
                "memory_used": memory_used,
                "memory_type": memory_type,
            }

        # When no PDFs/documents are uploaded, give a friendly companion response instead of a generic policy answer
        if not pdfs_available and route == "policy" and not has_image:
            companion_reply = (
                "I don't have any uploaded documents or policy files in the system right now, so I can't provide an answer for that question.\n\n"
                "Once a policy PDF is uploaded in **Policies & Knowledge** (or a document is shared via **Upload**), ask me again and I'll be glad to help!"
            )
            elapsed = time.time() - start_time
            _emit_text_tokens(companion_reply)
            memory.add_message(session_id, "user", question)
            memory.add_message(session_id, "assistant", companion_reply)
            comp_usage = _usage_fields(companion_reply, tokens_override=None, cost_override=None)
            run_id = log_agent_run_to_neon(
                user_id, question, route, [], comp_usage["total_tokens"], comp_usage["cost_usd"], elapsed,
                session_id=session_id, output=companion_reply,
                prompt_tokens=comp_usage["prompt_tokens"],
                completion_tokens=comp_usage["completion_tokens"],
                token_source=comp_usage["token_source"],
                cost_source=comp_usage["cost_source"],
                memory_used=memory_used,
                memory_type=memory_type,
            ) if log_run else None
            return {
                "answer": companion_reply,
                "route": route,
                "tools_called": [],
                "tokens": comp_usage["total_tokens"],
                "prompt_tokens": comp_usage["prompt_tokens"],
                "completion_tokens": comp_usage["completion_tokens"],
                "token_source": comp_usage["token_source"],
                "cost": comp_usage["cost_usd"],
                "cost_source": comp_usage["cost_source"],
                "latency": round(elapsed, 3),
                "audit_run_id": run_id,
                "memory_used": memory_used,
                "memory_type": memory_type,
            }

        # If an actual image payload was provided, route directly through MultimodalVQA (vision + policy)
        if image_path is not None or image_bytes is not None:
            try:
                from genai.qa.multimodal_vqa import MultimodalVQA

                _emit({"type": "tool", "phase": "start", "step": 1, "tool": "multimodal_vqa", "arguments": {"question": question}, "label": "Running multimodal vision analysis..."})
                with trace_span("tool", "tool.multimodal_vqa", {"has_image": True}) as vqa_span:
                    obs_cls = None
                    resolved_dets = visual_detections
                    try:
                        import io as _io
                        from PIL import Image as _PILImage
                        from app.services.classification_service import ClassificationService
                        if image_path is not None:
                            if resolved_dets is None:
                                from app.services.detection_service import DetectionService
                                resolved_dets, _, obs_cls = DetectionService.run_parallel_detection_and_classification(str(image_path))
                            else:
                                obs_cls = ClassificationService.classify_image_file(str(image_path))
                        elif image_bytes is not None:
                            with _PILImage.open(_io.BytesIO(image_bytes)) as _im:
                                obs_cls = ClassificationService.classify_pil_image(_im)
                    except Exception:
                        obs_cls = None

                    vqa = MultimodalVQA()
                    vqa_res = vqa.answer_image_question(
                        question=question,
                        image_path=image_path,
                        image_bytes=image_bytes,
                        include_policy=True,
                        visual_detections=resolved_dets,
                        obstacle_classification=obs_cls,
                        policy_clauses=policy_clauses,
                        tool_context=tool_context,
                        user_role=role_clean,
                    )
                    if vqa_span is not None:
                        vqa_span.set_attribute("vision_provider", vqa_res.get("vision_provider"))
                        vqa_span.set_attribute("compliance_verdict", vqa_res.get("compliance_verdict"))
                elapsed = time.time() - start_time
                _emit({"type": "tool", "phase": "complete", "step": 1, "tool": "multimodal_vqa", "status": "success", "latency_ms": round(elapsed * 1000.0, 2), "label": "Completed multimodal vision analysis"})
                _emit_text_tokens(vqa_res["answer"])
                vqa_tools = []
                if vqa_res.get("policy_citations"):
                    vqa_tools.append({
                        "tool": "search_policies",
                        "arguments": {"query": question},
                        "result": {"found": True, "results": vqa_res["policy_citations"]},
                    })
                memory.record_turn_context(
                    session_id=session_id,
                    user_id=user_id,
                    site_id=site_id,
                    question=question,
                    answer=vqa_res["answer"],
                    tools_called=vqa_tools,
                )
                vqa_usage = _usage_fields(
                    vqa_res["answer"],
                    tokens_override=vqa_res.get("total_tokens") or vqa_res.get("tokens"),
                    cost_override=vqa_res.get("cost_usd"),
                )
                run_id = (
                    log_agent_run_to_neon(
                        user_id, question, "multimodal", vqa_tools,
                        vqa_usage["total_tokens"], vqa_usage["cost_usd"], elapsed,
                        session_id=session_id, output=vqa_res["answer"],
                        prompt_tokens=vqa_usage["prompt_tokens"],
                        completion_tokens=vqa_usage["completion_tokens"],
                        token_source=vqa_usage["token_source"],
                        cost_source=vqa_usage["cost_source"],
                        memory_used=memory_used,
                        memory_type=memory_type,
                    )
                    if log_run
                    else None
                )
                return {
                    "answer": vqa_res["answer"],
                    "route": "multimodal",
                    "tools_called": vqa_tools,
                    "vlm_used": vqa_res["vlm_used"],
                    "vision_provider": vqa_res["vision_provider"],
                    "image_metadata": vqa_res["image_metadata"],
                    "obstacle_classification": vqa_res.get("obstacle_classification"),
                    "policy_citations": vqa_res["policy_citations"],
                    "compliance_verdict": vqa_res["compliance_verdict"],
                    "tokens": vqa_usage["total_tokens"],
                    "prompt_tokens": vqa_usage["prompt_tokens"],
                    "completion_tokens": vqa_usage["completion_tokens"],
                    "token_source": vqa_usage["token_source"],
                    "cost": vqa_usage["cost_usd"],
                    "cost_source": vqa_usage["cost_source"],
                    "latency": round(elapsed, 3),
                    "audit_run_id": run_id,
                    "memory_used": memory_used,
                    "memory_type": memory_type,
                }
            except Exception as vqa_err:
                print(f"[MultimodalVQA Warning] Falling back to ReAct loop: {vqa_err}")

        # Resolve multi-provider free LLM targets (Groq -> Gemini -> local Ollama -> OpenAI)
        llm_targets: List[LLMTarget] = []
        explicit_offline = self.api_key is None and getattr(self, "_had_api_key_at_init", False)
        if self.llm_client is None and not explicit_offline:
            llm_targets = build_llm_targets(
                groq_api_key=self.api_key or "",
                groq_models=[self.model_name, "openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"],
                include_groq=bool(self.api_key),
                timeout=run_timeout,
            )

        # Offline fallback when no LLM provider is available and no custom llm_client supplied
        if self.llm_client is None and not llm_targets:
            tools_called = []
            tool_res = None
            tool_fn = registry.get_tool("search_policies")
            if tool_fn and pdfs_available:
                try:
                    _emit({"type": "tool", "phase": "start", "step": 1, "tool": "search_policies", "arguments": {"query": question}, "label": "Searching policy knowledge base..."})
                    with trace_span("tool", "tool.search_policies", {"query": question[:120], "mode": "offline_fallback"}):
                        tool_res = tool_fn(query=question)
                    tools_called.append({
                        "tool": "search_policies",
                        "arguments": {"query": question},
                        "result": tool_res
                    })
                    _emit({"type": "tool", "phase": "complete", "step": 1, "tool": "search_policies", "status": "success", "label": "Completed search_policies"})
                except Exception:
                    tool_res = None

            retrieved_hits = (tool_res or {}).get("results", []) if isinstance(tool_res, dict) and tool_res.get("found") else []

            if not pdfs_available:
                answer = (
                    "I don't have any uploaded documents or policy files in the system right now, so I can't provide an answer for that question.\n\n"
                    "Once a policy PDF is uploaded in **Policies & Knowledge** (or a document is shared via **Upload**), ask me again and I'll be glad to help!"
                )
            elif route == "multimodal" or has_image:
                if retrieved_hits:
                    cite_lines = "\n".join(
                        f"- **[{h.get('source_file') or h.get('document_title')}, Page {h.get('page_number', 1)}]** ({h.get('section_heading') or 'Policy Clause'}): {(h.get('summary') or '').strip()}"
                        for h in retrieved_hits[:3]
                    )
                else:
                    cite_lines = "- No governing policy clause or guideline was found in the SiteSense knowledge repository matching this specific inquiry."
                answer = (
                    "### Executive Summary\n\n"
                    "Visual arrangement evaluated against retrieved operational policy records.\n\n"
                    "### Evidence Analysis\n\n"
                    "Attached site media queued for compliance inspection against retrieved policy standards.\n\n"
                    "### Policy Citations\n\n"
                    f"{cite_lines}\n\n"
                    "### Recommendation\n\n"
                    "Verify on-site conditions directly against the cited policy passages above."
                )
            elif not retrieved_hits:
                answer = (
                    "No governing policy clause or guideline was found in the SiteSense knowledge repository "
                    "for this specific inquiry. Please check the policy title or query terms."
                )
            else:
                bullet_lines = [
                    f"- **[{h.get('source_file') or h.get('document_title')}, Page {h.get('page_number', 1)}]** ({h.get('section_heading') or 'Clause'}): {(h.get('summary') or '').strip()}"
                    for h in retrieved_hits[:3]
                ]
                answer = "Based on the retrieved SiteSense policy documents:\n\n" + "\n".join(bullet_lines)

            elapsed = time.time() - start_time
            _emit_text_tokens(answer)
            memory.record_turn_context(
                session_id=session_id,
                user_id=user_id,
                site_id=site_id,
                question=question,
                answer=answer,
                tools_called=tools_called,
            )
            offline_usage = _usage_fields(answer, tokens_override=65, cost_override=0.0001)
            run_id = log_agent_run_to_neon(
                user_id, question, route, tools_called,
                offline_usage["total_tokens"], offline_usage["cost_usd"], elapsed,
                session_id=session_id, output=answer,
                prompt_tokens=offline_usage["prompt_tokens"],
                completion_tokens=offline_usage["completion_tokens"],
                token_source=offline_usage["token_source"],
                cost_source=offline_usage["cost_source"],
                memory_used=memory_used,
                memory_type=memory_type,
            ) if log_run else None
            return {
                "answer": answer,
                "route": route,
                "tools_called": tools_called,
                "tokens": offline_usage["total_tokens"],
                "prompt_tokens": offline_usage["prompt_tokens"],
                "completion_tokens": offline_usage["completion_tokens"],
                "token_source": offline_usage["token_source"],
                "cost": offline_usage["cost_usd"],
                "cost_source": offline_usage["cost_source"],
                "latency": round(elapsed, 3),
                "audit_run_id": run_id,
                "memory_used": memory_used,
                "memory_type": memory_type,
            }

        # Prepare context and least-privilege tool schemas
        if self.llm_client is not None:
            custom_models = list(
                dict.fromkeys([self.model_name, "openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
            )
            llm_targets = [
                LLMTarget(
                    provider="custom",
                    model=m,
                    span_name=f"model.groq.{m}",
                    client=self.llm_client,
                )
                for m in custom_models
            ]
        q_low = (question or "").strip().lower()
        is_mgr_assigned_by_me = (
            role_clean == "manager"
            and bool(
                re.search(
                    r"\bassigned\s+(?:by\s+me|under\s+me|by\s+myself)\b"
                    r"|\b(?:i|i've|i have)\s+assigned\b"
                    r"|\binspections?\s+under\s+me\b",
                    q_low,
                )
            )
        )
        schemas = [
            s
            for s in registry.get_all_schemas()
            if enforce_least_privilege_tool(s.get("function", {}).get("name", ""), role_clean)[0]
            and (tool_context is None or is_authorized(s.get("function", {}).get("name", ""), tool_context))
        ]
        role_prompt = prompt_manager.get_role_prompt(role_clean)
        system_prompt = f"{AGENT_PROMPT}\n\n{role_prompt}"
        if is_mgr_assigned_by_me:
            system_prompt += (
                "\n\nManager Assignment Scope Directive:\n"
                "- The manager is asking ONLY about inspections assigned by/under themselves.\n"
                "- You MUST call `get_inspections(assigned_only=True)` and report strictly those inspections "
                "(excluding other managers' inspections and unassigned field self-inspections)."
            )
        if long_term_block:
            system_prompt += f"\n\n{long_term_block}"
        if is_followup and session_history:
            followup_hint = memory.resolve_followup_hint(question, session_history)
            system_prompt += (
                "\n\nFollow-up Resolution Directive:\n"
                f"- {followup_hint}\n"
                "- Resolve elliptical time periods ('last month', 'yesterday', 'earlier'), site references ('there', 'that site'), "
                "and filters from prior turns, and execute fresh tools (`get_inspections`, `query_database`, `analyse_media`, `search_policies`) for the updated scope."
            )
        if not pdfs_available:
            schemas = [s for s in schemas if s.get("function", {}).get("name") != "search_policies"]
            system_prompt += (
                "\n\nKnowledge Base Note:\n"
                "- There are currently NO policy PDFs or uploaded documents stored in the system. Retrieval (`search_policies`) is disabled.\n"
                "- STRICT: Never provide general safety policy overviews, textbook definitions, generic best-practice checklists, or invented policy clauses when no documents are uploaded.\n"
                "- If the user asks about policies, rules, handbooks, or uploaded documents, respond briefly like a friendly companion saying you don't have any documents uploaded yet so you can't answer that question, and invite them to upload a PDF in Policies & Knowledge or Upload first.\n"
                "- Only call `get_inspections`, `summarize_cross_site`, `query_database` (if permitted), or `analyse_media` when the user asks for live site, inspection, detection, or ticket data (while still stating clearly that no policy documents exist in the system)."
            )

        messages = [
            {"role": "system", "content": system_prompt}
        ]

        # Inject session history if any exists
        messages.extend(session_history)
        messages.append({"role": "user", "content": question})

        iteration = 0
        final_answer = ""

        # Main reasoning loop
        active_target = llm_targets[0]
        SYNTHESIS_SYSTEM_PROMPT = prompt_manager.get_prompt("agent_synthesis")

        def _ordered_targets() -> List[LLMTarget]:
            return [active_target] + [t for t in llm_targets if t != active_target]

        def _serialize_tool_call(c: Any) -> Dict[str, Any]:
            tc: Dict[str, Any] = {
                "id": c.id,
                "type": "function",
                "function": {
                    "name": c.function.name,
                    "arguments": c.function.arguments,
                },
            }
            extra = getattr(c, "extra_content", None)
            if extra is None and hasattr(c, "model_extra") and isinstance(c.model_extra, dict):
                extra = c.model_extra.get("extra_content")
            if extra is not None:
                tc["extra_content"] = extra
            return tc

        def _messages_for_provider(raw_msgs: List[Dict[str, Any]], provider: str) -> List[Dict[str, Any]]:
            bounded_msgs = (
                compact_messages_for_limit(raw_msgs, max_total_chars=12500)
                if provider == "groq"
                else raw_msgs
            )
            cleaned: List[Dict[str, Any]] = []
            for m in bounded_msgs:
                if isinstance(m, dict) and m.get("tool_calls"):
                    m_copy = dict(m)
                    new_tcs: List[Dict[str, Any]] = []
                    for tc in m["tool_calls"]:
                        tc_copy = dict(tc)
                        if provider == "gemini":
                            extra = tc_copy.get("extra_content")
                            has_sig = (
                                isinstance(extra, dict)
                                and isinstance(extra.get("google"), dict)
                                and bool(extra["google"].get("thought_signature"))
                            )
                            if not has_sig:
                                merged_extra = dict(extra) if isinstance(extra, dict) else {}
                                merged_google = dict(merged_extra.get("google") or {}) if isinstance(merged_extra.get("google"), dict) else {}
                                merged_google["thought_signature"] = "skip_thought_signature_validator"
                                merged_extra["google"] = merged_google
                                tc_copy["extra_content"] = merged_extra
                        else:
                            tc_copy.pop("extra_content", None)
                        new_tcs.append(tc_copy)
                    m_copy["tool_calls"] = new_tcs
                    cleaned.append(m_copy)
                else:
                    cleaned.append(m)
            return cleaned

        def _synthesize_from_observations(instruction: str) -> str:
            """Synthesizes a clean final answer from collected tool_trace without triggering tool-call prompts."""
            nonlocal total_tokens, streamed_answer_live
            obs_payload = json.dumps(
                [
                    {"tool": t.get("tool"), "arguments": t.get("arguments"), "result": t.get("result")}
                    for t in tool_trace
                ],
                default=str,
            )[:4800]
            recent_history_text = "\n".join(
                f"{m.get('role', 'user').capitalize()}: {str(m.get('content') or '')[:200]}"
                for m in session_history[-3:]
                if m.get("content")
            )
            synth_messages = [
                {"role": "system", "content": f"{SYNTHESIS_SYSTEM_PROMPT}\n\n{role_prompt}"},
                {
                    "role": "user",
                    "content": (
                        (f"Recent session history:\n{recent_history_text}\n\n" if recent_history_text else "")
                        + (f"{long_term_block[:1500]}\n\n" if long_term_block else "")
                        + f"User question: {question[:1200]}\n\n"
                        f"Collected tool observations:\n{obs_payload}\n\n"
                        f"{instruction}"
                    ),
                },
            ]
            for t in _ordered_targets():
                target_synth_msgs = (
                    compact_messages_for_limit(synth_messages, max_total_chars=11000)
                    if t.provider == "groq"
                    else synth_messages
                )
                try:
                    if event_callback is not None and self.llm_client is None:
                        with trace_span(
                            "model",
                            t.span_name,
                            {"model": t.model, "provider": t.provider, "phase": "synthesize_stream"},
                        ):
                            stream_resp = t.client.chat.completions.create(
                                model=t.model,
                                messages=target_synth_msgs,
                                temperature=self.temperature,
                                stream=True,
                            )
                        chunks: List[str] = []
                        prebuf: List[str] = []
                        flushed_prefix = False
                        aborted_pseudo_tool = False
                        for chunk in stream_resp:
                            delta = ""
                            if getattr(chunk, "choices", None):
                                d = getattr(chunk.choices[0], "delta", None)
                                delta = getattr(d, "content", None) or ""
                            u = getattr(chunk, "usage", None) or getattr(getattr(chunk, "x_groq", None), "usage", None)
                            if u:
                                _record_usage(u)
                            if not delta:
                                continue
                            chunks.append(delta)
                            if not flushed_prefix:
                                prebuf.append(delta)
                                joined = "".join(prebuf)
                                if len(joined) >= 60:
                                    if "<tool_call>" in joined or "<function=" in joined or (
                                        '"tool"' in joined and '"arguments"' in joined
                                    ):
                                        aborted_pseudo_tool = True
                                        break
                                    _emit({"type": "token", "text": joined})
                                    flushed_prefix = True
                                    streamed_answer_live = True
                            else:
                                _emit({"type": "token", "text": delta})
                                streamed_answer_live = True
                        if aborted_pseudo_tool:
                            continue
                        if not flushed_prefix and prebuf:
                            rem = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', "".join(prebuf)).strip()
                            if rem:
                                _emit({"type": "token", "text": rem})
                                streamed_answer_live = True
                        raw = "".join(chunks).strip()
                        raw = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw).strip()
                        raw = re.sub(r'<function=[\s\S]*?</function>', '', raw).strip()
                        if raw:
                            return raw
                    else:
                        with trace_span(
                            "model",
                            t.span_name,
                            {"model": t.model, "provider": t.provider, "phase": "synthesize"},
                        ) as model_span:
                            synth_resp = t.client.chat.completions.create(
                                model=t.model,
                                messages=target_synth_msgs,
                                temperature=self.temperature,
                            )
                            if model_span is not None and hasattr(synth_resp, "usage") and synth_resp.usage:
                                model_span.set_attribute("tokens", synth_resp.usage.total_tokens)
                        if hasattr(synth_resp, "usage") and synth_resp.usage:
                            _record_usage(synth_resp.usage)
                        raw = (synth_resp.choices[0].message.content or "").strip()
                        raw = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw).strip()
                        raw = re.sub(r'<function=[\s\S]*?</function>', '', raw).strip()
                        # Reject accidental raw JSON pseudo-tool-call responses
                        if re.search(r'"tool"\s*:\s*"[a-z_]+"', raw) and re.search(r'"arguments"\s*:', raw) and len(raw) < 900:
                            continue
                        if raw:
                            return raw
                except Exception as synth_err:
                    print(f"  [LLM Synthesis Warning] {t.provider}/{t.model} failed ({type(synth_err).__name__}), trying next...", flush=True)
                    continue
            return ""

        def _current_cost() -> Optional[float]:
            if self.cost_per_1k_tokens is None:
                return None
            return round((total_tokens / 1000.0) * self.cost_per_1k_tokens, 6)

        while True:
            if (time.time() - start_time) >= run_timeout:
                stop_reason = "timeout"
                break
            current_cost = _current_cost()
            if current_cost is not None and current_cost >= run_max_cost:
                stop_reason = "cost_ceiling"
                break
            if iteration >= run_max_iterations:
                stop_reason = "iteration_cap"
                break

            iteration += 1

            response = None
            last_err = None
            for t in _ordered_targets():
                try:
                    if (time.time() - start_time) >= run_timeout:
                        stop_reason = "timeout"
                        break
                    call_kwargs: Dict[str, Any] = {
                        "model": t.model,
                        "messages": _messages_for_provider(messages, t.provider),
                        "tools": schemas,
                        "tool_choice": "auto",
                        "temperature": self.temperature,
                    }
                    if self.llm_client is None:
                        rem = max(1.0, run_timeout - (time.time() - start_time))
                        call_kwargs["timeout"] = min(rem, 18.0) if t.provider == "ollama" else rem
                    with trace_span(
                        "model",
                        t.span_name,
                        {"model": t.model, "provider": t.provider, "phase": "reason", "iteration": iteration},
                    ) as model_span:
                        response = t.client.chat.completions.create(**call_kwargs)
                        if model_span is not None and hasattr(response, "usage") and response.usage:
                            model_span.set_attribute("tokens", response.usage.total_tokens)
                    active_target = t
                    break
                except Exception as call_err:
                    if is_size_limit_error(call_err):
                        compact_msgs = compact_messages_for_limit(call_kwargs["messages"], max_total_chars=8000)
                        if compact_msgs != call_kwargs["messages"]:
                            try:
                                compact_kwargs = dict(call_kwargs)
                                compact_kwargs["messages"] = compact_msgs
                                response = t.client.chat.completions.create(**compact_kwargs)
                                active_target = t
                                break
                            except Exception as compact_err:
                                call_err = compact_err
                    last_err = call_err
                    if is_recoverable_llm_error(call_err):
                        log_flow_step(
                            "MODEL_FAIL",
                            f"LLM fallback triggered on {t.provider}/{t.model}: {type(call_err).__name__}: {str(call_err)[:140]}",
                            level="warning",
                        )
                        continue
                    log_flow_step(
                        "MODEL_FAIL",
                        f"LLM API failure on {t.provider}/{t.model}: {type(call_err).__name__}: {str(call_err)[:140]}",
                        level="error",
                    )
                    raise call_err

            if stop_reason == "timeout" and response is None and not (pdfs_available and route in ("policy", "hybrid")):
                break

            if response is None:
                err_lower = str(last_err).lower() if last_err else ""
                is_tool_err = any(
                    tok in err_lower
                    for tok in ("tool_use_failed", "tool call validation failed", "failed_generation")
                )
                if not is_tool_err and last_err:
                    # Only raise non-tool fatal errors if we also cannot recover below
                    log_flow_step(
                        "MODEL_FAIL",
                        f"All tool-calling LLM models failed: {type(last_err).__name__}: {str(last_err)[:140]}",
                        level="warning",
                    )

                # Graceful recovery without tools: ground via search_policies only if indexed PDFs exist
                if pdfs_available and not any(t.get("tool") == "search_policies" for t in tool_trace):
                    try:
                        pol_res = registry.execute("search_policies", {"query": question})
                        tool_trace.append({
                            "step": iteration,
                            "tool": "search_policies",
                            "arguments": {"query": question},
                            "status": "success" if pol_res.get("success", True) else "error",
                            "result": pol_res.get("result") or pol_res.get("error"),
                        })
                    except Exception as pol_err:
                        print(f"  [Policy Recovery Warning] {pol_err}", flush=True)

                obs_context = json.dumps([t.get("result") for t in tool_trace if t.get("result")], default=str)[:6000]
                recovery_messages = list(messages)
                if obs_context and obs_context != "[]":
                    recovery_messages.append({
                        "role": "user",
                        "content": (
                            f"Using these retrieved policy and operational observations:\n{obs_context}\n\n"
                            f"Answer the user's question accurately with citations. Do NOT output any <tool_call> or <function= tags."
                        ),
                    })
                else:
                    recovery_messages.append({
                        "role": "user",
                        "content": "Answer the user's question directly and concisely based on your SiteSense capabilities and policy knowledge. Do NOT output any <tool_call> or <function= tags.",
                    })

                if (time.time() - start_time) < (run_timeout - 2.0):
                    for t in _ordered_targets():
                        try:
                            rec_resp = t.client.chat.completions.create(
                                model=t.model,
                                messages=_messages_for_provider(recovery_messages, t.provider),
                                temperature=0.1,
                            )
                            if hasattr(rec_resp, "usage") and rec_resp.usage:
                                _record_usage(rec_resp.usage)
                            raw_rec = (rec_resp.choices[0].message.content or "").strip()
                            raw_rec = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw_rec).strip()
                            raw_rec = re.sub(r'<function=[\s\S]*?</function>', '', raw_rec).strip()
                            if raw_rec:
                                final_answer = raw_rec
                                stop_reason = "completed"
                                break
                        except Exception as rec_err:
                            log_flow_step(
                                "MODEL_FAIL",
                                f"Synthesis fallback failed on {t.provider}/{t.model}: {type(rec_err).__name__}: {str(rec_err)[:120]}",
                                level="warning",
                            )
                            continue

                if final_answer:
                    stop_reason = "completed"
                    break

                # Deterministic fallback directly from search_policies results or explicit refusal
                for t in tool_trace:
                    if t.get("tool") == "search_policies" and isinstance(t.get("result"), dict):
                        res = t["result"]
                        if res.get("found") is False:
                            final_answer = (
                                "No governing policy clause or guideline was found in the SiteSense knowledge repository "
                                "for this specific inquiry. Please check the policy title or query terms."
                            )
                            break
                        hits = res.get("results") or res.get("clauses") or []
                        if hits:
                            lines = ["Here are the relevant SiteSense company policies found:\n"]
                            for c in hits[:5]:
                                src = c.get("source_file") or c.get("policy_code") or c.get("code") or "Policy"
                                page = c.get("page_number", 1)
                                title = c.get("section_heading") or c.get("title") or c.get("section") or ""
                                snippet = (c.get("summary") or c.get("content") or c.get("text") or "").strip()[:350]
                                lines.append(f"- **[{src}, Page {page}]** {title}: {snippet}")
                            final_answer = "\n".join(lines)
                            break

                if final_answer:
                    stop_reason = "completed"
                    break
                if last_err:
                    raise last_err
                raise RuntimeError("All Groq models unavailable.")

            choice = response.choices[0]
            msg = choice.message
            if hasattr(response, "usage") and response.usage:
                _record_usage(response.usage)

            # Process tool calls (ignore hallucinated Harmony pseudo-tools such as 'commentary')
            if msg.tool_calls:
                valid_calls = [
                    c for c in msg.tool_calls
                    if registry.get_tool(c.function.name) is not None
                ]
                if not valid_calls:
                    cleaned_text = (msg.content or "").strip()
                    cleaned_text = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', cleaned_text).strip()
                    if cleaned_text:
                        final_answer = cleaned_text
                        break
                    if tool_trace:
                        final_answer = _synthesize_from_observations(
                            "Provide your final concise answer and policy citations to the user based on the collected observations."
                        )
                        if final_answer:
                            break
                    messages.append({
                        "role": "user",
                        "content": "Respond directly to the user using only registered tools if needed; do not call 'commentary' or pseudo-tools.",
                    })
                    continue

                messages.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [_serialize_tool_call(c) for c in valid_calls],
                })

                for call in valid_calls:
                    if (time.time() - start_time) >= run_timeout:
                        stop_reason = "timeout"
                        break
                    current_cost = _current_cost()
                    if current_cost is not None and current_cost >= run_max_cost:
                        stop_reason = "cost_ceiling"
                        break

                    fn_name = call.function.name
                    try:
                        fn_args = json.loads(call.function.arguments)
                    except Exception:
                        fn_args = {}

                    print(f"  [Agent Step {iteration}] Calling tool: {fn_name} with {fn_args}", flush=True)
                    step_num = len(tool_trace) + 1
                    _emit({
                        "type": "tool",
                        "phase": "start",
                        "step": step_num,
                        "iteration": iteration,
                        "tool": fn_name,
                        "arguments": fn_args,
                        "label": f"Running {fn_name}...",
                    })
                    tool_t0 = time.perf_counter()

                    if is_mgr_assigned_by_me and fn_name == "get_inspections":
                        fn_args["assigned_only"] = True

                    # Enforce least-privilege tool RBAC (including query_database restriction)
                    is_allowed_tool, deny_reason = enforce_least_privilege_tool(fn_name, role_clean)
                    if not is_allowed_tool:
                        exec_result = {
                            "success": False,
                            "error": deny_reason,
                        }
                    else:
                        # Execute tool via registry inside trace span
                        with trace_span(
                            "tool",
                            f"tool.{fn_name}",
                            {"tool": fn_name, "step": step_num, "iteration": iteration},
                        ) as tool_span:
                            exec_result = registry.execute(fn_name, fn_args)
                            if tool_span is not None:
                                tool_span.set_attribute("success", exec_result.get("success", True))
                                if not exec_result.get("success", True):
                                    tool_span.status = "error"
                                    tool_span.error = str(exec_result.get("error") or "Tool execution failed")
                    tool_latency_ms = round((time.perf_counter() - tool_t0) * 1000.0, 2)
                    tool_status = "success" if exec_result.get("success", True) else "error"
                    if tool_status == "success":
                        raw_res = exec_result.get("result")
                        res_preview = None
                        if isinstance(raw_res, dict):
                            if "row_count" in raw_res:
                                res_preview = f"rows={raw_res.get('row_count')}"
                            elif "count" in raw_res:
                                res_preview = f"hits={raw_res.get('count')}"
                            elif "report_id" in raw_res or "id" in raw_res:
                                res_preview = f"id={raw_res.get('report_id') or raw_res.get('id')}"
                            elif raw_res.get("message"):
                                res_preview = str(raw_res.get("message"))[:100]
                        elif raw_res is not None:
                            res_preview = str(raw_res)[:100]
                        log_flow_step(
                            "TOOL",
                            f"Tool call : {fn_name}",
                            args=fn_args,
                            output=res_preview,
                            status=tool_status,
                            latency_ms=tool_latency_ms,
                        )
                    else:
                        log_flow_step(
                            "ISSUE",
                            f"Tool call failed : {fn_name} -> {exec_result.get('error')}",
                            level="warning",
                            latency_ms=tool_latency_ms,
                        )
                    safe_exec_result = (
                        _sanitize_nested_strings(exec_result)
                        if fn_name in ("search_policies", "review_extractions", "analyse_media")
                        else exec_result
                    )
                    output_str = json.dumps(safe_exec_result, default=str)

                    tool_trace.append({
                        "step": step_num,
                        "iteration": iteration,
                        "tool": fn_name,
                        "arguments": fn_args,
                        "thought": (msg.content or "").strip() or None,
                        "status": tool_status,
                        "latency_ms": tool_latency_ms,
                        "result": exec_result.get("result") if exec_result.get("success", True) else exec_result.get("error"),
                    })
                    _emit({
                        "type": "tool",
                        "phase": "complete",
                        "step": step_num,
                        "iteration": iteration,
                        "tool": fn_name,
                        "status": tool_status,
                        "latency_ms": tool_latency_ms,
                        "label": f"Completed {fn_name} ({round(tool_latency_ms)} ms)",
                    })

                    # Supply observation back to context
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": fn_name,
                        "content": output_str
                    })

                    # Pure single-intent policy Q&A fast-path (only when no downstream action/report/ticket/media steps are needed)
                    q_lower = question.lower()
                    requires_multi_step = any(
                        kw in q_lower
                        for kw in ("ticket", "report", "analyse", "analyze", "detection", "database", "extract", "review", "inspection", "evidence")
                    )
                    if route == "policy" and not requires_multi_step and fn_name == "search_policies":
                        if exec_result.get("result", {}).get("found"):
                            raw_synth = _synthesize_from_observations(
                                "Based on the governing policy standards retrieved above, provide a comprehensive, well-structured compliance answer with exact policy citations. "
                                "Only state facts and keywords directly supported by the retrieved passages; if part of the question isn't covered, say so clearly."
                            )
                            if raw_synth:
                                final_answer = raw_synth
                                break
                        elif exec_result.get("result", {}).get("found") is False:
                            final_answer = (
                                "I searched the uploaded policy and document files in the system, "
                                "but couldn't find any clause or section covering that specific topic or keyword.\n\n"
                                "Please check the wording or upload the relevant document under **Policies & Knowledge** or **Upload** if it hasn't been added yet."
                            )
                            break

                if stop_reason in ("timeout", "cost_ceiling"):
                    break
                if final_answer:
                    stop_reason = "completed"
                    break
            else:
                # Agent concluded reasoning
                final_answer = (msg.content or "").strip()
                final_answer = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', final_answer).strip()
                if not final_answer and tool_trace:
                    final_answer = _synthesize_from_observations(
                        "Provide your final concise answer and policy citations to the user based on the collected observations."
                    )
                break

        # Fallback if loop stopped due to iteration cap / timeout / cost ceiling
        if not final_answer and tool_trace:
            if stop_reason in ("completed",):
                final_answer = _synthesize_from_observations(
                    "Synthesize a clear summary answer, exact findings/metrics, and policy citations from the observations above."
                )
            else:
                stop_stage = "MODEL_FAIL" if stop_reason == "timeout" else "ISSUE"
                log_flow_step(
                    stop_stage,
                    f"Agent stopped early due to {stop_reason} after {iteration} iteration(s)",
                    level="warning",
                )
                steps_summary = "; ".join(
                    f"Step {t['step']} ({t['tool']}: {t['status']})" for t in tool_trace
                )
                final_answer = (
                    f"Agent stopped early due to {stop_reason.replace('_', ' ')} after {iteration} iteration(s). "
                    f"Completed tool steps: {steps_summary}."
                )

        if not final_answer:
            final_answer = (
                f"Agent stopped due to {stop_reason.replace('_', ' ')}. "
                "Please review the collected trace steps or adjust limits."
            )

        # Align policy route with executed tools (never leave policy route silently missing search_policies)
        executed_tools = {t.get("tool") for t in tool_trace if isinstance(t, dict) and t.get("tool")}
        if route == "policy" and "search_policies" not in executed_tools:
            if "query_database" in executed_tools:
                route = "database"
            elif not pdfs_available:
                route = "general"
            elif stop_reason in ("timeout", "cost_ceiling", "iteration_cap"):
                route = "general"
            else:
                ans_low = (final_answer or "").lower()
                is_refusal = any(
                    tok in ans_low
                    for tok in ("cannot ", "can't ", "read-only", "unable to ", "not permitted", "stopped due to timeout")
                )
                if is_refusal:
                    route = "general"
                else:
                    try:
                        pol_res = registry.execute("search_policies", {"query": question})
                        pol_payload = pol_res.get("result") if pol_res.get("success", True) else pol_res.get("error")
                        tool_trace.append({
                            "step": len(tool_trace) + 1,
                            "iteration": iteration,
                            "tool": "search_policies",
                            "arguments": {"query": question},
                            "status": "success" if pol_res.get("success", True) else "error",
                            "latency_ms": 0.0,
                            "result": pol_payload,
                        })
                    except Exception:
                        route = "general"

        # Enforce grounded [source_file, Page X] citation validation on policy answers
        retrieved_policy_hits = []
        for t in tool_trace:
            if t.get("tool") == "search_policies" and isinstance(t.get("result"), dict):
                res = t["result"]
                if res.get("found") and res.get("results"):
                    retrieved_policy_hits.extend(res["results"])
        if retrieved_policy_hits:
            try:
                from genai.qa.grounded_qa import validate_grounded_citations

                final_answer = validate_grounded_citations(final_answer, retrieved_policy_hits)["answer"]
            except Exception:
                pass

        # Validate outgoing response against secret/script leakage & stray markup
        with trace_span("guardrail", "agent.output_guardrail") as out_guard_span:
            out_clean, out_reason, safe_final_answer = validate_output_guardrail(final_answer)
            final_answer = safe_final_answer
            if out_guard_span is not None:
                out_guard_span.set_attribute("passed", out_clean)
                if not out_clean:
                    out_guard_span.set_attribute("sanitized_reason", out_reason)

        # Emit progressive token events when final_answer wasn't already streamed live
        if not streamed_answer_live and final_answer:
            _emit_text_tokens(final_answer)

        # Telemetry calculations
        cost = _current_cost()
        elapsed = time.time() - start_time

        # Update short-term session memory and persistent per-user / per-site memory
        memory.record_turn_context(
            session_id=session_id,
            user_id=user_id,
            site_id=site_id,
            question=question,
            answer=final_answer,
            tools_called=tool_trace,
        )

        # Log to Neon DB
        final_usage = _usage_fields(final_answer, cost_override=cost)
        run_id = (
            log_agent_run_to_neon(
                user_id=user_id,
                question=question,
                route=route,
                tools_called=tool_trace,
                tokens=final_usage["total_tokens"],
                cost=final_usage["cost_usd"],
                latency=elapsed,
                session_id=session_id,
                output=final_answer,
                prompt_tokens=final_usage["prompt_tokens"],
                completion_tokens=final_usage["completion_tokens"],
                token_source=final_usage["token_source"],
                cost_source=final_usage["cost_source"],
                memory_used=memory_used,
                memory_type=memory_type,
            )
            if log_run
            else None
        )

        result_payload = {
            "answer": final_answer,
            "route": route,
            "tools_called": tool_trace,
            "iterations": iteration,
            "stop_reason": stop_reason,
            "tokens": final_usage["total_tokens"],
            "prompt_tokens": final_usage["prompt_tokens"],
            "completion_tokens": final_usage["completion_tokens"],
            "token_source": final_usage["token_source"],
            "cost": final_usage["cost_usd"],
            "cost_source": final_usage["cost_source"],
            "max_cost_usd": run_max_cost,
            "timeout_seconds": run_timeout,
            "latency": round(elapsed, 3),
            "audit_run_id": run_id,
            "memory_used": memory_used,
            "memory_type": memory_type,
        }

        # Cache result in GenAI Semantic Cache (never cache failed, incomplete, or timeout runs)
        if (
            effective_use_cache
            and cache_manager
            and cache_scope
            and final_answer
            and stop_reason == "completed"
            and "agent stopped due to" not in final_answer.lower()
            and not has_image
            and image_path is None
            and image_bytes is None
            and (pdfs_available or route not in ("policy", "hybrid"))
        ):
            try:
                if hasattr(cache_manager, "embed_text"):
                    if query_embedding is None:
                        query_embedding = cache_manager.embed_text(question)
                    cache_manager.put(
                        question,
                        result_payload,
                        cost=cost,
                        latency=elapsed,
                        query_embedding=query_embedding,
                        scope=cache_scope,
                    )
                else:
                    cache_manager.put(
                        question,
                        result_payload,
                        cost=cost,
                        latency=elapsed,
                        scope=cache_scope,
                    )
            except Exception:
                pass

        return result_payload

    def run_detection_report_workflow(
        self,
        detection_id: Any,
        *,
        user_id: Optional[str] = None,
        user_role: Optional[str] = "admin",
        site_ids: Optional[Iterable[Any]] = None,
        company_id: Optional[str] = None,
        tool_context: Optional[ToolContext] = None,
        export_pdf: bool = True,
        min_confidence: float = 0.0,
        only_violations: bool = False,
        force: bool = True,
        log_run: bool = True,
        db: Any = None,
    ) -> Dict[str, Any]:
        """Run the Feature 4.12 per-detection agent report workflow for one detection."""
        from agentic.detection_report_workflow import run_detection_report_for_detection

        return run_detection_report_for_detection(
            detection_id,
            user_id=user_id,
            user_role=user_role,
            site_ids=site_ids,
            company_id=company_id,
            tool_context=tool_context,
            export_pdf=export_pdf,
            min_confidence=min_confidence,
            only_violations=only_violations,
            force=force,
            log_run=log_run,
            db=db,
        )
