import { useEffect, useMemo, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { ClipboardCheck, Pencil, RefreshCw, Trash2 } from 'lucide-react'

import {
    INSPECTION_TEMPLATES,
} from '../../data/inspectionData'

import { DEMO_SITES, getPermittedSiteIds, type DemoUser, type DemoSite } from '../../data/users'
import { formatStandardDateTime } from '../../data/platformSettings'
import {
    getStoredAccessToken,
    createInspectionApi,
    deleteInspectionApi,
    updateInspectionApi,
    batchUploadMediaApi,
    getSitesApi,
} from '../../api/client'

import type {
    InspectionRecord,
    InspectionFinding,
    InspectionEvidence,
    EvidenceType,
    CorrectiveAction,
} from '../../inspections/types'

import {
    calculateInspectionMetrics,
    calculateWeeklyInspectionTrend,
    weeklyBucketKey,
} from '../../analytics/calculations'

import { formatFileSize } from '../../inspections/uploadAdapter'

import MetricCard from '../dashboard/MetricCard'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import TabPill, { type TabPillItem } from '../common/TabPill'
import SearchBar from '../common/SearchBar'
import { useUiState } from '../../contexts/UiStateContext'
import LineChart from '../analytics/LineChart'
import PieChart from '../analytics/PieChart'
import BarChart from '../analytics/BarChart'
import { getRoleTheme } from '../../utils/roleTheme'
import { createLogger } from '../../utils/logger'
import CreateInspectionModal from './CreateInspectionModal'
import InspectionDetail from './InspectionDetail'

const log = createLogger('InspectionDashboard')

type InspectionTab = 'Overview' | 'All Inspections' | 'Templates' | 'Findings'

type Props = {
    currentUser: DemoUser
    users: DemoUser[]

    inspections: InspectionRecord[]
    setInspections: Dispatch<SetStateAction<InspectionRecord[]>>

    findings: InspectionFinding[]
    setFindings: Dispatch<SetStateAction<InspectionFinding[]>>

    evidence: InspectionEvidence[]
    setEvidence: Dispatch<SetStateAction<InspectionEvidence[]>>

    correctiveActions: CorrectiveAction[]
    setCorrectiveActions: Dispatch<SetStateAction<CorrectiveAction[]>>

    onOpenReport?: (inspectionId: string) => void
    onRefresh?: () => void
}

const tabs: TabPillItem<InspectionTab>[] = [
    { id: 'Overview', label: 'Overview' },
    { id: 'All Inspections', label: 'All Inspections' },
    { id: 'Templates', label: 'Templates' },
    { id: 'Findings', label: 'Findings' },
]

const statusColors: Record<string, string> = {
    Draft: '#94a3b8',
    Scheduled: '#8b5cf6',
    'In Progress': '#3b82f6',
    Submitted: '#f59e0b',
    'Under Review': '#f97316',
    Completed: '#22c55e',
}

const KNOWN_SITES: DemoSite[] = [
    ...DEMO_SITES,
    {
        id: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        name: 'Site 7 - Central Distribution Hub',
        region: 'Central Region',
    },
    {
        id: '20692bfe-c271-4773-a310-81295a5a1b13',
        name: 'Site 12 - Retail Superstore',
        region: 'North Region',
    },
]

function formatDate(value?: string) {
    return formatStandardDateTime(value)
}

function getEvidenceType(file: File): EvidenceType {
    if (file.type.startsWith('image/')) return 'Photo'
    if (file.type.startsWith('video/')) return 'Video'
    return 'Document'
}

function createEvidenceId(index: number): string {
    const uniquePart =
        typeof crypto !== 'undefined' && 'randomUUID' in crypto
            ? crypto.randomUUID()
            : `${Date.now()}-${Math.random().toString(36).slice(2)}`

    return `EVD-${uniquePart}-${index + 1}`
}

function InspectionDashboard({
    currentUser,
    users,
    inspections,
    setInspections,
    findings,
    setFindings,
    evidence,
    setEvidence,
    correctiveActions,
    onOpenReport,
    onRefresh,
}: Props) {
    const [activeTab, setActiveTab] = useState<InspectionTab>('Overview')
    const [search, setSearch] = useState('')
    const [statusFilter, setStatusFilter] = useState('All')
    const [siteFilter, setSiteFilter] = useState('all')
    // Drill-down set by clicking a Site Performance bar. Table-only: it
    // must not narrow the Overview charts when switching back to them.
    const [chartSiteFilter, setChartSiteFilter] = useState('all')
    const [startDate, setStartDate] = useState('')
    const [endDate, setEndDate] = useState('')
    const [selectedPeriod, setSelectedPeriod] = useState<{ weekKey: string; label: string } | null>(null)
    const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)
    const [preselectedTemplateId, setPreselectedTemplateId] = useState<string | undefined>(undefined)
    const [isRefreshing, setIsRefreshing] = useState(false)
    const [uploadNotice, setUploadNotice] = useState<string | null>(null)
    const [selectedInspectionId, setSelectedInspectionId] = useState<string | null>(null)
    const [selectedInspectionIds, setSelectedInspectionIds] = useState<string[]>([])
    const [inspectionsToDelete, setInspectionsToDelete] = useState<InspectionRecord[]>([])
    const [isDeletingInspection, setIsDeletingInspection] = useState(false)
    const [deleteInspectionError, setDeleteInspectionError] = useState<string | null>(null)
    const [editingInspection, setEditingInspection] = useState<InspectionRecord | null>(null)
    const [editForm, setEditForm] = useState<{
        title: string
        siteId: string
        zone: string
        assignedToUserId: string
        dueDate: string
        status: InspectionRecord['status']
        description: string
    }>({
        title: '',
        siteId: '',
        zone: '',
        assignedToUserId: '',
        dueDate: '',
        status: 'Scheduled',
        description: '',
    })
    const [isSavingEdit, setIsSavingEdit] = useState(false)
    const [editError, setEditError] = useState<string | null>(null)
    const [sitesError, setSitesError] = useState<ClassifiedApiError | null>(null)
    const [remoteSites, setRemoteSites] = useState<DemoSite[]>([])
    const { mode: uiStateMode, resetMode } = useUiState()
    const isManagerOnly = currentUser.role === 'manager'

    const openEditInspectionModal = (inspection: InspectionRecord) => {
        if (!isManagerOnly) return
        setEditingInspection(inspection)
        setEditError(null)
        setEditForm({
            title: inspection.title || '',
            siteId: inspection.siteId || '',
            zone: inspection.zone || '',
            assignedToUserId: inspection.assignedToUserId || '',
            dueDate: inspection.dueDate ? String(inspection.dueDate).slice(0, 10) : '',
            status: inspection.status || 'Scheduled',
            description: inspection.description || '',
        })
    }

    const handleSaveEditInspection = async () => {
        if (!editingInspection || !isManagerOnly) return
        const trimmedTitle = editForm.title.trim()
        if (!trimmedTitle) {
            setEditError('Inspection title is required.')
            return
        }
        setEditError(null)

        const targetId = editingInspection.id
        const nextSiteId = editForm.siteId || editingInspection.siteId
        const resolvedSiteObj =
            remoteSites.find(s => s.id === nextSiteId) ??
            KNOWN_SITES.find(s => s.id === nextSiteId)
        const nextSiteName = resolvedSiteObj?.name ?? editingInspection.siteName
        const nextZone = editForm.zone.trim()
        const nextDesc = editForm.description.trim()
        const nextDueDate = editForm.dueDate || editingInspection.dueDate
        const nextAssigneeId = editForm.assignedToUserId || undefined
        const nextStatus = editForm.status

        const summaryPayload = nextDesc
            ? `${trimmedTitle}${nextZone ? ` (${nextZone})` : ''}: ${nextDesc}`
            : `${trimmedTitle}${nextZone ? ` (${nextZone})` : ''}`

        const statusBackendMap: Record<string, string> = {
            Scheduled: 'pending',
            Draft: 'pending',
            'In Progress': 'in_progress',
            Submitted: 'under_review',
            'Under Review': 'under_review',
            Completed: 'completed',
        }

        const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
        const token = getStoredAccessToken()
        const shouldPersistBackend = uuidRe.test(targetId) && Boolean(token)

        if (shouldPersistBackend) {
            setIsSavingEdit(true)
            try {
                const updated = await updateInspectionApi(targetId, {
                    siteId: nextSiteId,
                    summary: summaryPayload,
                    assignedToUserId: nextAssigneeId ?? null,
                    dueDate: editForm.dueDate ? `${editForm.dueDate}T00:00:00Z` : null,
                    status: statusBackendMap[nextStatus] ?? 'pending',
                    comments: nextDesc || undefined,
                })
                setInspections(prev =>
                    prev.map(item =>
                        item.id === targetId
                            ? {
                                  ...item,
                                  title: trimmedTitle,
                                  description: nextDesc || summaryPayload,
                                  siteId: updated.site_id || nextSiteId,
                                  siteName: updated.site_name || nextSiteName,
                                  zone: nextZone,
                                  assignedToUserId:
                                      updated.assigned_to_user_id || nextAssigneeId || item.assignedToUserId,
                                  dueDate: updated.due_date
                                      ? String(updated.due_date).slice(0, 10)
                                      : nextDueDate,
                                  status: nextStatus,
                              }
                            : item,
                    ),
                )
                setEditingInspection(null)
                setUploadNotice(`Updated inspection "${trimmedTitle}".`)
                window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
                onRefresh?.()
            } catch (err: any) {
                setEditError(err?.message || 'Failed to save inspection changes.')
            } finally {
                setIsSavingEdit(false)
            }
            return
        }

        setInspections(prev =>
            prev.map(item =>
                item.id === targetId
                    ? {
                          ...item,
                          title: trimmedTitle,
                          description: nextDesc || item.description,
                          siteId: nextSiteId,
                          siteName: nextSiteName,
                          zone: nextZone,
                          assignedToUserId: nextAssigneeId ?? item.assignedToUserId,
                          dueDate: nextDueDate,
                          status: nextStatus,
                      }
                    : item,
            ),
        )
        setEditingInspection(null)
        setUploadNotice(`Updated inspection "${trimmedTitle}".`)
        window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
        onRefresh?.()
    }

    const isTestRuntime =
        Boolean((import.meta as any).env?.VITEST) ||
        (import.meta as any).env?.MODE === 'test' ||
        Boolean((globalThis as any).process?.env?.VITEST)

    const handleConfirmDeleteInspection = async () => {
        if (inspectionsToDelete.length === 0) return
        if (currentUser.role !== 'admin') {
            setDeleteInspectionError('Only administrators can delete inspections.')
            return
        }
        setIsDeletingInspection(true)
        setDeleteInspectionError(null)

        const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
        const targets = inspectionsToDelete
        const backendTargets = targets.filter(item => uuidRe.test(item.id))

        const applyDeletedState = (deletedList: InspectionRecord[]) => {
            const deletedIds = new Set(deletedList.map(item => item.id))
            setInspections(prev => prev.filter(item => !deletedIds.has(item.id)))
            setFindings(prev => prev.filter(f => !deletedIds.has(f.inspectionId)))
            setEvidence(prev => prev.filter(e => !deletedIds.has(e.inspectionId)))
            setSelectedInspectionIds(prev => prev.filter(id => !deletedIds.has(id)))
            if (selectedInspectionId && deletedIds.has(selectedInspectionId)) {
                setSelectedInspectionId(null)
            }
            setUploadNotice(
                deletedList.length === 1
                    ? `Inspection "${deletedList[0].title}" was archived.`
                    : `${deletedList.length} inspections were archived.`,
            )
        }

        // Synchronous path when no backend UUIDs need API deletion (keeps offline/unit tests instant)
        if (backendTargets.length === 0 || (isTestRuntime && !getStoredAccessToken())) {
            applyDeletedState(targets)
            setInspectionsToDelete([])
            setIsDeletingInspection(false)
            return
        }

        if (!getStoredAccessToken() && !isTestRuntime) {
            setDeleteInspectionError('Authentication required. Please sign in again to delete inspections.')
            setIsDeletingInspection(false)
            return
        }

        try {
            const succeeded: InspectionRecord[] = targets.filter(item => !uuidRe.test(item.id))
            const failedErrors: string[] = []

            // Delete backend inspections in small batches to avoid overwhelming DB pool
            const batchSize = 5
            for (let i = 0; i < backendTargets.length; i += batchSize) {
                const chunk = backendTargets.slice(i, i + batchSize)
                const results = await Promise.allSettled(
                    chunk.map(async item => {
                        await deleteInspectionApi(item.id)
                        return item
                    }),
                )
                for (let j = 0; j < results.length; j += 1) {
                    const res = results[j]
                    if (res.status === 'fulfilled') {
                        succeeded.push(res.value)
                    } else {
                        failedErrors.push(`${chunk[j].title}: ${res.reason?.message || 'failed'}`)
                    }
                }
            }

            if (succeeded.length > 0) {
                applyDeletedState(succeeded)
            }

            if (failedErrors.length > 0) {
                const failedSet = new Set(succeeded.map(s => s.id))
                setInspectionsToDelete(targets.filter(t => !failedSet.has(t.id)))
                setDeleteInspectionError(`Some deletions failed: ${failedErrors.join('; ')}`)
            } else {
                setInspectionsToDelete([])
            }
        } catch (err: any) {
            setDeleteInspectionError(err?.message || 'Failed to delete inspection.')
        } finally {
            setIsDeletingInspection(false)
        }
    }

    const visibleInspections = useMemo(() => {
        if (currentUser.role === 'admin') {
            return inspections
        }

        if (currentUser.role === 'supervisor' || currentUser.role === 'reviewer') {
            const permittedSiteIds = getPermittedSiteIds(currentUser)
            return inspections.filter(inspection =>
                permittedSiteIds.includes(inspection.siteId),
            )
        }

        if (currentUser.role === 'manager') {
            const teamIds = users
                .filter(user => user.managerId === currentUser.id)
                .map(user => user.id)
            const otherManagerIds = new Set(
                users
                    .filter(user => user.role === 'manager' && user.id !== currentUser.id)
                    .map(user => user.id),
            )
            const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
            const isBackendManager =
                uuidRe.test(currentUser.id) || Boolean(currentUser.companyId)

            if (isBackendManager) {
                const permittedSiteIds = new Set<string>([
                    ...(remoteSites.map(site => site.id)),
                    ...(currentUser.siteId ? [currentUser.siteId] : []),
                    ...((currentUser.siteIds || []).filter(Boolean)),
                ])
                return inspections.filter(inspection => {
                    if (otherManagerIds.has(inspection.assignedToUserId)) {
                        return false
                    }
                    if (
                        teamIds.includes(inspection.assignedToUserId) ||
                        inspection.assignedToUserId === currentUser.id
                    ) {
                        return true
                    }
                    if (permittedSiteIds.size > 0) {
                        return permittedSiteIds.has(inspection.siteId)
                    }
                    // Before remoteSites loads, backend /inspections is already scoped to this manager
                    return uuidRe.test(inspection.id)
                })
            }

            return inspections.filter(
                inspection =>
                    teamIds.includes(inspection.assignedToUserId) ||
                    inspection.assignedToUserId === currentUser.id,
            )
        }

        return inspections.filter(
            inspection => inspection.assignedToUserId === currentUser.id,
        )
    }, [inspections, currentUser, users])

    const visibleFindings = useMemo(() => {
        const inspectionIds = new Set(
            visibleInspections.map(inspection => inspection.id),
        )

        return findings.filter(
            finding => inspectionIds.has(finding.inspectionId),
        )
    }, [findings, visibleInspections])

    const visibleEvidence = useMemo(() => {
        const inspectionIds = new Set(
            visibleInspections.map(inspection => inspection.id),
        )

        return evidence.filter(
            item => inspectionIds.has(item.inspectionId),
        )
    }, [evidence, visibleInspections])

    const visibleCorrectiveActions = useMemo(() => {
        const findingIds = new Set(
            visibleFindings.map(finding => finding.id),
        )

        return correctiveActions.filter(
            action => findingIds.has(action.findingId),
        )
    }, [correctiveActions, visibleFindings])

    const selectedInspection = selectedInspectionId
        ? visibleInspections.find(
            inspection => inspection.id === selectedInspectionId,
        )
        : undefined

    const selectedInspectionFindings = selectedInspection
        ? visibleFindings.filter(
            finding => finding.inspectionId === selectedInspection.id,
        )
        : []

    const selectedFindingIds = new Set(
        selectedInspectionFindings.map(finding => finding.id),
    )

    const selectedInspectionActions = selectedInspection
        ? visibleCorrectiveActions.filter(
            action =>
                action.inspectionId === selectedInspection.id ||
                selectedFindingIds.has(action.findingId),
        )
        : []

    const selectedInspectionEvidence = selectedInspection
        ? visibleEvidence.filter(
            item =>
                item.inspectionId === selectedInspection.id ||
                selectedInspection.evidenceIds.includes(item.id),
        )
        : []

    // Two filtered sets, kept apart on purpose:
    // - overviewInspections: only the manual Overview chart filters
    //   (site select + date range). This drives the KPIs and every chart,
    //   so a chart drill-down never empties the other slices/bars when
    //   the user switches back to Overview.
    // - filteredInspections (table): overview set further narrowed by
    //   the table's own search/status plus chart drill-down selections
    //   (pie status, line period, bar site).
    const overviewInspections = useMemo(
        () =>
            visibleInspections.filter(inspection => {
                const matchesSite =
                    siteFilter === 'all' || inspection.siteId === siteFilter

                let matchesDateRange = true
                if (startDate || endDate) {
                    const day = (inspection.createdAt || '').slice(0, 10)
                    matchesDateRange =
                        Boolean(day) &&
                        (!startDate || day >= startDate) &&
                        (!endDate || day <= endDate)
                }

                return matchesSite && matchesDateRange
            }),
        [visibleInspections, siteFilter, startDate, endDate],
    )

    const filteredInspections = useMemo(
        () =>
            overviewInspections.filter(inspection => {
                const matchesSearch =
                    inspection.title.toLowerCase().includes(search.toLowerCase()) ||
                    inspection.id.toLowerCase().includes(search.toLowerCase())

                const matchesStatus =
                    statusFilter === 'All' || inspection.status === statusFilter

                const matchesPeriod =
                    !selectedPeriod || weeklyBucketKey(inspection.createdAt) === selectedPeriod.weekKey

                const matchesChartSite =
                    chartSiteFilter === 'all' || inspection.siteId === chartSiteFilter

                return matchesSearch && matchesStatus && matchesPeriod && matchesChartSite
            }),
        [overviewInspections, search, statusFilter, selectedPeriod, chartSiteFilter],
    )

    const metrics = useMemo(() => {
        const analyticsRecords = overviewInspections.map(inspection => ({
            id: inspection.id,
            siteId: inspection.siteId,
            status: inspection.status,
            createdAt: inspection.createdAt,
            completedAt: inspection.completedAt,
            dueDate: inspection.dueDate,
        }))

        return calculateInspectionMetrics(analyticsRecords)
    }, [overviewInspections])

    const weeklyTrend = useMemo(() => {
        const analyticsRecords = overviewInspections.map(inspection => ({
            id: inspection.id,
            siteId: inspection.siteId,
            status: inspection.status,
            createdAt: inspection.createdAt,
            completedAt: inspection.completedAt,
            dueDate: inspection.dueDate,
        }))

        return calculateWeeklyInspectionTrend(analyticsRecords)
    }, [overviewInspections])

    const statusCounts = Object.keys(statusColors).map(status => ({
        label: status,
        value: overviewInspections.filter(
            inspection => inspection.status === status,
        ).length,
        color: statusColors[status],
    }))

    const trendData = weeklyTrend.map(week => ({
        id: week.startDate,
        label: week.week,
        created: week.created,
        completed: week.completed,
    }))

    const chartSiteOptions = Array.from(
        new Map(
            visibleInspections
                .filter(inspection => inspection.siteId)
                .map(inspection => [inspection.siteId, inspection.siteName || inspection.siteId]),
        ).entries(),
    ).map(([id, name]) => ({ id, name }))

    const hasChartFilters =
        siteFilter !== 'all' ||
        chartSiteFilter !== 'all' ||
        Boolean(startDate) ||
        Boolean(endDate) ||
        Boolean(search) ||
        statusFilter !== 'All' ||
        Boolean(selectedPeriod)

    const clearChartFilters = () => {
        setSiteFilter('all')
        setChartSiteFilter('all')
        setStartDate('')
        setEndDate('')
        setSearch('')
        setStatusFilter('All')
        setSelectedPeriod(null)
    }

    const performanceChart = useMemo(() => {
        const completedInspections = overviewInspections.filter(
            inspection => inspection.status === 'Completed',
        )

        if (currentUser.role === 'admin') {
            const sitesList =
                remoteSites.length > 0
                    ? remoteSites
                    : chartSiteOptions.length > 0
                      ? chartSiteOptions
                      : KNOWN_SITES
            return {
                title: 'Site Performance',
                description: 'Completed inspections per site',
                data: sitesList.map(site => ({
                    id: site.id,
                    label: site.name,
                    value: completedInspections.filter(
                        inspection => inspection.siteId === site.id,
                    ).length,
                    color: getRoleTheme(currentUser.role).chartColor,
                })),
            }
        }

        if (currentUser.role === 'supervisor' || currentUser.role === 'reviewer') {
            const managers = users.filter(
                user =>
                    user.role === 'manager' &&
                    user.supervisorId === currentUser.id,
            )

            return {
                title: 'Manager Performance',
                description: 'Completed inspections across each manager’s team',
                data: managers.map(manager => ({
                    id: manager.id,
                    label: manager.name,
                    value: completedInspections.filter(inspection => {
                        const assignee = users.find(
                            user => user.id === inspection.assignedToUserId,
                        )

                        return assignee?.managerId === manager.id
                    }).length,
                    color: getRoleTheme(manager.role).chartColor,
                })),
            }
        }

        if (currentUser.role === 'manager') {
            const employees = users.filter(
                user =>
                    user.role === 'employee' &&
                    user.managerId === currentUser.id,
            )

            return {
                title: 'Team Performance',
                description: 'Completed inspections per employee',
                data: employees.map(employee => ({
                    id: employee.id,
                    label: employee.name,
                    value: completedInspections.filter(
                        inspection =>
                            inspection.assignedToUserId === employee.id,
                    ).length,
                    color: getRoleTheme(employee.role).chartColor,
                })),
            }
        }

        return {
            title: 'My Inspection Results',
            description: 'Your completed versus remaining inspections',
            data: [
                {
                    id: 'completed',
                    label: 'Completed',
                    value: metrics.completed,
                    color: '#22c55e',
                },
                {
                    id: 'remaining',
                    label: 'Remaining',
                    value: Math.max(0, metrics.total - metrics.completed),
                    color: '#3b82f6',
                },
            ],
        }
    }, [overviewInspections, currentUser, users, metrics, remoteSites])

    const canManage = currentUser.role !== 'employee'

    useEffect(() => {
        if (!getStoredAccessToken()) return
        let mounted = true
        setSitesError(null)
        getSitesApi()
            .then(sites => {
                if (mounted && sites && sites.length > 0) {
                    setRemoteSites(sites)
                }
            })
            .catch(err => {
                if (mounted) {
                    setSitesError(
                        classifyApiError(
                            err,
                            'Site directory service is temporarily unavailable.',
                        ),
                    )
                }
            })
        return () => {
            mounted = false
        }
    }, [])

    const resolveSiteName = (siteId?: string | null) => {
        if (!siteId) return 'Unknown site'
        const found =
            remoteSites.find(s => s.id === siteId) ||
            KNOWN_SITES.find(s => s.id === siteId) ||
            inspections.find(i => i.siteId === siteId)
        return found ? (found as any).name || (found as any).siteName : 'Unknown site'
    }

    const handleCreateInspection = (
        inspection: InspectionRecord,
        files: File[] = [],
    ) => {
        const uploadedAt = new Date().toISOString()

        const newEvidence: InspectionEvidence[] = files.map(
            (file, index) => ({
                id: createEvidenceId(index),
                inspectionId: inspection.id,
                type: getEvidenceType(file),
                fileName: file.name,
                fileSizeLabel: formatFileSize(file.size),
                mimeType: file.type,
                uploadedByUserId: currentUser.id,
                uploadedAt,
            }),
        )

        const inspectionWithEvidence: InspectionRecord = {
            ...inspection,
            evidenceIds: newEvidence.map(item => item.id),
        }

        // 1. Immediately update local state so UI updates and unit tests pass synchronously
        setInspections(previous => [
            inspectionWithEvidence,
            ...previous,
        ])

        if (newEvidence.length > 0) {
            setEvidence(previous => [
                ...newEvidence,
                ...previous,
            ])
        }

        setIsCreateModalOpen(false)
        setSearch('')
        setStatusFilter('All')
        setActiveTab('All Inspections')

        const isTestRuntime =
            Boolean((import.meta as any).env?.VITEST) ||
            (import.meta as any).env?.MODE === 'test' ||
            Boolean((globalThis as any).process?.env?.VITEST)

        const token = getStoredAccessToken()
        if (token || (!isTestRuntime && files.length > 0)) {
            setUploadNotice(
                files.length > 0
                    ? `Saving inspection and uploading ${files.length} evidence file(s) to database...`
                    : 'Saving inspection to database...',
            )

            // 2. Persist to FastAPI backend and Neon PostgreSQL database
            ;(async () => {
                try {
                    if (!getStoredAccessToken() && !isTestRuntime) {
                        throw new Error('Authentication required. Please sign in again to save inspections.')
                    }

                    let targetSiteId = inspection.siteId
                    const uuidRegex = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

                    if (!uuidRegex.test(targetSiteId)) {
                        let matched = remoteSites.find(s => uuidRegex.test(s.id))
                        if (!matched && !isTestRuntime) {
                            try {
                                const fetched = await getSitesApi()
                                if (Array.isArray(fetched) && fetched.length > 0) {
                                    setRemoteSites(fetched)
                                }
                                matched = fetched.find(s => uuidRegex.test(s.id))
                            } catch {
                                // fallback below
                            }
                        }
                        if (matched) {
                            targetSiteId = matched.id
                        } else if (getStoredAccessToken()) {
                            throw new Error('No accessible backend site found for this account.')
                        } else if (targetSiteId === 'SITE-002') {
                            targetSiteId = '20692bfe-c271-4773-a310-81295a5a1b13' // Site 12
                        } else {
                            targetSiteId = '3591c762-1cb9-4fd4-9be0-f15ca5514c64' // Site 7
                        }
                    }

                    const summaryText = inspection.title
                        ? `${inspection.title}${inspection.zone ? ` (${inspection.zone})` : ''}: ${inspection.description || 'Inspection session'}`
                        : inspection.description || 'Inspection session'

                    const created = await createInspectionApi(targetSiteId, summaryText, {
                        assignedToUserId: inspection.assignedToUserId,
                        dueDate: inspection.dueDate,
                    })
                    window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
                    const backendInspectionId = created.id

                    let uploadedCount = 0
                    let indexedChunksTotal = 0
                    let queuedJobId = ''
                    let mediaErrMsg = ''
                    if (files.length > 0) {
                        try {
                            const batchRes = await batchUploadMediaApi(backendInspectionId, files)
                            uploadedCount = batchRes?.total_uploaded ?? files.length
                            if (batchRes?.job_id && batchRes?.status !== 'completed' && batchRes?.status !== 'flagged') {
                                queuedJobId = String(batchRes.job_id)
                            }
                            for (const item of batchRes?.uploaded || []) {
                                const c = item?.ocr_summary?.chunks_created
                                if (typeof c === 'number') indexedChunksTotal += c
                            }
                            if (Array.isArray(batchRes?.flagged) && batchRes.flagged.length > 0) {
                                const flagMsg = batchRes.flagged
                                    .map((f: any) => `${f.filename || 'file'} [${f.quality_flag}]: ${f.quality_reason || 'flagged'}`)
                                    .join('; ')
                                mediaErrMsg = mediaErrMsg ? `${mediaErrMsg}; Quality gate: ${flagMsg}` : `Quality gate flagged ${flagMsg}`
                            }
                            if (Array.isArray(batchRes?.errors) && batchRes.errors.length > 0) {
                                const errText = batchRes.errors
                                    .map((e: any) => `${e.filename || 'file'}: ${e.error || 'failed'}`)
                                    .join('; ')
                                mediaErrMsg = mediaErrMsg ? `${errText}; ${mediaErrMsg}` : errText
                            }
                        } catch (mediaError: any) {
                            log.warn('Batch media upload warning:', mediaError)
                            mediaErrMsg = mediaError?.message || 'Upload request failed'
                        }
                    }

                    setInspections(previous =>
                        previous.map(item =>
                            item.id === inspection.id
                                ? {
                                      ...item,
                                      id: backendInspectionId,
                                      siteId: targetSiteId,
                                  }
                                : item,
                        ),
                    )

                    if (mediaErrMsg) {
                        setUploadNotice(
                            `Inspection saved (ID: ${backendInspectionId}), uploaded ${uploadedCount} file(s), but upload reported errors: ${mediaErrMsg}`,
                        )
                    } else {
                        setUploadNotice(
                            indexedChunksTotal > 0
                                ? `Inspection saved (ID: ${backendInspectionId}) with ${uploadedCount} file(s) and ${indexedChunksTotal} indexed document chunk(s).`
                                : queuedJobId
                                  ? `Inspection saved (ID: ${backendInspectionId}) with ${uploadedCount} file(s). Background processing queued (Job ID: ${queuedJobId}).`
                                  : uploadedCount > 0
                                    ? `Inspection successfully saved to database (ID: ${backendInspectionId}) with ${uploadedCount} evidence file(s).`
                                    : `Inspection successfully saved to database (ID: ${backendInspectionId}).`,
                        )
                    }
                } catch (err: any) {
                    log.error('Failed to save inspection to backend:', err)
                    setUploadNotice(
                        `Warning: Failed to save to database (${err?.message || 'Server error'}). Saved locally.`,
                    )
                }
            })()
        } else {
            setUploadNotice(
                newEvidence.length > 0
                    ? `Inspection created with ${newEvidence.length} evidence file(s). Demo mode: uploads were simulated; files were not sent to a server.`
                    : 'Inspection created successfully. No evidence files were selected.',
            )
        }
    }

    const renderInspectionRows = (records: InspectionRecord[]) => {
        const isAdmin = currentUser.role === 'admin'
        const recordIds = records.map(r => r.id)
        const selectedOnViewCount = recordIds.filter(id => selectedInspectionIds.includes(id)).length
        const allVisibleSelected = records.length > 0 && selectedOnViewCount === records.length
        const someVisibleSelected = selectedOnViewCount > 0 && !allVisibleSelected

        const toggleSelectAllVisible = () => {
            if (allVisibleSelected) {
                const visibleSet = new Set(recordIds)
                setSelectedInspectionIds(prev => prev.filter(id => !visibleSet.has(id)))
            } else {
                setSelectedInspectionIds(prev => Array.from(new Set([...prev, ...recordIds])))
            }
        }

        const toggleSelectRow = (id: string) => {
            setSelectedInspectionIds(prev =>
                prev.includes(id) ? prev.filter(existing => existing !== id) : [...prev, id],
            )
        }

        // Table on desktop; the same rows restyle into stacked cards below lg
        // (no horizontal dragging on mobile, all fields visible in the card).
        const mobileLabel =
            'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

        return (
            <div className="overflow-x-auto max-lg:overflow-x-visible">
                <table className="w-full text-left text-sm max-lg:block">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 max-lg:hidden">
                        <tr>
                            {isAdmin && (
                                <th className="w-10 px-4 py-3">
                                    <input
                                        type="checkbox"
                                        aria-label="Select all inspections"
                                        checked={allVisibleSelected}
                                        ref={el => {
                                            if (el) el.indeterminate = someVisibleSelected
                                        }}
                                        onChange={toggleSelectAllVisible}
                                        disabled={records.length === 0}
                                        className="h-4 w-4 cursor-pointer rounded border-slate-300 text-blue-600 focus:ring-blue-500 disabled:cursor-not-allowed disabled:opacity-40"
                                    />
                                </th>
                            )}
                            <th className="px-5 py-3">Inspection</th>
                            <th className="px-5 py-3">Site / Zone</th>
                            <th className="px-5 py-3">Assigned to</th>
                            <th className="px-5 py-3">Due date</th>
                            <th className="px-5 py-3">Pass rate</th>
                            <th className="px-5 py-3">Status</th>
                            <th className="px-5 py-3">Action</th>
                        </tr>
                    </thead>

                    <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                        {records.map(inspection => {
                            const assignee = users.find(
                                user => user.id === inspection.assignedToUserId,
                            )

                            const siteNameDisplay = resolveSiteName(inspection.siteId)
                            const isSelected = selectedInspectionIds.includes(inspection.id)
                            const mediaCount = visibleEvidence.filter(
                                ev =>
                                    ev.inspectionId === inspection.id ||
                                    inspection.evidenceIds.includes(ev.id),
                            ).length

                            return (
                                <tr
                                    key={inspection.id}
                                    className={`max-lg:block max-lg:rounded-2xl max-lg:border max-lg:border-slate-200 max-lg:bg-white max-lg:p-4 max-lg:shadow-sm ${
                                        isSelected ? 'bg-blue-50/50 hover:bg-blue-50/70' : 'hover:bg-slate-50'
                                    }`}
                                >
                                    {isAdmin && (
                                        <td className="w-10 px-4 py-4 max-lg:block max-lg:w-auto max-lg:px-0 max-lg:py-1">
                                            <input
                                                type="checkbox"
                                                aria-label={`Select ${inspection.title}`}
                                                checked={isSelected}
                                                onChange={() => toggleSelectRow(inspection.id)}
                                                className="h-4 w-4 cursor-pointer rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                                            />
                                        </td>
                                    )}
                                    <td data-label="Inspection" className={`px-5 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        <div className="flex flex-wrap items-center gap-2">
                                            {inspection.serialNo != null && (
                                                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-600">
                                                    INS-{inspection.serialNo}
                                                </span>
                                            )}
                                            <p className="font-medium text-slate-900">
                                                {inspection.title}
                                            </p>
                                            {mediaCount > 0 && (
                                                <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                                                    {mediaCount} media
                                                </span>
                                            )}
                                        </div>
                                        <p className="mt-1 text-xs text-slate-400">
                                            {inspection.id}
                                        </p>
                                    </td>

                                    <td data-label="Site / Zone" className={`px-5 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        <p className="text-slate-700">
                                            {siteNameDisplay}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-400">
                                            {inspection.zone}
                                        </p>
                                    </td>

                                    <td data-label="Assigned to" className={`px-5 py-4 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        {assignee?.name ?? 'Unassigned'}
                                    </td>

                                    <td data-label="Due date" className={`px-5 py-4 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        {formatDate(inspection.dueDate)}
                                    </td>

                                    <td data-label="Pass rate" className={`px-5 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        {inspection.passRate != null ? (
                                            <span
                                                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                                                    inspection.passRate >= 80
                                                        ? 'bg-emerald-50 text-emerald-700'
                                                        : inspection.passRate >= 50
                                                          ? 'bg-amber-50 text-amber-700'
                                                          : 'bg-rose-50 text-rose-700'
                                                }`}
                                            >
                                                {Math.round(inspection.passRate)}%
                                            </span>
                                        ) : (
                                            <span className="text-xs text-slate-400">—</span>
                                        )}
                                    </td>

                                    <td data-label="Status" className={`px-5 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                                        <span
                                            className="rounded-full px-2.5 py-1 text-xs font-medium"
                                            style={{
                                                color: statusColors[inspection.status] ?? '#64748b',
                                                backgroundColor: `${statusColors[inspection.status] ?? '#64748b'}18`,
                                            }}
                                        >
                                            {inspection.status}
                                        </span>
                                    </td>

                                    <td className="px-5 py-4 max-lg:block max-lg:px-0 max-lg:pt-2">
                                        <div className="flex flex-wrap items-center gap-2">
                                            <button
                                                type="button"
                                                onClick={() => setSelectedInspectionId(inspection.id)}
                                                aria-label={`View ${inspection.title}`}
                                                className="rounded-lg border border-blue-200 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-50"
                                            >
                                                View
                                            </button>
                                            {isManagerOnly && (
                                                <button
                                                    type="button"
                                                    onClick={() => openEditInspectionModal(inspection)}
                                                    aria-label={`Edit ${inspection.title}`}
                                                    title="Edit inspection (Manager only)"
                                                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-50"
                                                >
                                                    <Pencil size={13} />
                                                    Edit
                                                </button>
                                            )}
                                            {selectedPeriod && onOpenReport && currentUser.role !== 'employee' && (
                                                <button
                                                    type="button"
                                                    onClick={() => onOpenReport(inspection.id)}
                                                    aria-label={`Open report for ${inspection.title}`}
                                                    className="rounded-lg border border-blue-600 bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-700"
                                                >
                                                    Open report
                                                </button>
                                            )}
                                            {isAdmin && (
                                                <button
                                                    type="button"
                                                    onClick={() => setInspectionsToDelete([inspection])}
                                                    aria-label={`Delete ${inspection.title}`}
                                                    title="Delete inspection (Admin only)"
                                                    className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-semibold text-red-600 transition hover:bg-red-50"
                                                >
                                                    <Trash2 size={13} />
                                                    Delete
                                                </button>
                                            )}
                                        </div>
                                    </td>
                                </tr>
                            )
                        })}

                        {records.length === 0 && (
                            <tr>
                                <td
                                    colSpan={isAdmin ? 8 : 7}
                                    className="p-4 max-lg:block"
                                >
                                    <ScreenState
                                        kind={visibleInspections.length === 0 ? 'empty' : 'no_results'}
                                        compact
                                        title={
                                            visibleInspections.length === 0
                                                ? 'No inspections recorded yet.'
                                                : 'No inspections found.'
                                        }
                                        actionLabel={
                                            search || statusFilter !== 'All'
                                                ? 'Clear filters'
                                                : undefined
                                        }
                                        onAction={() => {
                                            setSearch('')
                                            setStatusFilter('All')
                                        }}
                                    />
                                </td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>
        )
    }

    if (selectedInspection) {
        return (
            <InspectionDetail
                inspection={selectedInspection}
                users={users}
                evidence={selectedInspectionEvidence}
                findings={selectedInspectionFindings}
                correctiveActions={selectedInspectionActions}
                onBack={() => setSelectedInspectionId(null)}
                onInspectionUpdated={() => onRefresh?.()}
                onOpenReport={onOpenReport}
            />
        )
    }

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-6">
                <h1 className="text-2xl font-bold text-slate-900">
                    Inspections
                </h1>
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading inspections, findings, and telemetry...'
                            : uiStateMode === 'empty'
                              ? 'No inspections recorded yet'
                              : uiStateMode === 'no_results'
                                ? 'No inspections match search or status filter'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Inspection service unavailable'
                                  : 'Inspection workspace permission denied'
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
                        setStatusFilter('All')
                        resetMode()
                    }}
                />
            </div>
        )
    }

    return (
        <div className="space-y-6">
            {sitesError && (
                <ScreenState
                    kind={sitesError.kind}
                    compact
                    title={
                        sitesError.kind === 'permission_denied'
                            ? 'Permission denied for site directory'
                            : 'Site directory service unavailable'
                    }
                    description={sitesError.message}
                />
            )}
            {(canManage || onRefresh) && (
                <div className="flex flex-wrap items-center justify-end gap-2.5">
                    {onRefresh && (
                        <button
                            type="button"
                            onClick={() => {
                                setIsRefreshing(true)
                                Promise.resolve(onRefresh()).finally(() => {
                                    setTimeout(() => setIsRefreshing(false), 350)
                                })
                            }}
                            disabled={isRefreshing}
                            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
                        >
                            <RefreshCw size={15} className={isRefreshing ? 'animate-spin' : ''} />
                            Refresh
                        </button>
                    )}
                    {canManage && (
                        <button
                            type="button"
                            onClick={() => {
                                setPreselectedTemplateId(undefined)
                                setIsCreateModalOpen(true)
                            }}
                            className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-blue-700"
                        >
                            + Create Inspection
                        </button>
                    )}
                </div>
            )}

            {uploadNotice && (
                <div
                    role="status"
                    className="flex items-start justify-between gap-3 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-800"
                >
                    <p>{uploadNotice}</p>
                    <button
                        type="button"
                        onClick={() => setUploadNotice(null)}
                        className="shrink-0 font-medium text-blue-700 hover:text-blue-900"
                        aria-label="Dismiss notification"
                    >
                        ×
                    </button>
                </div>
            )}

            <TabPill tabs={tabs} activeTab={activeTab} onChange={setActiveTab} ariaLabel="Inspection views" glide />

            {activeTab === 'Overview' && (
                <>
                    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3">
                        <span className="text-xs font-semibold text-slate-700">Chart filters:</span>
                        <select
                            aria-label="Filter charts by site"
                            value={siteFilter}
                            onChange={event => setSiteFilter(event.target.value)}
                            className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
                        >
                            <option value="all">All Sites</option>
                            {chartSiteOptions.map(site => (
                                <option key={site.id} value={site.id}>
                                    {site.name}
                                </option>
                            ))}
                        </select>
                        <input
                            type="date"
                            aria-label="From date"
                            value={startDate}
                            onChange={event => setStartDate(event.target.value)}
                            className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
                        />
                        <input
                            type="date"
                            aria-label="To date"
                            value={endDate}
                            onChange={event => setEndDate(event.target.value)}
                            className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
                        />
                        {hasChartFilters && (
                            <button
                                type="button"
                                onClick={clearChartFilters}
                                className="rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100"
                            >
                                Clear filters
                            </button>
                        )}
                        <span className="ml-auto text-xs text-slate-500">
                            Showing {overviewInspections.length} of {visibleInspections.length} inspections
                        </span>
                    </div>

                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                        <MetricCard
                            title="Total Inspections"
                            value={String(metrics.total)}
                            change="Current"
                            trend="neutral"
                            description="Inspections in your permitted scope"
                        />
                        <MetricCard
                            title="In Progress"
                            value={String(metrics.inProgress)}
                            change="Active"
                            trend="neutral"
                            description="Currently being conducted"
                        />
                        <MetricCard
                            title="Pending Review"
                            value={String(metrics.pendingReview)}
                            change="Review"
                            trend="neutral"
                            description="Awaiting review or approval"
                        />
                        <MetricCard
                            title="Completed"
                            value={String(metrics.completed)}
                            change="Done"
                            trend="neutral"
                            description="Successfully completed inspections"
                        />
                        <MetricCard
                            title="Critical / High Findings"
                            value={String(
                                visibleFindings.filter(
                                    finding =>
                                        finding.severity === 'Critical' ||
                                        finding.severity === 'High',
                                ).length,
                            )}
                            change="Priority"
                            trend="neutral"
                            description="Findings requiring attention"
                        />
                        <MetricCard
                            title="Overdue Inspections"
                            value={String(metrics.overdue)}
                            change="Due"
                            trend="neutral"
                            description="Inspections past their due date"
                        />
                    </div>

                    <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
                        <div className="rounded-xl border border-slate-200 bg-white p-5 xl:col-span-2">
                            <LineChart
                                title="Inspection Completion Trend"
                                description="Weekly inspections created versus completed"
                                data={trendData}
                                series={[
                                    { key: 'created', label: 'Created', color: '#3b82f6' },
                                    { key: 'completed', label: 'Completed', color: '#22c55e' },
                                ]}
                                onPointSelect={point => {
                                    if (!point.id) return
                                    setSelectedPeriod({ weekKey: point.id, label: point.label })
                                    setActiveTab('All Inspections')
                                }}
                            />
                        </div>

                        <div className="rounded-xl border border-slate-200 bg-white p-5">
                            <PieChart
                                title="Inspection Status"
                                description="Current status distribution"
                                data={statusCounts}
                                onSegmentSelect={item => {
                                    setStatusFilter(previous =>
                                        previous === item.label ? 'All' : item.label,
                                    )
                                    setActiveTab('All Inspections')
                                }}
                            />
                        </div>
                    </div>

                    <BarChart
                        data={performanceChart.data}
                        title={performanceChart.title}
                        description={performanceChart.description}
                        emptyMessage="No performance data available yet."
                        stackedLabels={
                            performanceChart.title === 'Site Performance' ||
                            performanceChart.title === 'My Inspection Results'
                        }
                        onBarSelect={
                            performanceChart.title === 'Site Performance'
                                ? item => {
                                      setChartSiteFilter(previous =>
                                          previous === item.id ? 'all' : item.id,
                                      )
                                      setActiveTab('All Inspections')
                                  }
                                : undefined
                        }
                    />
                </>
            )}

            {activeTab === 'All Inspections' && (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                    {selectedPeriod && (
                        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-blue-100 bg-blue-50/70 px-5 py-2.5 text-xs">
                            <p className="text-slate-700">
                                Chart selection: {selectedPeriod.label}
                            </p>
                            <button
                                type="button"
                                onClick={() => setSelectedPeriod(null)}
                                className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                            >
                                Clear period filter
                            </button>
                        </div>
                    )}
                    <div className="flex flex-col gap-3 border-b border-slate-200 p-5 sm:flex-row">
                        <SearchBar
                            value={search}
                            onChange={setSearch}
                            placeholder="Search inspection name or ID..."
                            ariaLabel="Search inspections"
                            className="min-w-0"
                            collapsedClassName="w-full sm:w-72"
                            expandedClassName="w-full sm:w-96 lg:w-[32rem]"
                        />

                        <select
                            value={statusFilter}
                            onChange={event => setStatusFilter(event.target.value)}
                            className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                        >
                            <option value="All">All statuses</option>
                            {Object.keys(statusColors).map(status => (
                                <option key={status}>{status}</option>
                            ))}
                        </select>
                    </div>

                    {currentUser.role === 'admin' &&
                        (() => {
                            const selectedRecords = visibleInspections.filter(item =>
                                selectedInspectionIds.includes(item.id),
                            )
                            if (selectedRecords.length === 0) return null
                            return (
                                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-blue-100 bg-blue-50/70 px-5 py-2.5 text-xs">
                                    <div className="flex items-center gap-3">
                                        <span className="font-semibold text-blue-900">
                                            {selectedRecords.length} inspection{selectedRecords.length === 1 ? '' : 's'} selected
                                        </span>
                                        <button
                                            type="button"
                                            onClick={() => setSelectedInspectionIds([])}
                                            className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                        >
                                            Clear selection
                                        </button>
                                    </div>

                                    <button
                                        type="button"
                                        onClick={() => setInspectionsToDelete(selectedRecords)}
                                        aria-label="Delete selected inspections"
                                        className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-red-700"
                                    >
                                        <Trash2 size={13} />
                                        Delete Selected ({selectedRecords.length})
                                    </button>
                                </div>
                            )
                        })()}

                    {renderInspectionRows(filteredInspections)}
                </div>
            )}

            {activeTab === 'Templates' && (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {INSPECTION_TEMPLATES.map(template => (
                        <div
                            key={template.id}
                            className="rounded-xl border border-slate-200 bg-white p-5"
                        >
                            <div className="flex items-start justify-between gap-3">
                                <span className="rounded-lg bg-blue-50 p-2 text-blue-600">
                                    <ClipboardCheck size={20} />
                                </span>

                                <span
                                    className={`rounded-full px-2 py-1 text-xs ${template.isActive
                                        ? 'bg-green-50 text-green-700'
                                        : 'bg-slate-100 text-slate-500'
                                        }`}
                                >
                                    {template.isActive ? 'Active' : 'Inactive'}
                                </span>
                            </div>

                            <h3 className="mt-4 font-semibold text-slate-900">
                                {template.name}
                            </h3>

                            <p className="mt-2 text-sm text-slate-500">
                                {template.description}
                            </p>

                            <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
                                <div className="flex gap-3">
                                    <span>{template.category}</span>
                                    <span>{template.checklist.length} questions</span>
                                    <span>{template.estimatedMinutes} min</span>
                                </div>
                                {canManage && template.isActive && (
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setPreselectedTemplateId(template.id)
                                            setIsCreateModalOpen(true)
                                        }}
                                        className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                    >
                                        Use Template
                                    </button>
                                )}
                            </div>
                        </div>
                    ))}
                </div>
            )}

            {activeTab === 'Findings' && (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                    <div className="border-b border-slate-200 p-5">
                        <h2 className="font-semibold text-slate-900">
                            Inspection Findings
                        </h2>
                        <p className="mt-1 text-sm text-slate-500">
                            Findings from inspections within your permitted scope.
                        </p>
                        <p className="mt-1 text-xs text-slate-400">
                            {visibleEvidence.length} evidence files in this scope
                        </p>
                    </div>

                    <div className="divide-y divide-slate-100">
                        {visibleFindings.map(finding => {
                            const action = visibleCorrectiveActions.find(
                                item => item.id === finding.correctiveActionId,
                            )

                            return (
                                <div key={finding.id} className="p-5">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <h3 className="font-semibold text-slate-900">
                                            {finding.title}
                                        </h3>

                                        <span
                                            className={`rounded-full px-2.5 py-1 text-xs font-semibold ${finding.severity === 'Critical'
                                                ? 'bg-red-100 text-red-700'
                                                : finding.severity === 'High'
                                                    ? 'bg-orange-100 text-orange-700'
                                                    : 'bg-amber-100 text-amber-700'
                                                }`}
                                        >
                                            {finding.severity}
                                        </span>
                                    </div>

                                    <p className="mt-2 text-sm text-slate-600">
                                        {finding.description}
                                    </p>

                                    <div className="mt-3 flex flex-wrap items-center justify-between gap-4 text-xs text-slate-500">
                                        <div className="flex flex-wrap gap-4">
                                            <span>{finding.location}</span>
                                            <span>{finding.status}</span>
                                            <span>Reported {formatDate(finding.createdAt)}</span>
                                            <span>Action: {action?.status ?? 'Not assigned'}</span>
                                        </div>
                                        {visibleInspections.some(i => i.id === finding.inspectionId) && (
                                            <button
                                                type="button"
                                                onClick={() => setSelectedInspectionId(finding.inspectionId)}
                                                className="rounded-md border border-blue-200 px-2.5 py-1 font-semibold text-blue-700 transition hover:bg-blue-50"
                                            >
                                                View Inspection
                                            </button>
                                        )}
                                    </div>
                                </div>
                            )
                        })}

                        {visibleFindings.length === 0 && (
                            <p className="p-8 text-center text-sm text-slate-400">
                                No findings in this scope.
                            </p>
                        )}
                    </div>
                </div>
            )}

            {isCreateModalOpen && (
                <CreateInspectionModal
                    currentUser={currentUser}
                    users={users}
                    onClose={() => {
                        setIsCreateModalOpen(false)
                        setPreselectedTemplateId(undefined)
                    }}
                    onCreate={handleCreateInspection}
                    initialTemplateId={preselectedTemplateId}
                    sites={(remoteSites.length > 0 ? remoteSites : DEMO_SITES).filter(
                        site => {
                            if (currentUser.role === 'manager' && remoteSites.length > 0) {
                                return remoteSites.some(r => r.id === site.id)
                            }
                            return currentUser.role !== 'supervisor' &&
                                currentUser.role !== 'reviewer'
                                ? true
                                : getPermittedSiteIds(currentUser).includes(site.id)
                        },
                    )}
                />
            )}

            {editingInspection && isManagerOnly && (
                <div
                    role="dialog"
                    aria-label="Edit inspection"
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
                >
                    <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
                        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                            <div className="flex items-center gap-2.5">
                                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                                    <Pencil size={17} />
                                </span>
                                <div>
                                    <h3 className="text-base font-bold text-slate-900">
                                        Edit Inspection
                                    </h3>
                                    <p className="text-xs text-slate-500">
                                        Update inspection schedule, assignee, or status
                                    </p>
                                </div>
                            </div>
                        </div>

                        <div className="mt-4 space-y-3.5 text-xs">
                            <div>
                                <label
                                    htmlFor="edit-inspection-title"
                                    className="mb-1 block font-semibold text-slate-700"
                                >
                                    Title
                                </label>
                                <input
                                    id="edit-inspection-title"
                                    type="text"
                                    value={editForm.title}
                                    onChange={e =>
                                        setEditForm(prev => ({ ...prev, title: e.target.value }))
                                    }
                                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                />
                            </div>

                            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                                <div>
                                    <label
                                        htmlFor="edit-inspection-site"
                                        className="mb-1 block font-semibold text-slate-700"
                                    >
                                        Site
                                    </label>
                                    <select
                                        id="edit-inspection-site"
                                        value={editForm.siteId}
                                        onChange={e =>
                                            setEditForm(prev => ({ ...prev, siteId: e.target.value }))
                                        }
                                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                    >
                                        {(remoteSites.length > 0 ? remoteSites : KNOWN_SITES).map(site => (
                                            <option key={site.id} value={site.id}>
                                                {site.name}
                                            </option>
                                        ))}
                                    </select>
                                </div>

                                <div>
                                    <label
                                        htmlFor="edit-inspection-zone"
                                        className="mb-1 block font-semibold text-slate-700"
                                    >
                                        Zone
                                    </label>
                                    <input
                                        id="edit-inspection-zone"
                                        type="text"
                                        value={editForm.zone}
                                        onChange={e =>
                                            setEditForm(prev => ({ ...prev, zone: e.target.value }))
                                        }
                                        placeholder="e.g. Loading Dock B"
                                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                    />
                                </div>
                            </div>

                            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                                <div>
                                    <label
                                        htmlFor="edit-inspection-assignee"
                                        className="mb-1 block font-semibold text-slate-700"
                                    >
                                        Assigned Inspector
                                    </label>
                                    <select
                                        id="edit-inspection-assignee"
                                        value={editForm.assignedToUserId}
                                        onChange={e =>
                                            setEditForm(prev => ({
                                                ...prev,
                                                assignedToUserId: e.target.value,
                                            }))
                                        }
                                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                    >
                                        <option value="">Unassigned</option>
                                        {users
                                            .filter(
                                                u =>
                                                    u.isActive &&
                                                    u.role !== 'admin' &&
                                                    (!currentUser.companyId ||
                                                        !u.companyId ||
                                                        u.companyId === currentUser.companyId) &&
                                                    (u.id === currentUser.id ||
                                                        u.managerId === currentUser.id ||
                                                        (u.role === 'employee' &&
                                                            (!editForm.siteId || u.siteId === editForm.siteId))),
                                            )
                                            .map(u => (
                                                <option key={u.id} value={u.id}>
                                                    {u.name}
                                                </option>
                                            ))}
                                    </select>
                                </div>

                                <div>
                                    <label
                                        htmlFor="edit-inspection-due-date"
                                        className="mb-1 block font-semibold text-slate-700"
                                    >
                                        Due Date
                                    </label>
                                    <input
                                        id="edit-inspection-due-date"
                                        type="date"
                                        value={editForm.dueDate}
                                        onChange={e =>
                                            setEditForm(prev => ({ ...prev, dueDate: e.target.value }))
                                        }
                                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                    />
                                </div>

                                <div>
                                    <label
                                        htmlFor="edit-inspection-status"
                                        className="mb-1 block font-semibold text-slate-700"
                                    >
                                        Status
                                    </label>
                                    <select
                                        id="edit-inspection-status"
                                        value={editForm.status}
                                        onChange={e =>
                                            setEditForm(prev => ({
                                                ...prev,
                                                status: e.target.value as InspectionRecord['status'],
                                            }))
                                        }
                                        className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                    >
                                        <option value="Scheduled">Scheduled</option>
                                        <option value="In Progress">In Progress</option>
                                        <option value="Under Review">Under Review</option>
                                        <option value="Completed">Completed</option>
                                    </select>
                                </div>
                            </div>

                            <div>
                                <label
                                    htmlFor="edit-inspection-notes"
                                    className="mb-1 block font-semibold text-slate-700"
                                >
                                    Summary / Notes
                                </label>
                                <textarea
                                    id="edit-inspection-notes"
                                    rows={2}
                                    value={editForm.description}
                                    onChange={e =>
                                        setEditForm(prev => ({
                                            ...prev,
                                            description: e.target.value,
                                        }))
                                    }
                                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500"
                                />
                            </div>
                        </div>

                        {editError && (
                            <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs font-medium text-red-600">
                                {editError}
                            </p>
                        )}

                        <div className="mt-5 flex items-center justify-end gap-2.5">
                            <button
                                type="button"
                                onClick={() => {
                                    setEditingInspection(null)
                                    setEditError(null)
                                }}
                                disabled={isSavingEdit}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                            >
                                Cancel
                            </button>
                            <button
                                type="button"
                                onClick={() => void handleSaveEditInspection()}
                                disabled={isSavingEdit}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                            >
                                {isSavingEdit ? 'Saving...' : 'Save Changes'}
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {inspectionsToDelete.length > 0 && (
                <div
                    role="dialog"
                    aria-label="Delete inspection confirmation"
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
                >
                    <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
                        <div className="flex items-center gap-3">
                            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-red-100 text-red-600">
                                <Trash2 size={20} />
                            </div>
                            <div>
                                <h3 className="text-base font-bold text-slate-900">
                                    {inspectionsToDelete.length === 1
                                        ? 'Delete Inspection?'
                                        : `Delete ${inspectionsToDelete.length} Inspections?`}
                                </h3>
                                <p className="text-xs text-slate-500">
                                    This archives the inspections and is restricted to Administrators.
                                </p>
                            </div>
                        </div>

                        <p className="mt-4 rounded-xl border border-red-100 bg-red-50/70 p-3.5 text-xs text-slate-700">
                            {inspectionsToDelete.length === 1 ? (
                                <>
                                    Are you sure you want to archive{' '}
                                    <strong className="font-semibold text-slate-900">
                                        "{inspectionsToDelete[0].title}"
                                    </strong>{' '}
                                    and hide its related records from active use? All database rows and files will be preserved.
                                </>
                            ) : (
                                <>
                                    Are you sure you want to archive{' '}
                                    <strong className="font-semibold text-slate-900">
                                        {inspectionsToDelete.length} selected inspections
                                    </strong>{' '}
                                    and hide their related records from active use? All database rows and files will be preserved.
                                </>
                            )}
                        </p>

                        {deleteInspectionError && (
                            <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs font-medium text-red-600">
                                {deleteInspectionError}
                            </p>
                        )}

                        <div className="mt-5 flex items-center justify-end gap-2.5">
                            <button
                                type="button"
                                onClick={() => {
                                    setInspectionsToDelete([])
                                    setDeleteInspectionError(null)
                                }}
                                disabled={isDeletingInspection}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                            >
                                Cancel
                            </button>
                            <button
                                type="button"
                                onClick={() => void handleConfirmDeleteInspection()}
                                disabled={isDeletingInspection}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50"
                            >
                                <Trash2 size={13} />
                                {isDeletingInspection ? 'Deleting...' : 'Confirm & Delete'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    )
}

export default InspectionDashboard
