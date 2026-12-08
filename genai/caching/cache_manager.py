"""
SITESENSE - Semantic & Exact Request Cache Manager (Feature 3.10)
Caches identical and semantically similar policy questions and re-processed
identical document extraction/embedding requests. Eliminates redundant LLM &
embedding calls, cutting cost and latency while reporting before/after figures.
"""

import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np

_BACKEND_DIR = str(Path(__file__).resolve().parents[2] / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings

# Cache storage directory
CACHE_DIR = Path("storage/cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _default_embed_query(text: str) -> Optional[List[float]]:
    """Compute a normalized 384-d query embedding lazily when pgvector_search is loaded or in live runtime."""
    if not text or not text.strip():
        return None
    # Avoid cold-loading PyTorch/HuggingFace inside isolated pytest runs unless already loaded
    if os.getenv("PYTEST_CURRENT_TEST") and "genai.retrieval.pgvector_search" not in sys.modules:
        return None
    try:
        from genai.retrieval.pgvector_search import generate_query_embedding

        return generate_query_embedding(text)
    except Exception:
        return None


class SemanticCacheManager:
    """Thread-safe exact, semantic similarity, and identical-document cache for SiteSense."""

    def __init__(
        self,
        semantic_threshold: Optional[float] = None,
        embed_fn: Optional[Callable[[str], Optional[List[float]]]] = None,
    ):
        self.semantic_threshold = (
            _get_settings().SEMANTIC_CACHE_THRESHOLD
            if semantic_threshold is None
            else float(semantic_threshold)
        )
        self.embed_fn = embed_fn or _default_embed_query
        self._lock = threading.RLock()
        self.exact_cache: Dict[str, Dict[str, Any]] = {}
        self.semantic_entries: List[Dict[str, Any]] = []
        self.document_cache: Dict[str, Dict[str, Any]] = {}

        # Telemetry metrics
        self.total_requests = 0
        self.cache_hits = 0
        self.cache_misses = 0
        self.exact_hits = 0
        self.semantic_hits = 0
        self.document_hits = 0
        self.total_cost_without_cache = 0.0
        self.total_cost_with_cache = 0.0
        self.total_latency_without_cache = 0.0
        self.total_latency_with_cache = 0.0

    def _hash_key(self, text: str, scope: str = "") -> str:
        material = f"{scope}\x1f{text.strip().lower()}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    @staticmethod
    def hash_document_content(content: str) -> str:
        """Return deterministic SHA-256 digest of normalized document text or payload."""
        normalized = " ".join((content or "").split())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def embed_text(self, text: str) -> Optional[List[float]]:
        """Safely compute an embedding vector for semantic cache lookup."""
        try:
            return self.embed_fn(text)
        except Exception:
            return None

    def get(
        self,
        query: str,
        query_embedding: Optional[List[float]] = None,
<<<<<<< HEAD
=======
        scope: str = "",
>>>>>>> origin/divyani_updatedcode
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        """
        Attempts retrieval from cache:
        1. Exact hash match (O(1))
        2. Semantic similarity match (Cosine similarity >= threshold)
        """
<<<<<<< HEAD
        key = self._hash_key(query)
        with self._lock:
            self.total_requests += 1

            # 1. Exact match check
            if key in self.exact_cache:
=======
        self.total_requests += 1
        key = self._hash_key(query, scope)

        # 1. Exact match check
        if key in self.exact_cache:
            self.cache_hits += 1
            hit = self.exact_cache[key]
            self.total_cost_without_cache += hit["cost"]
            self.total_cost_with_cache += 0.0 # Zero cost on cache hit
            self.total_latency_without_cache += hit["latency"]
            self.total_latency_with_cache += 0.001
            return True, hit["data"], "exact_match"

        # 2. Semantic similarity check (if embedding provided)
        if query_embedding and self.semantic_entries:
            q_vec = np.array(query_embedding, dtype=np.float32)
            norm_q = np.linalg.norm(q_vec)

            best_sim = -1.0
            best_entry = None

            for entry in self.semantic_entries:
                if entry.get("scope", "") != scope:
                    continue
                c_vec = entry["embedding"]
                sim = float(np.dot(q_vec, c_vec) / (norm_q * entry["norm"]))
                if sim > best_sim:
                    best_sim = sim
                    best_entry = entry

            if best_sim >= self.semantic_threshold and best_entry:
>>>>>>> origin/divyani_updatedcode
                self.cache_hits += 1
                self.exact_hits += 1
                hit = self.exact_cache[key]
                self.total_cost_without_cache += hit["cost"]
                self.total_cost_with_cache += 0.0
                self.total_latency_without_cache += hit["latency"]
                self.total_latency_with_cache += 0.001
                return True, copy.deepcopy(hit["data"]), "exact_match"

            # 2. Semantic similarity check (if embedding provided)
            if query_embedding and self.semantic_entries:
                q_vec = np.array(query_embedding, dtype=np.float32)
                norm_q = float(np.linalg.norm(q_vec))

                if norm_q > 0.0:
                    best_sim = -1.0
                    best_entry = None

                    for entry in self.semantic_entries:
                        c_vec = entry["embedding"]
                        sim = float(np.dot(q_vec, c_vec) / (norm_q * entry["norm"]))
                        if sim > best_sim:
                            best_sim = sim
                            best_entry = entry

                    if best_sim >= self.semantic_threshold and best_entry:
                        self.cache_hits += 1
                        self.semantic_hits += 1
                        self.total_cost_without_cache += best_entry["cost"]
                        self.total_cost_with_cache += 0.0
                        self.total_latency_without_cache += best_entry["latency"]
                        self.total_latency_with_cache += 0.002
                        return True, copy.deepcopy(best_entry["data"]), f"semantic_match (similarity: {best_sim:.3f})"

            self.cache_misses += 1
            return False, None, "miss"

    def put(
        self,
        query: str,
        data: Dict[str, Any],
        cost: float = 0.02,
        latency: float = 1.5,
        query_embedding: Optional[List[float]] = None,
        scope: str = "",
    ) -> None:
        """Stores result in exact cache and (when embedding available) semantic cache."""
        key = self._hash_key(query, scope)
        with self._lock:
            entry = {
                "query": query,
                "scope": scope,
                "data": copy.deepcopy(data),
                "cost": float(cost),
                "latency": float(latency),
                "timestamp": time.time(),
            }
            self.exact_cache[key] = entry
            self.total_cost_without_cache += float(cost)
            self.total_cost_with_cache += float(cost)
            self.total_latency_without_cache += float(latency)
            self.total_latency_with_cache += float(latency)

            if query_embedding:
                vec = np.array(query_embedding, dtype=np.float32)
                norm = float(np.linalg.norm(vec))
                if norm > 0.0:
                    self.semantic_entries.append({
                        "query": query,
                        "scope": scope,
                        "embedding": vec,
                        "norm": norm,
                        "data": copy.deepcopy(data),
                        "cost": float(cost),
                        "latency": float(latency),
                    })

    def get_document(self, doc_key: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Look up a previously processed document result by SHA-256 key."""
        with self._lock:
            self.total_requests += 1
            entry = self.document_cache.get(doc_key)
            if entry is not None:
                self.cache_hits += 1
                self.document_hits += 1
                self.total_cost_without_cache += entry["cost"]
                self.total_cost_with_cache += 0.0
                self.total_latency_without_cache += entry["latency"]
                self.total_latency_with_cache += 0.001
                return True, copy.deepcopy(entry["data"])

            self.cache_misses += 1
            return False, None

    def put_document(
        self,
        doc_key: str,
        data: Dict[str, Any],
        cost: float = 0.015,
        latency: float = 1.0,
    ) -> None:
        """Store processed document extraction/embedding output for duplicate re-processing."""
        with self._lock:
            self.document_cache[doc_key] = {
                "data": copy.deepcopy(data),
                "cost": float(cost),
                "latency": float(latency),
                "timestamp": time.time(),
            }
            self.total_cost_without_cache += float(cost)
            self.total_cost_with_cache += float(cost)
            self.total_latency_without_cache += float(latency)
            self.total_latency_with_cache += float(latency)

    def clear(self) -> None:
        """Clear cached entries (preserving cumulative telemetry or resetting cleanly)."""
        with self._lock:
            self.exact_cache.clear()
            self.semantic_entries.clear()
            self.document_cache.clear()

    def get_metrics_report(self) -> Dict[str, Any]:
        """Calculates cost and latency savings percentage with before/after figures."""
        with self._lock:
            hit_rate = (self.cache_hits / self.total_requests * 100.0) if self.total_requests > 0 else 0.0

            if self.total_cost_without_cache > 0:
                cost_reduction = (
                    (self.total_cost_without_cache - self.total_cost_with_cache)
                    / self.total_cost_without_cache
                    * 100.0
                )
            else:
                cost_reduction = 0.0

            if self.total_latency_without_cache > 0:
                latency_reduction = (
                    (self.total_latency_without_cache - self.total_latency_with_cache)
                    / self.total_latency_without_cache
                    * 100.0
                )
            else:
                latency_reduction = 0.0

            return {
                "total_requests": self.total_requests,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "exact_hits": self.exact_hits,
                "semantic_hits": self.semantic_hits,
                "document_hits": self.document_hits,
                "hit_rate_percentage": round(hit_rate, 2),
                "cost_without_cache_usd": round(self.total_cost_without_cache, 4),
                "cost_with_cache_usd": round(self.total_cost_with_cache, 4),
                "measured_cost_reduction_percentage": round(cost_reduction, 2),
                "latency_without_cache_sec": round(self.total_latency_without_cache, 3),
                "latency_with_cache_sec": round(self.total_latency_with_cache, 3),
                "measured_latency_reduction_percentage": round(latency_reduction, 2),
                "semantic_threshold": self.semantic_threshold,
            }


cache_manager = SemanticCacheManager()
