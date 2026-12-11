# SiteSense Performance Report

_Generated from a read‑only probe against the live Neon Postgres database and the
production frontend bundle. No application code was changed for this report._

## Executive summary

The system is **not slow because of load or data volume** — it is slow because of
**network latency multiplied by query count**, plus a large single‑file frontend
bundle and cold‑start effects. Endpoint time ≈ `SQL queries × 260 ms`, because the
Neon database lives in **us‑east‑2 (Ohio)** while users are in India.

---

## 1. Stress load: data volumes are tiny

| Table | Rows |
|---|---|
| users | 10 |
| companies | 3 |
| sites | 6 |
| inspections | 4 |
| media | 6 |
| detections | 76 |
| policies | 15 |
| policy_chunks | 142 |
| findings | 11 |
| chat_sessions / chat_messages | 11 / 5 |
| audit_logs | 140 |
| subscription | 4 |

No table is large. Nothing is slow because of data size.

## 2. Database latency measurements

| Measurement | Result |
|---|---|
| `SELECT 1` on a warm connection | ~260 ms (steady) |
| `SELECT 1` on a fresh pool checkout | ~1,034 ms |
| First hit after Neon autosuspend (cold wake) | 1.2–1.7 s |

Every API request opens database sessions (auth + handler + tracing), so
connection checkout overhead is paid repeatedly.

## 3. Endpoint timing (server‑side, warm run)

| Endpoint | SQL queries | Server time |
|---|---|---|
| `/api/v1/subscriptions/plans` (no DB work) | ~0 | **2 ms** |
| `/api/v1/inspections` | 4 | 1,074 ms |
| `/api/v1/sites` | 4 | 1,045 ms |
| `/api/v1/admin/users` | 6 | 1,088 ms |
| `/api/v1/policies` | 6 | 1,561 ms |
| `/api/v1/health` | 7–8 | 1,034 ms |
| `/api/v1/subscriptions/current` | 13–14 | **2,601 ms** |

Key observations:

- The no‑DB endpoint takes 2 ms — the application code itself is fast.
- Endpoint time ≈ queries × 260 ms round‑trip. `/sites` (4 × 260 ≈ 1,040 ms)
  matches its measured 1,045 ms almost exactly.
- `/subscriptions/current` is the most expensive routine call (13–14 queries,
  including lazy‑loaded relationships) and runs on every login, window focus,
  and 20‑second poll while a company is subscription‑blocked.

## 4. Backend startup

Sequential startup schema checks measured against Neon:

| Step | Time |
|---|---|
| Media columns + multi‑site backfill | 24.8 s |
| Platform sync schema & seed | 11.6 s |
| Classification table check | 1.4 s |
| **Total blocking time** | **~38 s** |

These steps perform many sequential `information_schema` inspector queries, each
paying the ~260 ms round‑trip. They exceeded `start.py`'s original 45 s port‑wait
on cold starts. (They now run in a background thread, and the port‑wait is 180 s,
so the port opens in ~2 s; the checks still consume DB connections for ~40 s.)

## 5. Frontend first load

| Item | Value |
|---|---|
| Production JS bundle | **1.51 MB** single chunk (391 KB gzip) |
| Three.js (login background only) | Included in the initial bundle |
| Vite dev server first load | Transforms **2,205 modules** on demand |
| Post‑login API waterfall | Inspections, users, chat sessions, settings sync, platform config, subscription gate — page waits for the slowest (~2.6 s) |

## 6. Root causes, ranked

1. **Database distance × query count** — 260 ms round‑trip × 4–14 queries per
   endpoint. Dominates everything else.
2. **Neon autosuspend cold wakes** — 1–3 s penalty on the first hit after idle.
3. **Connection churn** — fresh checkout ≈ 1,034 ms vs 260 ms warm; multiple
   sessions per request multiply this (~774 ms overhead per checkout).
4. **Startup schema checks** — ~38 s of sequential inspector queries at boot.
5. **Frontend bundle** — 1.51 MB single chunk (incl. Three.js) parsed before the
   app is interactive; dev‑server module transforms on first load.
6. **Reload mode** — `DEBUG=True` runs uvicorn's file watcher; any file save
   restarts the backend.

Backend test performance for reference (local SQLite): subscription workflow
tests pass in 0.57–2.88 s each; frontend targeted suites (24 tests) pass in
~3.3 s. Test numbers are local and do not include Neon network latency.

## 7. Recommended upgrades and expected gains

| Upgrade | Before | After (estimated) | Improvement |
|---|---|---|---|
| Move Neon near users (e.g. Mumbai/Singapore; RTT 260 ms → 30–50 ms) | Endpoints 1.0–2.6 s | ~150–500 ms | **~5–8× on every API call** |
| Disable Neon autosuspend (or keep‑warm ping) | +1.2–1.7 s first hit after idle | Wake‑up eliminated | **−1 to −3 s per cold first load** |
| Local Docker Postgres for development | Endpoints 1.0–2.6 s; startup checks 38 s | ~10–30 ms; <1 s | ~50–100× in dev |
| Production frontend build instead of Vite dev server | Seconds of on‑demand transforms | Pre‑built, gzipped assets | −3 to −10 s first load (cold dev cache) |
| `DEBUG=False` (no reloader) | Watcher process; restarts on save | Single process | ~20–30% faster, stabler startup |
| `DB_POOL_PRE_PING=False` (only with autosuspend off) | Extra ping per checkout (~260 ms) | One less round‑trip per session | ~5–15% per request |
| Neon compute 0.25 → 1 CU | — | — | ~0% now (tiny data); helps only under concurrent load |
| Code‑splitting / lazy‑load Three.js & routes *(future code change)* | 1.51 MB initial JS | ~35–45% smaller initial load | Faster first paint/interactive |

### Combined Tier‑1 effect (configuration only, no code changes)
- First load after idle: ~8–20 s → **~1–2 s**
- Warm API responses: 1.0–2.6 s → **0.15–0.5 s**
- Backend startup port‑open: ~2 s (already achieved); background checks 38 s → ~5 s after region move

## 8. How to verify improvements

- Browser **Network tab** waterfall: separate DNS/TLS, waiting‑for‑response
  (backend/DB), and download (bundle) time.
- Re‑run the `SELECT 1` latency check after any region move.
- Compare before/after on the endpoints in Section 3, cold (after idle) and warm.
- Neon console: query latency and compute‑suspend status.

---

_Conclusion: the fix is primarily geographic and configurational — move the
database near the users, stop it sleeping, serve the production frontend, and
stop running the dev reloader. Code‑level wins (query reduction on
`/subscriptions/current`, bundle splitting, pagination) come second._

## 9. Update — Neon moved to Singapore (measured, side‑by‑side)

The same read‑only probe was re‑run after moving the Neon project from
us‑east‑2 (Ohio) to Singapore. No application code was changed.

### 9.1 Database latency, side‑by‑side

| Measurement | Ohio (before) | Singapore (after) | Change |
|---|---|---|---|
| `SELECT 1`, warm connection | 260 ms | **71 ms** | **3.7× faster (−73%)** |
| `SELECT 1`, fresh pool checkout | 1,034 ms | **287 ms** | **3.6× faster (−72%)** |

### 9.2 Endpoint server times (warm run), side‑by‑side

| Endpoint | Ohio (before) | Singapore (after) | Improvement |
|---|---|---|---|
| `/api/v1/health` | 1,034 ms | **294 ms** | 3.5× |
| `/api/v1/subscriptions/current` | 2,601 ms | **771 ms** | 3.4× |
| `/api/v1/admin/users` | 1,088 ms | **324 ms** | 3.4× |
| `/api/v1/sites` | 1,045 ms | **289 ms** | 3.6× |
| `/api/v1/inspections` | 1,074 ms | **299 ms** | 3.6× |
| `/api/v1/policies` | 1,561 ms | **309 ms** | 5.1× |
| `/api/v1/subscriptions/plans` (no DB work) | 2 ms | 2 ms | unchanged |

### 9.3 Backend startup schema checks, side‑by‑side

| Step | Ohio (before) | Singapore (after) | Improvement |
|---|---|---|---|
| Media columns + multi‑site backfill | 24.8 s | **4.6 s** | 5.4× |
| Classification table check | 1.4 s | **0.3 s** | 4.7× |
| Platform sync schema & seed | 11.6 s | **2.6 s** | 4.5× |
| Policy admin‑name column (new step) | — | 1.0 s | — |
| **Total** | **~37.8 s** | **~8.5 s** | **~4.4× faster (−78%)** |

### 9.4 Caveats

- The Singapore database holds a different/fresher dataset (different probe
  user; sites/inspections/policies returned empty lists for that user), so
  list‑endpoint comparisons are based on identical query counts rather than
  identical payloads. `/policies` also benefited from the merged
  single‑query listing.
- Cold wake after idle was not re‑tested; if Neon autosuspend is still
  enabled, the first hit after a long idle can still spike. Disable
  autosuspend in the Neon console (or keep‑warm ping) to remove it.
- Warm `SELECT 1` at 71 ms is still far above a local DB (<1 ms); remaining
  wins are fewer queries per endpoint (notably `/subscriptions/current`),
  production frontend serving, and bundle splitting.
