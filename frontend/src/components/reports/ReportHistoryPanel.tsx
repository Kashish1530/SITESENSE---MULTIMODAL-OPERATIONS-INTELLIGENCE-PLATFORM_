import { useState } from 'react'
import { Download, FileSpreadsheet, FileText, FileJson, RefreshCw, RotateCcw } from 'lucide-react'
import { API_BASE_URL, getStoredAccessToken, retryReportApi } from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'
import type { BackendReportHistoryItem } from '../../reports/reportTypes'

export type HistoryQueryControls = {
    q: string
    reportKind: string
    format: string
    status: string
    sortBy: string
    sortDir: 'asc' | 'desc'
    page: number
    pageSize: number
}

type Props = {
    reports: BackendReportHistoryItem[]
    total: number
    loading: boolean
    error: string | null
    controls: HistoryQueryControls
    onControlsChange: (next: Partial<HistoryQueryControls>) => void
    onRefresh: () => void
    onStatusMessage?: (status: { kind: 'success' | 'error'; message: string }) => void
    canDownload?: boolean
}

function formatKindLabel(kind?: string): string {
    switch ((kind || '').toLowerCase()) {
        case 'comprehensive':
            return 'Comprehensive'
        case 'inspection':
            return 'Inspection'
        case 'detection_evidence':
            return 'Detection & Evidence'
        case 'compliance_findings':
            return 'Compliance & Findings'
        case 'storage_manifest':
            return 'Storage Manifest'
        default:
            return 'Compliance Report'
    }
}

function statusBadgeClass(st?: string): string {
    const low = (st || 'completed').toLowerCase()
    if (low === 'completed') return 'bg-emerald-50 text-emerald-700'
    if (low === 'failed') return 'bg-red-50 text-red-700'
    if (low === 'processing' || low === 'queued') return 'bg-amber-50 text-amber-800'
    return 'bg-slate-100 text-slate-700'
}

export default function ReportHistoryPanel({
    reports,
    total,
    loading,
    error,
    controls,
    onControlsChange,
    onRefresh,
    onStatusMessage,
    canDownload = true,
}: Props) {
    const [downloadingId, setDownloadingId] = useState<string | null>(null)
    const [retryingId, setRetryingId] = useState<string | null>(null)

    const totalPages = Math.max(1, Math.ceil((total || reports.length) / controls.pageSize))

    const handleDownload = async (item: BackendReportHistoryItem) => {
        const token = getStoredAccessToken()
        if (!token) {
            onStatusMessage?.({
                kind: 'error',
                message: 'Sign in with a live backend session to download persisted reports.',
            })
            return
        }
        setDownloadingId(item.id)
        try {
            const resp = await fetch(`${API_BASE_URL}/reports/${item.id}/download`, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (!resp.ok) {
                throw new Error(`Download failed (${resp.status})`)
            }
            const blob = await resp.blob()
            const url = URL.createObjectURL(blob)
            const a = document.createElement('a')
            a.href = url
            const ext = (item.format || 'pdf').toLowerCase()
            a.download = item.file_name || `SiteSense_Report_${item.id.slice(0, 8)}.${ext}`
            document.body.appendChild(a)
            a.click()
            a.remove()
            setTimeout(() => URL.revokeObjectURL(url), 1000)
            onStatusMessage?.({
                kind: 'success',
                message: `Downloaded ${a.download} (${Math.max(1, Math.round((item.file_size_bytes || blob.size) / 1024))} KB).`,
            })
        } catch (err: any) {
            onStatusMessage?.({
                kind: 'error',
                message: err?.message || 'Unable to download report artifact.',
            })
        } finally {
            setDownloadingId(null)
        }
    }

    const handleRetry = async (item: BackendReportHistoryItem) => {
        setRetryingId(item.id)
        try {
            const retried = await retryReportApi(item.id)
            onStatusMessage?.({
                kind: 'success',
                message: `Retried report ${item.id.slice(0, 8)} successfully (new ID: ${String(retried.id || '').slice(0, 8)}).`,
            })
            onRefresh()
        } catch (err: any) {
            onStatusMessage?.({
                kind: 'error',
                message: err?.message || 'Retry failed for report.',
            })
        } finally {
            setRetryingId(null)
        }
    }

    return (
        <section
            aria-label="Report History"
            className="report-controls rounded-[24px] border border-slate-200/80 bg-white shadow-[0_10px_36px_rgba(15,23,42,0.06)]"
        >
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
                <div>
                    <h2 className="text-sm font-semibold text-slate-900">
                        Generated Report History
                    </h2>
                    <p className="text-xs text-slate-500">
                        {total || reports.length} persisted deliverable{(total || reports.length) === 1 ? '' : 's'} within your access scope
                    </p>
                </div>
                <button
                    type="button"
                    onClick={onRefresh}
                    disabled={loading}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                    <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
                    {loading ? 'Refreshing...' : 'Refresh'}
                </button>
            </div>

            {/* Compact Search & Filter Bar */}
            <div className="flex flex-wrap items-center gap-2.5 border-b border-slate-100 bg-slate-50/50 px-5 py-2.5">
                <input
                    type="text"
                    aria-label="Search report history"
                    value={controls.q}
                    onChange={e => onControlsChange({ q: e.target.value, page: 1 })}
                    placeholder="Search reports..."
                    className="min-w-[180px] flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <select
                    aria-label="Filter history by report type"
                    value={controls.reportKind}
                    onChange={e => onControlsChange({ reportKind: e.target.value, page: 1 })}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:outline-none"
                >
                    <option value="">All Types</option>
                    <option value="comprehensive">Comprehensive</option>
                    <option value="inspection">Inspection</option>
                    <option value="detection_evidence">Detection & Evidence</option>
                    <option value="compliance_findings">Compliance & Findings</option>
                    <option value="storage_manifest">Storage Manifest</option>
                </select>
                <select
                    aria-label="Filter history by format"
                    value={controls.format}
                    onChange={e => onControlsChange({ format: e.target.value, page: 1 })}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:outline-none"
                >
                    <option value="">All Formats</option>
                    <option value="pdf">PDF</option>
                    <option value="xlsx">Excel (.xlsx)</option>
                    <option value="json">JSON</option>
                </select>
                <select
                    aria-label="Filter history by status"
                    value={controls.status}
                    onChange={e => onControlsChange({ status: e.target.value, page: 1 })}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:outline-none"
                >
                    <option value="">All Statuses</option>
                    <option value="completed">Completed</option>
                    <option value="queued">Queued</option>
                    <option value="processing">Processing</option>
                    <option value="failed">Failed</option>
                </select>
                <select
                    aria-label="Sort report history"
                    value={`${controls.sortBy}:${controls.sortDir}`}
                    onChange={e => {
                        const [sb, sd] = e.target.value.split(':')
                        onControlsChange({ sortBy: sb, sortDir: (sd as 'asc' | 'desc') || 'desc', page: 1 })
                    }}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:outline-none"
                >
                    <option value="created_at:desc">Newest First</option>
                    <option value="created_at:asc">Oldest First</option>
                    <option value="format:asc">Format (A–Z)</option>
                    <option value="status:asc">Status</option>
                </select>
            </div>

            <div className="p-4 sm:p-5">
                {error ? (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
                        {error}
                    </div>
                ) : loading && reports.length === 0 ? (
                    <p className="text-sm text-slate-500">Loading persisted report history...</p>
                ) : reports.length === 0 ? (
                    <p className="text-sm text-slate-500">
                        No generated reports match the current history filters.
                    </p>
                ) : (
                    <>
                        <div className="overflow-x-auto">
                            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                <thead>
                                    <tr className="bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                        <th className="px-3 py-2.5">Report</th>
                                        <th className="px-3 py-2.5">Scope & Site</th>
                                        <th className="px-3 py-2.5">Generated</th>
                                        <th className="px-3 py-2.5">Artifact</th>
                                        <th className="px-3 py-2.5">Status</th>
                                        <th className="px-3 py-2.5 text-right">Action</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                    {reports.map(item => {
                                        const fmt = (item.format || 'pdf').toUpperCase()
                                        const Icon =
                                            fmt === 'XLSX' || fmt === 'EXCEL'
                                                ? FileSpreadsheet
                                                : fmt === 'JSON'
                                                  ? FileJson
                                                  : FileText
                                        const sizeKb = Math.max(1, Math.round((item.file_size_bytes || 0) / 1024))
                                        const itemStatus = (item.status || 'completed').toLowerCase()
                                        const inspCount = item.inspections_count ?? item.evidence?.inspections
                                        const scopeLabel = item.scope || item.evidence?.scope
                                        const periodLabel = item.reporting_period || item.evidence?.reporting_period || item.period || ''
                                        return (
                                            <tr key={item.id} className="transition-colors hover:bg-slate-50/70">
                                                <td className="max-w-xs px-3 py-2.5">
                                                    <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-800">
                                                        <span>{formatKindLabel(item.report_kind || item.evidence?.report_kind)}</span>
                                                        {scopeLabel && (
                                                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium capitalize text-slate-600">
                                                                {String(scopeLabel).replace('_', ' ')}
                                                            </span>
                                                        )}
                                                        <span className="font-mono text-[10px] font-normal text-slate-400">
                                                            #{item.id.slice(0, 8)}
                                                        </span>
                                                    </div>
                                                    <div className="mt-0.5 truncate text-[11px] text-slate-500" title={item.summary || ''}>
                                                        {item.summary || item.file_name || 'Generated report'}
                                                    </div>
                                                </td>
                                                <td className="px-3 py-2.5 text-slate-700">
                                                    <div className="font-medium">
                                                        {item.site_name || item.evidence?.site_name || 'Scoped Site'}
                                                        {inspCount !== undefined && inspCount !== null && (
                                                            <span className="ml-1.5 text-[11px] font-normal text-slate-500">
                                                                · {inspCount} insp
                                                            </span>
                                                        )}
                                                    </div>
                                                    <div className="text-[11px] text-slate-400">
                                                        {[item.company_name || item.evidence?.company_name, periodLabel]
                                                            .filter(Boolean)
                                                            .join(' · ') || 'Standard Scope'}
                                                    </div>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5 text-slate-600">
                                                    <div>{formatStandardDateTime(item.created_at || undefined, 'Not recorded')}</div>
                                                    <div className="text-[11px] text-slate-400">
                                                        {item.generated_by_name || item.generated_by?.slice(0, 8) || 'System'}
                                                    </div>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5">
                                                    <span className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-medium text-slate-700">
                                                        <Icon size={12} />
                                                        {fmt} · {sizeKb} KB
                                                    </span>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5">
                                                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ${statusBadgeClass(itemStatus)}`}>
                                                        {itemStatus}
                                                    </span>
                                                </td>
                                                <td className="whitespace-nowrap px-3 py-2.5 text-right">
                                                    {!canDownload ? (
                                                        <span className="text-[11px] font-medium text-slate-400">
                                                            Restricted
                                                        </span>
                                                    ) : itemStatus === 'failed' ? (
                                                        <button
                                                            type="button"
                                                            onClick={() => handleRetry(item)}
                                                            disabled={retryingId === item.id}
                                                            className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
                                                        >
                                                            <RotateCcw size={12} />
                                                            {retryingId === item.id ? 'Retrying...' : 'Retry'}
                                                        </button>
                                                    ) : (
                                                        <button
                                                            type="button"
                                                            onClick={() => handleDownload(item)}
                                                            disabled={downloadingId === item.id || itemStatus === 'queued' || itemStatus === 'processing'}
                                                            className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
                                                        >
                                                            <Download size={12} />
                                                            {downloadingId === item.id ? 'Downloading...' : 'Download'}
                                                        </button>
                                                    )}
                                                </td>
                                            </tr>
                                        )
                                    })}
                                </tbody>
                            </table>
                        </div>

                        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-600">
                            <span>
                                Page {controls.page} of {totalPages} · {total || reports.length} report(s)
                            </span>
                            <div className="flex items-center gap-2">
                                <button
                                    type="button"
                                    disabled={controls.page <= 1}
                                    onClick={() => onControlsChange({ page: controls.page - 1 })}
                                    className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold hover:bg-slate-50 disabled:opacity-45"
                                >
                                    Previous
                                </button>
                                <button
                                    type="button"
                                    disabled={controls.page >= totalPages}
                                    onClick={() => onControlsChange({ page: controls.page + 1 })}
                                    className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold hover:bg-slate-50 disabled:opacity-45"
                                >
                                    Next
                                </button>
                            </div>
                        </div>
                    </>
                )}
            </div>
        </section>
    )
}
