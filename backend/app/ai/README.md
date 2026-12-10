# `backend/app/ai` — consolidated AI layer (Tier 1)

This package is the canonical home for SiteSense AI code inside the backend.
The real implementations still live at the repo root (see table); the
subpackages here are shims that alias the top-level packages (the package
objects are identical). Note: a submodule imported via *both* styles
(`agentic.core` vs `app.ai.agentic.core`) loads as two module instances —
pick one style per feature. All existing code uses the top-level style,
which is unchanged:

| Import | Real location |
|---|---|
| `app.ai.agentic` (alias of `agentic`) | `<repo>/agentic/` — agent loop, tools, memory, guardrails, routing |
| `app.ai.genai` (alias of `genai`) | `<repo>/genai/` — ingestion, embeddings, retrieval, QA, extraction, caching, prompts |
| `app.ai.ocr_module` (alias of `ocr_module`) | `<repo>/src/ocr_module/` — OCR engine + site intelligence |

## Why shim instead of physically moving the code?

`agentic/` and `genai/` modules compute repo paths from
`Path(__file__).resolve().parents[N]` in ~50 places (e.g. `PROJECT_ROOT`,
`_BACKEND_DIR`, `.env` loading). Moving the files two levels deeper would
break every one of those computations. The shims give `backend/app/ai/` as
the single entry point today with zero behaviour change.

## Future physical move (when ready)

1. `git mv` the three packages under this directory.
2. Adjust every `parents[N]` / `parent.parent…` computation by the depth
   delta (+3 for `backend/app/ai/<pkg>/…`), verified per file.
3. Drop the shims, update remaining `agentic.*` / `genai.*` imports to
   `app.ai.*`, then run the full backend test suite + health check.

## Related Tier 0/1 notes

- `backend/requirements.txt` is the canonical dependency list for the app.
  The repo-root `requirements.txt` is retained only for training/legacy ML
  scripts.
- `legacy/` (one-off database_sql scripts + old vision detector) is archived
  at `_archive/legacy/`; `.bak`/`.backup` editor backups are archived at
  `_archive/bak-files/`. Nothing in the running app imports either.
- The former standalone `api_service.py` (Member-2 vision microservice,
  `/vision/*` endpoints) now lives at `backend/app/api/vision_microservice.py`,
  still standalone (not mounted in the main app) — mounting it is a separate,
  behaviour-changing step.
- `start.py` and `start_super_admin.py` intentionally remain separate entry
  points (company-admin login vs platform/super-admin login).
