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
    search_policies_module.get_hybrid_search = lambda: fake
    token = set_tool_context(context)
    try:
        return search_policies(query=query), fake
    finally:
        reset_tool_context(token)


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
