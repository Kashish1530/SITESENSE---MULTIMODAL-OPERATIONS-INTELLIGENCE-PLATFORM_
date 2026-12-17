
import os
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = str(PROJECT_ROOT / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings

load_dotenv(PROJECT_ROOT / "backend" / ".env")
load_dotenv(PROJECT_ROOT / ".env")

MODEL_NAME = _get_settings().EMBEDDING_MODEL

# Loading the encoder contacts the model hub when its weights are not cached.
# Keep imports (including chat and non-retrieval endpoints) offline; load it only
# when a semantic query actually needs an embedding.
model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global model
    if model is None:
        model = SentenceTransformer(MODEL_NAME)
    return model


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------


def get_connection():
    db_url = os.getenv("DATABASE_URL")
    if db_url and not os.getenv("DB_HOST"):
        return psycopg2.connect(
            db_url.replace("postgresql+psycopg2", "postgresql"),
            connect_timeout=15,
        )
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        sslmode="require",
        connect_timeout=15
    )

# --------------------------------------------------
# QUERY EMBEDDING
# --------------------------------------------------

def generate_query_embedding(query: str):

    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    embedding = _get_model().encode(
        query,
        normalize_embeddings=True
    )

    return embedding.tolist()


# --------------------------------------------------
# SEMANTIC SEARCH
# --------------------------------------------------

def semantic_search(
    query: str,
    top_k: int | None = None,
    document_type: str | None = None,
    company_id: str | None = None,
):
    """
    Search vector embeddings across permanent `policy_chunks` and active (<30 days)
    Upload-section `document_chunks`.
    """
    if top_k is None:
        top_k = _get_settings().RETRIEVAL_TOP_K
    if not isinstance(top_k, int) or not 1 <= top_k <= 100:
        raise ValueError("top_k must be an integer between 1 and 100.")

    if document_type is not None and document_type not in ("policy", "handbook", "document"):
        raise ValueError(
            "document_type must be 'policy', 'handbook', 'document', or None."
        )

    query_vector = generate_query_embedding(query)

    vector_string = (
        "[" + ",".join(str(float(x)) for x in query_vector) + "]"
    )

    policy_select = """
        SELECT
            pc.policy_chunk_id::text AS chunk_id,
            pc.policy_id::text AS document_id,
            'policy'::text AS source_type,
            'policy'::text AS document_type,
            p.title AS document_title,
            p.source_file AS source_file,
            p.file_path AS file_path,
            pc.page_number AS page_number,
            pc.chunk_index AS chunk_index,
            pc.section_heading AS section_heading,
            pc.content AS content,
            (pc.embeddings <=> %s::vector) AS distance,
            1 - (pc.embeddings <=> %s::vector) AS similarity,
            p.company_id::text AS company_id,
            NULL::text AS site_id
        FROM policy_chunks pc
        JOIN policies p ON pc.policy_id = p.policy_id
        WHERE pc.embeddings IS NOT NULL
          AND COALESCE(p.status, 'active') = 'active'
          AND COALESCE(p.is_active, true) = true
    """
    policy_params: List[Any] = [vector_string, vector_string]
    if company_id is not None and str(company_id).strip():
        policy_select += "          AND p.company_id::text = %s\n"
        policy_params.append(str(company_id).strip())

    document_select = """
        SELECT
            dc.doc_chunk_id::text AS chunk_id,
            dc.doc_id AS document_id,
            'document'::text AS source_type,
            'document'::text AS document_type,
            COALESCE(d.title, dc.doc_id) AS document_title,
            COALESCE(d.source_file, dc.doc_id) AS source_file,
            d.file_path AS file_path,
            dc.page_number AS page_number,
            dc.doc_index AS chunk_index,
            dc.section_heading AS section_heading,
            dc.content AS content,
            (dc.embeddings <=> %s::vector) AS distance,
            1 - (dc.embeddings <=> %s::vector) AS similarity,
            s.company_id::text AS company_id,
            d.site_id::text AS site_id
        FROM document_chunks dc
        LEFT JOIN document d ON dc.doc_id = d.doc_id
        LEFT JOIN sites s ON d.site_id = s.site_id
        WHERE dc.embeddings IS NOT NULL
          AND COALESCE(dc.is_active, true) = true
          AND COALESCE(d.is_active, true) = true
          AND dc.created_at >= NOW() - INTERVAL '30 days'
    """
    document_params: List[Any] = [vector_string, vector_string]
    if company_id is not None and str(company_id).strip():
        document_select += "          AND s.company_id::text = %s\n"
        document_params.append(str(company_id).strip())

    if document_type == "policy":
        inner_sql = policy_select
        params = [*policy_params, top_k]
    elif document_type == "document":
        inner_sql = document_select
        params = [*document_params, top_k]
    elif document_type == "handbook":
        inner_sql = document_select + " AND dc.doc_id ILIKE 'SHB-%%'"
        params = [*document_params, top_k]
    else:
        inner_sql = f"{policy_select}\n        UNION ALL\n        {document_select}"
        params = [*policy_params, *document_params, top_k]

    sql = f"""
        SELECT
            chunk_id,
            document_id,
            source_type,
            document_type,
            document_title,
            source_file,
            file_path,
            page_number,
            chunk_index,
            section_heading,
            content,
            similarity,
            company_id,
            site_id
        FROM (
            {inner_sql}
        ) combined
        ORDER BY distance ASC
        LIMIT %s;
    """

    connection = None

    try:

        connection = get_connection()

        with connection.cursor() as cursor:

            cursor.execute(sql, params)

            rows = cursor.fetchall()

        results = []

        for row in rows:

            results.append({
                "chunk_id": row[0],
                "document_id": row[1],
                "source_type": row[2],
                "document_type": row[3],
                "document_title": row[4],
                "source_file": row[5],
                "file_path": row[6],
                "page_number": row[7],
                "chunk_index": row[8],
                "section_heading": row[9],
                "text": row[10],
                "similarity": float(row[11]),
                "company_id": row[12],
                "site_id": row[13],
            })

        return results

    finally:

        if connection:
            connection.close()


# --------------------------------------------------
# DISPLAY RESULTS
# --------------------------------------------------

def main():

    query = input("\nEnter your question: ").strip()

    results = semantic_search(
        query=query,
        top_k=5
    )

    print("\n========== SEARCH RESULTS ==========")

    for index, result in enumerate(results, start=1):

        print(f"\nRank: {index}")
        print("Chunk ID:", result["chunk_id"])
        print("Document:", result["document_id"])
        print("Source:", result["source_file"])
        print("Page:", result["page_number"])
        print("Similarity:", round(result["similarity"], 4))
        print("Content:", result["text"][:500])
        print("-" * 70)


if __name__ == "__main__":
    main()
