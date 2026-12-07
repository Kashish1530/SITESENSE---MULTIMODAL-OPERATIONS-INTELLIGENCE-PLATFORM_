
import sys
from pathlib import Path

from sentence_transformers import CrossEncoder

_BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings


class CrossEncoderReranker:
    """
    Reranks retrieved chunks using:
    - User query
    - Document ID
    - Document title/source filename
    - Page number
    - Actual chunk content
    """

    def __init__(
        self,
        model_name: str | None = None,
        max_length: int | None = None,
    ):
        s = _get_settings()
        resolved_model = model_name or s.RERANKER_MODEL
        resolved_max_len = s.RERANKER_MAX_LENGTH if max_length is None else max_length

        print("Loading cross-encoder model...")

        self.model = CrossEncoder(
            resolved_model,
            max_length=resolved_max_len,
        )

        print("Cross-encoder initialized.")

    @staticmethod
    def prepare_document(document):

        document_id = document.get("document_id", "Unknown")

        source_file = document.get("source_file", "Unknown")

        page_number = document.get("page_number", "Unknown")
        section_heading = document.get("section_heading") or f"Page {page_number}"

        # Convert filename into readable document title.
        source_title = Path(source_file).stem.replace("_", " ")

        content = document.get("text", "")

        return (
            f"Document ID: {document_id}\n"
            f"Document title: {source_title}\n"
            f"Page number: {page_number}\n"
            f"Section: {section_heading}\n"
            f"Document content:\n{content}"
        )

    def rerank(
        self,
        query: str,
        documents: list,
        top_k: int | None = None,
    ):
        if top_k is None:
            top_k = _get_settings().RETRIEVAL_TOP_K

        if not query or not query.strip():
            raise ValueError("Query cannot be empty.")

        if not documents:
            return []

        if not isinstance(top_k, int) or not 1 <= top_k <= 100:
            raise ValueError("top_k must be between 1 and 100.")

        # Prepare question-document pairs with metadata.
        pairs = []

        for document in documents:

            document_text = self.prepare_document(document)

            pairs.append((query, document_text))

        # Generate relevance scores.
        scores = self.model.predict(
            pairs,
            show_progress_bar=False,
            batch_size=8,
        )

        reranked_documents = []

        for document, score in zip(documents, scores):

            result = document.copy()

            result["rerank_score"] = float(score)

            reranked_documents.append(result)

        # Highest score first.
        reranked_documents.sort(
            key=lambda item: item["rerank_score"],
            reverse=True,
        )

        return reranked_documents[:top_k]
