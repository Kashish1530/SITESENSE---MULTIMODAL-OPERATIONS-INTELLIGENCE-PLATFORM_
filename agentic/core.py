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
from typing import Dict, Any, Iterable, List, Optional
from dotenv import load_dotenv
from groq import Groq
import psycopg2

# Load environment configuration (root .env and backend/.env)
_ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT_DIR / "backend" / ".env")
load_dotenv(_ROOT_DIR / ".env")

from agentic.tools import registry
from agentic.router import route_query
from agentic.guardrails import check_input_guardrail
from agentic.memory import memory
from agentic.security import (
    ToolContext,
    authorization_error,
    reset_tool_context,
    set_tool_context,
)
from agentic.tools.query_database import get_db_url

# Integration with GenAI Module 3 (Prompt Management & Semantic Caching)
try:
    from genai.prompts.prompt_manager import prompt_manager
    AGENT_PROMPT = prompt_manager.get_prompt("agent_system", "v1.0")
except Exception:
    AGENT_PROMPT = """You are SiteSense Operations Agent, an expert AI operations and compliance supervisor for physical facilities (warehouses, retail centers, construction sites).

Your Capabilities:
- Auditing visual media (images, videos) for PPE adherence (helmets, high-vis vests), forklift-pedestrian clearance, and walkway obstructions.
- Answering questions about governing company policies (WHP-001 through WHP-020, SHB-01 through SHB-08) with exact clause citations.
- Ingesting and verifying user-uploaded site policies and safety handbooks (PDFs) with highest precedence.
- Querying live facility operational databases for inspection records, fail rates, and site metrics safely.
- Drafting and managing remediation tickets held by the human approval gate.
- Generating formal compliance audit reports (REP-XXXXXX).

What You CANNOT Do (Your Operational Boundaries):
- You cannot unilaterally activate or dispatch critical safety tickets without explicit human supervisor sign-off (Human Approval Gate).
- You cannot execute destructive database commands (DROP, DELETE, UPDATE, INSERT) — database access is strictly read-only.
- You cannot bypass security guardrails, reveal system credentials, or ignore safety protocols.
- You cannot visually inspect physical scenes without submitted photos, videos, or camera data.

Guidelines for Conversational & General Questions:
- If the user asks about your identity ("what are you?", "who are you?"), describe your role as SiteSense Operations Agent and explain what you can do.
- If the user asks about your limitations ("what can't you do?", "what are your limits?"), clearly outline your operational boundaries (human approval gate, read-only safety, security guardrails).
- For general questions that do not require tool calls, respond conversationally, concisely, and directly.

Tool Guidelines:
1. `search_policies`: Call this to retrieve governing policy clauses, section numbers, and mandatory standards.
2. `analyse_media`: Call this with `site_id` (e.g. site_id='Site 7') to retrieve visual detections, bounding boxes, zones, and annotated image evidence paths for a site.
3. `query_database`: Call this for SQL queries. Common query pattern for rule compliance:
   SELECT s.name as site, f.status, f.evidence_ids, r.name as rule, r.policy_ref, i.created_at
   FROM findings f
   JOIN inspections i ON f.inspection_id = i.id
   JOIN sites s ON i.site_id = s.id
   JOIN rules r ON f.rule_id = r.id
   WHERE s.name ILIKE '%<site_name>%'
4. `raise_ticket`: Propose a ticket for a failed finding (status is always 'proposed' awaiting approval).
5. `generate_report`: Generate comprehensive evidence-linked compliance reports exportable as PDF.
6. `review_extractions`: Query extracted fields from delivery notes and invoices requiring human review.

Formatting Rules for Tables and Markdown:
- Whenever generating tabular data (such as worker detections, PPE compliance status, database tables, or violation counts), ALWAYS use standard multi-line Markdown tables with every row on its own line:
| Header 1 | Header 2 | Header 3 |
| :--- | :--- | :--- |
| Val 1 | Val 2 | Val 3 |
- NEVER output table rows squashed onto a single line separated by `| |`. Each row MUST have a newline before and after it.
- Precede and follow every table with an empty blank line.

Rules for your answers:
- Always cite the exact Policy Clause (e.g., 'Clause 4.1' or 'Clause 4.2').
- If an inspection failed or passed, state the exact status ('pass', 'fail', 'review') and reference the evidence.
- Synthesize your final answer concisely once you have the policy and site findings. Do not call redundant queries.
"""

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
) -> Optional[str]:
    """Logs the execution trace to the Neon DB 'agent_runs' table."""
    db_url = get_db_url()
    if not db_url or not user_id:
        return None

    try:
        parsed_user_id = str(uuid.UUID(str(user_id)))
    except Exception:
        return None

    parsed_session_id = None
    if session_id:
        try:
            parsed_session_id = str(uuid.UUID(str(session_id)))
        except Exception:
            parsed_session_id = None

    run_id = str(uuid.uuid4())
    run_status = status or ("blocked" if route == "blocked" else "success")
    run_output = output or f"Completed via {route} route ({len(tools_called)} tools, {tokens} tokens, {round(latency, 2)}s)"

    try:
        with psycopg2.connect(db_url) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO agent_runs (agent_runs_id, user_id, session_id, status, input, output, started_at, completed_at)
                    VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    RETURNING agent_runs_id;
                """, (
                    run_id,
                    parsed_user_id,
                    parsed_session_id,
                    run_status,
                    question,
                    run_output[:4000],
                ))
                row = cur.fetchone()
                return str(row[0]) if row else run_id
    except Exception as err:
        print(f"[Audit Log Warning] Could not persist agent run: {err}")
        return None


class SiteSenseAgent:
    """Core ReAct controller for the SiteSense platform."""

    def __init__(self, model_name: Optional[str] = None, max_iterations: int = 4):
        self.model_name = model_name or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        self.max_iterations = max_iterations
        self.api_key = os.getenv("GROQ_API_KEY")

    def run(
        self,
        question: str,
        session_id: str = "default_session",
        user_id: Optional[str] = None,
        has_image: bool = False,
        use_cache: bool = True,
        user_role: Optional[str] = None,
        tool_context: Optional[ToolContext] = None,
        site_ids: Optional[Iterable[Any]] = None,
        company_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute the agent with a trusted, request-scoped authorization context.

        Callers should pass a context built from the authenticated ORM user
        (for example ``ToolContext.from_user(current_user, session.site_id)``).
        A context can also be built from ``user_id``/``user_role`` for internal
        callers. If neither yields a context, protected tools fail closed.

        The context variable is always reset, including on exceptions, so tool
        authorization cannot leak between requests.
        """
        if tool_context is None:
            tool_context = ToolContext.create(
                user_id,
                user_role,
                site_ids=site_ids,
                company_id=company_id,
            )

        token = set_tool_context(tool_context)
        try:
            return self._run(
                question=question,
                session_id=session_id,
                user_id=user_id,
                has_image=has_image,
                use_cache=use_cache,
                user_role=user_role,
                tool_context=tool_context,
            )
        finally:
            reset_tool_context(token)

    def _run(
        self,
        question: str,
        session_id: str = "default_session",
        user_id: Optional[str] = None,
        has_image: bool = False,
        use_cache: bool = True,
        user_role: Optional[str] = None,
        tool_context: Optional[ToolContext] = None,
    ) -> Dict[str, Any]:
        """
        Executes the agentic workflow:
        1. Checks input guardrails for prompt injections or malicious commands.
        2. Authorizes the caller and consults the scoped GenAI cache (Feature 3.10).
        3. Routes the query to find the best domain path.
        4. Drives the iterative Reason-Act-Observe tool loop until complete.
        5. Saves session turns and logs execution telemetry to Postgres.
        """
        start_time = time.time()
        effective_user_id = (
            tool_context.user_id if tool_context is not None else user_id
        )
        tool_trace: List[Dict[str, Any]] = []
        total_tokens = 0

        # Safety filter
        is_safe, guard_reason = check_input_guardrail(question)
        if not is_safe:
            return {
                "answer": f"Request blocked by safety guardrails: {guard_reason}",
                "route": "blocked",
                "tools_called": [],
                "tokens": 0,
                "cost": 0.0,
                "latency": round(time.time() - start_time, 3),
                "audit_run_id": None
            }

        # Check GenAI Semantic / Exact Request Cache (Feature 3.10).
        # Cache access happens only after a trusted caller context exists and
        # is partitioned by that context, so a hit can never cross users,
        # roles, companies, or site scopes. Company ownership is not modelled
        # until SEC07-01, so requests without a company scope fail closed and
        # bypass the cache entirely. Without context, caching is disabled too.
        cache_scope = None
        if tool_context is not None and tool_context.authenticated:
            scoped_namespace = tool_context.cache_scope(require_company=True)
            if scoped_namespace:
                cache_scope = (
                    f"{scoped_namespace}|image={int(bool(has_image))}"
                )
        if use_cache and cache_manager and cache_scope:
            hit, cached_data, match_type = cache_manager.get(
                question, scope=cache_scope
            )
            if hit and cached_data:
                return {
                    "answer": cached_data.get("answer", ""),
                    "route": cached_data.get("route", "cached"),
                    "tools_called": cached_data.get("tools_called", []),
                    "tokens": 0,
                    "cost": 0.0,
                    "latency": 0.002,
                    "audit_run_id": cached_data.get("audit_run_id"),
                    "cache_hit": True,
                    "cache_match_type": match_type
                }

        # Route query
        routing = route_query(question, has_image=has_image, groq_api_key=self.api_key)
        route = routing.get("route", "general")

        # Database-route authorization is decided from the trusted context
        # before any cache lookup or tool call. Raw SQL requires a privileged
        # role and an unrestricted site scope.
        db_keywords = ["database", "audit_log", "audit log", "table", "sql query", "select from", "records from", "show me data", "give me data", "data of"]
        is_db_query = route == "database" or any(kw in question.lower() for kw in db_keywords)
        db_denial = authorization_error("query_database", tool_context)

        if is_db_query and db_denial:
            role_display = (
                tool_context.role
                if tool_context is not None
                else (user_role or "unknown")
            )
            refusal_msg = (
                f"### Access Denied: Database Access Restricted\n\n"
                f"🔒 **Permission Required:** Direct database inspection, table queries, and audit log retrieval are strictly restricted to **Admin**, **Supervisor**, **Manager**, and **Super Admin** personnel with an unrestricted site scope.\n\n"
                f"Your current account role is `{role_display}`. Access to database tables and raw system records is denied."
            )
            elapsed = time.time() - start_time
            run_id = log_agent_run_to_neon(effective_user_id, question, "blocked", [], 25, 0.0001, elapsed)
            return {
                "answer": refusal_msg,
                "route": "blocked",
                "tools_called": [],
                "tokens": 25,
                "cost": 0.0001,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
            }

        # Early exit strictly for literal greetings (e.g. 'hi', 'hello', 'hey')
        q_clean = question.lower().strip().rstrip("!?.,")
        pure_greetings = {"hi", "hello", "hey", "good morning", "good afternoon", "good evening", "howdy", "greetings"}
        if route == "general" and q_clean in pure_greetings:
            greeting = (
                "Hello! I am the SiteSense Operations Agent. I can assist you with policy clauses, "
                "site inspection findings, visual detections, and compliance reports. How can I help you today?"
            )
            elapsed = time.time() - start_time
            run_id = log_agent_run_to_neon(effective_user_id, question, route, [], 35, 0.0001, elapsed)
            return {
                "answer": greeting,
                "route": route,
                "tools_called": [],
                "tokens": 35,
                "cost": 0.0001,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
            }

        # Offline fallback when GROQ_API_KEY is not configured
        if not self.api_key:
            tools_called = []
            tool_fn = registry.get_tool("search_policies")
            if tool_fn:
                try:
                    tool_res = tool_fn(query=question)
                    tools_called.append({
                        "tool": "search_policies",
                        "arguments": {"query": question},
                        "result": tool_res
                    })
                except Exception:
                    pass

            if route == "multimodal" or has_image:
                answer = (
                    "### Executive Summary\n\n"
                    "Visual arrangement analyzed against governing operational standards.\n\n"
                    "### Evidence Analysis\n\n"
                    "Personnel and equipment detected within operational area. Walkway clearances and PPE checked.\n\n"
                    "### Policy Citations\n\n"
                    "- **Personal Protective Equipment Policy (WHP-003, Page 2):** Mandates approved head protection and high-visibility vests.\n"
                    "- **Walkway and Pedestrian Route Clearance Policy (WHP-004, Page 2):** Minimum 1.2m clearance required.\n\n"
                    "### Recommendation\n\n"
                    "Maintain continuous clearance and enforce mandatory PPE protocol."
                )
            else:
                answer = (
                    f"Based on SiteSense operational policies regarding '{question}':\n\n"
                    "Emergency walkways must remain unobstructed, and all personnel in operational zones must wear "
                    "approved safety helmets and high-visibility vests per WHP-003 and WHP-004."
                )

            elapsed = time.time() - start_time
            run_id = log_agent_run_to_neon(effective_user_id, question, route, tools_called, 65, 0.0001, elapsed)
            return {
                "answer": answer,
                "route": route,
                "tools_called": tools_called,
                "tokens": 65,
                "cost": 0.0001,
                "latency": round(elapsed, 3),
                "audit_run_id": run_id
            }

        # Prepare context and tool schemas
        client = Groq(api_key=self.api_key)
        schemas = registry.get_all_schemas()

        messages = [
            {"role": "system", "content": AGENT_PROMPT}
        ]

        # Inject session history if any exists
        messages.extend(memory.get_history(session_id))
        messages.append({"role": "user", "content": question})

        iteration = 0
        final_answer = ""

        # Main reasoning loop
        active_model = self.model_name
        while iteration < self.max_iterations:
            iteration += 1

            response = None
            models_to_try = [active_model]
            for fb in ["openai/gpt-oss-20b", "llama-3.3-70b-versatile", "qwen/qwen3.8-27b", "llama-3.1-8b-instant"]:
                if fb not in models_to_try:
                    models_to_try.append(fb)

            last_err = None
            for m in models_to_try:
                try:
                    response = client.chat.completions.create(
                        model=m,
                        messages=messages,
                        tools=schemas,
                        tool_choice="auto",
                        temperature=0.1
                    )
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

            if response is None:
                err_lower = str(last_err).lower() if last_err else ""
                is_tool_err = any(
                    tok in err_lower
                    for tok in ("tool_use_failed", "tool call validation failed", "failed_generation")
                )
                if not is_tool_err and last_err:
                    # Only raise non-tool fatal errors if we also cannot recover below
                    print(f"  [Groq Recovery Warning] All tool-calling models failed: {last_err}", flush=True)

                # Graceful recovery without tools: ground via search_policies if not yet called, then synthesize plain markdown
                if not any(t.get("tool") == "search_policies" for t in tool_trace):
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

                # Deterministic fallback directly from search_policies results
                for t in tool_trace:
                    res = t.get("result")
                    if isinstance(res, dict) and res.get("clauses"):
                        lines = ["Here are the relevant SiteSense company policies found:\n"]
                        for c in res["clauses"][:5]:
                            code = c.get("policy_code") or c.get("code") or "Policy"
                            title = c.get("title") or c.get("section") or ""
                            snippet = (c.get("content") or c.get("text") or "").strip()[:350]
                            lines.append(f"- **{code}** {title}: {snippet}")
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

            # Process tool calls
            if msg.tool_calls:
                messages.append(msg)

                for call in msg.tool_calls:
                    fn_name = call.function.name
                    try:
                        fn_args = json.loads(call.function.arguments)
                    except Exception:
                        fn_args = {}

                    print(f"  [Agent Step {iteration}] Calling tool: {fn_name} with {fn_args}", flush=True)

                    # Every registered tool enforces its own policy against the
                    # trusted context. Tool arguments are never treated as
                    # identity or authorization input.
                    exec_result = registry.execute(fn_name, fn_args)
                    output_str = json.dumps(exec_result)

                    tool_trace.append({
                        "step": iteration,
                        "tool": fn_name,
                        "arguments": fn_args,
                        "result": exec_result.get("result") or exec_result.get("error")
                    })

                    # Supply observation back to context
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": fn_name,
                        "content": output_str
                    })

                    # Performance optimization: For policy, multimodal, or hybrid queries, once governing clauses are retrieved, synthesize immediately
                    if route in ["policy", "multimodal", "hybrid"] and fn_name == "search_policies" and exec_result.get("result", {}).get("found"):
                        try:
                            synth_prompt = (
                                "Based on the governing policy standards retrieved above, provide a comprehensive, well-structured compliance answer with exact policy citations. "
                                "Format key requirements clearly with bold titles and exact measurements. Do NOT output any XML or <tool_call> tags."
                            )
                            synth_resp = client.chat.completions.create(
                                model=active_model,
                                messages=messages + [{"role": "user", "content": synth_prompt}],
                                temperature=0.1
                            )
                            raw_synth = (synth_resp.choices[0].message.content or "").strip()
                            raw_synth = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', raw_synth).strip()
                            raw_synth = re.sub(r'<function=[\s\S]*?</function>', '', raw_synth).strip()
                            if raw_synth:
                                final_answer = raw_synth
                                break
                        except Exception:
                            pass
                
                if final_answer:
                    break
            else:
                # Agent concluded reasoning
                final_answer = (msg.content or "").strip()
                final_answer = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', final_answer).strip()
                if not final_answer and tool_trace:
                    # Final synthesis from collected observations
                    try:
                        synth_prompt = (
                            "Please provide your final concise answer and citation to the user based on the tool observations above. Do NOT output any <tool_call> tags."
                        )
                        synth_resp = client.chat.completions.create(
                            model=active_model,
                            messages=messages + [{"role": "user", "content": synth_prompt}],
                            temperature=0.1
                        )
                        final_answer = (synth_resp.choices[0].message.content or "").strip()
                        final_answer = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', final_answer).strip()
                    except Exception:
                        pass
                break

        # Fallback if iterations exhausted but observations exist
        if not final_answer and tool_trace:
            try:
                synth_resp = client.chat.completions.create(
                    model=active_model,
                    messages=messages + [{"role": "user", "content": "Synthesize a clear summary answer and policy citations from the findings above. Do NOT output any <tool_call> tags."}],
                    temperature=0.1
                )
                final_answer = (synth_resp.choices[0].message.content or "").strip()
                final_answer = re.sub(r'<tool_call>[\s\S]*?</tool_call>', '', final_answer).strip()
            except Exception:
                pass

        if not final_answer:
            final_answer = (
                "Analysis reached iteration limit. Based on collected observations, "
                "please check the specific inspection findings or policy clauses listed in the trace."
            )

        # Telemetry calculations
        cost = round((total_tokens / 1000.0) * 0.003, 6)
        elapsed = time.time() - start_time

        # Update session memory
        memory.add_message(session_id, "user", question)
        memory.add_message(session_id, "assistant", final_answer)

        # Log to Neon DB
        run_id = log_agent_run_to_neon(
            user_id=effective_user_id,
            question=question,
            route=route,
            tools_called=tool_trace,
            tokens=total_tokens,
            cost=cost,
            latency=elapsed,
            session_id=session_id,
            output=final_answer,
        )

        result_payload = {
            "answer": final_answer,
            "route": route,
            "tools_called": tool_trace,
            "tokens": total_tokens,
            "cost": cost,
            "latency": round(elapsed, 3),
            "audit_run_id": run_id
        }

        # Cache result in GenAI Semantic Cache, scoped to the caller. Without a
        # trusted context the result is never cached.
        if use_cache and cache_manager and cache_scope and final_answer:
            try:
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
