"""
Policy and uploaded-document search tool for the SiteSense agent.

Queries:
1. Dense Cosine Similarity via pgvector (`1 - (embeddings <=> query_vector)`) across
   permanent `policy_chunks` and active (<30 days) Upload-section `document_chunks`.
   (BM25 and SQL keyword-based fallback sections are commented out so synonyms and
   paraphrased safety/violation queries work purely on semantic cosine similarity.)
2. Strict refusal signal when no chunk meets the minimum cosine similarity threshold.
"""

import time
from typing import Dict, Any, List, Optional
from agentic.tools.query_database import get_db_url
from agentic.tools.registry import registry

_hybrid_search_instance = None
_last_bm25_refresh_ts = 0.0
_BM25_REFRESH_TTL_SECONDS = 30.0
MIN_COSINE_SIMILARITY = 0.35


def has_indexed_knowledge_pdfs() -> bool:
    """Return True if at least one active policy chunk or non-expired (<30d) uploaded document chunk exists."""
    db_url = get_db_url()
    if not db_url:
        return False
    try:
        import psycopg2

        with psycopg2.connect(db_url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT (
                        EXISTS (
                            SELECT 1
                            FROM policy_chunks pc
                            JOIN policies p ON pc.policy_id = p.policy_id
                            WHERE COALESCE(p.status, 'active') = 'active'
                              AND COALESCE(pc.content, '') <> ''
                        )
                        OR EXISTS (
                            SELECT 1
                            FROM document_chunks dc
                            WHERE dc.created_at >= NOW() - INTERVAL '30 days'
                              AND COALESCE(dc.content, '') <> ''
                        )
                    )
                    """
                )
                row = cur.fetchone()
                return bool(row and row[0])
    except Exception:
        return False


def clear_retrieval_and_cache() -> None:
    """Refresh live BM25 index and clear cached QA responses after policy/document ingest or deletion."""
    global _last_bm25_refresh_ts
    _last_bm25_refresh_ts = 0.0
    refresh_hybrid_search(force=True)
    try:
        from genai.caching.cache_manager import cache_manager

        if cache_manager is not None:
            cache_manager.exact_cache.clear()
            cache_manager.semantic_entries.clear()
    except Exception:
        pass


def get_semantic_search():
    """Lazy loader for pgvector dense cosine similarity search."""
    try:
        from genai.retrieval.pgvector_search import semantic_search

        return semantic_search
    except Exception as err:
        print(f"[PolicySearch] Could not load pgvector semantic_search: {err}")
        return None


def get_hybrid_search():
    """Retained as no-op compatibility stub; BM25 hybrid retrieval is commented out."""
    # global _hybrid_search_instance, _last_bm25_refresh_ts
    # if _hybrid_search_instance is None:
    #     try:
    #         from genai.retrieval.hybrid_search import HybridSearch
    #         _hybrid_search_instance = HybridSearch()
    #         _last_bm25_refresh_ts = time.monotonic()
    #     except Exception as err:
    #         print(f"[PolicySearch] Could not load HybridSearch pipeline: {err}")
    return _hybrid_search_instance


def refresh_hybrid_search(force: bool = True) -> None:
    """No-op compatibility stub; BM25 keyword index refresh is commented out."""
    # global _hybrid_search_instance, _last_bm25_refresh_ts
    # if _hybrid_search_instance is not None and hasattr(_hybrid_search_instance, "bm25"):
    #     now = time.monotonic()
    #     if not force and (now - _last_bm25_refresh_ts) < _BM25_REFRESH_TTL_SECONDS:
    #         return
    #     try:
    #         _hybrid_search_instance.bm25.refresh()
    #         _last_bm25_refresh_ts = now
    #     except Exception as err:
    #         print(f"[PolicySearch] Could not refresh BM25 index: {err}")
    return None


def _build_file_url(source_type: str, source_id: Optional[str]) -> Optional[str]:
    if not source_id:
        return None
    if source_type == "document":
        return f"/api/v1/policies/documents/{source_id}/file"
    return f"/api/v1/policies/{source_id}/file"


@registry.register(
    name="search_policies",
    description="Search permanent Policy & Knowledge documents (`policy_chunks`) and uploaded site documents (`document_chunks`) for clauses, standards, and citations.",
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural language query, topic, or CV class name (e.g. 'forklift', 'safety-helmet', 'empty-shelf', 'pallets', 'spill', 'fire-hose')."
            },
            "clause_id": {
                "type": ["string", "null"],
                "description": "Optional specific clause identifier (e.g. 'Clause S1.2', 'WHP-006', 'SHB-03')."
            },
            "policy_type": {
                "type": ["string", "null"],
                "description": "Optional filter: 'site' or 'warehouse'."
            }
        },
        "required": ["query"]
    }
)
def search_policies(query: str, clause_id: Optional[str] = None, policy_type: Optional[str] = None) -> Dict[str, Any]:
    """Retrieves relevant policy standards, uploaded document passages, and citations matching user query."""
    if not has_indexed_knowledge_pdfs():
        return {
            "found": False,
            "pdfs_available": False,
            "query": query,
            "message": (
                "No policy PDFs or uploaded documents are currently stored in the knowledge base. "
                "Retrieval was skipped so the assistant can respond directly."
            ),
        }

    q_norm = query.lower().strip()
    if "safet--" in q_norm:
        q_norm = q_norm.replace("safet--", "safety-")

    hits: List[Dict[str, Any]] = []

    # 1. Pure Cosine Similarity Search (pgvector `<=>` over normalized MiniLM-L6-v2 embeddings)
    # Handles synonyms & paraphrased violation queries without depending on exact keywords.
    cosine_search_fn = get_semantic_search()
    if cosine_search_fn:
        try:
            results = cosine_search_fn(query=query, top_k=10)
            results = sorted(
                results,
                key=lambda item: float(item.get("similarity") or 0.0),
                reverse=True,
            )
            for r in results:
                sim = float(r.get("similarity") or 0.0)
                if sim < MIN_COSINE_SIMILARITY:
                    continue

                doc_id = r.get("document_id")
                source_type = r.get("source_type") or r.get("document_type") or "policy"
                doc_title = r.get("document_title") or r.get("source_file") or "Policy Document"
                source_doc = r.get("source_file") or doc_title
                page = r.get("page_number", 1)
                text = r.get("text", "")
                chunk = r.get("chunk_id", "")
                heading = r.get("section_heading") or f"Page {page}"
                file_url = _build_file_url(source_type, doc_id)

                hits.append({
                    "citation": f"[{doc_title}] {source_doc} (Page {page}, Chunk {chunk})",
                    "policy_document": source_doc,
                    "document_title": doc_title,
                    "source_type": source_type,
                    "source_id": doc_id,
                    "file_path": r.get("file_path"),
                    "file_url": file_url,
                    "section": f"Page {page}",
                    "clause_id": heading if heading else str(doc_id or "Policy Standard"),
                    "summary": text[:350] + "..." if len(text) > 350 else text,
                    "severity": "major",
                    "rule_type": "operational_standard" if source_type == "policy" else "uploaded_document",
                    "retrieval_method": "Dense Cosine Similarity (pgvector <=>)",
                    "cosine_similarity": round(sim, 4),
                })
        except Exception as err:
            print(f"[PolicySearch] Cosine similarity search encountered an error: {err}")

    # ------------------------------------------------------------------
    # COMMENTED OUT: BM25 + CrossEncoder + SQL Keyword (`ILIKE`) Search
    # (Switched to Cosine Similarity only so synonyms work cleanly.)
    # ------------------------------------------------------------------
    # searcher = get_hybrid_search()
    # if searcher:
    #     try:
    #         refresh_hybrid_search(force=False)
    #         results = searcher.search(query=query, top_k=5)
    #         for r in results:
    #             score = r.get("rerank_score")
    #             if score is not None and score < -3.0:
    #                 continue
    #             ...
    #
    # db_url = get_db_url()
    # if db_url and not hybrid_ran and not hits:
    #     import psycopg2
    #     from psycopg2.extras import RealDictCursor
    #     # Tokenized SQL ILIKE fallback across policy_chunks and document_chunks (commented out)
    #     # pol_conds = " AND ".join(["(pc.content ILIKE %s ...)" for _ in tokens])
    #     # doc_conds = " AND ".join(["(dc.content ILIKE %s ...)" for _ in tokens])

    # 3. Grounded refusal signal if nothing matched
    if not hits:
        return {
            "found": False,
            "query": query,
            "message": "No governing policy clause or uploaded document passage was found matching your query. (Refusal standard: ungrounded answers are prohibited)."
        }

    # Deduplicate citations and keep top 5
    deduped = []
    seen = set()
    for item in hits:
        cit_key = f"{item.get('source_type')}-{item.get('source_id')}-{item.get('section')}-{item.get('summary', '')[:60]}"
        if cit_key not in seen:
            seen.add(cit_key)
            deduped.append(item)

    return {
        "found": True,
        "count": len(deduped[:5]),
        "results": deduped[:5]
    }
