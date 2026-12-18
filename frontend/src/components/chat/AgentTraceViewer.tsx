import { ChevronDown, ChevronRight, Clock3, Cpu, GitBranch, Wrench } from 'lucide-react'
import { useState } from 'react'
import type { ChatMessage } from '../../chat/types'

type Props = {
    message: ChatMessage
    defaultOpen?: boolean
    hideToggle?: boolean
    className?: string
}

function formatMs(ms?: number) {
    if (typeof ms !== 'number' || Number.isNaN(ms)) return null
    if (ms < 1000) return `${Math.round(ms)} ms`
    return `${(ms / 1000).toFixed(2)} s`
}

function formatUsd(value?: number) {
    if (typeof value !== 'number' || Number.isNaN(value)) return null
    if (value === 0) return '$0.00'
    if (value < 0.01) return `$${value.toFixed(4)}`
    return `$${value.toFixed(3)}`
}

function JsonBlock({ value }: { value: unknown }) {
    let text: string
    try {
        text = JSON.stringify(value, null, 2)
    } catch {
        text = String(value)
    }
    return (
        <pre className="mt-1 max-h-56 overflow-auto rounded-md border border-slate-200 bg-slate-50 p-2 text-[11px] leading-relaxed text-slate-700 whitespace-pre-wrap break-words">
            {text}
        </pre>
    )
}

export default function AgentTraceViewer({ message, defaultOpen = false, hideToggle = false, className = '' }: Props) {
    const [open, setOpen] = useState(defaultOpen)
    const [expandedTools, setExpandedTools] = useState<Record<number, boolean>>({})

    const route = message.route
    const tools = Array.isArray(message.toolsCalled) ? message.toolsCalled : []
    const latency = formatMs(message.latencyMs)
    const cost = formatUsd(message.estimatedCostUsd)
    const totalTokens = typeof message.totalTokens === 'number' ? message.totalTokens : null
    const traceId = message.traceId
    const traceSpans = Array.isArray(message.traceSpans) ? message.traceSpans : []

    const hasTrace =
        Boolean(route) ||
        tools.length > 0 ||
        latency !== null ||
        cost !== null ||
        totalTokens !== null ||
        Boolean(traceId) ||
        traceSpans.length > 0

    if (!hasTrace) return null

    const toggleTool = (index: number) => {
        setExpandedTools((prev) => ({ ...prev, [index]: !prev[index] }))
    }

    const panel = (
        <div className="space-y-3 px-3 py-3">
            <div className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-md bg-slate-50 px-2.5 py-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Route</div>
                    <div className="mt-0.5 inline-flex items-center gap-1 text-xs text-slate-800">
                        <GitBranch size={12} className="text-slate-500" />
                        {route || '—'}
                    </div>
                </div>
                <div className="rounded-md bg-slate-50 px-2.5 py-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Latency</div>
                    <div className="mt-0.5 text-xs text-slate-800">{latency || '—'}</div>
                </div>
                <div className="rounded-md bg-slate-50 px-2.5 py-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Cost</div>
                    <div className="mt-0.5 text-xs text-slate-800">{cost || '—'}</div>
                </div>
                <div className="rounded-md bg-slate-50 px-2.5 py-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Tokens</div>
                    <div className="mt-0.5 text-xs text-slate-800">{totalTokens != null ? totalTokens.toLocaleString() : '—'}</div>
                </div>
            </div>

            {traceId ? (
                <div className="text-[11px] text-slate-500">
                    <span className="font-medium text-slate-600">Trace ID:</span>{' '}
                    <code className="rounded bg-slate-100 px-1 py-0.5 text-[10px] text-slate-700 break-all">{traceId}</code>
                </div>
            ) : null}

            <div>
                <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    <Wrench size={12} />
                    Tool calls ({tools.length})
                </div>
                {tools.length === 0 ? (
                    <div className="rounded-md border border-dashed border-slate-200 px-3 py-2 text-xs text-slate-500">
                        No tool calls recorded for this answer.
                    </div>
                ) : (
                    <div className="space-y-2">
                        {tools.map((tool, index) => {
                            const name = String(tool.tool_name || tool.name || `Tool ${index + 1}`)
                            const status = String(tool.status || 'unknown')
                            const toolLatency = formatMs(typeof tool.latency_ms === 'number' ? tool.latency_ms : undefined)
                            const args = tool.arguments ?? tool.args ?? null
                            const result = tool.result ?? tool.output ?? null
                            const isExpanded = Boolean(expandedTools[index])
                            const statusClass =
                                status === 'completed' || status === 'success' || status === 'ok'
                                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                    : status === 'failed' || status === 'error'
                                      ? 'bg-rose-50 text-rose-700 border-rose-200'
                                      : 'bg-slate-50 text-slate-700 border-slate-200'

                            return (
                                <div key={`${name}-${index}`} className="rounded-md border border-slate-200">
                                    <button
                                        type="button"
                                        onClick={() => toggleTool(index)}
                                        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-slate-50"
                                        aria-expanded={isExpanded}
                                    >
                                        <span className="inline-flex min-w-0 items-center gap-2">
                                            {isExpanded ? <ChevronDown size={13} className="shrink-0 text-slate-500" /> : <ChevronRight size={13} className="shrink-0 text-slate-500" />}
                                            <span className="truncate text-xs font-medium text-slate-800">{name}</span>
                                            <span className={`rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${statusClass}`}>
                                                {status}
                                            </span>
                                        </span>
                                        {toolLatency ? <span className="shrink-0 text-[11px] text-slate-500">{toolLatency}</span> : null}
                                    </button>
                                    {isExpanded ? (
                                        <div className="space-y-2 border-t border-slate-200 px-3 py-2">
                                            <div>
                                                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Arguments</div>
                                                {args != null ? <JsonBlock value={args} /> : <div className="mt-1 text-xs text-slate-500">—</div>}
                                            </div>
                                            <div>
                                                <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Result</div>
                                                {result != null ? <JsonBlock value={result} /> : <div className="mt-1 text-xs text-slate-500">—</div>}
                                            </div>
                                        </div>
                                    ) : null}
                                </div>
                            )
                        })}
                    </div>
                )}
            </div>

            {traceSpans.length > 0 ? (
                <div>
                    <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                        Trace spans ({traceSpans.length})
                    </div>
                    <div className="max-h-56 overflow-auto rounded-md border border-slate-200">
                        <table className="min-w-full text-left text-[11px]">
                            <thead className="bg-slate-50 text-slate-600">
                                <tr>
                                    <th className="px-2 py-1.5 font-semibold">Span</th>
                                    <th className="px-2 py-1.5 font-semibold">Service</th>
                                    <th className="px-2 py-1.5 font-semibold">Status</th>
                                    <th className="px-2 py-1.5 font-semibold">Duration</th>
                                </tr>
                            </thead>
                            <tbody>
                                {traceSpans.map((span) => (
                                    <tr key={span.span_id} className="border-t border-slate-100 text-slate-700">
                                        <td className="px-2 py-1.5">{span.name}</td>
                                        <td className="px-2 py-1.5">{span.service}</td>
                                        <td className="px-2 py-1.5">{span.status}</td>
                                        <td className="px-2 py-1.5">{formatMs(span.duration_ms) || '—'}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </div>
            ) : null}
        </div>
    )

    if (hideToggle) {
        return <div className={`rounded-lg border border-slate-200 bg-white/90 ${className}`}>{panel}</div>
    }

    return (
        <div className={`mt-3 rounded-lg border border-slate-200 bg-white/80 ${className}`}>
            <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-xs font-medium text-slate-600 hover:bg-slate-50"
                aria-expanded={open}
            >
                <span className="inline-flex items-center gap-2">
                    {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    <span>Agent trace</span>
                    {route ? (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                            {route}
                        </span>
                    ) : null}
                    {tools.length > 0 ? (
                        <span className="text-[11px] text-slate-500">
                            {tools.length} tool{tools.length === 1 ? '' : 's'}
                        </span>
                    ) : null}
                </span>
                <span className="inline-flex items-center gap-3 text-[11px] text-slate-500">
                    {latency ? <span className="inline-flex items-center gap-1"><Clock3 size={12} />{latency}</span> : null}
                    {cost ? <span className="inline-flex items-center gap-1"><Cpu size={12} />{cost}</span> : null}
                </span>
            </button>

            {open ? <div className="border-t border-slate-200">{panel}</div> : null}
        </div>
    )
}
