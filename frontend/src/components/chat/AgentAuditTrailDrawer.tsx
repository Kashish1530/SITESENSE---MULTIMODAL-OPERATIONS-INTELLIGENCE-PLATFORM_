import {
    Activity,
    CheckCircle2,
    Cpu,
    History,
    LoaderCircle,
    RefreshCw,
    ShieldAlert,
    X,
} from 'lucide-react'
import type { AgentRunAuditRecord } from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'

type AgentAuditTrailDrawerProps = {
    runs: AgentRunAuditRecord[]
    selectedRun: AgentRunAuditRecord | null
    loading: boolean
    detailLoading: boolean
    error: string
    onRefresh: () => void
    onSelectRun: (runId: string) => void
    onBackToList: () => void
    onClose: () => void
}

function formatRunCost(cost: number) {
    if (!cost) return '$0.0000'
    return `$${cost.toFixed(4)}`
}

function formatLatency(latencyMs: number) {
    if (!latencyMs) return '0 ms'
    if (latencyMs >= 1000) return `${(latencyMs / 1000).toFixed(2)}s (${Math.round(latencyMs)} ms)`
    return `${Math.round(latencyMs)} ms`
}

function routeBadgeClass(route: string) {
    const r = (route || '').toLowerCase()
    if (r === 'policy') return 'border-blue-200 bg-blue-50 text-blue-700'
    if (r === 'vision') return 'border-emerald-200 bg-emerald-50 text-emerald-700'
    if (r === 'database') return 'border-purple-200 bg-purple-50 text-purple-700'
    if (r === 'hybrid') return 'border-indigo-200 bg-indigo-50 text-indigo-700'
    if (r === 'blocked') return 'border-red-200 bg-red-50 text-red-700'
    return 'border-slate-200 bg-slate-100 text-slate-700'
}

function statusBadgeClass(status: string) {
    const s = (status || '').toLowerCase()
    if (s === 'blocked' || s === 'error' || s === 'failed') {
        return 'border-red-200 bg-red-50 text-red-700'
    }
    if (s === 'timeout' || s === 'cost_ceiling' || s === 'iteration_cap') {
        return 'border-amber-200 bg-amber-50 text-amber-800'
    }
    return 'border-emerald-200 bg-emerald-50 text-emerald-700'
}

export default function AgentAuditTrailDrawer({
    runs,
    selectedRun,
    loading,
    detailLoading,
    error,
    onRefresh,
    onSelectRun,
    onBackToList,
    onClose,
}: AgentAuditTrailDrawerProps) {
    return (
        <aside
            aria-label="Agent audit trail"
            className="flex min-h-[520px] xl:min-h-0 flex-col overflow-hidden rounded-3xl border border-slate-200/80 bg-white shadow-xs"
        >
            <div className="flex items-start justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
                <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                        <Activity size={14} className="text-blue-600" />
                        <h3 className="truncate text-sm font-bold text-slate-900">
                            Agent Audit Trail
                        </h3>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                        {selectedRun
                            ? 'Full execution trace & answer reconstruction'
                            : `${runs.length} recorded agent run${runs.length === 1 ? '' : 's'}`}
                    </p>
                </div>

                <div className="flex shrink-0 items-center gap-1">
                    <button
                        type="button"
                        aria-label="Refresh agent audit trail"
                        title="Refresh audit runs"
                        onClick={onRefresh}
                        disabled={loading}
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-blue-700 disabled:opacity-50"
                    >
                        <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
                    </button>
                    <button
                        type="button"
                        aria-label="Close agent audit trail"
                        title="Close audit trail"
                        onClick={onClose}
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
                    >
                        <X size={16} />
                    </button>
                </div>
            </div>

            {error && (
                <div className="mx-3 mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                    {error}
                </div>
            )}

            <div className="min-h-0 flex-1 overflow-y-auto p-3.5">
                {detailLoading ? (
                    <div className="flex flex-col items-center justify-center py-14 text-slate-500">
                        <LoaderCircle size={24} className="animate-spin text-blue-600" />
                        <p className="mt-2 text-xs font-medium">Loading audit record...</p>
                    </div>
                ) : selectedRun ? (
                    <div className="space-y-4">
                        <div className="flex items-center justify-between gap-2">
                            <button
                                type="button"
                                onClick={onBackToList}
                                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
                            >
                                <History size={12} />
                                All runs
                            </button>
                            <div className="flex items-center gap-1.5">
                                <span
                                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${routeBadgeClass(
                                        selectedRun.route,
                                    )}`}
                                >
                                    {selectedRun.route}
                                </span>
                                <span
                                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${statusBadgeClass(
                                        selectedRun.status,
                                    )}`}
                                >
                                    {selectedRun.status}
                                </span>
                            </div>
                        </div>

                        <div className="rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3">
                            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                Question Input
                            </p>
                            <p className="mt-1 text-xs font-medium leading-relaxed text-slate-900">
                                {selectedRun.question}
                            </p>
                            <p className="mt-1.5 font-mono text-[10px] text-slate-400">
                                Run ID: {selectedRun.id}
                            </p>
                        </div>

                        <div className="grid grid-cols-3 gap-2">
                            <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
                                <p className="text-[10px] font-semibold uppercase text-slate-400">
                                    Tokens
                                </p>
                                <p className="mt-0.5 text-sm font-bold text-slate-900">
                                    {selectedRun.total_tokens}
                                </p>
                            </div>
                            <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
                                <p className="text-[10px] font-semibold uppercase text-slate-400">
                                    Cost
                                </p>
                                <p className="mt-0.5 text-sm font-bold text-slate-900">
                                    {formatRunCost(selectedRun.estimated_cost_usd)}
                                </p>
                            </div>
                            <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
                                <p className="text-[10px] font-semibold uppercase text-slate-400">
                                    Latency
                                </p>
                                <p className="mt-0.5 text-xs font-bold text-slate-900">
                                    {formatLatency(selectedRun.latency_ms)}
                                </p>
                            </div>
                        </div>

                        <div>
                            <p className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                                <Cpu size={13} className="text-blue-600" />
                                Tool Trace ({selectedRun.tool_calls.length})
                            </p>
                            {selectedRun.tool_calls.length === 0 ? (
                                <p className="rounded-xl border border-slate-200/70 bg-slate-50 px-3 py-2.5 text-xs text-slate-500">
                                    No external tools invoked (direct or blocked route).
                                </p>
                            ) : (
                                <div className="space-y-2.5">
                                    {selectedRun.tool_calls.map((tc, index) => (
                                        <div
                                            key={tc.id || `${tc.tool_name}-${index}`}
                                            className="rounded-2xl border border-slate-200 bg-white p-3 text-xs"
                                        >
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="inline-flex items-center gap-1.5 font-semibold text-slate-900">
                                                    {tc.status === 'error' || tc.status === 'failure' ? (
                                                        <ShieldAlert size={13} className="text-red-500" />
                                                    ) : (
                                                        <CheckCircle2 size={13} className="text-emerald-600" />
                                                    )}
                                                    {index + 1}. {tc.tool_name}
                                                </span>
                                                <span className="text-[10px] font-medium text-slate-400">
                                                    {tc.latency_ms ? `${Math.round(tc.latency_ms)} ms` : tc.status}
                                                </span>
                                            </div>

                                            <div className="mt-2">
                                                <p className="text-[10px] font-semibold uppercase text-slate-400">
                                                    Arguments
                                                </p>
                                                <pre className="mt-1 max-h-28 overflow-auto rounded-lg bg-slate-900 p-2 font-mono text-[10px] leading-relaxed text-slate-100">
                                                    {JSON.stringify(tc.arguments || {}, null, 2)}
                                                </pre>
                                            </div>

                                            <div className="mt-2">
                                                <p className="text-[10px] font-semibold uppercase text-slate-400">
                                                    Result
                                                </p>
                                                <pre className="mt-1 max-h-36 overflow-auto rounded-lg bg-slate-50 border border-slate-200 p-2 font-mono text-[10px] leading-relaxed text-slate-800">
                                                    {JSON.stringify(tc.result ?? {}, null, 2)}
                                                </pre>
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>

                        <div className="rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3">
                            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                Reconstructed Output
                            </p>
                            <div className="mt-1.5 max-h-48 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-slate-800">
                                {selectedRun.output || '(No output recorded)'}
                            </div>
                        </div>
                    </div>
                ) : loading && runs.length === 0 ? (
                    <div className="flex flex-col items-center justify-center py-14 text-slate-500">
                        <LoaderCircle size={24} className="animate-spin text-blue-600" />
                        <p className="mt-2 text-xs font-medium">Loading agent runs...</p>
                    </div>
                ) : runs.length === 0 ? (
                    <div className="rounded-2xl border border-slate-200/70 bg-slate-50 p-5 text-center text-xs text-slate-500">
                        No agent runs recorded yet. Ask the assistant a question to inspect its full execution trace.
                    </div>
                ) : (
                    <div className="space-y-2">
                        {runs.map(run => (
                            <button
                                key={run.id}
                                type="button"
                                onClick={() => onSelectRun(run.id)}
                                className="w-full rounded-2xl border border-slate-200/80 bg-white p-3 text-left transition hover:border-blue-300 hover:bg-blue-50/40"
                            >
                                <div className="flex items-center justify-between gap-2">
                                    <span
                                        className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${routeBadgeClass(
                                            run.route,
                                        )}`}
                                    >
                                        {run.route}
                                    </span>
                                    <span className="text-[10px] text-slate-400">
                                        {run.tool_count} tool{run.tool_count === 1 ? '' : 's'} ·{' '}
                                        {run.total_tokens} tok · {formatLatency(run.latency_ms)}
                                    </span>
                                </div>
                                <p className="mt-1.5 line-clamp-2 text-xs font-medium text-slate-900">
                                    {run.question}
                                </p>
                                <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
                                    <span>{formatRunCost(run.estimated_cost_usd)}</span>
                                    <span>
                                        {run.started_at
                                            ? formatStandardDateTime(run.started_at, '')
                                            : ''}
                                    </span>
                                </div>
                            </button>
                        ))}
                    </div>
                )}
            </div>
        </aside>
    )
}
