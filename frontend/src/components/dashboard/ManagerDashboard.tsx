import { useEffect, useMemo, useState } from 'react'
import {
    Activity,
    AlertTriangle,
    ArrowRight,
    BarChart2,
    BarChart3,
    Check,
    CheckCircle2,
    ClipboardList,
    Clock3,
    HardHat,
    ListTodo,
    ShieldCheck,
    Sparkles,
    X,
} from 'lucide-react'
import {
    approveTicketApi,
    getFindingsApi,
    getInspectionsApi,
    getManagementDashboardApi,
    getReviewQueueApi,
    getRulesApi,
    getSitesApi,
    getStoredAccessToken,
    getTicketsApi,
    rejectTicketApi,
    type BackendManagementDashboard,
} from '../../api/client'
import {
    CORRECTIVE_ACTIONS,
    INSPECTIONS,
    INSPECTION_FINDINGS,
} from '../../data/inspectionData'
import { DEMO_SITES, type DemoSite, type DemoUser } from '../../data/users'
import { getReviewStatus } from '../../inspections/reviewUtils'
import type {
    CorrectiveAction,
    InspectionFinding,
    InspectionRecord,
} from '../../inspections/types'
import MetricCard from './MetricCard'
import { getRoleTheme } from '../../utils/roleTheme'
import ScreenState from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import { formatStandardDateTime } from '../../data/platformSettings'

type ManagerDashboardProps = {
    currentUser: DemoUser
    users: DemoUser[]
    inspections?: InspectionRecord[]
    findings?: InspectionFinding[]
    correctiveActions?: CorrectiveAction[]
    onNavigate?: (page: string) => void
}

type BackendTicket = {
    id: string
    finding_id?: string
    inspection_id?: string | null
    title?: string | null
    description?: string | null
    priority?: string | null
    status: string
    created_at?: string | null
}

type BackendFinding = {
    id: string
    inspection_id: string
    rule_id: string
    rule_name?: string | null
    status: string
    severity?: string | null
    reasoning?: string | null
    created_at?: string | null
}

type SiteComplianceRow = {
    siteId: string
    siteName: string
    compliance: number
    inspectionsCount: number
    violationsCount: number
    pendingCount: number
    riskScore?: number
}

type ViolationSlice = {
    label: string
    count: number
    percentage: number
    color: string
}

type RecentInspectionRow = {
    id: string
    displayId: string
    siteId: string
    siteName: string
    dateLabel: string
    compliance: number | null
    status: 'Pass' | 'Fail' | 'Pending'
    sortTime: number
}

const VIOLATION_COLORS = ['#ef4444', '#f97316', '#facc15', '#3b82f6', '#8b5cf6']

const CATEGORY_ORDER = [
    'No Hardhat',
    'No Safety Vest',
    'Walkway Blocked',
    'Fire Safety',
    'Other',
] as const

function classifyViolationCategory(text: string): string {
    const low = text.toLowerCase()
    if (low.includes('hardhat') || low.includes('helmet')) return 'No Hardhat'
    if (low.includes('vest') || low.includes('high-vis') || low.includes('ppe')) {
        return 'No Safety Vest'
    }
    if (
        low.includes('walkway') ||
        low.includes('aisle') ||
        low.includes('blocked') ||
        low.includes('obstacle') ||
        low.includes('housekeeping') ||
        low.includes('pallet')
    ) {
        return 'Walkway Blocked'
    }
    if (low.includes('fire') || low.includes('extinguisher') || low.includes('exit')) {
        return 'Fire Safety'
    }
    return 'Other'
}

function formatShortDate(iso?: string | null): string {
    return formatStandardDateTime(iso)
}

function formatInspectionDisplayId(record: InspectionRecord): string {
    if (record.serialNo != null) {
        return `INS-${1000 + record.serialNo}`
    }
    if (/^INS-\d+/i.test(record.id)) {
        return record.id
    }
    if (/^INS-\d+/i.test(record.title)) {
        return record.title
    }
    return `INS-${record.id.slice(0, 6).toUpperCase()}`
}

function computeInspectionCompliance(
    record: InspectionRecord,
    relatedFindings: BackendFinding[],
    localFindings: InspectionFinding[],
): number | null {
    if (typeof record.passRate === 'number' && Number.isFinite(record.passRate)) {
        const pct = record.passRate <= 1 && record.passRate > 0 ? record.passRate * 100 : record.passRate
        return Math.max(0, Math.min(100, Math.round(pct)))
    }

    const answers = record.answers ?? []
    if (answers.length > 0) {
        const passedCount = answers.filter((a) => a.result === 'Passed').length
        return Math.round((passedCount / answers.length) * 100)
    }

    if (relatedFindings.length > 0) {
        const passedCount = relatedFindings.filter((f) => f.status === 'pass').length
        return Math.round((passedCount / relatedFindings.length) * 100)
    }

    const matchedLocal = localFindings.filter((f) => f.inspectionId === record.id)
    if (matchedLocal.length > 0) {
        const resolvedCount = matchedLocal.filter(
            (f) => f.status === 'Resolved' || f.status === 'Verified' || f.ruleStatus === 'pass',
        ).length
        return Math.round((resolvedCount / matchedLocal.length) * 100)
    }

    return null
}

function resolveInspectionStatus(
    record: InspectionRecord,
    compliance: number | null,
    relatedFindings: BackendFinding[],
): 'Pass' | 'Fail' | 'Pending' {
    const hasFailedAnswer = (record.answers ?? []).some((a) => a.result === 'Failed')
    const hasFailedFinding = relatedFindings.some((f) => f.status === 'fail')
    const reviewStatus = getReviewStatus(record)

    if (
        record.status !== 'Completed' &&
        (reviewStatus === 'Pending' || reviewStatus === 'Under Review' || record.status === 'Scheduled' || record.status === 'In Progress')
    ) {
        return 'Pending'
    }
    if (hasFailedAnswer || hasFailedFinding || (compliance !== null && compliance < 80)) {
        return 'Fail'
    }
    if (record.status === 'Completed' && reviewStatus === 'Pending') {
        return 'Pending'
    }
    return 'Pass'
}

export default function ManagerDashboard({
    currentUser,
    users,
    inspections: propInspections,
    findings: propFindings,
    correctiveActions: propCorrectiveActions,
    onNavigate,
}: ManagerDashboardProps) {
    const { mode: uiStateMode, resetMode } = useUiState()
    const [taskStatusFilter, setTaskStatusFilter] = useState<'all' | 'In Progress' | 'Pending' | 'Review' | 'Done'>('all')
    const [reloadTick, setReloadTick] = useState(0)
    const hasToken = Boolean(getStoredAccessToken())

    const [selectedSiteId, setSelectedSiteId] = useState<string>('all')
    const [fromDate, setFromDate] = useState<string>('')
    const [toDate, setToDate] = useState<string>('')
    const [hoveredViolation, setHoveredViolation] = useState<string | null>(null)
    const [showTicketsModal, setShowTicketsModal] = useState(false)
    const [showSitePerfModal, setShowSitePerfModal] = useState(false)
    const [ticketActionLoadingId, setTicketActionLoadingId] = useState<string | null>(null)
    const [ticketActionMessage, setTicketActionMessage] = useState<{ type: 'success' | 'error'; message: string } | null>(null)

    const [remoteSites, setRemoteSites] = useState<DemoSite[]>([])
    const [remoteInspections, setRemoteInspections] = useState<InspectionRecord[] | null>(null)
    const [remoteFindings, setRemoteFindings] = useState<BackendFinding[]>([])
    const [remoteTickets, setRemoteTickets] = useState<BackendTicket[]>([])
    const [remoteReviewCount, setRemoteReviewCount] = useState<number>(0)
    const [ruleNameMap, setRuleNameMap] = useState<Record<string, string>>({})
    const [liveMetrics, setLiveMetrics] = useState<BackendManagementDashboard | null>(null)
    const [liveMetricsError, setLiveMetricsError] = useState<string | null>(null)

    useEffect(() => {
        const onRefresh = () => setReloadTick(t => t + 1)
        window.addEventListener('sitesense-notifications-refresh', onRefresh)
        return () => window.removeEventListener('sitesense-notifications-refresh', onRefresh)
    }, [])

    // DB-backed management figures (same endpoint as the admin Overview):
    // pass/fail rates, failing rules, site risk, pending reviews.
    useEffect(() => {
        const openApprovals = () => {
            try {
                sessionStorage.removeItem('sitesense_open_ticket_approvals')
            } catch {
                // Ignore storage errors
            }
            setShowTicketsModal(true)
        }
        try {
            if (sessionStorage.getItem('sitesense_open_ticket_approvals') === '1') {
                openApprovals()
            }
        } catch {
            // Ignore storage errors
        }
        window.addEventListener('sitesense-open-ticket-approvals', openApprovals)
        return () => {
            window.removeEventListener('sitesense-open-ticket-approvals', openApprovals)
        }
    }, [])

    useEffect(() => {
        if (!hasToken) return
        let cancelled = false
        getManagementDashboardApi({
            siteId: selectedSiteId,
            fromDate: fromDate || undefined,
            toDate: toDate || undefined,
        })
            .then(data => {
                if (!cancelled && data && typeof data.total === 'number') {
                    setLiveMetrics(data)
                    setLiveMetricsError(null)
                }
            })
            .catch((err: any) => {
                if (!cancelled) {
                    setLiveMetrics(null)
                    setLiveMetricsError(err?.message || 'Live management metrics unavailable.')
                }
            })
        return () => {
            cancelled = true
        }
    }, [hasToken, selectedSiteId, fromDate, toDate, reloadTick])

    useEffect(() => {
        if (!hasToken) return
        let cancelled = false

        // Fetch tickets independently so slow/unmocked secondary endpoints never block ticket approvals.
        getTicketsApi()
            .then((tks) => {
                if (!cancelled && Array.isArray(tks)) {
                    setRemoteTickets(tks)
                }
            })
            .catch(() => [])

        Promise.all([
            getSitesApi().catch(() => []),
            getInspectionsApi().catch(() => null),
            getFindingsApi().catch(() => []),
            getReviewQueueApi().catch(() => []),
            getRulesApi().catch(() => []),
        ]).then(([sites, insps, fnds, queue, rules]) => {
            if (cancelled) return
            if (Array.isArray(sites)) {
                setRemoteSites(sites)
            }
            if (Array.isArray(insps)) {
                setRemoteInspections(
                    insps.map((item: any) => {
                        const statusLow = String(item.status || '').toLowerCase()
                        const mappedStatus =
                            statusLow === 'completed'
                                ? 'Completed'
                                : statusLow === 'under_review' ||
                                    statusLow === 'submitted' ||
                                    statusLow === 'review'
                                    ? 'Under Review'
                                    : statusLow === 'processing' || statusLow === 'in_progress'
                                        ? 'In Progress'
                                        : 'Scheduled'
                        const rawSummary = String(item.summary || '').trim()
                        const summaryHead = rawSummary.split(':')[0].trim()
                        const parsedTitle =
                            summaryHead ||
                            (item.serial_no
                                ? `INS-${1000 + Number(item.serial_no)}`
                                : `Inspection ${String(item.id).slice(0, 8)}`)

                        return {
                            id: item.id,
                            serialNo: item.serial_no ?? null,
                            title: parsedTitle,
                            description: rawSummary || 'Synchronized inspection record',
                            type: 'Safety',
                            siteId: item.site_id,
                            siteName: item.site_name,
                            zone: 'Zone A',
                            status: mappedStatus,
                            passRate: item.pass_rate ?? null,
                            assignedToUserId: item.assigned_to_user_id || item.user_id || currentUser.id,
                            assignedByUserId: item.assigned_by_user_id || item.user_id || currentUser.id,
                            createdAt: item.created_at || new Date().toISOString(),
                            scheduledAt: item.created_at || new Date().toISOString(),
                            submittedAt:
                                mappedStatus === 'Under Review'
                                    ? item.updated_at || item.created_at || new Date().toISOString()
                                    : undefined,
                            completedAt:
                                mappedStatus === 'Completed'
                                    ? item.updated_at || item.created_at || new Date().toISOString()
                                    : undefined,
                            dueDate: item.due_date
                                ? String(item.due_date).slice(0, 10)
                                : item.created_at
                                    ? String(item.created_at).slice(0, 10)
                                    : new Date().toISOString().slice(0, 10),
                            answers: [],
                            observations: [],
                            findingIds: [],
                            evidenceIds: [],
                            reviewStatus:
                                mappedStatus === 'Completed'
                                    ? 'Approved'
                                    : mappedStatus === 'Under Review'
                                        ? 'Pending'
                                        : undefined,
                        }
                    }),
                )
            }
            if (Array.isArray(fnds)) {
                setRemoteFindings(fnds)
            }
            if (Array.isArray(queue)) {
                setRemoteReviewCount(queue.length)
            }
            if (Array.isArray(rules)) {
                const map: Record<string, string> = {}
                for (const r of rules) {
                    if (r?.id) map[String(r.id)] = r.name || r.category || r.description || String(r.id)
                }
                setRuleNameMap(map)
            }
        })

        return () => {
            cancelled = true
        }
    }, [hasToken, currentUser.id, reloadTick, propInspections?.length])

    const activeInspections = useMemo<InspectionRecord[]>(() => {
        if (remoteInspections !== null) return remoteInspections
        if (propInspections !== undefined) return propInspections
        if (hasToken) return []
        return INSPECTIONS
    }, [remoteInspections, propInspections, hasToken])

    const activeLocalFindings = useMemo<InspectionFinding[]>(() => {
        if (propFindings !== undefined) return propFindings
        if (hasToken) return []
        return INSPECTION_FINDINGS
    }, [propFindings, hasToken])

    const activeCorrectiveActions = useMemo<CorrectiveAction[]>(() => {
        if (propCorrectiveActions !== undefined) return propCorrectiveActions
        if (hasToken) return []
        return CORRECTIVE_ACTIONS
    }, [propCorrectiveActions, hasToken])

    const siteDirectory = useMemo<DemoSite[]>(() => {
        if (remoteSites.length > 0) return remoteSites
        const byId = new Map<string, DemoSite>()
        for (const s of DEMO_SITES) {
            byId.set(s.id, s)
        }
        for (const insp of activeInspections) {
            if (insp.siteId && !byId.has(insp.siteId)) {
                byId.set(insp.siteId, {
                    id: insp.siteId,
                    name: insp.siteName || insp.siteId,
                    region: 'Operations',
                    active: true,
                })
            }
        }
        return Array.from(byId.values())
    }, [remoteSites, activeInspections])

    const getSiteLabel = (siteId: string, fallbackName?: string) => {
        if (fallbackName) return fallbackName
        return siteDirectory.find((s) => s.id === siteId)?.name ?? siteId
    }

    const filteredInspections = useMemo(
        () =>
            activeInspections.filter((i) => {
                if (selectedSiteId !== 'all' && i.siteId !== selectedSiteId) return false
                return true
            }),
        [activeInspections, selectedSiteId],
    )

    const filteredInspectionIds = useMemo(
        () => new Set(filteredInspections.map((i) => i.id)),
        [filteredInspections],
    )

    const findingsByInspection = useMemo(() => {
        const map = new Map<string, BackendFinding[]>()
        for (const f of remoteFindings) {
            const list = map.get(f.inspection_id) ?? []
            list.push(f)
            map.set(f.inspection_id, list)
        }
        return map
    }, [remoteFindings])

    // Compute per-site compliance rows (DB figures when available)
    const sitePerformanceRows = useMemo<SiteComplianceRow[]>(() => {
        if (liveMetrics) {
            return liveMetrics.site_risks
                .map((sr) => {
                    const total = sr.total_inspections ?? 0
                    const compliance =
                        typeof sr.pass_rate === 'number'
                            ? Math.round(sr.pass_rate)
                            : total > 0
                                ? Math.round(((total - sr.failed_inspections) / total) * 100)
                                : 0
                    return {
                        siteId: sr.site_id,
                        siteName: sr.site_name,
                        compliance,
                        inspectionsCount: total,
                        violationsCount: sr.failed_findings,
                        pendingCount: sr.pending_reviews,
                        riskScore: sr.score,
                    }
                })
                .sort(
                    (a, b) =>
                        (b.riskScore ?? 0) - (a.riskScore ?? 0) ||
                        b.compliance - a.compliance ||
                        a.siteName.localeCompare(b.siteName),
                )
        }

        const siteIds = new Set<string>()
        for (const s of siteDirectory) {
            if (s.active !== false) siteIds.add(s.id)
        }
        for (const insp of activeInspections) {
            if (insp.siteId) siteIds.add(insp.siteId)
        }

        const rows: SiteComplianceRow[] = []
        for (const sId of siteIds) {
            const siteInsps = activeInspections.filter((i) => i.siteId === sId)
            if (remoteSites.length === 0 && siteInsps.length === 0) continue

            const scores = siteInsps
                .map((insp) =>
                    computeInspectionCompliance(
                        insp,
                        findingsByInspection.get(insp.id) ?? [],
                        activeLocalFindings,
                    ),
                )
                .filter((val): val is number => val !== null)

            const avgCompliance =
                scores.length > 0
                    ? Math.round(scores.reduce((sum, v) => sum + v, 0) / scores.length)
                    : 0

            const siteInspIds = new Set(siteInsps.map((i) => i.id))
            const remoteViolations = remoteFindings.filter(
                (f) => siteInspIds.has(f.inspection_id) && f.status === 'fail',
            ).length
            const localViolations = activeLocalFindings.filter(
                (f) =>
                    siteInspIds.has(f.inspectionId) &&
                    f.status !== 'Resolved' &&
                    f.status !== 'Verified',
            ).length
            const failedAnswers = siteInsps.reduce(
                (acc, insp) =>
                    acc + (insp.answers ?? []).filter((a) => a.result === 'Failed').length,
                0,
            )

            const pendingCount = siteInsps.filter((insp) => {
                const rev = getReviewStatus(insp)
                return rev === 'Pending' || rev === 'Under Review'
            }).length

            rows.push({
                siteId: sId,
                siteName: getSiteLabel(sId, siteInsps[0]?.siteName),
                compliance: avgCompliance,
                inspectionsCount: siteInsps.length,
                violationsCount:
                    remoteFindings.length > 0
                        ? remoteViolations
                        : Math.max(localViolations, failedAnswers),
                pendingCount,
            })
        }

        return rows.sort((a, b) => b.compliance - a.compliance || a.siteName.localeCompare(b.siteName))
    }, [
        liveMetrics,
        siteDirectory,
        activeInspections,
        remoteSites.length,
        findingsByInspection,
        activeLocalFindings,
        remoteFindings,
    ])

    // Compute Violation Distribution slices
    const violationSlices = useMemo<ViolationSlice[]>(() => {
        // DB-backed: most frequently failing rules from the management endpoint
        if (liveMetrics && liveMetrics.failed_rules.length > 0) {
            const top = [...liveMetrics.failed_rules].sort((a, b) => b.count - a.count).slice(0, 5)
            const total = top.reduce((sum, r) => sum + r.count, 0)
            return top.map((r, idx) => ({
                label: r.rule_name,
                count: r.count,
                percentage: total > 0 ? Math.round((r.count / total) * 100) : 0,
                color: VIOLATION_COLORS[idx % VIOLATION_COLORS.length],
            }))
        }

        const counts = new Map<string, number>()

        if (remoteFindings.length > 0) {
            for (const f of remoteFindings) {
                if (f.status !== 'fail') continue
                if (selectedSiteId !== 'all' && !filteredInspectionIds.has(f.inspection_id)) continue
                const labelText = [
                    f.rule_name,
                    ruleNameMap[f.rule_id],
                    f.reasoning,
                ]
                    .filter(Boolean)
                    .join(' ')
                const category = classifyViolationCategory(labelText)
                counts.set(category, (counts.get(category) ?? 0) + 1)
            }
        } else {
            for (const f of activeLocalFindings) {
                if (f.status === 'Resolved' || f.status === 'Verified') continue
                if (selectedSiteId !== 'all' && !filteredInspectionIds.has(f.inspectionId)) continue
                const category = classifyViolationCategory(`${f.title} ${f.description} ${f.ruleName ?? ''}`)
                counts.set(category, (counts.get(category) ?? 0) + 1)
            }
            for (const insp of filteredInspections) {
                for (const ans of insp.answers ?? []) {
                    if (ans.result !== 'Failed') continue
                    const category = classifyViolationCategory(`${ans.questionId} ${ans.comment ?? ''}`)
                    counts.set(category, (counts.get(category) ?? 0) + 1)
                }
            }
        }

        const total = Array.from(counts.values()).reduce((sum, n) => sum + n, 0)
        if (total === 0) return []

        const ordered = CATEGORY_ORDER.filter((cat) => (counts.get(cat) ?? 0) > 0).map(
            (cat, idx) => {
                const count = counts.get(cat) ?? 0
                return {
                    label: cat,
                    count,
                    percentage: Math.round((count / total) * 100),
                    color: VIOLATION_COLORS[idx % VIOLATION_COLORS.length],
                }
            },
        )
        return ordered
    }, [
        liveMetrics,
        remoteFindings,
        selectedSiteId,
        filteredInspectionIds,
        ruleNameMap,
        activeLocalFindings,
        filteredInspections,
    ])

    const totalViolations = useMemo(
        () => violationSlices.reduce((sum, s) => sum + s.count, 0),
        [violationSlices],
    )

    // Compute Overall Compliance KPI (DB pass rate when live metrics are in)
    const overallCompliance = useMemo(() => {
        if (liveMetrics) {
            return Math.round(liveMetrics.pass_rate)
        }
        const scores = filteredInspections
            .map((insp) =>
                computeInspectionCompliance(
                    insp,
                    findingsByInspection.get(insp.id) ?? [],
                    activeLocalFindings,
                ),
            )
            .filter((val): val is number => val !== null)

        if (scores.length > 0) {
            return Math.round(scores.reduce((sum, v) => sum + v, 0) / scores.length)
        }
        return 0
    }, [liveMetrics, filteredInspections, findingsByInspection, activeLocalFindings])

    const activeSitesCount = useMemo(() => {
        if (liveMetrics) return liveMetrics.site_risks.length
        const active = siteDirectory.filter((s) => s.active !== false)
        return active.length > 0 ? active.length : sitePerformanceRows.length
    }, [liveMetrics, siteDirectory, sitePerformanceRows])

    const pendingTickets = useMemo(
        () =>
            remoteTickets.filter(
                (t) =>
                    (t.status || '').toLowerCase() === 'proposed' ||
                    (t.status || '').toLowerCase() === 'pending',
            ),
        [remoteTickets],
    )

    const pendingApprovalsCount = useMemo(() => {
        if (liveMetrics) {
            return liveMetrics.pending_reviews + pendingTickets.length
        }
        if (hasToken) {
            return pendingTickets.length + remoteReviewCount
        }
        const pendingReviews = filteredInspections.filter((i) => {
            const st = getReviewStatus(i)
            return st === 'Pending' || st === 'Under Review'
        }).length
        const openActions = activeCorrectiveActions.filter(
            (a) => a.status !== 'Completed',
        ).length
        return pendingReviews || openActions
    }, [
        liveMetrics,
        hasToken,
        pendingTickets.length,
        remoteReviewCount,
        filteredInspections,
        activeCorrectiveActions,
    ])

    // Compute Recent Inspections rows
    const recentInspectionRows = useMemo<RecentInspectionRow[]>(() => {
        return [...filteredInspections]
            .map((insp) => {
                const related = findingsByInspection.get(insp.id) ?? []
                const compliance = computeInspectionCompliance(
                    insp,
                    related,
                    activeLocalFindings,
                )
                const status = resolveInspectionStatus(insp, compliance, related)
                const rawDate = insp.submittedAt ?? insp.completedAt ?? insp.createdAt ?? insp.dueDate
                const ts = new Date(rawDate).getTime()
                return {
                    id: insp.id,
                    displayId: formatInspectionDisplayId(insp),
                    siteId: insp.siteId,
                    siteName: getSiteLabel(insp.siteId, insp.siteName),
                    dateLabel: formatShortDate(rawDate),
                    compliance,
                    status,
                    sortTime: Number.isNaN(ts) ? 0 : ts,
                }
            })
            .sort((a, b) => b.sortTime - a.sortTime)
            .slice(0, 5)
    }, [filteredInspections, findingsByInspection, activeLocalFindings])

    // Preserve existing Team Overview, My Employees, Team Tasks & Team Activity
    const employees = users.filter(
        (user) =>
            user.role === 'employee' &&
            user.managerId === currentUser.id &&
            user.isActive,
    )

    const ongoingTasksCount = filteredInspections.filter(
        (i) => i.status === 'Scheduled' || i.status === 'In Progress' || i.status === 'Draft',
    ).length
    const inReviewTasksCount = filteredInspections.filter(
        (i) => i.status === 'Under Review' || i.status === 'Submitted',
    ).length
    const completedTasksCount = filteredInspections.filter(
        (i) => i.status === 'Completed',
    ).length
    const effectivePendingReviewsCount = Math.max(pendingApprovalsCount, inReviewTasksCount)

    const teamMetrics = [
        {
            title: 'Team Members',
            value: String(employees.length),
            change: 'Active employees',
            trend: 'neutral',
            description: 'Your assigned team',
        },
        {
            title: 'Assigned Tasks',
            value: String(
                hasToken || propInspections !== undefined
                    ? ongoingTasksCount + inReviewTasksCount
                    : ongoingTasksCount || 18,
            ),
            change: `${ongoingTasksCount} ongoing · ${inReviewTasksCount} in review`,
            trend: 'up',
            description: 'Active & submitted tasks',
        },
        {
            title: 'Pending Reviews',
            value: String(effectivePendingReviewsCount),
            change: effectivePendingReviewsCount > 0 ? 'Needs attention' : 'All clear',
            trend: effectivePendingReviewsCount > 0 ? 'warning' : 'neutral',
            description: 'Submitted tasks & reviews awaiting approval',
        },
        {
            title: 'Completed Inspections',
            value: String(completedTasksCount),
            change: `${overallCompliance}% compliance · ${ongoingTasksCount} ongoing`,
            trend: 'up',
            description: 'Done & verified inspections',
        },
    ]

    const tasks = useMemo(() => {
        const statusOrder: Record<string, number> = {
            Review: 0,
            'In Progress': 1,
            Pending: 2,
            Done: 3,
        }
        const realTeamTasks = filteredInspections
            .map((insp) => {
                const assigneeUser = users.find((u) => u.id === insp.assignedToUserId)
                const assigneeLabel =
                    assigneeUser?.name ??
                    (insp.assignedToUserId === currentUser.id ? currentUser.name : 'Unassigned')
                const mappedStatus =
                    insp.status === 'Completed'
                        ? 'Done'
                        : insp.status === 'Under Review' ||
                            insp.status === 'Submitted' ||
                            insp.reviewStatus === 'Pending'
                            ? 'Review'
                            : insp.status === 'In Progress'
                                ? 'In Progress'
                                : 'Pending'
                return {
                    id: formatInspectionDisplayId(insp),
                    title: insp.title || `Inspection at ${getSiteLabel(insp.siteId, insp.siteName)}`,
                    assignee: assigneeLabel,
                    due: formatShortDate(insp.dueDate),
                    status: mappedStatus,
                }
            })
            .sort((a, b) => (statusOrder[a.status] ?? 9) - (statusOrder[b.status] ?? 9))
            .slice(0, 8)

        if (realTeamTasks.length > 0 || hasToken || propInspections !== undefined) {
            return realTeamTasks
        }

        return [
            {
                id: 'TSK-104',
                title: 'Complete equipment safety check',
                assignee: employees[0]?.name ?? 'Unassigned',
                due: 'Today',
                status: 'In Progress',
            },
            {
                id: 'TSK-105',
                title: 'Upload storage area evidence',
                assignee: employees[1]?.name ?? 'Unassigned',
                due: 'Tomorrow',
                status: 'Pending',
            },
            {
                id: 'TSK-106',
                title: 'Review fire exit inspection',
                assignee: employees[2]?.name ?? employees[0]?.name ?? 'Unassigned',
                due: 'Today',
                status: 'Review',
            },
        ]
    }, [filteredInspections, users, employees, hasToken, propInspections, currentUser.id, currentUser.name])

    const activities = useMemo(() => {
        if (recentInspectionRows.length > 0 || hasToken || propInspections !== undefined) {
            return recentInspectionRows.slice(0, 3).map((row, index) => ({
                id: index + 1,
                title:
                    row.status === 'Pass'
                        ? `${row.displayId} completed`
                        : row.status === 'Fail'
                            ? `${row.displayId} flagged violations`
                            : `${row.displayId} ongoing / awaiting review`,
                detail: `${row.siteName}${row.compliance !== null ? ` · ${row.compliance}% compliance` : ''}`,
                time: row.dateLabel,
                type:
                    row.status === 'Pass'
                        ? 'success'
                        : row.status === 'Fail'
                            ? 'warning'
                            : 'info',
            }))
        }

        return [
            {
                id: 1,
                title: 'Inspection submitted',
                detail: 'A team member submitted an inspection',
                time: '15 minutes ago',
                type: 'success',
            },
            {
                id: 2,
                title: 'Task needs attention',
                detail: 'An assigned task is awaiting review',
                time: '40 minutes ago',
                type: 'warning',
            },
            {
                id: 3,
                title: 'Evidence uploaded',
                detail: 'New supporting files were added',
                time: '1 hour ago',
                type: 'info',
            },
        ]
    }, [recentInspectionRows, hasToken, propInspections])

    const taskStyles: Record<string, string> = {
        'In Progress': 'border border-sky-200 bg-sky-100 text-sky-700',
        Pending: 'border border-amber-200 bg-amber-100 text-amber-800',
        Review: 'border border-indigo-200 bg-indigo-100 text-indigo-700',
        Done: 'border border-emerald-200 bg-emerald-100 text-emerald-700',
    }

    const activityIcons = {
        success: CheckCircle2,
        warning: AlertTriangle,
        info: Activity,
    }

    const visibleTasks = tasks.filter(
        t => taskStatusFilter === 'all' || t.status === taskStatusFilter,
    )

    // Donut geometry
    const donutRadius = 62
    const donutStroke = 26
    const donutCirc = 2 * Math.PI * donutRadius
    const donutSegments = useMemo(() => {
        let acc = 0
        return violationSlices.map((slice) => {
            const pct = totalViolations > 0 ? slice.count / totalViolations : 0
            const seg = { ...slice, fraction: pct, offset: acc }
            acc += pct
            return seg
        })
    }, [violationSlices, totalViolations])

    const hoveredSlice =
        donutSegments.find((s) => s.label === hoveredViolation) ?? null

    async function handleTicketDecision(ticketId: string, approved: boolean) {
        const canDecideTickets = ['admin', 'manager'].includes(
            (currentUser.role || '').toLowerCase(),
        )
        if (!canDecideTickets) {
            setTicketActionMessage({
                type: 'error',
                message: 'Only managers or administrators can approve or reject tickets.',
            })
            return
        }
        setTicketActionLoadingId(ticketId)
        setTicketActionMessage(null)
        try {
            if (approved) {
                await approveTicketApi(ticketId, 'Approved by Manager via Manager Dashboard')
            } else {
                await rejectTicketApi(ticketId, 'Rejected by Manager via Manager Dashboard')
            }
            setRemoteTickets((prev) =>
                prev.map((t) =>
                    t.id === ticketId
                        ? { ...t, status: approved ? 'approved' : 'rejected' }
                        : t,
                ),
            )
            setTicketActionMessage({
                type: 'success',
                message: approved ? 'Ticket approved successfully.' : 'Ticket rejected.',
            })
        } catch (err: any) {
            setTicketActionMessage({
                type: 'error',
                message: err?.message || 'Unable to update ticket status.',
            })
        } finally {
            setTicketActionLoadingId(null)
        }
    }

    const topKpis = [
        {
            label: 'Overall Compliance',
            value: `${overallCompliance}%`,
            icon: ShieldCheck,
            iconClass: 'border-emerald-200/80 bg-emerald-50 text-emerald-600',
            onClick: undefined,
        },
        {
            label: 'Total Violations',
            value: String(liveMetrics ? liveMetrics.failed_findings : totalViolations),
            icon: AlertTriangle,
            iconClass: 'border-rose-200/80 bg-rose-50 text-rose-600',
            onClick: onNavigate ? () => onNavigate('Inspections') : undefined,
        },
        {
            label: 'Inspections',
            value: String(liveMetrics ? liveMetrics.total : filteredInspections.length),
            icon: ClipboardList,
            iconClass: 'border-blue-200/80 bg-blue-50 text-blue-600',
            onClick: onNavigate ? () => onNavigate('Inspections') : undefined,
        },
        {
            label: 'Active Sites',
            value: String(activeSitesCount),
            icon: HardHat,
            iconClass: 'border-amber-200/80 bg-amber-50 text-amber-500',
            onClick: () => setShowSitePerfModal(true),
        },
        {
            label: 'Pending Approvals',
            value: String(pendingApprovalsCount),
            icon: Clock3,
            iconClass: 'border-orange-200/80 bg-orange-50 text-orange-500',
            onClick: () => setShowTicketsModal(true),
        },
    ]

    const trendItems = liveMetrics?.trend ?? []
    const maxTrend = Math.max(
        1,
        ...trendItems.flatMap(item => [item.created, item.completed]),
    )
    const pendingReviewItems = liveMetrics?.pending_review_items ?? []

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6 pb-8">
                <h1 className="text-2xl font-extrabold tracking-tight text-slate-900">
                    Manager Dashboard
                </h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading team performance & task assignments...'
                            : uiStateMode === 'empty'
                                ? 'No team tasks or assignments yet'
                                : uiStateMode === 'no_results'
                                    ? 'No team tasks match selected filter'
                                    : uiStateMode === 'service_unavailable'
                                        ? 'Manager dashboard service unavailable'
                                        : 'Manager workspace permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Clear filter'
                            : uiStateMode === 'service_unavailable'
                                ? 'Retry'
                                : 'Return to live view'
                    }
                    onAction={() => {
                        setTaskStatusFilter('all')
                        resetMode()
                    }}
                />
            </div>
        )
    }

    // Recent Inspections & Team Tasks tables on desktop; the same rows
    // restyle into stacked cards below lg (mobile: no horizontal scrolling,
    // all fields visible in the card, labelled via data-label).
    const mobileLabel =
        'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

    return (
        <div className="space-y-6 pb-8">
            {/* Manager Dashboard Title Strip */}
            <section className="flex flex-col justify-between gap-4 rounded-2xl border border-[#dce6f7] bg-white/95 px-6 py-4 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)] sm:flex-row sm:items-center">
                <div className="flex items-center gap-3.5">
                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#2563eb] to-[#1d4ed8] text-white shadow-sm shadow-blue-500/30">
                        <BarChart2 className="h-6 w-6" />
                    </div>
                    <div>
                        <h1 className="text-2xl font-extrabold tracking-tight text-slate-900">
                            Manager Dashboard
                        </h1>
                        <p className="text-sm text-slate-500">
                            Monitor site compliance, risks and inspection performance
                        </p>
                    </div>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                    <select
                        aria-label="Filter by site"
                        value={selectedSiteId}
                        onChange={(e) => setSelectedSiteId(e.target.value)}
                        className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 outline-none transition focus:border-blue-500"
                    >
                        <option value="all">All Sites</option>
                        {siteDirectory.map((site) => (
                            <option key={site.id} value={site.id}>
                                {site.name}
                            </option>
                        ))}
                    </select>

                    <label className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-600">
                        <span>From</span>
                        <input
                            type="date"
                            aria-label="Filter from date"
                            value={fromDate}
                            max={toDate || undefined}
                            onChange={(e) => setFromDate(e.target.value)}
                            className="bg-transparent text-xs font-semibold text-slate-700 outline-none"
                        />
                    </label>

                    <label className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-600">
                        <span>To</span>
                        <input
                            type="date"
                            aria-label="Filter to date"
                            value={toDate}
                            min={fromDate || undefined}
                            onChange={(e) => setToDate(e.target.value)}
                            className="bg-transparent text-xs font-semibold text-slate-700 outline-none"
                        />
                    </label>

                    {(selectedSiteId !== 'all' || fromDate || toDate) && (
                        <button
                            type="button"
                            onClick={() => {
                                setSelectedSiteId('all')
                                setFromDate('')
                                setToDate('')
                            }}
                            className="inline-flex items-center gap-1 rounded-xl border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-100"
                        >
                            Clear filters
                            <X size={13} />
                        </button>
                    )}
                </div>
            </section>

            {hasToken && liveMetricsError && (
                <div
                    role="status"
                    className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-800"
                >
                    Live management metrics unavailable ({liveMetricsError}) — showing local aggregates.
                </div>
            )}

            {/* Top 5 KPI Summary Cards */}
            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
                {topKpis.map((kpi) => {
                    const Icon = kpi.icon
                    const interactive = Boolean(kpi.onClick)
                    return (
                        <div
                            key={kpi.label}
                            onClick={kpi.onClick}
                            role={interactive ? 'button' : undefined}
                            tabIndex={interactive ? 0 : undefined}
                            onKeyDown={
                                interactive
                                    ? (e) => {
                                        if (e.key === 'Enter' || e.key === ' ') {
                                            e.preventDefault()
                                            kpi.onClick?.()
                                        }
                                    }
                                    : undefined
                            }
                            className={`flex items-center gap-4 rounded-2xl border border-[#dce6f7] bg-white/95 p-5 shadow-[0_4px_16px_-6px_rgba(30,64,124,0.08)] transition hover:-translate-y-0.5 hover:shadow-md ${interactive ? 'cursor-pointer' : ''
                                }`}
                        >
                            <div
                                className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border ${kpi.iconClass}`}
                            >
                                <Icon className="h-6 w-6" />
                            </div>
                            <div className="min-w-0">
                                <p className="text-3xl font-extrabold leading-none tracking-tight text-slate-900">
                                    {kpi.value}
                                </p>
                                <p className="mt-1.5 text-xs font-semibold text-slate-600">
                                    {kpi.label}
                                </p>
                            </div>
                        </div>
                    )
                })}
            </section>

            {/* Middle Row: Compliance by Site & Violation Distribution */}
            <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                {/* Compliance by Site */}
                <div className="rounded-2xl border border-[#dce6f7] bg-white/95 p-6 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)]">
                    <div className="mb-5 flex items-center justify-between gap-2">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">
                                Compliance by Site
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Click any site bar to filter dashboard metrics
                            </p>
                        </div>
                        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">
                            {sitePerformanceRows.length} sites
                        </span>
                    </div>

                    {sitePerformanceRows.length === 0 ? (
                        <div className="flex min-h-48 items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500">
                            No site compliance records available yet.
                        </div>
                    ) : (
                        <div className="space-y-4">
                            {sitePerformanceRows.slice(0, 6).map((site) => {
                                const barColor =
                                    site.compliance >= 85
                                        ? 'bg-[#22c55e]'
                                        : site.compliance >= 70
                                            ? 'bg-[#facc15]'
                                            : 'bg-[#ef4444]'
                                const isSelected = selectedSiteId === site.siteId
                                return (
                                    <button
                                        key={site.siteId}
                                        type="button"
                                        onClick={() =>
                                            setSelectedSiteId((prev) =>
                                                prev === site.siteId ? 'all' : site.siteId,
                                            )
                                        }
                                        className={`flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left transition hover:bg-slate-50 ${isSelected ? 'bg-blue-50/70 ring-1 ring-blue-200' : ''
                                            }`}
                                    >
                                        <span className="w-28 shrink-0 truncate text-sm font-medium text-slate-700 sm:w-36">
                                            {site.siteName}
                                        </span>
                                        <div className="h-3.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                                            <div
                                                className={`h-full rounded-full transition-all duration-300 ${barColor}`}
                                                style={{
                                                    width: `${Math.max(4, site.compliance)}%`,
                                                }}
                                            />
                                        </div>
                                        <span className="w-11 shrink-0 text-right text-sm font-bold text-slate-800">
                                            {site.compliance}%
                                        </span>
                                        {typeof site.riskScore === 'number' && (
                                            <span className="hidden w-16 shrink-0 text-right text-[11px] font-semibold text-slate-500 sm:inline">
                                                Risk {site.riskScore}
                                            </span>
                                        )}
                                    </button>
                                )
                            })}
                        </div>
                    )}
                </div>

                {/* Violation Distribution */}
                <div className="rounded-2xl border border-[#dce6f7] bg-white/95 p-6 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)]">
                    <div className="mb-4 flex items-center justify-between gap-2">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">
                                Violation Distribution
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Breakdown by safety and compliance category
                            </p>
                        </div>
                    </div>

                    {totalViolations === 0 ? (
                        <div className="flex min-h-48 items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500">
                            No open violations recorded for this selection.
                        </div>
                    ) : (
                        <div className="flex flex-col items-center gap-6 sm:flex-row sm:justify-between">
                            <div className="relative shrink-0">
                                <svg
                                    viewBox="0 0 180 180"
                                    className="h-48 w-48"
                                    role="img"
                                    aria-label="Violation distribution chart"
                                >
                                    <circle
                                        cx="90"
                                        cy="90"
                                        r={donutRadius}
                                        fill="none"
                                        stroke="#f1f5f9"
                                        strokeWidth={donutStroke}
                                    />
                                    {donutSegments.map((seg) => {
                                        const dashLen = seg.fraction * donutCirc
                                        const isActive = hoveredViolation === seg.label
                                        return (
                                            <circle
                                                key={seg.label}
                                                cx="90"
                                                cy="90"
                                                r={donutRadius}
                                                fill="none"
                                                stroke={seg.color}
                                                strokeWidth={isActive ? donutStroke + 5 : donutStroke}
                                                strokeDasharray={`${dashLen} ${donutCirc - dashLen}`}
                                                strokeDashoffset={-seg.offset * donutCirc}
                                                transform="rotate(-90 90 90)"
                                                className="cursor-pointer transition-all duration-200"
                                                onMouseEnter={() => setHoveredViolation(seg.label)}
                                                onMouseLeave={() => setHoveredViolation(null)}
                                            />
                                        )
                                    })}
                                </svg>
                                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                                    <span className="text-3xl font-extrabold leading-none text-slate-900">
                                        {hoveredSlice ? hoveredSlice.count : totalViolations}
                                    </span>
                                    <span className="mt-1 text-xs font-medium text-slate-500">
                                        {hoveredSlice ? hoveredSlice.label : 'Violations'}
                                    </span>
                                </div>
                            </div>

                            <div className="w-full min-w-0 flex-1 space-y-2.5">
                                {donutSegments.map((seg) => (
                                    <button
                                        key={seg.label}
                                        type="button"
                                        onMouseEnter={() => setHoveredViolation(seg.label)}
                                        onMouseLeave={() => setHoveredViolation(null)}
                                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition hover:bg-slate-50 ${hoveredViolation === seg.label ? 'bg-slate-50' : ''
                                            }`}
                                    >
                                        <span className="flex min-w-0 items-center gap-2.5">
                                            <span
                                                className="h-3 w-3 shrink-0 rounded-full"
                                                style={{ backgroundColor: seg.color }}
                                            />
                                            <span className="truncate text-sm font-medium text-slate-700">
                                                {seg.label}
                                            </span>
                                        </span>
                                        <span className="shrink-0 text-sm font-semibold text-slate-700">
                                            ({seg.percentage}%)
                                        </span>
                                    </button>
                                ))}
                            </div>
                        </div>
                    )}
                </div>
            </section>

            {/* Inspection trend & pending review items from the management endpoint */}
            <section className="grid grid-cols-1 gap-6 xl:grid-cols-2">
                <div className="rounded-2xl border border-[#dce6f7] bg-white/95 p-6 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)]">
                    <div className="flex items-center justify-between gap-2">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">
                                Inspection Trend
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Created and completed inspections by month
                            </p>
                        </div>
                        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">
                            {trendItems.length} month{trendItems.length === 1 ? '' : 's'}
                        </span>
                    </div>

                    {trendItems.length === 0 ? (
                        <div className="mt-5 flex min-h-40 items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500">
                            No trend data for the selected filters.
                        </div>
                    ) : (
                        <div className="mt-5 space-y-4">
                            {trendItems.map(item => (
                                <div key={`${item.month}-${item.label}`}>
                                    <div className="mb-1.5 flex justify-between gap-2 text-xs text-slate-600">
                                        <span className="font-medium">{item.label}</span>
                                        <span>
                                            {item.created} created · {item.completed} completed
                                        </span>
                                    </div>
                                    <div className="space-y-1.5">
                                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                                            <div
                                                className="h-full rounded-full bg-sky-500 transition-all duration-300"
                                                style={{ width: `${(item.created / maxTrend) * 100}%` }}
                                            />
                                        </div>
                                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                                            <div
                                                className="h-full rounded-full bg-emerald-500 transition-all duration-300"
                                                style={{ width: `${(item.completed / maxTrend) * 100}%` }}
                                            />
                                        </div>
                                    </div>
                                </div>
                            ))}
                            <div className="flex gap-5 pt-1 text-xs text-slate-500">
                                <span>
                                    <span className="mr-1 inline-block h-2 w-2 rounded-full bg-sky-500" />
                                    Created
                                </span>
                                <span>
                                    <span className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-500" />
                                    Completed
                                </span>
                            </div>
                        </div>
                    )}
                </div>

                <div className="rounded-2xl border border-[#dce6f7] bg-white/95 p-6 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)]">
                    <div className="flex items-center justify-between gap-2">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">
                                Items Pending Review
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Low-confidence detections, extractions and submissions
                            </p>
                        </div>
                        <span className="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-800">
                            {pendingReviewItems.length}
                        </span>
                    </div>

                    {pendingReviewItems.length === 0 ? (
                        <div className="mt-5 flex min-h-40 items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500">
                            Nothing is waiting for review.
                        </div>
                    ) : (
                        <ul className="mt-5 divide-y divide-slate-100">
                            {pendingReviewItems.slice(0, 6).map(item => (
                                <li key={item.id} className="flex items-start justify-between gap-3 py-2.5 first:pt-0">
                                    <div className="min-w-0">
                                        <p className="truncate text-sm font-semibold text-slate-800">
                                            {item.title}
                                        </p>
                                        <p className="mt-0.5 truncate text-xs text-slate-500">
                                            {item.site_name || item.site_id || 'Unknown site'}
                                            {item.flagged_reason ? ` · ${item.flagged_reason}` : ''}
                                        </p>
                                        <p className="mt-0.5 text-[11px] text-slate-400">
                                            {formatShortDate(item.created_at)}
                                        </p>
                                    </div>
                                    <div className="flex shrink-0 flex-col items-end gap-1">
                                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-600">
                                            {item.item_type || 'review'}
                                        </span>
                                        {typeof item.confidence_score === 'number' && (
                                            <span className="text-[11px] font-semibold text-amber-700">
                                                {Math.round(item.confidence_score * 100)}% conf.
                                            </span>
                                        )}
                                    </div>
                                </li>
                            ))}
                        </ul>
                    )}
                </div>
            </section>

            {/* Bottom Row: Recent Inspections + Quick Actions */}
            <section className="grid grid-cols-1 gap-6 xl:grid-cols-3">
                {/* Recent Inspections */}
                <div className="overflow-hidden rounded-2xl border border-[#dce6f7] bg-white/95 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)] xl:col-span-2">
                    <div className="flex items-center justify-between border-b border-[#e5edf9] px-6 py-4">
                        <h2 className="text-lg font-bold text-slate-900">
                            Recent Inspections
                        </h2>
                        {onNavigate && (
                            <button
                                type="button"
                                onClick={() => onNavigate('Inspections')}
                                className="inline-flex items-center gap-1 text-sm font-semibold text-[#2563eb] hover:text-blue-800"
                            >
                                View All
                                <ArrowRight size={15} />
                            </button>
                        )}
                    </div>

                    <div className="overflow-x-auto max-lg:overflow-x-visible">
                        <table className="w-full min-w-[540px] text-left text-sm max-lg:block max-lg:min-w-0">
                            <thead className="border-b border-[#e5edf9] bg-[#f4f8ff] text-xs font-semibold text-slate-600 max-lg:hidden">
                                <tr>
                                    <th className="px-6 py-3">Inspection ID</th>
                                    <th className="px-4 py-3">Site</th>
                                    <th className="px-4 py-3">Date</th>
                                    <th className="px-4 py-3">Compliance</th>
                                    <th className="px-6 py-3">Status</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                                {recentInspectionRows.length === 0 ? (
                                    <tr className="max-lg:block">
                                        <td
                                            colSpan={5}
                                            className="px-6 py-8 text-center text-sm text-slate-500 max-lg:px-0 max-lg:py-0"
                                        >
                                            No inspections found for the selected filter.
                                        </td>
                                    </tr>
                                ) : (
                                    recentInspectionRows.map((row) => (
                                        <tr
                                            key={row.id}
                                            onClick={
                                                onNavigate
                                                    ? () => onNavigate('Inspections')
                                                    : undefined
                                            }
                                            className={`transition hover:bg-slate-50/80 max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs ${onNavigate ? 'cursor-pointer' : ''
                                                }`}
                                        >
                                            <td data-label="Inspection ID" className={`px-6 py-3.5 font-semibold text-slate-900 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                {row.displayId}
                                            </td>
                                            <td data-label="Site" className={`px-4 py-3.5 text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-words ${mobileLabel}`}>
                                                {row.siteName}
                                            </td>
                                            <td data-label="Date" className={`px-4 py-3.5 text-slate-500 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                {row.dateLabel}
                                            </td>
                                            <td data-label="Compliance" className={`px-4 py-3.5 font-bold text-slate-900 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                {row.compliance !== null
                                                    ? `${row.compliance}%`
                                                    : '—'}
                                            </td>
                                            <td data-label="Status" className={`px-6 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                {row.status === 'Pass' && (
                                                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700">
                                                        <Check size={12} />
                                                        Pass
                                                    </span>
                                                )}
                                                {row.status === 'Fail' && (
                                                    <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-3 py-1 text-xs font-semibold text-rose-700">
                                                        <X size={12} />
                                                        Fail
                                                    </span>
                                                )}
                                                {row.status === 'Pending' && (
                                                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
                                                        Pending
                                                    </span>
                                                )}
                                            </td>
                                        </tr>
                                    ))
                                )}
                            </tbody>
                        </table>
                    </div>
                </div>

                {/* Quick Actions */}
                <div className="rounded-2xl border border-[#dce6f7] bg-white/95 p-6 shadow-[0_4px_18px_-6px_rgba(30,64,124,0.08)]">
                    <h2 className="mb-4 text-lg font-bold text-slate-900">
                        Quick Actions
                    </h2>
                    <div className="space-y-3">
                        <button
                            type="button"
                            onClick={() => onNavigate?.('Report Viewer')}
                            className="flex w-full items-center gap-3.5 rounded-xl border border-[#dce6f7] bg-[#f8fbff] px-4 py-3 text-left text-sm font-semibold text-slate-800 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50/80"
                        >
                            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-blue-100/80 text-blue-600">
                                <BarChart3 size={18} />
                            </span>
                            <span>View Reports</span>
                        </button>

                        <button
                            type="button"
                            onClick={() => onNavigate?.('Intelligence Chat')}
                            className="flex w-full items-center gap-3.5 rounded-xl border border-[#dce6f7] bg-[#f8fbff] px-4 py-3 text-left text-sm font-semibold text-slate-800 shadow-2xs transition hover:border-indigo-300 hover:bg-indigo-50/70"
                        >
                            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-100/80 text-indigo-600">
                                <Sparkles size={18} />
                            </span>
                            <span>Ask AI Assistant</span>
                        </button>

                        <button
                            type="button"
                            onClick={() => setShowSitePerfModal(true)}
                            className="flex w-full items-center gap-3.5 rounded-xl border border-[#dce6f7] bg-[#f8fbff] px-4 py-3 text-left text-sm font-semibold text-slate-800 shadow-2xs transition hover:border-blue-300 hover:bg-blue-50/80"
                        >
                            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-sky-100/80 text-blue-600">
                                <BarChart2 size={18} />
                            </span>
                            <span>Site Performance</span>
                        </button>
                    </div>
                </div>
            </section>

            {/* Preserved Existing Team Overview & Operations Section */}
            <section className="space-y-6 border-t border-slate-200/80 pt-6">
                <div>
                    <h2 className="text-base font-semibold text-slate-900">
                        Team Overview
                    </h2>
                    <p className="mt-1 text-xs text-slate-400">
                        Your team&apos;s current workload, assigned employees, and activity
                    </p>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                    {teamMetrics.map((metric) => (
                        <MetricCard key={metric.title} {...metric} />
                    ))}
                </div>

                {/* Employees */}
                <div>
                    <div className="mb-4 flex items-center justify-between">
                        <div>
                            <h3 className="text-base font-semibold text-slate-900">
                                My Employees
                            </h3>
                            <p className="mt-1 text-xs text-slate-400">
                                Employees directly assigned to you
                            </p>
                        </div>
                        <span className="text-xs font-medium text-slate-500">
                            {employees.length} members
                        </span>
                    </div>

                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                        {employees.map((employee) => (
                            <div
                                key={employee.id}
                                className="flex items-center gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md"
                            >
                                <div
                                    className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-sm font-bold ${getRoleTheme(employee.role).softClass}`}
                                >
                                    {employee.name
                                        .split(' ')
                                        .map((part) => part[0])
                                        .join('')}
                                </div>

                                <div className="min-w-0 flex-1">
                                    <h4 className="truncate text-sm font-semibold text-slate-800">
                                        {employee.name}
                                    </h4>
                                    <p className="mt-1 text-xs text-slate-400">
                                        {employee.employeeId}
                                    </p>
                                    <span className="mt-2 inline-flex rounded-full border border-emerald-200 bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                                        Active
                                    </span>
                                </div>
                            </div>
                        ))}

                        {employees.length === 0 && (
                            <div className="sm:col-span-2 xl:col-span-3">
                                <ScreenState
                                    kind="empty"
                                    compact
                                    title="No active employees assigned yet"
                                    description="No active employees are currently assigned to your manager profile."
                                />
                            </div>
                        )}
                    </div>
                </div>

                {/* Tasks and Activity */}
                <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
                    <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs xl:col-span-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-6 py-4">
                            <div className="flex items-center gap-2">
                                <ListTodo size={18} className="text-emerald-600" />
                                <div>
                                    <h3 className="text-lg font-bold text-slate-900">
                                        Team Tasks
                                    </h3>
                                    <p className="mt-0.5 text-xs text-slate-500">
                                        Assigned operational and inspection tasks
                                    </p>
                                </div>
                            </div>
                            <select
                                aria-label="Filter team tasks"
                                value={taskStatusFilter}
                                onChange={e => setTaskStatusFilter(e.target.value as any)}
                                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700"
                            >
                                <option value="all">All statuses</option>
                                <option value="In Progress">In Progress</option>
                                <option value="Pending">Pending</option>
                                <option value="Review">Review</option>
                                <option value="Done">Done</option>
                            </select>
                        </div>

                        <div className="overflow-x-auto max-lg:overflow-x-visible">
                            <table className="w-full min-w-[570px] text-left text-sm max-lg:block max-lg:min-w-0">
                                <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold text-slate-500 max-lg:hidden">
                                    <tr>
                                        <th className="px-6 py-3">Task</th>
                                        <th className="px-4 py-3">Assignee</th>
                                        <th className="px-4 py-3">Due</th>
                                        <th className="px-6 py-3">Status</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                                    {visibleTasks.length === 0 ? (
                                        <tr className="max-lg:block">
                                            <td colSpan={4} className="p-4 max-lg:p-0">
                                                <ScreenState
                                                    kind="no_results"
                                                    compact
                                                    actionLabel={taskStatusFilter !== 'all' ? 'Clear filter' : undefined}
                                                    onAction={taskStatusFilter !== 'all' ? () => setTaskStatusFilter('all') : undefined}
                                                />
                                            </td>
                                        </tr>
                                    ) : (
                                        visibleTasks.map((task) => (
                                            <tr
                                                key={task.id}
                                                className="transition hover:bg-slate-50/70 max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs"
                                            >
                                                <td data-label="Task" className={`px-6 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                    <p className="font-semibold text-slate-900">
                                                        {task.title}
                                                    </p>
                                                    <p className="mt-0.5 text-xs text-slate-400">
                                                        {task.id}
                                                    </p>
                                                </td>
                                                <td data-label="Assignee" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                    {task.assignee}
                                                </td>
                                                <td data-label="Due" className={`px-4 py-3.5 text-slate-500 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                    {task.due}
                                                </td>
                                                <td data-label="Status" className={`px-6 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                                    <span
                                                        className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ${taskStyles[task.status] ??
                                                            taskStyles.Pending
                                                            }`}
                                                    >
                                                        {task.status}
                                                    </span>
                                                </td>
                                            </tr>
                                        )))}
                                </tbody>
                            </table>
                        </div>
                    </div>

                    {/* Team Activity */}
                    <div className="rounded-2xl border border-slate-200/80 bg-white shadow-xs">
                        <div className="border-b border-slate-100 px-6 py-4">
                            <h3 className="text-lg font-bold text-slate-900">
                                Team Activity
                            </h3>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Recent team updates
                            </p>
                        </div>

                        <div className="divide-y divide-slate-100 px-5">
                            {activities.map((activity) => {
                                const Icon =
                                    activityIcons[
                                    activity.type as keyof typeof activityIcons
                                    ]

                                const iconStyle =
                                    activity.type === 'success'
                                        ? 'bg-emerald-50 text-emerald-600'
                                        : activity.type === 'warning'
                                            ? 'bg-amber-50 text-amber-600'
                                            : 'bg-blue-50 text-blue-600'

                                return (
                                    <div key={activity.id} className="flex gap-3 py-4">
                                        <div
                                            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${iconStyle}`}
                                        >
                                            <Icon size={17} />
                                        </div>
                                        <div className="min-w-0">
                                            <p className="text-sm font-medium text-slate-800">
                                                {activity.title}
                                            </p>
                                            <p className="mt-1 text-xs leading-5 text-slate-500">
                                                {activity.detail}
                                            </p>
                                            <p className="mt-2 flex items-center gap-1 text-[11px] text-slate-400">
                                                <Clock3 size={11} />
                                                {activity.time}
                                            </p>
                                        </div>
                                    </div>
                                )
                            })}
                        </div>
                    </div>
                </div>
            </section>

            {/* Approve Tickets Modal */}
            {showTicketsModal && (
                <div
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
                    role="dialog"
                    aria-modal="true"
                    aria-label="Pending Ticket Approvals"
                >
                    <div className="w-full max-w-2xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
                        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
                            <div>
                                <h3 className="text-lg font-bold text-slate-900">
                                    Pending Ticket Approvals
                                </h3>
                                <p className="text-xs text-slate-500">
                                    Review and approve or reject AI-proposed remediation tickets
                                </p>
                            </div>
                            <button
                                type="button"
                                onClick={() => setShowTicketsModal(false)}
                                aria-label="Close approvals modal"
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            >
                                <X size={18} />
                            </button>
                        </div>

                        <div className="max-h-[60vh] space-y-3 overflow-y-auto p-6">
                            {ticketActionMessage && (
                                <div
                                    className={`rounded-xl border px-4 py-2.5 text-xs font-semibold ${ticketActionMessage.type === 'success'
                                            ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                                            : 'border-rose-200 bg-rose-50 text-rose-800'
                                        }`}
                                >
                                    {ticketActionMessage.message}
                                </div>
                            )}

                            {pendingTickets.length === 0 ? (
                                <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-6 text-center">
                                    <p className="text-sm font-semibold text-slate-700">
                                        No proposed tickets awaiting approval
                                    </p>
                                    <p className="mt-1 text-xs text-slate-500">
                                        {remoteReviewCount > 0
                                            ? `There are ${remoteReviewCount} flagged items awaiting reviewer verification.`
                                            : 'All remediation tickets are up to date.'}
                                    </p>
                                </div>
                            ) : (
                                pendingTickets.map((ticket) => (
                                    <div
                                        key={ticket.id}
                                        className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/50 p-4 sm:flex-row sm:items-center"
                                    >
                                        <div className="min-w-0">
                                            <div className="flex items-center gap-2">
                                                <p className="truncate text-sm font-bold text-slate-900">
                                                    {ticket.title || 'Remediation Ticket'}
                                                </p>
                                                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase text-amber-800">
                                                    {ticket.priority || 'medium'}
                                                </span>
                                            </div>
                                            {ticket.description && (
                                                <p className="mt-1 line-clamp-2 text-xs text-slate-600">
                                                    {ticket.description}
                                                </p>
                                            )}
                                            <p className="mt-1 text-[11px] text-slate-400">
                                                Created {formatShortDate(ticket.created_at)}
                                            </p>
                                        </div>

                                        <div className="flex shrink-0 items-center gap-2">
                                            <button
                                                type="button"
                                                disabled={ticketActionLoadingId === ticket.id}
                                                onClick={() => void handleTicketDecision(ticket.id, true)}
                                                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                                            >
                                                Approve
                                            </button>
                                            <button
                                                type="button"
                                                disabled={ticketActionLoadingId === ticket.id}
                                                onClick={() => void handleTicketDecision(ticket.id, false)}
                                                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                                            >
                                                Reject
                                            </button>
                                        </div>
                                    </div>
                                ))
                            )}
                        </div>

                        <div className="flex items-center justify-end gap-3 border-t border-slate-100 bg-slate-50/70 px-6 py-3.5">
                            <button
                                type="button"
                                onClick={() => setShowTicketsModal(false)}
                                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                            >
                                Close
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Site Performance Modal */}
            {showSitePerfModal && (
                <div
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
                    role="dialog"
                    aria-modal="true"
                    aria-label="Site Performance Breakdown"
                >
                    <div className="w-full max-w-2xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
                        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
                            <div>
                                <h3 className="text-lg font-bold text-slate-900">
                                    Site Performance Breakdown
                                </h3>
                                <p className="text-xs text-slate-500">
                                    Compliance rate, inspection volume, and violation counts by site
                                </p>
                            </div>
                            <button
                                type="button"
                                onClick={() => setShowSitePerfModal(false)}
                                aria-label="Close site performance modal"
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            >
                                <X size={18} />
                            </button>
                        </div>

                        <div className="max-h-[60vh] overflow-y-auto p-6">
                            {sitePerformanceRows.length === 0 ? (
                                <p className="py-6 text-center text-sm text-slate-500">
                                    No site performance metrics available.
                                </p>
                            ) : (
                                <table className="w-full text-left text-sm">
                                    <thead className="border-b border-slate-100 text-xs font-semibold text-slate-500">
                                        <tr>
                                            <th className="pb-3">Site</th>
                                            <th className="pb-3">Compliance</th>
                                            <th className="pb-3">Inspections</th>
                                            <th className="pb-3">Violations</th>
                                            <th className="pb-3 text-right">Action</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-slate-100">
                                        {sitePerformanceRows.map((site) => (
                                            <tr key={site.siteId}>
                                                <td className="py-3 font-semibold text-slate-900">
                                                    {site.siteName}
                                                </td>
                                                <td className="py-3 font-bold text-emerald-700">
                                                    {site.compliance}%
                                                </td>
                                                <td className="py-3 text-slate-600">
                                                    {site.inspectionsCount}
                                                </td>
                                                <td className="py-3 text-rose-600 font-semibold">
                                                    {site.violationsCount}
                                                </td>
                                                <td className="py-3 text-right">
                                                    <button
                                                        type="button"
                                                        onClick={() => {
                                                            setSelectedSiteId(site.siteId)
                                                            setShowSitePerfModal(false)
                                                        }}
                                                        className="text-xs font-semibold text-blue-600 hover:text-blue-800"
                                                    >
                                                        Filter dashboard
                                                    </button>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            )}
                        </div>
                    </div>
                </div>
            )}
        </div>
    )
}
