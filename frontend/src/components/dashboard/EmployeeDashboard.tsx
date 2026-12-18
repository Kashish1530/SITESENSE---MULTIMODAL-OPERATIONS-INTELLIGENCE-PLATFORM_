import { useEffect, useMemo, useRef, useState } from 'react'
import {
    AlertTriangle,
    ArrowRight,
    Bot,
    CheckCircle2,
    ClipboardList,
    FileText,
    Image as ImageIcon,
    Loader2,
    MapPin,
    Plus,


    Sparkles,
    UploadCloud,
    Video,
    X,
} from 'lucide-react'
import {
    DEMO_SITES,
    getDemoSite,
    getPermittedSiteIds,
    type DemoSite,
    type DemoUser,
} from '../../data/users'
import type { InspectionRecord } from '../../inspections/types'
import {
    batchUploadMediaApi,
    createInspectionApi,
    getNotificationsApi,
    getSitesApi,
    getStoredAccessToken,
    markNotificationReadApi,
    type BackendNotification,
} from '../../api/client'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import NumberOdometer from '../common/NumberOdometer'
import { useUiState } from '../../contexts/UiStateContext'
import FieldAgentChatWidget from '../chat/FieldAgentChatWidget'
import { formatStandardDateTime } from '../../data/platformSettings'

type Props = {
    currentUser: DemoUser
    inspections: InspectionRecord[]
    onNavigate: (page: string) => void
    onCreateInspection?: (record: InspectionRecord) => void
}

type StatusCategory = 'all' | 'processing' | 'completed' | 'action_required'

type QueuedFile = {
    id: string
    file: File
    name: string
    kind: 'image' | 'video' | 'pdf' | 'other'
    sizeLabel: string
}

function formatShortDateTime(value?: string): string {
    if (!value) return 'Recently'
    return formatStandardDateTime(value, value)
}

function formatSiteDate(value?: string): string {
    if (!value) return '24-01-2026 00:00:00'
    return formatStandardDateTime(value, value)
}

function formatBytes(bytes: number): string {
    if (bytes === 0) return '0 B'
    const units = ['B', 'KB', 'MB', 'GB']
    const idx = Math.floor(Math.log(bytes) / Math.log(1024))
    return `${(bytes / Math.pow(1024, idx)).toFixed(1)} ${units[idx]}`
}

function getDisplayStatus(inspection: InspectionRecord): {
    label: 'Processing' | 'Completed' | 'Action Required'
    category: Exclude<StatusCategory, 'all'>
    badgeClass: string
} {
    if (
        inspection.reviewStatus === 'Changes Requested' ||
        inspection.status === 'Draft' ||
        inspection.status === 'Scheduled'
    ) {
        return {
            label: 'Action Required',
            category: 'action_required',
            badgeClass: 'bg-amber-100 text-amber-800 border border-amber-200',
        }
    }
    if (inspection.status === 'Completed') {
        return {
            label: 'Completed',
            category: 'completed',
            badgeClass: 'bg-emerald-100 text-emerald-700 border border-emerald-200',
        }
    }
    return {
        label: 'Processing',
        category: 'processing',
        badgeClass: 'bg-sky-100 text-sky-700 border border-sky-200',
    }
}

function formatInspectionCode(id: string, index: number): string {
    if (/^INS-\d+/i.test(id)) return id
    return `INS-${1048 - index}`
}

function SiteSceneBanner({ siteName }: { siteName: string }) {
    return (
        <div className="relative h-28 w-full overflow-hidden rounded-xl border border-slate-200 bg-gradient-to-b from-sky-200 via-sky-100 to-amber-50">
            <svg
                viewBox="0 0 360 120"
                className="h-full w-full object-cover"
                aria-hidden="true"
            >
                <defs>
                    <linearGradient id="skyGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#7dd3fc" />
                        <stop offset="100%" stopColor="#e0f2fe" />
                    </linearGradient>
                </defs>
                <rect width="360" height="120" fill="url(#skyGrad)" />
                {/* Distant clouds */}
                <ellipse cx="65" cy="26" rx="28" ry="10" fill="#ffffff" fillOpacity="0.7" />
                <ellipse cx="290" cy="22" rx="34" ry="11" fill="#ffffff" fillOpacity="0.65" />
                {/* Tower Crane */}
                <rect x="235" y="16" width="8" height="82" fill="#f59e0b" />
                <rect x="155" y="20" width="125" height="6" fill="#d97706" />
                <line x1="239" y1="12" x2="165" y2="22" stroke="#b45309" strokeWidth="1.5" />
                <line x1="239" y1="12" x2="275" y2="22" stroke="#b45309" strokeWidth="1.5" />
                <line x1="185" y1="26" x2="185" y2="54" stroke="#64748b" strokeWidth="1.5" />
                <rect x="179" y="54" width="12" height="8" rx="1" fill="#334155" />
                {/* Site Structure / Facility */}
                <rect x="38" y="64" width="145" height="44" rx="2" fill="#cbd5e1" />
                <rect x="44" y="50" width="133" height="14" fill="#94a3b8" />
                <rect x="52" y="72" width="18" height="20" fill="#475569" />
                <rect x="78" y="72" width="18" height="20" fill="#475569" />
                <rect x="104" y="72" width="18" height="20" fill="#475569" />
                <rect x="130" y="72" width="18" height="20" fill="#475569" />
                <rect x="195" y="78" width="90" height="30" rx="2" fill="#64748b" />
                {/* Ground */}
                <rect x="0" y="104" width="360" height="16" fill="#334155" />
                <rect x="0" y="102" width="360" height="4" fill="#10b981" />
            </svg>
            <div className="absolute bottom-2 left-2.5 inline-flex items-center gap-1.5 rounded-full bg-slate-900/75 px-2.5 py-0.5 text-[10px] font-semibold text-white backdrop-blur-sm">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                {siteName}
            </div>
        </div>
    )
}

export default function EmployeeDashboard({
    currentUser,
    inspections,
    onNavigate,
    onCreateInspection,
}: Props) {
    const [liveSites, setLiveSites] = useState<DemoSite[]>([])
    const permittedSiteIds = useMemo(
        () => getPermittedSiteIds(currentUser),
        [currentUser],
    )
    const [selectedSiteId, setSelectedSiteId] = useState<string>(
        () => getPermittedSiteIds(currentUser)[0] ?? '',
    )
    const [remarks, setRemarks] = useState('')
    const [queuedFiles, setQueuedFiles] = useState<QueuedFile[]>([])
    const [isDragOver, setIsDragOver] = useState(false)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [uploadMessage, setUploadMessage] = useState('')
    const [uploadError, setUploadError] = useState('')
    const [statusFilter, setStatusFilter] = useState<StatusCategory>('all')
    const [selectedInspection, setSelectedInspection] =
        useState<InspectionRecord | null>(null)
    const [chatOpenSignal, setChatOpenSignal] = useState(0)
    const [chatInitialPrompt, setChatInitialPrompt] = useState('')
    const [notifications, setNotifications] = useState<BackendNotification[]>([])
    const [sitesError, setSitesError] = useState<ClassifiedApiError | null>(null)
    const { mode: uiStateMode, resetMode } = useUiState()

    const genericFileInputRef = useRef<HTMLInputElement>(null)
    const imageFileInputRef = useRef<HTMLInputElement>(null)
    const videoFileInputRef = useRef<HTMLInputElement>(null)
    const pdfFileInputRef = useRef<HTMLInputElement>(null)

    const fetchSites = () => {
        if (!getStoredAccessToken()) {
            setSitesError(null)
            return
        }
        setSitesError(null)
        getSitesApi()
            .then(sites => {
                if (Array.isArray(sites) && sites.length > 0) {
                    setLiveSites(
                        sites.map((s: any) => ({
                            id: s.id,
                            name: s.name,
                            region: s.region || s.location || 'North Zone',
                            type: s.type,
                            location: s.location,
                            active: s.active !== false,
                        })),
                    )
                }
            })
            .catch(err => {
                setSitesError(
                    classifyApiError(
                        err,
                        'Site service temporarily unavailable; showing cached site info.',
                    ),
                )
            })
    }

    useEffect(() => {
        fetchSites()
    }, [])

    const availableSites = useMemo(() => {
        const source = liveSites.length > 0 ? liveSites : DEMO_SITES
        return source.filter(site => permittedSiteIds.includes(site.id))
    }, [liveSites, permittedSiteIds])

    useEffect(() => {
        if (
            availableSites.length > 0 &&
            !availableSites.some(s => s.id === selectedSiteId)
        ) {
            setSelectedSiteId(availableSites[0].id)
        } else if (availableSites.length === 0 && selectedSiteId) {
            setSelectedSiteId('')
        }
    }, [availableSites, selectedSiteId])

    const assignedSite = useMemo(() => {
        return (
            availableSites.find(s => s.id === currentUser.siteId) ||
            availableSites[0] || {
                id: '',
                name: 'No assigned site',
                region: 'No assigned site',
            }
        )
    }, [availableSites, currentUser.siteId])

    useEffect(() => {
        if (!getStoredAccessToken()) return
        let cancelled = false
        const fetchNotifs = () => {
            getNotificationsApi(10)
                .then(data => {
                    if (!cancelled && Array.isArray(data?.items)) {
                        setNotifications(data.items)
                    }
                })
                .catch(() => {})
        }
        fetchNotifs()
        window.addEventListener('sitesense-notifications-refresh', fetchNotifs)
        return () => {
            cancelled = true
            window.removeEventListener('sitesense-notifications-refresh', fetchNotifs)
        }
    }, [currentUser.id])

    const myInspections = useMemo(() => {
        if (inspections.length === 0) return []
        const mine = inspections.filter(
            item => item.assignedToUserId === currentUser.id,
        )
        return [...mine].sort(
            (a, b) =>
                new Date(b.submittedAt || b.createdAt).getTime() -
                new Date(a.submittedAt || a.createdAt).getTime(),
        )
    }, [inspections, currentUser.id])

    const counts = useMemo(() => {
        let processing = 0
        let completed = 0
        let actionRequired = 0
        for (const item of myInspections) {
            const st = getDisplayStatus(item)
            if (st.category === 'processing') processing += 1
            else if (st.category === 'completed') completed += 1
            else actionRequired += 1
        }
        return {
            total: myInspections.length,
            processing,
            completed,
            actionRequired,
        }
    }, [myInspections])

    const filteredInspections = useMemo(() => {
        if (statusFilter === 'all') return myInspections
        return myInspections.filter(
            item => getDisplayStatus(item).category === statusFilter,
        )
    }, [myInspections, statusFilter])

    const compliancePercent = useMemo(() => {
        if (myInspections.length === 0) return 94
        const passedOrDone = myInspections.filter(
            item =>
                item.status === 'Completed' &&
                item.reviewStatus !== 'Changes Requested',
        ).length
        return Math.max(82, Math.min(99, Math.round((passedOrDone / myInspections.length) * 100) || 94))
    }, [myInspections])

    const latestInspectionDate = useMemo(() => {
        const latest = myInspections[0]
        return formatSiteDate(latest?.submittedAt || latest?.createdAt)
    }, [myInspections])

    function resolveSiteLabel(record: InspectionRecord): string {
        if (record.siteName) return record.siteName
        return (
            availableSites.find(s => s.id === record.siteId)?.name ||
            getDemoSite(record.siteId)?.name ||
            record.siteId
        )
    }

    function addFiles(fileList: FileList | null) {
        if (!fileList || fileList.length === 0) return
        setUploadError('')
        setUploadMessage('')

        const next: QueuedFile[] = Array.from(fileList).map(file => {
            const lower = file.name.toLowerCase()
            const kind: QueuedFile['kind'] =
                file.type.startsWith('image/') ||
                    /\.(jpe?g|png|webp|bmp|tiff)$/i.test(lower)
                    ? 'image'
                    : file.type.startsWith('video/') ||
                        /\.(mp4|mov|avi|webm|mkv)$/i.test(lower)
                        ? 'video'
                        : file.type === 'application/pdf' || lower.endsWith('.pdf')
                            ? 'pdf'
                            : 'other'
            return {
                id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
                file,
                name: file.name,
                kind,
                sizeLabel: formatBytes(file.size),
            }
        })

        setQueuedFiles(prev => [...prev, ...next].slice(0, 6))
    }

    async function handleQuickNewInspection() {
        if (queuedFiles.length === 0) {
            onNavigate('Upload')
            return
        }

        setIsSubmitting(true)
        setUploadError('')
        setUploadMessage('')

        const chosenSite = availableSites.find(s => s.id === selectedSiteId)
        if (!chosenSite) {
            setUploadError('No assigned site is available for this inspection.')
            return
        }
        const files = queuedFiles.map(q => q.file)
        let createdId = `INS-${Math.floor(1050 + Math.random() * 900)}`

        try {
            const isUuid =
                /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
                    chosenSite.id,
                )

            if (isUuid && getStoredAccessToken()) {
                try {
                    const created = await createInspectionApi(
                        chosenSite.id,
                        remarks || 'Field supervisor quick media inspection',
                    )
                    if (!created?.id) {
                        throw new Error('Failed to create inspection on the server.')
                    }
                    createdId = created.id
                    await batchUploadMediaApi(created.id, files)
                } catch (err: any) {
                    setUploadError(
                        err?.message || 'Failed to upload inspection to the server.',
                    )
                    return
                }
            }

            const nowIso = new Date().toISOString()
            const newRecord: InspectionRecord = {
                id: createdId,
                title: remarks.trim() || `Field Media Inspection (${files.length} file${files.length > 1 ? 's' : ''})`,
                description:
                    remarks.trim() ||
                    `Submitted by ${currentUser.name} via Field Supervisor Dashboard`,
                type: 'Safety',
                templateId: 'TPL-SAFETY-001',
                siteId: chosenSite.id,
                siteName: chosenSite.name,
                zone: chosenSite.region || 'Zone A',
                status: 'In Progress',
                assignedToUserId: currentUser.id,
                assignedByUserId: currentUser.supervisorId || currentUser.id,
                createdAt: nowIso,
                scheduledAt: nowIso,
                submittedAt: nowIso,
                dueDate: nowIso.slice(0, 10),
                answers: [],
                observations: [],
                findingIds: [],
                evidenceIds: [],
                reviewStatus: 'Pending',
            }

            onCreateInspection?.(newRecord)
            setQueuedFiles([])
            setRemarks('')
            setUploadMessage(
                `Uploaded ${files.length} file(s) for ${chosenSite.name}. AI processing started.`,
            )
        } catch (err: any) {
            setUploadError(err?.message || 'Unable to start inspection upload.')
        } finally {
            setIsSubmitting(false)
        }
    }

    function openChatWithPrompt(prompt: string) {
        setChatInitialPrompt(prompt)
        setChatOpenSignal(prev => prev + 1)
    }

    const kpiCards: Array<{
        key: Exclude<StatusCategory, 'all'> | 'all'
        title: string
        value: number
        icon: typeof ClipboardList
        iconBg: string
        iconColor: string
        activeBorder: string
    }> = [
            {
                key: 'all',
                title: 'My Inspections',
                value: counts.total,
                icon: ClipboardList,
                iconBg: 'bg-blue-50 border border-blue-100',
                iconColor: 'text-blue-600',
                activeBorder: 'ring-2 ring-blue-500/40 border-blue-400',
            },
            {
                key: 'processing',
                title: 'Processing',
                value: counts.processing,
                icon: UploadCloud,
                iconBg: 'bg-sky-50 border border-sky-100',
                iconColor: 'text-sky-600',
                activeBorder: 'ring-2 ring-sky-500/40 border-sky-400',
            },
            {
                key: 'completed',
                title: 'Completed',
                value: counts.completed,
                icon: CheckCircle2,
                iconBg: 'bg-emerald-50 border border-emerald-100',
                iconColor: 'text-emerald-600',
                activeBorder: 'ring-2 ring-emerald-500/40 border-emerald-400',
            },
            {
                key: 'action_required',
                title: 'Action Required',
                value: counts.actionRequired,
                icon: AlertTriangle,
                iconBg: 'bg-amber-50 border border-amber-100',
                iconColor: 'text-amber-500',
                activeBorder: 'ring-2 ring-amber-500/40 border-amber-400',
            },
        ]

    const uploadSteps = [
        {
            step: 1,
            title: 'Select Site',
            description: 'Choose the construction site',
        },
        {
            step: 2,
            title: 'Upload Media',
            description: 'Images / Videos / Documents',
        },
        {
            step: 3,
            title: 'Add Details',
            description: 'Inspection type, remarks (optional)',
        },
        {
            step: 4,
            title: 'Submit',
            description: 'Start AI processing',
        },
    ]

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-5 pb-16">
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Processing uploaded media & inspection findings...'
                            : uiStateMode === 'empty'
                              ? 'No field inspections submitted yet'
                              : uiStateMode === 'no_results'
                                ? 'No inspections match selected status filter'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Field submission service unavailable'
                                  : 'Site upload permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Clear filter'
                            : uiStateMode === 'service_unavailable'
                              ? 'Retry'
                              : 'Return to live view'
                    }
                    onAction={() => {
                        setStatusFilter('all')
                        resetMode()
                        if (uiStateMode === 'service_unavailable') fetchSites()
                    }}
                />
            </div>
        )
    }

    // Recent Inspections: table on desktop; the same rows restyle into
    // stacked cards below lg (mobile: no horizontal dragging, all fields
    // visible in the card, labelled via data-label).
    const mobileLabel =
        'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

    return (
        <div className="space-y-5 pb-16">
            {sitesError && (
                <ScreenState
                    kind={sitesError.kind}
                    compact
                    title={
                        sitesError.kind === 'permission_denied'
                            ? 'Site list permission denied'
                            : 'Site directory temporarily unavailable'
                    }
                    description={sitesError.message}
                    actionLabel={sitesError.kind === 'service_unavailable' ? 'Retry' : undefined}
                    onAction={sitesError.kind === 'service_unavailable' ? fetchSites : undefined}
                />
            )}
            {(notifications.some(n => !n.is_read) || counts.actionRequired > 0) && (
                <section
                    aria-label="Assigned Inspection Notifications"
                    className="rounded-2xl border border-blue-200 bg-blue-50/80 px-5 py-4 shadow-xs"
                >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="space-y-1">
                            <p className="text-xs font-bold uppercase tracking-wider text-blue-700">
                                Assigned Inspection Alerts
                            </p>
                            {notifications.filter(n => !n.is_read).slice(0, 2).map(n => (
                                <div key={n.id} className="flex flex-wrap items-center gap-2 text-xs text-slate-800">
                                    <span className="font-semibold">{n.title}:</span>
                                    <span>{n.message}</span>
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setNotifications(prev =>
                                                prev.map(it => (it.id === n.id ? { ...it, is_read: true, status: 'read' } : it)),
                                            )
                                            void markNotificationReadApi(n.id).catch(() => {})
                                        }}
                                        className="font-semibold text-blue-700 underline"
                                    >
                                        Dismiss
                                    </button>
                                </div>
                            ))}
                            {notifications.every(n => n.is_read) && counts.actionRequired > 0 && (
                                <p className="text-xs font-medium text-slate-700">
                                    You have {counts.actionRequired} active assigned inspection task(s) awaiting your submission.
                                </p>
                            )}
                        </div>
                        <div className="flex items-center gap-2">
                            <button
                                type="button"
                                onClick={() => onNavigate('My Tasks')}
                                className="rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-blue-700"
                            >
                                Perform Task
                            </button>
                            <button
                                type="button"
                                onClick={() => onNavigate('Inspections')}
                                className="rounded-lg border border-blue-200 bg-white px-3.5 py-2 text-xs font-semibold text-blue-700 transition hover:bg-blue-50"
                            >
                                My Inspections
                            </button>
                        </div>
                    </div>
                </section>
            )}
            {/* 1. 4-Card KPI Matrix */}
            <section
                aria-label="Field Supervisor Inspection Metrics"
                className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4"
            >
                {kpiCards.map(card => {
                    const Icon = card.icon
                    const isActive = statusFilter === card.key && card.key !== 'all'
                    return (
                        <button
                            key={card.title}
                            type="button"
                            onClick={() =>
                                setStatusFilter(prev =>
                                    prev === card.key ? 'all' : card.key,
                                )
                            }
                            className={`flex items-center gap-4 rounded-2xl border bg-white p-5 text-left shadow-xs transition hover:-translate-y-0.5 hover:shadow-md ${isActive
                                    ? card.activeBorder
                                    : 'border-slate-200/80'
                                }`}
                        >
                            <div
                                className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${card.iconBg} ${card.iconColor}`}
                            >
                                <Icon size={24} />
                            </div>
                            <div className="min-w-0">
                                <p className="text-3xl font-extrabold leading-none tracking-tight text-slate-900">
                                    <NumberOdometer value={card.value} />
                                </p>
                                <p className="mt-1.5 text-sm font-medium text-slate-600">
                                    {card.title}
                                </p>
                            </div>
                        </button>
                    )
                })}
            </section>

            {/* 2. Middle Grid: Start New Inspection + Upload Steps */}
            <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
                {/* Left: Start New Inspection */}
                <div className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs lg:col-span-7">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <h2 className="text-lg font-bold text-slate-900">
                            Start New Inspection
                        </h2>
                        <select
                            aria-label="Select inspection site"
                            value={selectedSiteId}
                            onChange={e => setSelectedSiteId(e.target.value)}
                            className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 outline-none focus:border-indigo-400"
                        >
                            {availableSites.map(site => (
                                <option key={site.id} value={site.id}>
                                    {site.name}
                                </option>
                            ))}
                        </select>
                    </div>
                    {availableSites.length === 0 && (
                        <p className="mt-2 text-xs font-medium text-red-600">
                            No assigned site available. Contact your supervisor.
                        </p>
                    )}

                    {/* Hidden File Pickers */}
                    <input
                        ref={genericFileInputRef}
                        type="file"
                        multiple
                        accept="image/*,video/*,application/pdf,.xlsx,.xls,.csv"
                        className="hidden"
                        onChange={e => {
                            addFiles(e.target.files)
                            e.currentTarget.value = ''
                        }}
                    />
                    <input
                        ref={imageFileInputRef}
                        type="file"
                        multiple
                        accept="image/*"
                        className="hidden"
                        onChange={e => {
                            addFiles(e.target.files)
                            e.currentTarget.value = ''
                        }}
                    />
                    <input
                        ref={videoFileInputRef}
                        type="file"
                        multiple
                        accept="video/*"
                        className="hidden"
                        onChange={e => {
                            addFiles(e.target.files)
                            e.currentTarget.value = ''
                        }}
                    />
                    <input
                        ref={pdfFileInputRef}
                        type="file"
                        multiple
                        accept="application/pdf,.pdf"
                        className="hidden"
                        onChange={e => {
                            addFiles(e.target.files)
                            e.currentTarget.value = ''
                        }}
                    />

                    {/* Drag & Drop Dropzone */}
                    <div
                        onDragOver={e => {
                            e.preventDefault()
                            setIsDragOver(true)
                        }}
                        onDragLeave={() => setIsDragOver(false)}
                        onDrop={e => {
                            e.preventDefault()
                            setIsDragOver(false)
                            addFiles(e.dataTransfer.files)
                        }}
                        onClick={() => genericFileInputRef.current?.click()}
                        role="button"
                        tabIndex={0}
                        onKeyDown={e => {
                            if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault()
                                genericFileInputRef.current?.click()
                            }
                        }}
                        className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition ${isDragOver
                                ? 'border-indigo-500 bg-indigo-50/70'
                                : 'border-indigo-200 bg-slate-50/70 hover:border-indigo-400 hover:bg-indigo-50/30'
                            }`}
                    >
                        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
                            <UploadCloud size={26} />
                        </div>
                        <p className="mt-3 text-sm font-semibold text-slate-800">
                            Drag &amp; Drop files or{' '}
                            <span className="text-indigo-600 underline decoration-indigo-300 underline-offset-2">
                                Click to Upload
                            </span>
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                            Supports: Images (JPG, PNG), Videos (MP4, MOV), Documents (PDF)
                        </p>
                    </div>

                    {/* Queued Files & Optional Remarks */}
                    {queuedFiles.length > 0 && (
                        <div className="mt-3 space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                            <div className="flex flex-wrap gap-2">
                                {queuedFiles.map(item => (
                                    <span
                                        key={item.id}
                                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700"
                                    >
                                        <span className="max-w-[160px] truncate">
                                            {item.name}
                                        </span>
                                        <span className="text-[10px] text-slate-400">
                                            ({item.sizeLabel})
                                        </span>
                                        <button
                                            type="button"
                                            aria-label={`Remove ${item.name}`}
                                            onClick={e => {
                                                e.stopPropagation()
                                                setQueuedFiles(prev =>
                                                    prev.filter(x => x.id !== item.id),
                                                )
                                            }}
                                            className="text-slate-400 hover:text-red-500"
                                        >
                                            <X size={13} />
                                        </button>
                                    </span>
                                ))}
                            </div>

                            <input
                                type="text"
                                value={remarks}
                                onChange={e => setRemarks(e.target.value)}
                                placeholder="Add inspection title or remarks (optional)..."
                                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-indigo-400"
                            />
                        </div>
                    )}

                    {uploadMessage && (
                        <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-800">
                            {uploadMessage}
                        </div>
                    )}
                    {uploadError && (
                        <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                            {uploadError}
                        </div>
                    )}

                    {/* Modality Shortcut Pills */}
                    <div className="mt-5 flex items-center justify-center gap-8 sm:gap-12">
                        <button
                            type="button"
                            onClick={() => imageFileInputRef.current?.click()}
                            className="group flex flex-col items-center gap-1.5 text-xs font-medium text-slate-700 transition hover:text-emerald-700"
                        >
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-600 transition group-hover:scale-105">
                                <ImageIcon size={19} />
                            </span>
                            Image
                        </button>

                        <button
                            type="button"
                            onClick={() => videoFileInputRef.current?.click()}
                            className="group flex flex-col items-center gap-1.5 text-xs font-medium text-slate-700 transition hover:text-blue-700"
                        >
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-blue-200 bg-blue-50 text-blue-600 transition group-hover:scale-105">
                                <Video size={19} />
                            </span>
                            Video
                        </button>

                        <button
                            type="button"
                            onClick={() => pdfFileInputRef.current?.click()}
                            className="group flex flex-col items-center gap-1.5 text-xs font-medium text-slate-700 transition hover:text-red-700"
                        >
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-red-200 bg-red-50 text-red-600 transition group-hover:scale-105">
                                <FileText size={19} />
                            </span>
                            PDF
                        </button>
                    </div>

                    {/* Primary CTA Button */}
                    <button
                        type="button"
                        disabled={isSubmitting || availableSites.length === 0}
                        onClick={() => void handleQuickNewInspection()}
                        className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-blue-600 px-5 py-3 text-sm font-semibold text-white shadow-md shadow-indigo-500/20 transition hover:from-indigo-700 hover:to-blue-700 active:scale-[0.99] disabled:opacity-60"
                    >
                        {isSubmitting ? (
                            <>
                                <Loader2 size={17} className="animate-spin" />
                                Submitting Inspection...
                            </>
                        ) : queuedFiles.length > 0 ? (
                            <>
                                <UploadCloud size={17} />
                                Submit {queuedFiles.length} File{queuedFiles.length > 1 ? 's' : ''} for AI Processing
                            </>
                        ) : (
                            <>
                                <Plus size={17} />
                                New Inspection
                            </>
                        )}
                    </button>
                </div>

                {/* Right: Upload Steps */}
                <div className="flex flex-col justify-between rounded-2xl border border-slate-200/80 bg-white p-6 shadow-xs lg:col-span-5">
                    <div>
                        <h2 className="text-lg font-bold text-slate-900">
                            Upload Steps
                        </h2>

                        <ol className="mt-5 space-y-4">
                            {uploadSteps.map(item => (
                                <li key={item.step} className="flex items-start gap-3.5">
                                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-xs font-bold text-white shadow-xs">
                                        {item.step}
                                    </span>
                                    <div className="min-w-0">
                                        <p className="text-sm font-bold text-slate-900 leading-tight">
                                            {item.title}
                                        </p>
                                        <p className="mt-0.5 text-xs text-slate-500">
                                            {item.description}
                                        </p>
                                    </div>
                                </li>
                            ))}
                        </ol>
                    </div>

                    {/* AI Agent Chatbot Integration Banner */}
                    <div className="mt-6 rounded-xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/70 p-3.5">
                        <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2.5 min-w-0">
                                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-600 text-white">
                                    <Bot size={17} />
                                </span>
                                <div className="min-w-0">
                                    <p className="truncate text-xs font-bold text-emerald-950">
                                        SiteSense AI Operations Agent
                                    </p>
                                    <p className="truncate text-[11px] text-emerald-800/80">
                                        Ask policy rules or verify site media
                                    </p>
                                </div>
                            </div>
                            <button
                                type="button"
                                onClick={() => onNavigate('Intelligence Chat')}
                                className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-700"
                            >
                                <Sparkles size={12} />
                                Open Chat
                            </button>
                        </div>
                    </div>
                </div>
            </section>

            {/* 3. Bottom Grid: Recent Inspections + Site Quick Info */}
            <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
                {/* Left: Recent Inspections Table */}
                <div className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs lg:col-span-8">
                    <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
                        <div className="flex items-center gap-3">
                            <h2 className="text-lg font-bold text-slate-900">
                                Recent Inspections
                            </h2>
                            {statusFilter !== 'all' && (
                                <button
                                    type="button"
                                    onClick={() => setStatusFilter('all')}
                                    className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-200"
                                >
                                    Filtered
                                    <X size={11} />
                                </button>
                            )}
                        </div>

                        <button
                            type="button"
                            onClick={() => onNavigate('Inspections')}
                            className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-700"
                        >
                            View All
                            <ArrowRight size={14} />
                        </button>
                    </div>

                    <div className="overflow-x-auto max-lg:overflow-x-visible">
                        <table className="w-full min-w-[560px] text-left text-sm max-lg:block max-lg:min-w-0">
                            <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold text-slate-500 max-lg:hidden">
                                <tr>
                                    <th className="px-6 py-3">Inspection ID</th>
                                    <th className="px-4 py-3">Site</th>
                                    <th className="px-4 py-3">Uploaded On</th>
                                    <th className="px-4 py-3">Status</th>
                                    <th className="px-6 py-3 text-right">Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                                {filteredInspections.length === 0 ? (
                                    <tr className="max-lg:block">
                                        <td colSpan={5} className="p-4 max-lg:p-0">
                                            <ScreenState
                                                kind={myInspections.length === 0 ? 'empty' : 'no_results'}
                                                compact
                                                title={
                                                    myInspections.length === 0
                                                        ? 'No field inspections submitted yet'
                                                        : 'No inspections match the selected status filter'
                                                }
                                                actionLabel={
                                                    statusFilter !== 'all' ? 'Clear filter' : undefined
                                                }
                                                onAction={
                                                    statusFilter !== 'all'
                                                        ? () => setStatusFilter('all')
                                                        : undefined
                                                }
                                            />
                                        </td>
                                    </tr>
                                ) : (
                                    filteredInspections.slice(0, 5).map((item, idx) => {
                                        const st = getDisplayStatus(item)
                                        const code = formatInspectionCode(item.id, idx)
                                        return (
                                            <tr
                                                key={item.id}
                                                className="transition hover:bg-slate-50/70 max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs"
                                            >
                                                <td
                                                    data-label="Inspection ID"
                                                    className={`px-6 py-3.5 font-semibold text-slate-900 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                                                >
                                                    {code}
                                                </td>
                                                <td
                                                    data-label="Site"
                                                    className={`px-4 py-3.5 text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-words ${mobileLabel}`}
                                                >
                                                    {resolveSiteLabel(item)}
                                                </td>
                                                <td
                                                    data-label="Uploaded On"
                                                    className={`px-4 py-3.5 text-slate-500 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                                                >
                                                    {formatShortDateTime(
                                                        item.submittedAt ||
                                                        item.scheduledAt ||
                                                        item.createdAt,
                                                    )}
                                                </td>
                                                <td
                                                    data-label="Status"
                                                    className={`px-4 py-3.5 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                                                >
                                                    <span
                                                        className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ${st.badgeClass}`}
                                                    >
                                                        {st.label}
                                                    </span>
                                                </td>
                                                <td className="px-6 py-3.5 text-right max-lg:block max-lg:px-0 max-lg:pt-2 max-lg:text-left">
                                                    <button
                                                        type="button"
                                                        onClick={() =>
                                                            setSelectedInspection(item)
                                                        }
                                                        className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 max-lg:inline-flex max-lg:items-center max-lg:rounded-lg max-lg:border max-lg:border-indigo-200 max-lg:bg-white max-lg:px-3.5 max-lg:py-2 max-lg:shadow-xs"
                                                    >
                                                        View
                                                    </button>
                                                </td>
                                            </tr>
                                        )
                                    })
                                )}
                            </tbody>
                        </table>
                    </div>
                </div>

                {/* Right: Site Quick Info */}
                <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs lg:col-span-4">
                    <h2 className="text-lg font-bold text-slate-900">
                        Site Quick Info
                    </h2>

                    <div className="mt-3">
                        <SiteSceneBanner siteName={assignedSite.name} />
                    </div>

                    <div className="mt-4 space-y-1.5">
                        <h3 className="text-base font-bold text-slate-900">
                            {assignedSite.name}
                        </h3>
                        <p className="flex items-center gap-1.5 text-xs text-slate-500">
                            <MapPin size={13} className="text-slate-400" />
                            {assignedSite.region || 'North Zone'}
                        </p>
                    </div>

                    <div className="mt-4 space-y-2 border-t border-slate-100 pt-3.5 text-xs">
                        <div className="flex items-center justify-between text-slate-600">
                            <span>Last Inspection:</span>
                            <span className="font-semibold text-slate-900">
                                {latestInspectionDate}
                            </span>
                        </div>
                        <div className="flex items-center justify-between text-slate-600">
                            <span>Compliance:</span>
                            <span className="inline-flex items-center gap-1.5 font-bold text-slate-900">
                                <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />
                                {compliancePercent}%
                            </span>
                        </div>
                    </div>

                    <div className="mt-4 flex gap-2">
                        <button
                            type="button"
                            onClick={() =>
                                openChatWithPrompt(
                                    `Summarize active safety rules and compliance status for ${assignedSite.name}.`,
                                )
                            }
                            className="flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 transition hover:bg-emerald-100"
                        >
                            <Bot size={14} />
                            Ask AI About Site
                        </button>
                        <button
                            type="button"
                            onClick={() => onNavigate('Policies & Knowledge')}
                            className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                        >
                            Guidelines
                        </button>
                    </div>
                </div>
            </section>

            {/* Inspection Quick View Modal */}
            {selectedInspection && (
                <div
                    role="dialog"
                    aria-modal="true"
                    aria-label="Inspection details"
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4 backdrop-blur-xs"
                >
                    <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
                        <div className="flex items-start justify-between gap-3">
                            <div>
                                <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">
                                    {selectedInspection.id}
                                </span>
                                <h3 className="mt-2 text-lg font-bold text-slate-900">
                                    {selectedInspection.title}
                                </h3>
                                <p className="mt-1 text-xs text-slate-500">
                                    {resolveSiteLabel(selectedInspection)} ·{' '}
                                    {selectedInspection.zone}
                                </p>
                            </div>
                            <button
                                type="button"
                                aria-label="Close inspection preview"
                                onClick={() => setSelectedInspection(null)}
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                            >
                                <X size={18} />
                            </button>
                        </div>

                        <p className="mt-4 rounded-xl border border-slate-100 bg-slate-50 p-3.5 text-xs leading-relaxed text-slate-700">
                            {selectedInspection.description}
                        </p>

                        <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
                            <div className="rounded-xl border border-slate-100 p-3">
                                <span className="text-slate-400">Status</span>
                                <p className="mt-1 font-bold text-slate-900">
                                    {getDisplayStatus(selectedInspection).label}
                                </p>
                            </div>
                            <div className="rounded-xl border border-slate-100 p-3">
                                <span className="text-slate-400">Uploaded On</span>
                                <p className="mt-1 font-bold text-slate-900">
                                    {formatShortDateTime(
                                        selectedInspection.submittedAt ||
                                        selectedInspection.createdAt,
                                    )}
                                </p>
                            </div>
                        </div>

                        <div className="mt-5 flex flex-wrap justify-end gap-2">
                            <button
                                type="button"
                                onClick={() => {
                                    const insp = selectedInspection
                                    setSelectedInspection(null)
                                    openChatWithPrompt(
                                        `Help me review inspection ${insp.id} (${insp.title}) at ${resolveSiteLabel(insp)}.`,
                                    )
                                }}
                                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                            >
                                <Bot size={14} />
                                Ask AI Agent
                            </button>
                            <button
                                type="button"
                                onClick={() => {
                                    setSelectedInspection(null)
                                    onNavigate('Inspections')
                                }}
                                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                            >
                                Open Full Inspection
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* Floating AI Agent Intelligent Chatbot */}
            <FieldAgentChatWidget
                currentUser={currentUser}
                siteName={assignedSite.name}
                onOpenFullChat={() => onNavigate('Intelligence Chat')}
                externalOpenSignal={chatOpenSignal}
                initialPrompt={chatInitialPrompt}
            />
        </div>
    )
}
