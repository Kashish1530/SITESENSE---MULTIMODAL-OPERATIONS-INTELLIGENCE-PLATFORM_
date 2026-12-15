import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
    UserPlus, Search, Users, UserCheck, Building2,
    ShieldCheck, Mail, X, CheckCircle2, AlertCircle,
    ArrowRightLeft, Eye, Pencil, RefreshCw, Trash2,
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
import LocationFields from '../common/LocationFields'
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
    initialShowAddForm?: boolean
    onAddEmployee: (input: NewEmployeeInput) => DemoUser | null
    onReassignEmployee: (userId: string, managerId: string) => void
    onDeactivateEmployee?: (userId: string) => void
    onPreviewUser: (user: DemoUser) => void
    isLiveSynced?: boolean
    onCreateUser?: (input: CreateAdminUserInput) => Promise<DemoUser>
    onUpdateUser?: (userId: string, payload: UpdateAdminUserInput) => Promise<DemoUser | null>
    onDeleteUser?: (userId: string) => Promise<void>
    onRefreshUsers?: () => Promise<void>
}

type RoleFilter = 'all' | 'admin' | 'manager' | 'reviewer' | 'supervisor' | 'employee'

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
    initialShowAddForm = false,
    onAddEmployee,
    onReassignEmployee,
    onPreviewUser,
    isLiveSynced = Boolean(getStoredAccessToken()),
    onCreateUser,
    onUpdateUser,
    onDeleteUser,
    onRefreshUsers,
}: TeamManagementProps) {
    const [search, setSearch] = useState('')
    const [roleFilter, setRoleFilter] = useState<RoleFilter>('all')
    const [showAddForm, setShowAddForm] = useState(initialShowAddForm)

    useEffect(() => {
        if (initialShowAddForm) {
            setShowAddForm(true)
        }
    }, [initialShowAddForm])

    const actorRole = currentUser?.role
    const isAdminActor = actorRole === 'admin'
    const isManagerActor = actorRole === 'manager'

    // Create User Form state (covers users columns, company_id & assigned site)
    const [firstName, setFirstName] = useState('')
    const [lastName, setLastName] = useState('')
    const [email, setEmail] = useState('')
    const [password, setPassword] = useState('SiteSense@2026')
    const [role, setRole] = useState<'field' | 'manager' | 'reviewer' | 'admin'>(
        isAdminActor ? 'manager' : 'field',
    )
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

    const [formError, setFormError] = useState('')
    const [actionMessage, setActionMessage] = useState('')
    const [createdAccount, setCreatedAccount] = useState<DemoUser | null>(null)
    const [submitting, setSubmitting] = useState(false)

    const [editing, setEditing] = useState<EditFormState | null>(null)
    const [editError, setEditError] = useState('')
    const [editSaving, setEditSaving] = useState(false)
    const [deletingUserId, setDeletingUserId] = useState<string | null>(null)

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
        const base = isLiveSynced
            ? organizationUsers
            : organizationUsers.length > 0
                ? organizationUsers
                : users
        if (isManagerActor && currentUser) {
            const managerNames = new Set(
                [formatFullName(currentUser).trim().toLowerCase(), (currentUser.name || '').trim().toLowerCase()]
                    .filter(Boolean),
            )
            return base.filter(user => {
                if (currentUser.companyId && user.companyId && user.companyId !== currentUser.companyId) {
                    return false
                }
                const isTeamRole =
                    user.role === 'reviewer' || user.role === 'supervisor' || user.role === 'employee'
                if (!isTeamRole) return false
                return (
                    managerNames.has((user.supervision || '').trim().toLowerCase()) ||
                    user.managerId === currentUser.id
                )
            })
        }
        return base
    }, [isLiveSynced, organizationUsers, users, isManagerActor, currentUser])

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

        return matchesSearch && matchesRole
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
                    city: city.trim() || undefined,
                    state: stateName.trim() || undefined,
                    country: country.trim() || undefined,
                    pincode: pincode.trim() || undefined,
                })
                setCreatedAccount(created)
                const emailStatus = created.emailDeliveryStatus
                if (emailStatus === 'sent') {
                    setActionMessage(
                        `Created ${created.name} (${created.email}) in PostgreSQL and sent login credentials via SMTP to ${created.emailDeliveryRecipient || created.email}.`
                    )
                } else if (emailStatus === 'failed') {
                    setActionMessage(
                        `Created ${created.name} (${created.email}) in PostgreSQL, but SMTP email delivery failed (${created.emailDeliveryError || 'check SMTP configuration'}).`
                    )
                } else if (emailStatus === 'skipped') {
                    setActionMessage(
                        `Created ${created.name} (${created.email}) in PostgreSQL. SMTP email is currently disabled (set SMTP_ENABLED=true in backend .env to send automatically).`
                    )
                } else {
                    setActionMessage(`Created ${created.name} (${created.email}) in PostgreSQL.`)
                }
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

    async function handleDeleteUser(user: DemoUser) {
        if (!onDeleteUser) return
        if (currentUser?.id && user.id === currentUser.id) return
        const confirmed = window.confirm(
            `Remove ${user.name} (${user.email}) and deactivate their access? Their historical records will be preserved.`
        )
        if (!confirmed) return
        setDeletingUserId(user.id)
        setFormError('')
        try {
            await onDeleteUser(user.id)
            setActionMessage(`Deactivated ${user.name} (${user.email}).`)
        } catch (err: any) {
            setFormError(err?.message || `Unable to delete ${user.name}.`)
        } finally {
            setDeletingUserId(null)
        }
    }

    const inputClass =
        'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100'

    // Users directory: table on desktop; the same rows restyle into stacked
    // cards below lg (mobile: no horizontal scrolling, all fields visible in
    // the card, labelled via data-label).
    const mobileLabel =
        'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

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
                        resetMode()
                        if (uiStateMode === 'service_unavailable') fetchSites()
                    }}
                />
            </div>
        )
    }

    return (
        <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-hidden max-lg:overflow-visible">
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


            {actionMessage && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
                    <CheckCircle2 size={17} />
                    <span>{actionMessage}</span>
                </div>
            )}

            <section className="shrink-0 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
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
                <div
                    role="dialog"
                    aria-modal="true"
                    aria-labelledby="add-user-modal-title"
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
                >
                    <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-indigo-100 bg-white shadow-2xl">
                        <div className="flex shrink-0 items-center justify-between border-b border-slate-100 px-6 py-4">
                            <div className="flex items-center gap-3">
                                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-100 text-indigo-600">
                                    <UserPlus className="h-5 w-5" />
                                </span>
                                <div>
                                    <h2 id="add-user-modal-title" className="text-lg font-bold text-slate-900">
                                        Provision User Account
                                    </h2>
                                    <p className="text-xs text-slate-500">
                                        Register a new user directly in the PostgreSQL <code>users</code> table
                                    </p>
                                </div>
                            </div>
                            <button
                                type="button"
                                onClick={() => {
                                    setShowAddForm(false)
                                    setFormError('')
                                }}
                                aria-label="Close Add User modal"
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            >
                                <X className="h-5 w-5" />
                            </button>
                        </div>

                        <form onSubmit={handleCreateSubmit} className="flex-1 space-y-4 overflow-y-scroll p-6">
                            {createdAccount && (
                                <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-4">
                                    <div className="flex items-center gap-2 text-sm font-semibold text-emerald-800">
                                        <CheckCircle2 size={18} /> Account saved to PostgreSQL
                                    </div>
                                    <div className="mt-2.5 grid gap-1.5 text-xs text-emerald-900 sm:grid-cols-2">
                                        <p><strong>Name:</strong> {createdAccount.name}</p>
                                        <p><strong>Email:</strong> {createdAccount.email}</p>
                                    </div>
                                </div>
                            )}

                            {formError && (
                                <div role="alert" className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
                                    <AlertCircle size={17} /> {formError}
                                </div>
                            )}

                            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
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
                                    {isAdminActor ? (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="manager">Manager</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                            <option value="admin">Admin</option>
                                        </>
                                    ) : isManagerActor ? (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                        </>
                                    ) : (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="manager">Manager</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                            <option value="admin">Admin</option>
                                        </>
                                    )}
                                </select>
                            </label>
                            {!isAdminActor && !isManagerActor && (
                                <label className="block">
                                    <span className="mb-1.5 block text-xs font-semibold text-slate-700">Company</span>
                                    <select value={companyId} onChange={e => setCompanyId(e.target.value)} className={inputClass}>
                                        <option value="">Infer from site / admin company</option>
                                        {liveCompanies.map(comp => (
                                            <option key={comp.id} value={comp.id}>{comp.name} ({comp.code})</option>
                                        ))}
                                    </select>
                                </label>
                            )}

                            {isMultiSiteRole(role) ? (
                                <div className="block md:col-span-3">
                                    <span className="mb-1.5 block text-xs font-semibold text-slate-700">
                                        Assigned Sites & Supervision Scope (company-linked access)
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

                            {!isAdminActor && (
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
                            )}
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

                            <LocationFields
                                country={country}
                                state={stateName}
                                city={city}
                                pincode={pincode}
                                countryLabel="Country"
                                stateLabel="State / Region"
                                cityLabel="City"
                                pincodeLabel="Pincode / ZIP"
                                countryPlaceholder="Select country"
                                statePlaceholder="Select state / region"
                                cityPlaceholder="Select city"
                                pincodePlaceholder="e.g. EC2A 4NE / 400001"
                                inputClassName={inputClass}
                                onChange={(next) => {
                                    setCountry(next.country)
                                    setStateName(next.state)
                                    setCity(next.city)
                                    setPincode(next.pincode)
                                }}
                            />
                        </div>

                        <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-4">
                            <button
                                type="button"
                                onClick={() => {
                                    setShowAddForm(false)
                                    setFormError('')
                                }}
                                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                            >
                                Cancel
                            </button>
                            <button
                                type="submit"
                                disabled={submitting}
                                className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
                            >
                                {submitting ? 'Saving...' : 'Create Account'}
                            </button>
                        </div>
                    </form>
                    </div>
                </div>
            )}

            <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm max-lg:flex-none max-lg:overflow-visible">
                <div className="shrink-0 border-b border-slate-100 p-5">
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
                                {!isManagerActor && <option value="admin">Admins</option>}
                                {!isManagerActor && <option value="manager">Managers</option>}
                                <option value="reviewer">Reviewers</option>
                                <option value="employee">Field Inspectors</option>
                            </select>
                            {onRefreshUsers && (
                                <button
                                    type="button"
                                    onClick={() => void handleRefresh()}
                                    disabled={refreshing}
                                    className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                                >
                                    <RefreshCw size={15} className={refreshing ? 'animate-spin' : ''} />
                                    Refresh
                                </button>
                            )}
                            <button
                                type="button"
                                onClick={() => {
                                    setShowAddForm(true)
                                    setCreatedAccount(null)
                                    setFormError('')
                                }}
                                className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700"
                            >
                                <UserPlus size={16} />
                                Add User
                            </button>
                        </div>
                    </div>
                </div>

                <div className="min-h-0 flex-1 overflow-x-auto overflow-y-auto max-lg:overflow-x-visible max-lg:overflow-y-visible">
                    <table className="w-full min-w-[820px] text-left text-sm max-lg:block max-lg:min-w-0">
                        <thead className="sticky top-0 z-10 bg-slate-50 text-xs uppercase tracking-wide text-slate-400 shadow-[0_1px_0_0_rgb(241,245,249)] max-lg:hidden">
                            <tr>
                                <th className="px-4 py-3 font-semibold">User &amp; Email</th>
                                <th className="px-4 py-3 font-semibold">Role</th>
                                <th className="px-4 py-3 font-semibold">Supervision</th>
                                <th className="px-4 py-3 font-semibold">Assigned Sites</th>
                                <th className="px-4 py-3 font-semibold">City</th>
                                <th className="px-4 py-3 font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                            {filteredUsers.map(user => {
                                const assignedSiteNames = getAssignedSiteNames(user)
                                return (
                                    <tr key={user.id} className="hover:bg-slate-50 align-top max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs">
                                        <td data-label="User & Email" className={`px-4 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:[overflow-wrap:anywhere] ${mobileLabel}`}>
                                            <p className="font-semibold text-slate-900">
                                                {user.name}
                                                {user.firstName || user.lastName ? (
                                                    <span className="ml-1.5 text-[11px] font-normal text-slate-400">
                                                        ({[user.firstName, user.lastName].filter(Boolean).join(' / ')})
                                                    </span>
                                                ) : null}
                                            </p>
                                            <p className="mt-0.5 flex items-center gap-1 text-xs text-slate-500 max-lg:break-all">
                                                <Mail size={11} className="shrink-0" />
                                                {user.email}
                                            </p>
                                            <p className="mt-1 text-[11px] text-slate-500">
                                                {user.gender || 'Gender unset'}
                                            </p>
                                        </td>
                                        <td data-label="Role" className={`px-4 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                            <span className="inline-flex rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold capitalize text-indigo-700">
                                                {user.role}
                                            </span>
                                        </td>
                                        <td data-label="Supervision" className={`px-4 py-3.5 text-xs max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                            <p className="font-medium text-slate-700">{getSupervisionDisplay(user)}</p>
                                            {user.role === 'employee' && user.isActive && managers.length > 0 && (
                                                <div className="mt-1.5 flex items-center gap-1.5">
                                                    <select
                                                        aria-label={`Reassign ${user.name}`}
                                                        value={reassignments[user.id] ?? user.managerId ?? ''}
                                                        onChange={event => setReassignments(previous => ({ ...previous, [user.id]: event.target.value }))}
                                                        className="max-w-36 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs max-lg:min-w-0 max-lg:flex-1"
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
                                        <td data-label="Assigned Sites" className={`px-4 py-3.5 text-xs text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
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
                                                <p className="mt-1 font-mono text-[10px] text-slate-400">assigned sites ({(user.siteIds ?? []).length})</p>
                                            )}
                                        </td>
                                        <td data-label="City" className={`px-4 py-3.5 text-xs text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{user.address?.city || '—'}</td>
                                        <td className="px-4 py-3.5 max-lg:block max-lg:px-0 max-lg:pt-2">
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
                                                {user.role !== 'admin' &&
                                                    (!isManagerActor ||
                                                        (user.role !== 'manager' &&
                                                            user.id !== currentUser?.id)) && (
                                                    <button
                                                        type="button"
                                                        onClick={() => onPreviewUser(user)}
                                                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-50"
                                                    >
                                                        <Eye size={13} /> Preview
                                                    </button>
                                                )}
                                                {onDeleteUser && user.id !== currentUser?.id && (
                                                    <button
                                                        type="button"
                                                        onClick={() => void handleDeleteUser(user)}
                                                        disabled={deletingUserId === user.id}
                                                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                                                    >
                                                        <Trash2 size={13} /> {deletingUserId === user.id ? 'Deleting…' : 'Delete'}
                                                    </button>
                                                )}
                                            </div>
                                        </td>
                                    </tr>
                                )
                            })}
                            {filteredUsers.length === 0 && (
                                <tr className="max-lg:block">
                                    <td colSpan={6} className="p-4 max-lg:p-0">
                                        <ScreenState
                                            kind={visibleDirectorySource.length === 0 ? 'empty' : 'no_results'}
                                            compact
                                            title={
                                                visibleDirectorySource.length === 0
                                                    ? 'No team accounts registered yet'
                                                    : 'No accounts match your search or filters'
                                            }
                                            actionLabel={
                                                search || roleFilter !== 'all'
                                                    ? 'Clear filters'
                                                    : undefined
                                            }
                                            onAction={() => {
                                                setSearch('')
                                                setRoleFilter('all')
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
                                    Edit User Record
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
                                    {isAdminActor ? (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="manager">Manager</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                            <option value="admin">Admin</option>
                                        </>
                                    ) : isManagerActor ? (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                        </>
                                    ) : (
                                        <>
                                            <option value="field">Field Inspector</option>
                                            <option value="manager">Manager</option>
                                            <option value="reviewer">Reviewer / Supervisor</option>
                                            <option value="admin">Admin</option>
                                        </>
                                    )}
                                </select>
                            </label>
                            {!isAdminActor && !isManagerActor && (
                                <label className="block text-xs font-semibold text-slate-700">
                                    Company
                                    <select value={editing.companyId} onChange={e => setEditing({ ...editing, companyId: e.target.value })} className={`mt-1 ${inputClass}`}>
                                        <option value="">Unassigned / Derived from site</option>
                                        {liveCompanies.map(comp => (
                                            <option key={comp.id} value={comp.id}>{comp.name} ({comp.code})</option>
                                        ))}
                                    </select>
                                </label>
                            )}
                            {isMultiSiteRole(editing.role) ? (
                                <div className="block text-xs font-semibold text-slate-700 sm:col-span-2">
                                    Assigned Sites & Supervision Scope (company-linked access)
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
                            <LocationFields
                                country={editing.country}
                                state={editing.state}
                                city={editing.city}
                                pincode={editing.pincode}
                                countryLabel="Country"
                                stateLabel="State / Region"
                                cityLabel="City"
                                pincodeLabel="Pincode / ZIP"
                                countryPlaceholder="Select country"
                                statePlaceholder="Select state / region"
                                cityPlaceholder="Select city"
                                pincodePlaceholder="e.g. EC2A 4NE / 400001"
                                inputClassName={inputClass}
                                onChange={(next) =>
                                    setEditing({
                                        ...editing,
                                        country: next.country,
                                        state: next.state,
                                        city: next.city,
                                        pincode: next.pincode,
                                    })
                                }
                            />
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
