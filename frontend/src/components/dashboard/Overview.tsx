
import { useEffect, useMemo, useState } from 'react'
import {
    AlertTriangle,
    CheckCircle2,
    ClipboardList,
    Clock3,
    ShieldAlert,
    TrendingUp,
} from 'lucide-react'
import type { InspectionRecord } from '../../inspections/types'
import { DEMO_SITES, type DemoSite, type DemoUser } from '../../data/users'
import { formatStandardDateTime } from '../../data/platformSettings'
import {
    getManagementDashboardApi,
    getSitesApi,
    getStoredAccessToken,
    type BackendManagementDashboard,
} from '../../api/client'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import { getReviewStatus } from '../../inspections/reviewUtils'
import {
    calculateManagementDashboard,
    filterManagementInspections,
} from '../../analytics/managementDashboard'
import AdminDashboard from '../admin/AdminDashboard'

type OverviewProps = {
    inspections: InspectionRecord[]
    currentUser?: DemoUser
    users?: DemoUser[]
    onNavigate?: (page: string) => void
    onQuickAddUser?: () => void
}

function MetricCard({
    title,
    value,
    subtitle,
    icon: Icon,
    iconClass = 'border-emerald-100 bg-emerald-50 text-emerald-600',
}: {
    title: string
    value: string | number
    subtitle: string
    icon: typeof ClipboardList
    iconClass?: string
}) {
    return (
        <div className="flex items-start gap-4 rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md">
            <div className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border ${iconClass}`}>
                <Icon className="h-6 w-6" />
            </div>
            <div className="min-w-0 flex-1">
                <p className="text-3xl font-extrabold leading-none tracking-tight text-slate-900">{value}</p>
                <p className="mt-1.5 text-sm font-semibold text-slate-700">{title}</p>
                <p className="mt-1 text-xs text-slate-500">{subtitle}</p>
            </div>
        </div>
    )
}

function formatDate(value?: string) {
    return formatStandardDateTime(value)
}

function getSiteName(siteId: string) {
    return DEMO_SITES.find(site => site.id === siteId)?.name ?? siteId
}

export default function Overview({
    inspections,
    currentUser,
    users = [],
    onNavigate,
    onQuickAddUser,
}: OverviewProps) {
    const { mode: uiStateMode, resetMode } = useUiState()
    const [siteId, setSiteId] = useState('all')
    const [startDate, setStartDate] = useState('')
    const [endDate, setEndDate] = useState('')
    const [loadedSites, setLoadedSites] = useState<DemoSite[]>([])
    const [liveDashboard, setLiveDashboard] = useState<BackendManagementDashboard | null>(null)
    const [loadingDashboard, setLoadingDashboard] = useState(false)
    const [dashboardError, setDashboardError] = useState<ClassifiedApiError | null>(null)
    const [retryNonce, setRetryNonce] = useState(0)

    useEffect(() => {
        if (!getStoredAccessToken()) return
        getSitesApi()
            .then(sites => {
                if (Array.isArray(sites)) {
                    setLoadedSites(sites.map((s: any) => ({
                        id: s.id,
                        name: s.name,
                        region: s.region || 'Default Region',
                        type: s.type,
                        location: s.location,
                        active: s.active !== false,
                        companyId: s.companyId ?? null,
                        companyName: s.companyName ?? null,
                        userId: s.userId ?? null,
                    })))
                }
            })
            .catch(console.error)
    }, [retryNonce, currentUser?.id])

    useEffect(() => {
        if (!getStoredAccessToken()) {
            setLiveDashboard(null)
            setDashboardError(null)
            return
        }
        let cancelled = false
        setLoadingDashboard(true)
        setDashboardError(null)
        getManagementDashboardApi({
            siteId,
            fromDate: startDate || undefined,
            toDate: endDate || undefined,
        })
            .then(data => {
                if (!cancelled && data && typeof data.total === 'number') {
                    setLiveDashboard(data)
                }
            })
            .catch(err => {
                if (!cancelled) {
                    setLiveDashboard(null)
                    setDashboardError(
                        classifyApiError(
                            err,
                            'Unable to reach the SiteSense analytics service. Please retry.',
                        ),
                    )
                }
            })
            .finally(() => {
                if (!cancelled) setLoadingDashboard(false)
            })
        return () => {
            cancelled = true
        }
    }, [siteId, startDate, endDate, retryNonce])

    const availableSites = useMemo(() => {
        if (loadedSites.length > 0) return loadedSites
        const map = new Map<string, string>()
        inspections.forEach(item => {
            if (item.siteId) {
                map.set(item.siteId, item.siteName || item.siteId)
            }
        })
        return Array.from(map.entries()).map(([id, name]) => ({
            id,
            name,
            region: 'Default',
            active: true,
        }))
    }, [loadedSites, inspections])

    const filters = useMemo(
        () => ({ siteId, startDate, endDate }),
        [siteId, startDate, endDate],
    )

    const filteredInspections = useMemo(
        () => filterManagementInspections(inspections, filters),
        [inspections, filters],
    )

    const metrics = useMemo(() => {
        if (liveDashboard) {
            return {
                total: liveDashboard.total,
                completed: liveDashboard.completed,
                passed: liveDashboard.passed,
                failed: liveDashboard.failed,
                passRate: Math.round(liveDashboard.pass_rate),
                failureRate: Math.round(liveDashboard.failure_rate),
                pendingReviews: liveDashboard.pending_reviews,
                overdue: liveDashboard.overdue,
                trend: liveDashboard.trend.map(t => ({
                    label: t.label,
                    created: t.created,
                    completed: t.completed,
                })),
                failedRules: liveDashboard.failed_rules.map(r => ({
                    questionId: r.rule_id,
                    label: r.policy_ref ? `${r.rule_name} (${r.policy_ref})` : r.rule_name,
                    count: r.count,
                })),
                siteRisks: liveDashboard.site_risks.map(sr => ({
                    siteId: sr.site_id,
                    siteName: sr.site_name,
                    failedInspections: sr.failed_inspections,
                    overdueInspections: sr.overdue_inspections,
                    pendingReviews: sr.pending_reviews,
                    score: sr.score,
                })),
            }
        }
        return calculateManagementDashboard(
            inspections,
            filters,
            new Date(),
        )
    }, [liveDashboard, inspections, filters])

    const pendingReviews = useMemo(() => {
        if (liveDashboard) {
            return liveDashboard.pending_review_items.map(item => ({
                id: item.id,
                title: item.title,
                siteId: item.site_id || '',
                siteName: item.site_name || undefined,
                submittedAt: item.created_at || undefined,
                createdAt: item.created_at || '',
                itemType: item.item_type,
                confidenceScore: item.confidence_score,
                flaggedReason: item.flagged_reason || undefined,
                statusBadge:
                    item.item_type === 'extraction'
                        ? 'Low-Conf Extraction'
                        : item.item_type === 'detection'
                          ? 'Low-Conf Detection'
                          : 'Pending Review',
            }))
        }
        return filteredInspections
            .filter(inspection => {
                const status = getReviewStatus(inspection)
                return status === 'Pending' || status === 'Under Review'
            })
            .sort((a, b) => {
                const aDate = a.submittedAt ?? a.createdAt
                const bDate = b.submittedAt ?? b.createdAt
                return new Date(aDate).getTime() - new Date(bDate).getTime()
            })
            .map(inspection => ({
                id: inspection.id,
                title: inspection.title,
                siteId: inspection.siteId,
                siteName: undefined as string | undefined,
                submittedAt: inspection.submittedAt,
                createdAt: inspection.createdAt,
                itemType: 'inspection',
                confidenceScore: undefined as number | null | undefined,
                flaggedReason: undefined as string | undefined,
                statusBadge: getReviewStatus(inspection),
            }))
    }, [liveDashboard, filteredInspections])

    const maxTrend = Math.max(
        1,
        ...metrics.trend.flatMap(item => [item.created, item.completed]),
    )

    const maxRuleCount = Math.max(
        1,
        ...metrics.failedRules.map(rule => rule.count),
    )

    const maxRisk = Math.max(
        1,
        ...metrics.siteRisks.map(site => site.score),
    )

    const hasActiveFilters = siteId !== 'all' || Boolean(startDate) || Boolean(endDate)

    function clearFilters() {
        setSiteId('all')
        setStartDate('')
        setEndDate('')
        if (uiStateMode === 'no_results') {
            resetMode()
        }
    }

    if (uiStateMode !== 'normal') {
        const previewAction =
            uiStateMode === 'no_results'
                ? { actionLabel: 'Clear filters', onAction: clearFilters }
                : uiStateMode === 'service_unavailable'
                  ? {
                        actionLabel: 'Retry dashboard sync',
                        onAction: () => {
                            resetMode()
                            setRetryNonce(n => n + 1)
                        },
                    }
                  : uiStateMode === 'empty'
                    ? { actionLabel: 'Return to live view', onAction: resetMode }
                    : uiStateMode === 'permission_denied'
                      ? { actionLabel: 'Return to live view', onAction: resetMode }
                      : {}
        return (
            <div className="space-y-6 pb-8">
                <div>
                    <h1 className="text-2xl font-bold tracking-tight text-slate-900">
                        Management Dashboard
                    </h1>
                    <p className="mt-1 text-sm text-slate-500">
                        Cross-site inspection performance and operational risk
                    </p>
                </div>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Calculating cross-site dashboard metrics...'
                            : uiStateMode === 'empty'
                              ? 'No inspection metrics recorded yet'
                              : uiStateMode === 'no_results'
                                ? 'No inspections match selected site or date filters'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Analytics service unavailable'
                                  : 'Management dashboard permission denied'
                    }
                    {...previewAction}
                />
            </div>
        )
    }

    if (currentUser?.role === 'admin') {
        return (
            <div className="space-y-6 pb-8">
                <AdminDashboard
                    inspections={inspections}
                    currentUser={currentUser}
                    users={users}
                    onNavigate={onNavigate}
                    onQuickAddUser={onQuickAddUser}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6 pb-8">
            <AdminDashboard
                inspections={inspections}
                currentUser={currentUser}
                users={users}
                onNavigate={onNavigate}
                onQuickAddUser={onQuickAddUser}
            />

            <div className="flex flex-col gap-3 pt-2 sm:flex-row sm:items-start sm:justify-between">
                <div>
                    <h2 className="text-xl font-bold tracking-tight text-slate-900">
                        Operational Risk &amp; Compliance Analytics
                    </h2>
                    <p className="mt-1 text-sm text-slate-500">
                        Cross-site inspection performance, rule failure breakdown, and review queue
                        {loadingDashboard ? ' · Syncing live database metrics...' : ''}
                    </p>
                </div>
            </div>

            {dashboardError && (
                <ScreenState
                    kind={dashboardError.kind}
                    compact
                    title={
                        dashboardError.kind === 'permission_denied'
                            ? 'Permission denied for live management metrics'
                            : 'Live analytics service unavailable'
                    }
                    description={dashboardError.message}
                    actionLabel={dashboardError.kind === 'service_unavailable' ? 'Retry' : undefined}
                    onAction={
                        dashboardError.kind === 'service_unavailable'
                            ? () => setRetryNonce(n => n + 1)
                            : undefined
                    }
                />
            )}

            {loadingDashboard && !liveDashboard && (
                <ScreenState
                    kind="loading"
                    compact
                    title="Processing analytics query..."
                    description="Fetching inspection trends, pass/fail rates, and site risk rankings."
                />
            )}

            {!loadingDashboard && !dashboardError && metrics.total === 0 && (
                <ScreenState
                    kind={hasActiveFilters ? 'no_results' : 'empty'}
                    compact
                    title={hasActiveFilters ? 'No results found for selected filters' : 'No data yet'}
                    description={
                        hasActiveFilters
                            ? 'Try broadening the site or date range filters.'
                            : 'Run an inspection to populate management metrics.'
                    }
                    actionLabel={hasActiveFilters ? 'Clear filters' : undefined}
                    onAction={hasActiveFilters ? clearFilters : undefined}
                />
            )}

            <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-base font-bold text-slate-900">Dashboard filters</h2>
                    <button
                        type="button"
                        onClick={clearFilters}
                        className="text-sm font-semibold text-emerald-700 hover:text-emerald-900"
                    >
                        Clear filters
                    </button>
                </div>

                <div className="grid gap-4 sm:grid-cols-3">
                    <label className="text-xs font-semibold text-slate-600">
                        Site
                        <select
                            value={siteId}
                            onChange={event => setSiteId(event.target.value)}
                            className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-medium text-slate-800 outline-none focus:border-emerald-500"
                        >
                            <option value="all">All sites</option>
                            {availableSites.map(site => (
                                <option key={site.id} value={site.id}>
                                    {site.name}
                                </option>
                            ))}
                        </select>
                    </label>

                    <label className="text-xs font-semibold text-slate-600">
                        From date
                        <input
                            type="date"
                            value={startDate}
                            max={endDate || undefined}
                            onChange={event => setStartDate(event.target.value)}
                            className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 outline-none focus:border-emerald-500"
                        />
                    </label>

                    <label className="text-xs font-semibold text-slate-600">
                        To date
                        <input
                            type="date"
                            value={endDate}
                            min={startDate || undefined}
                            onChange={event => setEndDate(event.target.value)}
                            className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 outline-none focus:border-emerald-500"
                        />
                    </label>
                </div>
            </section>

            <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                <MetricCard
                    title="Total inspections"
                    value={metrics.total}
                    subtitle="Records matching selected filters"
                    icon={ClipboardList}
                    iconClass="border-blue-100 bg-blue-50 text-blue-600"
                />
                <MetricCard
                    title="Pass rate"
                    value={`${metrics.passRate}%`}
                    subtitle={`${metrics.passed} passed inspections`}
                    icon={CheckCircle2}
                    iconClass="border-emerald-100 bg-emerald-50 text-emerald-600"
                />
                <MetricCard
                    title="Failure rate"
                    value={`${metrics.failureRate}%`}
                    subtitle={`${metrics.failed} failed inspections`}
                    icon={AlertTriangle}
                    iconClass="border-rose-100 bg-rose-50 text-rose-600"
                />
                <MetricCard
                    title="Pending reviews"
                    value={metrics.pendingReviews}
                    subtitle="Pending or under review"
                    icon={Clock3}
                    iconClass="border-amber-100 bg-amber-50 text-amber-600"
                />
                <MetricCard
                    title="Overdue inspections"
                    value={metrics.overdue}
                    subtitle="Active inspections past due date"
                    icon={ShieldAlert}
                    iconClass="border-orange-100 bg-orange-50 text-orange-600"
                />
                <MetricCard
                    title="Completed inspections"
                    value={metrics.completed}
                    subtitle="Completed records in selected period"
                    icon={TrendingUp}
                    iconClass="border-sky-100 bg-sky-50 text-sky-600"
                />
            </section>

            <section className="grid gap-6 xl:grid-cols-2">
                <div className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs">
                    <h2 className="text-lg font-bold text-slate-900">
                        Inspection trend
                    </h2>
                    <p className="mt-1 text-xs text-slate-500">
                        Created and completed inspections by month
                    </p>

                    {metrics.trend.length === 0 ? (
                        <p className="py-12 text-center text-sm text-slate-500">
                            No trend data for this period.
                        </p>
                    ) : (
                        <div className="mt-6 space-y-5">
                            {metrics.trend.map(item => (
                                <div key={item.label}>
                                    <div className="mb-2 flex justify-between text-xs text-slate-600">
                                        <span>{item.label}</span>
                                        <span>
                                            {item.created} created · {item.completed} completed
                                        </span>
                                    </div>
                                    <div className="space-y-2">
                                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                                            <div
                                                className="h-full rounded-full bg-sky-500"
                                                style={{ width: `${(item.created / maxTrend) * 100}%` }}
                                            />
                                        </div>
                                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                                            <div
                                                className="h-full rounded-full bg-emerald-500"
                                                style={{ width: `${(item.completed / maxTrend) * 100}%` }}
                                            />
                                        </div>
                                    </div>
                                </div>
                            ))}
                            <div className="flex gap-5 pt-1 text-xs text-slate-500">
                                <span> <span className="mr-1 inline-block h-2 w-2 rounded-full bg-sky-500" /> Created</span>
                                <span> <span className="mr-1 inline-block h-2 w-2 rounded-full bg-emerald-500" /> Completed</span>
                            </div>
                        </div>
                    )}
                </div>

                <div className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs">
                    <h2 className="text-lg font-bold text-slate-900">
                        Most frequently failing rules
                    </h2>
                    <p className="mt-1 text-xs text-slate-500">
                        Failed checklist answers in the selected records
                    </p>

                    {metrics.failedRules.length === 0 ? (
                        <p className="py-12 text-center text-sm text-slate-500">
                            No failed rules found.
                        </p>
                    ) : (
                        <div className="mt-5 space-y-4">
                            {metrics.failedRules.map(rule => (
                                <div key={rule.questionId}>
                                    <div className="mb-1 flex justify-between gap-3 text-sm">
                                        <span className="text-slate-700">{rule.label}</span>
                                        <span className="shrink-0 font-semibold text-slate-900">
                                            {rule.count}
                                        </span>
                                    </div>
                                    <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                                        <div
                                            className="h-full rounded-full bg-red-500"
                                            style={{ width: `${(rule.count / maxRuleCount) * 100}%` }}
                                        />
                                    </div>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            </section>

            <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs">
                <div className="mb-4">
                    <h2 className="text-lg font-bold text-slate-900">Site risk ranking</h2>
                    <p className="mt-1 text-xs text-slate-500">
                        Higher scores indicate more operational risk
                    </p>
                </div>

                {metrics.siteRisks.length === 0 ? (
                    <p className="py-8 text-center text-sm text-slate-500">
                        No site risk data available.
                    </p>
                ) : (
                    <div className="space-y-4">
                        {metrics.siteRisks.map((site, index) => (
                            <div key={site.siteId}>
                                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                                    <div>
                                        <span className="mr-2 text-xs text-slate-400">
                                            #{index + 1}
                                        </span>
                                        <span className="font-medium text-slate-800">
                                            {site.siteName}
                                        </span>
                                    </div>
                                    <span className="text-sm font-semibold text-slate-900">
                                        Risk score: {site.score}
                                    </span>
                                </div>
                                <div className="mb-2 h-2 overflow-hidden rounded-full bg-slate-100">
                                    <div
                                        className="h-full rounded-full bg-amber-500"
                                        style={{ width: `${(site.score / maxRisk) * 100}%` }}
                                    />
                                </div>
                                <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                                    <span>{site.failedInspections} failed</span>
                                    <span>{site.overdueInspections} overdue</span>
                                    <span>{site.pendingReviews} pending reviews</span>
                                </div>
                            </div>
                        ))}
                    </div>
                )}

                <p className="mt-5 border-t border-slate-100 pt-3 text-xs text-slate-500">
                    {liveDashboard
                        ? 'Risk formula: failed inspections × 3 + failed findings × 2 + overdue active inspections × 2 + pending review items × 1.'
                        : 'Risk formula: failed inspections × 3 + overdue active inspections × 2 + pending reviews × 1.'}
                </p>
            </section>

            <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs">
                <div className="border-b border-slate-100 px-6 py-4">
                    <h2 className="text-lg font-bold text-slate-900">Items pending review</h2>
                    <p className="mt-1 text-xs text-slate-500">
                        {pendingReviews.length} item(s) in the selected filters
                    </p>
                </div>

                {pendingReviews.length === 0 ? (
                    <p className="p-8 text-center text-sm text-slate-500">
                        No inspections are waiting for review.
                    </p>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold text-slate-500">
                                <tr>
                                    <th className="px-6 py-3">Inspection</th>
                                    <th className="px-4 py-3">Site</th>
                                    <th className="px-4 py-3">Submitted</th>
                                    <th className="px-6 py-3">Review status</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {pendingReviews.map(item => {
                                    const siteLabel =
                                        item.siteName ||
                                        availableSites.find(s => s.id === item.siteId)?.name ||
                                        getSiteName(item.siteId)
                                    return (
                                        <tr key={item.id} className="transition hover:bg-slate-50/70">
                                            <td className="px-6 py-3.5 font-semibold text-slate-900">
                                                {item.title}
                                                <span className="mt-1 block text-xs font-normal text-slate-400">
                                                    {item.flaggedReason || item.id}
                                                </span>
                                            </td>
                                            <td className="px-4 py-3.5 text-slate-700">
                                                {siteLabel}
                                            </td>
                                            <td className="px-4 py-3.5 text-slate-500">
                                                {formatDate(item.submittedAt ?? item.createdAt)}
                                            </td>
                                            <td className="px-6 py-3.5">
                                                <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
                                                    {item.statusBadge}
                                                    {typeof item.confidenceScore === 'number'
                                                        ? ` (${Math.round(item.confidenceScore * 100)}%)`
                                                        : ''}
                                                </span>
                                            </td>
                                        </tr>
                                    )
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>
        </div>
    )
}
