"""SEC07-04 regression tests: hybrid policy search site scoping."""

import sys
from pathlib import Path

import pytest

# The agent packages live at the project root; backend/tests is two levels down.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agentic.security import ToolContext, reset_tool_context, set_tool_context
from agentic.tools import search_policies as search_policies_module
from agentic.tools.search_policies import search_policies
from genai.retrieval.policy_scope import filter_authorized_chunks


class _FakeHybridSearch:
    """Determistic stand-in for the HybridSearch retrieval engine."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def search(self, query, top_k=5, **kwargs):
        self.calls.append({"query": query, "top_k": top_k, "kwargs": kwargs})
        return list(self.results)


def _chunk(chunk_id, site_id=None):
    chunk = {
        "chunk_id": chunk_id,
        "document_id": "WHP-001",
        "document_type": "policy",
        "source_file": "WHP-001_Warehouse_General_Operations_Policy.pdf",
        "page_number": 1,
        "text": f"Synthetic warehouse safety content for {chunk_id}.",
        "rerank_score": 0.9,
        "rrf_score": 0.6,
    }
    if site_id:
        chunk["site_id"] = site_id
    return chunk


def _context(role="field", user="user-1", site_ids=(), all_sites=None):
    return ToolContext.create(
        user,
        role,
        site_ids=site_ids,
        all_sites=all_sites,
    )


def _run(query: str, results, context=None):
    fake = _FakeHybridSearch(results)
    orig_get_hybrid_search = search_policies_module.get_hybrid_search
    search_policies_module.get_hybrid_search = lambda: fake
    token = set_tool_context(context)
    try:
        return search_policies(query=query), fake
    finally:
        reset_tool_context(token)
        search_policies_module.get_hybrid_search = orig_get_hybrid_search


def test_site_scoped_policy_search_excludes_inaccessible_site_chunks():
    site_a_chunk = _chunk("WHP-001-P01-C01", site_id="site-a")
    site_b_chunk = _chunk("WHP-002-P01-C01", site_id="site-b")
    untagged_chunk = _chunk("WHP-003-P01-C01")

    result, fake = _run(
        "forklift safety",
        [site_a_chunk, site_b_chunk, untagged_chunk],
        context=_context("field", user="user-site-a", site_ids=["site-a"]),
    )

    assert result["found"] is True
    citations = [item["citation"] for item in result["results"]]
    assert len(citations) == 1
    # The authorized site chunk passes; the other-site and unowned chunks do not.
    assert "WHP-001-P01-C01" in citations[0]


def test_site_scoped_policy_search_fails_closed_for_unowned_chunks():
    untagged_chunk = _chunk("WHP-003-P01-C01")
    untagged_chunk["text"] = "Company-wide policy without site ownership metadata."

    result, _fake = _run(
        "company safety",
        [untagged_chunk],
        context=_context("field", user="user-site-a", site_ids=["site-a"]),
    )

    # Ownership metadata is unavailable, so fail closed instead of returning it.
    assert result["found"] is False


def test_admin_policy_search_still_returns_all_site_chunks():
    result, _fake = _run(
        "forklift safety",
        [
            _chunk("WHP-001-P01-C01", site_id="site-a"),
            _chunk("WHP-002-P01-C01", site_id="site-b"),
        ],
        context=_context("admin", user="user-admin", all_sites=True),
    )

    assert result["found"] is True
    assert result["count"] == 2


def test_public_policy_search_excludes_site_tagged_chunks():
    result, _fake = _run(
        "warehouse handbook",
        [
            _chunk("WHP-001-P01-C01", site_id="site-a"),
            _chunk("WHP-009-P01-C01"),
        ],
        context=None,
    )

    assert result["found"] is True
    assert result["count"] == 1
    assert "WHP-009-P01-C01" in str(result["results"][0]["citation"])


def test_policy_search_result_filtering_helper():
    authorized = filter_authorized_chunks(
        [_chunk("WHP-001-P01-C01", site_id="site-a")],
        all_sites=False,
        allowed_site_ids=["site-a"],
        require_explicit_site=True,
    )
    assert len(authorized) == 1

    filtered_out = filter_authorized_chunks(
        [_chunk("WHP-002-P01-C01", site_id="site-b")],
        all_sites=False,
        allowed_site_ids=["site-a"],
        require_explicit_site=True,
    )
    assert filtered_out == []


def test_bm25_search_preserves_and_filters_by_company_id():
    from genai.retrieval.bm25_search import BM25Search, tokenize
    from rank_bm25 import BM25Okapi

    engine = BM25Search.__new__(BM25Search)
    engine.use_live_db = True
    engine.chunks = [
        {
            "chunk_id": "c-other",
            "document_id": "doc-other",
            "source_type": "policy",
            "document_type": "policy",
            "document_title": "Other Co Policy",
            "source_file": "WHP-003_Other.pdf",
            "file_path": "policies/comp-b/WHP-003_Other.pdf",
            "page_number": 2,
            "section_heading": "PPE",
            "text": "Safety helmet and safety vest required in all zones.",
            "company_id": "comp-b",
            "site_id": None,
        },
        {
            "chunk_id": "c-mine",
            "document_id": "doc-mine",
            "source_type": "policy",
            "document_type": "policy",
            "document_title": "KS Global Policy",
            "source_file": "KS_Safety_Policy.pdf",
            "file_path": "policies/comp-a/KS_Safety_Policy.pdf",
            "page_number": 1,
            "section_heading": "PPE Rules",
            "text": "Safety helmet and safety vest mandatory for KS Global Ventures workers.",
            "company_id": "comp-a",
            "site_id": None,
        },
    ]
    engine.tokenized_corpus = [tokenize(c["text"]) for c in engine.chunks]
    engine.bm25 = BM25Okapi(engine.tokenized_corpus)

    hits = engine.search("safety helmet vest", top_k=5, company_id="comp-a")
    assert len(hits) == 1
    assert hits[0]["chunk_id"] == "c-mine"
    assert hits[0]["company_id"] == "comp-a"
    assert hits[0]["site_id"] is None


def test_company_policy_search_excludes_other_company_policies():
    other_co_chunk = _chunk("WHP-003-P02-C01")
    other_co_chunk["source_type"] = "policy"
    other_co_chunk["company_id"] = "comp-other"

    own_co_chunk = _chunk("KS-POL-P01-C01")
    own_co_chunk["source_type"] = "policy"
    own_co_chunk["source_file"] = "KS_Global_Policy.pdf"
    own_co_chunk["company_id"] = "comp-ks"

    admin_ctx = ToolContext.create("admin-ks", "admin", company_id="comp-ks")
    res_admin, _ = _run("helmet safety", [other_co_chunk, own_co_chunk], context=admin_ctx)
    assert res_admin["found"] is True
    assert res_admin["count"] == 1
    assert "KS_Global_Policy.pdf" in res_admin["results"][0]["source_file"]

    field_ctx = ToolContext.create("field-ks", "field", site_ids=["site-ks-1"], company_id="comp-ks")
    res_field, _ = _run("helmet safety", [other_co_chunk, own_co_chunk], context=field_ctx)
    assert res_field["found"] is True
    assert res_field["count"] == 1
    assert "KS_Global_Policy.pdf" in res_field["results"][0]["source_file"]


def test_multimodal_vqa_passes_tool_context_to_policy_retrieval(monkeypatch):
    from genai.qa.multimodal_vqa import MultimodalVQA

    captured_company_ids = []

    def _fake_search_policies(query, clause_id=None, policy_type=None):
        from agentic.security import get_tool_context

        ctx = get_tool_context()
        captured_company_ids.append(ctx.company_id if ctx else None)
        if ctx and ctx.company_id == "comp-ks":
            return {
                "found": True,
                "results": [
                    {
                        "source_file": "KS_Global_Policy.pdf",
                        "document_title": "KS Global Safety Policy",
                        "page_number": 3,
                        "section_heading": "Clause 3.1 - Site PPE",
                        "summary": "KS Global personnel must wear ANSI helmets and high-visibility vests.",
                    }
                ],
            }
        return {"found": False, "results": []}

    monkeypatch.setattr(search_policies_module, "search_policies", _fake_search_policies)
    ks_ctx = ToolContext.create("admin-ks", "admin", company_id="comp-ks")
    clauses = MultimodalVQA._retrieve_policy_clauses(
        question="Check PPE compliance",
        visual_detections=[{"class_name": "person"}],
        tool_context=ks_ctx,
    )
    assert captured_company_ids == ["comp-ks"]
    assert len(clauses) == 1
    assert clauses[0]["source_file"] == "KS_Global_Policy.pdf"

