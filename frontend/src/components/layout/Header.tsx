import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
    Bell,
    Bot,
    Building2,
    ClipboardList,
    Crown,
    FileText,
    MapPin,
    Menu,
    Search,
    LogOut,
    Eye,
    HardHat,
    CheckCheck,
    Users,
    ChevronRight,
} from 'lucide-react'
import SearchBar from '../common/SearchBar'
import OriginPopover from '../common/OriginPopover'
import type { DemoUser } from '../../data/users'
import {
    getInspectionsApi,
    getNotificationsApi,
    getPoliciesApi,
    getSitesApi,
    getStoredAccessToken,
    getUsersDirectoryApi,
    markAllNotificationsReadApi,
    markNotificationReadApi,
    type BackendInspectionItem,
    type BackendNotification,
    type BackendUserRecord,
} from '../../api/client'

type HeaderSearchResult = {
    kind: 'People' | 'Sites' | 'Inspections' | 'Policies'
    id: string
    title: string
    subtitle: string
    page: string
}
import { formatStandardDateTime } from '../../data/platformSettings'

type HeaderProps = {
    onMenuClick: () => void
    activePage: string
    currentUser: DemoUser
    onLogout: () => void
    onNavigate?: (page: string) => void
    /**
     * True while an admin previews another role. Preview keeps the admin's
     * JWT, so notification data fetched with it belongs to the admin — never
     * show it under the previewed identity, and never mutate it (mark read).
     */
    isPreview?: boolean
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
    isPreview = false,
}: HeaderProps) {
    const [profileOpen, setProfileOpen] = useState(false)
    const [searchQuery, setSearchQuery] = useState('')
    const [searchResults, setSearchResults] = useState<HeaderSearchResult[]>([])
    const [searchOpen, setSearchOpen] = useState(false)
    const [searchLoading, setSearchLoading] = useState(false)
    const [activeResultIndex, setActiveResultIndex] = useState(0)
    const searchBoxRef = useRef<HTMLFormElement | null>(null)
    const searchCacheRef = useRef<{
        users?: BackendUserRecord[]
        sites?: Awaited<ReturnType<typeof getSitesApi>>
        inspections?: BackendInspectionItem[]
    }>({})

    const chooseSearchResult = (result: HeaderSearchResult) => {
        setSearchOpen(false)
        setSearchQuery('')
        onNavigate?.(result.page)
    }

    const submitSearch = (event: FormEvent) => {
        event.preventDefault()
        // Enter only opens the highlighted result. It never transfers to
        // Intelligence Chat: with no match selected, stay put and let the
        // dropdown show its loading/no-matches state.
        const selected = searchResults[activeResultIndex]
        if (selected && searchOpen) {
            chooseSearchResult(selected)
        }
    }

    // Live global search: organization people (user directory), sites,
    // inspections, and policies (server-side query). Lists are fetched once
    // and cached; per-source failures degrade to no results for that group.
    useEffect(() => {
        const query = searchQuery.trim().toLowerCase()
        if (query.length < 2) {
            setSearchResults([])
            setSearchOpen(false)
            setSearchLoading(false)
            return
        }
        let cancelled = false
        setSearchLoading(true)
        setSearchOpen(true)
        const timer = window.setTimeout(async () => {
            const loadUsers = async () => {
                if (!searchCacheRef.current.users) {
                    searchCacheRef.current.users = await getUsersDirectoryApi()
                }
                return searchCacheRef.current.users
            }
            const loadSites = async () => {
                if (!searchCacheRef.current.sites) {
                    searchCacheRef.current.sites = await getSitesApi()
                }
                return searchCacheRef.current.sites
            }
            const loadInspections = async () => {
                if (!searchCacheRef.current.inspections) {
                    searchCacheRef.current.inspections = await getInspectionsApi()
                }
                return searchCacheRef.current.inspections
            }
            const [usersRes, sitesRes, inspectionsRes, policiesRes] = await Promise.allSettled([
                loadUsers(),
                loadSites(),
                loadInspections(),
                getPoliciesApi(searchQuery.trim()),
            ])
            if (cancelled) return

            const matches = (value: unknown) => String(value ?? '').toLowerCase().includes(query)
            const results: HeaderSearchResult[] = []

            if (usersRes.status === 'fulfilled') {
                for (const user of usersRes.value) {
                    const haystack = [
                        user.name,
                        user.email,
                        user.role,
                        user.company_name,
                        user.supervision,
                        user.city,
                        user.state,
                        user.country,
                        ...(user.site_names ?? []),
                        ...(user.sites ?? []).map(s => s.name),
                    ]
                    if (haystack.some(matches)) {
                        results.push({
                            kind: 'People',
                            id: user.id,
                            title: user.name,
                            subtitle: [user.role, user.email, (user.site_names ?? []).join(', ') || user.company_name]
                                .filter(Boolean)
                                .join(' · '),
                            page: 'Team',
                        })
                    }
                    if (results.filter(r => r.kind === 'People').length >= 5) break
                }
            }

            if (sitesRes.status === 'fulfilled') {
                let count = 0
                for (const site of sitesRes.value) {
                    if (matches(site.name) || matches(site.type) || matches(site.region) || matches(site.companyName)) {
                        results.push({
                            kind: 'Sites',
                            id: site.id,
                            title: site.name,
                            subtitle: [site.type, site.region].filter(Boolean).join(' · '),
                            page: 'Sites & Zones',
                        })
                        count += 1
                        if (count >= 5) break
                    }
                }
            }

            if (inspectionsRes.status === 'fulfilled') {
                let count = 0
                for (const inspection of inspectionsRes.value) {
                    const title = inspection.site_name
                        ? `Inspection at ${inspection.site_name}`
                        : `Inspection ${inspection.id.slice(0, 8)}`
                    if (matches(title) || matches(inspection.id) || matches(inspection.status)) {
                        results.push({
                            kind: 'Inspections',
                            id: inspection.id,
                            title,
                            subtitle: [inspection.status, inspection.created_at?.slice(0, 10)]
                                .filter(Boolean)
                                .join(' · '),
                            page: 'Inspections',
                        })
                        count += 1
                        if (count >= 5) break
                    }
                }
            }

            if (policiesRes.status === 'fulfilled') {
                for (const policy of policiesRes.value.slice(0, 5)) {
                    const title = policy.title || policy.name || policy.source_file || 'Policy document'
                    results.push({
                        kind: 'Policies',
                        id: String(policy.id ?? title),
                        title: String(title),
                        subtitle: [policy.source_file, policy.status, policy.version]
                            .filter(Boolean)
                            .join(' · '),
                        page: 'Policies & Knowledge',
                    })
                }
            }

            if (!cancelled) {
                setSearchResults(results)
                setActiveResultIndex(0)
                setSearchLoading(false)
            }
        }, 250)
        return () => {
            cancelled = true
            window.clearTimeout(timer)
        }
    }, [searchQuery])

    useEffect(() => {
        const onPointerDown = (event: MouseEvent) => {
            if (searchBoxRef.current && !searchBoxRef.current.contains(event.target as Node)) {
                setSearchOpen(false)
            }
        }
        document.addEventListener('mousedown', onPointerDown)
        return () => document.removeEventListener('mousedown', onPointerDown)
    }, [])

    // Notifications state
    const [notificationsOpen, setNotificationsOpen] = useState(false)
    const [notifications, setNotifications] = useState<BackendNotification[]>([])
    const [unreadCount, setUnreadCount] = useState(0)
    const [loadingNotifications, setLoadingNotifications] = useState(false)
    const notifBoxRef = useRef<HTMLDivElement | null>(null)
    const profileBoxRef = useRef<HTMLDivElement | null>(null)
    // Identity the currently displayed notifications were fetched for. Guards
    // against a slow response landing after an identity/preview switch.
    const notificationsIdentityRef = useRef<{ userId: string; isPreview: boolean }>({
        userId: currentUser.id,
        isPreview,
    })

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
                : isAdmin && activePage === 'Sites & Zones'
                    ? 'Sites'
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
        // Preview runs on the admin's JWT: fetching here would return the
        // admin's notifications. Show nothing instead.
        if (isPreview) {
            setNotifications([])
            setUnreadCount(0)
            setLoadingNotifications(false)
            return
        }
        const token = getStoredAccessToken()
        if (!token) {
            setNotifications([])
            setUnreadCount(0)
            return
        }
        const requestedUserId = currentUser.id
        setLoadingNotifications(true)
        try {
            const data = await getNotificationsApi(20, true)
            // Identity changed (or preview started) while in flight: drop the
            // stale response rather than showing it under the new identity.
            if (
                notificationsIdentityRef.current.userId !== requestedUserId ||
                notificationsIdentityRef.current.isPreview
            ) {
                return
            }
            const unreadItems = data.items.filter(item => !item.is_read && item.status !== 'read')
            setNotifications(unreadItems)
            setUnreadCount(data.unread_count)
        } catch {
            // Leave current notifications empty if offline. If the identity
            // changed mid-flight the reset effect already cleared state, so
            // there is nothing stale to remove here.
        } finally {
            if (
                notificationsIdentityRef.current.userId === requestedUserId &&
                !notificationsIdentityRef.current.isPreview
            ) {
                setLoadingNotifications(false)
            }
        }
    }

    // Identity hygiene: whenever the displayed user changes, preview starts,
    // or there is no token, drop any notifications fetched under the previous
    // identity before anything re-renders with them.
    useEffect(() => {
        notificationsIdentityRef.current = { userId: currentUser.id, isPreview }
        setNotifications([])
        setUnreadCount(0)
        setLoadingNotifications(false)
    }, [currentUser.id, isPreview])

    // Load notifications on login (skipped in preview) and refresh on app events or 30s intervals.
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
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [currentUser.id, isPreview])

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
        if (nextOpen && !isPreview && getStoredAccessToken()) {
            void loadNotifications()
        }
    }

    const getNotificationDestination = (n: BackendNotification): { page: string; openTicketApprovals?: boolean } => {
        const typeLow = (n.notification_type || '').toLowerCase()
        const textLow = `${n.title || ''} ${n.message || ''}`.toLowerCase()

        if (typeLow === 'password_reset_request') {
            return { page: 'Password Resets' }
        }
        if (typeLow === 'password_reset_approved') {
            return { page: isFieldSupervisor ? 'My Dashboard' : 'Overview' }
        }
        if (typeLow === 'task_assigned') {
            return { page: isFieldSupervisor ? 'My Tasks' : 'Inspections' }
        }
        if (typeLow === 'task_submitted_review') {
            return { page: isFieldSupervisor ? 'My Tasks' : isManager || isAdmin ? 'Inspections' : 'Review Queue' }
        }
        if (typeLow.includes('ticket') || textLow.includes('tck-') || textLow.includes('approval required')) {
            if (isManager) {
                return { page: 'Overview', openTicketApprovals: true }
            }
            if (isAdmin) {
                return { page: 'Inspections' }
            }
            if (isFieldSupervisor) {
                return { page: 'My Tasks' }
            }
            return { page: 'Review Queue' }
        }
        if (typeLow.includes('review') || textLow.includes('review queue') || textLow.includes('human review')) {
            return { page: isFieldSupervisor ? 'My Tasks' : isManager || isAdmin ? 'Inspections' : 'Review Queue' }
        }
        if (typeLow.includes('inspection') || textLow.includes('inspection')) {
            return { page: 'Inspections' }
        }
        return { page: isFieldSupervisor ? 'My Tasks' : isManager || isAdmin ? 'Overview' : 'Review Queue' }
    }

    const handleNotificationClick = async (n: BackendNotification) => {
        setNotifications(prev => prev.filter(item => item.id !== n.id))
        if (!n.is_read) {
            setUnreadCount(prev => Math.max(0, prev - 1))
            // In preview the token is the admin's: never mutate their notifications.
            if (!isPreview && getStoredAccessToken()) {
                void markNotificationReadApi(n.id).catch(() => {})
            }
        }
        setNotificationsOpen(false)
        const typeLow = (n.notification_type || '').toLowerCase()
        const inspMatch = (n.message || '').match(/Inspection\s+([0-9a-f]{6,36})/i)
        const inspPrefix = inspMatch ? inspMatch[1].toLowerCase() : null
        const ticketMatch = `${n.title || ''} ${n.message || ''}`.match(/\b(TCK-[A-Z0-9]+)\b/i)
        const ticketCode = ticketMatch ? ticketMatch[1].toUpperCase() : null
        if (typeLow === 'review_needed' || typeLow === 'task_submitted_review' || typeLow.includes('review')) {
            try {
                if (inspPrefix) {
                    sessionStorage.setItem('sitesense_review_focus_insp', inspPrefix)
                }
                if (ticketCode) {
                    sessionStorage.setItem('sitesense_review_focus_ticket', ticketCode)
                } else {
                    sessionStorage.removeItem('sitesense_review_focus_ticket')
                }
                sessionStorage.setItem(
                    'sitesense_review_focus_tab',
                    typeLow === 'task_submitted_review' ? 'inspections' : 'ai_queue',
                )
            } catch {}
            window.dispatchEvent(
                new CustomEvent('sitesense-open-review-item', {
                    detail: {
                        inspectionPrefix: inspPrefix,
                        ticketCode,
                        tab: typeLow === 'task_submitted_review' ? 'inspections' : 'ai_queue',
                    },
                }),
            )
        }
        window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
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
        if (isPreview) return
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
                <form
                    ref={searchBoxRef}
                    onSubmit={submitSearch}
                    role="search"
                    className="relative"
                >
                    <SearchBar
                        size="sm"
                        value={searchQuery}
                        onChange={setSearchQuery}
                        onFocus={() => {
                            if (searchQuery.trim().length >= 2) setSearchOpen(true)
                        }}
                        onKeyDown={e => {
                            if (e.key === 'ArrowDown' && searchResults.length > 0) {
                                e.preventDefault()
                                setSearchOpen(true)
                                setActiveResultIndex(i => (i + 1) % searchResults.length)
                            } else if (e.key === 'ArrowUp' && searchResults.length > 0) {
                                e.preventDefault()
                                setActiveResultIndex(
                                    i => (i - 1 + searchResults.length) % searchResults.length,
                                )
                            } else if (e.key === 'Escape') {
                                setSearchOpen(false)
                            }
                        }}
                        placeholder="Search people, sites…"
                        ariaLabel="Search"
                        title="Search people, sites, inspections and policies"
                        collapsedClassName="w-28 min-[480px]:w-44 lg:w-56"
                        expandedClassName="w-44 min-[480px]:w-64 lg:w-80"
                    />
                    {searchOpen && searchQuery.trim().length >= 2 && (
                        <div
                            role="listbox"
                            aria-label="Search results"
                            className="absolute right-0 top-full z-50 mt-2 max-h-96 w-80 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-xl"
                        >
                            {searchLoading ? (
                                <p className="px-3 py-3 text-xs text-slate-500">Searching…</p>
                            ) : searchResults.length === 0 ? (
                                <p className="px-3 py-3 text-xs text-slate-500">
                                    No matches for “{searchQuery.trim()}”.
                                </p>
                            ) : (
                                (['People', 'Sites', 'Inspections', 'Policies'] as const).map(kind => {
                                    const group = searchResults.filter(r => r.kind === kind)
                                    if (group.length === 0) return null
                                    const Icon =
                                        kind === 'People'
                                            ? Users
                                            : kind === 'Sites'
                                              ? MapPin
                                              : kind === 'Inspections'
                                                ? ClipboardList
                                                : FileText
                                    return (
                                        <div key={kind} className="py-1.5">
                                            <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                                {kind}
                                            </p>
                                            {group.map(result => {
                                                const globalIndex = searchResults.indexOf(result)
                                                return (
                                                    <button
                                                        key={`${kind}-${result.id}`}
                                                        type="button"
                                                        role="option"
                                                        aria-selected={globalIndex === activeResultIndex}
                                                        onMouseEnter={() => setActiveResultIndex(globalIndex)}
                                                        onClick={() => chooseSearchResult(result)}
                                                        className={`flex w-full items-center gap-2.5 px-3 py-2 text-left transition ${
                                                            globalIndex === activeResultIndex
                                                                ? 'bg-indigo-50'
                                                                : 'hover:bg-slate-50'
                                                        }`}
                                                    >
                                                        <Icon size={15} className="shrink-0 text-indigo-600" />
                                                        <span className="min-w-0">
                                                            <span className="block truncate text-xs font-semibold text-slate-800">
                                                                {result.title}
                                                            </span>
                                                            {result.subtitle && (
                                                                <span className="block truncate text-[11px] text-slate-500">
                                                                    {result.subtitle}
                                                                </span>
                                                            )}
                                                        </span>
                                                    </button>
                                                )
                                            })}
                                        </div>
                                    )
                                })
                            )}
                        </div>
                    )}
                </form>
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
                        className="group relative rounded-lg p-2 text-slate-500 hover:bg-slate-100"
                        aria-label="Notifications"
                        aria-expanded={notificationsOpen}
                    >
                        <span
                            key={`bell-${unreadCount}`}
                            className={`inline-flex origin-top group-hover:[animation:bell-ring_0.6s_ease-in-out] group-active:[animation:bell-ring_0.6s_ease-in-out] ${unreadCount > 0 ? 'bell-ring' : ''}`}
                        >
                            <Bell size={19} />
                        </span>
                        {unreadCount > 0 && (
                            <span
                                key={`badge-${unreadCount}`}
                                className="bell-badge-pop absolute right-1 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white"
                            >
                                {unreadCount > 9 ? '9+' : unreadCount}
                            </span>
                        )}
                    </button>

                    <OriginPopover
                        open={notificationsOpen}
                        anchorRef={notifBoxRef}
                        ariaLabel="Notifications panel"
                        className="w-80 max-w-[calc(100vw-2rem)] sm:w-96 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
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
                    </OriginPopover>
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

                    <OriginPopover
                        open={profileOpen}
                        anchorRef={profileBoxRef}
                        className="w-64 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl"
                    >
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
                    </OriginPopover>
                </div>
            </div>
        </header>
    )
}
