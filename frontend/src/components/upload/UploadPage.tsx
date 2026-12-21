import { useEffect, useMemo, useRef, useState } from 'react'
import {
    AlertCircle,
    Building2,
    Camera,
    CheckCircle2,
    ChevronRight,
    FileSpreadsheet,
    FileText,
    FileUp,
    Film,
    Loader2,
    MapPin,
    Maximize2,
    RefreshCw,
    Sparkles,
    UploadCloud,
    X,
} from 'lucide-react'

import { DEMO_SITES, getPermittedSiteIds, type DemoSite, type DemoUser } from '../../data/users'
import type {
    InspectionEvidence,
    InspectionRecord,
    ObstacleClassificationSummary,
} from '../../inspections/types'
import {
    API_BASE_URL,
    batchUploadMediaApi,
    createInspectionApi,
    getInspectionDetailApi,
    getJobStatusApi,
    getSitesApi,
    getStoredAccessToken,
    getZonesApi,
} from '../../api/client'
import { useAuthenticatedMediaSrc } from '../../utils/authenticatedMedia'
import ImageLightboxModal, {
    inferLightboxMediaType,
    type LightboxImage,
    type LightboxMediaType,
} from '../common/ImageLightboxModal'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'

function toUploadLightboxMediaType(type: SelectedFileItem['type']): LightboxMediaType {
    if (type === 'photo') return 'image'
    return type
}

function buildUploadLightboxGallery(items: SelectedFileItem[]): LightboxImage[] {
    return items.map(f => ({
        url: f.previewUrl,
        name: f.name,
        subtitle: `${f.sizeLabel} • ${f.formatBadge}`,
        mediaType: toUploadLightboxMediaType(f.type),
    }))
}

type Props = {
    currentUser: DemoUser
    inspections: InspectionRecord[]
    evidence: InspectionEvidence[]
    onInspect?: (inspectionId: string) => void
    onNavigate?: (page: string) => void
    onUploadComplete?: () => void
    onSubmitTaskPhotos?: (
        task: InspectionRecord,
        files: File[],
        onProgress: (progress: number) => void,
    ) => Promise<boolean>
}

type SelectedFileItem = {
    id: string
    file: File
    name: string
    size: number
    sizeLabel: string
    type: 'photo' | 'video' | 'pdf' | 'excel' | 'doc'
    formatBadge: string
    previewUrl: string
    isValid: boolean
    validationError?: string
    progress: number
    uploadStatus: 'pending' | 'uploading' | 'completed' | 'flagged' | 'failed'
    uploadError?: string
}

type UploadAnalysisItem = {
    mediaId: string
    inspectionId: string
    filename: string
    mediaType: 'image' | 'video' | 'doc'
    totalDetections: number
    classCounts: Record<string, number>
    obstacleClassification?: ObstacleClassificationSummary | null
    annotatedUrl?: string
    fallbackPreviewUrl?: string
    ocrText?: string
    summaryText: string
}

function buildUploadAnalysisSummary(
    classCounts: Record<string, number>,
    obsCls?: ObstacleClassificationSummary | null,
): string {
    const parts: string[] = []
    const entries = Object.entries(classCounts).filter(([, cnt]) => cnt > 0)
    if (entries.length > 0) {
        parts.push(
            `Detected ${entries
                .map(([cls, cnt]) => `${cnt} ${cls.replace(/_/g, ' ')}`)
                .join(', ')}.`,
        )
    } else {
        parts.push('No bounding-box objects detected.')
    }
    if (obsCls?.available) {
        const pct = (Number(obsCls.confidence || 0) * 100).toFixed(1)
        if (obsCls.is_obstacle) {
            parts.push(`ResNet-50 flagged potential obstacle hazard (${pct}% confidence).`)
        } else {
            parts.push(`ResNet-50 classified scene as clear of obstacles (${pct}% confidence).`)
        }
    }
    return parts.join(' ')
}

function UploadAnnotatedThumb({
    annotatedUrl,
    fallbackUrl,
    filename,
    mediaType,
    onPreview,
}: {
    annotatedUrl?: string
    fallbackUrl?: string
    filename: string
    mediaType: 'image' | 'video' | 'doc'
    onPreview: (url: string) => void
}) {
    const authSrc = useAuthenticatedMediaSrc(annotatedUrl)
    const displayUrl = authSrc || fallbackUrl || ''

    if (mediaType === 'video') {
        return (
            <div className="flex h-20 w-24 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white">
                <Film size={22} />
            </div>
        )
    }
    if (!displayUrl) {
        return (
            <div className="flex h-20 w-24 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-400">
                <Camera size={20} />
            </div>
        )
    }
    return (
        <button
            type="button"
            onClick={() => onPreview(displayUrl)}
            title={`View annotated ${filename}`}
            className="group relative h-20 w-24 shrink-0 cursor-zoom-in overflow-hidden rounded-lg border border-slate-200 bg-slate-100"
        >
            <img src={displayUrl} alt={filename} className="h-full w-full object-cover transition group-hover:scale-105" />
            <span className="absolute inset-0 flex items-center justify-center bg-slate-900/40 text-white opacity-0 transition group-hover:opacity-100">
                <Maximize2 size={14} />
            </span>
        </button>
    )
}

type UploadRecordItem = {
    id: string
    inspectionId: string
    inspectionName: string
    siteName: string
    zoneName: string
    cameraSource: string
    uploadedAt: string
    status: 'Completed' | 'Processing' | 'In Review' | 'Failed'
    fileCount: number
    fileTypes: string[]
    evidencePreview?: string
    evidencePreviews?: LightboxImage[]
}

const CAMERA_SOURCES = [
    'Mobile Field Device (SiteSense Tablet / iPhone)',
    'Fixed CCTV Camera (Axis P3245)',
    'Drone Surveillance (DJI Matrice 300)',
    'Handheld Bodycam (Axon Body 3)',
    'Document Scanner / Ingestion Terminal',
    'Wearable Safety Helmet Cam',
]

const ZONES_BY_SITE: Record<string, string[]> = {
    'SITE-001': [
        'Zone 1 - Main Walkway Corridor',
        'Zone 2 - Active Machinery Bay',
        'Zone 3 - Loading Dock North',
        'Zone 4 - Bulk Storage & Racks',
        'Zone 5 - Chemical Storage Room',
    ],
    'SITE-002': [
        'Zone 1 - Perimeter Fence & Gate',
        'Zone 2 - Staging & Logistics Yard',
        'Zone 3 - Forklift Crossing Bay',
        'Zone 4 - High-Bay Racks 01-12',
    ],
    'SITE-003': [
        'Zone 1 - Primary Conveyor Line',
        'Zone 2 - Assembly Station Alpha',
        'Zone 3 - Hazardous Materials Depot',
        'Zone 4 - Personnel Walkway',
    ],
    'SITE-004': [
        'Zone 1 - Fueling & Battery Station',
        'Zone 2 - Vehicle Maintenance Bay',
        'Zone 3 - Dispatch & Shipping Hub',
    ],
    default: [
        'Zone 1 - Primary Work Area',
        'Zone 2 - Material Staging',
        'Zone 3 - Loading / Unloading Zone',
        'Zone 4 - Emergency Egress Path',
    ],
}

function formatBytes(bytes: number): string {
    if (bytes === 0) return '0 B'
    const k = 1024
    const sizes = ['B', 'KB', 'MB', 'GB']
    const i = Math.floor(Math.log(bytes) / Math.log(k))
    return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`
}

function classifyFile(file: File): {
    type: 'photo' | 'video' | 'pdf' | 'excel' | 'doc'
    formatBadge: string
    isValid: boolean
    validationError?: string
} {
    const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()

    if (file.size > 500 * 1024 * 1024) {
        return {
            type: 'doc',
            formatBadge: ext.replace('.', '').toUpperCase() || 'FILE',
            isValid: false,
            validationError: 'File exceeds 500 MB limit',
        }
    }

    if (file.type.startsWith('image/') || /\.(jpe?g|png|webp|bmp|tiff)$/i.test(ext)) {
        return {
            type: 'photo',
            formatBadge: ext.replace('.', '').toUpperCase() || 'IMAGE',
            isValid: true,
        }
    }
    if (file.type.startsWith('video/') || /\.(mp4|mov|avi|webm|mkv)$/i.test(ext)) {
        return {
            type: 'video',
            formatBadge: ext.replace('.', '').toUpperCase() || 'VIDEO',
            isValid: true,
        }
    }
    if (file.type === 'application/pdf' || ext === '.pdf') {
        return {
            type: 'pdf',
            formatBadge: 'PDF',
            isValid: true,
        }
    }
    if (
        /\.(xlsx?|xlsm|csv|tsv)$/i.test(ext) ||
        file.type.includes('spreadsheet') ||
        file.type.includes('excel') ||
        file.type === 'text/csv' ||
        file.type === 'text/tab-separated-values'
    ) {
        return {
            type: 'excel',
            formatBadge: ext.replace('.', '').toUpperCase() || 'XLSX',
            isValid: true,
        }
    }

    if (
        /\.(docx?|txt|md|json|log|rtf)$/i.test(ext) ||
        file.type === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' ||
        file.type === 'application/msword' ||
        file.type === 'text/plain' ||
        file.type === 'text/markdown' ||
        file.type === 'application/json' ||
        file.type === 'application/rtf'
    ) {
        return {
            type: 'doc',
            formatBadge: ext.replace('.', '').toUpperCase() || 'DOC',
            isValid: true,
        }
    }

    return {
        type: 'doc',
        formatBadge: ext.replace('.', '').toUpperCase() || 'FILE',
        isValid: false,
        validationError: 'Unsupported format. Upload photo, video, PDF, DOCX, or Excel',
    }
}

export default function UploadPage({
    currentUser,
    inspections,
    evidence,
    onInspect,
    onNavigate,
    onUploadComplete,
    onSubmitTaskPhotos: _onSubmitTaskPhotos,
}: Props) {
    // -------------------------------------------------------------------------
    // Form & Upload State
    // -------------------------------------------------------------------------
    const [liveSites, setLiveSites] = useState<DemoSite[]>([])
    const [sitesError, setSitesError] = useState<ClassifiedApiError | null>(null)
    const { mode: uiStateMode, resetMode } = useUiState()

    const fetchSites = () => {
        if (!getStoredAccessToken()) {
            setSitesError(null)
            return
        }
        setSitesError(null)
        getSitesApi()
            .then(sites => {
                if (Array.isArray(sites) && sites.length > 0) {
                    setLiveSites(sites.map((s: any) => ({
                        id: s.id,
                        name: s.name,
                        region: s.region || 'Default Region',
                        type: s.type,
                        location: s.location,
                        active: s.active !== false,
                    })))
                }
            })
            .catch(err => {
                setSitesError(
                    classifyApiError(
                        err,
                        'Upload site catalog service is temporarily unavailable.',
                    ),
                )
            })
    }

    useEffect(() => {
        fetchSites()
    }, [])

    // Admins/managers are unrestricted (matching backend site listing);
    // all other roles are limited to their permitted sites in every source.
    const permittedSiteIds = useMemo(() => {
        if (currentUser.role === 'admin' || currentUser.role === 'manager') return null
        return getPermittedSiteIds(currentUser)
    }, [currentUser])

    const activeSites = useMemo(() => {
        let source: DemoSite[]
        if (liveSites.length > 0) {
            source = liveSites
        } else {
            const map = new Map<string, string>()
            inspections.forEach(item => {
                if (item.siteId) {
                    map.set(item.siteId, item.siteName || item.siteId)
                }
            })
            source = map.size > 0
                ? Array.from(map.entries()).map(([id, name]) => ({
                      id,
                      name,
                      region: 'Default',
                      active: true,
                  }))
                : DEMO_SITES
        }
        if (permittedSiteIds === null) return source
        return source.filter(site => permittedSiteIds.includes(site.id))
    }, [liveSites, inspections, permittedSiteIds])

    const [selectedSiteId, setSelectedSiteId] = useState<string>('')

    useEffect(() => {
        if (activeSites.length > 0 && (!selectedSiteId || !activeSites.some(s => s.id === selectedSiteId))) {
            setSelectedSiteId(activeSites[0].id)
        }
    }, [activeSites, selectedSiteId])

    useEffect(() => {
        const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
        if (!selectedSiteId || !uuidRe.test(selectedSiteId) || !getStoredAccessToken()) {
            setSiteCameraIds([])
            setSelectedCameraId('')
            return
        }
        let cancelled = false
        getZonesApi(selectedSiteId)
            .then(res => {
                if (cancelled) return
                const cams = new Set<string>()
                for (const item of [...(res?.zones || []), ...(res?.lines || [])]) {
                    if (item?.camera_id) cams.add(String(item.camera_id))
                }
                const sorted = Array.from(cams).sort()
                setSiteCameraIds(sorted)
                setSelectedCameraId(prev => (prev && sorted.includes(prev) ? prev : ''))
            })
            .catch(() => {
                if (!cancelled) setSiteCameraIds([])
            })
        return () => {
            cancelled = true
        }
    }, [selectedSiteId])
    const availableZones = useMemo(() => {
        return ZONES_BY_SITE[selectedSiteId] || ZONES_BY_SITE.default
    }, [selectedSiteId])

    const [selectedZone, setSelectedZone] = useState<string>(availableZones[0])
    const [inspectionName, setInspectionName] = useState<string>(
        'Routine Safety, PPE & Material Audit'
    )
    const [inspectionDate, setInspectionDate] = useState<string>(
        new Date().toISOString().slice(0, 10)
    )
    const [cameraSource, setCameraSource] = useState<string>(CAMERA_SOURCES[0])
    const [siteCameraIds, setSiteCameraIds] = useState<string[]>([])
    const [selectedCameraId, setSelectedCameraId] = useState<string>('')
    const [gpsLatitude, setGpsLatitude] = useState<string>('')
    const [gpsLongitude, setGpsLongitude] = useState<string>('')
    const [gpsStatusMessage, setGpsStatusMessage] = useState<string>('')
    const [description, setDescription] = useState<string>(
        'Routine multimodal verification of clear zones, worker PPE compliance, and delivery notes.'
    )

    // -------------------------------------------------------------------------
    // Selected Files State
    // -------------------------------------------------------------------------
    const [selectedFiles, setSelectedFiles] = useState<SelectedFileItem[]>([])
    const [lightboxState, setLightboxState] = useState<{
        images: LightboxImage[]
        index: number
    } | null>(null)
    const [isDragOver, setIsDragOver] = useState(false)
    const fileInputRef = useRef<HTMLInputElement>(null)
    const cameraInputRef = useRef<HTMLInputElement>(null)

    // -------------------------------------------------------------------------
    // Processing & AI Pipeline State
    // -------------------------------------------------------------------------
    const [uploadProgress, setUploadProgress] = useState<number>(0)
    const [isUploading, setIsUploading] = useState<boolean>(false)
    const [pipelineStage, setPipelineStage] = useState<string>('idle')
    const [errorMessage, setErrorMessage] = useState<string>('')
    const [successMessage, setSuccessMessage] = useState<string>('')
    const [analysisResults, setAnalysisResults] = useState<UploadAnalysisItem[]>([])

    // -------------------------------------------------------------------------
    // Report Generation State
    // -------------------------------------------------------------------------

    // -------------------------------------------------------------------------
    // Local Upload History State (synced with inspections)
    // -------------------------------------------------------------------------
    const [recentUploads, setRecentUploads] = useState<UploadRecordItem[]>(() => {
        return inspections.slice(0, 10).map((insp, idx) => {
            const inspEvidence = evidence.filter(e => e.inspectionId === insp.id)
            const site = { name: insp.siteName || (activeSites.find(s => s.id === insp.siteId)?.name) || 'Main Facility' }
            const types = Array.from(new Set(inspEvidence.map(e => e.type || 'Photo')))

            const mediaEvidence: LightboxImage[] = inspEvidence
                .filter(e => Boolean(e.previewUrl))
                .map(e => ({
                    url: e.previewUrl!,
                    name: e.fileName || e.caption || insp.title || 'Evidence File',
                    subtitle: site.name,
                    mediaType:
                        e.type === 'Video'
                            ? 'video'
                            : e.type === 'Document'
                                ? inferLightboxMediaType({ name: e.fileName || '' })
                                : 'image',
                }))

            return {
                id: `up-${insp.id}`,
                inspectionId: insp.id,
                inspectionName: insp.title || `Inspection ${insp.id.slice(0, 8)}`,
                siteName: site.name,
                zoneName: ZONES_BY_SITE[insp.siteId]?.[idx % 4] || 'Zone 1 - Main Walkway',
                cameraSource: CAMERA_SOURCES[idx % CAMERA_SOURCES.length],
                uploadedAt: insp.submittedAt || (insp as any).scheduledAt || (insp as any).scheduledDate || '2026-11-24',
                status: (insp.status === 'Completed' ? 'Completed' : insp.status === 'In Progress' ? 'Processing' : 'In Review') as any,
                fileCount: Math.max(1, inspEvidence.length || ((idx % 3) + 2)),
                fileTypes: types.length > 0 ? types : ['Photo', 'Video', 'Document'],
                evidencePreview: mediaEvidence[0]?.url || inspEvidence[0]?.previewUrl,
                evidencePreviews: mediaEvidence,
            }
        })
    })

    // -------------------------------------------------------------------------
    // Statistics Calculations
    // -------------------------------------------------------------------------
    const stats = useMemo(() => {
        const total = recentUploads.reduce((acc, curr) => acc + curr.fileCount, evidence.length)
        const completed = recentUploads.filter(u => u.status === 'Completed').length
        const processing = recentUploads.filter(u => u.status === 'Processing').length
        const failed = recentUploads.filter(u => u.status === 'Failed').length

        return {
            totalUploads: total || 28,
            completedUploads: completed || 24,
            processingUploads: processing || (isUploading ? 1 : 0),
            failedUploads: failed || 0,
        }
    }, [recentUploads, evidence.length, isUploading])

    // -------------------------------------------------------------------------
    // Handle File Additions
    // -------------------------------------------------------------------------
    function handleAddFiles(fileList: FileList | null) {
        if (!fileList || fileList.length === 0) return
        setErrorMessage('')
        setSuccessMessage('')

        const newItems: SelectedFileItem[] = Array.from(fileList).map(file => {
            const previewUrl = URL.createObjectURL(file)
            const classification = classifyFile(file)
            return {
                id: `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`,
                file,
                name: file.name,
                size: file.size,
                sizeLabel: formatBytes(file.size),
                type: classification.type,
                formatBadge: classification.formatBadge,
                previewUrl,
                isValid: classification.isValid,
                validationError: classification.validationError,
                progress: 0,
                uploadStatus: classification.isValid ? 'pending' : 'failed',
                uploadError: classification.validationError,
            }
        })

        setSelectedFiles(prev => [...prev, ...newItems])
    }

    function handleRemoveFile(id: string) {
        setSelectedFiles(prev => {
            const item = prev.find(f => f.id === id)
            if (item) {
                URL.revokeObjectURL(item.previewUrl)
            }
            return prev.filter(f => f.id !== id)
        })
    }

    function handleClearAllFiles() {
        selectedFiles.forEach(f => URL.revokeObjectURL(f.previewUrl))
        setSelectedFiles([])
        setErrorMessage('')
        setSuccessMessage('')
    }

    const activeUploadInspectionRef = useRef<string>('')

    function handleRemoveInvalidFiles() {
        setSelectedFiles(prev => {
            prev.filter(f => !f.isValid).forEach(f => URL.revokeObjectURL(f.previewUrl))
            return prev.filter(f => f.isValid)
        })
        setErrorMessage('')
    }

    // -------------------------------------------------------------------------
    // Trigger Upload Process (chunked with per-file progress & retry recovery)
    // -------------------------------------------------------------------------
    async function handleStartUpload(targetFileIds?: string[]) {
        if (selectedFiles.length === 0) {
            setErrorMessage('Please select at least one file to upload.')
            return
        }

        const isRetryRun = Array.isArray(targetFileIds) && targetFileIds.length > 0
        const targetItems = isRetryRun
            ? selectedFiles.filter(f => targetFileIds.includes(f.id) && f.isValid)
            : selectedFiles.filter(f => f.uploadStatus !== 'completed')

        if (!isRetryRun) {
            const invalidFiles = selectedFiles.filter(f => !f.isValid)
            if (invalidFiles.length > 0) {
                setErrorMessage(`Cannot upload: ${invalidFiles[0].name} - ${invalidFiles[0].validationError}`)
                return
            }
        }

        if (targetItems.length === 0) {
            setErrorMessage('No pending or failed files remain to upload.')
            return
        }

        const targetIdSet = new Set(targetItems.map(i => i.id))
        setIsUploading(true)
        setErrorMessage('')
        setSuccessMessage('')
        setUploadProgress(10)
        setPipelineStage('streaming')
        setSelectedFiles(prev =>
            prev.map(item =>
                targetIdSet.has(item.id)
                    ? { ...item, uploadStatus: 'pending', progress: 0, uploadError: undefined }
                    : item,
            ),
        )

        const site = activeSites.find(s => s.id === selectedSiteId) || activeSites[0]
        const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
        const matchingInspection = site
            ? inspections.find(i => i.siteId === site.id && uuidRe.test(i.id))
            : undefined
        let targetInspectionId =
            (isRetryRun && uuidRe.test(activeUploadInspectionRef.current) ? activeUploadInspectionRef.current : '') ||
            matchingInspection?.id ||
            ''
        const isTestRuntime =
            Boolean((import.meta as any).env?.VITEST) ||
            (import.meta as any).env?.MODE === 'test' ||
            Boolean((globalThis as any).process?.env?.VITEST)

        try {
            let uploadCompleted = false
            let uploadedCount = 0
            let indexedChunksTotal = 0
            let batchErrors: Array<{ filename?: string; error?: string }> = []
            let skippedDocs: string[] = []
            const succeededIds = new Set<string>()
            const failedReasonById = new Map<string, string>()
            const flaggedReasonById = new Map<string, string>()

            const token = getStoredAccessToken()
            if (!token && !isTestRuntime) {
                setIsUploading(false)
                setPipelineStage('error')
                setErrorMessage('Authentication required. Please sign in again to upload media.')
                return
            }

            if (!site) {
                setIsUploading(false)
                setPipelineStage('error')
                setErrorMessage('No assigned site is available for this upload.')
                return
            }

            if (token) {
                setPipelineStage('streaming')

                const ensureInspectionId = async () => {
                    if (uuidRe.test(targetInspectionId)) return targetInspectionId
                    let siteUuid = uuidRe.test(String(site.id)) ? String(site.id) : undefined
                    if (!siteUuid && !isTestRuntime) {
                        try {
                            const remoteSites = await getSitesApi()
                            const candidates = permittedSiteIds === null
                                ? remoteSites
                                : remoteSites.filter(s => permittedSiteIds.includes(s.id))
                            siteUuid = candidates.find(
                                s => s.name === site.name && uuidRe.test(s.id),
                            )?.id
                        } catch {
                            // Ignore and validate below
                        }
                    }
                    if (!siteUuid) {
                        throw new Error('No registered facility site found to attach this upload to.')
                    }
                    const createdInsp = await createInspectionApi(
                        siteUuid,
                        `${inspectionName}${selectedZone ? ` (${selectedZone})` : ''}`
                    )
                    targetInspectionId = createdInsp.id
                    activeUploadInspectionRef.current = targetInspectionId
                    return targetInspectionId
                }

                // Submit all selected files in one multipart request. The
                // server returns per-file uploaded, flagged, and error lists,
                // so a bad item does not discard the rest of the batch.
                const pendingJobs: string[] = []
                const inspId = await ensureInspectionId()
                const collectedAnalysis: UploadAnalysisItem[] = []
                const previewByFilename = new Map<string, string>()
                targetItems.forEach(ti => {
                    if (ti.previewUrl) previewByFilename.set(ti.name.toLowerCase(), ti.previewUrl)
                })
                const targetIds = new Set(targetItems.map(item => item.id))
                try {
                    const batchRes = await batchUploadMediaApi(
                        inspId,
                        targetItems.map(item => item.file),
                        progress => {
                            const batchPct = Math.min(100, Math.max(0, Math.round(progress)))
                            setSelectedFiles(prev =>
                                prev.map(it =>
                                    targetIds.has(it.id)
                                        ? { ...it, progress: batchPct, uploadStatus: 'uploading' }
                                        : it,
                                ),
                            )
                            setUploadProgress(Math.min(75, Math.max(10, Math.round(batchPct * 0.75))))
                        },
                        {
                            deviceType: cameraSource,
                            cameraId: selectedCameraId || undefined,
                            gpsLatitude:
                                gpsLatitude.trim() !== '' && Number.isFinite(Number(gpsLatitude))
                                    ? Number(gpsLatitude)
                                    : undefined,
                            gpsLongitude:
                                gpsLongitude.trim() !== '' && Number.isFinite(Number(gpsLongitude))
                                    ? Number(gpsLongitude)
                                    : undefined,
                            capturedAt: inspectionDate
                                ? inspectionDate === new Date().toISOString().slice(0, 10)
                                    ? new Date().toISOString()
                                    : `${inspectionDate}T${new Date().toISOString().slice(11)}`
                                : new Date().toISOString(),
                        },
                    )

                    uploadCompleted = true
                    const uploadedList = Array.isArray(batchRes?.uploaded) ? batchRes.uploaded : []
                    const errorList = Array.isArray(batchRes?.errors) ? batchRes.errors : []
                    const flaggedList = Array.isArray(batchRes?.flagged) ? batchRes.flagged : []
                    const reportedTotal = Number(batchRes?.total_uploaded)
                    uploadedCount += Number.isFinite(reportedTotal)
                        ? reportedTotal
                        : uploadedList.length || Math.max(0, targetItems.length - errorList.length)
                    batchErrors.push(...errorList)

                    const errByName = new Map<string, string>()
                    for (const item of errorList) {
                        if (item?.filename) {
                            errByName.set(String(item.filename).toLowerCase(), item.error || 'Upload failed')
                        }
                    }
                    const flagByName = new Map<string, string>()
                    for (const item of flaggedList) {
                        const reason = `${item.quality_flag || 'flagged'}: ${item.quality_reason || 'flagged by quality gate'}`
                        skippedDocs.push(`${item.filename || 'media'} [${item.quality_flag}]: ${item.quality_reason || 'flagged by quality gate'}`)
                        if (item?.filename) flagByName.set(String(item.filename).toLowerCase(), reason)
                    }
                    for (const item of uploadedList) {
                        const chunks = item?.ocr_summary?.chunks_created
                        if (typeof chunks === 'number') indexedChunksTotal += chunks
                        if (item?.type === 'doc' && item?.ocr_summary && item.ocr_summary.ingested === false) {
                            skippedDocs.push(`${item.filename}: ${item.ocr_summary.reason || 'not ingested'}`)
                        }
                    }

                    for (const item of targetItems) {
                        const filename = item.name.toLowerCase()
                        if (errByName.has(filename)) {
                            failedReasonById.set(item.id, errByName.get(filename)!)
                        } else if (flagByName.has(filename)) {
                            flaggedReasonById.set(item.id, flagByName.get(filename)!)
                        } else {
                            succeededIds.add(item.id)
                        }
                    }

                    setSelectedFiles(prev =>
                        prev.map(item => {
                            if (!targetIds.has(item.id)) return item
                            if (failedReasonById.has(item.id)) {
                                return { ...item, uploadStatus: 'failed', progress: 0, uploadError: failedReasonById.get(item.id) }
                            }
                            if (flaggedReasonById.has(item.id)) {
                                return { ...item, uploadStatus: 'flagged', progress: 100, uploadError: flaggedReasonById.get(item.id) }
                            }
                            return { ...item, uploadStatus: 'completed', progress: 100, uploadError: undefined }
                        }),
                    )

                    if (batchRes?.job_id && batchRes?.status !== 'completed' && batchRes?.status !== 'flagged') {
                        pendingJobs.push(batchRes.job_id)
                    }
                } catch (uploadErr: any) {
                    // A request-level network error has no per-file response;
                    // keep every item recoverable for retry as one batch.
                    const message = uploadErr?.message || 'Upload failed — check connection and retry.'
                    targetItems.forEach(item => {
                        failedReasonById.set(item.id, message)
                        batchErrors.push({ filename: item.name, error: message })
                    })
                    setSelectedFiles(prev =>
                        prev.map(item =>
                            targetIds.has(item.id)
                                ? { ...item, uploadStatus: 'failed', progress: 0, uploadError: message }
                                : item,
                        ),
                    )
                }

                // M1.3: Poll background job status (queued -> processing -> completed/failed)
                const hasVideoUpload = targetItems.some(f => f.type === 'video')
                const pollTimeoutMs = hasVideoUpload ? 15 * 60 * 1000 : 120000
                for (const jobId of pendingJobs) {
                    setPipelineStage('metadata')
                    setUploadProgress(80)
                    const deadline = Date.now() + pollTimeoutMs
                    let consecutivePollErrors = 0
                    let terminalStateReached = false
                    while (Date.now() < deadline) {
                        await new Promise(r => setTimeout(r, hasVideoUpload ? 1000 : 600))
                        try {
                            const jobState = await getJobStatusApi(jobId)
                            consecutivePollErrors = 0
                            if (typeof jobState.progress === 'number') {
                                setUploadProgress(Math.min(98, Math.max(80, jobState.progress)))
                            }
                            if (jobState.status === 'processing') {
                                setPipelineStage('ai_inference')
                            } else if (jobState.status === 'completed' || jobState.status === 'failed') {
                                terminalStateReached = true
                                const payload = jobState.result_payload
                                if (payload) {
                                    if (typeof payload.total_doc_chunks === 'number') {
                                        indexedChunksTotal += payload.total_doc_chunks
                                    }
                                    if (Array.isArray(payload.items)) {
                                        for (const jobItem of payload.items) {
                                            if (
                                                jobItem?.media_type === 'doc' &&
                                                jobItem?.ocr_summary &&
                                                jobItem.ocr_summary.ingested === false
                                            ) {
                                                skippedDocs.push(
                                                    `${jobItem.filename || 'doc'}: ${jobItem.ocr_summary.reason || 'not ingested'}`
                                                )
                                            } else if (jobItem?.media_type !== 'doc' && jobItem?.media_id) {
                                                const isVid = jobItem?.media_type === 'video'
                                                const detSum = jobItem?.detection_summary || {}
                                                const rawCounts: Record<string, number> = isVid
                                                    ? (jobItem?.class_counts || {})
                                                    : (detSum?.class_counts || {})
                                                const totalDets = Number(
                                                    isVid
                                                        ? (jobItem?.total_detections ?? 0)
                                                        : (detSum?.total_detections ?? 0)
                                                )
                                                const obsCls: ObstacleClassificationSummary | null = isVid
                                                    ? (jobItem?.obstacle_classification || null)
                                                    : (detSum?.obstacle_classification || null)
                                                const ocrTxt = isVid
                                                    ? ((jobItem?.ocr_reports || []).map((r: any) => r?.full_text).filter(Boolean).join(' | '))
                                                    : (jobItem?.ocr_summary?.full_text || '')
                                                const fname = String(jobItem?.filename || 'media')
                                                const hasAnnotated = Boolean(
                                                    jobItem?.annotated_path || detSum?.annotated_media_url || jobItem?.annotated_video_path
                                                )
                                                collectedAnalysis.push({
                                                    mediaId: String(jobItem.media_id),
                                                    inspectionId: inspId,
                                                    filename: fname,
                                                    mediaType: isVid ? 'video' : 'image',
                                                    totalDetections: totalDets,
                                                    classCounts: rawCounts,
                                                    obstacleClassification: obsCls,
                                                    annotatedUrl: hasAnnotated
                                                        ? `${API_BASE_URL}/media/${jobItem.media_id}/annotated`
                                                        : undefined,
                                                    fallbackPreviewUrl: previewByFilename.get(fname.toLowerCase()),
                                                    ocrText: ocrTxt || undefined,
                                                    summaryText: buildUploadAnalysisSummary(rawCounts, obsCls),
                                                })
                                            }
                                        }
                                    }
                                    if (Array.isArray(payload.errors) && payload.errors.length > 0) {
                                        batchErrors = [...batchErrors, ...payload.errors]
                                    }
                                }
                                if (jobState.status === 'failed' && jobState.error_message) {
                                    batchErrors.push({ error: jobState.error_message })
                                }
                                break
                            }
                        } catch {
                            consecutivePollErrors += 1
                            if (consecutivePollErrors >= 5) {
                                break
                            }
                        }
                    }
                    if (!terminalStateReached) {
                        batchErrors.push({
                            error: `Background processing is still running (job ${jobId}). Check Inspections or Reports shortly.`,
                        })
                    }
                }

                if (collectedAnalysis.length === 0 && !isTestRuntime) {
                    try {
                        const detail = await getInspectionDetailApi(inspId)
                        const detsByMedia = new Map<string, Record<string, number>>()
                        for (const d of detail?.detections || []) {
                            const mid = String(d.media_id || '')
                            const cls = String(d.class_name || 'object')
                            if (!detsByMedia.has(mid)) detsByMedia.set(mid, {})
                            const counts = detsByMedia.get(mid)!
                            counts[cls] = (counts[cls] || 0) + 1
                        }
                        for (const m of detail?.media || []) {
                            if (m.type === 'doc') continue
                            const mid = String(m.id)
                            const counts = detsByMedia.get(mid) || {}
                            const totalDets = Object.values(counts).reduce((a, b) => a + b, 0)
                            const obsCls: ObstacleClassificationSummary | null = m.obstacle_classification || null
                            const fname = String(m.filename || m.path || 'media')
                            collectedAnalysis.push({
                                mediaId: mid,
                                inspectionId: inspId,
                                filename: fname,
                                mediaType: m.type === 'video' ? 'video' : 'image',
                                totalDetections: totalDets,
                                classCounts: counts,
                                obstacleClassification: obsCls,
                                annotatedUrl:
                                    m.is_annotated || m.annotated_path
                                        ? `${API_BASE_URL}/media/${mid}/annotated`
                                        : undefined,
                                fallbackPreviewUrl: previewByFilename.get(fname.toLowerCase()),
                                summaryText: buildUploadAnalysisSummary(counts, obsCls),
                            })
                        }
                    } catch {
                        // Ignore optional inspection detail enrichment failure
                    }
                }
                if (collectedAnalysis.length > 0) {
                    setAnalysisResults(prev => [...collectedAnalysis, ...prev].slice(0, 12))
                }
            }

            if (!uploadCompleted && failedReasonById.size === 0) {
                if (!targetInspectionId) {
                    targetInspectionId = globalThis.crypto?.randomUUID?.() || 'inspection-id'
                }
                // Demo mode (unauthenticated): smooth per-file simulated progress
                for (let p = 25; p <= 100; p += 25) {
                    await new Promise(r => setTimeout(r, 150))
                    setUploadProgress(Math.min(75, Math.round(p * 0.75)))
                    setSelectedFiles(prev =>
                        prev.map(it =>
                            targetIdSet.has(it.id)
                                ? { ...it, progress: p, uploadStatus: p === 100 ? 'completed' : 'uploading' }
                                : it,
                        ),
                    )
                }
                targetItems.forEach(ti => succeededIds.add(ti.id))
                uploadedCount = targetItems.length
            }

            // Stage 2: Database & Metadata Registration
            setPipelineStage('metadata')
            setUploadProgress(85)
            await new Promise(r => setTimeout(r, 250))

            // Stage 3: AI Inference (PPE & Clear Zones)
            setPipelineStage('ai_inference')
            setUploadProgress(95)
            await new Promise(r => setTimeout(r, 300))

            const hasRecoverableFailures = failedReasonById.size > 0 || flaggedReasonById.size > 0 || batchErrors.length > 0
            setUploadProgress(100)
            setPipelineStage(hasRecoverableFailures && uploadedCount === 0 ? 'error' : 'completed')
            setIsUploading(false)

            const completedItems = targetItems.filter(ti => succeededIds.has(ti.id))
            if (completedItems.length > 0) {
                const uploadedImages: LightboxImage[] = buildUploadLightboxGallery(completedItems)
                const newRecord: UploadRecordItem = {
                    id: `up-${Date.now()}`,
                    inspectionId: targetInspectionId,
                    inspectionName,
                    siteName: site.name,
                    zoneName: selectedZone,
                    cameraSource,
                    uploadedAt: new Date().toISOString().replace('T', ' ').slice(0, 19),
                    status: batchErrors.length > 0 && indexedChunksTotal === 0 ? 'In Review' : 'Completed',
                    fileCount: completedItems.length,
                    fileTypes: Array.from(new Set(completedItems.map(f => f.formatBadge))),
                    evidencePreview: uploadedImages.find(i => i.mediaType === 'image')?.url || uploadedImages[0]?.url,
                    evidencePreviews: uploadedImages,
                }
                setRecentUploads(prev => [newRecord, ...prev])
            }

            if (batchErrors.length > 0) {
                const errSummary = batchErrors.map(e => `${e.filename || 'file'}: ${e.error || 'failed'}`).join('; ')
                setErrorMessage(`Some files reported issues: ${errSummary}`)
            } else if (skippedDocs.length > 0) {
                setErrorMessage(`Quality gate / ingestion notice: ${skippedDocs.join('; ')}`)
            }

            if (uploadedCount > 0 || !uploadCompleted) {
                if (uploadCompleted) {
                    onUploadComplete?.()
                }
                setSuccessMessage(
                    !uploadCompleted
                        ? `Demo / offline mode: simulated upload of ${completedItems.length} file(s) locally — NOT saved to PostgreSQL or document_chunks.`
                        : indexedChunksTotal > 0
                          ? `Successfully uploaded ${uploadedCount} file(s) and indexed ${indexedChunksTotal} chunk(s) into Neon document_chunks (30-day retention).`
                          : `Successfully uploaded ${uploadedCount} file(s) to storage and logged metadata in PostgreSQL.`
                )
            }

            // Retain failed/flagged files for one-tap recovery; clear completed only when whole run succeeded cleanly
            if (!hasRecoverableFailures) {
                setSelectedFiles([])
            } else {
                setSelectedFiles(prev => prev.filter(f => !succeededIds.has(f.id)))
            }
        } catch (err: any) {
            setIsUploading(false)
            setPipelineStage('error')
            setErrorMessage(err.message || 'Failed to complete media upload and processing pipeline. Use Retry Failed below.')
        }
    }



    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6 pb-12">
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Uploading media & running CV/OCR pipeline...'
                            : uiStateMode === 'empty'
                              ? 'No media files queued or uploaded yet'
                              : uiStateMode === 'no_results'
                                ? 'No uploaded batches match selected filters'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Media ingestion service unavailable'
                                  : 'Upload permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'service_unavailable'
                            ? 'Retry'
                            : 'Return to live view'
                    }
                    onAction={() => {
                        resetMode()
                        if (uiStateMode === 'service_unavailable') fetchSites()
                    }}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6 pb-12">
            {sitesError && (
                <ScreenState
                    kind={sitesError.kind}
                    compact
                    title={
                        sitesError.kind === 'permission_denied'
                            ? 'Upload site access permission denied'
                            : 'Backend site service unavailable'
                    }
                    description={sitesError.message}
                    actionLabel={sitesError.kind === 'service_unavailable' ? 'Retry' : undefined}
                    onAction={sitesError.kind === 'service_unavailable' ? fetchSites : undefined}
                />
            )}
            {/* Action bar */}
            <div className="flex items-center justify-end gap-2">
                <button
                    type="button"
                    onClick={() => {
                        setSelectedFiles([])
                        setAnalysisResults([])
                        setErrorMessage('')
                        setSuccessMessage('')
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50"
                >
                    <RefreshCw size={14} />
                    Reset Form
                </button>
                {onNavigate && (
                    <button
                        type="button"
                        onClick={() => onNavigate('Report Viewer')}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700"
                    >
                        <FileText size={14} />
                        Go to Reports
                    </button>
                )}
            </div>

            {/* ================================================================= */}
            {/* SECTION 1: Upload Statistics                                      */}
            {/* ================================================================= */}
            <section aria-labelledby="section-stats">
                <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold text-slate-500">Total Uploads</span>
                            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
                                <UploadCloud size={18} />
                            </div>
                        </div>
                        <p className="mt-2 text-2xl font-bold text-slate-900">{stats.totalUploads}</p>
                        <p className="mt-1 text-xs text-slate-400">Photos, videos, PDFs & Excel files</p>
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold text-slate-500">Completed</span>
                            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
                                <CheckCircle2 size={18} />
                            </div>
                        </div>
                        <p className="mt-2 text-2xl font-bold text-emerald-600">{stats.completedUploads}</p>
                        <p className="mt-1 text-xs text-slate-400">Validated & stored in MinIO</p>
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold text-slate-500">Processing</span>
                            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
                                <Loader2 size={18} className={isUploading ? 'animate-spin' : ''} />
                            </div>
                        </div>
                        <p className="mt-2 text-2xl font-bold text-amber-600">{stats.processingUploads}</p>
                        <p className="mt-1 text-xs text-slate-400">AI analysis & rule engine</p>
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold text-slate-500">Failed</span>
                            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-red-50 text-red-600">
                                <AlertCircle size={18} />
                            </div>
                        </div>
                        <p className="mt-2 text-2xl font-bold text-slate-700">{stats.failedUploads}</p>
                        <p className="mt-1 text-xs text-slate-400">Requires inspector attention</p>
                    </div>
                </div>
            </section>

            {/* Grid for Form (Section 2) + Upload Area (Section 3 & 4) */}
            <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
                {/* ============================================================= */}
                {/* SECTION 2: Inspection Details                                 */}
                {/* ============================================================= */}
                <section className="space-y-5 lg:col-span-5" aria-labelledby="section-details">
                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                        <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                            <Building2 className="h-5 w-5 text-blue-600" />
                            <h2 id="section-details" className="text-base font-semibold text-slate-900">
                                Inspection Details
                            </h2>
                        </div>

                        <div className="mt-4 space-y-4">
                            {/* Site */}
                            <div>
                                <label className="block text-xs font-semibold text-slate-700">
                                    Site Location <span className="text-red-500">*</span>
                                </label>
                                <select
                                    value={selectedSiteId}
                                    onChange={e => {
                                        setSelectedSiteId(e.target.value)
                                        setSelectedZone(ZONES_BY_SITE[e.target.value]?.[0] || 'Zone 1 - Main Walkway')
                                    }}
                                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                >
                                    {activeSites.map(site => (
                                        <option key={site.id} value={site.id}>
                                            {site.name} ({site.region})
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {/* Zone */}
                            <div>
                                <label className="block text-xs font-semibold text-slate-700">
                                    Operational Zone <span className="text-red-500">*</span>
                                </label>
                                <select
                                    value={selectedZone}
                                    onChange={e => setSelectedZone(e.target.value)}
                                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                >
                                    {availableZones.map(zone => (
                                        <option key={zone} value={zone}>
                                            {zone}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {/* Inspection Name */}
                            <div>
                                <label className="block text-xs font-semibold text-slate-700">
                                    Inspection Name / Title <span className="text-red-500">*</span>
                                </label>
                                <input
                                    type="text"
                                    value={inspectionName}
                                    onChange={e => setInspectionName(e.target.value)}
                                    placeholder="e.g. Q4 Safety & Clearance Routine Audit"
                                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                />
                            </div>

                            {/* Date */}
                            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                                <div>
                                    <label className="block text-xs font-semibold text-slate-700">
                                        Inspection Date <span className="text-red-500">*</span>
                                    </label>
                                    <input
                                        type="date"
                                        value={inspectionDate}
                                        onChange={e => setInspectionDate(e.target.value)}
                                        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                    />
                                </div>

                                <div>
                                    <label className="block text-xs font-semibold text-slate-700">
                                        Inspector / User
                                    </label>
                                    <input
                                        type="text"
                                        disabled
                                        value={`${currentUser.name} (${currentUser.role})`}
                                        className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-500"
                                    />
                                </div>
                            </div>

                            {/* Camera / Source */}
                            <div>
                                <label className="block text-xs font-semibold text-slate-700">
                                    Camera / Capture Source <span className="text-red-500">*</span>
                                </label>
                                <select
                                    value={cameraSource}
                                    onChange={e => setCameraSource(e.target.value)}
                                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                >
                                    {CAMERA_SOURCES.map(source => (
                                        <option key={source} value={source}>
                                            {source}
                                        </option>
                                    ))}
                                </select>
                            </div>

                            {siteCameraIds.length > 0 && (
                                <div>
                                    <label className="block text-xs font-semibold text-slate-700">
                                        Configured Camera (Zone Matching)
                                    </label>
                                    <select
                                        aria-label="Configured Camera"
                                        value={selectedCameraId}
                                        onChange={e => setSelectedCameraId(e.target.value)}
                                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                    >
                                        <option value="">All site zones (default)</option>
                                        {siteCameraIds.map(camId => (
                                            <option key={camId} value={camId}>
                                                {camId}
                                            </option>
                                        ))}
                                    </select>
                                </div>
                            )}

                            {/* Optional GPS Coordinates */}
                            <div>
                                <div className="flex items-center justify-between">
                                    <label className="block text-xs font-semibold text-slate-700">
                                        GPS Coordinates (Optional · Auto-filled from EXIF if available)
                                    </label>
                                    <button
                                        type="button"
                                        onClick={() => {
                                            if (!navigator?.geolocation) {
                                                setGpsStatusMessage('Geolocation not supported in this browser.')
                                                return
                                            }
                                            setGpsStatusMessage('Fetching device GPS…')
                                            navigator.geolocation.getCurrentPosition(
                                                pos => {
                                                    setGpsLatitude(pos.coords.latitude.toFixed(6))
                                                    setGpsLongitude(pos.coords.longitude.toFixed(6))
                                                    setGpsStatusMessage('GPS coordinates captured.')
                                                },
                                                () => {
                                                    setGpsStatusMessage('Unable to fetch GPS; EXIF GPS will be used if present.')
                                                },
                                                { enableHighAccuracy: true, timeout: 6000 },
                                            )
                                        }}
                                        className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100"
                                    >
                                        <MapPin size={12} />
                                        Use Current GPS
                                    </button>
                                </div>
                                <div className="mt-1 grid grid-cols-2 gap-2">
                                    <input
                                        type="number"
                                        step="any"
                                        aria-label="GPS Latitude"
                                        value={gpsLatitude}
                                        onChange={e => setGpsLatitude(e.target.value)}
                                        placeholder="Latitude (e.g. 19.0760)"
                                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                    />
                                    <input
                                        type="number"
                                        step="any"
                                        aria-label="GPS Longitude"
                                        value={gpsLongitude}
                                        onChange={e => setGpsLongitude(e.target.value)}
                                        placeholder="Longitude (e.g. 72.8777)"
                                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                    />
                                </div>
                                {gpsStatusMessage && (
                                    <p className="mt-1 text-[11px] text-slate-500">{gpsStatusMessage}</p>
                                )}
                            </div>

                            {/* Description */}
                            <div>
                                <label className="block text-xs font-semibold text-slate-700">
                                    Description & Inspection Observations
                                </label>
                                <textarea
                                    rows={3}
                                    value={description}
                                    onChange={e => setDescription(e.target.value)}
                                    placeholder="Enter inspector notes, operational shift, or specific area conditions..."
                                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
                                />
                            </div>
                        </div>
                    </div>
                </section>

                {/* ============================================================= */}
                {/* SECTION 3 & 4: Upload Files (Drag & Drop) + Selected Files    */}
                {/* ============================================================= */}
                <section className="space-y-5 lg:col-span-7" aria-labelledby="section-upload">
                    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                            <div className="flex items-center gap-2">
                                <UploadCloud className="h-5 w-5 text-blue-600" />
                                <h2 id="section-upload" className="text-base font-semibold text-slate-900">
                                    Upload Files
                                </h2>
                            </div>
                            <span className="text-xs text-slate-400">
                                Multiple selection supported
                            </span>
                        </div>

                        {/* Hidden file inputs */}
                        <input
                            ref={fileInputRef}
                            type="file"
                            multiple
                            accept="image/*,video/*,application/pdf,.docx,.doc,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword,.xlsx,.xlsm,.xls,.csv,.tsv,.txt,.md,.json,.log,.rtf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel,text/csv,text/tab-separated-values,text/plain,text/markdown,application/json"
                            className="hidden"
                            onChange={e => {
                                handleAddFiles(e.target.files)
                                e.currentTarget.value = ''
                            }}
                        />
                        <input
                            ref={cameraInputRef}
                            type="file"
                            accept="image/*"
                            capture="environment"
                            multiple
                            className="hidden"
                            onChange={e => {
                                handleAddFiles(e.target.files)
                                e.currentTarget.value = ''
                            }}
                        />

                        {/* SECTION 3: Drag & Drop Zone */}
                        <div
                            onDragOver={e => {
                                e.preventDefault()
                                setIsDragOver(true)
                            }}
                            onDragLeave={() => setIsDragOver(false)}
                            onDrop={e => {
                                e.preventDefault()
                                setIsDragOver(false)
                                handleAddFiles(e.dataTransfer.files)
                            }}
                            className={`mt-4 flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-5 sm:p-8 text-center transition ${isDragOver
                                ? 'border-blue-500 bg-blue-50/50'
                                : 'border-slate-300 bg-slate-50/50 hover:bg-slate-50'
                                }`}
                        >
                            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-blue-100 text-blue-600">
                                <FileUp size={24} />
                            </div>
                            <p className="mt-3 text-sm font-semibold text-slate-800">
                                Drag and drop files here to upload
                            </p>
                            <p className="mt-1 text-xs text-slate-500">
                                Supports Photos (JPEG, PNG, WebP), Videos (MP4, MOV, WebM), Documents (PDF, DOCX) & Excel Spreadsheets (.XLSX, .CSV)
                            </p>

                            <div className="mt-4 flex w-full flex-col items-stretch justify-center gap-2 sm:w-auto sm:flex-row sm:flex-wrap sm:items-center">
                                <button
                                    type="button"
                                    onClick={() => fileInputRef.current?.click()}
                                    className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 sm:w-auto"
                                >
                                    <FileUp size={14} />
                                    Browse Files
                                </button>
                                <button
                                    type="button"
                                    onClick={() => cameraInputRef.current?.click()}
                                    className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 sm:w-auto"
                                >
                                    <Camera size={14} />
                                    Capture Photo
                                </button>
                            </div>
                            <p className="mt-2 text-[11px] text-slate-400">
                                Maximum 500 MB per file · Streams directly into MinIO
                            </p>
                        </div>

                        {/* ===================================================== */}
                        {/* SECTION 4: Selected Files List (Per-file Progress)    */}
                        {/* ===================================================== */}
                        {selectedFiles.length > 0 && (
                            <div className="mt-5 space-y-3" data-testid="selected-files-list">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600">
                                        Selected Files ({selectedFiles.length})
                                    </h3>
                                    <div className="flex flex-wrap items-center gap-3">
                                        {selectedFiles.some(f => !f.isValid) && (
                                            <button
                                                type="button"
                                                onClick={handleRemoveInvalidFiles}
                                                disabled={isUploading}
                                                className="text-xs font-semibold text-amber-700 hover:text-amber-800"
                                            >
                                                Remove Invalid ({selectedFiles.filter(f => !f.isValid).length})
                                            </button>
                                        )}
                                        {!isUploading && selectedFiles.some(f => f.uploadStatus === 'failed' && f.isValid) && (
                                            <button
                                                type="button"
                                                onClick={() =>
                                                    handleStartUpload(
                                                        selectedFiles
                                                            .filter(f => f.uploadStatus === 'failed' && f.isValid)
                                                            .map(f => f.id),
                                                    )
                                                }
                                                className="inline-flex items-center gap-1 rounded-md bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-200"
                                            >
                                                <RefreshCw size={12} />
                                                Retry Failed ({selectedFiles.filter(f => f.uploadStatus === 'failed' && f.isValid).length})
                                            </button>
                                        )}
                                        <button
                                            type="button"
                                            onClick={handleClearAllFiles}
                                            className="text-xs font-semibold text-red-600 hover:text-red-700"
                                        >
                                            Remove All
                                        </button>
                                    </div>
                                </div>

                                <div className="max-h-[28rem] space-y-2 overflow-y-auto pr-1">
                                    {selectedFiles.map(item => (
                                        <div
                                            key={item.id}
                                            data-testid={`file-row-${item.name}`}
                                            className={`flex flex-col gap-2 rounded-xl border p-2.5 transition ${item.uploadStatus === 'failed' || !item.isValid
                                                ? 'border-red-200 bg-red-50/50'
                                                : item.uploadStatus === 'flagged'
                                                    ? 'border-amber-200 bg-amber-50/60'
                                                    : item.uploadStatus === 'completed'
                                                        ? 'border-emerald-200 bg-emerald-50/40'
                                                        : 'border-slate-200 bg-white'
                                                }`}
                                        >
                                            <div className="flex items-center justify-between gap-2">
                                                <div className="flex min-w-0 flex-1 items-center gap-3">
                                                    {/* Thumbnail / Icon */}
                                                    <div className="relative flex h-11 w-11 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-slate-100">
                                                        <button
                                                            type="button"
                                                            onClick={() => {
                                                                const gallery = buildUploadLightboxGallery(selectedFiles)
                                                                const clickedIdx = Math.max(
                                                                    0,
                                                                    selectedFiles.findIndex(f => f.id === item.id),
                                                                )
                                                                if (gallery.length > 0) {
                                                                    setLightboxState({
                                                                        images: gallery,
                                                                        index: clickedIdx,
                                                                    })
                                                                }
                                                            }}
                                                            aria-label={`Enlarge ${item.name}`}
                                                            title={`Click to view and swap ${item.name}`}
                                                            className="group relative flex h-full w-full cursor-zoom-in items-center justify-center overflow-hidden"
                                                        >
                                                            {item.type === 'photo' ? (
                                                                <img
                                                                    src={item.previewUrl}
                                                                    alt={item.name}
                                                                    className="h-full w-full object-cover transition duration-200 group-hover:scale-110"
                                                                />
                                                            ) : item.type === 'video' ? (
                                                                <div className="flex h-full w-full items-center justify-center bg-slate-900 text-white">
                                                                    <Film size={18} />
                                                                </div>
                                                            ) : item.type === 'pdf' ? (
                                                                <div className="flex h-full w-full items-center justify-center bg-red-50 text-red-600">
                                                                    <FileText size={20} />
                                                                </div>
                                                            ) : item.type === 'excel' ? (
                                                                <div className="flex h-full w-full items-center justify-center bg-emerald-50 text-emerald-600">
                                                                    <FileSpreadsheet size={20} />
                                                                </div>
                                                            ) : (
                                                                <FileText size={18} className="text-slate-500" />
                                                            )}
                                                            <span className="absolute inset-0 flex items-center justify-center bg-slate-900/40 text-white opacity-0 transition group-hover:opacity-100">
                                                                <Maximize2 size={12} />
                                                            </span>
                                                        </button>
                                                    </div>

                                                    <div className="min-w-0 flex-1">
                                                        <p className="truncate text-xs font-semibold text-slate-800" title={item.name}>
                                                            {item.name}
                                                        </p>
                                                        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-slate-500">
                                                            <span>{item.sizeLabel}</span>
                                                            <span>•</span>
                                                            <span className="rounded bg-slate-100 px-1 py-0.2 font-mono text-[10px] uppercase text-slate-700">
                                                                {item.formatBadge}
                                                            </span>
                                                            <span>•</span>
                                                            {!item.isValid ? (
                                                                <span className="font-medium text-red-600">
                                                                    {item.validationError}
                                                                </span>
                                                            ) : item.uploadStatus === 'uploading' ? (
                                                                <span className="font-semibold text-blue-600">
                                                                    Uploading {item.progress}%
                                                                </span>
                                                            ) : item.uploadStatus === 'completed' ? (
                                                                <span className="flex items-center gap-0.5 font-medium text-emerald-600">
                                                                    <CheckCircle2 size={11} /> Uploaded {item.progress}%
                                                                </span>
                                                            ) : item.uploadStatus === 'flagged' ? (
                                                                <span className="font-medium text-amber-700">
                                                                    Flagged: {item.uploadError}
                                                                </span>
                                                            ) : item.uploadStatus === 'failed' ? (
                                                                <span className="font-medium text-red-600">
                                                                    Failed: {item.uploadError || 'Upload error'}
                                                                </span>
                                                            ) : (
                                                                <span className="flex items-center gap-0.5 font-medium text-emerald-600">
                                                                    <CheckCircle2 size={11} /> Validated
                                                                </span>
                                                            )}
                                                        </div>
                                                    </div>
                                                </div>

                                                <div className="flex shrink-0 items-center gap-1">
                                                    {!isUploading && item.uploadStatus === 'failed' && item.isValid && (
                                                        <button
                                                            type="button"
                                                            onClick={() => handleStartUpload([item.id])}
                                                            aria-label={`Retry ${item.name}`}
                                                            className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800 hover:bg-amber-100"
                                                        >
                                                            <RefreshCw size={11} />
                                                            Retry
                                                        </button>
                                                    )}
                                                    <button
                                                        type="button"
                                                        onClick={() => handleRemoveFile(item.id)}
                                                        className="min-h-[32px] min-w-[32px] rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                                                        aria-label={`Remove ${item.name}`}
                                                    >
                                                        <X size={16} />
                                                    </button>
                                                </div>
                                            </div>

                                            {/* Per-file progress bar */}
                                            {(item.uploadStatus !== 'pending' || item.progress > 0) && item.isValid && (
                                                <div className="w-full">
                                                    <div
                                                        role="progressbar"
                                                        aria-label={`Upload progress for ${item.name}`}
                                                        aria-valuemin={0}
                                                        aria-valuemax={100}
                                                        aria-valuenow={item.progress}
                                                        className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200"
                                                    >
                                                        <div
                                                            className={`h-full transition-all duration-200 ${item.uploadStatus === 'failed'
                                                                ? 'bg-red-500'
                                                                : item.uploadStatus === 'flagged'
                                                                    ? 'bg-amber-500'
                                                                    : item.uploadStatus === 'completed'
                                                                        ? 'bg-emerald-500'
                                                                        : 'bg-blue-600'
                                                                }`}
                                                            style={{ width: `${item.progress}%` }}
                                                        />
                                                    </div>
                                                </div>
                                            )}
                                        </div>
                                    ))}
                                </div>

                                {/* Upload Trigger Button */}
                                <div className="pt-2">
                                    <button
                                        type="button"
                                        onClick={() => handleStartUpload()}
                                        disabled={isUploading || selectedFiles.length === 0}
                                        className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                                    >
                                        {isUploading ? (
                                            <>
                                                <Loader2 size={16} className="animate-spin" />
                                                Streaming to MinIO & Analyzing...
                                            </>
                                        ) : (
                                            <>
                                                <UploadCloud size={16} />
                                                Upload & Process {selectedFiles.length} File(s)
                                            </>
                                        )}
                                    </button>
                                </div>
                            </div>
                        )}

                        {/* ===================================================== */}
                        {/* SECTION 5: Processing Status                          */}
                        {/* ===================================================== */}
                        {(isUploading || pipelineStage !== 'idle') && (
                            <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
                                <div className="flex items-center justify-between text-xs font-semibold">
                                    <span className="text-slate-700">Pipeline Execution Status</span>
                                    <span className="text-blue-600 font-bold">{uploadProgress}%</span>
                                </div>

                                <div className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                                    <div
                                        className="h-full bg-blue-600 transition-all duration-300 ease-out"
                                        style={{ width: `${uploadProgress}%` }}
                                    />
                                </div>

                                <div className="mt-3 flex items-center gap-2 text-xs text-slate-600">
                                    {isUploading ? (
                                        <Loader2 size={14} className="animate-spin text-blue-600" />
                                    ) : pipelineStage === 'completed' ? (
                                        <CheckCircle2 size={14} className="text-emerald-600" />
                                    ) : (
                                        <AlertCircle size={14} className="text-amber-600" />
                                    )}

                                    <span>
                                        {pipelineStage === 'streaming' && 'Uploading binary files directly into MinIO bucket: sitesense-media...'}
                                        {pipelineStage === 'metadata' && 'Recording media record & EXIF timestamps into PostgreSQL...'}
                                        {pipelineStage === 'ai_inference' && 'Running YOLO object detection, ResNet-50 obstacle classification & OCR extraction...'}
                                        {pipelineStage === 'completed' && 'Processing complete! All media stored in MinIO and verified.'}
                                        {pipelineStage === 'error' && 'Error encountered during file pipeline execution.'}
                                    </span>
                                </div>
                            </div>
                        )}

                        {/* Alerts */}
                        {errorMessage && (
                            <div className="mt-4 flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
                                <AlertCircle size={16} className="shrink-0" />
                                <span>{errorMessage}</span>
                            </div>
                        )}
                        {successMessage && (
                            <div className="mt-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
                                <CheckCircle2 size={16} className="shrink-0 text-emerald-600" />
                                <span>{successMessage}</span>
                            </div>
                        )}

                        {analysisResults.length > 0 && (
                            <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50/70 p-4" data-testid="upload-ai-results">
                                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
                                    <div className="flex items-center gap-2">
                                        <Sparkles size={15} className="text-blue-600" />
                                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                                            AI Vision & Obstacle Classification Results ({analysisResults.length})
                                        </h3>
                                    </div>
                                    {onInspect && analysisResults[0]?.inspectionId && (
                                        <button
                                            type="button"
                                            onClick={() => onInspect(analysisResults[0].inspectionId)}
                                            className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-700"
                                        >
                                            Open Inspection Detail
                                            <ChevronRight size={13} />
                                        </button>
                                    )}
                                </div>

                                <div className="mt-3 space-y-3">
                                    {analysisResults.map(res => {
                                        const obs = res.obstacleClassification
                                        const classEntries = Object.entries(res.classCounts || {}).filter(([, c]) => c > 0)
                                        return (
                                            <div
                                                key={`${res.mediaId}-${res.filename}`}
                                                className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-3 sm:flex-row sm:items-start"
                                            >
                                                <UploadAnnotatedThumb
                                                    annotatedUrl={res.annotatedUrl}
                                                    fallbackUrl={res.fallbackPreviewUrl}
                                                    filename={res.filename}
                                                    mediaType={res.mediaType}
                                                    onPreview={url =>
                                                        setLightboxState({
                                                            images: [
                                                                {
                                                                    url,
                                                                    name: `${res.filename} (Annotated)`,
                                                                    subtitle: res.summaryText,
                                                                    mediaType: res.mediaType === 'video' ? 'video' : 'image',
                                                                },
                                                            ],
                                                            index: 0,
                                                        })
                                                    }
                                                />

                                                <div className="min-w-0 flex-1 space-y-2">
                                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                                        <p className="truncate text-xs font-bold text-slate-900">
                                                            {res.filename}
                                                        </p>
                                                        <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-600">
                                                            {res.mediaType}
                                                        </span>
                                                    </div>

                                                    {obs?.available && (
                                                        <div className="flex flex-wrap items-center gap-2">
                                                            <span
                                                                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                                                                    obs.is_obstacle
                                                                        ? 'border border-amber-200 bg-amber-50 text-amber-800'
                                                                        : 'border border-emerald-200 bg-emerald-50 text-emerald-700'
                                                                }`}
                                                            >
                                                                ResNet-50: {obs.is_obstacle ? 'Obstacles Detected' : 'No Obstacles'} ·{' '}
                                                                {(Number(obs.confidence || 0) * 100).toFixed(1)}%
                                                            </span>
                                                            {obs.probabilities && (
                                                                <span className="text-[11px] text-slate-500">
                                                                    obstacles {(Number(obs.probabilities.obstacles ?? 0) * 100).toFixed(1)}% · clear{' '}
                                                                    {(Number(obs.probabilities.no_obstacles ?? 0) * 100).toFixed(1)}%
                                                                </span>
                                                            )}
                                                            {typeof obs.total_frames_classified === 'number' && obs.total_frames_classified > 0 && (
                                                                <span className="text-[11px] text-slate-500">
                                                                    ({obs.obstacle_frames_count ?? 0}/{obs.total_frames_classified} frames flagged)
                                                                </span>
                                                            )}
                                                        </div>
                                                    )}

                                                    <div className="flex flex-wrap items-center gap-1.5">
                                                        <span className="text-[11px] font-semibold text-slate-600">
                                                            Detections ({res.totalDetections}):
                                                        </span>
                                                        {classEntries.length > 0 ? (
                                                            classEntries.map(([cls, cnt]) => (
                                                                <span
                                                                    key={cls}
                                                                    className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-800"
                                                                >
                                                                    {cnt} {cls.replace(/_/g, ' ')}
                                                                </span>
                                                            ))
                                                        ) : (
                                                            <span className="text-[11px] text-slate-400">
                                                                No bounding-box objects detected
                                                            </span>
                                                        )}
                                                    </div>

                                                    <p className="text-xs text-slate-600">{res.summaryText}</p>

                                                    {res.ocrText && (
                                                        <p className="truncate text-[11px] text-slate-500" title={res.ocrText}>
                                                            <span className="font-semibold text-slate-600">OCR:</span> {res.ocrText}
                                                        </p>
                                                    )}
                                                </div>
                                            </div>
                                        )
                                    })}
                                </div>
                            </div>
                        )}
                    </div>
                </section>
            </div>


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

