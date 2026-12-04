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
import json
from pathlib import Path
from typing import Dict, Any, Optional
from dotenv import load_dotenv
from groq import Groq

# Load environment configuration
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

ROUTER_PROMPT = """You are the query router for the SiteSense facility compliance platform.
Analyze the user's question and categorize it into one of these routes:

1. 'multimodal': An image is attached to the request, asking if what is shown is compliant or acceptable.
2. 'vision': Questions about what was seen, detected, filmed, photographed, or placed at a physical site (e.g. 'what was detected at Site 7?', 'is there a pallet in the walkway?', 'show me the detection photo').
3. 'policy': Questions about company compliance handbook, safety rules, workplace hazards (spills, fire exits, chemicals, PPE standards, clearance thresholds), uploaded documents, or citations (e.g. 'what is the walkway clearance rule?', 'what does Clause 2.1 say?', 'tell me about spill in warehouse').
4. 'database': Quantitative, cross-site, aggregate, or historical data questions (e.g. 'how many sites failed last month?', 'list all inspections for Site 7', 'which rule fails most frequently?').
5. 'hybrid': Questions that combine policy/compliance rules with actual site observations, inspection results, or detections, OR requests to create a remediation ticket or compliance report from site findings (e.g. 'Did Site 7 pass the walkway clearance rule this week, and show me the evidence?', 'Compare PPE requirements with actual detections', 'Create a remediation ticket for the walkway violation').
6. 'general': Simple greetings, conversational pleasantries, identity/capability questions, or queries that need no tools.

Respond ONLY with valid JSON in this exact shape:
{"route": "<one of: vision, policy, database, multimodal, hybrid, general>", "confidence": <float between 0 and 1>, "reasoning": "<brief explanation>"}
"""


def route_query(question: str, has_image: bool = False, groq_api_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Determines query route and confidence score.
    Uses fast-path heuristics for images and greetings, and calls Groq for semantic classification.
    """
    import re
    q = (question or "").lower().strip()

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
    has_db = any(w in q for w in db_keywords)
    has_ticket_action = any(w in q for w in ["remediation ticket", "raise a ticket", "raise ticket", "create a ticket", "create ticket", "create a remediation ticket"])

    # Short greeting / pleasantry shortcut - saves an LLM roundtrip
    greetings = ["hi", "hello", "hey", "good morning", "good afternoon", "good evening", "thanks", "thank you"]
    if any(q.startswith(g) for g in greetings) and len(q.split()) <= 6 and not (has_policy or has_site or has_db or has_ticket_action):
        return {
            "route": "general",
            "confidence": 0.98,
            "reasoning": "Standard conversational greeting or pleasantry."
        }

    if has_ticket_action:
        return {"route": "hybrid", "confidence": 0.96, "reasoning": "Fast-path heuristic: links violation/finding context to remediation ticket creation."}
    if has_policy and (has_site or has_db):
        return {"route": "hybrid", "confidence": 0.95, "reasoning": "Fast-path heuristic: checks policy compliance against site observations or inspection data."}
    if has_policy and not has_site and not has_db:
        return {"route": "policy", "confidence": 0.98, "reasoning": "Fast-path heuristic: pure safety policy/standard question."}
    if has_db and not has_policy:
        return {"route": "database", "confidence": 0.95, "reasoning": "Fast-path heuristic: cross-site statistical query."}

    api_key = groq_api_key or os.getenv("GROQ_API_KEY")
    if not api_key:
        if has_policy:
            return {"route": "policy", "confidence": 0.88, "reasoning": "Heuristic match: policy question."}
        if any(w in q for w in ["detected", "seen", "camera", "photo", "pallet", "box", "spill", "zone", "walkway"]):
            return {"route": "vision", "confidence": 0.85, "reasoning": "Heuristic match: vision detections query."}
        return {"route": "general", "confidence": 0.70, "reasoning": "Default heuristic route."}

    # Model classification for complex/ambiguous queries using fast available Groq models
    router_models = []
    env_model = os.getenv("GROQ_ROUTER_MODEL")
    if env_model:
        router_models.append(env_model)
    for m in ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]:
        if m not in router_models:
            router_models.append(m)

    client = Groq(api_key=api_key, max_retries=0)
    last_err = None
    for model in router_models:
        try:
            resp = client.chat.completions.create(
                messages=[
                    {"role": "system", "content": ROUTER_PROMPT},
                    {"role": "user", "content": f"User question: {question}"}
                ],
                model=model,
                response_format={"type": "json_object"},
                temperature=0.0
            )
            parsed = json.loads(resp.choices[0].message.content)
            route_val = str(parsed.get("route", "hybrid")).strip().lower()
            if route_val not in {"vision", "policy", "database", "multimodal", "hybrid", "general"}:
                route_val = "hybrid"
            parsed["route"] = route_val
            return parsed
        except Exception as err:
            last_err = err
            continue

    return {
        "route": "hybrid",
        "confidence": 0.75,
        "reasoning": f"Router API fallback due to: {str(last_err)}"
    }
