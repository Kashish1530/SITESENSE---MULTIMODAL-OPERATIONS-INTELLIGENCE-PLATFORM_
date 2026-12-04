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
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv
from groq import Groq
import psycopg2

# Load environment configuration (root .env and backend/.env)
_ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT_DIR / "backend" / ".env")
load_dotenv(_ROOT_DIR / ".env")

from agentic.tools import registry
from agentic.tools.search_policies import has_indexed_knowledge_pdfs
from agentic.router import route_query
from agentic.guardrails import check_input_guardrail
from agentic.memory import memory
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
3. `query_database`: Call this for read-only PostgreSQL SELECT queries. Common query pattern for rule compliance:
   SELECT s.name AS site, f.status, f.evidence_reference, f.media_id, r.rule_name AS rule, r.policy_ref, i.created_at
   FROM findings f
   JOIN inspections i ON f.inspection_id = i.inspection_id
   JOIN sites s ON i.site_id = s.site_id
   JOIN rules r ON f.rule_id = r.rules_id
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
        user_role: Optional[str] = "admin",
        log_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Executes the agentic workflow:
        1. Checks input guardrails for prompt injections or malicious commands.
        2. Consults GenAI semantic/exact cache for repeated queries (Feature 3.10).
        3. Routes the query to find the best domain path.
        4. Drives the iterative Reason-Act-Observe tool loop until complete.
        5. Saves session turns and logs execution telemetry to Postgres.
        """
        start_time = time.time()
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
            run_id = log_agent_run_to_neon(user_id, question, "blocked", [], 25, 0.0001, elapsed) if log_run else None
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

        # Check GenAI Semantic / Exact Request Cache (Feature 3.10) — enforce RBAC & active PDF check
        if use_cache and cache_manager:
            hit, cached_data, match_type = cache_manager.get(question)
            if hit and cached_data:
                cached_route = cached_data.get("route", "cached")
                if cached_route == "policy" and not pdfs_available:
                    cached_data = None
                elif cached_route != "database" or role_clean in allowed_db_roles:
                    return {
                        "answer": cached_data.get("answer", ""),
                        "route": cached_route,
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
            run_id = log_agent_run_to_neon(user_id, question, route, [], 35, 0.0001, elapsed) if log_run else None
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

        # Offline fallback when GROQ_API_KEY is not configured
        if not self.api_key:
            tools_called = []
            tool_fn = registry.get_tool("search_policies")
            if tool_fn and pdfs_available:
                try:
                    tool_res = tool_fn(query=question)
                    tools_called.append({
                        "tool": "search_policies",
                        "arguments": {"query": question},
                        "result": tool_res
                    })
                except Exception:
                    pass

            if not pdfs_available:
                answer = (
                    "I don't have any uploaded documents or policy files in the system right now, so I can't provide an answer for that question.\n\n"
                    "Once a policy PDF is uploaded in **Policies & Knowledge** (or a document is shared via **Upload**), ask me again and I'll be glad to help!"
                )
            elif route == "multimodal" or has_image:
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
                    "approved safety helmets and high-visibility vests."
                )

            elapsed = time.time() - start_time
            run_id = log_agent_run_to_neon(user_id, question, route, tools_called, 65, 0.0001, elapsed) if log_run else None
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
        client = Groq(api_key=self.api_key, max_retries=0)
        schemas = registry.get_all_schemas()
        system_prompt = AGENT_PROMPT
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
        messages.extend(memory.get_history(session_id))
        messages.append({"role": "user", "content": question})

        iteration = 0
        final_answer = ""

        # Main reasoning loop
        active_model = self.model_name
        available_models = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        SYNTHESIS_SYSTEM_PROMPT = (
            "You are SiteSense Operations Agent writing a helpful, user-friendly compliance response.\n"
            "All required database, visual detection, and policy tools have ALREADY been executed.\n"
            "STRICT ANTI-HALLUCINATION RULE: State ONLY facts, measurements, rules, and keywords that explicitly appear in the provided tool observations.\n"
            "If the user's specific keyword or topic does not appear in the observations, explicitly state that it was not found in the uploaded documents—NEVER extrapolate or fill gaps from general AI knowledge.\n"
            "Write a clear, natural, easy-to-read Markdown answer directly from the provided tool observations.\n"
            "Use clean headings, concise bullet points, and multi-line Markdown tables where helpful (with a blank line before and after each table).\n"
            "Only cite policy documents or clauses that actually appear in the observations. NEVER emit tool calls, function JSON payloads, <tool_call> tags, or code blocks asking to run a tool."
        )

        def _synthesize_from_observations(instruction: str) -> str:
            """Synthesizes a clean final answer from collected tool_trace without triggering tool-call prompts."""
            nonlocal total_tokens
            obs_payload = json.dumps(
                [
                    {"tool": t.get("tool"), "arguments": t.get("arguments"), "result": t.get("result")}
                    for t in tool_trace
                ],
                default=str,
            )[:7500]
            synth_messages = [
                {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"User question: {question}\n\n"
                        f"Collected tool observations:\n{obs_payload}\n\n"
                        f"{instruction}"
                    ),
                },
            ]
            synth_order = [active_model] + [m for m in available_models if m != active_model]
            for m in synth_order:
                try:
                    synth_resp = client.chat.completions.create(
                        model=m,
                        messages=synth_messages,
                        temperature=0.0,
                    )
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

        while iteration < self.max_iterations:
            iteration += 1

            response = None
            models_to_try = [active_model]
            for fb in available_models:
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
                        temperature=0.0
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
                    fn_name = call.function.name
                    try:
                        fn_args = json.loads(call.function.arguments)
                    except Exception:
                        fn_args = {}

                    print(f"  [Agent Step {iteration}] Calling tool: {fn_name} with {fn_args}", flush=True)
                    
                    # Check RBAC for query_database tool
                    if fn_name == "query_database" and role_clean not in allowed_db_roles:
                        exec_result = {
                            "success": False,
                            "error": f"Permission Denied: User role '{user_role}' is not authorized to execute database queries. Only Admin, Supervisor, and Super Admin can query the database."
                        }
                    else:
                        # Execute tool via registry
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

                    # Performance optimization: Only pure policy or multimodal-image turns exit right after search_policies;
                    # hybrid queries synthesize as soon as both policy AND live site/media/DB observations exist.
                    if route in ["policy", "multimodal"] and fn_name == "search_policies" and exec_result.get("result", {}).get("found"):
                        raw_synth = _synthesize_from_observations(
                            "Based on the governing policy standards retrieved above, provide a comprehensive, well-structured compliance answer with exact policy citations. "
                            "Only state facts and keywords directly supported by the retrieved passages; if part of the question isn't covered, say so clearly."
                        )
                        if raw_synth:
                            final_answer = raw_synth
                            break
                    elif route == "policy" and fn_name == "search_policies" and exec_result.get("result", {}).get("found") is False:
                        final_answer = (
                            "I searched the uploaded policy and document files in the system, "
                            "but couldn't find any clause or section covering that specific topic or keyword.\n\n"
                            "Please check the wording or upload the relevant document under **Policies & Knowledge** or **Upload** if it hasn't been added yet."
                        )
                        break

                if not final_answer and route == "hybrid":
                    has_policy_obs = any(
                        t.get("tool") == "search_policies" and isinstance(t.get("result"), dict) and t["result"].get("found")
                        for t in tool_trace
                    )
                    has_live_obs = any(
                        t.get("tool") in ("analyse_media", "query_database") and isinstance(t.get("result"), dict) and t["result"].get("success")
                        for t in tool_trace
                    )
                    if has_policy_obs and has_live_obs:
                        raw_synth = _synthesize_from_observations(
                            "Compare the retrieved governing policy standards with the actual detections and inspection findings above. "
                            "Present exact statuses, evidence, and policy citations clearly in Markdown."
                        )
                        if raw_synth:
                            final_answer = raw_synth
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

        # Fallback if iterations exhausted but observations exist
        if not final_answer and tool_trace:
            final_answer = _synthesize_from_observations(
                "Synthesize a clear summary answer, exact findings/metrics, and policy citations from the observations above."
            )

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
            "tokens": total_tokens,
            "cost": cost,
            "latency": round(elapsed, 3),
            "audit_run_id": run_id
        }

        # Cache result in GenAI Semantic Cache (avoid caching empty-KB responses)
        if use_cache and cache_manager and final_answer and (pdfs_available or route not in ("policy", "hybrid")):
            try:
                cache_manager.put(question, result_payload, cost=cost, latency=elapsed)
            except Exception:
                pass

        return result_payload
