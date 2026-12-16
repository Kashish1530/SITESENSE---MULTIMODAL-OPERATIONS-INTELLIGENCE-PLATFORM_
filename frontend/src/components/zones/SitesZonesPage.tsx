import { useEffect, useMemo, useState } from 'react'
import {
    AlertCircle,
    Building2,
    Check,
    CheckCircle2,
    HardHat,
    MapPin,
    Plus,
    Search,
    ShieldCheck,
    UserCheck,
    Warehouse,
} from 'lucide-react'

import { DEMO_SITES, type DemoSite, type DemoUser } from '../../data/users'
import {
    getSitesApi,
    getStoredAccessToken,
    getUsersDirectoryApi,
    updateSiteApi,
    type BackendUserRecord,
} from '../../api/client'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import AddSiteModal from '../admin/AddSiteModal'
import { useUiState } from '../../contexts/UiStateContext'

type Props = {
    currentUser: DemoUser
}

export default function SitesZonesPage({ currentUser }: Props) {
    const isAdmin = currentUser?.role === 'admin'
    const canEdit = isAdmin

    const [loadedSites, setLoadedSites] = useState<DemoSite[]>([])
    const [hasFetchedSites, setHasFetchedSites] = useState(false)
    const [isLoadingSites, setIsLoadingSites] = useState(false)
    const [siteLoadError, setSiteLoadError] = useState<ClassifiedApiError | null>(null)
    const [siteUsers, setSiteUsers] = useState<DemoUser[]>([])
    const [updatingSiteId, setUpdatingSiteId] = useState<string | null>(null)
    const [showAddSiteModal, setShowAddSiteModal] = useState(false)
    const [searchQuery, setSearchQuery] = useState('')
    const [typeFilter, setTypeFilter] = useState<'all' | 'warehouse' | 'construction'>('all')
    const [retryNonce, setRetryNonce] = useState(0)
    const [saveMessage, setSaveMessage] = useState('')
    const [saveError, setSaveError] = useState('')
    const { mode: uiStateMode, resetMode } = useUiState()

    useEffect(() => {
        if (!getStoredAccessToken()) return
        let cancelled = false
        setIsLoadingSites(true)
        setSiteLoadError(null)
        getSitesApi()
            .then(sites => {
                if (cancelled) return
                if (Array.isArray(sites)) {
                    const mappedSites: DemoSite[] = sites.map((s: any) => ({
                        id: s.id,
                        name: s.name,
                        region: s.region || 'Default Region',
                        type: s.type || 'warehouse',
                        location: s.location || s.city || 'Location not specified',
                        supervisorName: s.supervisorName ?? null,
                        active: s.active !== false,
                    }))
                    setLoadedSites(mappedSites)
                    setHasFetchedSites(true)
                }
            })
            .catch(err => {
                if (cancelled) return
                setSiteLoadError(
                    classifyApiError(
                        err,
                        'Site catalog service is temporarily unavailable.',
                    ),
                )
            })
            .finally(() => {
                if (!cancelled) {
                    setIsLoadingSites(false)
                }
            })

        if (canEdit) {
            getUsersDirectoryApi()
                .then((res: BackendUserRecord[]) => {
                    if (cancelled || !Array.isArray(res)) return
                    setSiteUsers(
                        res.map((u): DemoUser => ({
                            id: u.id,
                            employeeId: u.serial_no ? `USR-${String(u.serial_no).padStart(3, '0')}` : u.id.slice(0, 8),
                            serialNo: u.serial_no ?? null,
                            name: u.name,
                            email: u.email,
                            password: '',
                            role: (u.role as DemoUser['role']) || 'field',
                            supervision: u.supervision ?? null,
                            companyId: u.company_id ?? null,
                            companyName: u.company_name ?? null,
                            siteId: u.site_id ?? null,
                            siteIds: u.site_ids ?? [],
                            siteNames: u.site_names ?? [],
                            supervisorId: null,
                            managerId: null,
                            isActive: u.is_active !== false,
                        })),
                    )
                })
                .catch(() => {})
        }

        return () => {
            cancelled = true
        }
    }, [retryNonce, canEdit])

    const availableSites = useMemo(() => {
        const useBackendSites = Boolean(getStoredAccessToken()) && hasFetchedSites
        const sites = useBackendSites
            ? loadedSites
            : loadedSites.length > 0
              ? loadedSites
              : DEMO_SITES
        if (isAdmin) return sites
        return sites.filter(site => site.id === currentUser?.siteId)
    }, [isAdmin, currentUser?.siteId, loadedSites, hasFetchedSites])

    const filteredSites = useMemo(() => {
        const q = searchQuery.trim().toLowerCase()
        return availableSites.filter(site => {
            const normType = String(site.type || '').toLowerCase()
            if (typeFilter !== 'all' && normType !== typeFilter) {
                return false
            }
            if (!q) return true
            const haystack = [
                site.name,
                site.location,
                site.region,
                site.type,
                site.supervisorName || '',
            ]
                .join(' ')
                .toLowerCase()
            return haystack.includes(q)
        })
    }, [availableSites, searchQuery, typeFilter])

    const supervisorCandidates = useMemo(
        () =>
            siteUsers.filter(
                u =>
                    u.isActive !== false &&
                    ['manager', 'supervisor', 'reviewer', 'admin'].includes(
                        String(u.role || '').toLowerCase(),
                    ),
            ),
        [siteUsers],
    )

    const stats = useMemo(() => {
        const total = availableSites.length
        const active = availableSites.filter(s => s.active !== false).length
        const warehouses = availableSites.filter(
            s => String(s.type || '').toLowerCase() === 'warehouse',
        ).length
        const construction = availableSites.filter(
            s => String(s.type || '').toLowerCase() === 'construction',
        ).length
        return { total, active, warehouses, construction }
    }, [availableSites])

    const handleSupervisorChange = async (siteId: string, nextRawValue: string) => {
        const nextName = nextRawValue.trim() || null
        setSaveMessage('')
        setSaveError('')
        setUpdatingSiteId(siteId)
        try {
            const updated = await updateSiteApi(siteId, { supervisor_name: nextName })
            setLoadedSites(prev =>
                prev.map(s =>
                    s.id === updated.id
                        ? { ...s, supervisorName: updated.supervisorName ?? null }
                        : s,
                ),
            )
            setSaveMessage(
                `Site supervisor updated to ${updated.supervisorName || 'Unassigned'}.`,
            )
        } catch {
            setSaveError('Failed to update site supervisor.')
        } finally {
            setUpdatingSiteId(null)
        }
    }

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6">
                <h1 className="text-2xl font-bold text-slate-900">Sites</h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading sites...'
                            : uiStateMode === 'empty'
                              ? 'No sites added yet'
                              : uiStateMode === 'no_results'
                                ? 'No sites match your filters'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Site directory service unavailable'
                                  : 'Site directory permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'service_unavailable'
                            ? 'Retry'
                            : 'Return to live view'
                    }
                    onAction={() => {
                        resetMode()
                        if (uiStateMode === 'service_unavailable') {
                            setRetryNonce(n => n + 1)
                        }
                    }}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6">
            {siteLoadError && (
                <ScreenState
                    kind={siteLoadError.kind}
                    compact
                    title={
                        siteLoadError.kind === 'permission_denied'
                            ? 'Permission denied for sites'
                            : 'Site catalog service unavailable'
                    }
                    description={siteLoadError.message}
                    actionLabel={
                        siteLoadError.kind === 'service_unavailable' ? 'Retry' : undefined
                    }
                    onAction={
                        siteLoadError.kind === 'service_unavailable'
                            ? () => setRetryNonce(n => n + 1)
                            : undefined
                    }
                />
            )}

            {/* Header toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h2 className="text-lg font-bold text-slate-900">All Sites</h2>
                    <p className="text-xs text-slate-500">
                        {canEdit
                            ? 'View and manage all registered sites across your organization.'
                            : 'View your assigned operational site details.'}
                    </p>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                    {canEdit && (
                        <button
                            type="button"
                            onClick={() => setShowAddSiteModal(true)}
                            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
                        >
                            <Plus className="h-4 w-4" />
                            Add Site
                        </button>
                    )}
                    <span className="inline-flex items-center gap-2 rounded-full bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-600">
                        <ShieldCheck className="h-4 w-4" />
                        {canEdit ? 'Admin · Edit access' : 'Supervisor · View only'}
                    </span>
                </div>
            </div>

            {/* Summary KPI cards */}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs">
                    <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-slate-500">Total Sites</span>
                        <span className="rounded-lg bg-indigo-50 p-2 text-indigo-600">
                            <Building2 className="h-4 w-4" />
                        </span>
                    </div>
                    <p className="mt-2 text-2xl font-bold text-slate-900">{stats.total}</p>
                </div>

                <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs">
                    <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-slate-500">Active Sites</span>
                        <span className="rounded-lg bg-emerald-50 p-2 text-emerald-600">
                            <CheckCircle2 className="h-4 w-4" />
                        </span>
                    </div>
                    <p className="mt-2 text-2xl font-bold text-slate-900">{stats.active}</p>
                </div>

                <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs">
                    <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-slate-500">Warehouses</span>
                        <span className="rounded-lg bg-blue-50 p-2 text-blue-600">
                            <Warehouse className="h-4 w-4" />
                        </span>
                    </div>
                    <p className="mt-2 text-2xl font-bold text-slate-900">{stats.warehouses}</p>
                </div>

                <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs">
                    <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-slate-500">Construction</span>
                        <span className="rounded-lg bg-amber-50 p-2 text-amber-600">
                            <HardHat className="h-4 w-4" />
                        </span>
                    </div>
                    <p className="mt-2 text-2xl font-bold text-slate-900">{stats.construction}</p>
                </div>
            </div>

            {/* Feedback alerts */}
            {saveMessage && (
                <p
                    role="status"
                    className="flex items-center gap-2 rounded-xl bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-800"
                >
                    <Check className="h-4 w-4" />
                    {saveMessage}
                </p>
            )}

            {saveError && (
                <p
                    role="alert"
                    className="flex items-center gap-2 rounded-xl bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
                >
                    <AlertCircle className="h-4 w-4" />
                    {saveError}
                </p>
            )}

            {/* Search & filter bar */}
            {availableSites.length > 0 && (
                <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="relative flex-1">
                        <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                        <input
                            type="text"
                            value={searchQuery}
                            onChange={e => setSearchQuery(e.target.value)}
                            placeholder="Search sites by name, location, or supervisor..."
                            aria-label="Search sites"
                            className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2 pr-3 pl-9 text-sm text-slate-800 outline-none transition focus:border-indigo-500 focus:bg-white focus:ring-2 focus:ring-indigo-100"
                        />
                    </div>

                    <div className="flex items-center gap-2">
                        <select
                            aria-label="Filter by site type"
                            value={typeFilter}
                            onChange={e =>
                                setTypeFilter(
                                    e.target.value as 'all' | 'warehouse' | 'construction',
                                )
                            }
                            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                        >
                            <option value="all">All Types</option>
                            <option value="warehouse">Warehouse</option>
                            <option value="construction">Construction</option>
                        </select>
                    </div>
                </div>
            )}

            {/* Loading / Empty / No results / Sites grid */}
            {isLoadingSites && availableSites.length === 0 ? (
                <ScreenState
                    kind="loading"
                    title="Loading sites..."
                    description="Fetching registered sites from the backend."
                />
            ) : availableSites.length === 0 ? (
                <ScreenState
                    kind="empty"
                    title={canEdit ? 'No sites added yet' : 'No assigned site'}
                    description={
                        canEdit
                            ? 'Click "Add Site" above to register your first operational site.'
                            : 'Your account does not currently have an assigned site.'
                    }
                    actionLabel={canEdit ? 'Add Site' : undefined}
                    onAction={canEdit ? () => setShowAddSiteModal(true) : undefined}
                />
            ) : filteredSites.length === 0 ? (
                <ScreenState
                    kind="no_results"
                    title="No sites match your filters"
                    description="Try clearing your search query or changing the site type filter."
                    actionLabel="Clear filters"
                    onAction={() => {
                        setSearchQuery('')
                        setTypeFilter('all')
                    }}
                />
            ) : (
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {filteredSites.map(site => {
                        const isConstruction =
                            String(site.type || '').toLowerCase() === 'construction'
                        const typeLabel = site.type
                            ? site.type.charAt(0).toUpperCase() + site.type.slice(1)
                            : 'Site'
                        const isActiveSite = site.active !== false

                        return (
                            <article
                                key={site.id}
                                data-testid={`site-card-${site.id}`}
                                className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-indigo-200 hover:shadow-sm"
                            >
                                <div>
                                    <div className="flex items-start justify-between gap-3">
                                        <div className="flex items-center gap-3">
                                            <span
                                                className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                                                    isConstruction
                                                        ? 'bg-amber-50 text-amber-600'
                                                        : 'bg-indigo-50 text-indigo-600'
                                                }`}
                                            >
                                                {isConstruction ? (
                                                    <HardHat className="h-5 w-5" />
                                                ) : (
                                                    <Building2 className="h-5 w-5" />
                                                )}
                                            </span>
                                            <div>
                                                <h3 className="text-base font-bold text-slate-900">
                                                    {site.name}
                                                </h3>
                                                <span className="mt-0.5 inline-block rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                                                    {typeLabel}
                                                </span>
                                            </div>
                                        </div>

                                        <span
                                            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                                                isActiveSite
                                                    ? 'bg-emerald-50 text-emerald-700'
                                                    : 'bg-slate-100 text-slate-500'
                                            }`}
                                        >
                                            <span
                                                className={`h-1.5 w-1.5 rounded-full ${
                                                    isActiveSite
                                                        ? 'bg-emerald-500'
                                                        : 'bg-slate-400'
                                                }`}
                                            />
                                            {isActiveSite ? 'Active' : 'Inactive'}
                                        </span>
                                    </div>

                                    <div className="mt-4 space-y-2 text-xs text-slate-600">
                                        <div className="flex items-center gap-2">
                                            <MapPin className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                                            <span className="truncate">
                                                {site.location || 'Location not specified'}
                                                {site.region &&
                                                site.region !== 'Default Region' &&
                                                !String(site.location || '')
                                                    .toLowerCase()
                                                    .includes(site.region.toLowerCase())
                                                    ? ` · ${site.region}`
                                                    : ''}
                                            </span>
                                        </div>
                                    </div>
                                </div>

                                <div className="mt-4 border-t border-slate-100 pt-3">
                                    {canEdit && supervisorCandidates.length > 0 ? (
                                        <div className="flex items-center justify-between gap-2">
                                            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
                                                <UserCheck className="h-3.5 w-3.5 text-slate-400" />
                                                Supervisor
                                            </span>
                                            <select
                                                aria-label={`Site Supervisor for ${site.name}`}
                                                disabled={updatingSiteId === site.id}
                                                value={site.supervisorName || ''}
                                                onChange={e =>
                                                    void handleSupervisorChange(
                                                        site.id,
                                                        e.target.value,
                                                    )
                                                }
                                                className="max-w-[190px] truncate rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
                                            >
                                                <option value="">Unassigned</option>
                                                {site.supervisorName &&
                                                    !supervisorCandidates.some(
                                                        u =>
                                                            u.name.toLowerCase() ===
                                                            site.supervisorName?.toLowerCase(),
                                                    ) && (
                                                        <option value={site.supervisorName}>
                                                            {site.supervisorName}
                                                        </option>
                                                    )}
                                                {supervisorCandidates.map(u => (
                                                    <option key={u.id} value={u.name}>
                                                        {u.name} ({u.role})
                                                    </option>
                                                ))}
                                            </select>
                                        </div>
                                    ) : (
                                        <div className="flex items-center justify-between gap-2 text-xs">
                                            <span className="inline-flex items-center gap-1.5 font-medium text-slate-500">
                                                <UserCheck className="h-3.5 w-3.5 text-slate-400" />
                                                Supervisor
                                            </span>
                                            <span className="font-semibold text-slate-700">
                                                {site.supervisorName || 'Unassigned'}
                                            </span>
                                        </div>
                                    )}
                                </div>
                            </article>
                        )
                    })}
                </div>
            )}

            <AddSiteModal
                isOpen={showAddSiteModal}
                onClose={() => setShowAddSiteModal(false)}
                users={siteUsers}
                onCreated={created => {
                    setLoadedSites(prev => [
                        created,
                        ...prev.filter(s => s.id !== created.id),
                    ])
                    setHasFetchedSites(true)
                    setRetryNonce(n => n + 1)
                }}
            />
        </div>
    )
}
