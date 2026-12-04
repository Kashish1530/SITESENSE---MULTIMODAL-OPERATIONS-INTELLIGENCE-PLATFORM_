"""
Policy and uploaded-document search tool for the SiteSense agent.

Queries:
1. Hybrid search engine (BM25 + pgvector Dense + RRF + Cross-Encoder reranker)
   across permanent `policy_chunks` and active (<30 days) Upload-section `document_chunks`.
2. Tokenized SQL fallback across `policy_chunks` and non-expired `document_chunks`.
3. Strict refusal signal when no relevant clause meets the threshold.
"""

import re
import time
from typing import Dict, Any, List, Optional
from agentic.tools.query_database import get_db_url
from agentic.tools.registry import registry

_hybrid_search_instance = None
_last_bm25_refresh_ts = 0.0
_BM25_REFRESH_TTL_SECONDS = 30.0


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


def get_hybrid_search():
    """Lazy loader for the HybridSearch retrieval engine."""
    global _hybrid_search_instance, _last_bm25_refresh_ts
    if _hybrid_search_instance is None:
        try:
            from genai.retrieval.hybrid_search import HybridSearch
            _hybrid_search_instance = HybridSearch()
            _last_bm25_refresh_ts = time.monotonic()
        except Exception as err:
            print(f"[PolicySearch] Could not load HybridSearch pipeline: {err}")
    return _hybrid_search_instance


def refresh_hybrid_search(force: bool = True) -> None:
    """Refresh live BM25 index when forced (on ingestion) or when refresh TTL expires."""
    global _hybrid_search_instance, _last_bm25_refresh_ts
    if _hybrid_search_instance is not None and hasattr(_hybrid_search_instance, "bm25"):
        now = time.monotonic()
        if not force and (now - _last_bm25_refresh_ts) < _BM25_REFRESH_TTL_SECONDS:
            return
        try:
            _hybrid_search_instance.bm25.refresh()
            _last_bm25_refresh_ts = now
        except Exception as err:
            print(f"[PolicySearch] Could not refresh BM25 index: {err}")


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
    hybrid_ran = False

    # 1. Query hybrid RAG engine (Dense pgvector + Live BM25 + RRF + Cross-Encoder)
    searcher = get_hybrid_search()
    if searcher:
        try:
            refresh_hybrid_search(force=False)
            results = searcher.search(query=query, top_k=5)
            hybrid_ran = True
            for r in results:
                score = r.get("rerank_score")
                if score is not None and score < -3.0:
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
                    "rule_type": "operational_standard",
                    "retrieval_method": "HybridSearch (Live BM25 + Dense pgvector + RRF + Cross-Encoder)",
                    "rrf_score": r.get("rrf_score"),
                    "rerank_score": r.get("rerank_score")
                })
        except Exception as err:
            print(f"[PolicySearch] Hybrid search encountered an error: {err}")

    # 2. Tokenized SQL fallback ONLY if HybridSearch did not run cleanly (never resurrect rejected off-topic queries via generic OR words)
    db_url = get_db_url()
    if db_url and not hybrid_ran and not hits:
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor

            stop_words = {
                "what", "are", "the", "about", "need", "around", "know", "all", "for",
                "with", "from", "this", "that", "and", "how", "can", "does", "our",
                "policy", "policies", "document", "documents", "safety", "rule", "rules",
                "standard", "standards", "guideline", "guidelines", "procedure", "procedures",
                "clause", "clauses", "warehouse", "site", "sites", "facility", "company",
                "work", "worker", "workers", "required", "allowed", "must", "should",
            }
            tokens = [
                t for t in re.findall(r"[a-z0-9]{3,}", q_norm)
                if t not in stop_words
            ][:5]

            if tokens:
                with psycopg2.connect(db_url) as conn:
                    with conn.cursor(cursor_factory=RealDictCursor) as cur:
                        pol_conds = " AND ".join(
                            ["(pc.content ILIKE %s OR pc.section_heading ILIKE %s OR p.title ILIKE %s OR p.source_file ILIKE %s)" for _ in tokens]
                        )
                        pol_params: List[str] = []
                        for tok in tokens:
                            pattern = f"%{tok}%"
                            pol_params.extend([pattern, pattern, pattern, pattern])

                        cur.execute(f"""
                            SELECT
                                pc.policy_chunk_id::text AS id,
                                pc.policy_id::text AS source_id,
                                'policy' AS source_type,
                                pc.chunk_index,
                                pc.content,
                                pc.page_number,
                                pc.section_heading,
                                p.title,
                                p.source_file,
                                p.file_path
                            FROM policy_chunks pc
                            JOIN policies p ON pc.policy_id = p.policy_id
                            WHERE COALESCE(p.status, 'active') = 'active'
                              AND ({pol_conds})
                            LIMIT 4;
                        """, pol_params)
                        for ch in cur.fetchall():
                            doc_name = ch.get("title") or ch.get("source_file", "Policy Document")
                            page = ch.get("page_number") or 1
                            heading = ch.get("section_heading") or f"Page {page}"
                            content = ch.get("content", "")
                            src_id = ch.get("source_id")
                            hits.append({
                                "citation": f"[{doc_name}] Page {page} — {heading}",
                                "policy_document": ch.get("source_file") or doc_name,
                                "document_title": doc_name,
                                "source_type": "policy",
                                "source_id": src_id,
                                "file_path": ch.get("file_path"),
                                "file_url": _build_file_url("policy", src_id),
                                "section": f"Page {page}",
                                "clause_id": heading,
                                "summary": content[:350] + "..." if len(content) > 350 else content,
                                "severity": "major",
                                "rule_type": "operational_standard",
                                "retrieval_method": "PostgreSQL policy_chunks Exact Keyword Fallback"
                            })

                        doc_conds = " AND ".join(
                            ["(dc.content ILIKE %s OR dc.section_heading ILIKE %s OR d.title ILIKE %s OR d.source_file ILIKE %s)" for _ in tokens]
                        )
                        cur.execute(f"""
                            SELECT
                                dc.doc_chunk_id::text AS id,
                                dc.doc_id AS source_id,
                                'document' AS source_type,
                                dc.doc_index AS chunk_index,
                                dc.content,
                                COALESCE(dc.page_number, 1) AS page_number,
                                dc.section_heading,
                                COALESCE(d.title, dc.doc_id) AS title,
                                COALESCE(d.source_file, dc.doc_id) AS source_file,
                                d.file_path
                            FROM document_chunks dc
                            LEFT JOIN document d ON dc.doc_id = d.doc_id
                            WHERE dc.created_at >= NOW() - INTERVAL '30 days'
                              AND ({doc_conds})
                            LIMIT 4;
                        """, pol_params)
                        for ch in cur.fetchall():
                            doc_name = ch.get("title") or ch.get("source_file", "Uploaded Document")
                            page = ch.get("page_number") or 1
                            heading = ch.get("section_heading") or f"Page {page}"
                            content = ch.get("content", "")
                            src_id = ch.get("source_id")
                            hits.append({
                                "citation": f"[{doc_name}] Page {page} — {heading}",
                                "policy_document": ch.get("source_file") or doc_name,
                                "document_title": doc_name,
                                "source_type": "document",
                                "source_id": src_id,
                                "file_path": ch.get("file_path"),
                                "file_url": _build_file_url("document", src_id),
                                "section": f"Page {page}",
                                "clause_id": heading,
                                "summary": content[:350] + "..." if len(content) > 350 else content,
                                "severity": "major",
                                "rule_type": "uploaded_document",
                                "retrieval_method": "PostgreSQL document_chunks Keyword Match"
                            })
        except Exception as db_err:
            print(f"[PolicySearch] Dynamic database query encountered: {db_err}")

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
