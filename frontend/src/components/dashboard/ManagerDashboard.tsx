
import { useState } from 'react'
import {
    Activity,
    AlertTriangle,
    CheckCircle2,
    Clock3,
    ListTodo,
    Users,
} from 'lucide-react'
import { type DemoUser } from '../../data/users'
import MetricCard from './MetricCard'
import ScreenState from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'

type ManagerDashboardProps = {
    currentUser: DemoUser
    users: DemoUser[]
}

const employeeColors = [
    'bg-blue-100 text-blue-700',
    'bg-violet-100 text-violet-700',
    'bg-emerald-100 text-emerald-700',
    'bg-amber-100 text-amber-700',
]

export default function ManagerDashboard({
    currentUser,
    users,
}: ManagerDashboardProps) {
    const { mode: uiStateMode, resetMode } = useUiState()
    const [taskStatusFilter, setTaskStatusFilter] = useState<'all' | 'In Progress' | 'Pending' | 'Review'>('all')
    const employees = users.filter(
        (user) =>
            user.role === 'employee' &&
            user.managerId === currentUser.id &&
            user.isActive,
    )

    const metrics = [
        {
            title: 'Team Members',
            value: String(employees.length),
            change: 'Active employees',
            trend: 'neutral',
            description: 'Your assigned team',
        },
        {
            title: 'Assigned Tasks',
            value: '18',
            change: '+3 new',
            trend: 'up',
            description: 'Illustrative demo workload',
        },
        {
            title: 'Pending Reviews',
            value: '5',
            change: '2 urgent',
            trend: 'warning',
            description: 'Awaiting your attention',
        },
        {
            title: 'Completed Inspections',
            value: '42',
            change: '+8.5%',
            trend: 'up',
            description: 'Compared to last month',
        },
    ]

    const tasks = [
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

    const activities = [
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

    const taskStyles: Record<string, string> = {
        'In Progress': 'border border-sky-200 bg-sky-100 text-sky-700',
        Pending: 'border border-amber-200 bg-amber-100 text-amber-800',
        Review: 'border border-emerald-200 bg-emerald-100 text-emerald-700',
    }

    const activityIcons = {
        success: CheckCircle2,
        warning: AlertTriangle,
        info: Activity,
    }

    const visibleTasks = tasks.filter(
        t => taskStatusFilter === 'all' || t.status === taskStatusFilter,
    )

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6 pb-8">
                <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                    Manager Workspace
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
                        Here's what's happening with your team today.
                    </p>
                </div>

                <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200/80 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-xs">
                    <Users size={17} className="text-emerald-600" />
                    {employees.length} assigned employees
                </div>
            </section>

            {/* Operations notice */}
            <div className="flex items-center gap-2.5 rounded-2xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/70 px-4 py-3 text-sm text-emerald-900">
                <Activity size={17} className="shrink-0 text-emerald-600" />
                <span>
                    Demo workspace — task, inspection and activity figures
                    are illustrative. Team membership uses assigned account data.
                </span>
            </div>

            {/* Metrics */}
            <section>
                <div className="mb-4">
                    <h2 className="text-base font-semibold text-slate-900">
                        Team Overview
                    </h2>
                    <p className="mt-1 text-xs text-slate-400">
                        Your team's current workload and performance
                    </p>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                    {metrics.map((metric) => (
                        <MetricCard key={metric.title} {...metric} />
                    ))}
                </div>
            </section>

            {/* Employees */}
            <section>
                <div className="mb-4 flex items-center justify-between">
                    <div>
                        <h2 className="text-base font-semibold text-slate-900">
                            My Employees
                        </h2>
                        <p className="mt-1 text-xs text-slate-400">
                            Employees directly assigned to you
                        </p>
                    </div>
                    <span className="text-xs font-medium text-slate-500">
                        {employees.length} members
                    </span>
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                    {employees.map((employee, index) => (
                        <div
                            key={employee.id}
                            className="flex items-center gap-3 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md"
                        >
                            <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-sm font-bold ${employeeColors[index % employeeColors.length]}`}>
                                {employee.name
                                    .split(' ')
                                    .map((part) => part[0])
                                    .join('')}
                            </div>

                            <div className="min-w-0 flex-1">
                                <h3 className="truncate text-sm font-semibold text-slate-800">
                                    {employee.name}
                                </h3>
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
            </section>

            {/* Tasks and activity */}
            <section className="grid grid-cols-1 gap-5 xl:grid-cols-3">
                <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs xl:col-span-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-6 py-4">
                        <div className="flex items-center gap-2">
                            <ListTodo size={18} className="text-emerald-600" />
                            <div>
                                <h2 className="text-lg font-bold text-slate-900">
                                    Team Tasks
                                </h2>
                                <p className="mt-0.5 text-xs text-slate-500">
                                    Illustrative assigned task list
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
                        </select>
                    </div>

                    <div className="overflow-x-auto">
                        <table className="w-full min-w-[570px] text-left text-sm">
                            <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold text-slate-500">
                                <tr>
                                    <th className="px-6 py-3">Task</th>
                                    <th className="px-4 py-3">Assignee</th>
                                    <th className="px-4 py-3">Due</th>
                                    <th className="px-6 py-3">Status</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {visibleTasks.length === 0 ? (
                                    <tr>
                                        <td colSpan={4} className="p-4">
                                            <ScreenState
                                                kind="no_results"
                                                compact
                                                actionLabel="Clear filter"
                                                onAction={() => setTaskStatusFilter('all')}
                                            />
                                        </td>
                                    </tr>
                                ) : (
                                    visibleTasks.map((task) => (
                                    <tr key={task.id} className="transition hover:bg-slate-50/70">
                                        <td className="px-6 py-3.5">
                                            <p className="font-semibold text-slate-900">
                                                {task.title}
                                            </p>
                                            <p className="mt-0.5 text-xs text-slate-400">
                                                {task.id}
                                            </p>
                                        </td>
                                        <td className="px-4 py-3.5 text-slate-600">
                                            {task.assignee}
                                        </td>
                                        <td className="px-4 py-3.5 text-slate-500">
                                            {task.due}
                                        </td>
                                        <td className="px-6 py-3.5">
                                            <span className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ${taskStyles[task.status]}`}>
                                                {task.status}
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
                            Team Activity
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
