"""Tests for Feature 3.10: Exact, Semantic, and Identical-Document Caching with Cost/Latency Metrics."""

import json
from pathlib import Path
import sys
import types
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.users_sites import User
from genai.caching.cache_manager import SemanticCacheManager, cache_manager
from genai.extraction.document_extractor import DocumentExtractor


def test_agent_caches_exact_and_semantically_similar_policy_questions(monkeypatch):
    """3.10: Identical and semantically similar policy queries hit cache with zero LLM calls."""
    import agentic.core as agent_core

    call_counter = {"count": 0}

    def _fake_create(**_kwargs):
        call_counter["count"] += 1
        msg = types.SimpleNamespace(
            content="Hard hats and high-visibility vests are required in warehouse zones [PPE_Policy.pdf, Page 2].",
            tool_calls=None,
        )
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=msg)],
            usage=types.SimpleNamespace(total_tokens=1000),
        )

    fake_groq = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=_fake_create)))
    monkeypatch.setattr(agent_core, "has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(agent_core, "route_query", lambda *_a, **_kw: {"route": "policy", "confidence": 0.99})

    # Isolated cache manager with deterministic semantic vectors
    def _test_embed(text: str):
        low = text.lower()
        if "helmet" in low or "hard hat" in low or "head protection" in low:
            return [1.0, 0.0, 0.0]
        if "forklift" in low:
            return [0.0, 1.0, 0.0]
        return [0.0, 0.0, 1.0]

    local_cache = SemanticCacheManager(semantic_threshold=0.95, embed_fn=_test_embed)
    monkeypatch.setattr(agent_core, "cache_manager", local_cache)

    # Cost telemetry intentionally has no baked-in provider price. Supply a
    # known rate for this measurement so the test verifies real accounting.
    agent = agent_core.SiteSenseAgent(llm_client=fake_groq, cost_per_1k_tokens=0.05)
    agent.api_key = "test-key"

    # 1. Cold miss -> calls LLM once
    r1 = agent.run(
        "Is a hard hat mandatory in the warehouse?",
        user_id="cache-test-user",
        company_id="cache-test-company",
        use_cache=True,
        log_run=False,
    )
    assert call_counter["count"] == 1
    assert r1.get("cache_hit") is None
    assert r1["cost"] > 0

    # 2. Exact repeat -> 0 LLM calls, $0 cost
    r2 = agent.run(
        "  is a hard hat mandatory in the warehouse? ",
        user_id="cache-test-user",
        company_id="cache-test-company",
        use_cache=True,
        log_run=False,
    )
    assert call_counter["count"] == 1
    assert r2["cache_hit"] is True
    assert r2["cache_match_type"] == "exact_match"
    assert r2["cost"] == 0.0

    # 3. Semantically similar paraphrase -> semantic_match, 0 LLM calls + streams tokens
    streamed = []
    r3 = agent.run(
        "Are workers required to wear helmet head protection inside warehouse zones?",
        user_id="cache-test-user",
        company_id="cache-test-company",
        use_cache=True,
        log_run=False,
        event_callback=streamed.append,
    )
    assert call_counter["count"] == 1
    assert r3["cache_hit"] is True
    assert r3["cache_match_type"].startswith("semantic_match")
    assert r3["cost"] == 0.0
    assert any(evt.get("type") == "token" for evt in streamed)

    # 4. Different topic misses -> calls LLM again
    r4 = agent.run("What is the forklift speed limit?", use_cache=True, log_run=False)
    assert call_counter["count"] == 2
    assert r4.get("cache_hit") is None

    metrics = local_cache.get_metrics_report()
    assert metrics["exact_hits"] == 1
    assert metrics["semantic_hits"] == 1
    assert metrics["cost_without_cache_usd"] > metrics["cost_with_cache_usd"]
    assert metrics["measured_cost_reduction_percentage"] > 0.0


def test_reprocessed_identical_document_extraction_uses_cache(monkeypatch):
    """3.10: Re-processing identical documents reuses cached extraction with zero LLM calls."""
    import genai.caching.cache_manager as cm_mod

    local_cache = SemanticCacheManager(semantic_threshold=0.95)
    monkeypatch.setattr(cm_mod, "cache_manager", local_cache)
    import genai.extraction.document_extractor as extractor_mod

    from types import SimpleNamespace

    monkeypatch.setattr(
        extractor_mod,
        "_get_settings",
        lambda: SimpleNamespace(
            AGENT_COST_PER_1K_TOKENS=0.05,
            EXTRACTION_REVIEW_THRESHOLD=0.85,
            GROQ_MODEL="test-model",
            GROQ_API_KEY=None,
            QA_TEMPERATURE=0.0,
        ),
    )

    llm_calls = {"count": 0}
    valid_payload = json.dumps({
        "fields": {
            "document_type": "delivery_note",
            "document_number": "DN-310-A",
            "date": "2026-12-07",
            "vendor_or_issuer": "Apex Logistics",
            "site_id_or_name": "North Hub",
            "total_amount": 420.50,
            "currency": "USD",
            "status": "approved",
            "authorized_by": "Supervisor",
            "items_count": 6,
            "hazard_classification": "flammable",
            "safety_signoff": True,
        },
        "confidences": {"document_number": 0.96, "status": 0.95},
    })

    def _fake_llm(_msgs, _model):
        llm_calls["count"] += 1
        return valid_payload

    extractor = DocumentExtractor()
    doc_text = "DELIVERY NOTE DN-310-A\nVendor: Apex Logistics\nItems: 6\nSafety Signoff: YES"

    first = extractor.extract_from_text(doc_text, completion_fn=_fake_llm, use_cache=True)
    second = extractor.extract_from_text(f"  {doc_text}  ", completion_fn=_fake_llm, use_cache=True)

    assert first["success"] is True
    assert first.get("cache_hit") is None
    assert second["success"] is True
    assert second["cache_hit"] is True
    assert second["fields"]["document_number"] == "DN-310-A"
    assert llm_calls["count"] == 1

    report = local_cache.get_metrics_report()
    assert report["document_hits"] == 1
    assert report["measured_cost_reduction_percentage"] == 50.0


def test_unknown_cost_is_reported_as_unavailable_not_zero_savings():
    cache = SemanticCacheManager(semantic_threshold=0.95)
    cache.put("unpriced request", {"answer": "ok"}, cost=None, latency=1.0)
    hit, _, _ = cache.get("unpriced request")
    assert hit is True

    report = cache.get_metrics_report()
    assert report["cost_measurement_available"] is False
    assert report["cost_without_cache_usd"] is None
    assert report["cost_with_cache_usd"] is None
    assert report["measured_cost_reduction_percentage"] is None


def test_measured_cost_reduction_20_repeated_questions_and_admin_endpoint(client, monkeypatch):
    """3.10 AC: Measured cost reduction percentage with before/after figures & API telemetry."""
    fresh_cache = SemanticCacheManager(semantic_threshold=0.95)
    fresh_cache.put("What PPE is required?", {"answer": "Hard hat and vest."}, cost=0.04, latency=2.0)
    for _ in range(19):
        hit, _, _ = fresh_cache.get("What PPE is required?")
        assert hit is True

    rep = fresh_cache.get_metrics_report()
    assert rep["cost_without_cache_usd"] == 0.80
    assert rep["cost_with_cache_usd"] == 0.04
    assert rep["measured_cost_reduction_percentage"] == 95.0
    assert rep["latency_without_cache_sec"] > rep["latency_with_cache_sec"]
    assert rep["measured_latency_reduction_percentage"] > 94.0

    # Verify /api/v1/admin/cache-metrics endpoint & RBAC
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    try:
        mgr = User(
            email=f"mgr_cache_{suffix}@sitesense.io",
            full_name="Cache Manager",
            role="manager",
            password_hash=hash_password("MgrPass@2026"),
        )
        fld = User(
            email=f"fld_cache_{suffix}@sitesense.io",
            full_name="Cache Field",
            role="field",
            password_hash=hash_password("FldPass@2026"),
        )
        db.add_all([mgr, fld])
        db.commit()
        mgr_hdrs = {"Authorization": f"Bearer {create_access_token(str(mgr.id), mgr.email, 'manager')}"}
        fld_hdrs = {"Authorization": f"Bearer {create_access_token(str(fld.id), fld.email, 'field')}"}
    finally:
        db.close()

    import genai.caching.cache_manager as cm_mod

    monkeypatch.setattr(cm_mod, "cache_manager", fresh_cache)
    assert client.get("/api/v1/admin/cache-metrics", headers=fld_hdrs).status_code == 403
    res = client.get("/api/v1/admin/cache-metrics", headers=mgr_hdrs)
    assert res.status_code == 200
    body = res.json()
    assert body["cost_without_cache_usd"] == 0.80
    assert body["cost_with_cache_usd"] == 0.04
    assert body["measured_cost_reduction_percentage"] == 95.0
