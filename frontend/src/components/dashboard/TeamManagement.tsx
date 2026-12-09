import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
    UserPlus, Search, Users, UserCheck, UserX, Building2,
    ShieldCheck, Mail, X, CheckCircle2, AlertCircle,
    ArrowRightLeft, Eye, Pencil, RefreshCw,
} from 'lucide-react'
import type { DemoUser } from '../../data/users'
import {
    getAdminCompaniesApi,
    getSitesApi,
    getStoredAccessToken,
    toBackendRole,
    type BackendAdminCompany,
    type CreateAdminUserInput,
    type UpdateAdminUserInput,
} from '../../api/client'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import { formatStandardDateTime } from '../../data/platformSettings'

type NewEmployeeInput = {
    name: string
    email: string
    managerId: string
}

type TeamManagementProps = {
    users: DemoUser[]
    currentUser?: DemoUser
    onAddEmployee: (input: NewEmployeeInput) => DemoUser | null
    onReassignEmployee: (userId: string, managerId: string) => void
    onDeactivateEmployee: (userId: string) => void
    onPreviewUser: (user: DemoUser) => void
    isLiveSynced?: boolean
    onCreateUser?: (input: CreateAdminUserInput) => Promise<DemoUser>
    onUpdateUser?: (userId: string, payload: UpdateAdminUserInput) => Promise<DemoUser | null>
    onRefreshUsers?: () => Promise<void>
}

type RoleFilter = 'all' | 'admin' | 'manager' | 'reviewer' | 'supervisor' | 'employee'
type StatusFilter = 'all' | 'active' | 'inactive'

type EditFormState = {
    userId: string
    serialNo: number | null
    createdAt: string | null
    updatedAt: string | null
    lastLoginAt: string | null
    firstName: string
    lastName: string
    email: string
    password: string
    role: string
    companyId: string
    siteId: string
    siteIds: string[]
    supervision: string
    gender: string
    city: string
    state: string
    country: string
    pincode: string
    isActive: boolean
}

function isMultiSiteRole(role: string): boolean {
    return ['admin', 'reviewer', 'supervisor'].includes((role || '').toLowerCase())
}

function formatFullName(user: DemoUser): string {
    const combined = `${(user.firstName || '').trim()} ${(user.lastName || '').trim()}`.trim()
    return combined || user.name
}

function getSupervisionNameOptions(users: DemoUser[]): string[] {
    const names = new Set<string>()
    for (const u of users) {
        if (['admin', 'manager', 'reviewer', 'supervisor'].includes(u.role) && u.isActive) {
            const label = formatFullName(u)
            if (label) names.add(label)
        }
    }
    return [...names]
}

function formatDateTime(iso?: string | null): string {
    if (!iso) return 'Never'
    return formatStandardDateTime(iso, String(iso))
}

function splitName(fullName: string): { firstName: string; lastName: string } {
    const parts = (fullName || '').trim().split(/\s+/)
    return {
        firstName: parts[0] || '',
        lastName: parts.slice(1).join(' '),
    }
}

export default function TeamManagement({
    users,
    currentUser,
    onAddEmployee,
    onReassignEmployee,
    onDeactivateEmployee,
    onPreviewUser,
    isLiveSynced = Boolean(getStoredAccessToken()),
    onCreateUser,
    onUpdateUser,
    onRefreshUsers,
}: TeamManagementProps) {
    const [search, setSearch] = useState('')
    const [roleFilter, setRoleFilter] = useState<RoleFilter>('all')
    const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
    const [showAddForm, setShowAddForm] = useState(false)

    // Create User Form state (covers users columns, company_id & site_memberships)
    const [firstName, setFirstName] = useState('')
    const [lastName, setLastName] = useState('')
    const [email, setEmail] = useState('')
    const [password, setPassword] = useState('SiteSense@2026')
    const [role, setRole] = useState<'field' | 'manager' | 'reviewer' | 'admin'>('field')
    const [companyId, setCompanyId] = useState('')
    const [siteId, setSiteId] = useState('')
    const [selectedSiteIds, setSelectedSiteIds] = useState<string[]>([])
    const [managerId, setManagerId] = useState('')
    const [customSupervision, setCustomSupervision] = useState('')
    const [gender, setGender] = useState('')
    const [city, setCity] = useState('')
    const [stateName, setStateName] = useState('')
    const [country, setCountry] = useState('')
    const [pincode, setPincode] = useState('')
    const [isActive, setIsActive] = useState(true)

    const [formError, setFormError] = useState('')
    const [actionMessage, setActionMessage] = useState('')
    const [createdAccount, setCreatedAccount] = useState<DemoUser | null>(null)
    const [submitting, setSubmitting] = useState(false)

    const [editing, setEditing] = useState<EditFormState | null>(null)
    const [editError, setEditError] = useState('')
    const [editSaving, setEditSaving] = useState(false)

    const [reassignments, setReassignments] = useState<Record<string, string>>({})
    const [liveSites, setLiveSites] = useState<any[]>([])
    const [liveCompanies, setLiveCompanies] = useState<BackendAdminCompany[]>([])
    const [loadError, setLoadError] = useState<ClassifiedApiError | null>(null)
    const [refreshing, setRefreshing] = useState(false)
    const { mode: uiStateMode, resetMode } = useUiState()

    const fetchSites = () => {
        if (!getStoredAccessToken()) {
            setLoadError(null)
            return
        }
        setLoadError(null)
        getSitesApi()
            .then(res => {
                if (Array.isArray(res)) setLiveSites(res)
            })
            .catch(err => {
                setLoadError(
                    classifyApiError(
                        err,
                        'Team and site directory service is temporarily unavailable.',
                    ),
                )
            })
        getAdminCompaniesApi()
            .then(res => {
                if (Array.isArray(res)) setLiveCompanies(res)
            })
            .catch(() => {
                // Non-admin previews or mocks without /admin/companies stay resilient
            })
    }

    useEffect(() => {
        fetchSites()
        const onAuthSynced = () => fetchSites()
        window.addEventListener('sitesense-auth-synced', onAuthSynced)
        return () => window.removeEventListener('sitesense-auth-synced', onAuthSynced)
    }, [])

    const organizationUsers = useMemo(() => {
        return users.filter(u => !u.email.toLowerCase().endsWith('.demo') && u.name !== 'Alex Morgan')
    }, [users])

    const visibleDirectorySource = useMemo(() => {
        return isLiveSynced
            ? organizationUsers
            : organizationUsers.length > 0
                ? organizationUsers
                : users
    }, [isLiveSynced, organizationUsers, users])

    const managers = useMemo(
        () => visibleDirectorySource.filter(user => user.role === 'manager' && user.isActive),
        [visibleDirectorySource],
    )

    const activeEmployees = visibleDirectorySource.filter(
        user => user.role === 'employee' && user.isActive,
    )
    const activeManagers = visibleDirectorySource.filter(
        user => user.role === 'manager' && user.isActive,
    )
    const activeReviewers = visibleDirectorySource.filter(
        user => (user.role === 'reviewer' || user.role === 'supervisor') && user.isActive,
    )

    const filteredUsers = visibleDirectorySource.filter(user => {
        const term = search.trim().toLowerCase()
        const addrText = [
            user.address?.city,
            user.address?.state,
            user.address?.country,
            user.address?.pincode,
        ]
            .filter(Boolean)
            .join(' ')
            .toLowerCase()

        const matchesSearch =
            !term ||
            user.name.toLowerCase().includes(term) ||
            user.email.toLowerCase().includes(term) ||
            user.employeeId.toLowerCase().includes(term) ||
            user.id.toLowerCase().includes(term) ||
            (user.supervision || '').toLowerCase().includes(term) ||
            (user.companyName || '').toLowerCase().includes(term) ||
            (user.siteNames || []).join(' ').toLowerCase().includes(term) ||
            addrText.includes(term) ||
            (user.serialNo != null && String(user.serialNo).includes(term))

        const matchesRole =
            roleFilter === 'all' ||
            user.role === roleFilter ||
            (roleFilter === 'supervisor' && user.role === 'reviewer') ||
            (roleFilter === 'reviewer' && user.role === 'supervisor')

        const matchesStatus =
            statusFilter === 'all' ||
            (statusFilter === 'active' && user.isActive) ||
            (statusFilter === 'inactive' && !user.isActive)

        return matchesSearch && matchesRole && matchesStatus
    })

    function resolveSiteNameById(id: string): string {
        const found = liveSites.find(s => s.id === id)
        return found ? found.name : `Site (${id.slice(0, 8)})`
    }

    function getAssignedSiteNames(user: DemoUser): string[] {
        if (Array.isArray(user.siteNames) && user.siteNames.length > 0) {
            return user.siteNames
        }
        const ids = Array.isArray(user.siteIds) && user.siteIds.length > 0
            ? user.siteIds
            : user.siteId
                ? [user.siteId]
                : []
        return ids.map(resolveSiteNameById)
    }

    function getCompanyDisplay(user: DemoUser): string {
        if (user.companyName) return user.companyName
        const primaryOrFirstSite = user.siteId || user.siteIds?.[0]
        if (primaryOrFirstSite) {
            const matchedSite = liveSites.find(s => s.id === primaryOrFirstSite)
            if (matchedSite?.companyName) return matchedSite.companyName
        }
        return '—'
    }

    function getSiteName(user: DemoUser): string {
        if (!user.siteId) {
            return isMultiSiteRole(user.role) ? 'Multi-site (NULL)' : 'Unassigned'
        }
        return resolveSiteNameById(user.siteId)
    }

    function getSupervisionDisplay(user: DemoUser): string {
        const raw = (user.supervision || '').trim()
        if (raw) {
            const rawLower = raw.toLowerCase()
            const matched = visibleDirectorySource.find(
                item =>
                    item.id === raw ||
                    item.email.toLowerCase() === rawLower ||
                    formatFullName(item).toLowerCase() === rawLower ||
                    item.name.toLowerCase() === rawLower,
            )
            return matched ? formatFullName(matched) : raw
        }
        if (user.managerId) {
            const mgr = visibleDirectorySource.find(item => item.id === user.managerId)
            return mgr ? formatFullName(mgr) : '—'
        }
        if (user.supervisorId) {
            const sup = visibleDirectorySource.find(item => item.id === user.supervisorId)
            return sup ? formatFullName(sup) : '—'
        }
        return '—'
    }

    async function handleRefresh() {
        setRefreshing(true)
        try {
            fetchSites()
            if (onRefreshUsers) await onRefreshUsers()
        } finally {
            setRefreshing(false)
        }
    }

    async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        setFormError('')
        setActionMessage('')
        setCreatedAccount(null)

        const normalizedEmail = email.trim().toLowerCase()
        const cleanFirst = firstName.trim()
        const cleanLast = lastName.trim()
        const combinedName = `${cleanFirst} ${cleanLast}`.trim()

        if (!cleanFirst || !normalizedEmail) {
            setFormError('First name and email are required.')
            return
        }

        if (visibleDirectorySource.some(user => user.email.toLowerCase() === normalizedEmail)) {
            setFormError('An account with this email already exists.')
            return
        }

        const selectedManager = managers.find(m => m.id === managerId)
        const multiSite = isMultiSiteRole(role)
        const resolvedSiteId = multiSite ? null : (siteId || selectedManager?.siteId || null)
        const resolvedSiteIds = multiSite
            ? selectedSiteIds
            : resolvedSiteId
                ? [resolvedSiteId]
                : []
        const resolvedSupervision =
            customSupervision.trim() ||
            (selectedManager ? formatFullName(selectedManager) : undefined) ||
            (currentUser ? formatFullName(currentUser) : undefined)

        if (onCreateUser) {
            if (!password || password.length < 6) {
                setFormError('Password must be at least 6 characters long.')
                return
            }
            setSubmitting(true)
            try {
                const created = await onCreateUser({
                    first_name: cleanFirst,
                    last_name: cleanLast,
                    name: combinedName,
                    email: normalizedEmail,
                    password,
                    role,
                    company_id: companyId || null,
                    site_id: resolvedSiteId,
                    site_ids: resolvedSiteIds,
                    supervision: resolvedSupervision,
                    gender: gender.trim() || undefined,
                    is_active: isActive,
                    city: city.trim() || undefined,
                    state: stateName.trim() || undefined,
                    country: country.trim() || undefined,
                    pincode: pincode.trim() || undefined,
                })
                setCreatedAccount(created)
                setActionMessage(`Created ${created.name} (${created.email}) in PostgreSQL.`)
                setFirstName('')
                setLastName('')
                setEmail('')
                setPassword('SiteSense@2026')
                setCompanyId('')
                setSiteId('')
                setSelectedSiteIds([])
                setManagerId('')
                setCustomSupervision('')
                setGender('')
                setCity('')
                setStateName('')
                setCountry('')
                setPincode('')
                setIsActive(true)
            } catch (err: any) {
                setFormError(err?.message || 'Unable to create user account in database.')
            } finally {
                setSubmitting(false)
            }
            return
        }

        // Offline/unit-test compatibility fallback
        if (!selectedManager) {
            setFormError('Please select an active manager.')
            return
        }
        const created = onAddEmployee({
            name: combinedName,
            email: normalizedEmail,
            managerId: selectedManager.id,
        })
        if (!created) {
            setFormError('Unable to create the employee account.')
            return
        }
        setCreatedAccount(created)
        setFirstName('')
        setLastName('')
        setEmail('')
        setManagerId('')
    }

    function openEditModal(user: DemoUser) {
        const split = splitName(user.name)
        const resolvedSupervision = getSupervisionDisplay(user)
        const backendRole = toBackendRole(user.role)
        const initialSiteIds =
            Array.isArray(user.siteIds) && user.siteIds.length > 0
                ? user.siteIds
                : user.siteId
                    ? [user.siteId]
                    : []
        setEditError('')
        setEditing({
            userId: user.id,
            serialNo: user.serialNo ?? null,
            createdAt: user.createdAt ?? null,
            updatedAt: user.updatedAt ?? null,
            lastLoginAt: user.lastLoginAt ?? null,
            firstName: user.firstName ?? split.firstName,
            lastName: user.lastName ?? split.lastName,
            email: user.email,
            password: '',
            role: backendRole,
            companyId: user.companyId ?? '',
            siteId: isMultiSiteRole(backendRole) ? '' : (user.siteId ?? ''),
            siteIds: initialSiteIds,
            supervision: resolvedSupervision === '—' ? '' : resolvedSupervision,
            gender: user.gender ?? '',
            city: user.address?.city ?? '',
            state: user.address?.state ?? '',
            country: user.address?.country ?? '',
            pincode: user.address?.pincode ?? '',
            isActive: user.isActive,
        })
    }

    async function handleSaveEdit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        if (!editing || !onUpdateUser) return
        setEditError('')

        if (!editing.firstName.trim() || !editing.email.trim()) {
            setEditError('First name and email cannot be empty.')
            return
        }
        if (editing.password && editing.password.length < 6) {
            setEditError('Replacement password must be at least 6 characters long.')
            return
        }

        const multiSite = isMultiSiteRole(editing.role)
        setEditSaving(true)
        try {
            const payload: UpdateAdminUserInput = {
                first_name: editing.firstName.trim(),
                last_name: editing.lastName.trim(),
                email: editing.email.trim().toLowerCase(),
                role: editing.role,
                company_id: editing.companyId ? editing.companyId : null,
                site_id: multiSite ? null : (editing.siteId ? editing.siteId : null),
                site_ids: multiSite
                    ? editing.siteIds
                    : editing.siteId
                        ? [editing.siteId]
                        : [],
                supervision: editing.supervision.trim() || null,
                gender: editing.gender.trim() || null,
                city: editing.city.trim(),
                state: editing.state.trim(),
                country: editing.country.trim(),
                pincode: editing.pincode.trim(),
                is_active: editing.isActive,
                ...(editing.password.trim() ? { password: editing.password } : {}),
            }
            const updated = await onUpdateUser(editing.userId, payload)
            setEditing(null)
            if (updated) {
                setActionMessage(`Updated ${updated.name} in PostgreSQL.`)
            }
        } catch (err: any) {
            setEditError(err?.message || 'Unable to update user record.')
        } finally {
            setEditSaving(false)
        }
    }

    async function handleQuickToggleActive(user: DemoUser) {
        const nextActive = !user.isActive
        const confirmLabel = nextActive ? 'Reactivate' : 'Deactivate'
        if (!window.confirm(`${confirmLabel} ${user.name}'s account?`)) return

        if (onUpdateUser) {
            setActionMessage('')
            try {
                await onUpdateUser(user.id, { is_active: nextActive })
                setActionMessage(`${user.name} marked ${nextActive ? 'Active' : 'Inactive'}.`)
            } catch (err: any) {
                setFormError(err?.message || `Unable to ${confirmLabel.toLowerCase()} user.`)
            }
            return
        }

        if (!nextActive && user.role === 'employee') {
            onDeactivateEmployee(user.id)
        }
    }

    function handleReassignment(user: DemoUser) {
        const selectedManagerId = reassignments[user.id]
        if (!selectedManagerId || selectedManagerId === user.managerId) return

        onReassignEmployee(user.id, selectedManagerId)
        setReassignments(previous => {
            const next = { ...previous }
            delete next[user.id]
            return next
        })
    }

    const inputClass =
        'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100'

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-7">
                <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                    Team Management
                </h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading organization directory & role assignments...'
                            : uiStateMode === 'empty'
                              ? 'No team accounts registered yet'
                              : uiStateMode === 'no_results'
                                ? 'No accounts match your search or filters'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Directory service unavailable'
                                  : 'Team management permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Clear filters'
                            : uiStateMode === 'service_unavailable'
                              ? 'Retry'
                              : 'Return to live view'
                    }
                    onAction={() => {
                        setSearch('')
                        setRoleFilter('all')
                        setStatusFilter('all')
                        resetMode()
                        if (uiStateMode === 'service_unavailable') fetchSites()
                    }}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6">
            {loadError && (
                <ScreenState
                    kind={loadError.kind}
                    compact
                    title={
                        loadError.kind === 'permission_denied'
                            ? 'Directory permission denied'
                            : 'Site directory service unavailable'
                    }
                    description={loadError.message}
                    actionLabel={loadError.kind === 'service_unavailable' ? 'Retry' : undefined}
                    onAction={loadError.kind === 'service_unavailable' ? fetchSites : undefined}
                />
            )}

            <section className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900">
                    <ShieldCheck size={17} className="shrink-0" />
                    <span>
                        {isLiveSynced
                            ? 'Connected to PostgreSQL — Users, companies, site memberships, supervision & address columns sync live.'
                            : 'Organization directory bound to database schema (offline test mode).'}
                    </span>
                </div>
                <div className="flex items-center gap-2">
                    {onRefreshUsers && (
                        <button
                            type="button"
                            onClick={() => void handleRefresh()}
                            disabled={refreshing}
                            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                        >
                            <RefreshCw size={15} className={refreshing ? 'animate-spin' : ''} />
                            Refresh
                        </button>
                    )}
                    <button
                        type="button"
                        onClick={() => {
                            setShowAddForm(!showAddForm)
                            setCreatedAccount(null)
                            setFormError('')
                        }}
                        className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700"
                    >
                        {showAddForm ? <X size={17} /> : <UserPlus size={17} />}
                        {showAddForm ? 'Close Form' : 'Add User'}
                    </button>
                </div>
            </section>

            {actionMessage && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
                    <CheckCircle2 size={17} />
                    <span>{actionMessage}</span>
                </div>
            )}

            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                {[
                    { label: 'Total Accounts', value: visibleDirectorySource.length, icon: Users, style: 'bg-blue-50 text-blue-600' },
                    { label: 'Active Employees', value: activeEmployees.length, icon: UserCheck, style: 'bg-emerald-50 text-emerald-600' },
                    { label: 'Active Managers', value: activeManagers.length, icon: ShieldCheck, style: 'bg-violet-50 text-violet-600' },
                    { label: 'Active Reviewers', value: activeReviewers.length, icon: Building2, style: 'bg-amber-50 text-amber-600' },
                ].map(metric => {
                    const Icon = metric.icon
                    return (
                        <div key={metric.label} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                            <div className="flex items-center justify-between">
                                <p className="text-sm font-medium text-slate-500">{metric.label}</p>
                                <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${metric.style}`}>
                                    <Icon size={19} />
                                </div>
                            </div>
                            <p className="mt-3 text-2xl font-bold text-slate-900">{metric.value}</p>
                        </div>
                    )
                })}
            </section>

            {showAddForm && (
                <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
                    <h2 className="text-lg font-semibold text-slate-900">Provision User Account</h2>
                    <p className="mt-1 text-sm text-slate-500">
                        Creates a user record directly in the PostgreSQL <code>users</code> table and synchronizes site memberships.
                    </p>

                    {createdAccount && (
                        <div className="mt-5 rounded-lg border border-emerald-200 bg-emerald-50 p-4">
                            <div className="flex items-center gap-2 text-sm font-semibold text-emerald-800">
                                <CheckCircle2 size={18} /> Account saved to PostgreSQL
                            </div>
                            <div className="mt-3 grid gap-2 text-sm text-emerald-900 sm:grid-cols-3">
                                <p><strong>Name:</strong> {createdAccount.name}</p>
                                <p><strong>Serial / Code:</strong> {createdAccount.serialNo != null ? `#${createdAccount.serialNo} · ` : ''}{createdAccount.employeeId}</p>
                                <p><strong>Email:</strong> {createdAccount.email}</p>
                            </div>
                        </div>
                    )}

                    {formError && (
                        <div role="alert" className="mt-4 flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-700">
                            <AlertCircle size={17} /> {formError}
                        </div>
                    )}

                    <form onSubmit={handleCreateSubmit} className="mt-5 space-y-4">
                        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">First Name *</span>
                                <input value={firstName} onChange={e => setFirstName(e.target.value)} className={inputClass} placeholder="e.g. Jordan" required />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Last Name</span>
                                <input value={lastName} onChange={e => setLastName(e.target.value)} className={inputClass} placeholder="e.g. Smith" />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Email *</span>
                                <input type="email" value={email} onChange={e => setEmail(e.target.value)} className={inputClass} placeholder="jordan.smith@company.io" required />
                            </label>

                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Initial Password *</span>
                                <input type="password" value={password} onChange={e => setPassword(e.target.value)} className={inputClass} minLength={6} required />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Role *</span>
                                <select
                                    value={role}
                                    onChange={e => {
                                        const nextRole = e.target.value as any
                                        setRole(nextRole)
                                        if (isMultiSiteRole(nextRole)) {
                                            setSiteId('')
                                        } else {
                                            setSelectedSiteIds([])
                                        }
                                    }}
                                    className={inputClass}
                                >
                                    <option value="field">Field Inspector</option>
                                    <option value="manager">Manager</option>
                                    <option value="reviewer">Reviewer / Supervisor</option>
                                    <option value="admin">Admin</option>
                                </select>
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Company</span>
                                <select value={companyId} onChange={e => setCompanyId(e.target.value)} className={inputClass}>
                                    <option value="">Infer from site / admin company</option>
                                    {liveCompanies.map(comp => (
                                        <option key={comp.id} value={comp.id}>{comp.name} ({comp.code})</option>
                                    ))}
                                </select>
                            </label>

                            {isMultiSiteRole(role) ? (
                                <div className="block md:col-span-3">
                                    <span className="mb-1.5 block text-xs font-semibold text-slate-700">
                                        Assigned Sites via <code>site_memberships</code> (company-linked multi-site access)
                                    </span>
                                    <div className="flex flex-wrap gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                                        {liveSites.map(site => {
                                            const checked = selectedSiteIds.includes(site.id)
                                            return (
                                                <label key={site.id} className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs ${checked ? 'border-blue-500 bg-blue-50 text-blue-800' : 'border-slate-200 bg-white text-slate-700'}`}>
                                                    <input
                                                        type="checkbox"
                                                        checked={checked}
                                                        onChange={e => {
                                                            setSelectedSiteIds(prev =>
                                                                e.target.checked
                                                                    ? [...prev, site.id]
                                                                    : prev.filter(id => id !== site.id),
                                                            )
                                                        }}
                                                        className="h-3.5 w-3.5 accent-blue-600"
                                                    />
                                                    <span>{site.name}</span>
                                                </label>
                                            )
                                        })}
                                        {liveSites.length === 0 && (
                                            <span className="text-xs text-slate-400">No active sites loaded.</span>
                                        )}
                                    </div>
                                </div>
                            ) : (
                                <label className="block">
                                    <span className="mb-1.5 block text-xs font-semibold text-slate-700">Primary Site</span>
                                    <select value={siteId} onChange={e => setSiteId(e.target.value)} className={inputClass}>
                                        <option value="">Select site / From manager</option>
                                        {liveSites.map(site => (
                                            <option key={site.id} value={site.id}>{site.name}</option>
                                        ))}
                                    </select>
                                </label>
                            )}

                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Assign Manager</span>
                                <select value={managerId} onChange={e => setManagerId(e.target.value)} className={inputClass}>
                                    <option value="">Select manager (optional)</option>
                                    {managers.map(manager => (
                                        <option key={manager.id} value={manager.id}>
                                            {formatFullName(manager)} — {getSiteName(manager)}
                                        </option>
                                    ))}
                                </select>
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Supervision (First &amp; Last Name)</span>
                                <input
                                    list="supervision-full-names"
                                    value={customSupervision}
                                    onChange={e => setCustomSupervision(e.target.value)}
                                    className={inputClass}
                                    placeholder={currentUser ? formatFullName(currentUser) : 'First & Last Name'}
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Gender</span>
                                <select value={gender} onChange={e => setGender(e.target.value)} className={inputClass}>
                                    <option value="">Prefer not to specify</option>
                                    <option value="Male">Male</option>
                                    <option value="Female">Female</option>
                                    <option value="Non-binary">Non-binary</option>
                                    <option value="Other">Other</option>
                                </select>
                            </label>

                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Country</span>
                                <input value={country} onChange={e => setCountry(e.target.value)} className={inputClass} placeholder="e.g. United Kingdom" />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">State / Region</span>
                                <input value={stateName} onChange={e => setStateName(e.target.value)} className={inputClass} placeholder="e.g. Greater London" />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">City</span>
                                <input value={city} onChange={e => setCity(e.target.value)} className={inputClass} placeholder="e.g. London" />
                            </label>

                            <label className="block">
                                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Pincode / ZIP</span>
                                <input value={pincode} onChange={e => setPincode(e.target.value)} className={inputClass} placeholder="e.g. EC2A 4NE" />
                            </label>
                            <div className="flex items-center gap-6 pt-5">
                                <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
                                    <input type="checkbox" checked={isActive} onChange={e => setIsActive(e.target.checked)} className="h-4 w-4 accent-blue-600" />
                                    Active (`is_active`)
                                </label>
                            </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-3 border-t border-slate-100 pt-4">
                            <button type="submit" disabled={submitting} className="rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                                {submitting ? 'Saving...' : 'Create Account'}
                            </button>
                        </div>
                    </form>
                </section>
            )}

            <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                <div className="border-b border-slate-100 p-5">
                    <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
                        <div>
                            <h2 className="font-semibold text-slate-900">Organization Users Directory</h2>
                            <p className="mt-1 text-xs text-slate-400">
                                {filteredUsers.length} accounts displayed from PostgreSQL <code>users</code>
                            </p>
                        </div>
                        <div className="flex flex-wrap gap-2.5">
                            <div className="relative">
                                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                                <input
                                    value={search}
                                    onChange={event => setSearch(event.target.value)}
                                    placeholder="Search name, email, company, site, city..."
                                    className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-blue-500 sm:w-64"
                                />
                            </div>
                            <select value={roleFilter} onChange={event => setRoleFilter(event.target.value as RoleFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700">
                                <option value="all">All roles</option>
                                <option value="admin">Admins</option>
                                <option value="manager">Managers</option>
                                <option value="reviewer">Reviewers</option>
                                <option value="employee">Field Inspectors</option>
                            </select>
                            <select value={statusFilter} onChange={event => setStatusFilter(event.target.value as StatusFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700">
                                <option value="all">All active states</option>
                                <option value="active">Active</option>
                                <option value="inactive">Inactive</option>
                            </select>
                        </div>
                    </div>
                </div>

                <div className="overflow-x-auto">
                    <table className="w-full min-w-[1580px] text-left text-sm">
                        <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-400">
                            <tr>
                                <th className="px-4 py-3 font-semibold">Serial / ID</th>
                                <th className="px-4 py-3 font-semibold">User &amp; Email</th>
                                <th className="px-4 py-3 font-semibold">Role</th>
                                <th className="px-4 py-3 font-semibold">Supervision</th>
                                <th className="px-4 py-3 font-semibold">Company Name</th>
                                <th className="px-4 py-3 font-semibold">Assigned Sites</th>
                                <th className="px-4 py-3 font-semibold">Country</th>
                                <th className="px-4 py-3 font-semibold">State</th>
                                <th className="px-4 py-3 font-semibold">City</th>
                                <th className="px-4 py-3 font-semibold">Pincode</th>
                                <th className="px-4 py-3 font-semibold">Status &amp; Activity</th>
                                <th className="px-4 py-3 font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {filteredUsers.map(user => {
                                const isSelf = currentUser?.id === user.id
                                const assignedSiteNames = getAssignedSiteNames(user)
                                return (
                                    <tr key={user.id} className="hover:bg-slate-50 align-top">
                                        <td className="px-4 py-3.5 text-xs">
                                            <p className="font-bold text-slate-800">
                                                {user.serialNo != null ? `#${String(user.serialNo).padStart(3, '0')}` : '—'}
                                            </p>
                                            <p className="mt-0.5 font-mono text-[11px] text-slate-500">{user.employeeId}</p>
                                            <p className="mt-0.5 font-mono text-[10px] text-slate-400" title={user.id}>
                                                {user.id.slice(0, 8)}…
                                            </p>
                                        </td>
                                        <td className="px-4 py-3.5">
                                            <p className="font-semibold text-slate-900">
                                                {user.name}
                                                {user.firstName || user.lastName ? (
                                                    <span className="ml-1.5 text-[11px] font-normal text-slate-400">
                                                        ({[user.firstName, user.lastName].filter(Boolean).join(' / ')})
                                                    </span>
                                                ) : null}
                                            </p>
                                            <p className="mt-0.5 flex items-center gap-1 text-xs text-slate-500">
                                                <Mail size={11} />
                                                {user.email}
                                            </p>
                                            <p className="mt-1 text-[11px] text-slate-500">
                                                {user.gender || 'Gender unset'}
                                            </p>
                                        </td>
                                        <td className="px-4 py-3.5">
                                            <span className="inline-flex rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold capitalize text-indigo-700">
                                                {user.role}
                                            </span>
                                        </td>
                                        <td className="px-4 py-3.5 text-xs">
                                            <p className="font-medium text-slate-700">{getSupervisionDisplay(user)}</p>
                                            {user.role === 'employee' && user.isActive && managers.length > 0 && (
                                                <div className="mt-1.5 flex items-center gap-1.5">
                                                    <select
                                                        aria-label={`Reassign ${user.name}`}
                                                        value={reassignments[user.id] ?? user.managerId ?? ''}
                                                        onChange={event => setReassignments(previous => ({ ...previous, [user.id]: event.target.value }))}
                                                        className="max-w-36 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs"
                                                    >
                                                        <option value="">Assign manager…</option>
                                                        {managers.map(manager => (
                                                            <option key={manager.id} value={manager.id}>{manager.name}</option>
                                                        ))}
                                                    </select>
                                                    {reassignments[user.id] && reassignments[user.id] !== user.managerId && (
                                                        <button type="button" onClick={() => handleReassignment(user)} title="Save reassignment" className="rounded-md bg-blue-50 p-1.5 text-blue-700 hover:bg-blue-100">
                                                            <ArrowRightLeft size={13} />
                                                        </button>
                                                    )}
                                                </div>
                                            )}
                                        </td>
                                        <td className="px-4 py-3.5 text-xs font-medium text-slate-700">
                                            {getCompanyDisplay(user)}
                                        </td>
                                        <td className="px-4 py-3.5 text-xs text-slate-700">
                                            <div className="flex flex-wrap gap-1">
                                                {assignedSiteNames.length > 0 ? (
                                                    assignedSiteNames.map(sName => (
                                                        <span key={sName} className="inline-flex rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                                                            {sName}
                                                        </span>
                                                    ))
                                                ) : (
                                                    <span className="text-slate-400">{getSiteName(user)}</span>
                                                )}
                                            </div>
                                            {isMultiSiteRole(user.role) && (
                                                <p className="mt-1 font-mono text-[10px] text-slate-400">site_memberships ({(user.siteIds ?? []).length})</p>
                                            )}
                                        </td>
                                        <td className="px-4 py-3.5 text-xs text-slate-600">{user.address?.country || '—'}</td>
                                        <td className="px-4 py-3.5 text-xs text-slate-600">{user.address?.state || '—'}</td>
                                        <td className="px-4 py-3.5 text-xs text-slate-600">{user.address?.city || '—'}</td>
                                        <td className="px-4 py-3.5 font-mono text-xs text-slate-600">{user.address?.pincode || '—'}</td>
                                        <td className="px-4 py-3.5 text-xs">
                                            <div className="flex flex-wrap gap-1.5">
                                                <span className={`inline-flex rounded-full px-2 py-0.5 font-semibold ${user.isActive ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                                                    {user.isActive ? 'Active' : 'Inactive'}
                                                </span>
                                            </div>
                                            <p className="mt-1 text-[11px] text-slate-400">
                                                Last login: {formatDateTime(user.lastLoginAt)}
                                            </p>
                                        </td>
                                        <td className="px-4 py-3.5">
                                            <div className="flex flex-wrap items-center gap-1">
                                                {onUpdateUser && (
                                                    <button
                                                        type="button"
                                                        onClick={() => openEditModal(user)}
                                                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                                                    >
                                                        <Pencil size={13} /> Edit
                                                    </button>
                                                )}
                                                {user.isActive && user.role !== 'admin' && (
                                                    <button
                                                        type="button"
                                                        onClick={() => onPreviewUser(user)}
                                                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-50"
                                                    >
                                                        <Eye size={13} /> Preview
                                                    </button>
                                                )}
                                                {!isSelf && (onUpdateUser || (user.role === 'employee' && user.isActive)) && (
                                                    <button
                                                        type="button"
                                                        onClick={() => void handleQuickToggleActive(user)}
                                                        className={`inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium ${user.isActive ? 'text-red-600 hover:bg-red-50' : 'text-emerald-700 hover:bg-emerald-50'}`}
                                                    >
                                                        <UserX size={13} />
                                                        {user.isActive ? 'Deactivate' : 'Activate'}
                                                    </button>
                                                )}
                                            </div>
                                        </td>
                                    </tr>
                                )
                            })}
                            {filteredUsers.length === 0 && (
                                <tr>
                                    <td colSpan={12} className="p-4">
                                        <ScreenState
                                            kind={visibleDirectorySource.length === 0 ? 'empty' : 'no_results'}
                                            compact
                                            title={
                                                visibleDirectorySource.length === 0
                                                    ? 'No team accounts registered yet'
                                                    : 'No accounts match your search or filters'
                                            }
                                            actionLabel={
                                                search || roleFilter !== 'all' || statusFilter !== 'all'
                                                    ? 'Clear filters'
                                                    : undefined
                                            }
                                            onAction={() => {
                                                setSearch('')
                                                setRoleFilter('all')
                                                setStatusFilter('all')
                                            }}
                                        />
                                    </td>
                                </tr>
                            )}
                        </tbody>
                    </table>
                </div>
            </section>

            {editing && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" role="dialog" aria-modal="true" aria-labelledby="edit-user-heading">
                    <form onSubmit={handleSaveEdit} className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
                        <div className="flex items-start justify-between gap-4 border-b border-slate-100 pb-4">
                            <div>
                                <h3 id="edit-user-heading" className="text-lg font-bold text-slate-900">
                                    Edit User Record (PostgreSQL)
                                </h3>
                                <p className="mt-1 font-mono text-xs text-slate-500">
                                    serial_no: {editing.serialNo ?? '—'} · user_id: {editing.userId}
                                </p>
                                <p className="mt-0.5 text-[11px] text-slate-400">
                                    Created: {formatDateTime(editing.createdAt)} · Updated: {formatDateTime(editing.updatedAt)} · Last Login: {formatDateTime(editing.lastLoginAt)}
                                </p>
                            </div>
                            <button type="button" onClick={() => setEditing(null)} className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Close edit dialog">
                                <X size={18} />
                            </button>
                        </div>

                        {editError && (
                            <div role="alert" className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
                                {editError}
                            </div>
                        )}

                        <div className="mt-4 grid grid-cols-1 gap-3.5 sm:grid-cols-2">
                            <label className="block text-xs font-semibold text-slate-700">
                                First Name
                                <input value={editing.firstName} onChange={e => setEditing({ ...editing, firstName: e.target.value })} className={`mt-1 ${inputClass}`} required />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Last Name
                                <input value={editing.lastName} onChange={e => setEditing({ ...editing, lastName: e.target.value })} className={`mt-1 ${inputClass}`} />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Email
                                <input type="email" value={editing.email} onChange={e => setEditing({ ...editing, email: e.target.value })} className={`mt-1 ${inputClass}`} required />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Reset Password (optional)
                                <input type="password" value={editing.password} onChange={e => setEditing({ ...editing, password: e.target.value })} className={`mt-1 ${inputClass}`} placeholder="Leave blank to keep unchanged" />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Role
                                <select
                                    value={editing.role}
                                    onChange={e => {
                                        const nextRole = e.target.value
                                        setEditing({
                                            ...editing,
                                            role: nextRole,
                                            siteId: isMultiSiteRole(nextRole) ? '' : editing.siteId,
                                        })
                                    }}
                                    className={`mt-1 ${inputClass}`}
                                >
                                    <option value="field">Field Inspector</option>
                                    <option value="manager">Manager</option>
                                    <option value="reviewer">Reviewer / Supervisor</option>
                                    <option value="admin">Admin</option>
                                </select>
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Company
                                <select value={editing.companyId} onChange={e => setEditing({ ...editing, companyId: e.target.value })} className={`mt-1 ${inputClass}`}>
                                    <option value="">Unassigned / Derived from site</option>
                                    {liveCompanies.map(comp => (
                                        <option key={comp.id} value={comp.id}>{comp.name} ({comp.code})</option>
                                    ))}
                                </select>
                            </label>
                            {isMultiSiteRole(editing.role) ? (
                                <div className="block text-xs font-semibold text-slate-700 sm:col-span-2">
                                    Assigned Sites via <code>site_memberships</code> (company-linked multi-site access)
                                    <div className="mt-1.5 flex flex-wrap gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 font-normal">
                                        {liveSites.map(site => {
                                            const checked = editing.siteIds.includes(site.id)
                                            return (
                                                <label key={site.id} className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs ${checked ? 'border-blue-500 bg-blue-50 text-blue-800' : 'border-slate-200 bg-white text-slate-700'}`}>
                                                    <input
                                                        type="checkbox"
                                                        checked={checked}
                                                        onChange={e => {
                                                            const next = e.target.checked
                                                                ? [...editing.siteIds, site.id]
                                                                : editing.siteIds.filter(id => id !== site.id)
                                                            setEditing({ ...editing, siteIds: next })
                                                        }}
                                                        className="h-3.5 w-3.5 accent-blue-600"
                                                    />
                                                    <span>{site.name}</span>
                                                </label>
                                            )
                                        })}
                                    </div>
                                </div>
                            ) : (
                                <label className="block text-xs font-semibold text-slate-700">
                                    Primary Site
                                    <select value={editing.siteId} onChange={e => setEditing({ ...editing, siteId: e.target.value })} className={`mt-1 ${inputClass}`}>
                                        <option value="">Unassigned</option>
                                        {liveSites.map(site => (
                                            <option key={site.id} value={site.id}>{site.name}</option>
                                        ))}
                                    </select>
                                </label>
                            )}
                            <label className="block text-xs font-semibold text-slate-700">
                                Supervision (First &amp; Last Name)
                                <input
                                    list="supervision-full-names"
                                    value={editing.supervision}
                                    onChange={e => setEditing({ ...editing, supervision: e.target.value })}
                                    className={`mt-1 ${inputClass}`}
                                    placeholder="e.g. Admin User"
                                />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Gender
                                <select value={editing.gender} onChange={e => setEditing({ ...editing, gender: e.target.value })} className={`mt-1 ${inputClass}`}>
                                    <option value="">Not specified</option>
                                    <option value="Male">Male</option>
                                    <option value="Female">Female</option>
                                    <option value="Non-binary">Non-binary</option>
                                    <option value="Other">Other</option>
                                </select>
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Country
                                <input value={editing.country} onChange={e => setEditing({ ...editing, country: e.target.value })} className={`mt-1 ${inputClass}`} />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                State / Region
                                <input value={editing.state} onChange={e => setEditing({ ...editing, state: e.target.value })} className={`mt-1 ${inputClass}`} />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                City
                                <input value={editing.city} onChange={e => setEditing({ ...editing, city: e.target.value })} className={`mt-1 ${inputClass}`} />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Pincode / ZIP
                                <input value={editing.pincode} onChange={e => setEditing({ ...editing, pincode: e.target.value })} className={`mt-1 ${inputClass}`} />
                            </label>
                            <div className="flex items-center gap-6 pt-4">
                                <label className="flex items-center gap-2 text-sm font-medium text-slate-700">
                                    <input type="checkbox" checked={editing.isActive} onChange={e => setEditing({ ...editing, isActive: e.target.checked })} className="h-4 w-4 accent-blue-600" />
                                    Active (`is_active`)
                                </label>
                            </div>
                        </div>

                        <div className="mt-6 flex justify-end gap-3 border-t border-slate-100 pt-4">
                            <button type="button" onClick={() => setEditing(null)} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                                Cancel
                            </button>
                            <button type="submit" disabled={editSaving} className="rounded-lg bg-blue-600 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
                                {editSaving ? 'Saving...' : 'Save Changes'}
                            </button>
                        </div>
                    </form>
                </div>
            )}
            <datalist id="supervision-full-names">
                {getSupervisionNameOptions(visibleDirectorySource).map(fullName => (
                    <option key={fullName} value={fullName} />
                ))}
            </datalist>
        </div>
    )
}
