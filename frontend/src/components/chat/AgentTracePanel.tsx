import { useState } from 'react'
import { Activity, CheckCircle2, ChevronDown, ChevronRight, Cpu, Layers, LoaderCircle, ShieldAlert } from 'lucide-react'
import { getAgentRunDetailApi, getTraceByAgentRunApi, type AgentRunAuditRecord, type TraceSpanItem } from '../../api/client'
import type { ChatMessage } from '../../chat/types'

type AgentTracePanelProps = {
    message: ChatMessage
    onOpenAgentTrace?: (runId?: string) => void
}

function formatCost(cost?: number | null) {
    // Honest cost display: only a positive calculated cost is shown; a missing
    // or zero default means the run has no calculated cost, not that it was free.
    if (typeof cost !== 'number' || !Number.isFinite(cost) || cost <= 0) return 'Unavailable'
    return `$${cost.toFixed(4)}`
}

function formatLatencyMs(ms?: number) {
    const val = typeof ms === 'number' && Number.isFinite(ms) ? ms : 0
    if (val >= 1000) return `${(val / 1000).toFixed(2)}s (${Math.round(val)} ms)`
    return `${Math.round(val)} ms`
}

export default function AgentTracePanel({
    message,
    onOpenAgentTrace,
}: AgentTracePanelProps) {
    const [expanded, setExpanded] = useState(false)
    const [loading, setLoading] = useState(false)
    const [fetchedRun, setFetchedRun] = useState<AgentRunAuditRecord | null>(null)
    const [fetchedSpans, setFetchedSpans] = useState<TraceSpanItem[]>([])
    const [fetchError, setFetchError] = useState('')

    const effectiveRoute = fetchedRun?.route || message.route || (message.citations?.length ? 'policy' : 'direct')
    const effectiveCost =
        fetchedRun?.estimated_cost_usd ?? message.estimatedCostUsd ?? null
    const effectiveLatency = fetchedRun?.latency_ms ?? message.latencyMs ?? 0
    const effectiveTokens = fetchedRun?.total_tokens ?? message.totalTokens ?? 0
    const effectiveTraceId = fetchedRun?.trace_id ?? message.traceId
    const effectiveSpans: TraceSpanItem[] =
        (fetchedSpans.length > 0 && fetchedSpans) ||
        (fetchedRun?.trace_spans && fetchedRun.trace_spans.length > 0 ? fetchedRun.trace_spans : undefined) ||
        (message.traceSpans && message.traceSpans.length > 0 ? message.traceSpans : [])

    const messageTools = Array.isArray(message.toolsCalled) ? message.toolsCalled : []
    const liveFallbackTools = Array.isArray(message.liveToolSteps)
        ? message.liveToolSteps.map(step => ({
              tool: step.tool,
              name: step.tool,
              arguments: {},
              result: { label: step.label },
              status: step.status || (step.phase === 'complete' ? 'success' : 'running'),
              latency_ms: step.latencyMs ?? 0,
          }))
        : []

    const rawTools: Array<Record<string, any>> = fetchedRun?.tool_calls?.length
        ? fetchedRun.tool_calls.map(tc => ({
              tool: tc.tool_name,
              name: tc.tool_name,
              arguments: tc.arguments,
              result: tc.result,
              status: tc.status,
              latency_ms: tc.latency_ms,
          }))
        : messageTools.length > 0
          ? messageTools
          : liveFallbackTools

    // True only when showing live-stream steps whose real arguments/results
    // have not (yet) been loaded from the persisted run.
    const isLiveFallbackTools =
        !fetchedRun && messageTools.length === 0 && liveFallbackTools.length > 0

    async function handleToggle() {
        const nextOpen = !expanded
        setExpanded(nextOpen)
        const needsRun = !fetchedRun && messageTools.length === 0 && Boolean(message.auditRunId)
        const needsSpans = effectiveSpans.length === 0 && Boolean(message.auditRunId)
        if (nextOpen && (needsRun || needsSpans) && message.auditRunId) {
            setLoading(true)
            setFetchError('')
            try {
                if (needsRun) {
                    const detail = await getAgentRunDetailApi(message.auditRunId)
                    setFetchedRun(detail)
                    if (Array.isArray(detail.trace_spans) && detail.trace_spans.length > 0) {
                        setFetchedSpans(detail.trace_spans)
                    }
                } else if (needsSpans) {
                    const tr = await getTraceByAgentRunApi(message.auditRunId).catch(() => null)
                    if (tr && Array.isArray(tr.spans)) {
                        setFetchedSpans(tr.spans)
                    }
                }
            } catch (err: any) {
                setFetchError(err?.message || 'Could not load persisted run trace.')
            } finally {
                setLoading(false)
            }
        }
    }

    return (
        <div className="mt-2 max-lg:mt-1.5">
            {/* Desktop: pill toggle. Mobile: borderless ghost toggle (icon +
                label + route only; cost/latency live inside the expanded
                panel) so the chat stays clean until the user expands it. */}
            <button
                type="button"
                aria-expanded={expanded}
                onClick={() => void handleToggle()}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 max-lg:border-transparent max-lg:bg-transparent max-lg:px-1.5 max-lg:py-1 max-lg:text-slate-400 max-lg:hover:border-transparent max-lg:hover:bg-transparent max-lg:hover:text-blue-700"
            >
                {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                <Cpu size={12} className="shrink-0 text-blue-600" />
                <span>Agent Trace</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-700">
                    {effectiveRoute}
                </span>
                <span className="text-[10px] text-slate-400 max-lg:hidden">
                    {formatCost(effectiveCost)} · {formatLatencyMs(effectiveLatency)}
                </span>
            </button>

            {expanded && (
                <div
                    role="region"
                    aria-label="Agent trace details"
                    className="mt-2 rounded-2xl border border-slate-200 bg-slate-50/80 p-3.5 text-xs max-lg:rounded-xl max-lg:p-3"
                >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 pb-2.5">
                        <div className="flex flex-wrap items-center gap-3">
                            <span>
                                <strong className="text-slate-700">Route:</strong>{' '}
                                <code className="rounded bg-blue-50 px-1.5 py-0.5 font-semibold text-blue-700">
                                    {effectiveRoute}
                                </code>
                            </span>
                            <span>
                                <strong className="text-slate-700">Cost:</strong>{' '}
                                <span className="font-mono text-slate-800">{formatCost(effectiveCost)}</span>
                            </span>
                            <span>
                                <strong className="text-slate-700">Latency:</strong>{' '}
                                <span className="font-mono text-slate-800">{formatLatencyMs(effectiveLatency)}</span>
                            </span>
                            <span>
                                <strong className="text-slate-700">Tokens:</strong>{' '}
                                <span className="font-mono text-slate-800">{effectiveTokens}</span>
                            </span>
                            {effectiveTraceId && (
                                <span>
                                    <strong className="text-slate-700">Trace ID:</strong>{' '}
                                    <code className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-800">
                                        {effectiveTraceId}
                                    </code>
                                </span>
                            )}
                        </div>

                        {message.auditRunId && onOpenAgentTrace && (
                            <button
                                type="button"
                                onClick={() => onOpenAgentTrace(message.auditRunId)}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-semibold text-blue-700 transition hover:bg-blue-100"
                            >
                                <Activity size={11} />
                                Open in Agent Trace
                            </button>
                        )}
                    </div>

                    {loading ? (
                        <div className="flex items-center gap-2 py-3 text-slate-500">
                            <LoaderCircle size={14} className="animate-spin text-blue-600" />
                            Loading trace steps...
                        </div>
                    ) : fetchError ? (
                        <p className="mt-2 text-amber-700">{fetchError}</p>
                    ) : (
                        <>
                            {effectiveSpans.length > 0 && (
                                <div className="mt-3 rounded-xl border border-slate-200 bg-white p-2.5">
                                    <div className="mb-2 flex items-center justify-between text-[11px] font-semibold text-slate-700">
                                        <span className="inline-flex items-center gap-1.5">
                                            <Layers size={12} className="text-indigo-600" />
                                            End-to-End Request Spans ({effectiveSpans.length})
                                        </span>
                                        <span className="text-[10px] font-normal text-slate-500">
                                            API → Agent → Tool → Model
                                        </span>
                                    </div>
                                    {(() => {
                                        const maxSpanEnd = Math.max(
                                            1,
                                            ...effectiveSpans.map(
                                                s => (s.start_offset_ms || 0) + (s.duration_ms || 0),
                                            ),
                                        )
                                        return (
                                            <div className="space-y-1.5">
                                                {effectiveSpans.map(sp => {
                                                    const leftPct = Math.min(
                                                        96,
                                                        Math.max(0, ((sp.start_offset_ms || 0) / maxSpanEnd) * 100),
                                                    )
                                                    const widthPct = Math.min(
                                                        100 - leftPct,
                                                        Math.max(2, ((sp.duration_ms || 0.5) / maxSpanEnd) * 100),
                                                    )
                                                    const isErr = sp.status === 'error'
                                                    return (
                                                        <div key={sp.span_id} className="space-y-0.5 text-[10px]">
                                                            <div className="flex items-center justify-between gap-2">
                                                                <span className="truncate font-medium text-slate-800">
                                                                    <span className="mr-1.5 rounded bg-indigo-50 px-1 py-0.5 font-mono text-[9px] uppercase text-indigo-700">
                                                                        {sp.service}
                                                                    </span>
                                                                    {sp.name}
                                                                </span>
                                                                <span
                                                                    className={`shrink-0 font-mono ${
                                                                        isErr ? 'font-semibold text-rose-600' : 'text-slate-600'
                                                                    }`}
                                                                >
                                                                    {Math.round(sp.duration_ms)} ms
                                                                </span>
                                                            </div>
                                                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                                                                <div
                                                                    className={`h-full rounded-full ${
                                                                        isErr ? 'bg-rose-500' : 'bg-indigo-500'
                                                                    }`}
                                                                    style={{
                                                                        marginLeft: `${leftPct}%`,
                                                                        width: `${widthPct}%`,
                                                                    }}
                                                                />
                                                            </div>
                                                            {sp.error && (
                                                                <p className="text-[10px] text-rose-600">{sp.error}</p>
                                                            )}
                                                        </div>
                                                    )
                                                })}
                                            </div>
                                        )
                                    })()}
                                </div>
                            )}

                            {rawTools.length === 0 ? (
                                <p className="mt-2.5 text-slate-500">
                                    No external tools invoked for this reply ({effectiveRoute} route).
                                </p>
                            ) : (
                                <div className="mt-3 space-y-2.5">
                                    {isLiveFallbackTools && (
                                        <p className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                                            Live-stream steps only — arguments and returned outputs are unavailable
                                            until the persisted run trace loads.
                                        </p>
                                    )}
                                    {rawTools.map((tc, idx) => {
                                        const toolName = String(tc.tool || tc.name || `tool_${idx + 1}`)
                                        const tcStatus = String(tc.status || 'success')
                                        const tcLat = typeof tc.latency_ms === 'number' ? tc.latency_ms : 0
                                        return (
                                            <div
                                                key={`${toolName}-${idx}`}
                                                className="rounded-xl border border-slate-200 bg-white p-2.5"
                                            >
                                                <div className="flex items-center justify-between gap-2">
                                                    <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
                                                        {tcStatus === 'error' || tcStatus === 'failure' ? (
                                                            <ShieldAlert size={13} className="text-red-500" />
                                                        ) : (
                                                            <CheckCircle2 size={13} className="text-emerald-600" />
                                                        )}
                                                        Step {idx + 1}: {toolName}
                                                    </span>
                                                    <span className="text-[10px] font-medium text-slate-500">
                                                        {tcStatus}
                                                        {tcLat > 0 ? ` · ${Math.round(tcLat)} ms` : ''}
                                                    </span>
                                                </div>

                                                <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                                                    <div>
                                                        <p className="text-[10px] font-semibold uppercase text-slate-400">
                                                            Arguments
                                                        </p>
                                                        <pre className="mt-1 max-h-28 overflow-auto rounded-lg bg-slate-900 p-2 font-mono text-[10px] text-slate-100">
                                                            {JSON.stringify(tc.arguments ?? {}, null, 2)}
                                                        </pre>
                                                    </div>
                                                    <div>
                                                        <p className="text-[10px] font-semibold uppercase text-slate-400">
                                                            Returned Output
                                                        </p>
                                                        <pre className="mt-1 max-h-28 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-2 font-mono text-[10px] text-slate-800">
                                                            {JSON.stringify(tc.result ?? {}, null, 2)}
                                                        </pre>
                                                    </div>
                                                </div>
                                            </div>
                                        )
                                    })}
                                </div>
                            )}
                        </>
                    )}
                </div>
            )}
        </div>
    )
}
