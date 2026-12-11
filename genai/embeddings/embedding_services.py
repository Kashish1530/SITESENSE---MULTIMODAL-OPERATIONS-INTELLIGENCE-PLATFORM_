
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import SentenceTransformer


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = str(PROJECT_ROOT / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.config.settings import get_settings as _get_settings

_SETTINGS = _get_settings()

INPUT_FILE = PROJECT_ROOT / "data" / "extracted" / "chunks.json"

OUTPUT_FILE = PROJECT_ROOT / "data" / "extracted" / "embeddings.json"

MODEL_NAME = _SETTINGS.EMBEDDING_MODEL

BATCH_SIZE = _SETTINGS.EMBEDDING_BATCH_SIZE

EXPECTED_DIMENSION = _SETTINGS.EMBEDDING_DIMENSION


# --------------------------------------------------
# DEVICE CONFIGURATION
# --------------------------------------------------

def get_device():
    """
    Select GPU when CUDA is available and has compatible kernels.
    Otherwise use CPU.
    """

    if torch.cuda.is_available():
        try:
            # Verify actual kernel execution (e.g., older GPUs like sm_61 lack kernels in newer torch builds).
            probe_w = torch.zeros((1, 1), device="cuda")
            probe_idx = torch.tensor([0], device="cuda")
            _ = torch.nn.functional.embedding(probe_idx, probe_w)
            return "cuda"
        except Exception as exc:
            print(f"CUDA unavailable/incompatible ({exc}); falling back to CPU.")

    return "cpu"


# --------------------------------------------------
# LOAD EMBEDDING MODEL
# --------------------------------------------------

def load_embedding_model(model_name: str | None = None):

    device = get_device()
    resolved_model = model_name or _get_settings().EMBEDDING_MODEL

    print(f"Loading model: {resolved_model}")
    print(f"Using device: {device}")

    model = SentenceTransformer(
        resolved_model,
        device=device
    )

    print("Embedding model loaded successfully.")

    return model


# --------------------------------------------------
# LOAD CHUNKS
# --------------------------------------------------

def load_chunks():

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"Chunk file not found: {INPUT_FILE}"
        )

    with INPUT_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    chunks = data.get("chunks", [])

    if not chunks:
        raise ValueError("No chunks found in input file.")

    for chunk in chunks:

        if not chunk.get("text", "").strip():
            raise ValueError(
                f"Empty text found in chunk: {chunk.get('chunk_id')}"
            )

    print(f"Loaded {len(chunks)} chunks.")

    return chunks


# --------------------------------------------------
# GENERATE EMBEDDINGS
# --------------------------------------------------

def generate_embeddings(model, chunks):

    texts = [
        chunk["text"]
        for chunk in chunks
    ]

    print("\nGenerating embeddings...")

    try:
        vectors = model.encode(
            texts,
            batch_size=BATCH_SIZE,
            show_progress_bar=True,
            convert_to_numpy=True,
            normalize_embeddings=True
        )
    except Exception as exc:
        if "cuda" in str(exc).lower() or "kernel image" in str(exc).lower() or "accelerator" in type(exc).__name__.lower():
            print(f"CUDA embedding failed ({exc}); retrying on CPU.")
            model = model.to("cpu")
            vectors = model.encode(
                texts,
                batch_size=BATCH_SIZE,
                show_progress_bar=True,
                convert_to_numpy=True,
                normalize_embeddings=True
            )
        else:
            raise

    if vectors.shape[1] != EXPECTED_DIMENSION:
        raise ValueError(
            f"Expected {EXPECTED_DIMENSION} dimensions, "
            f"received {vectors.shape[1]}"
        )

    if not np.isfinite(vectors).all():
        raise ValueError("Non-finite embedding values detected.")

    print("Embedding generation completed.")

    return vectors


# --------------------------------------------------
# ATTACH EMBEDDINGS TO METADATA
# --------------------------------------------------

def build_embedding_records(chunks, vectors):

    records = []

    for chunk, vector in zip(chunks, vectors):

        record = {
            **chunk,
            "embedding": vector.astype(float).tolist()
        }

        records.append(record)

    return records


# --------------------------------------------------
# SAVE EMBEDDINGS
# --------------------------------------------------

def save_embeddings(records):

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output_data = {

        "model_name": MODEL_NAME,

        "embedding_dimension": EXPECTED_DIMENSION,

        "normalized": True,

        "total_embeddings": len(records),

        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "embeddings": records

    }

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:

        json.dump(
            output_data,
            file,
            ensure_ascii=False
        )

    print(f"\nEmbeddings saved to: {OUTPUT_FILE}")


# --------------------------------------------------
# MAIN PIPELINE
# --------------------------------------------------

def run_embedding_pipeline():

    print("=" * 55)
    print("SITESENSE EMBEDDING GENERATION")
    print("=" * 55)

    chunks = load_chunks()

    model = load_embedding_model()

    vectors = generate_embeddings(
        model,
        chunks
    )

    records = build_embedding_records(
        chunks,
        vectors
    )

    save_embeddings(records)

    # Validate embedding dimensions and normalization
    first_vector = vectors[0]

    vector_norm = np.linalg.norm(first_vector)

    print("\n" + "=" * 55)
    print("EMBEDDING SUMMARY")
    print("=" * 55)

    print(f"Model             : {MODEL_NAME}")
    print(f"Total embeddings  : {len(records)}")
    print(f"Vector dimensions : {vectors.shape[1]}")
    print(f"First vector size : {len(first_vector)}")
    print(f"First vector norm : {vector_norm:.4f}")
    print(f"Output file       : {OUTPUT_FILE}")

    print("\nEmbedding pipeline completed successfully.")


if __name__ == "__main__":
    run_embedding_pipeline()
