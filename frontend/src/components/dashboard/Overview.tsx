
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
import { getSitesApi } from '../../api/client'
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
    if (!value) return '—'
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return '—'
    return date.toLocaleDateString()
}

function getSiteName(siteId: string) {
    return DEMO_SITES.find(site => site.id === siteId)?.name ?? siteId
}

export default function Overview({
    inspections,
    users = [],
    onNavigate,
}: OverviewProps) {
    const [siteId, setSiteId] = useState('all')
    const [startDate, setStartDate] = useState('')
    const [endDate, setEndDate] = useState('')
    const [loadedSites, setLoadedSites] = useState<DemoSite[]>([])

    useEffect(() => {
        getSitesApi()
            .then(sites => {
                if (Array.isArray(sites) && sites.length > 0) {
                    setLoadedSites(sites.map((s: any) => ({
                        id: s.id,
                        name: s.name,
                        region: s.region || 'Default Region',
                        type: s.type,
                        location: s.location,
                        active: s.active !== false,
                    })))
                }
            })
            .catch(console.error)
    }, [])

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

    const metrics = useMemo(
        () => calculateManagementDashboard(
            inspections,
            filters,
            new Date(),
        ),
        [inspections, filters],
    )

    const pendingReviews = useMemo(
        () => filteredInspections
            .filter(inspection => {
                const status = getReviewStatus(inspection)
                return status === 'Pending' || status === 'Under Review'
            })
            .sort((a, b) => {
                const aDate = a.submittedAt ?? a.createdAt
                const bDate = b.submittedAt ?? b.createdAt
                return new Date(aDate).getTime() - new Date(bDate).getTime()
            }),
        [filteredInspections],
    )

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

    function clearFilters() {
        setSiteId('all')
        setStartDate('')
        setEndDate('')
    }

    return (
        <div className="space-y-6 pb-8">
            <AdminDashboard
                inspections={inspections}
                users={users}
                onNavigate={onNavigate}
            />

            <div className="flex flex-col gap-3 pt-2 sm:flex-row sm:items-start sm:justify-between">
                <div>
                    <h2 className="text-xl font-bold tracking-tight text-slate-900">
                        Operational Risk &amp; Compliance Analytics
                    </h2>
                    <p className="mt-1 text-sm text-slate-500">
                        Cross-site inspection performance, rule failure breakdown, and review queue
                    </p>
                </div>
            </div>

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
                    Risk formula: failed inspections × 3 + overdue active inspections × 2
                    + pending reviews × 1.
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
                                {pendingReviews.map(inspection => {
                                    const status = getReviewStatus(inspection)
                                    return (
                                        <tr key={inspection.id} className="transition hover:bg-slate-50/70">
                                            <td className="px-6 py-3.5 font-semibold text-slate-900">
                                                {inspection.title}
                                                <span className="mt-1 block text-xs font-normal text-slate-400">
                                                    {inspection.id}
                                                </span>
                                            </td>
                                            <td className="px-4 py-3.5 text-slate-700">
                                                {getSiteName(inspection.siteId)}
                                            </td>
                                            <td className="px-4 py-3.5 text-slate-500">
                                                {formatDate(inspection.submittedAt ?? inspection.createdAt)}
                                            </td>
                                            <td className="px-6 py-3.5">
                                                <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
                                                    {status}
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
