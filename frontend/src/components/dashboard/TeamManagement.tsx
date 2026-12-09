
import { useEffect, useMemo, useState } from 'react'
import {
    UserPlus, Search, Users, UserCheck, UserX, Building2,
    ShieldCheck, Mail, X, CheckCircle2, AlertCircle,
    ArrowRightLeft, Eye,
} from 'lucide-react'
import { DEMO_SITES, type DemoUser } from '../../data/users'
import {
    createAdminUserApi,
    getSitesApi,
    getStoredAccessToken,
    toFrontendRole,
    type CreateAdminUserInput,
} from '../../api/client'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'

type NewEmployeeInput = {
    name: string
    email: string
    managerId: string
}

type TeamManagementProps = {
    currentUser?: DemoUser | null
    users: DemoUser[]
    initialShowAddForm?: boolean
    onCreateUser?: (input: CreateAdminUserInput) => Promise<DemoUser>
    onAddEmployee: (input: NewEmployeeInput) => DemoUser | null
    onReassignEmployee: (userId: string, managerId: string) => void
    onDeactivateEmployee: (userId: string) => void
    onPreviewUser: (user: DemoUser) => void
}

type RoleFilter = 'all' | 'reviewer' | 'manager' | 'employee' | 'admin'
type StatusFilter = 'all' | 'active' | 'inactive'
type SelectableRole = 'manager' | 'reviewer' | 'field'

const ROLE_LABELS: Record<string, string> = {
    admin: 'Admin',
    manager: 'Manager',
    reviewer: 'Reviewer',
    supervisor: 'Reviewer',
    employee: 'Field Inspector',
    field: 'Field Inspector',
}

function getRoleDisplayLabel(role: string) {
    return ROLE_LABELS[(role || '').toLowerCase()] || role
}

export default function TeamManagement({
    currentUser,
    users,
    initialShowAddForm = false,
    onCreateUser,
    onAddEmployee,
    onReassignEmployee,
    onDeactivateEmployee,
    onPreviewUser,
}: TeamManagementProps) {
    const [search, setSearch] = useState('')
    const [roleFilter, setRoleFilter] = useState<RoleFilter>('all')
    const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
    const [showAddForm, setShowAddForm] = useState(initialShowAddForm)
    const [firstName, setFirstName] = useState('')
    const [lastName, setLastName] = useState('')
    const [email, setEmail] = useState('')
    const [password, setPassword] = useState('')
    const [role, setRole] = useState<SelectableRole>('field')
    const [siteId, setSiteId] = useState('')
    const [gender, setGender] = useState('')
    const [city, setCity] = useState('')
    const [stateName, setStateName] = useState('')
    const [country, setCountry] = useState('')
    const [pincode, setPincode] = useState('')
    const [isActive, setIsActive] = useState(true)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [formError, setFormError] = useState('')
    const [createdUser, setCreatedUser] = useState<DemoUser | null>(null)
    const [reassignments, setReassignments] = useState<Record<string, string>>({})
    const [liveSites, setLiveSites] = useState<any[]>([])
    const [loadError, setLoadError] = useState<ClassifiedApiError | null>(null)
    const { mode: uiStateMode, resetMode } = useUiState()

    const supervisingAdminName = currentUser?.name?.trim() || 'Admin User'
    const adminCompanyName = currentUser?.companyName?.trim() || users.find(u => u.id === currentUser?.id)?.companyName || ''

    useEffect(() => {
        if (initialShowAddForm) {
            setShowAddForm(true)
        }
    }, [initialShowAddForm])

    const fetchSites = () => {
        if (!getStoredAccessToken()) {
            setLoadError(null)
            return
        }
        setLoadError(null)
        getSitesApi()
            .then(res => {
                if (Array.isArray(res) && res.length > 0) setLiveSites(res)
            })
            .catch(err => {
                setLoadError(
                    classifyApiError(
                        err,
                        'Team and site directory service is temporarily unavailable.',
                    ),
                )
            })
    }

    useEffect(() => {
        fetchSites()
    }, [])

    const liveTeamUsers = useMemo(() => {
        const dbUsers = users.filter(u => !u.email.endsWith('.demo') && u.name !== 'Alex Morgan')
        return dbUsers.length > 0 ? dbUsers : users
    }, [users])

    const managers = useMemo(
        () => liveTeamUsers.filter(user => user.role === 'manager' && user.isActive),
        [liveTeamUsers],
    )

    const fieldInspectors = liveTeamUsers.filter(user => user.role === 'employee')
    const activeFieldInspectors = fieldInspectors.filter(user => user.isActive)
    const activeManagers = liveTeamUsers.filter(user => user.role === 'manager' && user.isActive)
    const activeReviewers = liveTeamUsers.filter(
        user => (user.role === 'reviewer' || user.role === 'supervisor') && user.isActive,
    )

    const filteredUsers = liveTeamUsers.filter(user => {
        const term = search.trim().toLowerCase()

        const matchesSearch =
            !term ||
            user.name.toLowerCase().includes(term) ||
            user.email.toLowerCase().includes(term) ||
            user.employeeId.toLowerCase().includes(term) ||
            (user.supervision || '').toLowerCase().includes(term)

        const matchesRole =
            roleFilter === 'all' ||
            (roleFilter === 'reviewer'
                ? user.role === 'reviewer' || user.role === 'supervisor'
                : user.role === roleFilter)

        const matchesStatus =
            statusFilter === 'all' ||
            (statusFilter === 'active' && user.isActive) ||
            (statusFilter === 'inactive' && !user.isActive)

        return matchesSearch && matchesRole && matchesStatus
    })

    function getManagerName(user: DemoUser) {
        if (!user.managerId) return '—'
        return users.find(item => item.id === user.managerId)?.name ?? 'Unassigned'
    }

    function getSiteName(user: DemoUser) {
        if (!user.siteId) return 'Organization-wide'
        const found = liveSites.find(s => s.id === user.siteId) || DEMO_SITES.find(site => site.id === user.siteId)
        return found ? found.name : 'Assigned Site'
    }

    function resetForm() {
        setFirstName('')
        setLastName('')
        setEmail('')
        setPassword('')
        setRole('field')
        setSiteId('')
        setGender('')
        setCity('')
        setStateName('')
        setCountry('')
        setPincode('')
        setIsActive(true)
    }

    async function handleAddUser(event: React.FormEvent<HTMLFormElement>) {
        event.preventDefault()
        setFormError('')
        setCreatedUser(null)

        const cleanFirst = firstName.trim()
        const cleanLast = lastName.trim()
        const normalizedEmail = email.trim().toLowerCase()
        const fullName = [cleanFirst, cleanLast].filter(Boolean).join(' ')

        if (!cleanFirst || !normalizedEmail || !password.trim()) {
            setFormError('First name, email, and password are required.')
            return
        }

        if (password.trim().length < 6) {
            setFormError('Password must be at least 6 characters.')
            return
        }

        if (users.some(user => user.email.toLowerCase() === normalizedEmail)) {
            setFormError('An account with this email already exists.')
            return
        }

        const addressObj =
            city.trim() || stateName.trim() || country.trim() || pincode.trim()
                ? {
                    ...(city.trim() ? { city: city.trim() } : {}),
                    ...(stateName.trim() ? { state: stateName.trim() } : {}),
                    ...(country.trim() ? { country: country.trim() } : {}),
                    ...(pincode.trim() ? { pincode: pincode.trim() } : {}),
                }
                : null

        const payload: CreateAdminUserInput = {
            name: fullName,
            first_name: cleanFirst,
            last_name: cleanLast || undefined,
            email: normalizedEmail,
            password: password.trim(),
            role,
            site_id: siteId || null,
            company_id: currentUser?.companyId || null,
            company_name: adminCompanyName || null,
            supervision: supervisingAdminName,
            gender: gender || null,
            city: city.trim() || null,
            state: stateName.trim() || null,
            country: country.trim() || null,
            pincode: pincode.trim() || null,
            is_active: isActive,
            address: addressObj,
        }

        if (onCreateUser || getStoredAccessToken()) {
            setIsSubmitting(true)
            try {
                let savedUser: DemoUser
                if (onCreateUser) {
                    savedUser = await onCreateUser(payload)
                } else {
                    const ru = await createAdminUserApi(payload)
                    const feRole = toFrontendRole(ru.role)
                    savedUser = {
                        id: ru.id,
                        employeeId: `EMP-${String(ru.id).slice(0, 6).toUpperCase()}`,
                        firstName: ru.first_name ?? cleanFirst,
                        lastName: ru.last_name ?? cleanLast,
                        name: ru.name || fullName,
                        email: ru.email || normalizedEmail,
                        password: '',
                        role: feRole,
                        siteId: ru.site_id || ru.site_ids?.[0] || siteId || null,
                        companyId: ru.company_id ?? currentUser?.companyId ?? null,
                        companyName: ru.company_name ?? (adminCompanyName || null),
                        supervisorId: null,
                        managerId: null,
                        supervision: ru.supervision || supervisingAdminName,
                        gender: ru.gender ?? (gender || null),
                        city: ru.city ?? (city.trim() || null),
                        state: ru.state ?? (stateName.trim() || null),
                        country: ru.country ?? (country.trim() || null),
                        pincode: ru.pincode ?? (pincode.trim() || null),
                        address: ru.address ?? addressObj,
                        isActive: ru.is_active ?? isActive,
                    }
                }
                setCreatedUser(savedUser)
                resetForm()
            } catch (err: any) {
                setFormError(err?.message || 'Unable to create user account in database.')
            } finally {
                setIsSubmitting(false)
            }
            return
        }

        // Legacy standalone test callback fallback
        const fallbackManager = managers[0]?.id || ''
        const created = onAddEmployee({
            name: fullName,
            email: normalizedEmail,
            managerId: fallbackManager,
        })

        if (!created) {
            setFormError('Unable to create the user account.')
            return
        }

        setCreatedUser(created)
        resetForm()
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

    function handleDeactivate(user: DemoUser) {
        if (window.confirm(`Deactivate ${user.name}'s account? They will no longer be able to log in.`)) {
            onDeactivateEmployee(user.id)
        }
    }

    const inputClass =
        'w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15'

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
        <div className="space-y-7">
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

            <section className="flex flex-wrap items-center justify-between gap-4">
                <div>
                    <h1 className="text-2xl font-bold tracking-tight text-slate-900">Users &amp; Roles</h1>
                    <p className="mt-0.5 text-sm text-slate-500">
                        Provision Managers, Reviewers, and Field Inspectors under your supervision in PostgreSQL.
                    </p>
                </div>
                <button
                    type="button"
                    onClick={() => {
                        setShowAddForm(!showAddForm)
                        setCreatedUser(null)
                        setFormError('')
                    }}
                    className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700"
                >
                    {showAddForm ? <X size={17} /> : <UserPlus size={17} />}
                    {showAddForm ? 'Close Form' : 'Add User'}
                </button>
            </section>

            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                {[
                    { label: 'Total Accounts', value: liveTeamUsers.length, icon: Users, style: 'bg-indigo-50 text-indigo-600' },
                    { label: 'Active Field Inspectors', value: activeFieldInspectors.length, icon: UserCheck, style: 'bg-emerald-50 text-emerald-600' },
                    { label: 'Active Managers', value: activeManagers.length, icon: ShieldCheck, style: 'bg-violet-50 text-violet-600' },
                    { label: 'Active Reviewers', value: activeReviewers.length, icon: Building2, style: 'bg-amber-50 text-amber-600' },
                ].map(metric => {
                    const Icon = metric.icon
                    return (
                        <div key={metric.label} className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
                            <div className="flex items-center justify-between">
                                <p className="text-sm font-medium text-slate-500">{metric.label}</p>
                                <div className={`flex h-10 w-10 items-center justify-center rounded-xl ${metric.style}`}>
                                    <Icon size={19} />
                                </div>
                            </div>
                            <p className="mt-3 text-2xl font-bold text-slate-900">{metric.value}</p>
                        </div>
                    )
                })}
            </section>

            {showAddForm && (
                <section className="rounded-2xl border border-indigo-100 bg-white p-5 shadow-sm sm:p-6">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">Create User Account</h2>
                            <p className="mt-1 text-sm text-slate-500">
                                Provision a Manager, Reviewer, or Field Inspector stored directly in the <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">users</code> table under your supervision.
                            </p>
                        </div>
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700">
                            <ShieldCheck size={14} /> Supervision: {supervisingAdminName}
                        </span>
                    </div>

                    {createdUser && (
                        <div role="status" className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
                            <div className="flex items-center gap-2 text-sm font-semibold text-emerald-800">
                                <CheckCircle2 size={18} /> User account created and saved to PostgreSQL
                            </div>
                            <div className="mt-3 grid gap-2 text-sm text-emerald-900 sm:grid-cols-2 lg:grid-cols-4">
                                <p><strong>Name:</strong> {createdUser.name}</p>
                                <p><strong>Role:</strong> {getRoleDisplayLabel(createdUser.role)}</p>
                                <p><strong>Supervision:</strong> {createdUser.supervision || supervisingAdminName}</p>
                                <p><strong>Email:</strong> {createdUser.email}</p>
                            </div>
                        </div>
                    )}

                    {formError && (
                        <div role="alert" className="mt-4 flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-700">
                            <AlertCircle size={17} /> {formError}
                        </div>
                    )}

                    <form onSubmit={handleAddUser} className="mt-5 space-y-5">
                        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">First name *</span>
                                <input
                                    aria-label="First name"
                                    value={firstName}
                                    onChange={event => setFirstName(event.target.value)}
                                    className={inputClass}
                                    placeholder="e.g. Jordan"
                                    required
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Last name</span>
                                <input
                                    aria-label="Last name"
                                    value={lastName}
                                    onChange={event => setLastName(event.target.value)}
                                    className={inputClass}
                                    placeholder="e.g. Smith"
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Email address *</span>
                                <input
                                    aria-label="Email address"
                                    type="email"
                                    value={email}
                                    onChange={event => setEmail(event.target.value)}
                                    className={inputClass}
                                    placeholder="user@company.com"
                                    required
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Password *</span>
                                <input
                                    aria-label="Password"
                                    type="password"
                                    minLength={6}
                                    value={password}
                                    onChange={event => setPassword(event.target.value)}
                                    className={inputClass}
                                    placeholder="Min 6 characters"
                                    required
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Role *</span>
                                <select
                                    aria-label="Role"
                                    value={role}
                                    onChange={event => setRole(event.target.value as SelectableRole)}
                                    className={inputClass}
                                    required
                                >
                                    <option value="manager">Manager</option>
                                    <option value="reviewer">Reviewer</option>
                                    <option value="field">Field Inspector</option>
                                </select>
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Supervision (Admin)</span>
                                <input
                                    aria-label="Supervision"
                                    value={supervisingAdminName}
                                    readOnly
                                    className={`${inputClass} bg-slate-50 font-medium text-slate-700`}
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Assigned site</span>
                                <select
                                    aria-label="Assigned site"
                                    value={siteId}
                                    onChange={event => setSiteId(event.target.value)}
                                    className={inputClass}
                                >
                                    <option value="">Organization-wide (optional)</option>
                                    {liveSites.map(site => (
                                        <option key={site.id} value={site.id}>
                                            {site.name}{site.region ? ` — ${site.region}` : ''}
                                        </option>
                                    ))}
                                </select>
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Company</span>
                                <input
                                    aria-label="Company"
                                    value={adminCompanyName || 'Assigned from Admin account'}
                                    readOnly
                                    className={`${inputClass} bg-slate-50 font-medium text-slate-700`}
                                />
                            </label>
                            <label className="block">
                                <span className="mb-1.5 block text-sm font-medium text-slate-700">Gender</span>
                                <select
                                    aria-label="Gender"
                                    value={gender}
                                    onChange={event => setGender(event.target.value)}
                                    className={inputClass}
                                >
                                    <option value="">Not specified</option>
                                    <option value="Male">Male</option>
                                    <option value="Female">Female</option>
                                    <option value="Other">Other</option>
                                </select>
                            </label>
                        </div>

                        <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                            <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                                Location fields (`city`, `state`, `country`, `pincode`)
                            </p>
                            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                                <label className="block">
                                    <span className="mb-1 block text-xs font-medium text-slate-600">City</span>
                                    <input
                                        aria-label="City"
                                        value={city}
                                        onChange={event => setCity(event.target.value)}
                                        className={inputClass}
                                        placeholder="City"
                                    />
                                </label>
                                <label className="block">
                                    <span className="mb-1 block text-xs font-medium text-slate-600">State</span>
                                    <input
                                        aria-label="State"
                                        value={stateName}
                                        onChange={event => setStateName(event.target.value)}
                                        className={inputClass}
                                        placeholder="State"
                                    />
                                </label>
                                <label className="block">
                                    <span className="mb-1 block text-xs font-medium text-slate-600">Country</span>
                                    <input
                                        aria-label="Country"
                                        value={country}
                                        onChange={event => setCountry(event.target.value)}
                                        className={inputClass}
                                        placeholder="Country"
                                    />
                                </label>
                                <label className="block">
                                    <span className="mb-1 block text-xs font-medium text-slate-600">Pincode</span>
                                    <input
                                        aria-label="Pincode"
                                        value={pincode}
                                        onChange={event => setPincode(event.target.value)}
                                        className={inputClass}
                                        placeholder="Pincode"
                                    />
                                </label>
                            </div>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-100 pt-4">
                            <div className="flex flex-wrap items-center gap-5">
                                <label className="inline-flex items-center gap-2 text-sm font-medium text-slate-700">
                                    <input
                                        type="checkbox"
                                        checked={isActive}
                                        onChange={event => setIsActive(event.target.checked)}
                                        className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                                    />
                                    Active account (`is_active`)
                                </label>
                            </div>
                            <button
                                type="submit"
                                disabled={isSubmitting}
                                className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
                            >
                                {isSubmitting ? 'Creating User...' : 'Create Account'}
                            </button>
                        </div>
                    </form>
                </section>
            )}

            <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm">
                <div className="border-b border-slate-100 p-5">
                    <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
                        <div>
                            <h2 className="font-semibold text-slate-900">Organization Directory</h2>
                            <p className="mt-1 text-xs text-slate-400">{filteredUsers.length} accounts displayed</p>
                        </div>
                        <div className="flex flex-col gap-3 sm:flex-row">
                            <div className="relative">
                                <Search size={17} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                                <input value={search} onChange={event => setSearch(event.target.value)} placeholder="Search name, supervision, ID or email" className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15 sm:w-64" />
                            </div>
                            <select aria-label="Filter by role" value={roleFilter} onChange={event => setRoleFilter(event.target.value as RoleFilter)} className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-700">
                                <option value="all">All roles</option>
                                <option value="manager">Managers</option>
                                <option value="reviewer">Reviewers</option>
                                <option value="employee">Field Inspectors</option>
                                <option value="admin">Admins</option>
                            </select>
                            <select aria-label="Filter by status" value={statusFilter} onChange={event => setStatusFilter(event.target.value as StatusFilter)} className="rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-700">
                                <option value="all">All statuses</option>
                                <option value="active">Active</option>
                                <option value="inactive">Inactive</option>
                            </select>
                        </div>
                    </div>
                </div>

                <div className="overflow-x-auto">
                    <table className="w-full min-w-[1050px] text-left text-sm">
                        <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-400">
                            <tr>
                                <th className="px-5 py-3 font-semibold">Account</th>
                                <th className="px-5 py-3 font-semibold">Role / ID</th>
                                <th className="px-5 py-3 font-semibold">Site</th>
                                <th className="px-5 py-3 font-semibold">Supervision / Reports to</th>
                                <th className="px-5 py-3 font-semibold">Status</th>
                                <th className="px-5 py-3 font-semibold">Actions</th>
                            </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                            {filteredUsers.map(user => (
                                <tr key={user.id} className="hover:bg-slate-50">
                                    <td className="px-5 py-4">
                                        <div className="flex items-center gap-3">
                                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-xs font-bold text-indigo-700">
                                                {user.name.split(' ').map(part => part[0]).join('').slice(0, 2).toUpperCase()}
                                            </div>
                                            <div>
                                                <p className="font-medium text-slate-800">{user.name}</p>
                                                <p className="mt-1 flex items-center gap-1 text-xs text-slate-400"><Mail size={11} />{user.email}</p>
                                                {user.phoneNumber && (
                                                    <p className="mt-0.5 text-[11px] text-slate-400">{user.phoneNumber}</p>
                                                )}
                                            </div>
                                        </div>
                                    </td>
                                    <td className="px-5 py-4">
                                        <p className="font-medium text-slate-700">{getRoleDisplayLabel(user.role)}</p>
                                        <p className="mt-1 text-xs text-slate-400">{user.employeeId}</p>
                                    </td>
                                    <td className="px-5 py-4 text-slate-600">{getSiteName(user)}</td>
                                    <td className="px-5 py-4">
                                        {user.supervision && (
                                            <span className="mb-1.5 inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
                                                <ShieldCheck size={12} /> {user.supervision}
                                            </span>
                                        )}
                                        {user.role === 'employee' ? (
                                            <div className="space-y-1.5">
                                                {!user.supervision && <p className="text-xs text-slate-500">{getManagerName(user)}</p>}
                                                {user.isActive && managers.length > 0 && (
                                                    <div className="flex items-center gap-2">
                                                        <select aria-label={`Reassign ${user.name}`} value={reassignments[user.id] ?? user.managerId ?? ''} onChange={event => setReassignments(previous => ({ ...previous, [user.id]: event.target.value }))} className="max-w-40 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs">
                                                            <option value="">Assign manager</option>
                                                            {managers.map(manager => <option key={manager.id} value={manager.id}>{manager.name}</option>)}
                                                        </select>
                                                        {reassignments[user.id] && reassignments[user.id] !== user.managerId && (
                                                            <button type="button" onClick={() => handleReassignment(user)} title="Save reassignment" className="rounded-md bg-indigo-50 p-1.5 text-indigo-700 hover:bg-indigo-100">
                                                                <ArrowRightLeft size={14} />
                                                            </button>
                                                        )}
                                                    </div>
                                                )}
                                            </div>
                                        ) : !user.supervision ? (
                                            <span className="text-slate-400">—</span>
                                        ) : null}
                                    </td>
                                    <td className="px-5 py-4">
                                        <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${user.isActive ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                                            {user.isActive ? 'Active' : 'Inactive'}
                                        </span>
                                    </td>
                                    <td className="px-5 py-4">
                                        <div className="flex items-center gap-1">
                                            {user.isActive && user.role !== 'admin' && (
                                                <button type="button" onClick={() => onPreviewUser(user)} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-medium text-indigo-700 hover:bg-indigo-50">
                                                    <Eye size={14} /> Preview
                                                </button>
                                            )}
                                            {user.role !== 'admin' && user.isActive && (
                                                <button type="button" onClick={() => handleDeactivate(user)} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-medium text-red-600 hover:bg-red-50">
                                                    <UserX size={14} /> Deactivate
                                                </button>
                                            )}
                                        </div>
                                    </td>
                                </tr>
                            ))}
                            {filteredUsers.length === 0 && (
                                <tr>
                                    <td colSpan={6} className="p-4">
                                        <ScreenState
                                            kind={liveTeamUsers.length === 0 ? 'empty' : 'no_results'}
                                            compact
                                            title={
                                                liveTeamUsers.length === 0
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
        </div>
    )
}
