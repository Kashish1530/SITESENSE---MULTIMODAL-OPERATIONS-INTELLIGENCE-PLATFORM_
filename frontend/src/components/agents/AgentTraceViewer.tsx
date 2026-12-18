import { useCallback, useEffect, useState } from 'react'
import type { DemoUser } from '../../data/users'
import {
  getAgentRunApi,
  getAgentRunStatsApi,
  getAgentRunToolCallsApi,
  getAgentRunsApi,
  type AgentRunDetail,
  type AgentRunStats,
  type AgentRunSummary,
  type AgentToolCallItem,
} from '../../api/agentRuns'
import {
  getCostLatencyOverviewApi,
  getDriftMonitoringApi,
  type CostLatencyOverview,
  type DriftMonitoringOverview,
} from '../../api/observability'
import { useUiState } from '../../contexts/UiStateContext'
import ScreenState from '../common/ScreenState'

type AgentTraceViewerProps = {
  currentUser: DemoUser
  /** Run to open immediately (e.g. from a chat answer's trace panel). */
  initialRunId?: string | null
}

const STATUS_OPTIONS = ['all', 'completed', 'blocked', 'failed']
const ROUTE_OPTIONS = [
  'all',
  'policy',
  'vision',
  'database',
  'hybrid',
  'multimodal',
  'general',
  'blocked',
]
const PAGE_SIZE = 10

function statusClasses(status: string): string {
  switch ((status || '').toLowerCase()) {
    case 'completed':
    case 'success':
      return 'bg-emerald-50 text-emerald-700 ring-emerald-200'
    case 'blocked':
      return 'bg-amber-50 text-amber-700 ring-amber-200'
    case 'failed':
    case 'failure':
    case 'error':
      return 'bg-rose-50 text-rose-700 ring-rose-200'
    default:
      return 'bg-slate-100 text-slate-600 ring-slate-200'
  }
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString()
}

function formatNumber(value?: number | null, suffix = ''): string {
  if (value === null || value === undefined) return 'Unavailable'
  return `${value.toLocaleString()}${suffix}`
}

function errorStatus(err: unknown): number | undefined {
  return (err as { status?: number } | null)?.status
}

function errorText(err: unknown): string {
  if (err instanceof Error && err.message) return err.message
  return 'The agent trace service could not be reached.'
}

export default function AgentTraceViewer({ currentUser, initialRunId }: AgentTraceViewerProps) {
  const [runs, setRuns] = useState<AgentRunSummary[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [status, setStatus] = useState('all')
  const [route, setRoute] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [unauthorized, setUnauthorized] = useState(false)

  const [stats, setStats] = useState<AgentRunStats | null>(null)
  const [costLatency, setCostLatency] = useState<CostLatencyOverview | null>(null)
  const [driftReport, setDriftReport] = useState<DriftMonitoringOverview | null>(null)

  const [selectedRun, setSelectedRun] = useState<AgentRunDetail | null>(null)
  const [toolCalls, setToolCalls] = useState<AgentToolCallItem[]>([])
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)

  const loadRuns = useCallback(async () => {
    setLoading(true)
    setError(null)
    setUnauthorized(false)
    try {
      const page = await getAgentRunsApi({
        status: status === 'all' ? undefined : status,
        route: route === 'all' ? undefined : route,
        limit: PAGE_SIZE,
        offset,
      })
      setRuns(page.items)
      setTotal(page.total)
    } catch (err) {
      if (errorStatus(err) === 401 || errorStatus(err) === 403) {
        setUnauthorized(true)
      } else {
        setError(errorText(err))
      }
      setRuns([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [offset, route, status])

  useEffect(() => {
    void loadRuns()
  }, [loadRuns])

  useEffect(() => {
    if (currentUser.role !== 'admin' && currentUser.role !== 'manager') {
      return
    }
    let cancelled = false
    getAgentRunStatsApi(30)
      .then(value => {
        if (!cancelled) setStats(value)
      })
      .catch(() => {
        // Metrics are supplementary: an unavailable stats call must not break
        // the trace list. Errors are surfaced by the list itself when relevant.
        if (!cancelled) setStats(null)
      })
    if (typeof getCostLatencyOverviewApi === 'function') {
      Promise.resolve(getCostLatencyOverviewApi(30))
        .then(value => {
          if (!cancelled) setCostLatency(value)
        })
        .catch(() => {
          if (!cancelled) setCostLatency(null)
        })
    }
    if (typeof getDriftMonitoringApi === 'function') {
      Promise.resolve(getDriftMonitoringApi(30))
        .then(value => {
          if (!cancelled) setDriftReport(value)
        })
        .catch(() => {
          if (!cancelled) setDriftReport(null)
        })
    }
    return () => {
      cancelled = true
    }
  }, [currentUser.role])

  async function openRunById(runId: string) {
    setSelectedRun(null)
    setToolCalls([])
    setDetailError(null)
    setDetailLoading(true)
    try {
      const [detail, calls] = await Promise.all([
        getAgentRunApi(runId),
        getAgentRunToolCallsApi(runId),
      ])
      const orderedCalls = [...calls].sort((left, right) => {
        const a = left.step_index
        const b = right.step_index
        if (a === null || a === undefined) return b === null || b === undefined ? 0 : 1
        if (b === null || b === undefined) return -1
        return a - b
      })
      setSelectedRun(detail)
      setToolCalls(orderedCalls)
    } catch (err) {
      if (errorStatus(err) === 401 || errorStatus(err) === 403 || errorStatus(err) === 404) {
        setDetailError('You are not authorized to inspect this execution.')
      } else {
        setDetailError(errorText(err))
      }
    } finally {
      setDetailLoading(false)
    }
  }

  function openRun(run: AgentRunSummary) {
    void openRunById(run.id)
  }

  useEffect(() => {
    if (initialRunId) void openRunById(initialRunId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialRunId])

  function changeStatus(value: string) {
    setStatus(value)
    setOffset(0)
  }

  function changeRoute(value: string) {
    setRoute(value)
    setOffset(0)
  }

  const pageEnd = Math.min(offset + PAGE_SIZE, total)
  const { mode: uiStateMode, resetMode } = useUiState()

  if (uiStateMode !== 'normal') {
    return (
      <div className="space-y-5">
        <ScreenState
          kind={uiStateMode}
          title={
            uiStateMode === 'loading'
              ? 'Loading agent traces...'
              : uiStateMode === 'empty'
                ? 'No agent executions yet'
                : uiStateMode === 'no_results'
                  ? 'No agent runs match your filters'
                  : uiStateMode === 'service_unavailable'
                    ? 'Agent trace service unavailable'
                    : 'Agent trace permission denied'
          }
          description={
            uiStateMode === 'loading'
              ? 'Fetching persisted agent executions and tool-call traces.'
              : uiStateMode === 'empty'
                ? 'Agent runs will appear here after the first chat interaction.'
                : uiStateMode === 'no_results'
                  ? 'Try broadening the status or route filters.'
                  : uiStateMode === 'service_unavailable'
                    ? 'Unable to reach the agent trace service. Please retry.'
                    : 'Your role does not have permission to inspect agent traces.'
          }
          actionLabel={
            uiStateMode === 'service_unavailable' ? 'Retry' : 'Return to live view'
          }
          onAction={() => {
            resetMode()
            if (uiStateMode === 'service_unavailable') void loadRuns()
          }}
        />
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Agent Trace Viewer</h1>
          <p className="mt-1 text-sm text-slate-500">
            Persisted agent executions and their ordered tool-call traces.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadRuns()}
          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Refresh
        </button>
      </div>

      {stats && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Runs (30d)</p>
            <p className="mt-1 text-2xl font-semibold text-slate-900">{stats.total_runs}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Success rate</p>
            <p className="mt-1 text-2xl font-semibold text-slate-900">
              {stats.success_rate === null || stats.success_rate === undefined
                ? 'Unavailable'
                : `${Math.round(stats.success_rate * 100)}%`}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Avg latency</p>
            <p className="mt-1 text-2xl font-semibold text-slate-900">
              {formatNumber(stats.avg_latency_ms, ' ms')}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              p95: {stats.latency_percentiles_available ? formatNumber(stats.p95_latency_ms, ' ms') : 'needs 20+ runs'}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Tokens</p>
            <p className="mt-1 text-2xl font-semibold text-slate-900">
              {formatNumber(stats.tokens_total)}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Cost: {stats.cost_available ? formatNumber(stats.cost_total) : 'unavailable'}
            </p>
          </div>
        </div>
      )}

      {costLatency && (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Cost, Latency & 10x Projection</h2>
              <p className="text-xs text-slate-500">
                Daily spend, cost per inspection & question, monthly projection, and per-endpoint p50/p95 latency.
              </p>
            </div>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
              {costLatency.total_requests_traced} traced requests
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-[11px] font-medium uppercase text-slate-500">Cost / Agent Question</p>
              <p className="mt-1 text-lg font-semibold text-slate-900">
                ${costLatency.cost_per_agent_question_usd.toFixed(4)}
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-[11px] font-medium uppercase text-slate-500">Cost / Inspection</p>
              <p className="mt-1 text-lg font-semibold text-slate-900">
                ${costLatency.cost_per_inspection_usd.toFixed(4)}
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-[11px] font-medium uppercase text-slate-500">Projected Monthly</p>
              <p className="mt-1 text-lg font-semibold text-slate-900">
                ${costLatency.projection.projected_monthly_cost_usd.toFixed(2)}
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-[11px] font-medium uppercase text-slate-500">10x Monthly Projection</p>
              <p className="mt-1 text-lg font-semibold text-indigo-700">
                ${costLatency.projection.projected_monthly_cost_10x_usd.toFixed(2)}
              </p>
            </div>
          </div>
          {costLatency.endpoint_latencies.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-1.5 pr-3">Endpoint</th>
                    <th className="py-1.5 pr-3">Count</th>
                    <th className="py-1.5 pr-3">p50 (ms)</th>
                    <th className="py-1.5 pr-3">p95 (ms)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {costLatency.endpoint_latencies.slice(0, 6).map(ep => (
                    <tr key={`${ep.method}:${ep.path}`}>
                      <td className="py-1.5 pr-3 font-mono text-slate-800">{ep.method} {ep.path}</td>
                      <td className="py-1.5 pr-3 text-slate-600">{ep.request_count}</td>
                      <td className="py-1.5 pr-3 text-slate-700">{ep.p50_latency_ms.toFixed(1)}</td>
                      <td className="py-1.5 pr-3 font-medium text-slate-900">{ep.p95_latency_ms.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {driftReport && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Distribution & Drift Monitor</h2>
              <p className="text-xs text-slate-500">
                Tracks daily detection volume, confidence distribution, and refusal rate anomalies.
              </p>
            </div>
            <span
              className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                driftReport.anomalous_days_count > 0
                  ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                  : 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
              }`}
            >
              {driftReport.anomalous_days_count > 0
                ? `${driftReport.anomalous_days_count} anomalous day(s) flagged`
                : 'Distributions healthy'}
            </span>
          </div>
          {driftReport.anomalous_days.length > 0 && (
            <ul className="mt-3 space-y-1.5 text-xs text-rose-700">
              {driftReport.anomalous_days.map(day => (
                <li key={day.date} className="rounded-lg bg-rose-50 px-3 py-2">
                  <span className="font-semibold">{day.date}:</span> {day.anomaly_reasons.join('; ')}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-3">
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Status
          <select
            aria-label="Filter by status"
            value={status}
            onChange={event => changeStatus(event.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {STATUS_OPTIONS.map(option => (
              <option key={option} value={option}>
                {option === 'all' ? 'All statuses' : option}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          Route
          <select
            aria-label="Filter by route"
            value={route}
            onChange={event => changeRoute(event.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {ROUTE_OPTIONS.map(option => (
              <option key={option} value={option}>
                {option === 'all' ? 'All routes' : option}
              </option>
            ))}
          </select>
        </label>
        <span className="ml-auto text-sm text-slate-500">
          {total === 0 ? 'No runs' : `${offset + 1}–${pageEnd} of ${total}`}
        </span>
      </div>

      {loading && (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading agent executions…
        </div>
      )}

      {!loading && unauthorized && (
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-800">
          You are not authorized to view agent executions.
        </div>
      )}

      {!loading && !unauthorized && error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
          <p className="font-medium">Could not load agent executions.</p>
          <p className="mt-1">{error}</p>
          <button
            type="button"
            onClick={() => void loadRuns()}
            className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-1.5 font-medium text-rose-700"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && !unauthorized && !error && runs.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <p className="text-sm font-medium text-slate-700">No agent executions found</p>
          <p className="mt-1 text-sm text-slate-500">
            Runs appear here after the agent handles a chat request.
          </p>
        </div>
      )}

      {!loading && !unauthorized && !error && runs.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="min-w-full divide-y divide-slate-200 text-xs sm:text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-3 font-medium sm:px-4">Started</th>
                <th className="px-3 py-3 font-medium sm:px-4">Status</th>
                <th className="hidden px-3 py-3 font-medium sm:table-cell sm:px-4">Route</th>
                <th className="hidden px-3 py-3 font-medium lg:table-cell sm:px-4">User</th>
                <th className="hidden px-3 py-3 font-medium lg:table-cell sm:px-4">Site</th>
                <th className="hidden px-3 py-3 font-medium md:table-cell sm:px-4">Latency</th>
                <th className="hidden px-3 py-3 font-medium md:table-cell sm:px-4">Tokens</th>
                <th className="px-3 py-3 font-medium sm:px-4">Tools</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.map(run => (
                <tr
                  key={run.id}
                  onClick={() => void openRun(run)}
                  className="cursor-pointer hover:bg-slate-50"
                >
                  <td className="px-3 py-3 text-slate-700 sm:px-4">{formatDate(run.started_at)}</td>
                  <td className="px-3 py-3 sm:px-4">
                    <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${statusClasses(run.status)}`}>
                      {run.status}
                    </span>
                  </td>
                  <td className="hidden px-3 py-3 text-slate-600 sm:table-cell sm:px-4">{run.route || '—'}</td>
                  <td className="hidden px-3 py-3 text-slate-600 lg:table-cell sm:px-4">{run.user_name || run.user_id || '—'}</td>
                  <td className="hidden px-3 py-3 text-slate-600 lg:table-cell sm:px-4">{run.site_name || '—'}</td>
                  <td className="hidden px-3 py-3 whitespace-nowrap text-slate-600 md:table-cell sm:px-4">{formatNumber(run.latency_ms, ' ms')}</td>
                  <td className="hidden px-3 py-3 text-slate-600 md:table-cell sm:px-4">{formatNumber(run.total_tokens)}</td>
                  <td className="px-3 py-3 text-slate-600 sm:px-4">{run.tool_call_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!loading && !unauthorized && !error && total > 0 && (
        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}

      {(detailLoading || selectedRun || detailError) && (
        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="text-lg font-semibold text-slate-900">Execution detail</h2>
          {detailLoading && <p className="mt-2 text-sm text-slate-500">Loading trace…</p>}
          {detailError && !detailLoading && (
            <p role="alert" className="mt-2 text-sm text-rose-700">
              {detailError}
            </p>
          )}
          {selectedRun && !detailLoading && (
            <div className="mt-3 space-y-4">
              <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">Run</dt>
                  <dd className="break-all font-mono text-xs text-slate-700">{selectedRun.id}</dd>
                </div>
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">Status</dt>
                  <dd className="text-slate-700">{selectedRun.status}</dd>
                </div>
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">Latency</dt>
                  <dd className="text-slate-700">{formatNumber(selectedRun.latency_ms, ' ms')}</dd>
                </div>
                <div>
                  <dt className="text-xs uppercase tracking-wide text-slate-500">Cost</dt>
                  <dd className="text-slate-700">
                    {selectedRun.cost_source === 'calculated' && selectedRun.cost_usd !== null
                      ? formatNumber(selectedRun.cost_usd)
                      : 'Unavailable'}
                  </dd>
                </div>
              </dl>

              <div>
                <h3 className="text-sm font-semibold text-slate-800">Input</h3>
                <p className="mt-1 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                  {selectedRun.input}
                </p>
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-800">Output</h3>
                <p className="mt-1 whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                  {selectedRun.output || 'No output recorded.'}
                </p>
              </div>

              <div>
                <h3 className="text-sm font-semibold text-slate-800">
                  Tool calls ({toolCalls.length})
                </h3>
                {toolCalls.length === 0 ? (
                  <p className="mt-1 text-sm text-slate-500">No tool calls were recorded for this run.</p>
                ) : (
                  <ol className="mt-2 space-y-2">
                    {toolCalls.map(call => (
                      <li key={call.id} className="rounded-lg border border-slate-200 p-3">
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                          <span className="font-mono text-xs text-slate-500">
                            #{call.step_index ?? '?'}
                          </span>
                          <span className="font-semibold text-slate-800">{call.tool_name}</span>
                          <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${statusClasses(call.status)}`}>
                            {call.status}
                          </span>
                          <span className="text-xs text-slate-500">
                            {formatNumber(call.latency_ms, ' ms')}
                          </span>
                        </div>
                        <pre className="mt-2 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-xs text-slate-600">
{JSON.stringify(call.arguments, null, 2)}
                        </pre>
                        {call.result !== null && call.result !== undefined && (
                          <pre className="mt-2 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-xs text-slate-600">
{JSON.stringify(call.result, null, 2)}
                          </pre>
                        )}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
