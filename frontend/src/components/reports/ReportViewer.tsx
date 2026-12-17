import { useEffect, useMemo, useState } from 'react'
import { FileText, ImageOff } from 'lucide-react'
import {
    API_BASE_URL,
    generatePeriodReportApi,
    generateReportApi,
    getInspectionDetailApi,
    getReportDownloadUrl,
    getSitesApi,
    getStoredAccessToken,
    type ReportPeriodCode,
} from '../../api/client'
import { INSPECTION_TEMPLATES } from '../../data/inspectionData'
import { formatStandardDateTime } from '../../data/platformSettings'
import type { DemoSite, DemoUser } from '../../data/users'
import type {
    ChecklistAnswer,
    CorrectiveAction,
    InspectionEvidence,
    InspectionFinding,
    InspectionRecord,
} from '../../inspections/types'
import {
    buildInspectionReport,
    getReportCompletionLabel,
    getVisibleReportInspections,
} from '../../reports/reportUtils'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import PieChart from '../analytics/PieChart'
import BarChart from '../analytics/BarChart'
import DetectionReportPage from '../detections/DetectionReportPage'
import { useUiState } from '../../contexts/UiStateContext'

type Props = {
    currentUser: DemoUser
    users: DemoUser[]
    inspections: InspectionRecord[]
    findings: InspectionFinding[]
    evidence: InspectionEvidence[]
    correctiveActions: CorrectiveAction[]
    /** Inspection to preselect (e.g. opened from the dashboard chart list). */
    initialInspectionId?: string | null
    /** Hop from a detection report into the review queue for that detection. */
    onOpenReviewQueue?: (detectionId: string) => void
}

type ReportTab = 'inspection' | 'detections'

function formatDate(value?: string) {
    return formatStandardDateTime(value, 'Not recorded')
}

function Section({
    title,
    children,
}: {
    title: string
    children: React.ReactNode
}) {
    return (
        <section className="rounded-xl border border-slate-200 bg-white">
            <div className="border-b border-slate-100 px-5 py-4">
                <h2 className="font-semibold text-slate-900">{title}</h2>
            </div>
            <div className="p-5">{children}</div>
        </section>
    )
}

export default function ReportViewer({
    currentUser,
    users,
    inspections,
    findings,
    evidence,
    correctiveActions,
    initialInspectionId,
    onOpenReviewQueue,
}: Props) {
    const visibleInspections = useMemo(
        () => getVisibleReportInspections(currentUser, users, inspections),
        [currentUser, users, inspections],
    )

    const canGeneratePeriodReport = ['admin', 'manager', 'supervisor'].includes(
        (currentUser.role || '').toLowerCase(),
    )
    const [periodCode, setPeriodCode] = useState<ReportPeriodCode>('7d')
    const [periodSiteId, setPeriodSiteId] = useState<string>('')
    const [periodSites, setPeriodSites] = useState<DemoSite[]>([])
    const [periodUserId, setPeriodUserId] = useState<string>('')
    const [generatingPeriodPdf, setGeneratingPeriodPdf] = useState(false)
    const [periodReportResult, setPeriodReportResult] = useState<{
        id: string
        summary?: string
        metrics?: Record<string, any>
    } | null>(null)

    useEffect(() => {
        if (!canGeneratePeriodReport || !getStoredAccessToken()) return
        let cancelled = false
        getSitesApi()
            .then(list => {
                if (!cancelled) {
                    setPeriodSites(list)
                    setPeriodSiteId(current => {
                        if (current && list.some(site => site.id === current)) return current
                        if (currentUser.siteId && list.some(site => site.id === currentUser.siteId)) {
                            return currentUser.siteId
                        }
                        return ''
                    })
                }
            })
            .catch(() => {})
        return () => {
            cancelled = true
        }
    }, [canGeneratePeriodReport, currentUser.siteId])

    const [selectedId, setSelectedId] = useState(initialInspectionId ?? '')
    const [activeReportTab, setActiveReportTab] = useState<ReportTab>('inspection')
    const [searchQuery, setSearchQuery] = useState('')
    const [liveDetail, setLiveDetail] = useState<any | null>(null)
    const [isLoadingDetail, setIsLoadingDetail] = useState(false)
    const [detailError, setDetailError] = useState<ClassifiedApiError | null>(null)
    const [retryNonce, setRetryNonce] = useState(0)
    const [livePreviewUrls, setLivePreviewUrls] = useState<Record<string, string>>({})
    const [exportingPdf, setExportingPdf] = useState(false)
    const [exportStatus, setExportStatus] = useState<{ kind: 'success' | 'error'; message: string } | null>(null)
    const { mode: uiStateMode, resetMode } = useUiState()

    const matchedFilterUserIds = useMemo(() => {
        const q = searchQuery.trim().toLowerCase()
        if (!q) return new Set<string>()
        const ids = new Set<string>()
        for (const u of users) {
            if (
                u.id.toLowerCase().includes(q) ||
                u.name.toLowerCase().includes(q) ||
                u.email.toLowerCase().includes(q)
            ) {
                ids.add(u.id.toLowerCase())
            }
        }
        return ids
    }, [searchQuery, users])

    const filteredInspections = useMemo(() => {
        const q = searchQuery.trim().toLowerCase()
        if (!q) return visibleInspections
        return visibleInspections.filter(item => {
            if (
                item.title.toLowerCase().includes(q) ||
                item.id.toLowerCase().includes(q)
            ) {
                return true
            }
            const candidateUserIds = [
                item.assignedToUserId,
                item.assignedByUserId,
                item.createdByUserId,
                item.reviewerUserId,
            ]
                .filter(Boolean)
                .map(val => String(val).toLowerCase())
            return candidateUserIds.some(
                uid => uid.includes(q) || matchedFilterUserIds.has(uid),
            )
        })
    }, [visibleInspections, searchQuery, matchedFilterUserIds])

    const inferredSearchUserId = useMemo(() => {
        const trimmed = searchQuery.trim()
        if (!trimmed) return ''
        const qLow = trimmed.toLowerCase()
        // Do not treat an exact inspection ID search as a user filter
        if (visibleInspections.some(i => i.id.toLowerCase() === qLow)) {
            return ''
        }
        const exactUser = users.find(
            u =>
                u.id.toLowerCase() === qLow ||
                u.email.toLowerCase() === qLow ||
                u.name.toLowerCase() === qLow,
        )
        if (exactUser) return exactUser.id
        if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(trimmed)) {
            return trimmed
        }
        return ''
    }, [searchQuery, users, visibleInspections])

    const effectivePeriodUserId = (periodUserId.trim() || inferredSearchUserId).trim()

    const selectedInspection =
        filteredInspections.find(item => item.id === selectedId) ??
        filteredInspections[0]

    useEffect(() => {
        if (initialInspectionId) setSelectedId(initialInspectionId)
    }, [initialInspectionId])

    useEffect(() => {
        const token = getStoredAccessToken()
        const isUuid =
            selectedInspection?.id &&
            /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(selectedInspection.id)

        if (!token || !isUuid || !selectedInspection) {
            setLiveDetail(null)
            setDetailError(null)
            setIsLoadingDetail(false)
            return
        }

        let cancelled = false
        setLiveDetail(null)
        setDetailError(null)
        setIsLoadingDetail(true)
        setExportStatus(null)

        getInspectionDetailApi(selectedInspection.id)
            .then(async detail => {
                if (cancelled) return
                setLiveDetail(detail)

                const mediaList = Array.isArray(detail?.media) ? detail.media : []
                const imageMedia = mediaList.filter(
                    (m: any) => !m.type || m.type === 'image' || m.type === 'photo',
                )
                const loadedUrls: Record<string, string> = {}
                await Promise.all(
                    imageMedia.map(async (m: any) => {
                        try {
                            const endpoint = m.is_annotated
                                ? `${API_BASE_URL}/media/${m.id}/annotated`
                                : `${API_BASE_URL}/media/${m.id}/download`
                            const resp = await fetch(endpoint, {
                                headers: { Authorization: `Bearer ${token}` },
                            })
                            if (resp.ok) {
                                const blob = await resp.blob()
                                if (typeof URL.createObjectURL === 'function') {
                                    loadedUrls[m.id] = URL.createObjectURL(blob)
                                }
                            }
                        } catch {
                            // Leave thumbnail unavailable if image download fails
                        }
                    }),
                )
                if (!cancelled) {
                    setLivePreviewUrls(prev => {
                        Object.values(prev).forEach(u => {
                            try {
                                URL.revokeObjectURL(u)
                            } catch {}
                        })
                        return loadedUrls
                    })
                } else {
                    Object.values(loadedUrls).forEach(u => {
                        try {
                            URL.revokeObjectURL(u)
                        } catch {}
                    })
                }
            })
            .catch(err => {
                if (!cancelled) {
                    setLiveDetail(null)
                    setDetailError(
                        classifyApiError(
                            err,
                            'Unable to fetch inspection report details from backend.',
                        ),
                    )
                }
            })
            .finally(() => {
                if (!cancelled) setIsLoadingDetail(false)
            })

        return () => {
            cancelled = true
        }
    }, [selectedInspection?.id, retryNonce])

    const baseReport = selectedInspection
        ? buildInspectionReport(
            selectedInspection,
            users,
            findings,
            evidence,
            correctiveActions,
        )
        : null

    const report = useMemo(() => {
        if (!baseReport) return null
        if (!liveDetail) return baseReport

        const dbFindings: InspectionFinding[] = Array.isArray(liveDetail.findings)
            ? liveDetail.findings.map((f: any) => ({
                id: String(f.id),
                inspectionId: String(f.inspection_id),
                title: f.rule_name || 'Compliance Finding',
                description: f.reasoning || 'Database compliance evaluation',
                severity:
                    String(f.severity || '').toLowerCase() === 'critical'
                        ? 'Critical'
                        : String(f.severity || '').toLowerCase() === 'high'
                          ? 'High'
                          : String(f.severity || '').toLowerCase() === 'low'
                            ? 'Low'
                            : 'Medium',
                status:
                    String(f.status || '').toLowerCase() === 'fail'
                        ? 'Failed'
                        : String(f.status || '').toLowerCase() === 'pass'
                          ? 'Passed'
                          : 'Open',
                location: liveDetail.inspection?.site_name || baseReport.siteName,
                recommendedAction: 'Review linked evidence and resolve per governing safety policy.',
            }))
            : []

        const dbEvidence: InspectionEvidence[] = Array.isArray(liveDetail.media)
            ? liveDetail.media.map((m: any) => ({
                id: String(m.id),
                inspectionId: String(m.inspection_id),
                type: m.type === 'video' ? 'Video' : m.type === 'doc' ? 'Document' : 'Photo',
                fileName: m.filename || `evidence-${String(m.id).slice(0, 8)}.jpg`,
                mimeType: m.type === 'doc' ? 'application/pdf' : 'image/jpeg',
                fileSizeLabel: m.is_annotated ? 'Annotated Evidence' : 'Original Evidence',
                uploadedAt: m.created_at || new Date().toISOString(),
                uploadedByUserId: baseReport.inspection.assignedToUserId,
                previewUrl: livePreviewUrls[m.id],
                caption: m.is_annotated ? 'YOLO Annotated Inspection Frame' : 'Uploaded Inspection Evidence',
            }))
            : []

        const dbAnswers: ChecklistAnswer[] = Array.isArray(liveDetail.findings) && liveDetail.findings.length > 0
            ? liveDetail.findings.map((f: any): ChecklistAnswer => ({
                questionId: f.rule_name || String(f.rule_id),
                result:
                    String(f.status || '').toLowerCase() === 'fail'
                        ? ('Failed' as const)
                        : String(f.status || '').toLowerCase() === 'pass'
                          ? ('Passed' as const)
                          : ('Not Applicable' as const),
                comment: f.reasoning || '',
                evidenceIds: f.media_id ? [String(f.media_id)] : [],
            }))
            : baseReport.inspection.answers

        return {
            ...baseReport,
            siteName: liveDetail.inspection?.site_name || baseReport.siteName,
            inspection: {
                ...baseReport.inspection,
                answers: dbAnswers,
            },
            findings: dbFindings.length > 0 ? dbFindings : baseReport.findings,
            evidence: dbEvidence.length > 0 ? dbEvidence : baseReport.evidence,
        }
    }, [baseReport, liveDetail, livePreviewUrls])

    const template = report
        ? INSPECTION_TEMPLATES.find(
            item => item.id === report.inspection.templateId,
        )
        : undefined

    const completionLabel = report
        ? getReportCompletionLabel(report.inspection)
        : ''

    const passedCount =
        report?.inspection.answers.filter(
            answer => answer.result === 'Passed',
        ).length ?? 0

    const failedCount =
        report?.inspection.answers.filter(
            answer => answer.result === 'Failed',
        ).length ?? 0

    const notApplicableCount =
        report?.inspection.answers.filter(
            answer => answer.result === 'Not Applicable',
        ).length ?? 0

    const severityColors: Record<string, string> = {
        Critical: '#ef4444',
        High: '#f97316',
        Medium: '#eab308',
        Low: '#3b82f6',
    }
    const findingsBySeverity = ['Critical', 'High', 'Medium', 'Low']
        .map(severity => ({
            id: severity,
            label: severity,
            value:
                report?.findings.filter(finding => finding.severity === severity)
                    .length ?? 0,
            color: severityColors[severity],
        }))
        .filter(item => item.value > 0)

    const handlePrint = () => {
        window.print()
    }

    const handleExportPdf = async () => {
        if (!selectedInspection) return
        const token = getStoredAccessToken()
        if (!token) {
            // Never silently fall back to browser print: the exported PDF must
            // be the backend-generated file with embedded evidence images.
            setExportStatus({
                kind: 'error',
                message:
                    'Authentication required to export the PDF report. Please sign in again, then use Export PDF.',
            })
            return
        }
        setExportingPdf(true)
        setExportStatus(null)
        try {
            const generated = await generateReportApi(selectedInspection.id, 'pdf')
            const downloadUrl = getReportDownloadUrl(generated.id)
            const resp = await fetch(downloadUrl, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (!resp.ok) {
                throw new Error(`Failed to download exported PDF (${resp.status})`)
            }
            const blob = await resp.blob()
            const blobUrl = URL.createObjectURL(blob)
            const link = document.createElement('a')
            link.href = blobUrl
            link.download = `SiteSense_Report_${selectedInspection.id.slice(0, 8)}.pdf`
            document.body.appendChild(link)
            link.click()
            link.remove()
            setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
            setExportStatus({
                kind: 'success',
                message: `Exported PDF (${Math.max(1, Math.round((generated.file_size_bytes || blob.size) / 1024))} KB) with embedded evidence images.`,
            })
        } catch (err: any) {
            setExportStatus({
                kind: 'error',
                message: err?.message || 'PDF export failed.',
            })
        } finally {
            setExportingPdf(false)
        }
    }

    const reportTabs: { id: ReportTab; label: string }[] = [
        { id: 'inspection', label: 'Inspection Report' },
        { id: 'detections', label: 'Detection Report' },
    ]
    const handleExportPeriodPdf = async () => {
        if (!canGeneratePeriodReport) return
        const token = getStoredAccessToken()
        if (!token) {
            setExportStatus({
                kind: 'error',
                message: 'Sign in with a live backend session to generate period PDF reports.',
            })
            return
        }
        if (!periodSiteId && !effectivePeriodUserId && periodSites.length === 0) {
            setExportStatus({ kind: 'error', message: 'Select a site or enter a user ID before generating a period report.' })
            return
        }
        if (
            effectivePeriodUserId &&
            !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(effectivePeriodUserId)
        ) {
            const matchedUser = users.find(
                u =>
                    u.name.toLowerCase().includes(effectivePeriodUserId.toLowerCase()) ||
                    u.email.toLowerCase().includes(effectivePeriodUserId.toLowerCase()),
            )
            if (!matchedUser) {
                setExportStatus({
                    kind: 'error',
                    message: 'Enter a valid User UUID or select an inspector from the list.',
                })
                return
            }
        }
        const resolvedUserUuid = (() => {
            if (!effectivePeriodUserId) return undefined
            if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(effectivePeriodUserId)) {
                return effectivePeriodUserId
            }
            return users.find(
                u =>
                    u.name.toLowerCase().includes(effectivePeriodUserId.toLowerCase()) ||
                    u.email.toLowerCase().includes(effectivePeriodUserId.toLowerCase()),
            )?.id
        })()
        setGeneratingPeriodPdf(true)
        setExportStatus(null)
        try {
            const generated = await generatePeriodReportApi({
                period: periodCode,
                siteId: periodSiteId || undefined,
                userId: resolvedUserUuid,
                format: 'pdf',
            })
            setPeriodReportResult({
                id: generated.id,
                summary: generated.summary,
                metrics: generated.metrics,
            })
            const downloadUrl = getReportDownloadUrl(generated.id)
            const resp = await fetch(downloadUrl, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (!resp.ok) {
                throw new Error(`Failed to download period PDF (${resp.status})`)
            }
            const blob = await resp.blob()
            const blobUrl = URL.createObjectURL(blob)
            const link = document.createElement('a')
            link.href = blobUrl
            link.download = `SiteSense_Period_Report_${periodCode}_${String(generated.id || '').slice(0, 8)}.pdf`
            document.body.appendChild(link)
            link.click()
            link.remove()
            setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
            const siteLabel = periodSiteId
                ? periodSites.find(site => site.id === periodSiteId)?.name || 'the selected site'
                : 'all accessible sites'
            const inspectorSuffix = resolvedUserUuid
                ? ` for ${generated?.metrics?.inspector_name || users.find(u => u.id === resolvedUserUuid)?.name || resolvedUserUuid.slice(0, 8)}`
                : ''
            setExportStatus({
                kind: 'success',
                message: `Generated & downloaded the ${periodCode.toUpperCase()} compliance report for ${siteLabel}${inspectorSuffix} (${Math.max(1, Math.round((generated.file_size_bytes || blob.size) / 1024))} KB).`,
            })
        } catch (err: any) {
            setExportStatus({
                kind: 'error',
                message: err?.message || 'Period PDF generation failed.',
            })
        } finally {
            setGeneratingPeriodPdf(false)
        }
    }


    return (
        <div className="space-y-6">
            <div
                role="tablist"
                aria-label="Report views"
                className="flex flex-wrap gap-2 border-b border-slate-200 pb-3"
            >
                {reportTabs.map(tab => (
                    <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        aria-selected={activeReportTab === tab.id}
                        onClick={() => setActiveReportTab(tab.id)}
                        className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${
                            activeReportTab === tab.id
                                ? 'bg-slate-900 text-white shadow-xs'
                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                        }`}
                    >
                        {tab.label}
                    </button>
                ))}
            </div>

            {activeReportTab === 'detections' ? (
                <DetectionReportPage
                    key={selectedInspection?.id ?? 'detections'}
                    initialInspectionId={selectedInspection?.id}
                    onOpenReviewQueue={onOpenReviewQueue}
                />
            ) : (
            <>
            {canGeneratePeriodReport && (
                <div className="report-controls rounded-xl border border-blue-200 bg-gradient-to-br from-blue-50/70 to-white p-5">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                        <div>
                            <h2 className="text-base font-semibold text-slate-900">
                                Generate Compliance Period Report (PDF)
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-600">
                                Compiles findings, rules, CV detections, media evidence, tickets, and unified summary for Admin, Manager, and Supervisor roles.
                            </p>
                        </div>
                        <button
                            type="button"
                            onClick={handleExportPeriodPdf}
                            disabled={generatingPeriodPdf}
                            className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {generatingPeriodPdf ? 'Generating Period PDF...' : 'Generate & Download PDF'}
                        </button>
                    </div>

                    <div className="mt-4 grid gap-4 sm:grid-cols-3">
                        <div>
                            <label
                                htmlFor="report-period"
                                className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
                            >
                                Time Window
                            </label>
                            <div id="report-period" className="flex flex-wrap gap-1.5">
                                {([
                                    { code: '1d', label: '1 Day' },
                                    { code: '7d', label: '1 Week' },
                                    { code: '15d', label: '15 Days' },
                                    { code: '30d', label: '1 Month' },
                                    { code: '90d', label: '3 Months' },
                                ] as Array<{ code: ReportPeriodCode; label: string }>).map(opt => (
                                    <button
                                        key={opt.code}
                                        type="button"
                                        onClick={() => setPeriodCode(opt.code)}
                                        className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                                            periodCode === opt.code
                                                ? 'border-blue-600 bg-blue-600 text-white'
                                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                                        }`}
                                    >
                                        {opt.label}
                                    </button>
                                ))}
                            </div>
                        </div>

                        <div>
                            <label
                                htmlFor="report-period-site"
                                className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
                            >
                                Site Scope
                            </label>
                            <select
                                id="report-period-site"
                                value={periodSiteId}
                                onChange={e => setPeriodSiteId(e.target.value)}
                                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-blue-500 focus:outline-none"
                            >
                                <option value="">All Accessible Sites</option>
                                {periodSites.map(s => (
                                    <option key={s.id} value={s.id}>
                                        {s.name}
                                    </option>
                                ))}
                            </select>
                        </div>

                        <div>
                            <label
                                htmlFor="report-period-user"
                                className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600"
                            >
                                User / Inspector ID (Optional)
                            </label>
                            <input
                                id="report-period-user"
                                type="text"
                                list="report-period-users-list"
                                value={periodUserId || inferredSearchUserId}
                                onChange={e => setPeriodUserId(e.target.value)}
                                placeholder="All users (or paste user ID / name)"
                                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-blue-500 focus:outline-none"
                            />
                            <datalist id="report-period-users-list">
                                {users
                                    .filter(u => !currentUser.companyId || !u.companyId || u.companyId === currentUser.companyId)
                                    .map(u => (
                                        <option key={u.id} value={u.id}>
                                            {u.name} ({u.role})
                                        </option>
                                    ))}
                            </datalist>
                        </div>
                    </div>

                    {periodReportResult && (
                        <div className="mt-4 rounded-lg border border-slate-200 bg-white p-3.5 text-xs text-slate-700">
                            <p className="font-semibold text-slate-900">
                                {periodReportResult.metrics?.period_label || periodCode.toUpperCase()} Summary
                            </p>
                            <p className="mt-1 text-slate-700">{periodReportResult.summary}</p>
                            {periodReportResult.metrics && (
                                <div className="mt-2.5 flex flex-wrap gap-2">
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Inspections: {periodReportResult.metrics.inspections ?? 0}
                                    </span>
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Findings: {periodReportResult.metrics.findings ?? 0} (Pass Rate {periodReportResult.metrics.pass_rate || '100.0%'})
                                    </span>
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Rules: {periodReportResult.metrics.rules ?? 0}
                                    </span>
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Detections: {periodReportResult.metrics.detections ?? 0}
                                    </span>
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Media: {periodReportResult.metrics.media ?? 0}
                                    </span>
                                    <span className="rounded-md bg-slate-100 px-2 py-1 font-medium">
                                        Tickets: {periodReportResult.metrics.tickets ?? 0}
                                    </span>
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}
            <div className="report-controls flex flex-wrap items-center justify-end gap-2">
                <button
                    type="button"
                    onClick={handleExportPdf}
                    disabled={!report || exportingPdf}
                    className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    {exportingPdf ? 'Exporting PDF...' : 'Export PDF'}
                </button>
                <button
                    type="button"
                    onClick={handlePrint}
                    disabled={!report}
                    className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                    Print / Save as PDF
                </button>
            </div>

            {exportStatus && (
                <div
                    role={exportStatus.kind === 'error' ? 'alert' : 'status'}
                    className={`report-controls rounded-xl border px-4 py-3 text-sm font-medium ${
                        exportStatus.kind === 'error'
                            ? 'border-red-200 bg-red-50 text-red-700'
                            : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                    }`}
                >
                    {exportStatus.message}
                </div>
            )}

            <div className="report-controls rounded-xl border border-slate-200 bg-white p-5">
                <div className="grid gap-4 sm:grid-cols-2">
                    <div>
                        <label
                            htmlFor="report-inspection"
                            className="mb-2 block text-sm font-semibold text-slate-700"
                        >
                            Select inspection
                        </label>

                        <select
                            id="report-inspection"
                            value={selectedInspection?.id ?? ''}
                            onChange={event => setSelectedId(event.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 focus:border-blue-500 focus:outline-none"
                        >
                            {filteredInspections.map(inspection => (
                                <option key={inspection.id} value={inspection.id}>
                                    {inspection.title} — {inspection.id}
                                </option>
                            ))}
                        </select>
                    </div>

                    <div>
                        <label
                            htmlFor="report-search"
                            className="mb-2 block text-sm font-semibold text-slate-700"
                        >
                            Filter reports
                        </label>
                        <input
                            id="report-search"
                            type="text"
                            value={searchQuery}
                            onChange={event => setSearchQuery(event.target.value)}
                            placeholder="Filter by title, inspection ID, user ID, or inspector..."
                            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                </div>

                <p className="mt-2 text-xs text-slate-500">
                    {filteredInspections.length} inspection
                    {filteredInspections.length === 1 ? '' : 's'} available
                    under your role permissions.
                </p>
            </div>

            {uiStateMode !== 'normal' ? (
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Compiling inspection report & evidence assets...'
                            : uiStateMode === 'empty'
                              ? 'No reports available yet'
                              : uiStateMode === 'no_results'
                                ? 'No reports match your filter'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Report export service unavailable'
                                  : 'Report access permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Clear filter'
                            : uiStateMode === 'service_unavailable'
                              ? 'Retry'
                              : 'Return to live view'
                    }
                    onAction={() => {
                        setSearchQuery('')
                        resetMode()
                        if (uiStateMode === 'service_unavailable') setRetryNonce(n => n + 1)
                    }}
                />
            ) : detailError ? (
                <ScreenState
                    kind={detailError.kind}
                    title={
                        detailError.kind === 'permission_denied'
                            ? 'Permission denied for selected report'
                            : 'Report service unavailable'
                    }
                    description={detailError.message}
                    actionLabel={detailError.kind === 'service_unavailable' ? 'Retry' : undefined}
                    onAction={
                        detailError.kind === 'service_unavailable'
                            ? () => setRetryNonce(n => n + 1)
                            : undefined
                    }
                />
            ) : isLoadingDetail ? (
                <ScreenState
                    kind="loading"
                    title="Loading inspection report..."
                    description="Fetching findings, evidence images, and compliance metadata."
                />
            ) : !report ? (
                <ScreenState
                    kind={visibleInspections.length === 0 ? 'empty' : 'no_results'}
                    title={
                        visibleInspections.length === 0
                            ? 'No reports available'
                            : 'No reports match your filter'
                    }
                    description={
                        visibleInspections.length === 0
                            ? 'No inspections are currently available within your access scope.'
                            : `No reports match "${searchQuery}".`
                    }
                    actionLabel={searchQuery ? 'Clear filter' : undefined}
                    onAction={searchQuery ? () => setSearchQuery('') : undefined}
                />
            ) : (
                <article className="report-document space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-8">
                    <header className="border-b border-slate-200 pb-5">
                        <div className="flex flex-wrap items-start justify-between gap-4">
                            <div>
                                <p className="text-xs font-bold uppercase tracking-widest text-blue-600">
                                    SiteSense · Inspection Report
                                </p>
                                <h1 className="mt-2 text-2xl font-bold text-slate-900">
                                    {report.inspection.title}
                                </h1>
                                <p className="mt-1 text-sm text-slate-500">
                                    Report ID: {report.inspection.id}
                                </p>
                            </div>

                            <span className="rounded-full bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700">
                                {completionLabel}
                            </span>
                        </div>

                        {report.inspection.status !== 'Completed' && (
                            <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                                Draft report — this inspection has not been
                                completed and must not be treated as a final report.
                            </p>
                        )}
                    </header>

                    <Section title="Inspection information">
                        <dl className="grid gap-4 sm:grid-cols-2">
                            <div>
                                <dt className="text-xs text-slate-500">Site</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.siteName}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Zone</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.inspection.zone}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Inspection type</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.inspection.type}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Template</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.templateName}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Assigned employee</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.assignedUserName}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Assigned by</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.assignedByUserName}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Created</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {formatDate(report.inspection.createdAt)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Due date</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {formatDate(report.inspection.dueDate)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Submitted</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {formatDate(report.inspection.submittedAt)}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Completed</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {formatDate(report.inspection.completedAt)}
                                </dd>
                            </div>
                        </dl>
                    </Section>

                    <Section title="Checklist summary">
                        <div className="mb-5 grid grid-cols-3 gap-3">
                            <div className="rounded-lg bg-green-50 p-3">
                                <p className="text-xs text-green-700">Passed</p>
                                <p className="mt-1 text-2xl font-bold text-green-800">
                                    {passedCount}
                                </p>
                            </div>
                            <div className="rounded-lg bg-red-50 p-3">
                                <p className="text-xs text-red-700">Failed</p>
                                <p className="mt-1 text-2xl font-bold text-red-800">
                                    {failedCount}
                                </p>
                            </div>
                            <div className="rounded-lg bg-slate-100 p-3">
                                <p className="text-xs text-slate-600">Not applicable</p>
                                <p className="mt-1 text-2xl font-bold text-slate-800">
                                    {notApplicableCount}
                                </p>
                            </div>
                        </div>

                        <div className="mb-5 grid grid-cols-1 gap-5 lg:grid-cols-2">
                            <PieChart
                                title="Checklist outcomes"
                                description="Distribution of answers for this inspection — matches the counts above"
                                data={[
                                    { label: 'Passed', value: passedCount, color: '#22c55e' },
                                    { label: 'Failed', value: failedCount, color: '#ef4444' },
                                    { label: 'Not applicable', value: notApplicableCount, color: '#94a3b8' },
                                ]}
                            />
                            <BarChart
                                title="Severity breakdown"
                                description="Findings in this report grouped by severity"
                                data={findingsBySeverity}
                                emptyMessage="No findings recorded for this inspection."
                            />
                        </div>

                        {report.inspection.answers.length === 0 ? (
                            <p className="text-sm text-slate-500">
                                No checklist answers recorded.
                            </p>
                        ) : (
                            <div className="space-y-3">
                                {report.inspection.answers.map((answer, index) => {
                                    const question = template?.checklist.find(
                                        item => item.id === answer.questionId,
                                    )

                                    return (
                                        <div
                                            key={answer.questionId}
                                            className="rounded-lg border border-slate-200 p-4"
                                        >
                                            <div className="flex flex-wrap justify-between gap-2">
                                                <p className="text-sm font-medium text-slate-800">
                                                    {index + 1}. {question?.question ?? answer.questionId}
                                                </p>
                                                <span className="text-xs font-semibold text-slate-600">
                                                    {answer.result}
                                                </span>
                                            </div>
                                            <p className="mt-2 text-sm text-slate-600">
                                                Comment: {answer.comment?.trim() || 'No comment recorded'}
                                            </p>
                                            <p className="mt-1 text-xs text-slate-400">
                                                Question ID: {answer.questionId}
                                            </p>
                                        </div>
                                    )
                                })}
                            </div>
                        )}
                    </Section>

                    <Section title={`Findings (${report.findings.length})`}>
                        {report.findings.length === 0 ? (
                            <p className="text-sm text-slate-500">No findings recorded.</p>
                        ) : (
                            <div className="space-y-3">
                                {report.findings.map(finding => {
                                    const findingEvidence = report.evidence.filter(
                                        item => item.findingId === finding.id,
                                    )
                                    return (
                                    <div key={finding.id} className="rounded-lg border border-slate-200 p-4">
                                        <div className="flex flex-wrap justify-between gap-2">
                                            <h3 className="font-semibold text-slate-800">
                                                {finding.title}
                                            </h3>
                                            <span className="text-xs font-semibold text-slate-600">
                                                {finding.severity} · {finding.status}
                                            </span>
                                        </div>
                                        <p className="mt-2 text-sm text-slate-600">
                                            {finding.description}
                                        </p>
                                        <p className="mt-2 text-xs text-slate-500">
                                            Location: {finding.location} · Finding ID: {finding.id}
                                        </p>
                                        <p className="mt-1 text-sm text-slate-600">
                                            Recommended action: {finding.recommendedAction}
                                        </p>
                                        <button
                                            type="button"
                                            onClick={() => setActiveReportTab('detections')}
                                            className="mt-2 inline-flex items-center rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100"
                                        >
                                            View detection reports
                                        </button>
                                        {findingEvidence.length > 0 && (
                                            <div className="mt-3 border-t border-slate-100 pt-3">
                                                <p className="text-xs font-semibold text-slate-600">
                                                    Finding evidence ({findingEvidence.length})
                                                </p>
                                                <div className="mt-2 space-y-1">
                                                    {findingEvidence.map(item => (
                                                        <div key={item.id} className="flex flex-wrap items-center gap-2 text-sm">
                                                            <span className="break-all text-slate-700">{item.fileName}</span>
                                                            {item.previewUrl ? (
                                                                <a
                                                                    href={item.previewUrl}
                                                                    target="_blank"
                                                                    rel="noreferrer"
                                                                    className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                                                >
                                                                    Open preview
                                                                </a>
                                                            ) : (
                                                                <span className="text-xs text-slate-500">
                                                                    Metadata only · preview unavailable
                                                                </span>
                                                            )}
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                    )
                                })}
                            </div>
                        )}
                    </Section>

                    <Section title={`Corrective actions (${report.correctiveActions.length})`}>
                        {report.correctiveActions.length === 0 ? (
                            <p className="text-sm text-slate-500">
                                No corrective actions recorded.
                            </p>
                        ) : (
                            <div className="space-y-3">
                                {report.correctiveActions.map(action => (
                                    <div key={action.id} className="rounded-lg border border-slate-200 p-4">
                                        <div className="flex flex-wrap justify-between gap-2">
                                            <h3 className="font-semibold text-slate-800">
                                                {action.title}
                                            </h3>
                                            <span className="text-xs font-semibold text-slate-600">
                                                {action.status}
                                            </span>
                                        </div>
                                        <p className="mt-2 text-sm text-slate-600">
                                            {action.description}
                                        </p>
                                        <p className="mt-2 text-xs text-slate-500">
                                            Action ID: {action.id} · Finding ID: {action.findingId}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-500">
                                            Due: {formatDate(action.dueDate)}
                                        </p>
                                        {action.completionNotes && (
                                            <p className="mt-2 text-sm text-slate-600">
                                                Completion notes: {action.completionNotes}
                                            </p>
                                        )}
                                    </div>
                                ))}
                            </div>
                        )}
                    </Section>

                    <Section title={`Evidence (${report.evidence.length})`}>
                        {report.evidence.length === 0 ? (
                            <p className="text-sm text-slate-500">No evidence linked.</p>
                        ) : (
                            <div className="grid gap-4 sm:grid-cols-2">
                                {report.evidence.map(item => (
                                    <div key={item.id} className="break-inside-avoid rounded-lg border border-slate-200 p-3">
                                        {item.previewUrl && item.type === 'Photo' ? (
                                            <img
                                                src={item.previewUrl}
                                                alt={item.caption || item.fileName}
                                                className="mb-3 max-h-64 w-full rounded-lg object-contain"
                                            />
                                        ) : item.previewUrl && item.type === 'Video' ? (
                                            <video
                                                src={item.previewUrl}
                                                controls
                                                playsInline
                                                preload="metadata"
                                                aria-label={`Video evidence: ${item.fileName}`}
                                                className="mb-3 max-h-64 w-full rounded-lg bg-black object-contain"
                                            />
                                        ) : item.previewUrl && item.type === 'Document' ? (
                                            <div className="mb-3 flex min-h-24 flex-col items-center justify-center gap-1.5 rounded-lg bg-slate-50 px-3 py-4 text-center text-sm text-slate-600">
                                                <FileText size={22} className="text-slate-400" />
                                                <a
                                                    href={item.previewUrl}
                                                    target="_blank"
                                                    rel="noreferrer"
                                                    className="inline-flex max-w-full items-center gap-1.5 break-all rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                                >
                                                    Open document: {item.fileName}
                                                </a>
                                            </div>
                                        ) : (
                                            <div className="mb-3 flex min-h-24 flex-col items-center justify-center gap-1 rounded-lg bg-slate-50 px-3 py-4 text-center text-sm text-slate-500">
                                                <ImageOff size={20} className="text-slate-400" />
                                                <span className="font-medium text-slate-600">
                                                    {item.type === 'Photo'
                                                        ? 'Photo preview unavailable'
                                                        : `${item.type} preview unavailable`}
                                                </span>
                                                <span className="text-xs">
                                                    No preview file is attached to this evidence record.
                                                </span>
                                            </div>
                                        )}
                                        <p className="break-all text-sm font-semibold text-slate-800">
                                            {item.fileName}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-500">
                                            {item.type} · {item.fileSizeLabel} · {item.mimeType}
                                        </p>
                                        {item.caption && (
                                            <p className="mt-2 text-sm text-slate-600">
                                                {item.caption}
                                            </p>
                                        )}
                                        <p className="mt-1 text-xs text-slate-400">
                                            Evidence ID: {item.id}
                                        </p>
                                    </div>
                                ))}
                            </div>
                        )}
                    </Section>

                    <Section title="Review information">
                        <dl className="grid gap-4 sm:grid-cols-2">
                            <div>
                                <dt className="text-xs text-slate-500">Review status</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.inspection.reviewStatus ?? 'Not recorded'}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Reviewer</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {report.reviewerName}
                                </dd>
                            </div>
                            <div>
                                <dt className="text-xs text-slate-500">Reviewed at</dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {formatDate(report.inspection.reviewedAt)}
                                </dd>
                            </div>
                        </dl>
                        <div className="mt-4">
                            <p className="text-xs text-slate-500">Review notes</p>
                            <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                                {report.inspection.reviewNotes?.trim() || 'No review notes recorded.'}
                            </p>
                        </div>
                    </Section>

                    <footer className="border-t border-slate-200 pt-4 text-xs text-slate-400">
                        Generated from SiteSense Operations Intelligence Platform · Inspection ID: {report.inspection.id}
                    </footer>
                </article>
            )}
            </>
            )}
        </div>
    )
}
