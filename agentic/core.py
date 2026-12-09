"""
SiteSense Operations Agent - Core Runtime.

Orchestrates the ReAct (Reason-Act-Observe) loop using Groq function calling,
delegates tasks to registered domain tools, and records full audit traces
to the Postgres 'agent_runs' table.
"""

import os
import re
import json
import time
import uuid
from pathlib import Path
from typing import Dict, Any, Iterable, List, Optional, Callable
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
    reset_tool_context,
    set_tool_context,
)
from agentic.tools.query_database import get_db_url
from agentic.tracing_bridge import (
    ensure_root_trace,
    get_current_trace,
    link_agent_run,
    trace_span,
)

# Integration with GenAI Module 3 (Prompt Management & Semantic Caching)
from genai.prompts.prompt_manager import prompt_manager

AGENT_PROMPT = prompt_manager.get_prompt("agent_system")

try:
    from genai.caching.cache_manager import cache_manager
except Exception:
    cache_manager = None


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
) -> Optional[str]:
    """Logs the full execution trace (agent_runs + agent_tool_calls) to Neon PostgreSQL."""
    db_url = get_db_url()
    if not db_url:
        return None

    parsed_user_id = None
    if user_id:
        try:
            parsed_user_id = str(uuid.UUID(str(user_id)))
        except Exception:
            parsed_user_id = None

    parsed_session_id = None
    if session_id:
        try:
            parsed_session_id = str(uuid.UUID(str(session_id)))
        except Exception:
            parsed_session_id = None

    run_id = str(uuid.uuid4())
    run_status = status or ("blocked" if route == "blocked" else "success")
    run_output = output if output is not None else (
        f"Completed via {route} route ({len(tools_called)} tools, {tokens} tokens, {round(latency, 2)}s)"
    )
    latency_ms = round(float(latency or 0.0) * 1000.0, 2)

    try:
        with psycopg2.connect(db_url) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO agent_runs (
                        agent_runs_id, user_id, session_id, status,
                        input, output, route, total_tokens,
                        estimated_cost_usd, latency_ms, error,
                        started_at, completed_at
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s,
                        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                    )
                    RETURNING agent_runs_id;
                    """,
                    (
                        run_id,
                        parsed_user_id,
                        parsed_session_id,
                        run_status[:50],
                        question,
                        run_output[:32000],
                        (route or "multimodal")[:50],
                        int(tokens or 0),
                        float(cost or 0.0),
                        latency_ms,
                        error,
                    ),
                )
                row = cur.fetchone()
                persisted_run_id = str(row[0]) if row else run_id

                for tc in (tools_called or []):
                    if not isinstance(tc, dict):
                        continue
                    tc_name = str(tc.get("tool") or tc.get("name") or "agent_tool")[:100]
                    tc_args = tc.get("arguments")
                    if not isinstance(tc_args, dict):
                        tc_args = {"raw_arguments": tc_args}
                    tc_res = tc.get("result")
                    if tc_res is not None and not isinstance(tc_res, dict):
                        tc_res = {"value": tc_res}
                    tc_status = str(tc.get("status") or "success")[:50]
                    tc_lat = float(tc.get("latency_ms") or 0.0)
                    cur.execute(
                        """
                        INSERT INTO agent_tool_calls (
                            agent_tool_calls_id, agent_run_id, tool_name,
                            arguments, result, status, latency_ms, created_at
                        )
                        VALUES (%s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, CURRENT_TIMESTAMP);
                        """,
                        (
                            str(uuid.uuid4()),
                            persisted_run_id,
                            tc_name,
                            json.dumps(tc_args, default=str),
                            json.dumps(tc_res, default=str) if tc_res is not None else None,
                            tc_status,
                            tc_lat,
                        ),
                    )
                audit_payload = {
                    "agent_run_id": persisted_run_id,
                    "session_id": parsed_session_id,
                    "question": question,
                    "route": route or "multimodal",
                    "status": run_status,
                    "total_tokens": int(tokens or 0),
                    "estimated_cost_usd": float(cost or 0.0),
                    "latency_ms": latency_ms,
                    "tools_called": tools_called or [],
                    "output": run_output[:8000],
                }
                cur.execute(
                    """
                    INSERT INTO audit_logs (
                        audit_logs_id, user_id, action, entity_type, entity_id, details, created_at
                    )
                    VALUES (%s, %s, 'agent_run', 'agent_run', %s, %s::json, CURRENT_TIMESTAMP);
                    """,
                    (
                        str(uuid.uuid4()),
                        parsed_user_id,
                        persisted_run_id,
                        json.dumps(audit_payload, default=str),
                    ),
                )
                return persisted_run_id
    except Exception as err:
        print(f"[Audit Log Warning] Could not persist agent run: {err}")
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
        self.cost_per_1k_tokens = (
            s.AGENT_COST_PER_1K_TOKENS if cost_per_1k_tokens is None else float(cost_per_1k_tokens)
        )
        self.api_key = s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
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
        run_max_iterations = self.max_iterations if max_iterations is None else int(max_iterations)
        run_timeout = self.timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        run_max_cost = self.max_cost_usd if max_cost_usd is None else float(max_cost_usd)
        stop_reason = "completed"
        streamed_answer_live = False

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
            run_id = (
                log_agent_run_to_neon(
                    user_id=user_id,
                    question=question,
                    route="blocked",
                    tools_called=[],
                    tokens=0,
                    cost=0.0,
                    latency=elapsed,
                    session_id=session_id,
                    output=blocked_ans,
                    status="blocked",
                    error=guard_reason,
                )
                if log_run
                else None
            )
            return {
                "answer": blocked_ans,
                "route": "blocked",
                "tools_called": [],
                "tokens": 0,
                "cost": 0.0,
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
            run_id = log_agent_run_to_neon(
                user_id, question, "blocked", [], 25, 0.0001, elapsed,
                session_id=session_id, output=refusal_msg, status="blocked"
            ) if log_run else None
            return {
                "answer": refusal_msg,
                "route": "blocked",
                "tools_called": [],
                "tokens": 25,
                "cost": 0.0001,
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
                    cached_route = cached_data.get("route", "cached")
                    if cached_route == "policy" and not pdfs_available:
                        cached_data = None
                    elif cached_route != "database" or role_clean in allowed_db_roles:
                        cached_answer = cached_data.get("answer", "")
                        _emit({"type": "route", "route": cached_route})
                        _emit_text_tokens(cached_answer)
                        return {
                            "answer": cached_answer,
                            "route": cached_route,
                            "tools_called": cached_data.get("tools_called", []),
                            "tokens": 0,
                            "cost": 0.0,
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

        # Load longer-term per-user & per-site operational memory context
        with trace_span("memory", "memory.context_load", {"history_turns": len(session_history) // 2}) as mem_span:
            long_term_block = memory.build_memory_context_block(
                session_id=session_id,
                user_id=user_id,
                site_id=site_id,
                question=question,
            )
            if mem_span is not None:
                mem_span.set_attribute("has_long_term", bool(long_term_block))
        memory_used = bool(session_history or long_term_block)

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
            run_id = log_agent_run_to_neon(
                user_id, question, route, [], 35, 0.0001, elapsed,
                session_id=session_id, output=greeting
            ) if log_run else None
            return {
                "answer": greeting,
                "route": route,
                "tools_called": [],
                "tokens": 35,
                "cost": 0.0001,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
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
            run_id = log_agent_run_to_neon(
                user_id, question, route, [], 0, 0.0, elapsed, session_id=session_id, output=companion_reply
            ) if log_run else None
            return {
                "answer": companion_reply,
                "route": route,
                "tools_called": [],
                "tokens": 0,
                "cost": 0.0,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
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
                run_id = (
                    log_agent_run_to_neon(
                        user_id, question, "multimodal", vqa_tools, 0, 0.0, elapsed,
                        session_id=session_id, output=vqa_res["answer"]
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
                    "tokens": 0,
                    "cost": 0.0,
                    "latency": round(elapsed, 3),
                    "audit_run_id": run_id,
                }
            except Exception as vqa_err:
                print(f"[MultimodalVQA Warning] Falling back to ReAct loop: {vqa_err}")

        # Offline fallback when GROQ_API_KEY is not configured and no custom llm_client supplied
        if not self.api_key and self.llm_client is None:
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
            run_id = log_agent_run_to_neon(
                user_id, question, route, tools_called, 65, 0.0001, elapsed,
                session_id=session_id, output=answer
            ) if log_run else None
            return {
                "answer": answer,
                "route": route,
                "tools_called": tools_called,
                "tokens": 65,
                "cost": 0.0001,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id,
                "memory_used": memory_used,
            }

        # Prepare context and least-privilege tool schemas
        client = self.llm_client or Groq(api_key=self.api_key, timeout=run_timeout, max_retries=0)
        schemas = [
            s
            for s in registry.get_all_schemas()
            if enforce_least_privilege_tool(s.get("function", {}).get("name", ""), role_clean)[0]
        ]
        system_prompt = AGENT_PROMPT
        if long_term_block:
            system_prompt += f"\n\n{long_term_block}"
        if not pdfs_available:
            schemas = [s for s in schemas if s.get("function", {}).get("name") != "search_policies"]
            system_prompt += (
                "\n\nKnowledge Base Note:\n"
                "- There are currently NO policy PDFs or uploaded documents stored in the system. Retrieval (`search_policies`) is disabled.\n"
                "- STRICT: Never provide general safety policy overviews, textbook definitions, generic best-practice checklists, or invented policy clauses when no documents are uploaded.\n"
                "- If the user asks about policies, rules, handbooks, or uploaded documents, respond briefly like a friendly companion saying you don't have any documents uploaded yet so you can't answer that question, and invite them to upload a PDF in Policies & Knowledge or Upload first.\n"
                "- Only call `query_database` or `analyse_media` when the user is specifically asking for live site, inspection, detection, or ticket data (while still stating clearly that no policy documents exist in the system)."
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
        active_model = self.model_name
        available_models = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
        SYNTHESIS_SYSTEM_PROMPT = prompt_manager.get_prompt("agent_synthesis")

        def _synthesize_from_observations(instruction: str) -> str:
            """Synthesizes a clean final answer from collected tool_trace without triggering tool-call prompts."""
            nonlocal total_tokens, streamed_answer_live
            obs_payload = json.dumps(
                [
                    {"tool": t.get("tool"), "arguments": t.get("arguments"), "result": t.get("result")}
                    for t in tool_trace
                ],
                default=str,
            )[:7500]
            recent_history_text = "\n".join(
                f"{m.get('role', 'user').capitalize()}: {str(m.get('content') or '')[:240]}"
                for m in session_history[-4:]
                if m.get("content")
            )
            synth_messages = [
                {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        (f"Recent session history:\n{recent_history_text}\n\n" if recent_history_text else "")
                        + (f"{long_term_block}\n\n" if long_term_block else "")
                        + f"User question: {question}\n\n"
                        f"Collected tool observations:\n{obs_payload}\n\n"
                        f"{instruction}"
                    ),
                },
            ]
            synth_order = [active_model] + [m for m in available_models if m != active_model]
            for m in synth_order:
                try:
                    if event_callback is not None and self.llm_client is None:
                        with trace_span(
                            "model",
                            f"model.groq.{m}",
                            {"model": m, "phase": "synthesize_stream"},
                        ):
                            stream_resp = client.chat.completions.create(
                                model=m,
                                messages=synth_messages,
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
                            if u and getattr(u, "total_tokens", None):
                                total_tokens += int(u.total_tokens)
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
                            f"model.groq.{m}",
                            {"model": m, "phase": "synthesize"},
                        ) as model_span:
                            synth_resp = client.chat.completions.create(
                                model=m,
                                messages=synth_messages,
                                temperature=self.temperature,
                            )
                            if model_span is not None and hasattr(synth_resp, "usage") and synth_resp.usage:
                                model_span.set_attribute("tokens", synth_resp.usage.total_tokens)
                        if hasattr(synth_resp, "usage") and synth_resp.usage:
                            total_tokens += synth_resp.usage.total_tokens
                        raw = (synth_resp.choices[0].message.content or "").strip()
                        raw = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw).strip()
                        raw = re.sub(r'<function=[\s\S]*?</function>', '', raw).strip()
                        # Reject accidental raw JSON pseudo-tool-call responses
                        if re.search(r'"tool"\s*:\s*"[a-z_]+"', raw) and re.search(r'"arguments"\s*:', raw) and len(raw) < 900:
                            continue
                        if raw:
                            return raw
                except Exception as synth_err:
                    print(f"  [Groq Synthesis Warning] Model {m} failed ({type(synth_err).__name__}), trying next...", flush=True)
                    continue
            return ""

        def _current_cost() -> float:
            return round((total_tokens / 1000.0) * self.cost_per_1k_tokens, 6)

        while True:
            if (time.time() - start_time) >= run_timeout:
                stop_reason = "timeout"
                break
            if _current_cost() >= run_max_cost:
                stop_reason = "cost_ceiling"
                break
            if iteration >= run_max_iterations:
                stop_reason = "iteration_cap"
                break

            iteration += 1

            response = None
            models_to_try = [active_model]
            for fb in available_models:
                if fb not in models_to_try:
                    models_to_try.append(fb)

            last_err = None
            for m in models_to_try:
                try:
                    if (time.time() - start_time) >= run_timeout:
                        stop_reason = "timeout"
                        break
                    call_kwargs: Dict[str, Any] = {
                        "model": m,
                        "messages": messages,
                        "tools": schemas,
                        "tool_choice": "auto",
                        "temperature": self.temperature,
                    }
                    if self.llm_client is None:
                        call_kwargs["timeout"] = max(1.0, run_timeout - (time.time() - start_time))
                    with trace_span(
                        "model",
                        f"model.groq.{m}",
                        {"model": m, "phase": "reason", "iteration": iteration},
                    ) as model_span:
                        response = client.chat.completions.create(**call_kwargs)
                        if model_span is not None and hasattr(response, "usage") and response.usage:
                            model_span.set_attribute("tokens", response.usage.total_tokens)
                    active_model = m
                    break
                except Exception as call_err:
                    last_err = call_err
                    err_lower = str(call_err).lower()
                    if any(
                        tok in err_lower
                        for tok in (
                            "429",
                            "rate_limit",
                            "tool_use_failed",
                            "tool call validation failed",
                            "failed_generation",
                            "model_not_found",
                            "does not exist",
                            "decommissioned",
                        )
                    ):
                        print(f"  [Groq Fallback Warning] Model {m} failed ({type(call_err).__name__}), trying fallback...", flush=True)
                        continue
                    raise call_err

            if stop_reason == "timeout":
                break

            if response is None:
                err_lower = str(last_err).lower() if last_err else ""
                is_tool_err = any(
                    tok in err_lower
                    for tok in ("tool_use_failed", "tool call validation failed", "failed_generation")
                )
                if not is_tool_err and last_err:
                    # Only raise non-tool fatal errors if we also cannot recover below
                    print(f"  [Groq Recovery Warning] All tool-calling models failed: {last_err}", flush=True)

                # Graceful recovery without tools: ground via search_policies only if indexed PDFs exist
                if pdfs_available and not any(t.get("tool") == "search_policies" for t in tool_trace):
                    try:
                        pol_res = registry.execute("search_policies", {"query": question})
                        tool_trace.append({
                            "step": iteration,
                            "tool": "search_policies",
                            "arguments": {"query": question},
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

                for m in models_to_try:
                    try:
                        rec_resp = client.chat.completions.create(
                            model=m,
                            messages=recovery_messages,
                            temperature=0.1,
                        )
                        if hasattr(rec_resp, "usage") and rec_resp.usage:
                            total_tokens += rec_resp.usage.total_tokens
                        raw_rec = (rec_resp.choices[0].message.content or "").strip()
                        raw_rec = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw_rec).strip()
                        raw_rec = re.sub(r'<function=[\s\S]*?</function>', '', raw_rec).strip()
                        if raw_rec:
                            final_answer = raw_rec
                            break
                    except Exception:
                        continue

                if final_answer:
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
                    break
                if last_err:
                    raise last_err
                raise RuntimeError("All Groq models unavailable.")

            choice = response.choices[0]
            msg = choice.message
            if hasattr(response, "usage") and response.usage:
                total_tokens += response.usage.total_tokens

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
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.function.name,
                                "arguments": c.function.arguments,
                            },
                        }
                        for c in valid_calls
                    ],
                })

                for call in valid_calls:
                    if (time.time() - start_time) >= run_timeout:
                        stop_reason = "timeout"
                        break
                    if _current_cost() >= run_max_cost:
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
                    safe_exec_result = (
                        _sanitize_nested_strings(exec_result)
                        if fn_name in ("search_policies", "review_extractions", "analyse_media")
                        else exec_result
                    )
                    output_str = json.dumps(safe_exec_result, default=str)
                    tool_status = "success" if exec_result.get("success", True) else "error"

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
        run_id = (
            log_agent_run_to_neon(
                user_id=user_id,
                question=question,
                route=route,
                tools_called=tool_trace,
                tokens=total_tokens,
                cost=cost,
                latency=elapsed,
                session_id=session_id,
                output=final_answer,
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
            "tokens": total_tokens,
            "cost": cost,
            "max_cost_usd": run_max_cost,
            "timeout_seconds": run_timeout,
            "latency": round(elapsed, 3),
            "audit_run_id": run_id,
            "memory_used": memory_used,
        }

        # Cache result in GenAI Semantic Cache (avoid caching contextual follow-ups, empty-KB, unscoped, or visual-attachment turns)
        if (
            effective_use_cache
            and cache_manager
            and cache_scope
            and final_answer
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
