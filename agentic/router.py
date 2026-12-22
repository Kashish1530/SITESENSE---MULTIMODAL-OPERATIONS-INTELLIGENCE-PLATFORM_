"""
Query router for SiteSense.

Classifies incoming questions to pick the best execution pathway:
  - 'vision'     : detections, bounding boxes, cameras, physical site evidence
  - 'policy'     : handbooks, safety rules, compliance clauses, citations
  - 'database'   : SQL counts, aggregations, cross-site stats, history
  - 'multimodal' : user attached an inspection photo
  - 'hybrid'     : requires checking policy rules against actual site observations
  - 'general'    : standard conversational greetings / pleasantries
"""

import os
import sys
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from groq import Groq

# Load environment configuration & centralized Settings
_ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT_DIR / ".env")
_BACKEND_DIR = str(_ROOT_DIR / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
from app.config.settings import get_settings as _get_settings
from agentic.tracing_bridge import log_flow_step, trace_span
from genai.llm_client import build_llm_targets, call_chat_completion
from genai.prompts.prompt_manager import prompt_manager

ROUTER_PROMPT = prompt_manager.get_prompt("query_router")


def route_query(
    question: str,
    has_image: bool = False,
    groq_api_key: Optional[str] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Determines query route and confidence score.
    Uses fast-path heuristics for images and greetings, conversation-history context
    for follow-ups, and calls Groq for semantic classification when ambiguous.
    """
    import re
    q = (question or "").lower().strip()
    prior_user_text = " ".join(
        str(m.get("content") or "")
        for m in (history or [])[-4:]
        if isinstance(m, dict) and m.get("role") == "user"
    ).lower().strip()

    # If an image was attached by user or query asks about image, immediately route to multimodal
    if has_image or any(w in q for w in ["in this image", "in this photo", "in this picture", "attached image", "attached media", "visual inspection"]):
        return {
            "route": "multimodal",
            "confidence": 0.99,
            "reasoning": "Query references attached image/media; requires multimodal visual analysis."
        }

    # Fast-path keyword heuristics: resolves in <0.1ms without calling Groq API
    policy_keywords = [
        "policy", "policies", "handbook", "clearance", "standard", "standards",
        "regulation", "permitted", "clause", "mandatory", "ppe", "helmet", "helmets",
        "vest", "walkway clearance", "rule says", "warehouse policy", "safety rule",
        "safety rules", "allowed to", "requirements", "sop", "uploaded document",
        "uploaded documents", "uploaded file", "uploaded files", "policy document", "policy documents"
    ]
    site_evidence_keywords = [
        "detected", "detections", "camera", "cameras", "inspections", "inspection",
        "findings", "finding", "actual", "evidence", "compare", "yesterday", "today",
        "this week", "last week", "passed", "failed", "bounding box", "bounding boxes",
        "violation", "violations", "remediation", "ticket", "skyline", "apex central",
        "distribution center", "north hub"
    ]
    db_keywords = ["how many", "count", "average", "total sites", "list all", "ranking", "most often", "frequency"]

    has_site_num = bool(re.search(r"\bsite\s+\d+\b", q))
    has_policy = any(w in q for w in policy_keywords)
    has_site = has_site_num or any(w in q for w in site_evidence_keywords)
    has_db_entity_list = bool(
        re.search(
            r"\b(list|show|get|who\s+are)\s+(all\s+|of\s+|the\s+|my\s+)?(users?|employees?|staff|members?|sites?|companies|inspections?|tickets?|audits?)\b",
            q,
        )
    )
    has_db = has_db_entity_list or any(w in q for w in db_keywords)
    has_ticket_action = any(w in q for w in ["remediation ticket", "raise a ticket", "raise ticket", "create a ticket", "create ticket", "create a remediation ticket"])
    has_report_action = any(
        w in q
        for w in [
            "generate report",
            "generate a report",
            "generate an inspection report",
            "generate compliance report",
            "generate a compliance report",
            "generate period report",
            "produce a report",
            "produce report",
            "create report",
            "create a report",
            "compliance report",
            "inspection report",
            "monthly report",
            "weekly report",
            "daily report",
            "report for ",
            "report of ",
            "cross-site summary",
            "cross site summary",
        ]
    )

    # Short greeting / pleasantry shortcut - saves an LLM roundtrip
    greetings = ["hi", "hello", "hey", "good morning", "good afternoon", "good evening", "thanks", "thank you"]
    if any(q.startswith(g) for g in greetings) and len(q.split()) <= 6 and not (has_policy or has_site or has_db or has_ticket_action or has_report_action):
        return {
            "route": "general",
            "confidence": 0.98,
            "reasoning": "Standard conversational greeting or pleasantry."
        }

    if has_report_action:
        return {"route": "hybrid", "confidence": 0.97, "reasoning": "Fast-path heuristic: inspection/compliance report generation or cross-site summary."}
    if has_ticket_action:
        return {"route": "hybrid", "confidence": 0.96, "reasoning": "Fast-path heuristic: links violation/finding context to remediation ticket creation."}
    if has_policy and (has_site or has_db):
        return {"route": "hybrid", "confidence": 0.95, "reasoning": "Fast-path heuristic: checks policy compliance against site observations or inspection data."}
    if has_policy and not has_site and not has_db:
        return {"route": "policy", "confidence": 0.98, "reasoning": "Fast-path heuristic: pure safety policy/standard question."}
    if has_db and not has_policy:
        return {"route": "database", "confidence": 0.95, "reasoning": "Fast-path heuristic: cross-site statistical query."}
    if has_site and not has_policy and not has_db and any(
        w in q for w in ["detected", "detections", "bounding box", "bounding boxes", "camera", "cameras", "zone "]
    ):
        return {"route": "vision", "confidence": 0.95, "reasoning": "Fast-path heuristic: visual detections or camera evidence query."}

    # Follow-up inheritance: resolve elliptical questions (e.g. "and what about last month?") using session history
    if prior_user_text and not (has_policy or has_site or has_db or has_ticket_action or has_report_action):
        prior_has_policy = any(w in prior_user_text for w in policy_keywords)
        prior_has_site = bool(re.search(r"\bsite\s+\d+\b", prior_user_text)) or any(w in prior_user_text for w in site_evidence_keywords)
        prior_has_db = any(w in prior_user_text for w in db_keywords) or (
            any(w in prior_user_text for w in ["violation", "violations", "finding", "findings", "ticket", "tickets", "inspection", "inspections"])
            and any(t in q for t in ["last month", "this month", "previous month", "prior month", "last week", "quarter", "trend", "compare", "only ", "break down", "breakdown", "earlier"])
        )
        if prior_has_policy and (prior_has_site or prior_has_db):
            return {"route": "hybrid", "confidence": 0.92, "reasoning": "Follow-up inherits hybrid compliance/site context from prior turn."}
        if prior_has_db and not prior_has_policy:
            return {"route": "database", "confidence": 0.91, "reasoning": "Follow-up inherits database/analytics context from prior turn."}
        if prior_has_site:
            return {"route": "vision" if any(w in prior_user_text for w in ["detected", "detections", "camera", "bounding box", "zone "]) else "hybrid", "confidence": 0.90, "reasoning": "Follow-up inherits site inspection context from prior turn."}
        if prior_has_policy:
            return {"route": "policy", "confidence": 0.91, "reasoning": "Follow-up inherits policy context from prior turn."}

    s = _get_settings()
    api_key = groq_api_key or s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")

    # Model classification for complex/ambiguous queries across Groq -> Gemini -> Ollama
    router_groq_models: List[str] = []
    env_model = s.GROQ_ROUTER_MODEL or os.getenv("GROQ_ROUTER_MODEL")
    if env_model:
        router_groq_models.append(env_model)
    for m in [s.AGENT_MODEL, "openai/gpt-oss-20b", s.GROQ_MODEL]:
        if m and m not in router_groq_models:
            router_groq_models.append(m)

    targets = build_llm_targets(
        groq_api_key=api_key or "",
        groq_models=router_groq_models,
        include_groq=bool(api_key),
        timeout=10.0,
    )
    if not targets:
        if has_policy:
            return {"route": "policy", "confidence": 0.88, "reasoning": "Heuristic match: policy question."}
        if any(w in q for w in ["detected", "detections", "bounding box", "seen", "camera", "photo", "pallet", "box", "spill", "zone", "walkway"]):
            return {"route": "vision", "confidence": 0.85, "reasoning": "Heuristic match: vision detections query."}
        return {"route": "general", "confidence": 0.70, "reasoning": "Default heuristic route."}

    router_input = (
        f"Prior user context: {prior_user_text[:300]}\nCurrent question: {question}"
        if prior_user_text
        else f"User question: {question}"
    )
    try:
        resp, _target = call_chat_completion(
            targets,
            messages=[
                {"role": "system", "content": ROUTER_PROMPT},
                {"role": "user", "content": router_input},
            ],
            temperature=s.QA_TEMPERATURE,
            response_format={"type": "json_object"},
            trace_phase="router",
        )
        raw_content = (resp.choices[0].message.content or "").strip()
        if raw_content.startswith("```"):
            raw_content = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.DOTALL).strip()
        parsed = json.loads(raw_content)
        route_val = str(parsed.get("route", "hybrid")).strip().lower()
        if route_val not in {"vision", "policy", "database", "multimodal", "hybrid", "general"}:
            route_val = "hybrid"
        parsed["route"] = route_val
        log_flow_step(
            "ROUTER",
            "query classified via LLM",
            route=route_val,
            confidence=parsed.get("confidence"),
        )
        return parsed
    except Exception as err:
        log_flow_step(
            "ROUTER",
            "router LLM failed, falling back to hybrid",
            level="warning",
            error=str(err),
        )
        return {
            "route": "hybrid",
            "confidence": 0.75,
            "reasoning": f"Router API fallback due to: {str(err)}"
        }
