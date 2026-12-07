import json
from pathlib import Path

from rank_bm25 import BM25Okapi

from agentic.tools import search_policies as sp_tool
from genai.retrieval.bm25_search import BM25Search, tokenize
from genai.retrieval.hybrid_search import HybridSearch, reciprocal_rank_fusion


def test_m3_2_bm25_code_tokens_and_zero_score_filtering():
    assert "whp-006" in tokenize("See Clause WHP-006 for forklift rules")
    assert "whp" in tokenize("See Clause WHP-006 for forklift rules")

    engine = BM25Search.__new__(BM25Search)
    engine.use_live_db = False
    engine.chunks = [
        {
            "chunk_id": "C1",
            "document_id": "D1",
            "source_type": "policy",
            "document_type": "policy",
            "document_title": "Forklift Policy",
            "source_file": "Forklift.pdf",
            "page_number": 3,
            "section_heading": "2. Pre-use inspection",
            "text": "Clause WHP-006 requires daily forklift pre-use brake inspection.",
        },
        {
            "chunk_id": "C2",
            "document_id": "D2",
            "source_type": "policy",
            "document_type": "policy",
            "document_title": "Chemical Policy",
            "source_file": "Chem.pdf",
            "page_number": 1,
            "section_heading": "1. Chemical Storage",
            "text": "Store flammable solvents in ventilated cabinets.",
        },
    ]
    engine.tokenized_corpus = [tokenize(c["text"]) for c in engine.chunks]
    engine.bm25 = BM25Okapi(engine.tokenized_corpus)

    code_hits = engine.search("WHP-006", top_k=5)
    assert len(code_hits) == 1
    assert code_hits[0]["chunk_id"] == "C1"
    assert code_hits[0]["bm25_score"] > 0

    unrelated_hits = engine.search("cryptocurrency blockchain", top_k=5)
    assert unrelated_hits == []


def test_m3_2_hybrid_rrf_plus_reranker_and_search_policies_gating(monkeypatch):
    dense_list = [
        {
            "chunk_id": "CH-A",
            "document_id": "DOC-1",
            "source_type": "policy",
            "source_file": "Safety_Policy.pdf",
            "page_number": 2,
            "section_heading": "1. PPE",
            "text": "General warehouse rules apply.",
            "similarity": 0.55,
        },
        {
            "chunk_id": "CH-B",
            "document_id": "DOC-1",
            "source_type": "policy",
            "source_file": "Safety_Policy.pdf",
            "page_number": 4,
            "section_heading": "3. LOTO Isolation",
            "text": "Lockout Tagout permit LOTO-42 is required before electrical isolation.",
            "similarity": 0.41,
        },
    ]
    bm25_list = [
        {
            "chunk_id": "CH-B",
            "document_id": "DOC-1",
            "source_type": "policy",
            "source_file": "Safety_Policy.pdf",
            "page_number": 4,
            "section_heading": "3. LOTO Isolation",
            "text": "Lockout Tagout permit LOTO-42 is required before electrical isolation.",
            "bm25_score": 11.5,
        }
    ]

    fused = reciprocal_rank_fusion([("dense", dense_list), ("bm25", bm25_list)], top_k=5)
    assert fused[0]["chunk_id"] == "CH-B"
    assert fused[0]["dense_rank"] == 2
    assert fused[0]["bm25_rank"] == 1
    assert fused[0]["similarity"] == 0.41

    class _FakeHybrid:
        def search(self, query: str, top_k: int = 5):
            if "cryptocurrency" in query.lower():
                return [
                    {
                        "chunk_id": "CH-JUNK",
                        "document_id": "DOC-1",
                        "source_type": "policy",
                        "source_file": "Safety_Policy.pdf",
                        "page_number": 1,
                        "section_heading": "1. Policy overview",
                        "text": "Company policy general overview.",
                        "rerank_score": -9.8,
                    }
                ]
            return [
                {
                    "chunk_id": "CH-B",
                    "document_id": "DOC-1",
                    "source_type": "policy",
                    "source_file": "Safety_Policy.pdf",
                    "document_title": "Safety Policy",
                    "page_number": 4,
                    "section_heading": "3. LOTO Isolation",
                    "text": "Lockout Tagout permit LOTO-42 is required before electrical isolation.",
                    "similarity": 0.41,
                    "bm25_score": 11.5,
                    "rerank_score": 5.42,
                }
            ]

    monkeypatch.setattr(sp_tool, "has_indexed_knowledge_pdfs", lambda: True)
    monkeypatch.setattr(sp_tool, "get_hybrid_search", lambda: _FakeHybrid())

    unrelated = sp_tool.search_policies("cryptocurrency mining rules")
    assert unrelated["found"] is False

    valid = sp_tool.search_policies("LOTO-42 isolation permit")
    assert valid["found"] is True
    hit = valid["results"][0]
    assert hit["retrieval_method"] == "Hybrid RRF (Dense + BM25) + Cross-Encoder Reranker"
    assert hit["section"] == "3. LOTO Isolation"
    assert hit["rerank_score"] == 5.42


def test_m3_2_golden_recall_at_5_benchmarks_recorded():
    eval_path = Path(__file__).resolve().parents[2] / "genai" / "evaluation" / "retrieval_evaluation_results.json"
    data = json.loads(eval_path.read_text(encoding="utf-8"))
    means = {}
    for method in ("Semantic", "Hybrid_RRF", "Hybrid_Reranked"):
        vals = [q["methods"][method]["metrics"]["Recall@5"] for q in data["results"]]
        means[method] = round(sum(vals) / len(vals), 4)
    assert means["Semantic"] < means["Hybrid_RRF"] < means["Hybrid_Reranked"]
