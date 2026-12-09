
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings
from agentic.tracing_bridge import trace_span
from genai.retrieval.hybrid_search import HybridSearch
from genai.qa.prompt_templates import SYSTEM_PROMPT, build_user_prompt


# ============================================================
# CONFIGURATION (defaults backed by centralized Settings)
# ============================================================

_SETTINGS = _get_settings()
OLLAMA_BASE_URL = _SETTINGS.OLLAMA_BASE_URL
DEFAULT_MODEL = _SETTINGS.OLLAMA_MODEL

DEFAULT_TOP_K = _SETTINGS.RETRIEVAL_TOP_K
REQUEST_TIMEOUT = _SETTINGS.QA_REQUEST_TIMEOUT
MAX_CONTEXT_CHARS = _SETTINGS.QA_MAX_CONTEXT_CHARS

INSUFFICIENT_EVIDENCE_PHRASES = [
    "the available documents do not provide sufficient evidence",
    "insufficient evidence to answer",
    "cannot determine from the provided documents",
    "the provided documents do not contain enough information",
    "there is not enough information in the provided documents",
]


# ============================================================
# OLLAMA CLIENT
# ============================================================

class OllamaClient:
    """Communicates with the locally running Ollama API."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ):
        s = _get_settings()
        self.base_url = (base_url or s.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or s.OLLAMA_MODEL
        self.timeout = s.QA_REQUEST_TIMEOUT if timeout is None else timeout
        self.model = model
        self.timeout = timeout

    def check_connection(self) -> bool:
        """Check whether Ollama is running and the model is available."""

        try:
            url = f"{self.base_url}/api/tags"

            request = urllib.request.Request(
                url,
                method="GET",
            )

            with urllib.request.urlopen(
                request,
                timeout=10,
            ) as response:
                data = json.loads(response.read().decode("utf-8"))

            available_models = [
                model.get("name", "")
                for model in data.get("models", [])
            ]

            model_available = any(
                name == self.model
                or name.startswith(f"{self.model}:")
                for name in available_models
            )

            if not model_available:
                print(f"Model not found: {self.model}")
                print("Available models:", available_models)
                return False

            return True

        except Exception as error:
            print(f"Ollama connection failed: {error}")
            return False

    def generate(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Generate a non-streaming response from Ollama."""

        url = f"{self.base_url}/api/chat"

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
            "stream": False,
            "options": {
                "temperature": 0,
                "num_ctx": 4096,
            },
        }

        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        start_time = time.perf_counter()

        try:
            with trace_span(
                "model",
                f"model.ollama.{self.model}",
                {"model": self.model, "phase": "grounded_qa"},
            ) as model_span:
                with urllib.request.urlopen(
                    request,
                    timeout=self.timeout,
                ) as response:
                    result = json.loads(
                        response.read().decode("utf-8")
                    )
                if model_span is not None:
                    model_span.set_attribute("prompt_tokens", result.get("prompt_eval_count", 0))
                    model_span.set_attribute("completion_tokens", result.get("eval_count", 0))

        except urllib.error.URLError as error:
            raise RuntimeError(
                f"Could not connect to Ollama: {error}"
            ) from error

        except TimeoutError as error:
            raise RuntimeError(
                "Ollama request timed out."
            ) from error

        except Exception as error:
            raise RuntimeError(
                f"Ollama generation failed: {error}"
            ) from error

        latency_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        return {
            "answer": result.get("message", {}).get("content", "").strip(),
            "model": result.get("model", self.model),
            "latency_ms": latency_ms,
            "prompt_tokens": result.get("prompt_eval_count", 0),
            "completion_tokens": result.get("eval_count", 0),
            "total_duration_ns": result.get("total_duration", 0),
        }


# ============================================================
# GROUNDED QA ENGINE
# ============================================================

class GroundedQA:
    """
    Retrieval-Augmented Question Answering.

    Pipeline:
        Question
            |
            v
        Hybrid Retrieval
            |
            v
        Context Construction
            |
            v
        Ollama LLM
            |
            v
        Citation Validation
            |
            v
        Grounded Response
    """

    def __init__(
        self,
        model: str | None = None,
        top_k: int | None = None,
    ):
        s = _get_settings()
        model = model or s.OLLAMA_MODEL
        top_k = s.RETRIEVAL_TOP_K if top_k is None else top_k
        if not isinstance(top_k, int) or top_k <= 0:
            raise ValueError("top_k must be a positive integer.")

        self.top_k = top_k

        self.retriever = HybridSearch()

        self.llm = OllamaClient(
            model=model,
        )

        print("\nSITESENSE Grounded QA initialized.")
        print(f"Model: {model}")
        print(f"Top K: {top_k}")

    # --------------------------------------------------------
    # CONTEXT CONSTRUCTION
    # --------------------------------------------------------

    def build_context(
        self,
        results: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:

        context_parts = []
        sources = []
        current_length = 0

        for index, result in enumerate(results, start=1):

            source_label = f"S{index}"

            source = {
                "label": source_label,
                "chunk_id": result.get("chunk_id"),
                "document_id": result.get("document_id"),
                "document_type": result.get("document_type"),
                "source_file": result.get("source_file"),
                "page_number": result.get("page_number"),
                "retrieval_score": result.get("rerank_score"),
            }

            content = result.get("text", "").strip()

            if not content:
                continue

            passage = (
                f"[{source_label}]\n"
                f"Document: {source['document_id']}\n"
                f"Document Type: {source['document_type']}\n"
                f"Page: {source['page_number']}\n"
                f"Chunk ID: {source['chunk_id']}\n"
                f"Content:\n{content}\n"
            )

            if current_length + len(passage) > _get_settings().QA_MAX_CONTEXT_CHARS:
                break

            context_parts.append(passage)
            sources.append(source)

            current_length += len(passage)

        return "\n---\n".join(context_parts), sources

    # --------------------------------------------------------
    # CITATION VALIDATION
    # --------------------------------------------------------

    @staticmethod
    def validate_citations(
        answer: str,
        sources: list[dict[str, Any]],
    ) -> dict[str, Any]:

        import re

        valid_labels = {
            source["label"]
            for source in sources
        }

        mentioned_labels = re.findall(
            r"\[(S\d+)\]",
            answer,
        )

        cited_sources = []
        invalid_labels = []

        for label in dict.fromkeys(mentioned_labels):

            if label in valid_labels:
                cited_sources.append(label)
            else:
                invalid_labels.append(label)

        # Remove invalid citation labels.
        for label in invalid_labels:
            answer = re.sub(
                rf"\[{re.escape(label)}\]",
                "",
                answer,
            )

        return {
            "answer": answer.strip(),
            "cited_sources": cited_sources,
            "invalid_source_labels": invalid_labels,
        }

    # --------------------------------------------------------
    # EVIDENCE STATUS
    # --------------------------------------------------------

    @staticmethod
    def determine_evidence_status(
        answer: str,
        cited_sources: list[str],
    ) -> str:

        answer_lower = answer.lower()

        is_insufficient = any(
            phrase in answer_lower
            for phrase in INSUFFICIENT_EVIDENCE_PHRASES
        )

        if is_insufficient:
            return "insufficient"

        if not cited_sources:
            return "uncited"

        return "retrieval_backed"

    # --------------------------------------------------------
    # MAIN QUESTION ANSWERING PIPELINE
    # --------------------------------------------------------

    def ask(self, question: str) -> dict[str, Any]:

        question = question.strip()

        if not question:
            raise ValueError("Question cannot be empty.")

        total_start = time.perf_counter()

        # STEP 1: Retrieve relevant passages.
        retrieval_start = time.perf_counter()

        retrieval_results = self.retriever.search(
            question,
            top_k=self.top_k,
        )

        retrieval_latency_ms = round(
            (time.perf_counter() - retrieval_start) * 1000,
            2,
        )

        print(
            f"\nRetrieved {len(retrieval_results)} passages."
        )

        # STEP 2: Build context.
        context, sources = self.build_context(
            retrieval_results
        )

        if not context or not sources:
            return {
                "question": question,
                "answer": (
                    "The available documents do not provide "
                    "sufficient evidence to answer this question."
                ),
                "sources": [],
                "cited_sources": [],
                "invalid_source_labels": [],
                "evidence_status": "insufficient",
                "retrieval": {},
                "generation": {},
                "total_latency_ms": round(
                    (time.perf_counter() - total_start) * 1000,
                    2,
                ),
            }

        # STEP 3: Build LLM prompt.
        user_prompt = build_user_prompt(
            question=question,
            context=context,
        )

        # STEP 4: Generate grounded answer.
        generation_result = self.llm.generate(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

        raw_answer = generation_result["answer"]

        # STEP 5: Validate citations.
        citation_result = self.validate_citations(
            answer=raw_answer,
            sources=sources,
        )

        answer = citation_result["answer"]

        cited_sources = citation_result["cited_sources"]

        # STEP 6: Determine evidence status.
        evidence_status = self.determine_evidence_status(
            answer=answer,
            cited_sources=cited_sources,
        )

        total_latency_ms = round(
            (time.perf_counter() - total_start) * 1000,
            2,
        )

        # STEP 7: Return structured response.
        return {
            "question": question,
            "answer": answer,

            # All passages retrieved by the retriever.
            "sources": sources,

            # Only citations actually referenced in the answer.
            "cited_sources": cited_sources,

            "invalid_source_labels": citation_result[
                "invalid_source_labels"
            ],

            "evidence_status": evidence_status,

            "retrieval": {
                "result_count": len(retrieval_results),
                "strategy": (
                    retrieval_results[0].get("retrieval_strategy")
                    if retrieval_results else None
                ),
                "latency_ms": retrieval_latency_ms,
            },

            "generation": {
                "model": generation_result["model"],
                "latency_ms": generation_result["latency_ms"],
                "prompt_tokens": generation_result["prompt_tokens"],
                "completion_tokens": generation_result[
                    "completion_tokens"
                ],
            },

            "total_latency_ms": total_latency_ms,

            "document_notice": (
                "Retrieved materials may include synthetic internal "
                "training drafts. Verify document approval and site "
                "applicability before operational use."
            ),
        }

    # --------------------------------------------------------
    # RESPONSE DISPLAY
    # --------------------------------------------------------

    @staticmethod
    def display_response(
        response: dict[str, Any],
    ) -> None:

        print("\n" + "=" * 65)
        print("SITESENSE GROUNDED QA RESPONSE")
        print("=" * 65)

        print("\nQUESTION:")
        print(response["question"])

        print("\nANSWER:")
        print(response["answer"])

        print("\nEVIDENCE STATUS:")
        print(response["evidence_status"].upper())

        cited_labels = set(
            response.get("cited_sources", [])
        )

        cited_sources = [
            source
            for source in response.get("sources", [])
            if source["label"] in cited_labels
        ]

        print("\nCITED SOURCES:")

        if cited_sources:

            for source in cited_sources:
                print(
                    f"\n[{source['label']}] "
                    f"{source['document_id']}"
                )

                print(
                    f"    Type: {source['document_type']}"
                )

                print(
                    f"    Page: {source['page_number']}"
                )

                print(
                    f"    Chunk: {source['chunk_id']}"
                )

        else:
            print("No valid sources were cited in the answer.")

        print("\nRETRIEVAL DETAILS:")

        retrieval = response.get("retrieval", {})

        print(
            f"Strategy: {retrieval.get('strategy', 'N/A')}"
        )

        print(
            f"Retrieved passages: "
            f"{retrieval.get('result_count', 0)}"
        )

        print(
            f"Retrieval latency: "
            f"{retrieval.get('latency_ms', 0)} ms"
        )

        print("\nGENERATION DETAILS:")

        generation = response.get("generation", {})

        print(
            f"Model: {generation.get('model', 'N/A')}"
        )

        print(
            f"Generation latency: "
            f"{generation.get('latency_ms', 0)} ms"
        )

        print(
            f"Prompt tokens: "
            f"{generation.get('prompt_tokens', 0)}"
        )

        print(
            f"Completion tokens: "
            f"{generation.get('completion_tokens', 0)}"
        )

        print(
            f"\nTotal latency: "
            f"{response.get('total_latency_ms', 0)} ms"
        )

        if response.get("invalid_source_labels"):
            print(
                "\nWARNING: Invalid citation labels detected: "
                f"{response['invalid_source_labels']}"
            )

        if response.get("document_notice"):
            print("\nDOCUMENT NOTICE:")
            print(response["document_notice"])

        print("\n" + "=" * 65)


# ============================================================
# INTERACTIVE APPLICATION
# ============================================================

def main():

    print("\n" + "=" * 65)
    print("SITESENSE - GROUNDED QUESTION ANSWERING")
    print("=" * 65)

    qa = GroundedQA(
        model=DEFAULT_MODEL,
        top_k=DEFAULT_TOP_K,
    )

    print("\nChecking Ollama connection...")

    if not qa.llm.check_connection():
        print(
            "\nOllama is unavailable or the configured model "
            "is missing."
        )
        print("Start Ollama and verify the model installation.")
        return

    print("Ollama connected successfully.")

    print("\nAsk questions about your warehouse documents.")
    print("Type 'exit' or 'quit' to close the application.")

    while True:

        try:
            question = input("\nEnter your question: ").strip()

            if question.lower() in {"exit", "quit"}:
                print("\nSITESENSE QA closed.")
                break

            if not question:
                print("Please enter a valid question.")
                continue

            print("\nProcessing your question...")

            response = qa.ask(question)

            qa.display_response(response)

        except KeyboardInterrupt:
            print("\n\nApplication interrupted.")
            break

        except Exception as error:
            print(f"\nERROR: {error}")
            print("Please check the retrieval and Ollama services.")


if __name__ == "__main__":
    main()


# ============================================================
# GROUNDED POLICY QA ENGINE (Feature 3.2 / Agentic Tools)
# ============================================================

import os
import re
from pathlib import Path
from typing import Optional, Dict, List, Any
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

from genai.qa.prompt_templates import (
    GROUNDED_QA_SYSTEM_PROMPT,
    GROUNDED_QA_USER_TEMPLATE,
    NO_MATCH_REFUSAL_MESSAGE,
)


def _normalize_doc_ref(value: Optional[str]) -> str:
    """Normalize a source filename or document title for case-insensitive citation matching."""
    text = str(value or "").strip().lower()
    text = re.sub(r"^source:\s*", "", text)
    text = re.sub(r"\.pdf$", "", text)
    text = re.sub(r"[_\-\s]+", " ", text).strip()
    return text


def validate_grounded_citations(
    answer_text: str,
    retrieved_citations: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Validate cited `[source_file, Page X]` references in an answer against retrieved chunks.

    - Strips fabricated markdown link targets like `(policy/...)` while keeping bracketed text.
    - Removes any bracketed page citation whose `(source, page)` is absent from `retrieved_citations`.
    - Appends verified `[source_file, Page X]` tags only when a non-refusal answer omitted them.
    """
    cleaned = (answer_text or "").strip()
    # Strip fabricated local pseudo-links while keeping real /api/ or http links intact.
    cleaned = re.sub(r"(\[[^\]\n]+\])\((?!https?://|/api/)[^)\n]+\)", r"\1", cleaned)

    valid_lookup = {}
    for c in retrieved_citations or []:
        try:
            page_int = int(c.get("page_number") or c.get("page") or 1)
        except (TypeError, ValueError):
            page_int = 1
        candidates = {
            _normalize_doc_ref(c.get("source_file")),
            _normalize_doc_ref(c.get("policy_document")),
            _normalize_doc_ref(c.get("document_title")),
            _normalize_doc_ref(c.get("document_id")),
        }
        candidates.discard("")
        for cand in candidates:
            valid_lookup.setdefault((cand, page_int), c)

    citation_pattern = re.compile(
        r"\[([^\[\]\n]+?)\s*(?:,|–|—|-|\|)\s*Page\s*(\d+)(?:[^\]\n]*)\]",
        re.IGNORECASE,
    )
    cited_sources: List[Dict[str, Any]] = []
    seen_cited = set()
    invalid_citations: List[str] = []

    for match in citation_pattern.finditer(cleaned):
        raw_bracket = match.group(0)
        doc_norm = _normalize_doc_ref(match.group(1))
        page_num = int(match.group(2))
        matched_chunk = valid_lookup.get((doc_norm, page_num))
        if matched_chunk is None:
            # Allow substring match when model shortened or formatted document title slightly
            for (cand_doc, cand_page), chunk_meta in valid_lookup.items():
                if cand_page == page_num and cand_doc and (cand_doc in doc_norm or doc_norm in cand_doc):
                    matched_chunk = chunk_meta
                    break
        if matched_chunk is not None:
            dedup_key = (matched_chunk.get("source_file") or matched_chunk.get("document_id"), page_num)
            if dedup_key not in seen_cited:
                seen_cited.add(dedup_key)
                cited_sources.append(matched_chunk)
        else:
            invalid_citations.append(raw_bracket)

    for bad in dict.fromkeys(invalid_citations):
        cleaned = cleaned.replace(bad, "").replace("  ", " ").strip()

    low = cleaned.lower()
    refusal_markers = (
        "no governing policy clause",
        "could not find any clause",
        "couldn't find any clause",
        "do not provide sufficient evidence",
        "don't have any uploaded documents",
    )
    is_refusal = any(m in low for m in refusal_markers) and (
        not cited_sources or low.lstrip("* ").startswith("no governing policy clause")
    )

    if not is_refusal and not cited_sources and retrieved_citations:
        top_cites = retrieved_citations[:3]
        tags = ", ".join(
            f"[{c.get('source_file') or c.get('document_id') or 'Policy'}, Page {c.get('page_number') or c.get('page') or 1}]"
            for c in top_cites
        )
        cleaned = f"{cleaned}\n\nSources cited: {tags}."
        cited_sources = list(top_cites)

    return {
        "answer": cleaned,
        "cited_sources": cited_sources,
        "invalid_citations": invalid_citations,
        "is_refusal": is_refusal,
    }


class GroundedPolicyQA:
    def __init__(
        self,
        model_name: Optional[str] = None,
        min_rerank_threshold: Optional[float] = None,
    ):
        s = _get_settings()
        self.model_name = model_name or s.GROQ_MODEL
        self.api_key = s.GROQ_API_KEY or os.getenv("GROQ_API_KEY")
        self.hybrid_engine = None
        self.min_rerank_threshold = (
            s.RETRIEVAL_MIN_RERANK_SCORE
            if min_rerank_threshold is None
            else float(min_rerank_threshold)
        )
        self.temperature = s.QA_TEMPERATURE
        self.max_tokens = s.QA_MAX_TOKENS

    def _get_engine(self):
        if self.hybrid_engine is None:
            self.hybrid_engine = HybridSearch()
        return self.hybrid_engine

    def format_context(self, chunks: List[Dict[str, Any]]) -> str:
        formatted = []
        for i, chunk in enumerate(chunks, 1):
            chunk_id = chunk.get("chunk_id", "UNKNOWN")
            doc_id = chunk.get("document_id", "UNKNOWN")
            source = chunk.get("source_file") or doc_id
            page = chunk.get("page_number", 1)
            heading = chunk.get("section_heading") or f"Page {page}"
            text = chunk.get("text") or chunk.get("content", "")
            rerank_score = chunk.get("rerank_score", 0.0)

            header = (
                f"--- Chunk {i} [Source: {source}, Page {page}, Section: {heading}] "
                f"(Doc ID: {doc_id}, Chunk ID: {chunk_id}, Relevance: {rerank_score:.2f}) ---"
            )
            formatted.append(f"{header}\n{text}\n")
        return "\n".join(formatted)

    @staticmethod
    def validate_citations(
        answer_text: str,
        citations: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Validate cited `[source_file, Page X]` references against retrieved chunk metadata."""
        return validate_grounded_citations(answer_text, citations)

    def answer_question(self, query: str, top_k: Optional[int] = None) -> Dict[str, Any]:
        """
        Executes hybrid retrieval, validates relevance threshold, and synthesizes grounded answer.
        """
        if top_k is None:
            top_k = _get_settings().RETRIEVAL_TOP_K
        engine = self._get_engine()
        try:
            candidates = engine.search(query, top_k=top_k)
        except Exception as e:
            return {
                "query": query,
                "found": False,
                "answer": f"Retrieval error: {e}",
                "citations": [],
                "cited_sources": [],
                "invalid_citations": [],
                "evidence_status": "error",
                "chunks": [],
            }

        # Gating on relevance score
        valid_chunks = [c for c in candidates if float(c.get("rerank_score", -999.0)) >= self.min_rerank_threshold]

        if not valid_chunks:
            return {
                "query": query,
                "found": False,
                "answer": NO_MATCH_REFUSAL_MESSAGE,
                "citations": [],
                "cited_sources": [],
                "invalid_citations": [],
                "evidence_status": "insufficient",
                "chunks": [],
            }

        context_str = self.format_context(valid_chunks)
        citations = [
            {
                "chunk_id": c.get("chunk_id"),
                "document_id": c.get("document_id"),
                "source_file": c.get("source_file") or c.get("document_id"),
                "page_number": int(c.get("page_number") or 1),
                "section_heading": c.get("section_heading") or f"Page {c.get('page_number', 1)}",
                "rerank_score": round(float(c.get("rerank_score", 0.0)), 3),
            }
            for c in valid_chunks
        ]

        raw_answer = ""
        if self.api_key:
            try:
                from groq import Groq

                client = Groq(api_key=self.api_key)
                prompt = GROUNDED_QA_USER_TEMPLATE.format(context=context_str, question=query)
                models_to_try = list(
                    dict.fromkeys([self.model_name, "openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile"])
                )
                for model_candidate in models_to_try:
                    try:
                        completion = client.chat.completions.create(
                            model=model_candidate,
                            messages=[
                                {"role": "system", "content": GROUNDED_QA_SYSTEM_PROMPT},
                                {"role": "user", "content": prompt},
                            ],
                            temperature=self.temperature,
                            max_tokens=self.max_tokens,
                        )
                        raw_answer = (completion.choices[0].message.content or "").strip()
                        if raw_answer:
                            break
                    except Exception:
                        continue
            except Exception:
                raw_answer = ""

        if raw_answer:
            validation = self.validate_citations(raw_answer, citations)
            if validation["is_refusal"]:
                return {
                    "query": query,
                    "found": False,
                    "answer": NO_MATCH_REFUSAL_MESSAGE,
                    "citations": [],
                    "cited_sources": [],
                    "invalid_citations": validation["invalid_citations"],
                    "evidence_status": "insufficient",
                    "chunks": [],
                }
            return {
                "query": query,
                "found": True,
                "answer": validation["answer"],
                "citations": citations,
                "cited_sources": validation["cited_sources"],
                "invalid_citations": validation["invalid_citations"],
                "evidence_status": "retrieval_backed",
                "chunks": valid_chunks,
            }

        # Fallback synthesis using grounded extracted context with source_file + page_number
        top_c = citations[0]
        top_source = top_c.get("source_file") or top_c.get("document_id")
        excerpt = (valid_chunks[0].get("text") or valid_chunks[0].get("content", ""))[:350].strip()
        cited_strs = [
            f"[{c.get('source_file') or c.get('document_id')}, Page {c.get('page_number', 1)}]"
            for c in citations[:3]
        ]
        sources_text = ", ".join(dict.fromkeys(cited_strs))
        answer_text = (
            f"According to [{top_source}, Page {top_c['page_number']}]: {excerpt}\n\n"
            f"Sources cited: {sources_text}."
        )

        return {
            "query": query,
            "found": True,
            "answer": answer_text,
            "citations": citations,
            "cited_sources": citations[:3],
            "invalid_citations": [],
            "evidence_status": "retrieval_backed",
            "chunks": valid_chunks,
        }


def answer_policy_question(query: str, top_k: Optional[int] = None) -> Dict[str, Any]:
    qa = GroundedPolicyQA()
    return qa.answer_question(query, top_k=top_k)
