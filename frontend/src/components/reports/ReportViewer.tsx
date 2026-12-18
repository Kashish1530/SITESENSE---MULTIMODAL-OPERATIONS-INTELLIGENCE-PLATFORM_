import { useCallback, useEffect, useMemo, useState } from 'react'
import {
    AlertTriangle,
    CheckCircle2,
    ChevronDown,
    ChevronUp,
    Clock,
    Download,
    FileJson,
    FileSpreadsheet,
    FileText,
    SlidersHorizontal,
} from 'lucide-react'
import {
    API_BASE_URL,
    generateAdvancedReportApi,
    getCompaniesApi,
    getInspectionDetailApi,
    getReportDetailApi,
    getReportsPagedApi,
    getSitesApi,
    getStoredAccessToken,
    previewAdvancedReportApi,
    type AdvancedReportFormat,
    type AdvancedReportKind,
    type AdvancedReportRequestPayload,
    type AdvancedReportScope,
} from '../../api/client'
import { DEMO_SITES, type DemoSite, type DemoUser } from '../../data/users'
import type {
    ChecklistAnswer,
    CorrectiveAction,
    InspectionEvidence,
    InspectionFinding,
    InspectionRecord,
} from '../../inspections/types'
import {
    REPORT_FORMAT_OPTIONS,
    REPORT_SCOPE_OPTIONS,
    REPORT_TYPE_OPTIONS,
    type BackendReportHistoryItem,
} from '../../reports/reportTypes'
import {
    buildInspectionReport,
    buildLocalAggregatedPerformance,
    filterScopedInspections,
    getVisibleReportInspections,
} from '../../reports/reportUtils'
import { getRoleTheme } from '../../utils/roleTheme'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import TabPill from '../common/TabPill'
import DetectionReportPage from '../detections/DetectionReportPage'
import { useUiState } from '../../contexts/UiStateContext'
import ReportHistoryPanel, { type HistoryQueryControls } from './ReportHistoryPanel'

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

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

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

    const roleLow = (currentUser.role || '').toLowerCase()
    const canGenerateReports = ['admin', 'manager'].includes(roleLow)
    const canDownloadReports = ['admin', 'manager', 'supervisor'].includes(roleLow)
    const canCompanyAggregate = roleLow === 'admin'

    // Report Configuration State
    const [reportKind, setReportKind] = useState<AdvancedReportKind>('comprehensive')
    const [exportFormat, setExportFormat] = useState<AdvancedReportFormat>('pdf')
    const [dataScope, setDataScope] = useState<AdvancedReportScope>('inspection')
    const [includeAppendix, setIncludeAppendix] = useState<boolean>(false)
    const [asyncMode, setAsyncMode] = useState<boolean>(false)
    const [showMoreFilters, setShowMoreFilters] = useState<boolean>(false)

    const [selectedCompanyId, setSelectedCompanyId] = useState<string>(currentUser.companyId || '')
    const [companies, setCompanies] = useState<{ id: string; name: string }[]>([])
    const [periodSiteId, setPeriodSiteId] = useState<string>('')
    const [selectedSiteIds, setSelectedSiteIds] = useState<string[]>([])
    const [periodSites, setPeriodSites] = useState<DemoSite[]>([])
    const [periodUserId, setPeriodUserId] = useState<string>('')
    const [zoneFilter, setZoneFilter] = useState<string>('')
    const [fromDate, setFromDate] = useState<string>('')
    const [toDate, setToDate] = useState<string>('')
    const [severityFilter, setSeverityFilter] = useState<string>('all')
    const [categoryFilter, setCategoryFilter] = useState<string>('')
    const [complianceFilter, setComplianceFilter] = useState<string>('ALL')
    const [ticketStatusFilter, setTicketStatusFilter] = useState<string>('all')

    const [selectedId, setSelectedId] = useState(initialInspectionId ?? '')
    const [selectedInspectionIds, setSelectedInspectionIds] = useState<string[]>([])
    const [activeReportTab, setActiveReportTab] = useState<ReportTab>('inspection')
    const [searchQuery, setSearchQuery] = useState('')
    const [liveDetail, setLiveDetail] = useState<any | null>(null)
    const [isLoadingDetail, setIsLoadingDetail] = useState(false)
    const [detailError, setDetailError] = useState<ClassifiedApiError | null>(null)
    const [retryNonce, setRetryNonce] = useState(0)
    const [livePreviewUrls, setLivePreviewUrls] = useState<Record<string, string>>({})
    const [generatingAdvanced, setGeneratingAdvanced] = useState(false)
    const [activeAsyncJob, setActiveAsyncJob] = useState<{
        reportId: string
        jobId?: string | null
        status: string
        fileName: string
        format: string
    } | null>(null)
    const [lastGeneratedReport, setLastGeneratedReport] = useState<{
        id: string
        fileName: string
        format: string
        sizeBytes: number
    } | null>(null)
    const [exportStatus, setExportStatus] = useState<{ kind: 'success' | 'error'; message: string } | null>(null)

    const [backendPreview, setBackendPreview] = useState<any | null>(null)
    const [loadingPreview, setLoadingPreview] = useState(false)

    const [reportHistory, setReportHistory] = useState<BackendReportHistoryItem[]>([])
    const [historyTotal, setHistoryTotal] = useState(0)
    const [historyLoading, setHistoryLoading] = useState(false)
    const [historyError, setHistoryError] = useState<string | null>(null)
    const [historyControls, setHistoryControls] = useState<HistoryQueryControls>({
        q: '',
        reportKind: '',
        format: '',
        status: '',
        sortBy: 'created_at',
        sortDir: 'desc',
        page: 1,
        pageSize: 8,
    })

    const { mode: uiStateMode, resetMode } = useUiState()

    const loadReportHistory = useCallback(async () => {
        if (!getStoredAccessToken()) {
            setReportHistory([])
            setHistoryTotal(0)
            return
        }
        setHistoryLoading(true)
        setHistoryError(null)
        try {
            const res = await getReportsPagedApi({
                q: historyControls.q || undefined,
                report_kind: historyControls.reportKind || undefined,
                format: historyControls.format || undefined,
                status: historyControls.status || undefined,
                sort_by: historyControls.sortBy,
                sort_dir: historyControls.sortDir,
                limit: historyControls.pageSize,
                offset: (historyControls.page - 1) * historyControls.pageSize,
            })
            setReportHistory(res.items)
            setHistoryTotal(res.total)
        } catch (err: any) {
            setHistoryError(err?.message || 'Unable to load persisted report history.')
        } finally {
            setHistoryLoading(false)
        }
    }, [historyControls])

    useEffect(() => {
        if (!canGenerateReports || !getStoredAccessToken()) return
        let cancelled = false
        getSitesApi()
            .then(list => {
                if (!cancelled && Array.isArray(list)) {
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
        if (canCompanyAggregate) {
            getCompaniesApi()
                .then(list => {
                    if (!cancelled && Array.isArray(list)) {
                        setCompanies(list.map(c => ({ id: c.id, name: c.name })))
                    }
                })
                .catch(() => {})
        }
        return () => {
            cancelled = true
        }
    }, [canGenerateReports, canCompanyAggregate, currentUser.siteId])

    useEffect(() => {
        loadReportHistory()
    }, [loadReportHistory])

    // Poll active async report job until completed or failed
    useEffect(() => {
        if (!activeAsyncJob || !['queued', 'processing'].includes(activeAsyncJob.status.toLowerCase())) {
            return
        }
        let cancelled = false
        const timer = setInterval(async () => {
            try {
                const updated = await getReportDetailApi(activeAsyncJob.reportId)
                if (cancelled) return
                const st = String(updated?.status || 'completed').toLowerCase()
                setActiveAsyncJob(prev => (prev ? { ...prev, status: st } : null))
                if (st === 'completed' || st === 'failed') {
                    clearInterval(timer)
                    loadReportHistory()
                    if (st === 'completed') {
                        setLastGeneratedReport({
                            id: updated.id,
                            fileName: updated.file_name || activeAsyncJob.fileName,
                            format: (updated.format || activeAsyncJob.format).toUpperCase(),
                            sizeBytes: updated.file_size_bytes || 0,
                        })
                        setExportStatus({
                            kind: 'success',
                            message: `Async report ${updated.id.slice(0, 8)} completed and ready for download.`,
                        })
                    } else {
                        setExportStatus({
                            kind: 'error',
                            message: updated.summary || 'Async report generation failed.',
                        })
                    }
                }
            } catch {
                // Keep polling briefly on transient network hiccup
            }
        }, 1800)
        return () => {
            cancelled = true
            clearInterval(timer)
        }
    }, [activeAsyncJob, loadReportHistory])

    const availableSites = useMemo(() => {
        if (periodSites.length > 0) return periodSites
        if (currentUser.siteId) {
            return DEMO_SITES.filter(s => s.id === currentUser.siteId)
        }
        return DEMO_SITES
    }, [periodSites, currentUser.siteId])

    const inferredSearchUserId = useMemo(() => {
        const trimmed = searchQuery.trim()
        if (!trimmed) return ''
        const qLow = trimmed.toLowerCase()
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
        if (UUID_RE.test(trimmed)) {
            return trimmed
        }
        return ''
    }, [searchQuery, users, visibleInspections])

    const effectivePeriodUserId = (periodUserId.trim() || inferredSearchUserId).trim()

    const filteredInspections = useMemo(
        () =>
            filterScopedInspections(visibleInspections, users, {
                siteId:
                    dataScope === 'site' || dataScope === 'filtered_recent'
                        ? periodSiteId || undefined
                        : undefined,
                zone: zoneFilter || undefined,
                fromDate: fromDate || undefined,
                toDate: toDate || undefined,
                userId: periodUserId || undefined,
                searchQuery,
            }),
        [visibleInspections, users, dataScope, periodSiteId, zoneFilter, fromDate, toDate, periodUserId, searchQuery],
    )

    const selectedInspection =
        filteredInspections.find(item => item.id === selectedId) ?? filteredInspections[0]

    useEffect(() => {
        if (initialInspectionId) setSelectedId(initialInspectionId)
    }, [initialInspectionId])

    const selectedReportOption = useMemo(
        () => REPORT_TYPE_OPTIONS.find(r => r.id === reportKind) ?? REPORT_TYPE_OPTIONS[0],
        [reportKind],
    )
    useEffect(() => {
        if (!selectedReportOption.supportedFormats.includes(exportFormat)) {
            setExportFormat(selectedReportOption.supportedFormats[0])
        }
    }, [selectedReportOption, exportFormat])

    useEffect(() => {
        const token = getStoredAccessToken()
        const isUuid = Boolean(selectedInspection?.id && UUID_RE.test(selectedInspection.id))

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

    const buildAdvancedPayload = useCallback(
        (formatOverride?: AdvancedReportFormat, requestId?: string): AdvancedReportRequestPayload => {
            const validSiteUuids = selectedSiteIds.filter(id => UUID_RE.test(id))
            const validSiteUuid = periodSiteId && UUID_RE.test(periodSiteId) ? periodSiteId : undefined
            const validCompUuid =
                canCompanyAggregate && selectedCompanyId && UUID_RE.test(selectedCompanyId)
                    ? selectedCompanyId
                    : undefined
            const validMultiInsp = selectedInspectionIds.filter(id => UUID_RE.test(id))
            const validInspUuid =
                dataScope === 'inspection' && selectedInspection?.id && UUID_RE.test(selectedInspection.id)
                    ? selectedInspection.id
                    : undefined
            const validUserUuid =
                effectivePeriodUserId && UUID_RE.test(effectivePeriodUserId)
                    ? effectivePeriodUserId
                    : undefined

            return {
                report_kind: reportKind,
                format: formatOverride || exportFormat,
                scope: dataScope,
                company_id: validCompUuid,
                site_id: dataScope !== 'inspection' && validSiteUuids.length === 0 ? validSiteUuid : undefined,
                site_ids: dataScope === 'site' && validSiteUuids.length > 0 ? validSiteUuids : undefined,
                inspection_id: dataScope === 'inspection' && validMultiInsp.length === 0 ? validInspUuid : undefined,
                inspection_ids:
                    dataScope === 'inspection' && validMultiInsp.length > 0 ? validMultiInsp : undefined,
                zone: zoneFilter.trim() || undefined,
                from_date: fromDate || undefined,
                to_date: toDate || undefined,
                severity: severityFilter !== 'all' ? severityFilter : undefined,
                category: categoryFilter.trim() || undefined,
                compliance_status: complianceFilter !== 'ALL' ? complianceFilter : undefined,
                ticket_status: ticketStatusFilter !== 'all' ? ticketStatusFilter : undefined,
                user_id: validUserUuid,
                include_appendix: includeAppendix,
                detail_limit: 25,
                detail_offset: 0,
                async_mode: asyncMode,
                client_request_id: requestId || undefined,
            }
        },
        [
            reportKind,
            exportFormat,
            dataScope,
            canCompanyAggregate,
            selectedCompanyId,
            selectedSiteIds,
            periodSiteId,
            selectedInspectionIds,
            selectedInspection?.id,
            zoneFilter,
            fromDate,
            toDate,
            severityFilter,
            categoryFilter,
            complianceFilter,
            ticketStatusFilter,
            effectivePeriodUserId,
            includeAppendix,
            asyncMode,
        ],
    )

    useEffect(() => {
        const token = getStoredAccessToken()
        const hasRealTarget =
            dataScope === 'site' ||
            dataScope === 'company' ||
            dataScope === 'filtered_recent' ||
            dataScope === 'current_upload' ||
            selectedInspectionIds.some(id => UUID_RE.test(id)) ||
            Boolean(selectedInspection?.id && UUID_RE.test(selectedInspection.id))
        if (!token || !hasRealTarget || uiStateMode !== 'normal') {
            setBackendPreview(null)
            return
        }
        let cancelled = false
        setLoadingPreview(true)
        previewAdvancedReportApi(buildAdvancedPayload())
            .then(data => {
                if (!cancelled && data && typeof data === 'object' && 'report_kind' in data) {
                    setBackendPreview(data)
                }
            })
            .catch(() => {
                if (!cancelled) setBackendPreview(null)
            })
            .finally(() => {
                if (!cancelled) setLoadingPreview(false)
            })
        return () => {
            cancelled = true
        }
    }, [buildAdvancedPayload, dataScope, selectedInspection?.id, selectedInspectionIds, uiStateMode, retryNonce])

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

        const dbAnswers: ChecklistAnswer[] =
            Array.isArray(liveDetail.findings) && liveDetail.findings.length > 0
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

    const availableZones = useMemo(() => {
        const zones = new Set<string>()
        for (const insp of visibleInspections) {
            if (insp.zone) zones.add(insp.zone)
        }
        const dets = backendPreview?.payload?.detections || liveDetail?.detections || []
        for (const d of dets) {
            if (d?.zone && d.zone !== 'Unspecified') zones.add(d.zone)
        }
        return Array.from(zones).sort()
    }, [visibleInspections, backendPreview, liveDetail])

    const effectiveScopedLocalInspections = useMemo(() => {
        if (dataScope === 'inspection') {
            if (selectedInspectionIds.length > 0) {
                const chosen = new Set(selectedInspectionIds)
                return filteredInspections.filter(i => chosen.has(i.id))
            }
            return selectedInspection ? [selectedInspection] : []
        }
        if (dataScope === 'current_upload') return filteredInspections.slice(0, 1)
        if (selectedSiteIds.length > 0 && dataScope === 'site') {
            const siteSet = new Set(selectedSiteIds)
            return filteredInspections.filter(i => siteSet.has(i.siteId))
        }
        return filteredInspections
    }, [dataScope, selectedInspectionIds, selectedInspection, filteredInspections, selectedSiteIds])

    const localPerformance = useMemo(() => {
        const detCount =
            backendPreview?.detections_count ??
            (Array.isArray(liveDetail?.detections) ? liveDetail.detections.length : 0)
        return buildLocalAggregatedPerformance(
            effectiveScopedLocalInspections,
            findings,
            correctiveActions,
            detCount,
        )
    }, [effectiveScopedLocalInspections, findings, correctiveActions, backendPreview, liveDetail])

    const companyNameLabel =
        backendPreview?.company_name ||
        companies.find(c => c.id === selectedCompanyId)?.name ||
        currentUser.companyName ||
        'SiteSense Organization'
    const siteNameLabel =
        backendPreview?.site_name ||
        (dataScope === 'inspection' && selectedInspectionIds.length <= 1 && report
            ? report.siteName
            : periodSiteId
              ? availableSites.find(s => s.id === periodSiteId)?.name || 'Selected Site'
              : 'All Accessible Sites')
    const includedSiteNames: string[] =
        backendPreview?.included_site_names ||
        Array.from(
            new Set(
                effectiveScopedLocalInspections
                    .map(i => availableSites.find(s => s.id === i.siteId)?.name || i.siteId)
                    .filter(Boolean),
            ),
        )
    const dateRangeLabel =
        backendPreview?.date_range_label ||
        (fromDate || toDate ? `${fromDate || 'Beginning'} to ${toDate || 'Present'}` : 'All available dates')

    const previewSummary = useMemo(() => {
        if (backendPreview) {
            return {
                sitesCount: backendPreview.included_sites_count ?? includedSiteNames.length,
                inspections: backendPreview.inspections_count,
                detections: backendPreview.detections_count,
                findings: backendPreview.findings_count,
                violations: backendPreview.confirmed_violations_count,
                complianceDisplay:
                    backendPreview.compliance_percentage_display ||
                    (backendPreview.compliance_percentage !== null && backendPreview.compliance_percentage !== undefined
                        ? `${backendPreview.compliance_percentage}%`
                        : 'N/A'),
                evidence: backendPreview.evidence_count,
                pending: backendPreview.pending_processing_count,
                failed: backendPreview.failed_processing_count,
                warnings: backendPreview.warnings as string[],
            }
        }
        const pending = effectiveScopedLocalInspections.filter(i => i.status !== 'Completed').length
        const evCount = report?.evidence.length ?? 0
        const warnings: string[] = []
        if (effectiveScopedLocalInspections.length === 0) {
            warnings.push('No inspections match your selected scope/filters.')
        }
        if (evCount === 0) warnings.push('No visual evidence assets available in this selection.')
        if ((report?.findings.length ?? 0) === 0) {
            warnings.push('No confirmed findings recorded; raw AI detections alone are never counted as violations.')
        }
        if (pending > 0) warnings.push(`${pending} inspection(s) are not yet completed/processed.`)
        const localDenom = localPerformance.passedFindings + localPerformance.confirmedViolations
        return {
            sitesCount: includedSiteNames.length || (report ? 1 : 0),
            inspections: effectiveScopedLocalInspections.length,
            detections: Array.isArray(liveDetail?.detections) ? liveDetail.detections.length : 0,
            findings: localPerformance.totalFindings,
            violations: localPerformance.confirmedViolations,
            complianceDisplay:
                localDenom > 0
                    ? `${Math.round((localPerformance.passedFindings / localDenom) * 1000) / 10}%`
                    : 'N/A',
            evidence: evCount,
            pending,
            failed: 0,
            warnings,
        }
    }, [backendPreview, includedSiteNames.length, effectiveScopedLocalInspections, report, liveDetail, localPerformance])

    const triggerBlobDownload = (blob: Blob, fileName: string) => {
        const blobUrl = URL.createObjectURL(blob)
        const link = document.createElement('a')
        link.href = blobUrl
        link.download = fileName
        document.body.appendChild(link)
        link.click()
        link.remove()
        setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
    }

    const handleGenerateAdvancedReport = async () => {
        if (!canGenerateReports) {
            setExportStatus({
                kind: 'error',
                message: 'Your role does not have permission to generate or download reports.',
            })
            return
        }
        const token = getStoredAccessToken()
        if (!token) {
            setExportStatus({
                kind: 'error',
                message: `Authentication required to export the ${exportFormat.toUpperCase()} report. Please sign in again.`,
            })
            return
        }
        if (generatingAdvanced) return
        setGeneratingAdvanced(true)
        setExportStatus(null)
        try {
            const reqId = `gen-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
            const payload = buildAdvancedPayload(exportFormat, reqId)
            const generated = await generateAdvancedReportApi(payload)
            const st = String(generated?.status || 'completed').toLowerCase()
            const fname =
                generated.file_name ||
                `SiteSense_${reportKind}_${String(generated.id || '').slice(0, 8)}.${exportFormat}`

            if (st === 'queued' || st === 'processing') {
                setActiveAsyncJob({
                    reportId: generated.id,
                    jobId: generated.job_id,
                    status: st,
                    fileName: fname,
                    format: exportFormat.toUpperCase(),
                })
                setExportStatus({
                    kind: 'success',
                    message: `Report job ${String(generated.id).slice(0, 8)} queued (${st}). Polling until ready for download...`,
                })
                loadReportHistory()
                return
            }

            setLastGeneratedReport({
                id: generated.id,
                fileName: fname,
                format: exportFormat.toUpperCase(),
                sizeBytes: generated.file_size_bytes || 0,
            })
            setExportStatus({
                kind: 'success',
                message: `Generated ${selectedReportOption.shortLabel} (${exportFormat.toUpperCase()}) — Report ID ${String(generated.id).slice(0, 8)} is ready for download.`,
            })
            loadReportHistory()
        } catch (err: any) {
            setExportStatus({
                kind: 'error',
                message: err?.message || 'Report generation failed.',
            })
        } finally {
            setGeneratingAdvanced(false)
        }
    }

    const handleDownloadLastGenerated = async () => {
        if (!lastGeneratedReport) return
        const token = getStoredAccessToken()
        if (!token) return
        try {
            const resp = await fetch(`${API_BASE_URL}/reports/${lastGeneratedReport.id}/download`, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (!resp.ok) throw new Error(`Download failed (${resp.status})`)
            const blob = await resp.blob()
            triggerBlobDownload(blob, lastGeneratedReport.fileName)
        } catch (err: any) {
            setExportStatus({ kind: 'error', message: err?.message || 'Download failed.' })
        }
    }

    const activeExtraFilterCount =
        (searchQuery.trim() ? 1 : 0) +
        (zoneFilter ? 1 : 0) +
        (severityFilter !== 'all' ? 1 : 0) +
        (categoryFilter.trim() ? 1 : 0) +
        (complianceFilter !== 'ALL' ? 1 : 0) +
        (ticketStatusFilter !== 'all' ? 1 : 0) +
        (periodUserId.trim() ? 1 : 0) +
        (selectedSiteIds.length > 0 ? 1 : 0) +
        (selectedInspectionIds.length > 0 ? 1 : 0)

    const reportTabs: { id: ReportTab; label: string }[] = [
        { id: 'inspection', label: 'Compliance & Inspection Reports' },
        { id: 'detections', label: 'Detection Report' },
    ]

    const roleTheme = getRoleTheme(currentUser.role)

    return (
        <div className="space-y-5">
            <div
                className={`flex flex-wrap items-center justify-between gap-4 rounded-[24px] p-5 text-slate-900 shadow-[0_8px_28px_rgba(15,23,42,0.06)] ring-1 ring-white/70 sm:p-6 ${roleTheme.softGradientClass}`}
            >
                <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                        Report Viewer
                    </p>
                    <h2 className="mt-1 text-xl font-bold tracking-tight">Reports</h2>
                    <p className="mt-1 text-sm text-slate-600">
                        Consolidated Company · Site · Inspection Deliverables
                    </p>
                </div>
                <TabPill
                    tabs={reportTabs}
                    activeTab={activeReportTab}
                    onChange={setActiveReportTab}
                    ariaLabel="Report views"
                    glide
                />
            </div>

            {activeReportTab === 'detections' ? (
                <DetectionReportPage
                    key={selectedInspection?.id ?? 'detections'}
                    initialInspectionId={selectedInspection?.id}
                    onOpenReviewQueue={onOpenReviewQueue}
                />
            ) : (
                <>
                    {/* Report Configuration: Type, Scope & Format */}
                    <section
                        aria-label="Report Configuration"
                        className="report-controls rounded-[24px] border border-slate-200/80 bg-white p-5 shadow-[0_10px_36px_rgba(15,23,42,0.06)] sm:p-6"
                    >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <h2 className="text-sm font-semibold text-slate-900">Report Type</h2>
                            <span className="text-xs text-slate-500">
                                Concise enterprise reporting with verified DB metrics
                            </span>
                        </div>

                        <div className="mt-3 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
                            {REPORT_TYPE_OPTIONS.map(opt => {
                                const active = reportKind === opt.id
                                return (
                                    <button
                                        key={opt.id}
                                        type="button"
                                        aria-pressed={active}
                                        onClick={() => setReportKind(opt.id)}
                                        className={`rounded-2xl border p-4 text-left transition ${
                                            active
                                                ? `${roleTheme.gradientClass} border-transparent text-white shadow-md`
                                                : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/80'
                                        }`}
                                    >
                                        <div className="flex items-start justify-between gap-1.5">
                                            <span className={`text-xs font-semibold ${active ? 'text-white' : 'text-slate-900'}`}>
                                                {opt.label}
                                            </span>
                                            {opt.defaultBadge && (
                                                <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold text-white ${active ? 'bg-white/20' : 'bg-blue-600'}`}>
                                                    {opt.defaultBadge}
                                                </span>
                                            )}
                                        </div>
                                        <p className={`mt-1 line-clamp-2 text-[11px] leading-snug ${active ? 'text-white/80' : 'text-slate-500'}`}>
                                            {opt.description}
                                        </p>
                                    </button>
                                )
                            })}
                        </div>

                        <div className="mt-4 grid gap-4 border-t border-slate-100 pt-4 lg:grid-cols-12">
                            <div className="lg:col-span-7">
                                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                                    Data Scope
                                </p>
                                <div className="flex flex-wrap gap-2">
                                    {REPORT_SCOPE_OPTIONS.map(opt => {
                                        const restricted = Boolean(opt.adminOnly && !canCompanyAggregate)
                                        const active = dataScope === opt.id
                                        return (
                                            <button
                                                key={opt.id}
                                                type="button"
                                                title={opt.description}
                                                disabled={restricted}
                                                aria-pressed={active}
                                                onClick={() => setDataScope(opt.id)}
                                                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                                                    active
                                                        ? `${roleTheme.gradientClass} border-transparent text-white shadow-xs`
                                                        : 'border-slate-200 bg-slate-50/70 text-slate-700 hover:bg-slate-100'
                                                } disabled:cursor-not-allowed disabled:opacity-45`}
                                            >
                                                <span>{opt.label}</span>
                                                {opt.adminOnly && (
                                                    <span
                                                        className={`rounded px-1 py-0.2 text-[10px] font-semibold ${
                                                            active
                                                                ? 'bg-blue-500 text-white'
                                                                : 'bg-slate-200/80 text-slate-600'
                                                        }`}
                                                    >
                                                        Admin
                                                    </span>
                                                )}
                                            </button>
                                        )
                                    })}
                                </div>
                            </div>

                            <div className="lg:col-span-5">
                                <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                                    Output Format
                                </p>
                                <div className="flex flex-wrap gap-2">
                                    {REPORT_FORMAT_OPTIONS.map(fmt => {
                                        const supported = selectedReportOption.supportedFormats.includes(fmt.id)
                                        const active = exportFormat === fmt.id
                                        const Icon =
                                            fmt.id === 'xlsx'
                                                ? FileSpreadsheet
                                                : fmt.id === 'json'
                                                  ? FileJson
                                                  : FileText
                                        return (
                                            <button
                                                key={fmt.id}
                                                type="button"
                                                title={fmt.description}
                                                disabled={!supported}
                                                aria-pressed={active}
                                                onClick={() => setExportFormat(fmt.id)}
                                                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                                                    active
                                                        ? 'border-slate-900 bg-slate-900 text-white shadow-xs'
                                                        : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                                                } disabled:cursor-not-allowed disabled:opacity-40`}
                                            >
                                                <Icon size={14} />
                                                <span>{fmt.label}</span>
                                            </button>
                                        )
                                    })}
                                </div>
                            </div>
                        </div>
                    </section>

                    {/* Essential Filters + Collapsible More Filters */}
                    <section
                        aria-label="Report Filters"
                        className="report-controls rounded-[24px] border border-slate-200/80 bg-white p-5 shadow-[0_10px_36px_rgba(15,23,42,0.06)] sm:p-6"
                    >
                        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                            <div>
                                <h2 className="text-sm font-semibold text-slate-900">Scope & Filters</h2>
                                <p className="text-xs text-slate-500">
                                    {filteredInspections.length} inspection
                                    {filteredInspections.length === 1 ? '' : 's'} available within your access scope
                                </p>
                            </div>
                            <div className="flex items-center gap-2">
                                <button
                                    type="button"
                                    onClick={() => setShowMoreFilters(prev => !prev)}
                                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                                        showMoreFilters || activeExtraFilterCount > 0
                                            ? 'border-blue-200 bg-blue-50 text-blue-700'
                                            : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                                    }`}
                                >
                                    <SlidersHorizontal size={13} />
                                    <span>
                                        More Filters
                                        {activeExtraFilterCount > 0 ? ` (${activeExtraFilterCount})` : ''}
                                    </span>
                                    {showMoreFilters ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                                </button>
                                <button
                                    type="button"
                                    onClick={() => {
                                        setPeriodSiteId('')
                                        setZoneFilter('')
                                        setFromDate('')
                                        setToDate('')
                                        setSeverityFilter('all')
                                        setCategoryFilter('')
                                        setComplianceFilter('ALL')
                                        setTicketStatusFilter('all')
                                        setPeriodUserId('')
                                        setSearchQuery('')
                                        setSelectedSiteIds([])
                                        setSelectedInspectionIds([])
                                    }}
                                    className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
                                >
                                    Reset
                                </button>
                            </div>
                        </div>

                        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                            <div>
                                <label
                                    htmlFor="report-inspection"
                                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                >
                                    Select inspection
                                </label>
                                <select
                                    id="report-inspection"
                                    value={selectedInspection?.id ?? ''}
                                    onChange={event => setSelectedId(event.target.value)}
                                    disabled={dataScope !== 'inspection'}
                                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none disabled:bg-slate-50 disabled:text-slate-400"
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
                                    htmlFor="report-period-site"
                                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                >
                                    Site Scope
                                </label>
                                <select
                                    id="report-period-site"
                                    value={periodSiteId}
                                    onChange={e => setPeriodSiteId(e.target.value)}
                                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                >
                                    <option value="">All Accessible Sites</option>
                                    {availableSites.map(s => (
                                        <option key={s.id} value={s.id}>
                                            {s.name}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            <div>
                                <label
                                    htmlFor="report-from-date"
                                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                >
                                    From Date
                                </label>
                                <input
                                    id="report-from-date"
                                    type="date"
                                    value={fromDate}
                                    onChange={e => setFromDate(e.target.value)}
                                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                />
                            </div>

                            <div>
                                <label
                                    htmlFor="report-to-date"
                                    className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                >
                                    To Date
                                </label>
                                <input
                                    id="report-to-date"
                                    type="date"
                                    value={toDate}
                                    onChange={e => setToDate(e.target.value)}
                                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                />
                            </div>
                        </div>

                        {showMoreFilters && (
                            <div className="mt-4 space-y-3 border-t border-slate-100 pt-4">
                                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                                    <div>
                                        <label
                                            htmlFor="report-search"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Filter reports
                                        </label>
                                        <input
                                            id="report-search"
                                            type="text"
                                            value={searchQuery}
                                            onChange={event => setSearchQuery(event.target.value)}
                                            placeholder="Title, inspection ID, or inspector..."
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        />
                                    </div>

                                    {canCompanyAggregate && companies.length > 1 && (
                                        <div>
                                            <label
                                                htmlFor="report-company-filter"
                                                className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                            >
                                                Company
                                            </label>
                                            <select
                                                id="report-company-filter"
                                                value={selectedCompanyId}
                                                onChange={e => setSelectedCompanyId(e.target.value)}
                                                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                            >
                                                <option value="">Authorized Company</option>
                                                {companies.map(c => (
                                                    <option key={c.id} value={c.id}>
                                                        {c.name}
                                                    </option>
                                                ))}
                                            </select>
                                        </div>
                                    )}

                                    <div>
                                        <label
                                            htmlFor="report-zone-filter"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Operational Zone
                                        </label>
                                        <select
                                            id="report-zone-filter"
                                            value={zoneFilter}
                                            onChange={e => setZoneFilter(e.target.value)}
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        >
                                            <option value="">All Zones</option>
                                            {availableZones.map(z => (
                                                <option key={z} value={z}>
                                                    {z}
                                                </option>
                                            ))}
                                        </select>
                                    </div>

                                    <div>
                                        <label
                                            htmlFor="report-severity-filter"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Finding Severity
                                        </label>
                                        <select
                                            id="report-severity-filter"
                                            value={severityFilter}
                                            onChange={e => setSeverityFilter(e.target.value)}
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        >
                                            <option value="all">All Severities</option>
                                            <option value="critical">Critical</option>
                                            <option value="high">High</option>
                                            <option value="medium">Medium</option>
                                            <option value="low">Low</option>
                                        </select>
                                    </div>

                                    <div>
                                        <label
                                            htmlFor="report-compliance-filter"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Compliance Status
                                        </label>
                                        <select
                                            id="report-compliance-filter"
                                            value={complianceFilter}
                                            onChange={e => setComplianceFilter(e.target.value)}
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        >
                                            <option value="ALL">All (PASS / FAIL / REVIEW)</option>
                                            <option value="PASS">PASS</option>
                                            <option value="FAIL">FAIL (Violations)</option>
                                            <option value="REVIEW">REVIEW</option>
                                        </select>
                                    </div>

                                    <div>
                                        <label
                                            htmlFor="report-category-filter"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Violation Category / Rule
                                        </label>
                                        <input
                                            id="report-category-filter"
                                            type="text"
                                            value={categoryFilter}
                                            onChange={e => setCategoryFilter(e.target.value)}
                                            placeholder="e.g. helmet, ppe, clearance..."
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        />
                                    </div>

                                    <div>
                                        <label
                                            htmlFor="report-ticket-status-filter"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Corrective Action Status
                                        </label>
                                        <select
                                            id="report-ticket-status-filter"
                                            value={ticketStatusFilter}
                                            onChange={e => setTicketStatusFilter(e.target.value)}
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
                                        >
                                            <option value="all">All Action Statuses</option>
                                            <option value="proposed">Proposed</option>
                                            <option value="approved">Approved</option>
                                            <option value="resolved">Resolved / Closed</option>
                                            <option value="rejected">Rejected</option>
                                        </select>
                                    </div>

                                    <div>
                                        <label
                                            htmlFor="report-period-user"
                                            className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500"
                                        >
                                            Inspector / User ID
                                        </label>
                                        <input
                                            id="report-period-user"
                                            type="text"
                                            list="report-period-users-list"
                                            value={periodUserId || inferredSearchUserId}
                                            onChange={e => setPeriodUserId(e.target.value)}
                                            placeholder="All users (or select)"
                                            className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-500 focus:outline-none"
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

                                {dataScope === 'site' && availableSites.length > 1 && (
                                    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                                        <p className="text-xs font-semibold text-slate-700">
                                            Multi-Site Selection ({selectedSiteIds.length > 0 ? `${selectedSiteIds.length} selected` : 'All matching sites'}):
                                        </p>
                                        <div className="mt-2 flex flex-wrap gap-1.5">
                                            {availableSites.map(s => {
                                                const picked = selectedSiteIds.includes(s.id)
                                                return (
                                                    <button
                                                        key={s.id}
                                                        type="button"
                                                        aria-pressed={picked}
                                                        onClick={() =>
                                                            setSelectedSiteIds(prev =>
                                                                prev.includes(s.id) ? prev.filter(x => x !== s.id) : [...prev, s.id],
                                                            )
                                                        }
                                                        className={`rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                                                            picked
                                                                ? 'border-blue-600 bg-blue-600 text-white'
                                                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                                                        }`}
                                                    >
                                                        {s.name}
                                                    </button>
                                                )
                                            })}
                                        </div>
                                    </div>
                                )}

                                {dataScope === 'inspection' && filteredInspections.length > 1 && (
                                    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                                        <p className="text-xs font-semibold text-slate-700">
                                            Combine Inspections ({selectedInspectionIds.length > 0 ? `${selectedInspectionIds.length} selected` : 'single selected inspection'}):
                                        </p>
                                        <div className="mt-2 flex max-h-24 flex-wrap gap-1.5 overflow-y-auto">
                                            {filteredInspections.slice(0, 20).map(insp => {
                                                const picked = selectedInspectionIds.includes(insp.id)
                                                return (
                                                    <button
                                                        key={insp.id}
                                                        type="button"
                                                        aria-pressed={picked}
                                                        onClick={() =>
                                                            setSelectedInspectionIds(prev =>
                                                                prev.includes(insp.id) ? prev.filter(x => x !== insp.id) : [...prev, insp.id],
                                                            )
                                                        }
                                                        className={`rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                                                            picked
                                                                ? 'border-blue-600 bg-blue-600 text-white'
                                                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                                                        }`}
                                                    >
                                                        {insp.title}
                                                    </button>
                                                )
                                            })}
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}
                    </section>

                    {/* Consolidated Preview Summary + Single Export Action */}
                    <div className="report-controls grid gap-5 lg:grid-cols-12">
                        <section
                            aria-label="Report Scope Summary"
                            className="rounded-[24px] border border-slate-200/80 bg-white p-5 shadow-[0_10px_36px_rgba(15,23,42,0.06)] sm:p-6 lg:col-span-8"
                        >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <div>
                                    <h2 className="text-sm font-semibold text-slate-900">
                                        Report Scope Summary
                                    </h2>
                                    <p className="text-xs text-slate-500">
                                        {companyNameLabel} · {previewSummary.sitesCount} site(s) ({siteNameLabel}) · {dateRangeLabel}
                                    </p>
                                </div>
                                {loadingPreview && (
                                    <span className="text-xs text-blue-600">Syncing counts...</span>
                                )}
                            </div>

                            <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-5">
                                <div className="rounded-2xl border border-slate-100 bg-slate-50/80 p-3.5">
                                    <p className="text-[11px] font-medium text-slate-500">Inspections</p>
                                    <p className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">{previewSummary.inspections}</p>
                                </div>
                                <div className="rounded-2xl border border-emerald-100 bg-emerald-50/60 p-3.5">
                                    <p className="text-[11px] font-medium text-emerald-700">Compliance</p>
                                    <p className="mt-1 text-xl font-extrabold tracking-tight text-emerald-900">{previewSummary.complianceDisplay}</p>
                                </div>
                                <div className="rounded-2xl border border-slate-100 bg-slate-50/80 p-3.5">
                                    <p className="text-[11px] font-medium text-slate-500">Confirmed Violations</p>
                                    <p className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">
                                        {previewSummary.violations}
                                        <span className="ml-1 text-[11px] font-normal text-slate-400">
                                            / {previewSummary.findings}
                                        </span>
                                    </p>
                                </div>
                                <div className="rounded-2xl border border-slate-100 bg-slate-50/80 p-3.5">
                                    <p className="text-[11px] font-medium text-slate-500">AI Detections</p>
                                    <p className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">{previewSummary.detections}</p>
                                </div>
                                <div className="rounded-2xl border border-slate-100 bg-slate-50/80 p-3.5">
                                    <p className="text-[11px] font-medium text-slate-500">Evidence Files</p>
                                    <p className="mt-1 text-xl font-extrabold tracking-tight text-slate-900">
                                        {previewSummary.evidence}
                                    </p>
                                    {(previewSummary.pending > 0 || previewSummary.failed > 0) && (
                                        <p className="mt-0.5 text-[10px] font-medium text-amber-700">
                                            {previewSummary.failed > 0
                                                ? `${previewSummary.failed} processing failure(s)`
                                                : `${previewSummary.pending} processing item(s) pending`}
                                        </p>
                                    )}
                                </div>
                            </div>

                            {previewSummary.warnings.length > 0 && (
                                <div className="mt-3 rounded-lg border border-amber-200/80 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-900">
                                    <p className="flex items-center gap-1.5 font-semibold">
                                        <AlertTriangle size={13} />
                                        Audit Notes
                                    </p>
                                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px]">
                                        {previewSummary.warnings.slice(0, 3).map((w, idx) => (
                                            <li key={idx}>{w}</li>
                                        ))}
                                    </ul>
                                </div>
                            )}
                        </section>

                        <section
                            aria-label="Export Deliverable"
                            className={`flex flex-col justify-between rounded-[24px] p-5 text-white shadow-[0_12px_36px_rgba(15,23,42,0.14)] sm:p-6 lg:col-span-4 ${roleTheme.gradientClass}`}
                        >
                            <div>
                                <h2 className="text-sm font-semibold text-white">
                                    Export {selectedReportOption.shortLabel}
                                </h2>
                                <p className="mt-0.5 text-xs text-white/75">
                                    Generates a concise {exportFormat.toUpperCase()} deliverable for manual download.
                                </p>

                                <div className="mt-3 space-y-2 text-xs text-white/90">
                                    <label className="flex items-center gap-2">
                                        <input
                                            type="checkbox"
                                            checked={includeAppendix}
                                            onChange={e => setIncludeAppendix(e.target.checked)}
                                            className="rounded border-slate-300 text-blue-600"
                                        />
                                        Include full detection log & glossary appendix
                                    </label>
                                    <label className="flex items-center gap-2">
                                        <input
                                            type="checkbox"
                                            checked={asyncMode}
                                            onChange={e => setAsyncMode(e.target.checked)}
                                            className="rounded border-slate-300 text-blue-600"
                                        />
                                        Run in background (for large scopes)
                                    </label>
                                </div>
                            </div>

                            <div className="mt-4 space-y-2.5">
                                <button
                                    type="button"
                                    onClick={handleGenerateAdvancedReport}
                                    disabled={generatingAdvanced || !canGenerateReports}
                                    className="flex w-full items-center justify-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-semibold text-slate-900 shadow-xs transition hover:bg-white/90 disabled:cursor-not-allowed disabled:opacity-50"
                                >
                                    {exportFormat === 'xlsx' ? (
                                        <FileSpreadsheet size={15} />
                                    ) : exportFormat === 'json' ? (
                                        <FileJson size={15} />
                                    ) : (
                                        <FileText size={15} />
                                    )}
                                    {generatingAdvanced
                                        ? `Generating ${exportFormat.toUpperCase()}...`
                                        : exportFormat === 'pdf'
                                          ? 'Export PDF'
                                          : exportFormat === 'xlsx'
                                            ? 'Export Excel (.xlsx)'
                                            : 'Export JSON'}
                                </button>

                                {activeAsyncJob && (
                                    <div className="rounded-lg border border-blue-200 bg-blue-50 p-2.5 text-xs text-blue-900">
                                        <p className="flex items-center gap-1.5 font-semibold">
                                            <Clock size={14} />
                                            Job Status: {activeAsyncJob.status.toUpperCase()}
                                        </p>
                                        <p className="mt-0.5 text-[11px] text-blue-700">
                                            Report ID: {activeAsyncJob.reportId.slice(0, 8)} · {activeAsyncJob.fileName}
                                        </p>
                                    </div>
                                )}

                                {lastGeneratedReport && (
                                    <div className="flex items-center justify-between gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-900">
                                        <div className="min-w-0">
                                            <p className="flex items-center gap-1.5 truncate font-semibold">
                                                <CheckCircle2 size={14} className="shrink-0" />
                                                <span className="truncate">Ready: {lastGeneratedReport.fileName}</span>
                                            </p>
                                            <p className="mt-0.5 text-[11px] text-emerald-700">
                                                ID: {lastGeneratedReport.id.slice(0, 8)} · {lastGeneratedReport.format} ·{' '}
                                                {Math.max(1, Math.round(lastGeneratedReport.sizeBytes / 1024))} KB
                                            </p>
                                        </div>
                                        <button
                                            type="button"
                                            onClick={handleDownloadLastGenerated}
                                            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-emerald-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                                        >
                                            <Download size={12} />
                                            Download
                                        </button>
                                    </div>
                                )}
                            </div>
                        </section>
                    </div>

                    {exportStatus && (
                        <div
                            role={exportStatus.kind === 'error' ? 'alert' : 'status'}
                            className={`report-controls rounded-[20px] border px-4 py-3 text-xs font-medium ${
                                exportStatus.kind === 'error'
                                    ? 'border-red-200 bg-red-50 text-red-700'
                                    : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                            }`}
                        >
                            {exportStatus.message}
                        </div>
                    )}

                    {/* Non-happy Screen States (download-only interface never renders per-user report inline) */}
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
                    ) : !report &&
                      !isLoadingDetail &&
                      (effectiveScopedLocalInspections.length === 0 ||
                          (dataScope === 'inspection' && selectedInspectionIds.length === 0)) ? (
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
                    ) : null}

                    {/* Step 7 — Persisted Report History (Download on demand) */}
                    <ReportHistoryPanel
                        reports={reportHistory}
                        total={historyTotal}
                        loading={historyLoading}
                        error={historyError}
                        controls={historyControls}
                        onControlsChange={patch =>
                            setHistoryControls(prev => ({ ...prev, ...patch }))
                        }
                        onRefresh={loadReportHistory}
                        onStatusMessage={setExportStatus}
                        canDownload={canDownloadReports}
                    />
                </>
            )}
        </div>
    )
}
