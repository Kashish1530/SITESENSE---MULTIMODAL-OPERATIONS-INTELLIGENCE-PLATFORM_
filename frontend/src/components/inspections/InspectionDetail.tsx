import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
    CheckCircle2,
    Download,
    Eye,
    FileSearch,
    FileText,
    Image as ImageIcon,
    LoaderCircle,
    ScanSearch,
    ShieldAlert,
    Sparkles,
    Upload,
} from 'lucide-react'
import {
    API_BASE_URL,
    batchUploadMediaApi,
    completeInspectionApi,
    generateReportApi,
    getInspectionDetailApi,
    getReportsApi,
    getStoredAccessToken,
    getStoredAuthUser,
    runInspectionDetectionApi,
    submitInspectionTaskApi,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'
import { INSPECTION_TEMPLATES } from '../../data/inspectionData'
import { DEMO_SITES, type DemoUser } from '../../data/users'
import type {
    CorrectiveAction,
    InspectionDetectionItem,
    InspectionEvidence,
    InspectionExtractionItem,
    InspectionFinding,
    InspectionRecord,
    InspectionReportData,
} from '../../inspections/types'
import ImageLightboxModal, { type LightboxImage } from '../common/ImageLightboxModal'
import DetectionReportPage from '../detections/DetectionReportPage'

type Props = {
    inspection: InspectionRecord
    users: DemoUser[]
    evidence: InspectionEvidence[]
    findings: InspectionFinding[]
    correctiveActions: CorrectiveAction[]
    detections?: InspectionDetectionItem[]
    extractions?: InspectionExtractionItem[]
    report?: InspectionReportData | null
    onBack: () => void
    onInspectionUpdated?: () => void
    onOpenReport?: (inspectionId: string) => void
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function formatDate(value?: string) {
    return formatStandardDateTime(value)
}

function getUserName(users: DemoUser[], userId?: string) {
    if (!userId) return '—'
    return users.find(user => user.id === userId)?.name ?? 'Unknown user'
}

function resolveApiMediaUrl(path?: string | null): string {
    if (!path) return ''
    if (
        path.startsWith('http://') ||
        path.startsWith('https://') ||
        path.startsWith('blob:') ||
        path.startsWith('data:')
    ) {
        return path
    }
    const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
    return `${base}${path.startsWith('/') ? '' : '/'}${path}`
}

interface AuthenticatedMediaState {
    src: string
    isLoading: boolean
    error: string | null
}

function useAuthenticatedMediaSrc(rawUrl?: string | null): AuthenticatedMediaState {
    const isDirectUrl = Boolean(
        rawUrl &&
            (rawUrl.startsWith('data:') ||
                rawUrl.startsWith('blob:') ||
                !rawUrl.includes('/api/v1/')),
    )
    const token = getStoredAccessToken()
    const needsAuthFetch = Boolean(rawUrl && !isDirectUrl && token)

    const [state, setState] = useState<AuthenticatedMediaState>(() => ({
        src: !rawUrl ? '' : needsAuthFetch ? '' : resolveApiMediaUrl(rawUrl),
        isLoading: needsAuthFetch,
        error: null,
    }))

    useEffect(() => {
        if (!rawUrl) {
            setState({ src: '', isLoading: false, error: null })
            return
        }
        if (
            rawUrl.startsWith('data:') ||
            rawUrl.startsWith('blob:') ||
            !rawUrl.includes('/api/v1/')
        ) {
            setState({ src: resolveApiMediaUrl(rawUrl), isLoading: false, error: null })
            return
        }

        const fullUrl = resolveApiMediaUrl(rawUrl)
        const currentToken = getStoredAccessToken()
        if (!currentToken) {
            setState({ src: fullUrl, isLoading: false, error: null })
            return
        }

        let cancelled = false
        let objectUrl = ''
        setState({ src: '', isLoading: true, error: null })
        fetch(fullUrl, { headers: { Authorization: `Bearer ${currentToken}` } })
            .then(res => {
                if (!res.ok) {
                    throw new Error(`HTTP ${res.status}`)
                }
                return res.blob()
            })
            .then(blob => {
                if (cancelled) return
                if (!blob || blob.size === 0) {
                    setState({ src: '', isLoading: false, error: 'Empty media file returned' })
                    return
                }
                objectUrl = URL.createObjectURL(blob)
                setState({ src: objectUrl, isLoading: false, error: null })
            })
            .catch(() => {
                if (!cancelled) {
                    setState({
                        src: '',
                        isLoading: false,
                        error: 'Unable to load preview from backend storage',
                    })
                }
            })

        return () => {
            cancelled = true
            if (objectUrl) URL.revokeObjectURL(objectUrl)
        }
    }, [rawUrl])

    return state
}

type EvidenceMediaKind = 'image' | 'video' | 'document'

function getEvidenceMediaKind(
    item: Pick<InspectionEvidence, 'type' | 'mimeType' | 'fileName'>,
): EvidenceMediaKind {
    if (item.type === 'Video') return 'video'
    if (item.type === 'Document') return 'document'
    const mime = (item.mimeType || '').toLowerCase()
    if (mime.startsWith('video/')) return 'video'
    if (
        mime === 'application/pdf' ||
        mime.startsWith('application/msword') ||
        mime.includes('officedocument') ||
        mime === 'text/csv' ||
        mime.startsWith('text/')
    ) {
        return 'document'
    }
    const name = (item.fileName || '').toLowerCase()
    if (/\.(mp4|mov|avi|webm|mkv)$/i.test(name)) return 'video'
    if (/\.(pdf|doc|docx|xls|xlsx|csv|txt)$/i.test(name)) return 'document'
    return 'image'
}

function MediaPane({
    title,
    badge,
    rawUrl,
    filename,
    emptyLabel,
    mediaKind = 'image',
    onZoom,
}: {
    title: string
    badge: string
    rawUrl?: string | null
    filename: string
    emptyLabel: string
    mediaKind?: EvidenceMediaKind
    onZoom?: (url: string) => void
}) {
    const { src: resolvedSrc, isLoading, error: loadError } = useAuthenticatedMediaSrc(rawUrl)
    const [videoCodecError, setVideoCodecError] = useState(false)
    useEffect(() => {
        setVideoCodecError(false)
    }, [resolvedSrc])
    const isPdfDocument =
        mediaKind === 'document' && filename.toLowerCase().endsWith('.pdf')

    return (
        <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70">
            <div className="flex items-center justify-between border-b border-slate-200/80 bg-white px-3 py-2">
                <span className="text-xs font-semibold text-slate-700">{title}</span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">
                    {badge}
                </span>
            </div>
            <div className="relative flex min-h-[190px] items-center justify-center bg-slate-900/5 p-2">
                {resolvedSrc && !videoCodecError ? (
                    <>
                        {mediaKind === 'video' ? (
                            <video
                                key={resolvedSrc}
                                src={resolvedSrc}
                                controls
                                playsInline
                                preload="metadata"
                                onError={() => setVideoCodecError(true)}
                                aria-label={`Video: ${title} - ${filename}`}
                                className="max-h-56 w-full rounded-lg bg-black object-contain"
                            />
                        ) : mediaKind === 'document' && isPdfDocument ? (
                            <iframe
                                src={resolvedSrc}
                                title={`Document preview of ${filename}`}
                                className="h-56 w-full rounded-lg border-0 bg-white"
                            />
                        ) : mediaKind === 'document' ? (
                            <div className="flex flex-col items-center px-4 py-6 text-center text-xs text-slate-600">
                                <FileText size={28} className="mb-1.5 text-slate-400" />
                                <span className="max-w-full break-all font-medium text-slate-700">{filename}</span>
                                <a
                                    href={resolvedSrc}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                >
                                    Open document
                                </a>
                            </div>
                        ) : (
                            <img
                                src={resolvedSrc}
                                alt={`${title} - ${filename}`}
                                className="max-h-56 w-full rounded-lg object-contain"
                            />
                        )}
                        {onZoom && (
                            <button
                                type="button"
                                onClick={() => onZoom(resolvedSrc)}
                                className="absolute right-3 bottom-3 inline-flex items-center gap-1 rounded-lg bg-slate-900/80 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-slate-900"
                            >
                                <Eye size={12} />
                                Inspect
                            </button>
                        )}
                    </>
                ) : (
                    <div className="flex flex-col items-center px-4 py-6 text-center text-xs text-slate-500">
                        <ImageIcon size={24} className="mb-1.5 text-slate-400" />
                        {isLoading ? (
                            <span>Loading preview...</span>
                        ) : videoCodecError ? (
                            <div className="space-y-1.5">
                                <p className="font-medium text-amber-700">
                                    Video codec unsupported in browser player
                                </p>
                                {resolvedSrc && (
                                    <a
                                        href={resolvedSrc}
                                        download={filename}
                                        className="inline-block text-blue-600 hover:underline"
                                    >
                                        Download video file
                                    </a>
                                )}
                            </div>
                        ) : loadError ? (
                            <span className="text-red-600">{loadError}</span>
                        ) : (
                            <span>{emptyLabel}</span>
                        )}
                    </div>
                )}
            </div>
        </div>
    )
}

function Section({
    title,
    description,
    actions,
    children,
}: {
    title: string
    description?: string
    actions?: ReactNode
    children: ReactNode
}) {
    return (
        <section className="rounded-xl border border-slate-200 bg-white">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
                <div>
                    <h2 className="font-semibold text-slate-900">{title}</h2>
                    {description && (
                        <p className="mt-1 text-sm text-slate-500">{description}</p>
                    )}
                </div>
                {actions}
            </div>
            <div className="p-5">{children}</div>
        </section>
    )
}

function EmptyState({ children }: { children: ReactNode }) {
    return (
        <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
            {children}
        </p>
    )
}

function InspectionDetail({
    inspection,
    users,
    evidence,
    findings,
    correctiveActions,
    detections: propDetections,
    extractions: propExtractions,
    report: propReport,
    onBack,
    onInspectionUpdated,
    onOpenReport,
}: Props) {
    const [remoteMedia, setRemoteMedia] = useState<InspectionEvidence[]>([])
    const [remoteDetections, setRemoteDetections] = useState<InspectionDetectionItem[]>([])
    const [remoteExtractions, setRemoteExtractions] = useState<InspectionExtractionItem[]>([])
    const [remoteFindings, setRemoteFindings] = useState<InspectionFinding[]>([])
    const [remoteReport, setRemoteReport] = useState<InspectionReportData | null>(null)
    const [remotePassRate, setRemotePassRate] = useState<number | null>(null)
    const [remoteStatus, setRemoteStatus] = useState<string | null>(null)
    const [reloadCounter, setReloadCounter] = useState(0)
    const [isRunningDetection, setIsRunningDetection] = useState(false)
    const [isCompleting, setIsCompleting] = useState(false)
    const [isSubmittingReview, setIsSubmittingReview] = useState(false)
    const actorRole = (getStoredAuthUser()?.role || '').toLowerCase()
    const isFieldActor = actorRole === 'field' || actorRole === 'employee'
    const [isUploadingMedia, setIsUploadingMedia] = useState(false)
    const [actionBanner, setActionBanner] = useState<{ kind: 'info' | 'error'; text: string } | null>(null)
    const [isGeneratingReport, setIsGeneratingReport] = useState(false)
    const [reportNotice, setReportNotice] = useState('')
    const [highlightedMediaId, setHighlightedMediaId] = useState<string | null>(null)
    const [lightboxState, setLightboxState] = useState<{
        images: LightboxImage[]
        index: number
    } | null>(null)
    const [reportDetectionId, setReportDetectionId] = useState<string | null>(null)

    const mediaCardRefs = useRef<Record<string, HTMLDivElement | null>>({})
    const fileInputRef = useRef<HTMLInputElement | null>(null)
    const isBackendInspection = UUID_REGEX.test(inspection.id)
    const hasLiveToken = Boolean(getStoredAccessToken())

    useEffect(() => {
        const token = getStoredAccessToken()
        const isBackendInspection = UUID_REGEX.test(inspection.id)
        if (!isBackendInspection || !token) return

        let cancelled = false
        async function loadFullInspection() {
            try {
                const detail = await getInspectionDetailApi(inspection.id)
                if (cancelled || !detail) return

                if (detail.inspection?.pass_rate != null) {
                    setRemotePassRate(Number(detail.inspection.pass_rate))
                }
                if (detail.inspection?.status) {
                    const st = String(detail.inspection.status).toLowerCase()
                    setRemoteStatus(
                        st === 'completed'
                            ? 'Completed'
                            : st === 'under_review' || st === 'submitted' || st === 'review' || st === 'failed'
                              ? 'Under Review'
                              : st === 'processing' || st === 'in_progress'
                                ? 'In Progress'
                                : 'Scheduled',
                    )
                }

                const mappedMedia: InspectionEvidence[] = (detail.media || []).map((m: any) => ({
                    id: String(m.id),
                    inspectionId: String(m.inspection_id || inspection.id),
                    type:
                        m.type === 'video'
                            ? 'Video'
                            : m.type === 'doc'
                              ? 'Document'
                              : 'Photo',
                    fileName: m.filename || m.path || `media-${String(m.id).slice(0, 8)}`,
                    fileSizeLabel: 'Stored media',
                    mimeType:
                        m.mime_type ||
                        m.content_type ||
                        (m.type === 'doc'
                            ? 'application/pdf'
                            : m.type === 'video'
                              ? 'video/mp4'
                              : 'image/jpeg'),
                    uploadedByUserId: String(detail.inspection?.user_id || inspection.assignedToUserId || ''),
                    uploadedAt: m.created_at || inspection.createdAt,
                    previewUrl: `${API_BASE_URL}/media/${m.id}/download`,
                    annotatedPreviewUrl:
                        m.is_annotated || m.annotated_path
                            ? `${API_BASE_URL}/media/${m.id}/annotated`
                            : undefined,
                    isAnnotated: Boolean(m.is_annotated || m.annotated_path),
                    obstacleClassification: m.obstacle_classification || null,
                }))
                setRemoteMedia(mappedMedia)

                const mappedDets: InspectionDetectionItem[] = (detail.detections || []).map((d: any) => ({
                    id: String(d.id),
                    mediaId: String(d.media_id),
                    className: d.class_name,
                    bbox: Array.isArray(d.bbox) ? d.bbox : [],
                    confidence: Number(d.confidence ?? 0),
                    zone: d.zone ?? null,
                    frameNo: d.frame_no ?? 0,
                    trackId: d.track_id ?? 0,
                    timestampSeconds: typeof d.timestamp_seconds === 'number' ? d.timestamp_seconds : 0,
                    createdAt: d.created_at ?? null,
                    reviewStatus: d.review_status ?? null,
                    reviewerName: d.reviewer_name ?? null,
                    reviewerNotes: d.reviewer_notes ?? null,
                    reviewedAt: d.reviewed_at ?? null,
                }))
                setRemoteDetections(mappedDets)

                const mappedExts: InspectionExtractionItem[] = (detail.extractions || []).map((e: any) => ({
                    id: String(e.id),
                    mediaId: String(e.media_id),
                    fieldName: e.field_name,
                    value: String(e.value ?? ''),
                    confidence: Number(e.confidence ?? 0),
                    status: e.status || 'pending_review',
                    reviewedBy: e.reviewed_by ? String(e.reviewed_by) : null,
                }))
                setRemoteExtractions(mappedExts)

                const mappedFindings: InspectionFinding[] = (detail.findings || []).map((f: any) => ({
                    id: String(f.id),
                    inspectionId: String(f.inspection_id || inspection.id),
                    ruleId: f.rule_id ? String(f.rule_id) : undefined,
                    ruleName: f.rule_name || 'Compliance Rule',
                    ruleStatus: f.status || 'fail',
                    evidenceIds: Array.from(
                        new Set(
                            [
                                ...(Array.isArray(f.evidence_ids)
                                    ? f.evidence_ids.map((id: any) => String(id))
                                    : []),
                                // Fallback for findings carrying a single evidencing media reference
                                ...(f.media_id ? [String(f.media_id)] : []),
                                ...(f.evidence_id ? [String(f.evidence_id)] : []),
                            ].filter(Boolean),
                        ),
                    ),
                    title: f.rule_name || 'Compliance Rule Evaluation',
                    description: f.reasoning || 'Automated compliance evaluation result.',
                    location: inspection.zone || inspection.siteName || 'Inspection Site',
                    severity:
                        String(f.severity || 'medium').toLowerCase() === 'critical'
                            ? 'Critical'
                            : String(f.severity || 'medium').toLowerCase() === 'high'
                              ? 'High'
                              : String(f.severity || 'medium').toLowerCase() === 'low'
                                ? 'Low'
                                : 'Medium',
                    status: f.status === 'pass' ? 'Verified' : 'Open',
                    recommendedAction:
                        f.status === 'fail'
                            ? 'Review evidencing media and remediate non-compliance.'
                            : 'No remediation required.',
                    requiresCorrectiveAction: f.status === 'fail',
                    reportedByUserId: String(detail.inspection?.user_id || inspection.assignedToUserId || ''),
                    createdAt: inspection.createdAt,
                }))
                setRemoteFindings(mappedFindings)

                const reps = await getReportsApi(inspection.id)
                if (!cancelled && Array.isArray(reps) && reps.length > 0) {
                    const latest = reps[0]
                    setRemoteReport({
                        id: String(latest.id),
                        inspectionId: String(latest.inspection_id || inspection.id),
                        title: `Compliance Report · ${inspection.title}`,
                        summary: latest.summary || 'Automated inspection report.',
                        passRate: latest.pass_rate ?? detail.inspection?.pass_rate ?? null,
                        status: latest.status || 'completed',
                        fileUrl: `${API_BASE_URL}/reports/${latest.id}/download`,
                        filePath: latest.file_path,
                        generatedAt: latest.created_at,
                    })
                }
            } catch {
                // Keep prop-supplied inspection data cleanly if API is unavailable
            }
        }
        void loadFullInspection()
        return () => {
            cancelled = true
        }
    }, [inspection.id, inspection.title, inspection.zone, inspection.siteName, inspection.assignedToUserId, inspection.createdAt, reloadCounter])

    const template = INSPECTION_TEMPLATES.find(
        item => item.id === inspection.templateId,
    )

    const site = {
        name:
            inspection.siteName ||
            DEMO_SITES.find(item => item.id === inspection.siteId)?.name ||
            inspection.siteId ||
            'Site',
    }

    const inspectionEvidence = useMemo(() => {
        const merged = new Map<string, InspectionEvidence>()
        for (const item of evidence) {
            if (
                item.inspectionId === inspection.id ||
                inspection.evidenceIds.includes(item.id)
            ) {
                merged.set(item.id, item)
            }
        }
        for (const item of remoteMedia) {
            const existing = merged.get(item.id)
            merged.set(item.id, existing ? { ...existing, ...item } : item)
        }
        return Array.from(merged.values())
    }, [evidence, remoteMedia, inspection.id, inspection.evidenceIds])

    const inspectionFindings = useMemo(() => {
        const merged = new Map<string, InspectionFinding>()
        for (const f of findings) {
            if (
                f.inspectionId === inspection.id ||
                inspection.findingIds.includes(f.id)
            ) {
                merged.set(f.id, f)
            }
        }
        for (const f of remoteFindings) {
            merged.set(f.id, f)
        }
        return Array.from(merged.values())
    }, [findings, remoteFindings, inspection.id, inspection.findingIds])

    const inspectionDetections = useMemo(
        () => (propDetections && propDetections.length > 0 ? propDetections : remoteDetections),
        [propDetections, remoteDetections],
    )

    const inspectionExtractions = useMemo(
        () => (propExtractions && propExtractions.length > 0 ? propExtractions : remoteExtractions),
        [propExtractions, remoteExtractions],
    )

    const activeReport = propReport ?? remoteReport

    const findingIds = new Set(inspectionFindings.map(item => item.id))

    const inspectionActions = correctiveActions.filter(
        action =>
            action.inspectionId === inspection.id ||
            findingIds.has(action.findingId),
    )

    const evidenceById = useMemo(
        () => new Map(inspectionEvidence.map(item => [item.id, item])),
        [inspectionEvidence],
    )

    const detectionsByMedia = useMemo(() => {
        const counts = new Map<string, number>()
        for (const d of inspectionDetections) {
            counts.set(d.mediaId, (counts.get(d.mediaId) || 0) + 1)
        }
        return counts
    }, [inspectionDetections])

    const ruleEvaluations = useMemo(() => {
        const rows: Array<{
            id: string
            ruleName: string
            status: 'PASS' | 'FAIL' | 'REVIEW'
            severity?: string
            reasoning: string
            evidenceIds: string[]
        }> = []

        for (const f of inspectionFindings) {
            const linkedIds = new Set<string>(f.evidenceIds || [])
            for (const ev of inspectionEvidence) {
                if (ev.findingId === f.id) linkedIds.add(ev.id)
            }
            const rawStatus = String(f.ruleStatus || f.status || '').toLowerCase()
            const mappedStatus: 'PASS' | 'FAIL' | 'REVIEW' =
                rawStatus === 'pass' || rawStatus === 'verified' || rawStatus === 'resolved'
                    ? 'PASS'
                    : rawStatus === 'review' || rawStatus === 'under review'
                      ? 'REVIEW'
                      : 'FAIL'
            rows.push({
                id: f.id,
                ruleName: f.ruleName || `Compliance Rule · ${f.title}`,
                status: mappedStatus,
                severity: f.severity,
                reasoning: f.ruleName ? f.description : `Finding evaluation (${f.severity})`,
                evidenceIds: Array.from(linkedIds),
            })
        }

        for (const ans of inspection.answers) {
            const q = template?.checklist.find(c => c.id === ans.questionId)
            const mappedStatus: 'PASS' | 'FAIL' | 'REVIEW' =
                ans.result === 'Passed'
                    ? 'PASS'
                    : ans.result === 'Failed'
                      ? 'FAIL'
                      : 'REVIEW'
            rows.push({
                id: `chk-${ans.questionId}`,
                ruleName: q?.question ? `Rule · ${q.question}` : `Rule · ${ans.questionId}`,
                status: mappedStatus,
                reasoning: `Checklist evaluation status: ${ans.result}`,
                evidenceIds: ans.evidenceIds || [],
            })
        }
        return rows
    }, [inspectionFindings, inspectionEvidence, inspection.answers, template])

    const passedCount = inspection.answers.filter(
        answer => answer.result === 'Passed',
    ).length

    const failedCount = inspection.answers.filter(
        answer => answer.result === 'Failed',
    ).length

    const notApplicableCount = inspection.answers.filter(
        answer => answer.result === 'Not Applicable',
    ).length

    const displayStatus = remoteStatus ?? inspection.status

    const statusClass =
        displayStatus === 'Completed'
            ? 'bg-green-100 text-green-700'
            : displayStatus === 'In Progress'
                ? 'bg-blue-100 text-blue-700'
                : displayStatus === 'Under Review'
                    ? 'bg-orange-100 text-orange-700'
                    : displayStatus === 'Submitted'
                        ? 'bg-amber-100 text-amber-700'
                        : 'bg-slate-100 text-slate-700'

    const resultClass = (result: string) => {
        if (result === 'Passed' || result === 'PASS') return 'bg-green-100 text-green-700'
        if (result === 'Failed' || result === 'FAIL') return 'bg-red-100 text-red-700'
        return 'bg-slate-100 text-slate-700'
    }

    function handleJumpToMedia(mediaId: string) {
        setHighlightedMediaId(mediaId)
        const el = mediaCardRefs.current[mediaId]
        if (el && typeof el.scrollIntoView === 'function') {
            el.scrollIntoView({ behavior: 'smooth', block: 'center' })
        }
        // One click opens the evidencing media itself (annotated preferred),
        // not just a scroll to its card.
        const item = evidenceById.get(mediaId)
        const url = item?.annotatedPreviewUrl || item?.previewUrl
        if (item && url) {
            const kind = getEvidenceMediaKind(item)
            setLightboxState({
                images: [
                    {
                        url,
                        name: item.fileName,
                        subtitle: item.annotatedPreviewUrl ? 'Annotated evidencing media' : 'Evidencing media',
                        mediaType:
                            kind === 'video'
                                ? 'video'
                                : kind === 'document'
                                  ? item.fileName.toLowerCase().endsWith('.pdf')
                                      ? 'pdf'
                                      : 'doc'
                                  : 'image',
                    },
                ],
                index: 0,
            })
        }
    }

    async function handleRunDetection() {
        if (!isBackendInspection || isRunningDetection) return
        setIsRunningDetection(true)
        setActionBanner(null)
        try {
            const res = await runInspectionDetectionApi(inspection.id)
            const mediaDone = res?.media_processed ?? 0
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setActionBanner({
                kind: 'info',
                text: `AI detection finished across ${mediaDone} media item(s). Any low-confidence items were routed to the site reviewer queue.`,
            })
            setReloadCounter(c => c + 1)
            onInspectionUpdated?.()
        } catch (err: any) {
            setActionBanner({
                kind: 'error',
                text: err?.message || 'Failed to run AI detection on this inspection.',
            })
        } finally {
            setIsRunningDetection(false)
        }
    }

    async function handleCompleteInspection() {
        if (!isBackendInspection || isCompleting) return
        setIsCompleting(true)
        setActionBanner(null)
        try {
            await completeInspectionApi(inspection.id)
            setRemoteStatus('Completed')
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setActionBanner({
                kind: 'info',
                text: 'Inspection marked as Completed and stakeholders notified.',
            })
            setReloadCounter(c => c + 1)
            onInspectionUpdated?.()
        } catch (err: any) {
            setActionBanner({
                kind: 'error',
                text: err?.message || 'Could not complete this inspection.',
            })
        } finally {
            setIsCompleting(false)
        }
    }

    async function handleSubmitForReview() {
        if (!isBackendInspection || isSubmittingReview) return
        setIsSubmittingReview(true)
        setActionBanner(null)
        try {
            await submitInspectionTaskApi(inspection.id)
            setRemoteStatus('Under Review')
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setActionBanner({
                kind: 'info',
                text: 'Task submitted for review. Your assigner has been notified.',
            })
            setReloadCounter(c => c + 1)
            onInspectionUpdated?.()
        } catch (err: any) {
            setActionBanner({
                kind: 'error',
                text: err?.message || 'Could not submit this task for review.',
            })
        } finally {
            setIsSubmittingReview(false)
        }
    }

    async function handleUploadAdditionalFiles(fileList: FileList | null) {
        if (!isBackendInspection || !fileList || fileList.length === 0) return
        const files = Array.from(fileList)
        setIsUploadingMedia(true)
        setActionBanner(null)
        try {
            const res = await batchUploadMediaApi(inspection.id, files)
            const uploadedCount = res?.total_uploaded ?? files.length
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setActionBanner({
                kind: 'info',
                text: `Uploaded ${uploadedCount} file(s) to this inspection.`,
            })
            setReloadCounter(c => c + 1)
            onInspectionUpdated?.()
        } catch (err: any) {
            setActionBanner({
                kind: 'error',
                text: err?.message || 'Failed to upload evidence files.',
            })
        } finally {
            setIsUploadingMedia(false)
            if (fileInputRef.current) fileInputRef.current.value = ''
        }
    }

    async function handleGenerateReport() {
        setIsGeneratingReport(true)
        setReportNotice('')
        try {
            const created = await generateReportApi(inspection.id, 'pdf')
            setRemoteReport({
                id: String(created.id),
                inspectionId: String(created.inspection_id || inspection.id),
                title: `Compliance Report · ${inspection.title}`,
                summary: created.summary || 'Generated compliance report.',
                passRate: created.pass_rate ?? remotePassRate ?? null,
                status: created.status || 'completed',
                fileUrl: `${API_BASE_URL}/reports/${created.id}/download`,
                filePath: created.file_path,
                generatedAt: created.created_at,
            })
            setReportNotice('Inspection PDF report generated successfully.')
        } catch (err: any) {
            setReportNotice(err?.message || 'Could not generate report.')
        } finally {
            setIsGeneratingReport(false)
        }
    }

    async function handleDownloadReportPdf(reportItem: InspectionReportData) {
        const targetUrl = reportItem.fileUrl
        if (!targetUrl) return
        const token = getStoredAccessToken()
        const fullUrl = resolveApiMediaUrl(targetUrl)
        if (!token) {
            window.open(fullUrl, '_blank', 'noopener,noreferrer')
            return
        }
        try {
            const res = await fetch(fullUrl, { headers: { Authorization: `Bearer ${token}` } })
            if (!res.ok) throw new Error('Download failed')
            const blob = await res.blob()
            const blobUrl = URL.createObjectURL(blob)
            const a = document.createElement('a')
            a.href = blobUrl
            a.download = `inspection-${inspection.id.slice(0, 8)}-report.pdf`
            document.body.appendChild(a)
            a.click()
            a.remove()
            setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
        } catch {
            window.open(`${fullUrl}?token=${encodeURIComponent(token)}`, '_blank', 'noopener,noreferrer')
        }
    }

    const renderEvidenceList = (ids: string[]) => {
        const linkedEvidence = ids
            .map(id => evidenceById.get(id))
            .filter((item): item is InspectionEvidence => Boolean(item))

        if (linkedEvidence.length === 0) {
            return <p className="mt-2 text-xs text-slate-400">No linked evidence.</p>
        }

        return (
            <div className="mt-2.5 flex flex-wrap gap-2">
                {linkedEvidence.map(item => (
                    <button
                        key={item.id}
                        type="button"
                        onClick={() => handleJumpToMedia(item.id)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700 transition hover:bg-blue-100"
                    >
                        <ImageIcon size={12} />
                        <span>View evidence: {item.fileName}</span>
                    </button>
                ))}
            </div>
        )
    }

    const highlightedMedia = highlightedMediaId ? evidenceById.get(highlightedMediaId) : undefined

    // Per-detection report (6.12): opened from the detections table below,
    // with a way back to this inspection view.
    if (reportDetectionId) {
        return (
            <DetectionReportPage
                initialInspectionId={inspection.id}
                initialDetectionId={reportDetectionId}
                onBack={() => setReportDetectionId(null)}
            />
        )
    }

    return (
        <div className="space-y-6">
            <div>
                <button
                    type="button"
                    onClick={onBack}
                    className="mb-4 inline-flex items-center gap-2 text-sm font-medium text-blue-600 hover:text-blue-800"
                >
                    <span aria-hidden="true">←</span>
                    Back to inspections
                </button>

                <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
                    <div>
                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                            Inspection detail
                        </p>
                        <h1 className="mt-1 text-2xl font-bold text-slate-900">
                            {inspection.title}
                        </h1>
                        <p className="mt-1 text-sm text-slate-500">
                            {inspection.id}
                        </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                        {remotePassRate != null && (
                            <span className="rounded-full bg-blue-50 px-3 py-1.5 text-sm font-semibold text-blue-700">
                                Pass rate: {remotePassRate}%
                            </span>
                        )}
                        <span
                            className={`w-fit rounded-full px-3 py-1.5 text-sm font-semibold ${statusClass}`}
                        >
                            {displayStatus}
                        </span>
                        {isBackendInspection && hasLiveToken && (
                            <>
                                {inspectionEvidence.length > 0 && (
                                    <button
                                        type="button"
                                        onClick={() => void handleRunDetection()}
                                        disabled={isRunningDetection}
                                        className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50"
                                    >
                                        {isRunningDetection ? (
                                            <LoaderCircle size={13} className="animate-spin" />
                                        ) : (
                                            <ScanSearch size={13} />
                                        )}
                                        {isRunningDetection ? 'Running AI...' : 'Run AI Detection'}
                                    </button>
                                )}
                                {isFieldActor && displayStatus !== 'Completed' && displayStatus !== 'Under Review' && (
                                    <button
                                        type="button"
                                        onClick={() => void handleSubmitForReview()}
                                        disabled={isSubmittingReview}
                                        className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
                                    >
                                        {isSubmittingReview ? (
                                            <LoaderCircle size={13} className="animate-spin" />
                                        ) : (
                                            <CheckCircle2 size={13} />
                                        )}
                                        {isSubmittingReview ? 'Submitting...' : 'Submit for Review'}
                                    </button>
                                )}
                                {!isFieldActor && displayStatus !== 'Completed' && (
                                    <button
                                        type="button"
                                        onClick={() => void handleCompleteInspection()}
                                        disabled={isCompleting}
                                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                                    >
                                        {isCompleting ? (
                                            <LoaderCircle size={13} className="animate-spin" />
                                        ) : (
                                            <CheckCircle2 size={13} />
                                        )}
                                        {isCompleting ? 'Completing...' : 'Complete Inspection'}
                                    </button>
                                )}
                            </>
                        )}
                        {onOpenReport && (
                            <button
                                type="button"
                                onClick={() => onOpenReport(inspection.id)}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
                            >
                                <FileText size={13} />
                                Open in Report Viewer
                            </button>
                        )}
                    </div>
                </div>

                {actionBanner && (
                    <div
                        role="status"
                        className={`mt-4 flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-xs font-medium ${
                            actionBanner.kind === 'error'
                                ? 'border-red-200 bg-red-50 text-red-700'
                                : 'border-blue-200 bg-blue-50 text-blue-800'
                        }`}
                    >
                        <span>{actionBanner.text}</span>
                        <button
                            type="button"
                            onClick={() => setActionBanner(null)}
                            className="shrink-0 font-semibold underline"
                        >
                            Dismiss
                        </button>
                    </div>
                )}
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="rounded-xl border border-green-200 bg-green-50 p-5">
                    <p className="text-sm font-medium text-green-700">Passed</p>
                    <p className="mt-2 text-3xl font-bold text-green-800">
                        {passedCount}
                    </p>
                </div>
                <div className="rounded-xl border border-red-200 bg-red-50 p-5">
                    <p className="text-sm font-medium text-red-700">Failed</p>
                    <p className="mt-2 text-3xl font-bold text-red-800">
                        {failedCount}
                    </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
                    <p className="text-sm font-medium text-slate-600">
                        Not Applicable
                    </p>
                    <p className="mt-2 text-3xl font-bold text-slate-800">
                        {notApplicableCount}
                    </p>
                </div>
            </div>

            <Section title="Inspection information">
                <div className="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
                    <div>
                        <p className="text-xs text-slate-400">Description</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {inspection.description || 'No description provided.'}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Inspection type</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {inspection.type}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Site / Zone</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {site?.name ?? 'Unknown site'} / {inspection.zone || '—'}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Template</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {template?.name ?? 'Template unavailable'}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Assigned inspector</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {getUserName(users, inspection.assignedToUserId)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Assigned by</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {getUserName(users, inspection.assignedByUserId)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Reviewer</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {getUserName(users, inspection.reviewerUserId)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Created</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.createdAt)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Scheduled</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.scheduledAt)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Due date</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.dueDate)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Started</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.startedAt)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Submitted</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.submittedAt)}
                        </p>
                    </div>
                    <div>
                        <p className="text-xs text-slate-400">Completed</p>
                        <p className="mt-1 text-sm text-slate-700">
                            {formatDate(inspection.completedAt)}
                        </p>
                    </div>
                </div>

                {inspection.reviewNotes && (
                    <div className="mt-5 rounded-lg border border-amber-200 bg-amber-50 p-4">
                        <p className="text-xs font-semibold text-amber-800">
                            Review notes
                        </p>
                        <p className="mt-1 text-sm text-amber-900">
                            {inspection.reviewNotes}
                        </p>
                    </div>
                )}
            </Section>

            <Section
                title="Media Comparison (Original vs Annotated)"
                description={`${inspectionEvidence.length} media item(s) linked to this inspection`}
                actions={
                    isBackendInspection && hasLiveToken ? (
                        <div>
                            <input
                                ref={fileInputRef}
                                type="file"
                                multiple
                                accept="image/*,video/*,.pdf,.doc,.docx"
                                className="hidden"
                                onChange={e => void handleUploadAdditionalFiles(e.target.files)}
                            />
                            <button
                                type="button"
                                onClick={() => fileInputRef.current?.click()}
                                disabled={isUploadingMedia}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50"
                            >
                                {isUploadingMedia ? (
                                    <LoaderCircle size={13} className="animate-spin" />
                                ) : (
                                    <Upload size={13} />
                                )}
                                {isUploadingMedia ? 'Uploading...' : 'Upload Evidence'}
                            </button>
                        </div>
                    ) : undefined
                }
            >
                {highlightedMedia && (
                    <div
                        role="status"
                        className="mb-4 flex items-center justify-between rounded-xl border border-blue-200 bg-blue-50 px-4 py-2.5 text-xs font-medium text-blue-800"
                    >
                        <span>
                            Focused evidence: <strong>{highlightedMedia.fileName}</strong> ({highlightedMedia.id})
                        </span>
                        <button
                            type="button"
                            onClick={() => setHighlightedMediaId(null)}
                            className="text-blue-700 underline"
                        >
                            Clear focus
                        </button>
                    </div>
                )}

                {inspectionEvidence.length === 0 ? (
                    <EmptyState>
                        No evidence metadata is linked to this inspection.
                    </EmptyState>
                ) : (
                    <div className="space-y-5">
                        {inspectionEvidence.map(item => {
                            const isHighlighted = highlightedMediaId === item.id
                            const detCount = detectionsByMedia.get(item.id) || 0
                            const annotatedSrc =
                                item.annotatedPreviewUrl ||
                                (item.isAnnotated ? `${API_BASE_URL}/media/${item.id}/annotated` : null)

                            return (
                                <div
                                    key={item.id}
                                    id={`evidence-media-${item.id}`}
                                    ref={el => {
                                        mediaCardRefs.current[item.id] = el
                                    }}
                                    data-highlighted={isHighlighted ? 'true' : 'false'}
                                    className={`rounded-2xl border p-4 transition ${
                                        isHighlighted
                                            ? 'border-blue-500 bg-blue-50/30 ring-2 ring-blue-300'
                                            : 'border-slate-200 bg-white'
                                    }`}
                                >
                                    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
                                        <div className="min-w-0">
                                            <p className="break-words font-semibold text-slate-900">
                                                {item.fileName}
                                            </p>
                                            <p className="mt-0.5 text-xs text-slate-500">
                                                {item.type} · {item.mimeType} · {item.fileSizeLabel}
                                                {detCount > 0 ? ` · ${detCount} detection(s)` : ''}
                                            </p>
                                            {item.caption && (
                                                <p className="mt-1 text-sm text-slate-600">
                                                    {item.caption}
                                                </p>
                                            )}
                                            <p className="mt-1 text-xs text-slate-400">
                                                Uploaded by {getUserName(users, item.uploadedByUserId)}
                                                {' · '}
                                                {formatDate(item.uploadedAt)}
                                            </p>
                                            {item.obstacleClassification?.available && (
                                                <div className="mt-2 flex flex-wrap items-center gap-2">
                                                    <span
                                                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                                                            item.obstacleClassification.is_obstacle
                                                                ? 'border border-amber-200 bg-amber-50 text-amber-800'
                                                                : 'border border-emerald-200 bg-emerald-50 text-emerald-700'
                                                        }`}
                                                    >
                                                        ResNet-50:{' '}
                                                        {item.obstacleClassification.is_obstacle
                                                            ? 'Obstacles Detected'
                                                            : 'No Obstacles'}
                                                        {' · '}
                                                        {(Number(item.obstacleClassification.confidence || 0) * 100).toFixed(1)}%
                                                    </span>
                                                    {item.obstacleClassification.probabilities && (
                                                        <span className="text-[11px] text-slate-500">
                                                            obstacles{' '}
                                                            {(Number(item.obstacleClassification.probabilities.obstacles ?? 0) * 100).toFixed(1)}%
                                                            {' · '}
                                                            clear{' '}
                                                            {(Number(item.obstacleClassification.probabilities.no_obstacles ?? 0) * 100).toFixed(1)}%
                                                        </span>
                                                    )}
                                                </div>
                                            )}
                                        </div>

                                        {item.previewUrl ? (
                                            <a
                                                href={resolveApiMediaUrl(item.previewUrl)}
                                                target="_blank"
                                                rel="noreferrer"
                                                className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                            >
                                                Open preview
                                            </a>
                                        ) : (
                                            <span className="text-xs text-slate-400">
                                                Metadata only · preview unavailable
                                            </span>
                                        )}
                                    </div>

                                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                                        <MediaPane
                                            title="Original Media"
                                            badge="Raw Capture"
                                            rawUrl={item.previewUrl}
                                            filename={item.fileName}
                                            emptyLabel="Original preview unavailable"
                                            mediaKind={getEvidenceMediaKind(item)}
                                            onZoom={url =>
                                                setLightboxState({
                                                    images: [
                                                        {
                                                            url,
                                                            name: `${item.fileName} (Original)`,
                                                            subtitle: 'Original uploaded media',
                                                            mediaType:
                                                                getEvidenceMediaKind(item) === 'video'
                                                                    ? 'video'
                                                                    : getEvidenceMediaKind(item) === 'document'
                                                                      ? item.fileName.toLowerCase().endsWith('.pdf')
                                                                          ? 'pdf'
                                                                          : 'doc'
                                                                      : 'image',
                                                        },
                                                    ],
                                                    index: 0,
                                                })
                                            }
                                        />
                                        <MediaPane
                                            title="Annotated Media"
                                            badge={detCount > 0 ? `${detCount} Boxes` : 'CV Overlay'}
                                            rawUrl={annotatedSrc}
                                            filename={item.fileName}
                                            emptyLabel="No annotated output generated yet"
                                            mediaKind={getEvidenceMediaKind(item)}
                                            onZoom={url =>
                                                setLightboxState({
                                                    images: [
                                                        {
                                                            url,
                                                            name: `${item.fileName} (Annotated)`,
                                                            subtitle: 'YOLO detections & zone overlays',
                                                            mediaType:
                                                                getEvidenceMediaKind(item) === 'video'
                                                                    ? 'video'
                                                                    : getEvidenceMediaKind(item) === 'document'
                                                                      ? item.fileName.toLowerCase().endsWith('.pdf')
                                                                          ? 'pdf'
                                                                          : 'doc'
                                                                      : 'image',
                                                        },
                                                    ],
                                                    index: 0,
                                                })
                                            }
                                        />
                                    </div>
                                </div>
                            )
                        })}
                    </div>
                )}
            </Section>

            <Section
                title="Detections Listed"
                description={`${inspectionDetections.length} object detection(s) identified by vision pipeline`}
            >
                {inspectionDetections.length === 0 ? (
                    <EmptyState>No vision object detections recorded for this inspection.</EmptyState>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead>
                                <tr className="border-b border-slate-200 text-xs uppercase text-slate-400">
                                    <th className="py-2 pr-4">Class</th>
                                    <th className="py-2 pr-4">Confidence</th>
                                    <th className="py-2 pr-4">Review Status</th>
                                    <th className="py-2 pr-4">Zone</th>
                                    <th className="py-2 pr-4">Frame</th>
                                    <th className="py-2 pr-4">Bounding Box [x1,y1,x2,y2]</th>
                                    <th className="py-2">Evidence</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {inspectionDetections.map(det => {
                                    const media = evidenceById.get(det.mediaId)
                                    const revStatus = (det.reviewStatus || '').toLowerCase()
                                    const revBadge =
                                        revStatus === 'accepted'
                                            ? { label: 'Approved', cls: 'bg-emerald-100 text-emerald-700' }
                                            : revStatus === 'rejected'
                                              ? { label: 'Rejected', cls: 'bg-rose-100 text-rose-700' }
                                              : revStatus === 'corrected'
                                                ? { label: 'Corrected', cls: 'bg-blue-100 text-blue-700' }
                                                : det.confidence < 0.65
                                                  ? { label: 'Needs Review', cls: 'bg-amber-100 text-amber-800' }
                                                  : { label: 'Auto-Verified', cls: 'bg-slate-100 text-slate-600' }
                                    return (
                                        <tr key={det.id} className={revStatus === 'rejected' ? 'bg-rose-50/30 opacity-75' : ''}>
                                            <td className={`py-2.5 pr-4 font-semibold text-slate-900 ${revStatus === 'rejected' ? 'line-through text-slate-500' : ''}`}>
                                                <span className="inline-flex items-center gap-1.5">
                                                    <ScanSearch size={13} className="text-blue-600" />
                                                    {det.className}
                                                </span>
                                            </td>
                                            <td className="py-2.5 pr-4 text-slate-700">
                                                {(det.confidence * 100).toFixed(1)}%
                                            </td>
                                            <td className="py-2.5 pr-4">
                                                <div className="flex flex-col gap-0.5">
                                                    <span className={`w-fit rounded-full px-2 py-0.5 text-xs font-semibold ${revBadge.cls}`}>
                                                        {revBadge.label}
                                                    </span>
                                                    {det.reviewerName && (
                                                        <span className="text-[11px] text-slate-500">
                                                            by {det.reviewerName}
                                                        </span>
                                                    )}
                                                </div>
                                            </td>
                                            <td className="py-2.5 pr-4 text-slate-600">
                                                {det.zone || 'Unassigned Zone'}
                                            </td>
                                            <td className="py-2.5 pr-4 font-mono text-xs text-slate-600">
                                                {det.frameNo ?? '—'}
                                            </td>
                                            <td className="py-2.5 pr-4 font-mono text-xs text-slate-500">
                                                [{det.bbox.map(v => Math.round(v)).join(', ')}]
                                            </td>
                                            <td className="py-2.5">
                                                <div className="flex flex-wrap items-center gap-2">
                                                    <button
                                                        type="button"
                                                        onClick={() => handleJumpToMedia(det.mediaId)}
                                                        className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700 transition hover:bg-blue-100"
                                                    >
                                                        <ImageIcon size={12} />
                                                        {media?.fileName || det.mediaId.slice(0, 8)}
                                                    </button>
                                                    <button
                                                        type="button"
                                                        onClick={() => setReportDetectionId(det.id)}
                                                        aria-label={`View detection report for ${det.className}`}
                                                        className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100"
                                                    >
                                                        <FileText size={12} />
                                                        Report
                                                    </button>
                                                </div>
                                            </td>
                                        </tr>
                                    )
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </Section>

            <Section
                title="Extracted Document Fields"
                description={`${inspectionExtractions.length} structured field(s) extracted from delivery notes, permits, and invoices`}
            >
                {inspectionExtractions.length === 0 ? (
                    <EmptyState>No extracted document fields recorded for this inspection.</EmptyState>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                            <thead>
                                <tr className="border-b border-slate-200 text-xs uppercase text-slate-400">
                                    <th className="py-2 pr-4">Field</th>
                                    <th className="py-2 pr-4">Value</th>
                                    <th className="py-2 pr-4">Confidence</th>
                                    <th className="py-2 pr-4">Review Status</th>
                                    <th className="py-2">Source Document</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                                {inspectionExtractions.map(ext => {
                                    const media = evidenceById.get(ext.mediaId)
                                    const badgeCls =
                                        ext.status === 'approved'
                                            ? 'bg-emerald-100 text-emerald-700'
                                            : ext.status === 'rejected'
                                              ? 'bg-rose-100 text-rose-700'
                                              : ext.status === 'corrected'
                                                ? 'bg-blue-100 text-blue-700'
                                                : 'bg-amber-100 text-amber-800'
                                    return (
                                        <tr key={ext.id}>
                                            <td className="py-2.5 pr-4 font-medium text-slate-800">
                                                <span className="inline-flex items-center gap-1.5">
                                                    <FileSearch size={13} className="text-indigo-600" />
                                                    {ext.fieldName}
                                                </span>
                                            </td>
                                            <td className="py-2.5 pr-4 font-semibold text-slate-900">
                                                {ext.value}
                                            </td>
                                            <td className="py-2.5 pr-4 text-slate-700">
                                                {(ext.confidence * 100).toFixed(1)}%
                                            </td>
                                            <td className="py-2.5 pr-4">
                                                <span
                                                    className={`rounded-full px-2 py-0.5 text-xs font-semibold ${badgeCls}`}
                                                >
                                                    {ext.status || 'pending_review'}
                                                </span>
                                            </td>
                                            <td className="py-2.5">
                                                <button
                                                    type="button"
                                                    onClick={() => handleJumpToMedia(ext.mediaId)}
                                                    className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-xs font-medium text-blue-700 transition hover:bg-blue-100"
                                                >
                                                    <FileText size={12} />
                                                    {media?.fileName || ext.mediaId.slice(0, 8)}
                                                </button>
                                            </td>
                                        </tr>
                                    )
                                })}
                            </tbody>
                        </table>
                    </div>
                )}
            </Section>

            <Section
                title="Rule Results"
                description={`${ruleEvaluations.length} compliance rule evaluation(s) with Pass / Fail status and one-click evidence links`}
            >
                {ruleEvaluations.length === 0 ? (
                    <EmptyState>No rule evaluations recorded for this inspection.</EmptyState>
                ) : (
                    <div className="space-y-3">
                        {ruleEvaluations.map(rule => (
                            <article
                                key={rule.id}
                                className="rounded-lg border border-slate-100 p-4"
                            >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex items-center gap-2">
                                        {rule.status === 'PASS' ? (
                                            <CheckCircle2 size={16} className="text-emerald-600" />
                                        ) : (
                                            <ShieldAlert size={16} className="text-red-600" />
                                        )}
                                        <h3 className="font-semibold text-slate-900">
                                            {rule.ruleName}
                                        </h3>
                                    </div>
                                    <span
                                        className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${resultClass(
                                            rule.status,
                                        )}`}
                                    >
                                        {rule.status}
                                    </span>
                                </div>
                                <p className="mt-1.5 text-sm text-slate-600">
                                    {rule.reasoning}
                                </p>
                                {renderEvidenceList(rule.evidenceIds)}
                            </article>
                        ))}
                    </div>
                )}
            </Section>

            <Section
                title="Checklist results"
                description={`${inspection.answers.length} recorded answer(s)`}
            >
                {inspection.answers.length === 0 ? (
                    <EmptyState>No checklist answers have been recorded.</EmptyState>
                ) : (
                    <div className="space-y-4">
                        {inspection.answers.map((answer, index) => {
                            const question = template?.checklist.find(
                                item => item.id === answer.questionId,
                            )

                            return (
                                <article
                                    key={`${answer.questionId}-${index}`}
                                    className="rounded-lg border border-slate-100 p-4"
                                >
                                    <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-start">
                                        <div>
                                            <p className="text-xs text-slate-400">
                                                {answer.questionId}
                                            </p>
                                            <h3 className="mt-1 font-medium text-slate-900">
                                                {question?.question ?? 'Question details unavailable'}
                                            </h3>
                                            {question?.description && (
                                                <p className="mt-1 text-sm text-slate-500">
                                                    {question.description}
                                                </p>
                                            )}
                                        </div>
                                        <span
                                            className={`w-fit rounded-full px-2.5 py-1 text-xs font-semibold ${resultClass(answer.result)}`}
                                        >
                                            {answer.result}
                                        </span>
                                    </div>

                                    <div className="mt-3 flex flex-wrap gap-4 text-xs text-slate-500">
                                        {question && (
                                            <span>
                                                {question.required ? 'Required' : 'Optional'}
                                            </span>
                                        )}
                                        {question?.requiresEvidenceOnFail && (
                                            <span>Evidence required on failure</span>
                                        )}
                                    </div>

                                    {answer.comment && (
                                        <p className="mt-3 rounded-md bg-slate-50 p-3 text-sm text-slate-600">
                                            {answer.comment}
                                        </p>
                                    )}

                                    {renderEvidenceList(answer.evidenceIds ?? [])}
                                </article>
                            )
                        })}
                    </div>
                )}
            </Section>

            <Section title="Findings">
                {inspectionFindings.length === 0 ? (
                    <EmptyState>No findings are linked to this inspection.</EmptyState>
                ) : (
                    <div className="space-y-4">
                        {inspectionFindings.map(finding => {
                            const linkedSet = new Set<string>(finding.evidenceIds ?? [])
                            for (const item of inspectionEvidence) {
                                if (item.findingId === finding.id) {
                                    linkedSet.add(item.id)
                                }
                            }
                            const findingEvidence = Array.from(linkedSet)

                            return (
                                <article
                                    key={finding.id}
                                    className="rounded-lg border border-slate-100 p-4"
                                >
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <h3 className="font-semibold text-slate-900">
                                            {finding.title}
                                        </h3>
                                        <div className="flex gap-2">
                                            <span className="rounded-full bg-orange-50 px-2.5 py-1 text-xs font-medium text-orange-700">
                                                {finding.severity}
                                            </span>
                                            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                                                {finding.status}
                                            </span>
                                        </div>
                                    </div>
                                    <p className="mt-2 text-sm text-slate-600">
                                        {finding.description}
                                    </p>
                                    <div className="mt-3 text-xs text-slate-500">
                                        <p>Location: {finding.location || '—'}</p>
                                        <p className="mt-1">
                                            Reported by {getUserName(users, finding.reportedByUserId)}
                                            {' · '}
                                            {formatDate(finding.createdAt)}
                                        </p>
                                        <p className="mt-1">
                                            Recommended action: {finding.recommendedAction || '—'}
                                        </p>
                                        {finding.verifiedByUserId && (
                                            <p className="mt-1">
                                                Verified by {getUserName(users, finding.verifiedByUserId)}
                                                {finding.verifiedAt
                                                    ? ` · ${formatDate(finding.verifiedAt)}`
                                                    : ''}
                                            </p>
                                        )}
                                    </div>
                                    {renderEvidenceList(findingEvidence)}
                                </article>
                            )
                        })}
                    </div>
                )}
            </Section>

            <Section
                title="Generated Report"
                description="Structured inspection compliance report and PDF artifact"
                actions={
                    activeReport?.fileUrl ? (
                        <button
                            type="button"
                            onClick={() => void handleDownloadReportPdf(activeReport)}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-blue-700"
                        >
                            <Download size={14} />
                            Download PDF Report
                        </button>
                    ) : UUID_REGEX.test(inspection.id) ? (
                        <button
                            type="button"
                            disabled={isGeneratingReport}
                            onClick={() => void handleGenerateReport()}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50"
                        >
                            {isGeneratingReport ? (
                                <LoaderCircle size={14} className="animate-spin" />
                            ) : (
                                <Sparkles size={14} />
                            )}
                            {isGeneratingReport ? 'Generating...' : 'Generate PDF Report'}
                        </button>
                    ) : null
                }
            >
                {reportNotice && (
                    <p className="mb-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-medium text-blue-800">
                        {reportNotice}
                    </p>
                )}
                {activeReport ? (
                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <h3 className="font-semibold text-slate-900">
                                {activeReport.title || `Inspection Report · ${inspection.title}`}
                            </h3>
                            <div className="flex items-center gap-2">
                                {activeReport.passRate != null && (
                                    <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                                        {activeReport.passRate}% Pass Rate
                                    </span>
                                )}
                                <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-semibold text-blue-700">
                                    {activeReport.status || 'completed'}
                                </span>
                            </div>
                        </div>
                        <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-700">
                            {activeReport.summary}
                        </p>
                        <p className="mt-2 text-xs text-slate-400">
                            {activeReport.generatedAt ? `Generated ${formatDate(activeReport.generatedAt)}` : ''}
                            {activeReport.filePath ? ` · Artifact: ${activeReport.filePath}` : ''}
                        </p>
                    </div>
                ) : (
                    <EmptyState>No generated report is attached to this inspection yet.</EmptyState>
                )}
            </Section>

            <Section title="Corrective actions">
                {inspectionActions.length === 0 ? (
                    <EmptyState>
                        No corrective actions are linked to this inspection.
                    </EmptyState>
                ) : (
                    <div className="space-y-4">
                        {inspectionActions.map(action => (
                            <article
                                key={action.id}
                                className="rounded-lg border border-slate-100 p-4"
                            >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <h3 className="font-semibold text-slate-900">
                                        {action.title}
                                    </h3>
                                    <span className="rounded-full bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700">
                                        {action.status}
                                    </span>
                                </div>
                                <p className="mt-2 text-sm text-slate-600">
                                    {action.description}
                                </p>
                                <div className="mt-3 grid grid-cols-1 gap-2 text-xs text-slate-500 sm:grid-cols-2">
                                    <p>Assigned to: {getUserName(users, action.assignedToUserId)}</p>
                                    <p>Assigned by: {getUserName(users, action.assignedByUserId)}</p>
                                    <p>Due: {formatDate(action.dueDate)}</p>
                                    <p>Completed: {formatDate(action.completedAt)}</p>
                                </div>
                                {action.completionNotes && (
                                    <p className="mt-3 rounded-md bg-slate-50 p-3 text-sm text-slate-600">
                                        {action.completionNotes}
                                    </p>
                                )}
                                {action.verifiedByUserId && (
                                    <p className="mt-2 text-xs text-slate-500">
                                        Verified by {getUserName(users, action.verifiedByUserId)}
                                        {action.verifiedAt
                                            ? ` · ${formatDate(action.verifiedAt)}`
                                            : ''}
                                    </p>
                                )}
                                {renderEvidenceList(action.evidenceIds ?? [])}
                            </article>
                        ))}
                    </div>
                )}
            </Section>

            <Section
                title="Observations"
                description={`${inspection.observations.length} observation(s) recorded`}
            >
                {inspection.observations.length === 0 ? (
                    <EmptyState>No observations were recorded.</EmptyState>
                ) : (
                    <div className="space-y-3">
                        {inspection.observations.map(observation => (
                            <article
                                key={observation.id}
                                className="rounded-lg border border-slate-100 p-4"
                            >
                                <p className="text-sm text-slate-700">
                                    {observation.description}
                                </p>
                                <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-500">
                                    <span>{observation.location || 'Location not specified'}</span>
                                    <span>
                                        Reported by {getUserName(users, observation.reportedByUserId)}
                                    </span>
                                    <span>{formatDate(observation.createdAt)}</span>
                                </div>
                                {renderEvidenceList(observation.evidenceIds ?? [])}
                            </article>
                        ))}
                    </div>
                )}
            </Section>

            <ImageLightboxModal
                images={lightboxState?.images || []}
                currentIndex={lightboxState?.index ?? 0}
                isOpen={Boolean(lightboxState && lightboxState.images.length > 0)}
                onClose={() => setLightboxState(null)}
                onChangeIndex={index =>
                    setLightboxState(prev => (prev ? { ...prev, index } : null))
                }
            />
        </div>
    )
}

export default InspectionDetail
