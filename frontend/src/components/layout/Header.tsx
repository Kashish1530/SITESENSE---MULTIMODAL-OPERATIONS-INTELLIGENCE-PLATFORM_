import { useEffect, useRef, useState } from 'react'
import {
    Bell,
    Bot,
    Building2,
    Crown,
    Menu,
    Search,
    LogOut,
    Eye,
    HardHat,
    CheckCheck,
    ChevronRight,
} from 'lucide-react'
import type { DemoUser } from '../../data/users'
import {
    getNotificationsApi,
    getStoredAccessToken,
    markAllNotificationsReadApi,
    markNotificationReadApi,
    type BackendNotification,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'
import { UI_STATE_LABELS, useUiState, type UiStateMode } from '../../contexts/UiStateContext'

type HeaderProps = {
    onMenuClick: () => void
    activePage: string
    currentUser: DemoUser
    onLogout: () => void
    onNavigate?: (page: string) => void
}

function getInitials(name: string) {
    return name
        .split(' ')
        .map(part => part[0])
        .join('')
        .slice(0, 2)
        .toUpperCase()
}

function formatTimeAgo(iso: string | null) {
    if (!iso) return 'Just now'
    const dt = new Date(iso)
    if (Number.isNaN(dt.getTime())) return 'Recent'
    const diffMins = Math.floor((Date.now() - dt.getTime()) / 60000)
    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    const diffHours = Math.floor(diffMins / 60)
    if (diffHours < 24) return `${diffHours}h ago`
    return formatStandardDateTime(dt)
}

export default function Header({
    onMenuClick,
    activePage,
    currentUser,
    onLogout,
    onNavigate,
}: HeaderProps) {
    const { mode: uiStateMode, setMode: setUiStateMode } = useUiState()
    const [profileOpen, setProfileOpen] = useState(false)

    // Notifications state
    const [notificationsOpen, setNotificationsOpen] = useState(false)
    const [notifications, setNotifications] = useState<BackendNotification[]>([])
    const [unreadCount, setUnreadCount] = useState(0)
    const [loadingNotifications, setLoadingNotifications] = useState(false)
    const notifBoxRef = useRef<HTMLDivElement | null>(null)
    const profileBoxRef = useRef<HTMLDivElement | null>(null)

    const isAdmin = currentUser.role === 'admin'
    const isReviewer = currentUser.role === 'reviewer'
    const isManager = currentUser.role === 'manager'
    const isFieldSupervisor = currentUser.role === 'employee'
    const companyName = currentUser.companyName?.trim() || null
    const roleLabel = isFieldSupervisor ? 'Field Supervisor' : currentUser.role
    const headerTitle =
        isFieldSupervisor && activePage === 'My Dashboard'
            ? 'Field Supervisor Dashboard'
            : isReviewer && activePage === 'Review Queue'
                ? 'Compliance Review Queue'
                : activePage
    const headerSubtitle = isFieldSupervisor
        ? 'Capture site data, upload inspections and track processing status'
        : isAdmin
            ? 'Manage platform, users, sites, policies and system configuration'
            : isReviewer
                ? 'Review and verify AI results, correct extractions and approve findings'
                : currentUser.role === 'manager'
                    ? 'Monitor assigned teams, site pass rates, and inspection remediation'
                    : 'Monitor site compliance, AI inspections, and policy intelligence'


    const loadNotifications = async () => {
        const token = getStoredAccessToken()
        if (!token) return
        setLoadingNotifications(true)
        try {
            const data = await getNotificationsApi(20, true)
            const unreadItems = data.items.filter(item => !item.is_read && item.status !== 'read')
            setNotifications(unreadItems)
            setUnreadCount(data.unread_count)
        } catch {
            // Leave current notifications empty if offline
        } finally {
            setLoadingNotifications(false)
        }
    }

    // Load notifications on login and refresh on app events or 30s intervals
    useEffect(() => {
        if (!getStoredAccessToken()) return
        void loadNotifications()
        const onRefresh = () => {
            void loadNotifications()
        }
        window.addEventListener('sitesense-notifications-refresh', onRefresh)
        const timer = window.setInterval(() => {
            void loadNotifications()
        }, 30000)
        return () => {
            window.removeEventListener('sitesense-notifications-refresh', onRefresh)
            window.clearInterval(timer)
        }
    }, [currentUser.id])

    // Escape / outside click closes popovers
    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape') {
                setNotificationsOpen(false)
                setProfileOpen(false)
            }
        }
        const handleClickOutside = (e: MouseEvent) => {
            if (notifBoxRef.current && !notifBoxRef.current.contains(e.target as Node)) {
                setNotificationsOpen(false)
            }
            if (profileBoxRef.current && !profileBoxRef.current.contains(e.target as Node)) {
                setProfileOpen(false)
            }
        }
        window.addEventListener('keydown', handleKeyDown)
        document.addEventListener('mousedown', handleClickOutside)
        return () => {
            window.removeEventListener('keydown', handleKeyDown)
            document.removeEventListener('mousedown', handleClickOutside)
        }
    }, [currentUser.role])

    const handleToggleNotifications = () => {
        const nextOpen = !notificationsOpen
        setProfileOpen(false)
        setNotificationsOpen(nextOpen)
        if (nextOpen && getStoredAccessToken()) {
            void loadNotifications()
        }
    }

    const getNotificationDestination = (n: BackendNotification): { page: string; openTicketApprovals?: boolean } => {
        const typeLow = (n.notification_type || '').toLowerCase()
        const textLow = `${n.title || ''} ${n.message || ''}`.toLowerCase()

        if (typeLow === 'task_assigned') {
            return { page: isFieldSupervisor ? 'My Tasks' : 'Inspections' }
        }
        if (typeLow === 'task_submitted_review') {
            return { page: isFieldSupervisor ? 'My Tasks' : 'Review Queue' }
        }
        if (typeLow.includes('ticket') || textLow.includes('tck-') || textLow.includes('approval required')) {
            if (isManager) {
                return { page: 'Overview', openTicketApprovals: true }
            }
            if (isFieldSupervisor) {
                return { page: 'My Tasks' }
            }
            return { page: 'Review Queue' }
        }
        if (typeLow.includes('review') || textLow.includes('review queue') || textLow.includes('human review')) {
            return { page: isFieldSupervisor ? 'My Tasks' : 'Review Queue' }
        }
        if (typeLow.includes('inspection') || textLow.includes('inspection')) {
            return { page: 'Inspections' }
        }
        return { page: isFieldSupervisor ? 'My Tasks' : 'Review Queue' }
    }

    const handleNotificationClick = async (n: BackendNotification) => {
        setNotifications(prev => prev.filter(item => item.id !== n.id))
        if (!n.is_read) {
            setUnreadCount(prev => Math.max(0, prev - 1))
            if (getStoredAccessToken()) {
                void markNotificationReadApi(n.id).catch(() => {})
            }
        }
        setNotificationsOpen(false)
        if (onNavigate) {
            const dest = getNotificationDestination(n)
            if (dest.openTicketApprovals) {
                try {
                    sessionStorage.setItem('sitesense_open_ticket_approvals', '1')
                } catch {
                    // Ignore storage errors
                }
            }
            onNavigate(dest.page)
            if (dest.openTicketApprovals) {
                window.dispatchEvent(new CustomEvent('sitesense-open-ticket-approvals'))
            }
        }
    }

    const handleMarkAllRead = async () => {
        setNotifications([])
        setUnreadCount(0)
        if (getStoredAccessToken()) {
            void markAllNotificationsReadApi().catch(() => {})
        }
    }

    return (
        <header className="sticky top-0 z-30 flex h-[72px] shrink-0 items-center justify-between border-b border-slate-200/80 bg-white/95 px-4 backdrop-blur sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-3">
                <button
                    onClick={onMenuClick}
                    className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
                    aria-label="Open navigation"
                >
                    <Menu size={21} />
                </button>

                {!(isAdmin && activePage === 'Overview') && (
                    <>
                        <div
                            className={`hidden h-10 w-10 shrink-0 items-center justify-center rounded-xl border sm:flex ${
                                isFieldSupervisor
                                    ? 'border-amber-200/70 bg-amber-50 text-amber-500'
                                    : isAdmin
                                      ? 'border-indigo-200/80 bg-indigo-50 text-indigo-600'
                                      : isReviewer
                                        ? 'border-amber-200/80 bg-amber-50 text-orange-600'
                                        : isManager
                                          ? 'border-blue-200/80 bg-blue-50 text-blue-600'
                                          : 'border-emerald-200/80 bg-emerald-50 text-emerald-600'
                            }`}
                        >
                            {isAdmin ? <Crown size={21} /> : isReviewer ? <Search size={20} /> : <HardHat size={22} />}
                        </div>

                        <div className="min-w-0">
                            <h2 className="truncate text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
                                {headerTitle}
                            </h2>
                            <p className="hidden text-xs text-slate-500 sm:block">
                                {headerSubtitle}
                            </p>
                        </div>
                    </>
                )}
            </div>

            <div className="flex items-center gap-2 sm:gap-3">
                <select
                    aria-label="UI state mode"
                    value={uiStateMode}
                    onChange={e => setUiStateMode(e.target.value as UiStateMode)}
                    title="Preview non-happy states on this screen"
                    className="hidden max-w-[170px] rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs font-medium text-slate-600 outline-none transition focus:border-indigo-400 md:block"
                >
                    {(Object.keys(UI_STATE_LABELS) as UiStateMode[]).map(mode => (
                        <option key={mode} value={mode}>
                            {UI_STATE_LABELS[mode]}
                        </option>
                    ))}
                </select>
                {onNavigate && activePage !== 'Intelligence Chat' && (
                    <button
                        type="button"
                        onClick={() => onNavigate('Intelligence Chat')}
                        className={`hidden items-center gap-1.5 rounded-xl bg-gradient-to-r px-3 py-2 text-xs font-semibold text-white shadow-sm transition sm:inline-flex ${
                            isAdmin
                                ? 'from-indigo-600 to-violet-600 hover:from-indigo-700 hover:to-violet-700'
                                : isReviewer
                                  ? 'from-orange-500 to-amber-600 hover:from-orange-600 hover:to-amber-700'
                                  : isManager
                                    ? 'from-blue-600 to-indigo-600 hover:from-blue-700 hover:to-indigo-700'
                                    : 'from-emerald-600 to-teal-600 hover:from-emerald-700 hover:to-teal-700'
                        }`}
                    >
                        <Bot size={15} />
                        AI Agent Chat
                    </button>
                )}

                {/* Notifications Dropdown Showing Title & Message */}
                <div ref={notifBoxRef} className="relative">
                    <button
                        type="button"
                        onClick={handleToggleNotifications}
                        className="relative rounded-lg p-2 text-slate-500 hover:bg-slate-100"
                        aria-label="Notifications"
                        aria-expanded={notificationsOpen}
                    >
                        <Bell size={19} />
                        {unreadCount > 0 && (
                            <span className="absolute right-1 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
                                {unreadCount > 9 ? '9+' : unreadCount}
                            </span>
                        )}
                    </button>

                    {notificationsOpen && (
                        <div
                            aria-label="Notifications panel"
                            className="absolute right-0 top-full z-50 mt-2 w-80 sm:w-96 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
                        >
                            <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-4 py-2.5">
                                <div className="flex items-center gap-2">
                                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                                        Notifications
                                    </h3>
                                    {unreadCount > 0 && (
                                        <span className="rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700">
                                            {unreadCount} new
                                        </span>
                                    )}
                                </div>
                                {notifications.length > 0 && (
                                    <button
                                        type="button"
                                        onClick={() => void handleMarkAllRead()}
                                        className="inline-flex cursor-pointer items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:text-emerald-800"
                                    >
                                        <CheckCheck size={13} />
                                        Mark all read
                                    </button>
                                )}
                            </div>

                            <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
                                {loadingNotifications && notifications.length === 0 ? (
                                    <p className="px-4 py-6 text-center text-xs text-slate-500">
                                        Loading notifications...
                                    </p>
                                ) : notifications.length === 0 ? (
                                    <div className="px-4 py-6 text-center">
                                        <p className="text-xs font-semibold text-slate-700">
                                            You're all caught up
                                        </p>
                                        <p className="mt-1 text-[11px] text-slate-500">
                                            No unread notifications. Alerts for ticket approvals, reviews, and inspections will appear here.
                                        </p>
                                    </div>
                                ) : (
                                    notifications.map(n => {
                                        const dest = getNotificationDestination(n)
                                        return (
                                            <button
                                                key={n.id}
                                                type="button"
                                                onClick={() => void handleNotificationClick(n)}
                                                className={`group flex w-full cursor-pointer flex-col gap-1 px-4 py-3 text-left transition hover:bg-slate-50 focus:bg-slate-50 focus:outline-none ${
                                                    !n.is_read ? 'bg-emerald-50/40' : 'bg-white'
                                                }`}
                                            >
                                                <div className="flex items-start justify-between gap-2">
                                                    <p className="text-xs font-semibold text-slate-900 group-hover:text-indigo-700">
                                                        {n.title}
                                                    </p>
                                                    <div className="flex shrink-0 items-center gap-1.5">
                                                        {!n.is_read && (
                                                            <span className="h-2 w-2 rounded-full bg-emerald-500" />
                                                        )}
                                                        <ChevronRight
                                                            size={14}
                                                            className="text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-indigo-500"
                                                        />
                                                    </div>
                                                </div>
                                                <p className="text-xs leading-relaxed text-slate-600">
                                                    {n.message}
                                                </p>
                                                <div className="mt-0.5 flex items-center justify-between text-[10px] text-slate-400">
                                                    <span className="capitalize">
                                                        {(n.notification_type || 'alert').replace(/_/g, ' ')} · Open {dest.openTicketApprovals ? 'Ticket Approvals' : dest.page}
                                                    </span>
                                                    <span>{formatTimeAgo(n.created_at)}</span>
                                                </div>
                                            </button>
                                        )
                                    })
                                )}
                            </div>
                        </div>
                    )}
                </div>

                <div ref={profileBoxRef} className="relative">
                    <button
                        type="button"
                        onClick={() => {
                            setNotificationsOpen(false)
                            setProfileOpen(!profileOpen)
                        }}
                        className="flex h-9 w-9 items-center justify-center rounded-full p-0.5 transition hover:ring-2 hover:ring-indigo-200"
                        aria-expanded={profileOpen}
                        aria-label="Open account menu"
                        title={companyName ? `${currentUser.name} @ ${companyName}` : currentUser.name}
                    >
                        <div className={`flex h-8 w-8 items-center justify-center rounded-full text-xs font-bold text-white shadow-xs ${isAdmin ? 'bg-indigo-600' : isReviewer ? 'bg-orange-500' : isManager ? 'bg-blue-600' : 'bg-emerald-500'}`}>
                            {getInitials(currentUser.name)}
                        </div>
                    </button>

                    {profileOpen && (
                        <div className="absolute right-0 top-full z-50 mt-2 w-64 rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                            <div className="border-b border-slate-100 px-3 py-3">
                                <p className="truncate text-sm font-semibold text-slate-800">
                                    {currentUser.name}
                                </p>
                                <p className="mt-1 truncate text-xs text-slate-500">
                                    {currentUser.email}
                                </p>
                                <p className="mt-1 text-xs capitalize text-blue-600">
                                    {roleLabel}
                                    {companyName ? ` @ ${companyName}` : ''}
                                </p>
                                {companyName && (
                                    <p
                                        className="mt-1 flex items-center gap-1.5 truncate text-xs font-medium text-slate-600"
                                        title={companyName}
                                    >
                                        <Building2 size={13} className="shrink-0 text-slate-400" />
                                        <span className="truncate">{companyName}</span>
                                    </p>
                                )}
                                <div className="mt-2 inline-flex items-center gap-1 rounded-md bg-amber-50 px-2 py-1 text-[10px] font-bold uppercase tracking-wide text-amber-700">
                                    <Eye size={12} />
                                    Preview identity
                                </div>
                            </div>

                            <button
                                onClick={() => {
                                    setProfileOpen(false)
                                    onLogout()
                                }}
                                className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm font-medium text-red-600 hover:bg-red-50"
                            >
                                <LogOut size={17} />
                                Sign out
                            </button>
                        </div>
                    )}
                </div>
            </div>
        </header>
    )
}
