import json
import os
import re
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
import psycopg2
from rank_bm25 import BM25Okapi


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / "backend" / ".env")
load_dotenv(PROJECT_ROOT / ".env")

CHUNKS_FILE = (
    PROJECT_ROOT / "data" / "extracted" / "chunks.json"
)


def tokenize(text: str):
    """Lowercase tokenizer preserving both exact code/clause identifiers and component tokens."""
    low = (text or "").lower()
    raw_tokens = re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", low)
    tokens: List[str] = []
    for tok in raw_tokens:
        tokens.append(tok)
        if "-" in tok or "_" in tok or "." in tok:
            for part in re.findall(r"[a-z0-9]+", tok):
                if part and part != tok:
                    tokens.append(part)
    return tokens


def load_chunks():
    with open(CHUNKS_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)
    return data["chunks"]


def load_live_db_chunks() -> List[Dict]:
    """Load permanent `policy_chunks` and active (<30 days) `document_chunks` from PostgreSQL."""
    db_url = os.getenv("DATABASE_URL")
    if not db_url and not os.getenv("DB_HOST"):
        return []

    conn = None
    try:
        if db_url and not os.getenv("DB_HOST"):
            conn = psycopg2.connect(
                db_url.replace("postgresql+psycopg2", "postgresql"),
                connect_timeout=15,
            )
        else:
            conn = psycopg2.connect(
                host=os.getenv("DB_HOST"),
                port=os.getenv("DB_PORT", "5432"),
                dbname=os.getenv("DB_NAME"),
                user=os.getenv("DB_USER"),
                password=os.getenv("DB_PASSWORD"),
                sslmode="require",
                connect_timeout=15,
            )

        chunks: List[Dict] = []
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    pc.policy_chunk_id::text,
                    pc.policy_id::text,
                    'policy' AS source_type,
                    p.title,
                    p.source_file,
                    p.file_path,
                    pc.page_number,
                    pc.section_heading,
                    pc.content,
                    p.company_id::text AS company_id,
                    NULL::text AS site_id
                FROM policy_chunks pc
                JOIN policies p ON pc.policy_id = p.policy_id
                WHERE COALESCE(p.status, 'active') = 'active'
                  AND COALESCE(p.is_active, true) = true
                  AND COALESCE(pc.content, '') <> ''
                UNION ALL
                SELECT
                    dc.doc_chunk_id::text,
                    dc.doc_id,
                    'document' AS source_type,
                    COALESCE(d.title, dc.doc_id),
                    COALESCE(d.source_file, dc.doc_id),
                    d.file_path,
                    COALESCE(dc.page_number, 1),
                    dc.section_heading,
                    dc.content,
                    s.company_id::text AS company_id,
                    d.site_id::text AS site_id
                FROM document_chunks dc
                LEFT JOIN document d ON dc.doc_id = d.doc_id
                LEFT JOIN sites s ON d.site_id = s.site_id
                WHERE dc.created_at >= NOW() - INTERVAL '30 days'
                  AND COALESCE(dc.is_active, true) = true
                  AND COALESCE(d.is_active, true) = true
                  AND COALESCE(dc.content, '') <> ''
                """
            )
            for row in cur.fetchall():
                chunks.append({
                    "chunk_id": row[0],
                    "document_id": row[1],
                    "source_type": row[2],
                    "document_type": row[2],
                    "document_title": row[3],
                    "source_file": row[4],
                    "file_path": row[5],
                    "page_number": row[6],
                    "section_heading": row[7],
                    "text": row[8],
                    "company_id": row[9],
                    "site_id": row[10],
                })
        return chunks
    except Exception as exc:
        print(f"BM25 live DB chunk load warning: {exc}")
        return []
    finally:
        if conn:
            conn.close()


class BM25Search:

    def __init__(self, use_live_db: bool = True):
        self.use_live_db = use_live_db
        self.chunks: List[Dict] = []
        self.tokenized_corpus: List[List[str]] = []
        self.bm25 = None
        self.refresh()

    def refresh(self) -> None:
        """Reload the BM25 index from live Neon DB tables (or static file if use_live_db=False)."""
        if self.use_live_db:
            self.chunks = load_live_db_chunks()
        else:
            self.chunks = load_chunks()

        self.tokenized_corpus = [
            tokenize(chunk.get("text", ""))
            for chunk in self.chunks
        ]

        if self.tokenized_corpus and any(self.tokenized_corpus):
            self.bm25 = BM25Okapi(self.tokenized_corpus)
        else:
            self.bm25 = None

        print(f"BM25 indexed {len(self.chunks)} chunks.")

    def search(self, query: str, top_k: int = 5, company_id: str | None = None):

        if not query or not query.strip():
            raise ValueError("Query cannot be empty.")

        if not isinstance(top_k, int) or not 1 <= top_k <= 100:
            raise ValueError("top_k must be between 1 and 100.")

        if not self.bm25 or not self.chunks:
            return []

        target_company = str(company_id).strip() if company_id is not None and str(company_id).strip() else None

        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        q_set = set(query_tokens)

        scores = self.bm25.get_scores(query_tokens)

        ranked_indices = sorted(
            range(len(scores)),
            key=lambda index: (scores[index], len(q_set & set(self.tokenized_corpus[index]))),
            reverse=True,
        )

        small_corpus = len(self.chunks) < 5
        results = []

        for index in ranked_indices:
            chunk = self.chunks[index]
            if target_company is not None:
                chunk_company = str(chunk.get("company_id") or "").strip()
                if chunk_company != target_company:
                    continue

            overlap_count = len(q_set & set(self.tokenized_corpus[index]))
            if overlap_count == 0:
                continue
            if not small_corpus and scores[index] <= 0.0:
                continue

            results.append({
                "chunk_id": chunk["chunk_id"],
                "document_id": chunk["document_id"],
                "source_type": chunk.get("source_type", "policy"),
                "document_type": chunk["document_type"],
                "document_title": chunk.get("document_title"),
                "source_file": chunk["source_file"],
                "file_path": chunk.get("file_path"),
                "page_number": chunk["page_number"],
                "section_heading": chunk.get("section_heading"),
                "text": chunk["text"],
                "company_id": chunk.get("company_id"),
                "site_id": chunk.get("site_id"),
                "bm25_score": float(scores[index] if scores[index] > 0.0 else float(overlap_count)),
            })
            if len(results) >= top_k:
                break

        return results


def main():

    search_engine = BM25Search()

    query = input("\nEnter your question: ").strip()

    results = search_engine.search(query, top_k=5)

    print("\n========== BM25 SEARCH RESULTS ==========")

    for rank, result in enumerate(results, start=1):

        print(f"\nRank: {rank}")
        print("Chunk:", result["chunk_id"])
        print("Document:", result["document_id"])
        print("Page:", result["page_number"])
        print("BM25 Score:", round(result["bm25_score"], 4))
        print("Content:", result["text"][:500])

        print("-" * 70)


if __name__ == "__main__":
    main()
