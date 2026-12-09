
import { useState } from 'react'
import {
    Activity,
    AlertTriangle,
    Building2,
    CheckCircle2,
    Clock3,
} from 'lucide-react'
import {
    getDemoSite,
    type DemoUser,
} from '../../data/users'
import MetricCard from './MetricCard'
import ScreenState from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'

type SupervisorDashboardProps = {
    currentUser: DemoUser
    users: DemoUser[]
}

const teamColors = [
    'bg-blue-100 text-blue-700',
    'bg-violet-100 text-violet-700',
    'bg-emerald-100 text-emerald-700',
    'bg-amber-100 text-amber-700',
]

export default function SupervisorDashboard({
    currentUser,
    users,
}: SupervisorDashboardProps) {
    const { mode: uiStateMode, resetMode } = useUiState()
    const [inspectionStatusFilter, setInspectionStatusFilter] = useState<'all' | 'Passed' | 'Review'>('all')
    const site = getDemoSite(currentUser.siteId)

    const managers = users.filter(
        (user) =>
            user.role === 'manager' &&
            user.supervisorId === currentUser.id &&
            user.isActive,
    )

    const employees = users.filter(
        (user) =>
            user.role === 'employee' &&
            user.supervisorId === currentUser.id &&
            user.isActive,
    )

    const teamSize = managers.length + employees.length

    // Illustrative site-level demo figures.
    const siteMetrics = [
        {
            title: 'Total Inspections',
            value: '486',
            change: '+10.4%',
            trend: 'up',
            description: 'Compared to last month',
        },
        {
            title: 'Pass Rate',
            value: '95%',
            change: '+2.1%',
            trend: 'up',
            description: 'Site inspection pass rate',
        },
        {
            title: 'Pending Reviews',
            value: '8',
            change: '3 urgent',
            trend: 'warning',
            description: 'Awaiting review',
        },
        {
            title: 'Team Members',
            value: String(teamSize),
            change: `${managers.length} managers`,
            trend: 'neutral',
            description: 'Active assigned team',
        },
    ]

    const siteInspections = [
        {
            id: 'INS-2048',
            type: 'Safety Inspection',
            date: '18 Nov 2026',
            status: 'Passed',
        },
        {
            id: 'INS-2047',
            type: 'Equipment Check',
            date: '18 Nov 2026',
            status: 'Review',
        },
        {
            id: 'INS-2045',
            type: 'Facility Inspection',
            date: '17 Nov 2026',
            status: 'Passed',
        },
        {
            id: 'INS-2044',
            type: 'Storage Compliance',
            date: '16 Nov 2026',
            status: 'Review',
        },
    ]

    const activities = [
        {
            id: 1,
            title: 'Inspection completed',
            detail: 'Safety inspection submitted by the site team',
            time: '12 minutes ago',
            type: 'success',
        },
        {
            id: 2,
            title: 'Review required',
            detail: 'Three findings need supervisor attention',
            time: '35 minutes ago',
            type: 'warning',
        },
        {
            id: 3,
            title: 'Evidence uploaded',
            detail: 'New inspection evidence submitted',
            time: '1 hour ago',
            type: 'info',
        },
    ]

    const statusStyles: Record<string, string> = {
        Passed: 'border border-emerald-200 bg-emerald-100 text-emerald-700',
        Failed: 'border border-rose-200 bg-rose-100 text-rose-700',
        Review: 'border border-amber-200 bg-amber-100 text-amber-800',
    }

    const activityIcons = {
        success: CheckCircle2,
        warning: AlertTriangle,
        info: Activity,
    }

    const visibleSiteInspections = siteInspections.filter(
        item => inspectionStatusFilter === 'all' || item.status === inspectionStatusFilter,
    )

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6 pb-8">
                <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                    Site Supervisor Workspace
                </h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading site compliance telemetry...'
                            : uiStateMode === 'empty'
                              ? 'No site inspections recorded yet'
                              : uiStateMode === 'no_results'
                                ? 'No site inspections match selected filter'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Site telemetry service unavailable'
                                  : 'Supervisor workspace permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Clear filter'
                            : uiStateMode === 'service_unavailable'
                              ? 'Retry'
                              : 'Return to live view'
                    }
                    onAction={() => {
                        setInspectionStatusFilter('all')
                        resetMode()
                    }}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6 pb-8">
            {/* Welcome */}
            <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
                <div>
                    <p className="text-sm font-semibold text-emerald-700">
                        Wednesday, 18 November 2026
                    </p>
                    <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                        Welcome back, {currentUser.name.split(' ')[0]} 👋
                    </h1>
                    <p className="mt-2 text-sm text-slate-500">
                        Here's your assigned site's operational overview.
                    </p>
                </div>

                <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200/80 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-xs">
                    <Building2 size={17} className="text-emerald-600" />
                    {site?.name ?? 'Unassigned site'}
                </div>
            </section>

            {/* Operations notice */}
            <div className="flex items-center gap-2.5 rounded-2xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/70 px-4 py-3 text-sm text-emerald-900">
                <Activity size={17} className="shrink-0 text-emerald-600" />
                <span>
                    Demo workspace — operational metrics are illustrative.
                    Team membership is based on your assigned organization data.
                </span>
            </div>

            {/* Metrics */}
            <section>
                <div className="mb-4">
                    <h2 className="text-base font-semibold text-slate-900">
                        Site Performance
                    </h2>
                    <p className="mt-1 text-xs text-slate-400">
                        Overview of your assigned operations
                    </p>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                    {siteMetrics.map((metric) => (
                        <MetricCard key={metric.title} {...metric} />
                    ))}
                </div>
            </section>

            {/* Team */}
            <section>
                <div className="mb-4 flex items-center justify-between">
                    <div>
                        <h2 className="text-base font-semibold text-slate-900">
                            Your Management Team
                        </h2>
                        <p className="mt-1 text-xs text-slate-400">
                            Managers and employees assigned to your site
                        </p>
                    </div>
                    <span className="text-xs font-medium text-slate-500">
                        {teamSize} members
                    </span>
                </div>

                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                    {managers.map((manager, index) => {
                        const directReports = employees.filter(
                            (employee) => employee.managerId === manager.id,
                        )

                        return (
                            <div
                                key={manager.id}
                                className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs transition hover:shadow-md"
                            >
                                <div className="flex items-center justify-between">
                                    <div className="flex items-center gap-3">
                                        <div className={`flex h-10 w-10 items-center justify-center rounded-full text-sm font-bold ${teamColors[index % teamColors.length]}`}>
                                            {manager.name
                                                .split(' ')
                                                .map((part) => part[0])
                                                .join('')}
                                        </div>
                                        <div>
                                            <h3 className="text-sm font-semibold text-slate-900">
                                                {manager.name}
                                            </h3>
                                            <p className="text-xs text-slate-400">
                                                Manager · {manager.employeeId}
                                            </p>
                                        </div>
                                    </div>
                                    <span className="rounded-full border border-emerald-200 bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                                        Active
                                    </span>
                                </div>

                                <div className="mt-4 border-t border-slate-100 pt-3">
                                    <div className="mb-3 flex items-center justify-between">
                                        <span className="text-xs font-medium text-slate-500">
                                            Assigned employees
                                        </span>
                                        <span className="text-sm font-semibold text-slate-800">
                                            {directReports.length}
                                        </span>
                                    </div>

                                    <div className="flex flex-wrap gap-2">
                                        {directReports.length > 0 ? (
                                            directReports.map((employee) => (
                                                <span
                                                    key={employee.id}
                                                    className="rounded-full bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700"
                                                >
                                                    {employee.name}
                                                </span>
                                            ))
                                        ) : (
                                            <span className="text-xs text-slate-400">
                                                No employees assigned
                                            </span>
                                        )}
                                    </div>
                                </div>
                            </div>
                        )
                    })}
                </div>
            </section>

            {/* Site inspections and activity */}
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-3">
                <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs xl:col-span-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-6 py-4">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">
                                Recent Site Inspections
                            </h2>
                            <p className="mt-0.5 text-xs text-slate-500">
                                Latest inspection records for your site
                            </p>
                        </div>
                        <select
                            aria-label="Filter site inspections"
                            value={inspectionStatusFilter}
                            onChange={e => setInspectionStatusFilter(e.target.value as any)}
                            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700"
                        >
                            <option value="all">All statuses</option>
                            <option value="Passed">Passed</option>
                            <option value="Review">Review</option>
                        </select>
                    </div>

                    <div className="overflow-x-auto">
                        <table className="w-full min-w-[550px] text-left text-sm">
                            <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold text-slate-500">
                                <tr>
                                    <th className="px-6 py-3">Inspection</th>
                                    <th className="px-4 py-3">Date</th>
                                    <th className="px-6 py-3">Status</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {visibleSiteInspections.length === 0 ? (
                                    <tr>
                                        <td colSpan={3} className="p-4">
                                            <ScreenState
                                                kind="no_results"
                                                compact
                                                actionLabel="Clear filter"
                                                onAction={() => setInspectionStatusFilter('all')}
                                            />
                                        </td>
                                    </tr>
                                ) : (
                                    visibleSiteInspections.map((inspection) => (
                                    <tr key={inspection.id} className="transition hover:bg-slate-50/70">
                                        <td className="px-6 py-3.5">
                                            <p className="font-semibold text-slate-900">
                                                {inspection.type}
                                            </p>
                                            <p className="mt-0.5 text-xs text-slate-400">
                                                {inspection.id}
                                            </p>
                                        </td>
                                        <td className="px-4 py-3.5 text-slate-600">
                                            {inspection.date}
                                        </td>
                                        <td className="px-6 py-3.5">
                                            <span className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ${statusStyles[inspection.status]}`}>
                                                {inspection.status}
                                            </span>
                                        </td>
                                    </tr>
                                )))}
                            </tbody>
                        </table>
                    </div>
                </div>

                {/* Activity */}
                <div className="rounded-2xl border border-slate-200/80 bg-white shadow-xs">
                    <div className="border-b border-slate-100 px-6 py-4">
                        <h2 className="text-lg font-bold text-slate-900">
                            Site Activity
                        </h2>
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
                                    <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${iconStyle}`}>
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
            </section>
        </div>
    )
}
