
import { useEffect, useMemo, useRef, useState } from 'react'
import {
    AlertCircle,
    Camera,
    Check,
    ChevronDown,
    Clock3,
    Plus,
    RotateCcw,
    Save,
    ShieldCheck,
} from 'lucide-react'

import { DEMO_SITES, type DemoSite, type DemoUser } from '../../data/users'
import { formatStandardDateTime } from '../../data/platformSettings'
import {
    deleteZoneApi,
    getSitesApi,
    getStoredAccessToken,
    getUsersDirectoryApi,
    getZonesApi,
    saveZoneApi,
    updateSiteApi,
    updateZoneApi,
    uploadChatAttachmentApi,
    type BackendUserRecord,
} from '../../api/client'
import BackgroundAssetEditor from './BackgroundAssetEditor'
import ZoneDrawingEditor from './ZoneDrawingEditor'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import AddSiteModal from '../admin/AddSiteModal'
import { useUiState } from '../../contexts/UiStateContext'
import {
    DEMO_MODEL_COMPATIBILITY,
    createWorkingCopy,
    createClassSnapshots,
    discardWorkingCopy,
    fromBackendClassName,
    getAvailableDetectionClasses,
    replaceBackground,
    saveWorkingCopy,
    toBackendClassName,
    updateWorkingCopy,
    type BackgroundAsset,
    type CountingLineDefinition,
    type ZoneConfiguration,
    type ZoneConfigurationWorkingCopy,
    type ZoneDefinition,
} from '../../zones/zoneConfiguration'

type Props = {
    currentUser: DemoUser
}

export type DemoCamera = {
    id: string
    siteId: string
    name: string
    location: string
    status: 'online' | 'offline'
}

function createDefaultCameraConfigsForSite(site: DemoSite): ZoneConfiguration[] {
    const now = new Date().toISOString()
    return [
        {
            id: `CONFIG-${site.id}-CAM-01`,
            siteId: site.id,
            siteName: site.name,
            cameraId: `${site.id}-CAM-01`,
            cameraName: `${site.name} — Camera 01`,
            modelVersion: 'demo-model-v1',
            background: null,
            zones: [],
            countingLines: [],
            detectionClasses: [],
            createdAt: now,
            updatedAt: now,
        },
        {
            id: `CONFIG-${site.id}-CAM-02`,
            siteId: site.id,
            siteName: site.name,
            cameraId: `${site.id}-CAM-02`,
            cameraName: `${site.name} — Camera 02`,
            modelVersion: 'demo-model-v1',
            background: null,
            zones: [],
            countingLines: [],
            detectionClasses: [],
            createdAt: now,
            updatedAt: now,
        },
    ]
}

function createConfigurationsForSites(sites: DemoSite[]): ZoneConfiguration[] {
    return sites.flatMap(createDefaultCameraConfigsForSite)
}

function parseCoordinatePoints(rawCoords: unknown): Array<{ x: number; y: number }> {
    if (!Array.isArray(rawCoords)) return []
    return rawCoords
        .map(pt => {
            if (Array.isArray(pt) && pt.length >= 2) {
                return { x: Number(pt[0]), y: Number(pt[1]) }
            }
            if (pt && typeof pt === 'object' && 'x' in pt && 'y' in pt) {
                return { x: Number((pt as any).x), y: Number((pt as any).y) }
            }
            return null
        })
        .filter((pt): pt is { x: number; y: number } =>
            pt !== null && Number.isFinite(pt.x) && Number.isFinite(pt.y),
        )
}

function formatDate(value: string): string {
    return formatStandardDateTime(value, 'Not available')
}

export default function ZoneConfigurationPage({ currentUser }: Props) {
    const isAdmin = currentUser?.role === 'admin'
    const canEdit = isAdmin

    const [loadedSites, setLoadedSites] = useState<DemoSite[]>([])
    const [siteUsers, setSiteUsers] = useState<DemoUser[]>([])
    const [isUpdatingSupervisor, setIsUpdatingSupervisor] = useState(false)
    const [showAddSiteModal, setShowAddSiteModal] = useState(false)
    const [customCamerasBySite, setCustomCamerasBySite] = useState<Record<string, DemoCamera[]>>({})
    const [showAddCameraForm, setShowAddCameraForm] = useState(false)
    const [newCameraName, setNewCameraName] = useState('')
    const [isSaving, setIsSaving] = useState(false)
    const [isLoadingZones, setIsLoadingZones] = useState(false)
    const [zoneLoadError, setZoneLoadError] = useState<ClassifiedApiError | null>(null)
    const [retryNonce, setRetryNonce] = useState(0)
    const [saveMessage, setSaveMessage] = useState('')
    const [saveError, setSaveError] = useState('')
    const persistedIdsRef = useRef<Record<string, Set<string>>>({})
    const { mode: uiStateMode, resetMode } = useUiState()

    useEffect(() => {
        if (!getStoredAccessToken()) return
        getSitesApi()
            .then(sites => {
                if (Array.isArray(sites) && sites.length > 0) {
                    const mappedSites: DemoSite[] = sites.map((s: any) => ({
                        id: s.id,
                        name: s.name,
                        region: s.region || 'Default Region',
                        type: s.type,
                        location: s.location,
                        supervisorName: s.supervisorName ?? null,
                        active: s.active !== false,
                    }))
                    setLoadedSites(mappedSites)
                    setConfigurations(prev => {
                        const existingCameraIds = new Set(prev.map(c => c.cameraId))
                        const additions = mappedSites.flatMap(site =>
                            createDefaultCameraConfigsForSite(site).filter(
                                cfg => !existingCameraIds.has(cfg.cameraId),
                            ),
                        )
                        return additions.length > 0 ? [...prev, ...additions] : prev
                    })
                }
            })
            .catch(err => {
                setZoneLoadError(
                    classifyApiError(
                        err,
                        'Site catalog service is temporarily unavailable.',
                    ),
                )
            })
        if (canEdit) {
            getUsersDirectoryApi()
                .then((res: BackendUserRecord[]) => {
                    if (Array.isArray(res)) {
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
                    }
                })
                .catch(() => {})
        }
    }, [retryNonce, canEdit])

    const availableSites = useMemo(() => {
        const sites = loadedSites.length > 0 ? loadedSites : DEMO_SITES
        if (isAdmin) return sites
        return sites.filter(site => site.id === currentUser?.siteId)
    }, [isAdmin, currentUser?.siteId, loadedSites])

    const initialSiteId = isAdmin
        ? (DEMO_SITES[0]?.id ?? '')
        : (currentUser?.siteId || (DEMO_SITES[0]?.id ?? ''))

    const [configurations, setConfigurations] = useState<ZoneConfiguration[]>(() =>
        createConfigurationsForSites(DEMO_SITES)
    )

    const [selectedSiteId, setSelectedSiteId] = useState<string>(initialSiteId)

    useEffect(() => {
        if (availableSites.length > 0 && (!selectedSiteId || !availableSites.some(s => s.id === selectedSiteId))) {
            setSelectedSiteId(availableSites[0].id)
        }
    }, [availableSites, selectedSiteId])

    const cameras = useMemo(() => {
        const currentSite = availableSites.find(s => s.id === selectedSiteId)
        if (!currentSite) return []
        const baseCameras: DemoCamera[] = [
            {
                id: `${currentSite.id}-CAM-01`,
                siteId: currentSite.id,
                name: `${currentSite.name} — Camera 01`,
                location: 'Main entrance',
                status: 'online' as const,
            },
            {
                id: `${currentSite.id}-CAM-02`,
                siteId: currentSite.id,
                name: `${currentSite.name} — Camera 02`,
                location: 'Storage area',
                status: 'online' as const,
            },
        ]
        const extra = customCamerasBySite[currentSite.id] ?? []
        const seen = new Set(baseCameras.map(c => c.id))
        return [...baseCameras, ...extra.filter(c => !seen.has(c.id))]
    }, [availableSites, selectedSiteId, customCamerasBySite])

    const [selectedCameraId, setSelectedCameraId] = useState<string>(() =>
        `${initialSiteId}-CAM-01`
    )

    useEffect(() => {
        if (cameras.length > 0 && (!selectedCameraId || !cameras.some(c => c.id === selectedCameraId))) {
            setSelectedCameraId(cameras[0].id)
        }
    }, [cameras, selectedCameraId])

    // Hydrate saved polygon zones & counting lines from backend whenever authenticated & site changes
    useEffect(() => {
        const token = getStoredAccessToken()
        const currentSite = availableSites.find(s => s.id === selectedSiteId)
        const isValidSiteUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(selectedSiteId)
        if (!token || !currentSite || !isValidSiteUuid) return

        let cancelled = false
        setIsLoadingZones(true)
        setZoneLoadError(null)
        getZonesApi(selectedSiteId)
            .then(summary => {
                if (cancelled) return
                const backendZones = Array.isArray(summary?.zones) ? summary.zones : []
                const backendLines = Array.isArray(summary?.lines) ? summary.lines : []
                const defaultCamId = `${selectedSiteId}-CAM-01`

                const zonesByCamera = new Map<string, ZoneDefinition[]>()
                const linesByCamera = new Map<string, CountingLineDefinition[]>()
                const backgroundByCamera = new Map<string, BackgroundAsset>()
                const classIdsByCamera = new Map<string, Set<string>>()
                const backendIdsByCamera = new Map<string, Set<string>>()
                const discoveredCameraIds = new Set<string>()

                const captureBackgroundRef = (camId: string, rulesConfig: any) => {
                    const ref = rulesConfig?.background
                    if (!ref || backgroundByCamera.has(camId)) return
                    const url = ref.download_url || ref.url
                    if (!url) return
                    backgroundByCamera.set(camId, {
                        id: String(ref.id || ref.name || `BACKGROUND-${camId}`),
                        name: ref.name || 'Saved background',
                        type: 'image',
                        mimeType: ref.mime_type || ref.mimeType || 'image/png',
                        url: String(url),
                    })
                }

                const ensureCamBucket = (camId: string) => {
                    if (!zonesByCamera.has(camId)) zonesByCamera.set(camId, [])
                    if (!linesByCamera.has(camId)) linesByCamera.set(camId, [])
                    if (!classIdsByCamera.has(camId)) classIdsByCamera.set(camId, new Set())
                    if (!backendIdsByCamera.has(camId)) backendIdsByCamera.set(camId, new Set())
                }

                for (const bz of backendZones) {
                    const camId = (bz.camera_id && String(bz.camera_id).trim()) || defaultCamId
                    captureBackgroundRef(camId, bz.rules_config)
                    discoveredCameraIds.add(camId)
                    ensureCamBucket(camId)
                    const uiClassIds = (Array.isArray(bz.applicable_classes) ? bz.applicable_classes : [])
                        .map((c: string) => fromBackendClassName(String(c)))
                        .filter((c: string | undefined): c is string => Boolean(c))
                    uiClassIds.forEach((cid: string) => classIdsByCamera.get(camId)!.add(cid))
                    backendIdsByCamera.get(camId)!.add(String(bz.id))
                    zonesByCamera.get(camId)!.push({
                        id: String(bz.id),
                        name: bz.name,
                        description: bz.rules_config?.description,
                        points: parseCoordinatePoints(bz.coordinates),
                        detectionClassIds: uiClassIds,
                        enabled: bz.is_active !== false,
                    })
                }

                for (const bl of backendLines) {
                    const camId = (bl.camera_id && String(bl.camera_id).trim()) || defaultCamId
                    captureBackgroundRef(camId, bl.rules_config)
                    discoveredCameraIds.add(camId)
                    ensureCamBucket(camId)
                    const pts = parseCoordinatePoints(bl.coordinates)
                    if (pts.length < 2) continue
                    const uiClassIds = (Array.isArray(bl.applicable_classes) ? bl.applicable_classes : [])
                        .map((c: string) => fromBackendClassName(String(c)))
                        .filter((c: string | undefined): c is string => Boolean(c))
                    uiClassIds.forEach((cid: string) => classIdsByCamera.get(camId)!.add(cid))
                    backendIdsByCamera.get(camId)!.add(String(bl.id))
                    const dir = bl.rules_config?.direction
                    linesByCamera.get(camId)!.push({
                        id: String(bl.id),
                        name: bl.name,
                        start: pts[0],
                        end: pts[1],
                        direction: dir === 'forward' || dir === 'backward' ? dir : 'both',
                        ...(uiClassIds.length > 0 ? { detectionClassIds: uiClassIds } : {}),
                        enabled: bl.is_active !== false,
                    })
                }

                for (const [camId, idSet] of backendIdsByCamera.entries()) {
                    persistedIdsRef.current[camId] = idSet
                }

                // Register any custom camera_ids discovered in DB
                const customDiscovered: DemoCamera[] = []
                for (const camId of discoveredCameraIds) {
                    if (camId !== `${selectedSiteId}-CAM-01` && camId !== `${selectedSiteId}-CAM-02`) {
                        customDiscovered.push({
                            id: camId,
                            siteId: selectedSiteId,
                            name: camId,
                            location: 'Configured Camera',
                            status: 'online',
                        })
                    }
                }
                if (customDiscovered.length > 0) {
                    setCustomCamerasBySite(prev => {
                        const existing = prev[selectedSiteId] ?? []
                        const existingIds = new Set(existing.map(c => c.id))
                        const merged = [...existing, ...customDiscovered.filter(c => !existingIds.has(c.id))]
                        return { ...prev, [selectedSiteId]: merged }
                    })
                }

                setConfigurations(prev => {
                    const now = new Date().toISOString()
                    const existingByCam = new Map(prev.map(c => [c.cameraId, c]))
                    for (const camId of discoveredCameraIds) {
                        if (!existingByCam.has(camId)) {
                            existingByCam.set(camId, {
                                id: `CONFIG-${camId}`,
                                siteId: selectedSiteId,
                                siteName: currentSite.name,
                                cameraId: camId,
                                cameraName: camId,
                                modelVersion: 'demo-model-v1',
                                background: null,
                                zones: [],
                                countingLines: [],
                                detectionClasses: [],
                                createdAt: now,
                                updatedAt: now,
                            })
                        }
                    }

                    return Array.from(existingByCam.values()).map(cfg => {
                        if (cfg.siteId !== selectedSiteId) return cfg
                        if (!discoveredCameraIds.has(cfg.cameraId)) return cfg
                        const camClassIds = Array.from(classIdsByCamera.get(cfg.cameraId) ?? [])
                        const mergedClassIds = Array.from(
                            new Set([
                                ...cfg.detectionClasses.map(c => c.id),
                                ...camClassIds,
                            ]),
                        )
                        return {
                            ...cfg,
                            background: backgroundByCamera.get(cfg.cameraId) ?? cfg.background,
                            zones: zonesByCamera.get(cfg.cameraId) ?? [],
                            countingLines: linesByCamera.get(cfg.cameraId) ?? [],
                            detectionClasses: createClassSnapshots(mergedClassIds, cfg.modelVersion),
                            updatedAt: now,
                        }
                    })
                })
            })
            .catch(err => {
                if (!cancelled) {
                    setZoneLoadError(
                        classifyApiError(
                            err,
                            'Zone configuration service is temporarily unavailable.',
                        ),
                    )
                }
            })
            .finally(() => {
                if (!cancelled) setIsLoadingZones(false)
            })

        return () => {
            cancelled = true
        }
    }, [selectedSiteId, availableSites, retryNonce])

    const selectedConfiguration = configurations.find(
        item => item.cameraId === selectedCameraId,
    )

    // A working copy exists only during an explicit editing session.
    const [workingCopy, setWorkingCopy] =
        useState<ZoneConfigurationWorkingCopy | null>(null)

    const activeConfiguration = workingCopy?.working ??
        selectedConfiguration ?? null

    const availableClasses = useMemo(
        () => activeConfiguration
            ? getAvailableDetectionClasses(activeConfiguration.modelVersion)
            : [],
        [activeConfiguration],
    )

    const confirmLeavingEditor = (): boolean => {
        if (!workingCopy?.hasUnsavedChanges) return true

        return window.confirm(
            'You have unsaved changes. Leave this configuration and discard those changes?',
        )
    }

    const selectCamera = (cameraId: string) => {
        if (cameraId === selectedCameraId) return
        if (!confirmLeavingEditor()) return

        setSelectedCameraId(cameraId)
        setWorkingCopy(null)
        setSaveMessage('')
        setSaveError('')
    }

    const selectSite = (siteId: string) => {
        if (siteId === selectedSiteId) return
        if (!confirmLeavingEditor()) return

        const firstCamera = cameras.find(
            camera => camera.siteId === siteId,
        )

        setSelectedSiteId(siteId)
        setSelectedCameraId(firstCamera?.id ?? `${siteId}-CAM-01`)
        setWorkingCopy(null)
        setSaveMessage('')
        setSaveError('')
    }

    const handleAddCamera = () => {
        const trimmed = newCameraName.trim()
        const currentSite = availableSites.find(s => s.id === selectedSiteId)
        if (!trimmed || !currentSite || !canEdit) return
        if (!confirmLeavingEditor()) return

        const slug = trimmed
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, '-')
            .replace(/(^-|-$)/g, '') || `cam-${Date.now()}`
        const cameraId = `${currentSite.id}-${slug}`.slice(0, 90)

        if (!cameras.some(c => c.id === cameraId)) {
            const newCam: DemoCamera = {
                id: cameraId,
                siteId: currentSite.id,
                name: trimmed,
                location: 'Custom Camera',
                status: 'online',
            }
            setCustomCamerasBySite(prev => ({
                ...prev,
                [currentSite.id]: [...(prev[currentSite.id] ?? []), newCam],
            }))
            const now = new Date().toISOString()
            setConfigurations(prev => [
                ...prev,
                {
                    id: `CONFIG-${cameraId}`,
                    siteId: currentSite.id,
                    siteName: currentSite.name,
                    cameraId,
                    cameraName: trimmed,
                    modelVersion: 'demo-model-v1',
                    background: null,
                    zones: [],
                    countingLines: [],
                    detectionClasses: [],
                    createdAt: now,
                    updatedAt: now,
                },
            ])
        }

        setSelectedCameraId(cameraId)
        setWorkingCopy(null)
        setNewCameraName('')
        setShowAddCameraForm(false)
    }

    const beginEditing = () => {
        if (!selectedConfiguration || !canEdit) return

        setSaveMessage('')
        setSaveError('')
        setWorkingCopy(createWorkingCopy(selectedConfiguration))
    }

    const toggleClass = (classId: string, checked: boolean) => {
        if (!workingCopy || !canEdit) return

        setWorkingCopy(previous => {
            if (!previous) return previous

            const currentIds = previous.working.detectionClasses.map(
                item => item.id,
            )

            const nextIds = checked
                ? [...currentIds, classId]
                : currentIds.filter(id => id !== classId)

            return updateWorkingCopy(previous, configuration => ({
                ...configuration,
                detectionClasses: createClassSnapshots(
                    nextIds,
                    configuration.modelVersion,
                ),
            }))
        })
    }

    const applyBackground = (background: BackgroundAsset): boolean => {
        if (!workingCopy || !canEdit) return false

        const configuration = workingCopy.working

        const needsConfirmation =
            Boolean(configuration.background) ||
            configuration.zones.length > 0 ||
            configuration.countingLines.length > 0

        if (needsConfirmation) {
            const confirmed = window.confirm(
                'Replacing the background will clear all existing zones and counting lines because their coordinates may no longer match. Continue?',
            )

            if (!confirmed) return false
        }

        setWorkingCopy(previous => {
            if (!previous) return previous

            return updateWorkingCopy(previous, current =>
                replaceBackground(current, background, true),
            )
        })

        return true
    }

    const updateZones = (zones: ZoneDefinition[]) => {
        if (!workingCopy || !canEdit) return

        setWorkingCopy(previous => {
            if (!previous) return previous

            return updateWorkingCopy(previous, configuration => ({
                ...configuration,
                zones,
            }))
        })
    }

    const updateCountingLines = (
        countingLines: CountingLineDefinition[],
    ) => {
        if (!workingCopy || !canEdit) return

        setWorkingCopy(previous => {
            if (!previous) return previous

            return updateWorkingCopy(previous, configuration => ({
                ...configuration,
                countingLines,
            }))
        })
    }

    const handleSave = async () => {
        if (!workingCopy || !canEdit) return

        const token = getStoredAccessToken()
        const currentConfig = workingCopy.working
        setSaveError('')
        setSaveMessage('')

        if (!token) {
            setSaveError(
                'Authentication required to save zone configuration. Please sign in again, then save.',
            )
            return
        }

        setIsSaving(true)
        try {
            const camId = currentConfig.cameraId
            const prevIds = persistedIdsRef.current[camId] ?? new Set<string>()
            const nextPersistedIds = new Set<string>()
            const defaultCameraClasses = currentConfig.detectionClasses.map(c =>
                toBackendClassName(c.id),
            )

            // Persist a browser-only (data URL) background through the existing
            // media upload flow; keep the reference in each zone's existing
            // rules_config JSON — no schema change. Already-persisted
            // backgrounds (protected attachment URL) are re-referenced as-is.
            let backgroundRef: Record<string, string> | null = null
            const bg = currentConfig.background
            if (bg && bg.url.startsWith('data:')) {
                if (currentConfig.zones.length > 0 || currentConfig.countingLines.length > 0) {
                    const blob = await (await fetch(bg.url)).blob()
                    const file = new File(
                        [blob],
                        bg.name.toLowerCase().endsWith('.png') || blob.type === 'image/png'
                            ? 'zone-background.png'
                            : bg.name,
                        { type: bg.mimeType || blob.type || 'image/png' },
                    )
                    const uploaded = await uploadChatAttachmentApi(file)
                    backgroundRef = {
                        id: String(uploaded.id),
                        name: uploaded.name,
                        mime_type: uploaded.mime_type,
                        path: uploaded.path,
                        download_url: uploaded.download_url,
                    }
                }
            } else if (bg && bg.url.includes('/chat/attachments/')) {
                backgroundRef = {
                    id: bg.id,
                    name: bg.name,
                    mime_type: bg.mimeType,
                    path: '',
                    download_url: bg.url,
                }
            }
            const backgroundConfig = backgroundRef ? { background: backgroundRef } : {}

            const syncedZones: ZoneDefinition[] = []
            for (const zone of currentConfig.zones) {
                const payload = {
                    site_id: currentConfig.siteId,
                    camera_id: camId,
                    name: zone.name,
                    zone_type: 'polygon' as const,
                    coordinates: zone.points.map(p => [
                        Number(p.x.toFixed(2)),
                        Number(p.y.toFixed(2)),
                    ]),
                    applicable_classes: zone.detectionClassIds.map(toBackendClassName),
                    rules_config: {
                        coordinate_space: 'normalized_100',
                        clear_required: true,
                        zone_type: 'exclusion',
                        ...backgroundConfig,
                        ...(zone.description ? { description: zone.description } : {}),
                    },
                    is_active: zone.enabled,
                }
                const saved = prevIds.has(zone.id)
                    ? await updateZoneApi(zone.id, payload)
                    : await saveZoneApi(payload)
                const savedId = String(saved.id)
                nextPersistedIds.add(savedId)
                syncedZones.push({ ...zone, id: savedId })
            }

            const syncedLines: CountingLineDefinition[] = []
            for (const line of currentConfig.countingLines) {
                const lineClasses = line.detectionClassIds?.length
                    ? line.detectionClassIds.map(toBackendClassName)
                    : defaultCameraClasses
                const payload = {
                    site_id: currentConfig.siteId,
                    camera_id: camId,
                    name: line.name,
                    zone_type: 'counting_line' as const,
                    coordinates: [
                        [Number(line.start.x.toFixed(2)), Number(line.start.y.toFixed(2))],
                        [Number(line.end.x.toFixed(2)), Number(line.end.y.toFixed(2))],
                    ],
                    applicable_classes: lineClasses,
                    rules_config: {
                        coordinate_space: 'normalized_100',
                        direction: line.direction,
                        ...backgroundConfig,
                    },
                    is_active: line.enabled,
                }
                const saved = prevIds.has(line.id)
                    ? await updateZoneApi(line.id, payload)
                    : await saveZoneApi(payload)
                const savedId = String(saved.id)
                nextPersistedIds.add(savedId)
                syncedLines.push({ ...line, id: savedId })
            }

            for (const oldId of prevIds) {
                if (!nextPersistedIds.has(oldId)) {
                    await deleteZoneApi(oldId)
                }
            }

            persistedIdsRef.current[camId] = nextPersistedIds

            const syncedWorkingCopy: ZoneConfigurationWorkingCopy = {
                ...workingCopy,
                working: {
                    ...currentConfig,
                    background: backgroundRef && currentConfig.background
                        ? {
                              ...currentConfig.background,
                              id: backgroundRef.id,
                              url: backgroundRef.download_url,
                          }
                        : currentConfig.background,
                    zones: syncedZones,
                    countingLines: syncedLines,
                },
            }
            const savedState = saveWorkingCopy(
                syncedWorkingCopy,
                new Date().toISOString(),
            )

            setConfigurations(previous => previous.map(configuration =>
                configuration.id === savedState.saved.id
                    ? savedState.saved
                    : configuration,
            ))
            setWorkingCopy(null)
            setSaveMessage('Configuration saved and active in the detection pipeline.')
        } catch (err: any) {
            setSaveError(err?.message || 'Failed to save zone configuration to backend.')
        } finally {
            setIsSaving(false)
        }
    }

    const handleDiscard = () => {
        if (!workingCopy || !canEdit) return

        discardWorkingCopy(workingCopy)
        setWorkingCopy(null)
    }

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6">
                <h1 className="text-2xl font-bold text-slate-900">
                    Sites &amp; Zones
                </h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading camera zones and counting lines...'
                            : uiStateMode === 'empty'
                              ? 'No zones or cameras configured yet'
                              : uiStateMode === 'no_results'
                                ? 'No zones match the selected camera'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Zone configuration service unavailable'
                                  : 'Zone editor permission denied'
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

    if (!availableSites.length) {
        return (
            <ScreenState
                kind="empty"
                title="No assigned site"
                description="Your account does not currently have an assigned site."
            />
        )
    }

    return (
        <div className="space-y-6">
            {zoneLoadError && (
                <ScreenState
                    kind={zoneLoadError.kind}
                    compact
                    title={
                        zoneLoadError.kind === 'permission_denied'
                            ? 'Permission denied for site zones'
                            : 'Zone configuration service unavailable'
                    }
                    description={zoneLoadError.message}
                    actionLabel={
                        zoneLoadError.kind === 'service_unavailable' ? 'Retry' : undefined
                    }
                    onAction={
                        zoneLoadError.kind === 'service_unavailable'
                            ? () => setRetryNonce(n => n + 1)
                            : undefined
                    }
                />
            )}
            {isLoadingZones && (
                <ScreenState
                    kind="loading"
                    compact
                    title="Syncing site zones & counting lines..."
                    description="Fetching saved polygons and counting rules from backend config."
                />
            )}
            <div className="flex flex-wrap items-center justify-end gap-3">
                {canEdit && (
                    <button
                        type="button"
                        onClick={() => setShowAddSiteModal(true)}
                        className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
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

            <section className="grid gap-4 rounded-xl border border-slate-200 bg-white p-5 md:grid-cols-2">
                <label className="block">
                    <span className="mb-2 block text-sm font-medium text-slate-700">
                        Site
                    </span>
                    <span className="relative block">
                        <select
                            value={selectedSiteId}
                            onChange={event => selectSite(event.target.value)}
                            className="w-full appearance-none rounded-lg border border-slate-300 bg-white px-3 py-2.5 pr-9 text-sm text-slate-800 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                        >
                            {availableSites.map(site => (
                                <option key={site.id} value={site.id}>
                                    {site.name}
                                </option>
                            ))}
                        </select>
                        <ChevronDown className="pointer-events-none absolute right-3 top-3 h-4 w-4 text-slate-400" />
                    </span>
                    {(() => {
                        const selectedSite = availableSites.find(s => s.id === selectedSiteId)
                        if (!selectedSite) return null
                        const supervisorCandidates = siteUsers.filter(
                            u => u.isActive !== false && ['manager', 'supervisor', 'reviewer', 'admin'].includes(String(u.role || '').toLowerCase()),
                        )
                        if (!canEdit || supervisorCandidates.length === 0) {
                            return selectedSite.supervisorName ? (
                                <span className="mt-2 inline-block text-xs font-medium text-slate-500">
                                    Site Supervisor: <strong className="text-slate-700">{selectedSite.supervisorName}</strong>
                                </span>
                            ) : null
                        }
                        return (
                            <div className="mt-2 flex items-center gap-2">
                                <span className="text-xs font-medium text-slate-500">Site Supervisor:</span>
                                <select
                                    aria-label="Site Supervisor"
                                    disabled={isUpdatingSupervisor}
                                    value={selectedSite.supervisorName || ''}
                                    onChange={async (e) => {
                                        const nextName = e.target.value.trim() || null
                                        setIsUpdatingSupervisor(true)
                                        try {
                                            const updated = await updateSiteApi(selectedSite.id, { supervisor_name: nextName })
                                            setLoadedSites(prev => prev.map(s => (s.id === updated.id ? { ...s, supervisorName: updated.supervisorName ?? null } : s)))
                                            setSaveMessage(`Site supervisor updated to ${updated.supervisorName || 'Unassigned'}.`)
                                        } catch {
                                            setSaveError('Failed to update site supervisor.')
                                        } finally {
                                            setIsUpdatingSupervisor(false)
                                        }
                                    }}
                                    className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-medium text-slate-700 outline-none focus:border-indigo-500"
                                >
                                    <option value="">Unassigned</option>
                                    {selectedSite.supervisorName &&
                                        !supervisorCandidates.some(u => u.name.toLowerCase() === selectedSite.supervisorName?.toLowerCase()) && (
                                        <option value={selectedSite.supervisorName}>{selectedSite.supervisorName}</option>
                                    )}
                                    {supervisorCandidates.map(u => (
                                        <option key={u.id} value={u.name}>
                                            {u.name} ({u.role})
                                        </option>
                                    ))}
                                </select>
                            </div>
                        )
                    })()}
                </label>

                <div>
                    <label className="block">
                        <span className="mb-2 block text-sm font-medium text-slate-700">
                            Camera
                        </span>
                        <span className="relative block">
                            <select
                                value={selectedCameraId}
                                onChange={event => selectCamera(event.target.value)}
                                className="w-full appearance-none rounded-lg border border-slate-300 bg-white px-3 py-2.5 pr-9 text-sm text-slate-800 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                            >
                                {cameras.map(camera => (
                                    <option key={camera.id} value={camera.id}>
                                        {camera.name}
                                    </option>
                                ))}
                            </select>
                            <ChevronDown className="pointer-events-none absolute right-3 top-3 h-4 w-4 text-slate-400" />
                        </span>
                    </label>
                    {canEdit && (
                        <div className="mt-2">
                            {!showAddCameraForm ? (
                                <button
                                    type="button"
                                    onClick={() => setShowAddCameraForm(true)}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
                                >
                                    <Plus className="h-3.5 w-3.5" />
                                    Add camera
                                </button>
                            ) : (
                                <div className="mt-1 flex items-center gap-2">
                                    <input
                                        type="text"
                                        value={newCameraName}
                                        onChange={e => setNewCameraName(e.target.value)}
                                        placeholder="e.g. Loading Dock Cam 03"
                                        aria-label="New camera name"
                                        className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-800 outline-none focus:border-indigo-500"
                                    />
                                    <button
                                        type="button"
                                        onClick={handleAddCamera}
                                        disabled={!newCameraName.trim()}
                                        className="rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                                    >
                                        Create
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setShowAddCameraForm(false)
                                            setNewCameraName('')
                                        }}
                                        className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
                                    >
                                        Cancel
                                    </button>
                                </div>
                            )}
                        </div>
                    )}
                </div>
            </section>

            {activeConfiguration && (
                <section className="space-y-5 rounded-xl border border-slate-200 bg-white p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                            <h2 className="text-lg font-semibold text-slate-900">
                                Configuration
                            </h2>
                            <p className="mt-1 text-sm text-slate-500">
                                {activeConfiguration.cameraName}
                            </p>
                        </div>

                        {canEdit && !workingCopy && (
                            <button
                                onClick={beginEditing}
                                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
                            >
                                Edit configuration
                            </button>
                        )}
                    </div>

                    <div className="grid gap-3 sm:grid-cols-3">
                        <div className="rounded-lg bg-slate-50 p-3">
                            <p className="text-xs text-slate-500">Model</p>
                            <p className="mt-1 text-sm font-semibold text-slate-800">
                                {DEMO_MODEL_COMPATIBILITY.find(
                                    model => model.version === activeConfiguration.modelVersion,
                                )?.label ?? activeConfiguration.modelVersion}
                            </p>
                        </div>

                        <div className="rounded-lg bg-slate-50 p-3">
                            <p className="text-xs text-slate-500">Zones</p>
                            <p className="mt-1 text-sm font-semibold text-slate-800">
                                {activeConfiguration.zones.length}
                            </p>
                        </div>

                        <div className="rounded-lg bg-slate-50 p-3">
                            <p className="text-xs text-slate-500">Counting lines</p>
                            <p className="mt-1 text-sm font-semibold text-slate-800">
                                {activeConfiguration.countingLines.length}
                            </p>
                        </div>
                    </div>

                    <div>
                        <h3 className="text-sm font-semibold text-slate-800">
                            Detection classes
                        </h3>
                        <p className="mt-1 text-xs text-slate-500">
                            Only classes supported by the selected model are listed.
                        </p>

                        <div className="mt-3 grid gap-2 sm:grid-cols-2">
                            {availableClasses.map(item => {
                                const checked = activeConfiguration.detectionClasses.some(
                                    selected => selected.id === item.id,
                                )

                                return (
                                    <label
                                        key={item.id}
                                        className={`flex items-start gap-3 rounded-lg border p-3 ${canEdit && workingCopy
                                            ? 'cursor-pointer hover:border-indigo-300'
                                            : ''
                                            }`}
                                    >
                                        <input
                                            type="checkbox"
                                            checked={checked}
                                            disabled={!canEdit || !workingCopy}
                                            onChange={event => toggleClass(
                                                item.id,
                                                event.target.checked,
                                            )}
                                            className="mt-0.5 h-4 w-4 accent-indigo-600"
                                        />
                                        <span>
                                            <span className="block text-sm font-medium text-slate-800">
                                                {item.displayName}
                                            </span>
                                            <span className="mt-0.5 block text-xs text-slate-500">
                                                {item.description}
                                            </span>
                                        </span>
                                    </label>
                                )
                            })}
                        </div>
                    </div>

                    <div className="space-y-4 rounded-lg border border-slate-200 p-4">
                        <div className="flex items-center gap-2">
                            <Camera className="h-4 w-4 text-slate-500" />
                            <h3 className="text-sm font-semibold text-slate-800">
                                Background &amp; Zone Drawing
                            </h3>
                        </div>

                        <BackgroundAssetEditor
                            currentBackground={activeConfiguration.background}
                            disabled={!canEdit || !workingCopy}
                            onApply={applyBackground}
                            showPreview={false}
                        />

                        {!activeConfiguration.background &&
                            (activeConfiguration.zones.length > 0 ||
                                activeConfiguration.countingLines.length > 0) && (
                                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                                    <p className="font-semibold text-slate-800">
                                        Saved configuration loaded from backend
                                    </p>
                                    <p className="mt-0.5">
                                        Attach a site image or video frame above to preview or edit{' '}
                                        {activeConfiguration.zones.length} zone(s) and{' '}
                                        {activeConfiguration.countingLines.length} counting line(s).
                                    </p>
                                    <ul className="mt-2 list-disc space-y-1 pl-4">
                                        {activeConfiguration.zones.map(z => (
                                            <li key={z.id}>
                                                <span className="font-medium text-slate-800">{z.name}</span>
                                                {' '}({z.points.length} vertices · {z.detectionClassIds.length} classes)
                                            </li>
                                        ))}
                                        {activeConfiguration.countingLines.map(l => (
                                            <li key={l.id}>
                                                <span className="font-medium text-slate-800">{l.name}</span>
                                                {' '}(Counting line · {l.direction})
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}

                        {activeConfiguration.background && (
                            <ZoneDrawingEditor
                                background={activeConfiguration.background}
                                zones={activeConfiguration.zones}
                                countingLines={activeConfiguration.countingLines}
                                availableClasses={availableClasses}
                                disabled={!canEdit || !workingCopy}
                                onZonesChange={updateZones}
                                onCountingLinesChange={updateCountingLines}
                            />
                        )}
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                        <div className="text-xs text-slate-500">
                            <Clock3 className="mr-1 inline h-3.5 w-3.5" />
                            Last saved: {formatDate(activeConfiguration.updatedAt)}
                        </div>

                        {canEdit && workingCopy && (
                            <div className="flex flex-wrap gap-2">
                                <button
                                    onClick={handleDiscard}
                                    className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                                >
                                    <RotateCcw className="h-4 w-4" />
                                    Discard
                                </button>
                                <button
                                    onClick={handleSave}
                                    disabled={!workingCopy.hasUnsavedChanges || isSaving}
                                    className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                                >
                                    <Save className="h-4 w-4" />
                                    {isSaving ? 'Saving...' : 'Save changes'}
                                </button>
                            </div>
                        )}
                    </div>

                    {workingCopy?.hasUnsavedChanges && (
                        <p className="flex items-center gap-2 text-xs font-medium text-amber-700">
                            <Clock3 className="h-4 w-4" />
                            Unsaved changes — the saved configuration is unchanged.
                        </p>
                    )}

                    {workingCopy && !workingCopy.hasUnsavedChanges && (
                        <p className="flex items-center gap-2 text-xs text-emerald-700">
                            <Check className="h-4 w-4" />
                            Working copy matches the saved configuration.
                        </p>
                    )}

                    {saveMessage && (
                        <p role="status" className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
                            <Check className="h-4 w-4" />
                            {saveMessage}
                        </p>
                    )}

                    {saveError && (
                        <p role="alert" className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                            <AlertCircle className="h-4 w-4" />
                            {saveError}
                        </p>
                    )}
                </section>
            )}

            {!activeConfiguration && (
                <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                    No camera configuration is available for this site.
                </div>
            )}

            <AddSiteModal
                isOpen={showAddSiteModal}
                onClose={() => setShowAddSiteModal(false)}
                users={siteUsers}
                onCreated={(created) => {
                    setLoadedSites(prev => [created, ...prev.filter(s => s.id !== created.id)])
                    setConfigurations(prev => {
                        const existingCameraIds = new Set(prev.map(c => c.cameraId))
                        const additions = createDefaultCameraConfigsForSite(created).filter(
                            cfg => !existingCameraIds.has(cfg.cameraId),
                        )
                        return additions.length > 0 ? [...prev, ...additions] : prev
                    })
                    selectSite(created.id)
                    setRetryNonce(n => n + 1)
                }}
            />
        </div>
    )
}
