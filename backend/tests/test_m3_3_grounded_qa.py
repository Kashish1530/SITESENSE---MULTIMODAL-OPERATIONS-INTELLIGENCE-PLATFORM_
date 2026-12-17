"""Tests for Feature 3.3: Grounded Q&A with page-level citations and explicit refusal."""

import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from genai.qa.grounded_qa import GroundedPolicyQA, validate_grounded_citations
from genai.qa.prompt_templates import NO_MATCH_REFUSAL_MESSAGE


def test_ollama_client_uses_configured_defaults_and_explicit_overrides(monkeypatch):
    from genai.qa.grounded_qa import OllamaClient

    class _Settings:
        OLLAMA_BASE_URL = "http://ollama.test:11434/"
        OLLAMA_MODEL = "configured-model"
        QA_REQUEST_TIMEOUT = 37

    monkeypatch.setattr("genai.qa.grounded_qa._get_settings", lambda: _Settings())

    default_client = OllamaClient()
    assert default_client.base_url == "http://ollama.test:11434"
    assert default_client.model == "configured-model"
    assert default_client.timeout == 37

    override_client = OllamaClient(
        base_url="http://override.test:11435/",
        model="override-model",
        timeout=12,
    )
    assert override_client.base_url == "http://override.test:11435"
    assert override_client.model == "override-model"
    assert override_client.timeout == 12


def test_validate_grounded_citations_strips_hallucinated_pages_and_links():
    retrieved = [
        {
            "chunk_id": "c1",
            "document_id": "d1",
            "source_file": "Warehouse_Racking_Storage_and_Material_Stacking_Policy.pdf",
            "page_number": 5,
            "section_heading": "4. Aisle width and access clearance",
        }
    ]
    raw_answer = (
        "Maintain required aisle clearance [Warehouse_Racking_Storage_and_Material_Stacking_Policy.pdf, Page 5](policy/fake). "
        "Ignore unauthorized claim [Fake_Handbook.pdf, Page 99]."
    )
    res = validate_grounded_citations(raw_answer, retrieved)
    assert "(policy/fake)" not in res["answer"]
    assert "[Fake_Handbook.pdf, Page 99]" not in res["answer"]
    assert "[Fake_Handbook.pdf, Page 99]" in res["invalid_citations"]
    assert len(res["cited_sources"]) == 1
    assert res["cited_sources"][0]["source_file"] == "Warehouse_Racking_Storage_and_Material_Stacking_Policy.pdf"
    assert res["cited_sources"][0]["page_number"] == 5
    assert res["is_refusal"] is False


def test_grounded_policy_qa_refuses_five_unanswerable_questions():
    qa = GroundedPolicyQA()
    qa.api_key = None

    class _LowScoreEngine:
        def search(self, query, top_k=5):
            return [
                {
                    "chunk_id": "c-irrel",
                    "document_id": "d-irrel",
                    "source_file": "PPE_Policy.pdf",
                    "page_number": 2,
                    "section_heading": "General PPE",
                    "text": "Workers must wear helmets.",
                    "rerank_score": -8.2,
                }
            ]

    qa.hybrid_engine = _LowScoreEngine()

    unanswerable = [
        "What was the exact temperature in Warehouse 17 yesterday?",
        "What is the daily meal reimbursement limit for forklift drivers on business travel?",
        "What is the Wi-Fi password for Site 3?",
        "Explain quantum gravity string theory supersymmetry in subatomic particles.",
        "What is the Chief Executive Officer personal cell phone number?",
    ]
    for q in unanswerable:
        out = qa.answer_question(q, top_k=5)
        assert out["found"] is False
        assert out["answer"] == NO_MATCH_REFUSAL_MESSAGE
        assert out["citations"] == []
        assert out["cited_sources"] == []


def test_grounded_policy_qa_cites_source_file_and_exact_page_on_answer():
    qa = GroundedPolicyQA()
    qa.api_key = None

    class _ValidEngine:
        def search(self, query, top_k=5):
            return [
                {
                    "chunk_id": "c-forklift",
                    "document_id": str(uuid.uuid4()),
                    "source_file": "Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf",
                    "page_number": 10,
                    "section_heading": "9. Parking, shutdown and key control",
                    "text": "Forklifts must be parked cleanly with forks lowered and key removed.",
                    "rerank_score": 4.45,
                }
            ]

    qa.hybrid_engine = _ValidEngine()
    out = qa.answer_question("What are forklift parking rules?", top_k=5)
    assert out["found"] is True
    assert "[Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf, Page 10]" in out["answer"]
    assert out["citations"][0]["page_number"] == 10
    assert out["citations"][0]["source_file"] == "Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf"


def test_agent_offline_fallback_refuses_when_search_policies_returns_no_match(monkeypatch):
    from agentic.core import SiteSenseAgent
    from agentic.tools.registry import registry

    monkeypatch.setattr("agentic.core.has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(
        "agentic.tools.search_policies.search_policies",
        lambda query, clause_id=None, policy_type=None: {
            "found": False,
            "query": query,
            "message": "No governing policy clause or uploaded document passage was found matching your query.",
        },
    )
    if "search_policies" in registry._tools:
        monkeypatch.setitem(
            registry._tools,
            "search_policies",
            lambda query, clause_id=None, policy_type=None: {
                "found": False,
                "query": query,
                "message": "No governing policy clause or uploaded document passage was found matching your query.",
            },
        )

    agent = SiteSenseAgent()
    agent.api_key = None
    res = agent.run("What is the Wi-Fi password for Site 3?", use_cache=False, log_run=False)
    assert "no governing policy clause" in res["answer"].lower()
    assert "WHP-003" not in res["answer"]
    assert "emergency walkways must remain unobstructed" not in res["answer"].lower()


def test_chat_service_preserves_exact_page_number_and_skips_citations_on_refusal(monkeypatch):
    from app.db.session import SessionLocal
    from app.models.users_sites import User
    from app.schemas.chat import ChatMessageCreate, ChatSessionCreate
    from app.services.chat_service import ChatService

    db = SessionLocal()
    try:
        user = User(
            id=uuid.uuid4(),
            email=f"m33-{uuid.uuid4().hex[:8]}@sitesense.local",
            password_hash="x",
            full_name="M33 Tester",
            role="admin",
            is_active=True,
        )
        db.add(user)
        db.commit()
        session = ChatService.create_session(db, user, ChatSessionCreate(title="M3.3 Test"))

        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        import agentic.core as core_mod

        class _MockAnswerAgent:
            def run(self, **kwargs):
                return {
                    "answer": "Park forklifts safely [Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf, Page 10].",
                    "route": "policy",
                    "tools_called": [
                        {
                            "tool": "search_policies",
                            "arguments": {"query": kwargs["question"]},
                            "result": {
                                "found": True,
                                "count": 1,
                                "results": [
                                    {
                                        "source_file": "Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf",
                                        "policy_document": "Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf",
                                        "document_title": "Forklift Safety Policy",
                                        "page_number": 10,
                                        "section": "9. Parking, shutdown and key control",
                                        "section_heading": "9. Parking, shutdown and key control",
                                        "clause_id": "9. Parking, shutdown and key control",
                                        "summary": "Forklifts must be parked with forks lowered.",
                                        "source_type": "policy",
                                        "source_id": "policy-123",
                                        "file_url": "/api/v1/policies/policy-123/file",
                                    }
                                ],
                            },
                        }
                    ],
                    "tokens": 10,
                    "cost": 0.0,
                    "latency": 0.1,
                    "audit_run_id": None,
                }

        monkeypatch.setattr(core_mod, "SiteSenseAgent", _MockAnswerAgent)
        resp_ans = ChatService.send_message(
            db=db,
            session_id=session.id,
            user=user,
            payload=ChatMessageCreate(content="What are forklift parking rules?"),
        )
        assert len(resp_ans.citations) == 1
        assert resp_ans.citations[0]["source_file"] == "Forklift_and_Powered_Industrial_Truck_Safety_Policy.pdf"
        assert resp_ans.citations[0]["page"] == 10

        class _MockRefuseAgent:
            def run(self, **kwargs):
                return {
                    "answer": NO_MATCH_REFUSAL_MESSAGE,
                    "route": "policy",
                    "tools_called": [
                        {
                            "tool": "search_policies",
                            "arguments": {"query": kwargs["question"]},
                            "result": {"found": False, "query": kwargs["question"], "message": "No match"},
                        }
                    ],
                    "tokens": 5,
                    "cost": 0.0,
                    "latency": 0.1,
                    "audit_run_id": None,
                }

        monkeypatch.setattr(core_mod, "SiteSenseAgent", _MockRefuseAgent)
        resp_ref = ChatService.send_message(
            db=db,
            session_id=session.id,
            user=user,
            payload=ChatMessageCreate(content="What is the Site 3 Wi-Fi password?"),
        )
        assert resp_ref.citations == []
    finally:
        db.close()
