"""AI layer package.

Consolidates the project's AI code under `backend/app/ai/`:

- `app.ai.agentic`    -> repo-root `agentic/` (agent loop, tools, memory, guardrails)
- `app.ai.genai`      -> repo-root `genai/` (ingestion, embeddings, retrieval, QA)
- `app.ai.ocr_module` -> repo-root `src/ocr_module/` (OCR engine)

Each subpackage is a shim that re-exports the real top-level package, so
existing imports (`agentic.*`, `genai.*`, `ocr_module.*`) keep working
unchanged. (Pick one import style per feature: the same submodule loaded
via both `agentic.*` and `app.ai.agentic.*` becomes two instances.)
The real code stays in
place because it derives repo paths from `Path(__file__).parents[N]`;
physically moving it would require adjusting ~50 depth-sensitive path
computations. New code should import via `app.ai.*`.
"""
