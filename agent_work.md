# agent_work.md

Working notes and continuation log for **SiteSense M7 — Evaluation & Observability**.
Last updated: 2026-12-08.

This file is the handoff point. Read this first when resuming.

---

## 1. Ground rules in force

- Repository: `C:\Users\HSM\Desktop\shubham-intigration`
- Work only inside this repository.
- **No Git operations** have been performed (no checkout, branch, stage, commit, push, reset, stash).
- Do not run tests with persistent side effects against live Neon. Backend tests use the isolated SQLite database from `backend/tests/conftest.py`.
- Do not modify golden datasets just to make tests pass.
- Do not invent metrics: unavailable values must stay `null` / `unavailable`.
- The user approved implementation with `[APPROVE]`; work is paused by request.

---

## 2. Audit findings (re-verified against current source)

| # | Finding | Current state |
|---|---|---|
| 1 | `eval_router.py` reads `tc["question"]`; A11 lacked it | **STALE** — A11 now has `question`. Direct indexing risk still existed; replaced by validated harness. |
| 2 | Basic records inserted into Neon `agent_runs` | **CONFIRMED** in `agentic/core.py::log_agent_run_to_neon` (raw psycopg2). |
| 3 | `AgentRun` does not map tokens/cost/latency | **CONFIRMED** before this work; tokens/cost/latency were transient/derived properties. |
| 4 | Some metrics transient/estimated | **CONFIRMED** (hardcoded 25/35/65 tokens and `0.0001` cost in blocked/greeting/offline paths; flat `$0.003/1k` cost estimate). |
| 5 | `AgentToolCall` never inserted from `core.py` | **PARTIALLY CONFIRMED** — none in `core.py`; `chat_service.py` did insert them (always success, no latency, no ordering). |
| 6 | No agent-run API endpoint | **CONFIRMED** before this work. |
| 7 | Sidebar has Agent Trace Viewer but no viewer | **CONFIRMED** before this work (admin nav item → “coming soon”). |
| 8 | Health exposes DB connectivity/latency | **CONFIRMED**. |
| 9 | Admin has platform overview metrics | **CONFIRMED** (`GET /admin/stats`), no agent metrics. |
| 10 | M7 readiness | **NOT READY** — only correlation-ID/timing/logging middleware existed. |

**New finding:** two writers persisted the same chat turn (`core.py` raw Neon insert + `chat_service.py` ORM insert) → duplicate run records.

---

## 3. What has been implemented

### M7.1 — Evaluation reliability

New files:
- `evals/__init__.py`
- `evals/harness.py` — `CaseOutcome`, `EvalReport`, `load_cases`, `validate_case`, `write_report`, `Timer`.
  - Statuses: `passed`, `failed`, `skipped`, `invalid`.
  - Accuracy denominator is explicit: `passed + failed`. `accuracy` is `None` when no case was evaluated (never 0/0).
- `evals/router_eval.py` — validated router benchmark, unknown labels → invalid, duplicate IDs → invalid, runner exceptions → failed (no crash), guardrail-aware.
- `evals/retrieval_eval.py` — recall@k, top-1, MRR, policy-match rate; only over valid evaluated cases.
- `evals/vision_eval.py` — dataset validation only. Explicitly reports mAP/FPS/latency as **unavailable** (the golden set has no ground-truth boxes or predictions).
- `evals/run_all.py` — CLI, writes JSON + Markdown to `reports/evals/`, exit codes 0/1/2.
  - Router defaults to deterministic offline heuristics; `--live` enables Groq.
  - Retrieval engine unavailable → no threshold attached (reported honestly, not as a quality failure).

Changed:
- `agentic/eval_router.py` — now a thin CLI wrapper around `evals.router_eval`; preserves `evaluate_query_router()` return value and assertion behaviour.

New tests:
- `backend/tests/test_evaluation_harness.py` (19 tests) — missing fields, empty dataset, invalid label, duplicate IDs, runner exception, threshold failure, retrieval denominator, vision duplicates/total mismatch, metric unavailability.

### M7.2 — Persistent execution metrics

Changed:
- `backend/app/models/agent_review.py`
  - `AgentRun` now maps real nullable columns: `route`, `total_tokens`, `prompt_tokens`, `completion_tokens`, `token_source`, `cost_usd`, `cost_source`, `latency_ms`, `error_code` (attribute names differ to keep the legacy `route`/`tokens`/`cost`/`latency` properties working).
  - `AgentToolCall` now maps `step_index` and `latency_ms`.
- `agentic/core.py`
  - Added `_cost_estimate()` and `_tool_status()`.
  - `run(..., persist_run=True)` threads through `_run`; backend chat passes `persist_run=False` so there is a single writer.
  - Tool trace entries now include `step`, `index`, `status` (`success`/`failure`/`blocked`), and measured `latency_ms`.
  - Result payload now includes `token_source` and `cost_source`.
- `backend/app/services/chat_service.py`
  - Passes `persist_run=False` to both agent invocations.
  - Persists route, tokens, token source, calculated cost (only when `cost_source == "calculated"`), cost source, measured latency, real status (`blocked` vs `completed`), and tool calls with `step_index`, status, and latency.

New:
- `backend/alembic/versions/d4f1a2b3c456_m7_agent_execution_metrics.py`
  - Additive and guarded via SQLAlchemy inspector.
  - Adds missing columns only; creates indexes `ix_agent_runs_route`, `ix_agent_runs_latency_ms`, `ix_agent_tool_calls_run_step`.
  - Downgrade removes only M7-owned columns (`token_source`, `cost_usd`, `cost_source`, `error_code`, `step_index`) and leaves shared/pre-existing columns intact (documented in the revision docstring).

### M7.3 — Trace persistence and APIs

New:
- `backend/app/schemas/agent_runs.py` — `AgentToolCallItem`, `AgentRunSummary`, `AgentRunDetail`, `AgentRunStats`.
- `backend/app/services/agent_run_service.py`
  - Role-scoped queries: admin/super_admin all; manager/supervisor all sites (matches `verify_site_access`); reviewer own + member-site runs; field/employee own only.
  - Out-of-scope reads raise 404 (no existence leak).
  - Recursive secret redaction + truncation for tool arguments/results.
  - Stats: percentiles only with ≥20 measured runs; cost only when calculated; nulls when unavailable.
- `backend/app/api/v1/endpoints/agent_runs.py`
  - `GET /api/v1/agent-runs`
  - `GET /api/v1/agent-runs/stats`
  - `GET /api/v1/agent-runs/{run_id}`
  - `GET /api/v1/agent-runs/{run_id}/tool-calls`
- Registered in `backend/app/api/v1/router.py`.
- `backend/tests/test_agent_runs_api.py` (20 tests) — auth, role scoping, 404 for other users, persistence across a fresh session, unavailable metrics as null, provider tokens, ordered + redacted tool calls, filters, pagination, stats RBAC and honesty, evaluation status.

Frontend:
- `frontend/src/api/agentRuns.ts` — typed API client reusing `apiFetch`.
- `frontend/src/components/agents/AgentTraceViewer.tsx` — list, status/route filters, pagination, detail panel, ordered tool calls, loading/empty/error/unauthorized states, honest “Unavailable” labels.
- `frontend/src/App.tsx` — wires the existing `Agent Trace Viewer` nav item to the viewer (no duplicate nav entry).
- `frontend/tests/components/AgentTraceViewer.test.tsx` (7 tests).

### M7.4 — Operational observability

- `GET /api/v1/agent-runs/stats` (M7.3 service) provides volume, success/failure/blocked counts, success rate, average latency, gated p50/p95, tokens, honest cost.
- Frontend stats strip in the viewer for admin/manager.
- `GET /api/v1/admin/evaluation-status` (manager+):
  - New schemas in `backend/app/schemas/admin.py`.
  - `AdminService.get_evaluation_status()` reads `reports/evals/summary.json` (override with `SITESENSE_EVAL_REPORT_DIR`); returns `available: false` with a note when absent/unreadable.
- Existing `/health` and `/admin/stats` were left backward compatible (not modified).

---

## 4. Test results

Backend (last full run, before the two newest test files were added):
- `pytest -q` → **244 passed, 3 skipped** (pre-existing `fitz` deprecation warning).

Additional focused runs:
- `tests/test_evaluation_harness.py` → 19 passed.
- `tests/test_agent_runs_api.py` → 20 passed.
- `tests/test_m7_migration.py` → 1 passed.
- `tests/test_agent_persistence.py` → 5 passed.
- `tests/test_models.py tests/test_api_v1.py` → 15 passed.

Frontend:
- `npm run test:run` → **344 passed across 36 files**.
- `npm run build` → succeeds (pre-existing >500 kB chunk-size warning only).

Evaluation CLI (`python -m evals.run_all`):
- Router: 11 passed / 1 failed → 91.7% (11/12), threshold PASS.
- Retrieval: unavailable (engine could not initialize) → no metrics claimed.
- Vision dataset: 8 passed / 1 failed → the golden class names differ from `config/classes.yaml` (hyphen/plural vs underscore/singular). Left as-is deliberately (do not edit golden data to force a pass).
- Reports written to `reports/evals/{router,retrieval,vision_dataset}.{json,md}` + `summary.json`.

---

## 5. Known issues / remaining work

1. **Neon schema not inspected.** The migration is guarded but the live Neon columns are still unverified. Need read-only `information_schema` access (or explicit approval to inspect) before applying anything to Neon. Do not run migrations against Neon.
2. **Alembic chain is pre-existing broken on SQLite** at revision `b7c9e2a41d63` (`create_foreign_key` unsupported). The M7 migration was verified in isolation instead (`backend/tests/test_m7_migration.py`).
3. **Router A08 fails offline** (`hybrid` expected, `policy` predicted). This is a real heuristic gap; the benchmark now reports it honestly. Do not edit the golden label to hide it. Optional future fix: improve the hybrid heuristic (policy + detection/evidence keywords).
4. **Cost remains unavailable** unless `SITESENSE_MODEL_COST_PER_1K_TOKENS` is configured. The legacy estimate is still returned by `core.py` for backward compatibility but is labelled `cost_source="unavailable"` and is not persisted/displayed as measured.
5. **Retrieval evaluation cannot run** without the retrieval engine/corpus. It is reported as unavailable, not skipped silently.
6. **Vision class-name mismatch** between `evals/golden_sets/vision_test_set.json` and `config/classes.yaml` is unresolved (needs a product decision, not a test edit).
7. **End-to-end viewer proof** against a real live execution (backend + auth + Neon) has not been performed; only API/service and component tests.
8. Full backend suite should be re-run once more to include the two newest test files in the total.
9. `frontend/src/api/client.ts` was intentionally left untouched; the new API module imports `apiFetch` from it.

---

## 6. How to resume

```powershell
# Backend tests (isolated SQLite)
cd backend
.\.venv\Scripts\python.exe -m pytest -q

# Evaluations (offline deterministic by default)
cd ..
.\backend\.venv\Scripts\python.exe -m evals.run_all --out-dir reports\evals

# Frontend
cd frontend
npm run test:run
npm run build
```

Suggested next steps, in order:
1. Re-run the full backend suite (confirm new total).
2. Obtain read-only Neon schema access; reconcile ORM ↔ Neon; finalize/apply the M7 migration only with explicit approval.
3. Perform one real end-to-end agent run and open it in Agent Trace Viewer.
4. Decide how to handle the vision class-name mismatch and the A08 router gap.
5. If cost metrics are required, provide a trusted pricing configuration.

---

## 7. Files created or changed (summary)

Created:
- `evals/__init__.py`, `evals/harness.py`, `evals/router_eval.py`, `evals/retrieval_eval.py`, `evals/vision_eval.py`, `evals/run_all.py`
- `backend/app/schemas/agent_runs.py`, `backend/app/services/agent_run_service.py`, `backend/app/api/v1/endpoints/agent_runs.py`
- `backend/alembic/versions/d4f1a2b3c456_m7_agent_execution_metrics.py`
- `frontend/src/api/agentRuns.ts`, `frontend/src/components/agents/AgentTraceViewer.tsx`
- `backend/tests/test_evaluation_harness.py`, `backend/tests/test_agent_runs_api.py`, `backend/tests/test_m7_migration.py`, `backend/tests/test_agent_persistence.py`, `frontend/tests/components/AgentTraceViewer.test.tsx`
- `agent_work.md` (this file)

Changed:
- `agentic/eval_router.py`, `agentic/core.py`
- `backend/app/models/agent_review.py`, `backend/app/services/chat_service.py`
- `backend/app/services/admin_service.py`, `backend/app/schemas/admin.py`, `backend/app/api/v1/endpoints/admin.py`, `backend/app/api/v1/router.py`
- `frontend/src/App.tsx`

Generated artifacts:
- `reports/evals/router.json`, `router.md`, `retrieval.json`, `retrieval.md`, `vision_dataset.json`, `vision_dataset.md`, `summary.json`
