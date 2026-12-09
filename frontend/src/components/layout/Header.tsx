import { useEffect, useMemo, useRef, useState } from 'react'
import {
    Bell,
    Bot,
    ChevronDown,
    Crown,
    Menu,
    Search,
    Command,
    LogOut,
    Eye,
    HardHat,
    FileText,
    Building2,
    ClipboardCheck,
    BookOpen,
    Compass,
    CheckCheck,
    X,
} from 'lucide-react'
import type { DemoUser } from '../../data/users'
import { getRoleConfig } from '../../data/roles'
import {
    UI_STATE_LABELS,
    useUiState,
    type UiStateMode,
} from '../../contexts/UiStateContext'
import {
    getInspectionsApi,
    getNotificationsApi,
    getPoliciesApi,
    getReportsApi,
    getSitesApi,
    getStoredAccessToken,
    markAllNotificationsReadApi,
    markNotificationReadApi,
    type BackendNotification,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'

type HeaderProps = {
    onMenuClick: () => void
    activePage: string
    currentUser: DemoUser
    onLogout: () => void
    onNavigate?: (page: string) => void
}

type SearchResultItem = {
    id: string
    title: string
    subtitle: string
    category: 'Page' | 'Site' | 'Policy' | 'Inspection' | 'Report'
    targetPage: string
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
    const [profileOpen, setProfileOpen] = useState(false)

    // Upper header live search state
    const [searchOpen, setSearchOpen] = useState(false)
    const [searchQuery, setSearchQuery] = useState('')
    const [liveRecords, setLiveRecords] = useState<SearchResultItem[]>([])
    const [isLoadingSearch, setIsLoadingSearch] = useState(false)
    const searchLoadedRef = useRef(false)
    const searchInputRef = useRef<HTMLInputElement | null>(null)
    const searchBoxRef = useRef<HTMLDivElement | null>(null)

    // Notifications state
    const [notificationsOpen, setNotificationsOpen] = useState(false)
    const [notifications, setNotifications] = useState<BackendNotification[]>([])
    const [unreadCount, setUnreadCount] = useState(0)
    const [loadingNotifications, setLoadingNotifications] = useState(false)
    const notifBoxRef = useRef<HTMLDivElement | null>(null)
    const { mode: uiStateMode, setMode: setUiStateMode } = useUiState()

    const isAdmin = currentUser.role === 'admin'
    const isReviewer = currentUser.role === 'reviewer'
    const isManager = currentUser.role === 'manager'
    const isFieldSupervisor = currentUser.role === 'employee'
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

    const roleConfig = useMemo(() => getRoleConfig(currentUser.role), [currentUser.role])

    const pageItems = useMemo<SearchResultItem[]>(
        () =>
            roleConfig.navigation.map(nav => ({
                id: `page-${nav}`,
                title: nav,
                subtitle: `Navigate to ${nav} workspace`,
                category: 'Page',
                targetPage: nav,
            })),
        [roleConfig.navigation],
    )

    const fetchLiveSearchData = async () => {
        const token = getStoredAccessToken()
        if (!token || searchLoadedRef.current) return
        searchLoadedRef.current = true
        setIsLoadingSearch(true)
        try {
            const canSeeReports = ['admin', 'supervisor', 'manager', 'reviewer'].includes(currentUser.role)
            const [sites, policies, inspections, reports] = await Promise.all([
                getSitesApi().catch(() => []),
                getPoliciesApi().catch(() => []),
                getInspectionsApi().catch(() => []),
                canSeeReports ? getReportsApi().catch(() => []) : Promise.resolve([]),
            ])

            const collected: SearchResultItem[] = []
            for (const s of sites || []) {
                collected.push({
                    id: `site-${s.id}`,
                    title: s.name || String(s.id),
                    subtitle: `${s.type || 'Facility'}${s.region ? ` · ${s.region}` : ''}`,
                    category: 'Site',
                    targetPage: roleConfig.navigation.includes('Sites & Zones') ? 'Sites & Zones' : 'Inspections',
                })
            }
            for (const p of policies || []) {
                collected.push({
                    id: `pol-${p.id}`,
                    title: p.title || p.source_file || 'Policy Document',
                    subtitle: `${p.source_file || 'PDF'}${p.version ? ` · v${p.version}` : ''}`,
                    category: 'Policy',
                    targetPage: 'Policies & Knowledge',
                })
            }
            for (const insp of (inspections || []).slice(0, 20)) {
                const rawSummary = (insp as any).summary as string | undefined
                collected.push({
                    id: `insp-${insp.id}`,
                    title: rawSummary || (insp.site_name ? `Inspection — ${insp.site_name}` : `Inspection ${String(insp.id).slice(0, 8)}`),
                    subtitle: `Status: ${insp.status || 'pending'}${insp.site_name ? ` · ${insp.site_name}` : ''}`,
                    category: 'Inspection',
                    targetPage: 'Inspections',
                })
            }
            for (const rep of (reports || []).slice(0, 15)) {
                collected.push({
                    id: `rep-${rep.id || rep.report_code}`,
                    title: rep.title || rep.report_code || 'Compliance Report',
                    subtitle: `${rep.report_code || 'Report'} · ${rep.overall_status || rep.status || 'generated'}`,
                    category: 'Report',
                    targetPage: 'Report Viewer',
                })
            }
            setLiveRecords(collected)
        } finally {
            setIsLoadingSearch(false)
        }
    }

    const loadNotifications = async () => {
        const token = getStoredAccessToken()
        if (!token) return
        setLoadingNotifications(true)
        try {
            const data = await getNotificationsApi(20)
            setNotifications(data.items)
            setUnreadCount(data.unread_count)
        } catch {
            // Leave current notifications empty if offline
        } finally {
            setLoadingNotifications(false)
        }
    }

    // Load notifications once on login when a session token is present
    useEffect(() => {
        if (getStoredAccessToken()) {
            void loadNotifications()
        }
    }, [currentUser.id])

    // Ctrl+K / Cmd+K opens header search; Escape / outside click closes popovers
    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
                e.preventDefault()
                setNotificationsOpen(false)
                setProfileOpen(false)
                setSearchOpen(true)
                void fetchLiveSearchData()
                setTimeout(() => searchInputRef.current?.focus(), 0)
            } else if (e.key === 'Escape') {
                setSearchOpen(false)
                setNotificationsOpen(false)
                setProfileOpen(false)
            }
        }
        const handleClickOutside = (e: MouseEvent) => {
            if (searchBoxRef.current && !searchBoxRef.current.contains(e.target as Node)) {
                setSearchOpen(false)
            }
            if (notifBoxRef.current && !notifBoxRef.current.contains(e.target as Node)) {
                setNotificationsOpen(false)
            }
        }
        window.addEventListener('keydown', handleKeyDown)
        document.addEventListener('mousedown', handleClickOutside)
        return () => {
            window.removeEventListener('keydown', handleKeyDown)
            document.removeEventListener('mousedown', handleClickOutside)
        }
    }, [currentUser.role])

    const searchResults = useMemo(() => {
        const q = searchQuery.trim().toLowerCase()
        const all = [...pageItems, ...liveRecords]
        if (!q) return pageItems.slice(0, 8)
        return all
            .filter(
                item =>
                    item.title.toLowerCase().includes(q) ||
                    item.subtitle.toLowerCase().includes(q) ||
                    item.category.toLowerCase().includes(q),
            )
            .slice(0, 10)
    }, [searchQuery, pageItems, liveRecords])

    const handleSelectSearchItem = (item: SearchResultItem) => {
        setSearchOpen(false)
        setSearchQuery('')
        onNavigate?.(item.targetPage)
    }

    const handleOpenSearch = () => {
        setNotificationsOpen(false)
        setProfileOpen(false)
        setSearchOpen(true)
        void fetchLiveSearchData()
        setTimeout(() => searchInputRef.current?.focus(), 0)
    }

    const handleToggleNotifications = () => {
        const nextOpen = !notificationsOpen
        setSearchOpen(false)
        setProfileOpen(false)
        setNotificationsOpen(nextOpen)
        if (nextOpen && getStoredAccessToken()) {
            void loadNotifications()
        }
    }

    const handleNotificationClick = async (n: BackendNotification) => {
        if (!n.is_read) {
            setNotifications(prev =>
                prev.map(item => (item.id === n.id ? { ...item, is_read: true, status: 'read' } : item)),
            )
            setUnreadCount(prev => Math.max(0, prev - 1))
            if (getStoredAccessToken()) {
                void markNotificationReadApi(n.id).catch(() => {})
            }
        }
        setNotificationsOpen(false)
        if (onNavigate) {
            const typeLow = (n.notification_type || '').toLowerCase()
            if (typeLow.includes('inspection')) {
                onNavigate('Inspections')
            } else if (typeLow.includes('ticket') || typeLow.includes('review')) {
                onNavigate(isFieldSupervisor ? 'My Tasks' : 'Review Queue')
            } else {
                onNavigate(isFieldSupervisor ? 'My Tasks' : 'Review Queue')
            }
        }
    }

    const handleMarkAllRead = async () => {
        setNotifications(prev => prev.map(n => ({ ...n, is_read: true, status: 'read' })))
        setUnreadCount(0)
        if (getStoredAccessToken()) {
            void markAllNotificationsReadApi().catch(() => {})
        }
    }

    const renderCategoryIcon = (cat: SearchResultItem['category']) => {
        switch (cat) {
            case 'Site':
                return <Building2 size={14} className="text-indigo-500 shrink-0" />
            case 'Policy':
                return <BookOpen size={14} className="text-blue-600 shrink-0" />
            case 'Inspection':
                return <ClipboardCheck size={14} className="text-emerald-600 shrink-0" />
            case 'Report':
                return <FileText size={14} className="text-amber-600 shrink-0" />
            default:
                return <Compass size={14} className="text-slate-500 shrink-0" />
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
            </div>

            <div className="flex items-center gap-2 sm:gap-3">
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

                {/* Working Upper Global Search Bar & Command Palette */}
                <div ref={searchBoxRef} className="relative">
                    {!searchOpen ? (
                        <button
                            type="button"
                            onClick={handleOpenSearch}
                            className="hidden items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-500 transition hover:border-emerald-300 hover:bg-slate-50 md:flex"
                            aria-label="Search"
                        >
                            <Search size={16} />
                            <span>Search</span>
                            <span className="ml-3 flex items-center gap-1 rounded border border-slate-200 px-1.5 py-0.5 text-[10px] text-slate-400">
                                <Command size={10} /> K
                            </span>
                        </button>
                    ) : (
                        <div className="flex items-center gap-2 rounded-lg border border-emerald-500 bg-white px-3 py-1.5 shadow-sm ring-2 ring-emerald-500/20 w-64 sm:w-80">
                            <Search size={15} className="shrink-0 text-emerald-600" />
                            <input
                                ref={searchInputRef}
                                type="text"
                                value={searchQuery}
                                onChange={e => setSearchQuery(e.target.value)}
                                onKeyDown={e => {
                                    if (e.key === 'Enter' && searchResults.length > 0) {
                                        e.preventDefault()
                                        handleSelectSearchItem(searchResults[0])
                                    }
                                }}
                                placeholder="Search pages, policies, inspections, sites..."
                                aria-label="Search input"
                                className="w-full bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400"
                            />
                            <button
                                type="button"
                                onClick={() => {
                                    setSearchOpen(false)
                                    setSearchQuery('')
                                }}
                                aria-label="Close search"
                                className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            >
                                <X size={14} />
                            </button>
                        </div>
                    )}

                    {searchOpen && (
                        <div
                            aria-label="Search results"
                            className="absolute right-0 top-full z-50 mt-2 w-80 sm:w-96 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
                        >
                            <div className="border-b border-slate-100 bg-slate-50/70 px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400 flex items-center justify-between">
                                <span>
                                    {searchQuery.trim()
                                        ? `Results (${searchResults.length})`
                                        : 'Quick Navigation & Live Records'}
                                </span>
                                {isLoadingSearch && <span className="text-[10px] text-emerald-600">Syncing...</span>}
                            </div>
                            <div className="max-h-72 overflow-y-auto p-1.5">
                                {searchResults.length === 0 ? (
                                    <p className="px-3 py-5 text-center text-xs text-slate-500">
                                        No matching pages, sites, policies, or inspections found for "{searchQuery}".
                                    </p>
                                ) : (
                                    searchResults.map(item => (
                                        <button
                                            key={item.id}
                                            type="button"
                                            onClick={() => handleSelectSearchItem(item)}
                                            className="flex w-full items-center justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left transition hover:bg-emerald-50"
                                        >
                                            <div className="flex min-w-0 items-center gap-2.5">
                                                {renderCategoryIcon(item.category)}
                                                <div className="min-w-0">
                                                    <p className="truncate text-xs font-semibold text-slate-800">
                                                        {item.title}
                                                    </p>
                                                    <p className="truncate text-[11px] text-slate-500">
                                                        {item.subtitle}
                                                    </p>
                                                </div>
                                            </div>
                                            <span className="shrink-0 rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                                                {item.category}
                                            </span>
                                        </button>
                                    ))
                                )}
                            </div>
                        </div>
                    )}
                </div>

                {/* UI State Mode Switcher (Demonstrate Non-Happy States on Request) */}
                <label className="hidden items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs text-slate-600 md:inline-flex">
                    <span className="font-medium text-slate-500">State:</span>
                    <select
                        aria-label="UI state mode"
                        value={uiStateMode}
                        onChange={e => setUiStateMode(e.target.value as UiStateMode)}
                        className="bg-transparent font-semibold text-slate-800 outline-none"
                    >
                        {(Object.keys(UI_STATE_LABELS) as UiStateMode[]).map(opt => (
                            <option key={opt} value={opt}>
                                {UI_STATE_LABELS[opt]}
                            </option>
                        ))}
                    </select>
                </label>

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
                                {notifications.length > 0 && unreadCount > 0 && (
                                    <button
                                        type="button"
                                        onClick={() => void handleMarkAllRead()}
                                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-emerald-700 hover:text-emerald-800"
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
                                            No notifications yet
                                        </p>
                                        <p className="mt-1 text-[11px] text-slate-500">
                                            Alerts for ticket reviews, inspections, and compliance findings will appear here with title and message.
                                        </p>
                                    </div>
                                ) : (
                                    notifications.map(n => (
                                        <button
                                            key={n.id}
                                            type="button"
                                            onClick={() => void handleNotificationClick(n)}
                                            className={`flex w-full flex-col gap-1 px-4 py-3 text-left transition hover:bg-slate-50 ${
                                                !n.is_read ? 'bg-emerald-50/40' : 'bg-white'
                                            }`}
                                        >
                                            <div className="flex items-start justify-between gap-2">
                                                <p className="text-xs font-semibold text-slate-900">
                                                    {n.title}
                                                </p>
                                                {!n.is_read && (
                                                    <span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
                                                )}
                                            </div>
                                            <p className="text-xs leading-relaxed text-slate-600">
                                                {n.message}
                                            </p>
                                            <div className="mt-0.5 flex items-center justify-between text-[10px] text-slate-400">
                                                <span className="capitalize">
                                                    {(n.notification_type || 'alert').replace(/_/g, ' ')}
                                                </span>
                                                <span>{formatTimeAgo(n.created_at)}</span>
                                            </div>
                                        </button>
                                    ))
                                )}
                            </div>
                        </div>
                    )}
                </div>

                <div className="relative">
                    <button
                        onClick={() => {
                            setSearchOpen(false)
                            setNotificationsOpen(false)
                            setProfileOpen(!profileOpen)
                        }}
                        className="flex items-center gap-2 rounded-xl border border-slate-200/80 bg-white px-2 py-1.5 hover:bg-slate-50"
                        aria-expanded={profileOpen}
                        aria-label="Open account menu"
                    >
                        <div className={`flex h-8 w-8 items-center justify-center rounded-full text-xs font-bold text-white ${isAdmin ? 'bg-indigo-600' : isReviewer ? 'bg-orange-500' : isManager ? 'bg-blue-600' : 'bg-emerald-500'}`}>
                            {getInitials(currentUser.name)}
                        </div>

                        <div className="hidden text-left sm:block">
                            <p className="max-w-32 truncate text-sm font-medium text-slate-700">
                                {currentUser.name}
                            </p>
                            <p className="text-xs capitalize text-slate-400">
                                {isFieldSupervisor ? 'Field Supervisor' : currentUser.role}
                            </p>
                        </div>

                        <ChevronDown size={15} className="hidden text-slate-400 sm:block" />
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
                                    {isFieldSupervisor ? 'Field Supervisor' : currentUser.role}
                                </p>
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
