# agent_work.md

Working notes and continuation log for **SiteSense M7 — Evaluation & Observability**.
Last updated: 2026-12-15.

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

### Re-run 2026-12-15 (tests only — no code or database changes)

Backend (`backend`, isolated SQLite via `backend/tests/conftest.py`, `.\.venv\Scripts\python.exe -m pytest -q`):
- **423 passed, 2 failed, 2 skipped** in 302.92s (this total now includes `test_agent_runs_api.py` and `test_m7_migration.py`).
- Failures (pre-existing, not M7):
  1. `tests/test_m3_1_policy_ingestion.py::test_m3_1_policy_ingest_scanned_pdf_stores_section_heading_and_search_returns_full_metadata` — `sqlite3.IntegrityError: FOREIGN KEY constraint failed` inserting the test admin `User` (`company_id` set, `site_id=None`) on `db.commit()`.
  2. `tests/test_period_reports.py::test_period_pdf_report_rbac_windows_and_combined_sections` — report download returned 404 ("Report file ... not found on storage disk") after a 201 generate; the generated PDF was not found under the test's storage path.
- Test side-effect artifacts created by the run (modified `genai/evaluation/extraction_benchmark_results.json`, untracked `reports/evals/router_report.{json,md}`, untracked annotated test image) were restored/removed; the working tree was left with only the pre-existing uncommitted frontend changes listed in §5.9.

Frontend (`frontend`, `npm run test:run`):
- Full run: **495 passed, 1 failed** (50/51 files) in 39.86s. The one failure was `ManagerDashboard > blocks ticket decisions for non-manager/non-admin roles without calling the API` — `TestTimeoutError` at the 5000ms default timeout.
- Isolated re-run of `ManagerDashboard.test.tsx` + `ChatPage.test.tsx` + `AgentTraceViewer.test.tsx`: **29 passed (3 files)** in 8.22s, including the uncommitted Chat-page Agent Trace header-button tests. The full-run ManagerDashboard failure is therefore treated as a load-related flake, not a deterministic failure (see §5.10).

Evaluation CLI (`python -m evals.run_all`, offline heuristics, output redirected to a temp directory so `reports/evals/` on disk was **not** overwritten; exit code 1):
- Router: **13 passed / 0 failed → 100.0% (13/13), threshold PASS**. A08 now passes (the on-disk `reports/evals/` reports from 2026-12-08 are stale).
- Retrieval: **now runs** (engine initialized; BM25 indexed 155 chunks) but **0 passed / 14 failed / 1 invalid**, recall@k/top-1/MRR/policy-match all `0.0`, threshold (recall@k ≥ 60) FAIL. Every evaluated case recorded `actual=[]` ("expected clause not found in top-k", e.g. expected `clause w6.1`) despite the engine returning top-5 results in its logs — a clause-id/metadata mapping mismatch to investigate, not an engine-init failure. Q15 is `invalid` (golden case missing `expected_clause_id`).
- Vision dataset: 8 passed / 1 failed (unchanged class-name mismatch; mAP/FPS/latency still unavailable).

### Fix verification 2026-12-15 (§5.3–§5.6, §5.10, §5.11 — code/config/test/report only, no database schema changes)

- Backend full suite: **429 passed, 2 skipped, 0 failed** (284.52s), including 4 new tests (retrieval source-match, refusal-skip, vision canonical names, cost-unavailable).
- Frontend full suite: **496 passed, 51/51 files** (39.65s) with `testTimeout=15000`.
- Evaluations regenerated into `reports/evals/`: router **13/13 (100%, PASS)**, vision **9/9 (PASS)**, retrieval **0/14, 1 skipped (Q15 refusal), threshold FAIL** — honest corpus/golden mismatch (§5.5), exit code 1. Stale Dec-08 report files (`router/retrieval/vision_dataset.{json,md}`) removed; current files are `*_report.{json,md}` + `summary.json`.

Backend (previous full run, before the two newest test files were added):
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
3. ~~**Router A08 fails offline**~~ **Resolved 2026-12-15:** A08 passes (13/13, 100%) and `reports/evals/` was regenerated (`router_report.{json,md}`; stale Dec-08 `router.json/md` removed).
4. ~~**Cost remains unavailable unless configured**~~ **Resolved 2026-12-15 (code/config only, no DB schema change):** `AGENT_COST_PER_1K_TOKENS` now defaults to unset (`None`) in `backend/app/config/settings.py`; `agentic/core.py::resolve_token_cost_breakdown` returns `cost_usd=None, cost_source="unavailable"` when no provider cost and no explicitly configured rate are given (previously a hardcoded $0.003/1k default silently produced an estimate). A configured rate is labelled `estimated`; chat persistence passes the fresh configured rate and no longer masks `None` as `0.0`. `backend/.env.example` documents the opt-in. To enable cost figures, set a trusted rate in the deployment env.
5. **Retrieval harness fixed; threshold still FAILs on corpus/golden mismatch.** `evals/retrieval_eval.py` now (a) prefix-normalizes clause ids, (b) matches `expected_sources` (source_file + section_heading + page) since corpus hits carry no `clause_id`, (c) accepts `document_title` for policy matching, and (d) skips `should_refuse` cases instead of marking them invalid. Verified root cause of the remaining 0/14: **none of the 9 golden `expected_sources` PDFs exist in the indexed corpus** (155 chunks are SSR/MCF SOPs), so the engine cannot return them in top-5. Passing requires ingesting those PDFs (database data change — excluded by instruction) or a product decision to re-point the golden set at the ingested SOPs. Reported honestly in `reports/evals/retrieval_report.{json,md}` with real `actual` source identities.
6. ~~**Vision class-name mismatch**~~ **Resolved 2026-12-15:** `evals/vision_eval.py` now compares canonical class names via the existing alias map in `evals/harness.py` (`canonical_class_name`: `pallets→pallet`, `vehicle/truck→vehicle`, `safet--fire-extinguisher→fire_extinguisher`, hyphen→underscore). Golden set and `config/classes.yaml` untouched. Vision eval now 9/9.
7. **End-to-end viewer proof** against a real live execution (backend + auth + Neon) has not been performed; only API/service and component tests.
8. ~~Full backend suite should be re-run once more~~ **Done 2026-12-15:** 423 passed, 2 failed, 2 skipped (see §4). The 2 failures are new known issues (§5.10).
9. `frontend/src/api/client.ts` was intentionally left untouched; the new API module imports `apiFetch` from it.
10. ~~**Two backend test failures**~~ **Resolved 2026-12-15:** (a) `test_m3_1_policy_ingestion.py` now flushes the company before inserting the admin user (FK-safe under full-suite ordering); (b) `backend/app/services/report_service.py` reads `get_settings()` fresh when choosing the reports directory (both generate paths), so the write root always matches the download resolver's root even if the settings cache is reloaded. Both tests pass in isolation and in the full suite (429 passed, 0 failed).
11. ~~**Frontend `ManagerDashboard` timeout flake**~~ **Resolved 2026-12-15:** `frontend/vite.config.ts` sets `testTimeout`/`hookTimeout` to 15000ms. Full frontend suite: 496/496 passed.
12. **Frontend Agent Trace header-button WIP:** `frontend/src/App.tsx`, `frontend/src/components/chat/ChatPage.tsx`, `frontend/src/components/chat/AgentTracePanel.tsx`, `frontend/tests/components/ChatPage.test.tsx` — single header Agent Trace button in Intelligence Chat. Tests pass (full suite 496/496); left **uncommitted** per §1 ground rule (no Git operations) — ready for a commit decision.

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
1. ~~Re-run the full backend suite / investigate failures (§5.10) / retrieval mapping (§5.5)~~ Done 2026-12-15: backend 429 passed / 0 failed, frontend 496/496 (see §4).
2. Obtain read-only Neon schema access; reconcile ORM ↔ Neon; finalize/apply the M7 migration only with explicit approval.
3. Perform one real end-to-end agent run and open it in Agent Trace Viewer.
4. Retrieval threshold: decide whether to ingest the 9 golden policy PDFs into the corpus or re-point the golden set at the ingested SSR/MCF SOPs (product decision; not a harness fix).
5. If cost metrics are required, set `AGENT_COST_PER_1K_TOKENS` to a trusted rate in the deployment env (§5.4).
6. Decide whether to commit the Chat-page Agent Trace header-button WIP (§5.12) and the 2026-12-15 fix batch.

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
- `reports/evals/router_report.json`, `router_report.md`, `retrieval_report.json`, `retrieval_report.md`, `vision_dataset_report.json`, `vision_dataset_report.md`, `summary.json` (regenerated 2026-12-15; pre-Dec-15 `router/retrieval/vision_dataset.{json,md}` names removed)
