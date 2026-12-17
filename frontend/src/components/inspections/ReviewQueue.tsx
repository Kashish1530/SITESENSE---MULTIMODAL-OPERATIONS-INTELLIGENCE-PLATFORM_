import { useCallback, useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import {
    AlertTriangle,
    CheckCircle2,
    ChevronDown,
    ClipboardCheck,
    FileSearch,
    History,
    Pencil,
    RefreshCw,
    ScanSearch,
    ShieldAlert,
    UserCheck,
    XCircle,
} from 'lucide-react'
import {
    getReviewHistoryApi,
    getReviewQueueApi,
    submitReviewDecisionApi,
    type BackendReviewQueueItem,
    type BackendReviewRecord,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'
import type { DemoUser } from '../../data/users'
import {
    approveInspection,
    getReviewQueue,
    getReviewStatus,
    requestInspectionChanges,
    startInspectionReview,
} from '../../inspections/reviewUtils'
import type {
    CorrectiveAction,
    InspectionEvidence,
    InspectionFinding,
    InspectionRecord,
} from '../../inspections/types'
import ImageLightboxModal, { type LightboxImage } from '../common/ImageLightboxModal'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import ReviewQueueMediaPane from './ReviewQueueMediaPane'
import {
    ReviewerBottomAnalytics,
    ReviewerKpiStrip,
} from './ReviewerDashboardSummary'

type Props = {
    currentUser: DemoUser
    users: DemoUser[]
    inspections: InspectionRecord[]
    setInspections: Dispatch<SetStateAction<InspectionRecord[]>>
    evidence: InspectionEvidence[]
    findings: InspectionFinding[]
    correctiveActions: CorrectiveAction[]
    initialTab?: WorkspaceTab
    initialFilter?: AiItemFilter
    filterMyReviews?: boolean
    initialSelectedItemId?: string
}

type WorkspaceTab = 'ai_queue' | 'inspections' | 'history'
type AiItemFilter = 'all' | 'extraction' | 'detection' | 'finding'
type InspectionFilter = 'All' | 'Pending' | 'Under Review'

function formatDate(value?: string | null) {
    return formatStandardDateTime(value)
}

function getUserName(users: DemoUser[], userId?: string) {
    if (!userId) return '—'
    return users.find(user => user.id === userId)?.name ?? 'Unknown user'
}

function getProposedDisplayValue(item: BackendReviewQueueItem): string {
    if (item.proposed_value !== undefined && item.proposed_value !== null && item.proposed_value !== '') {
        return String(item.proposed_value)
    }
    const payload = item.original_payload || {}
    if (payload.value !== undefined) return String(payload.value)
    if (payload.class_name !== undefined) return String(payload.class_name)
    if (payload.status !== undefined) return String(payload.status)
    return item.title
}

function formatReviewPayloadSummary(value?: Record<string, any> | null): string {
    if (!value || typeof value !== 'object') return '—'
    if (value.value !== undefined) return String(value.value)
    if (value.class_name !== undefined) return String(value.class_name)
    if (value.status !== undefined) return String(value.status)
    const keys = Object.keys(value)
    if (keys.length === 0) return '—'
    return keys.map(k => `${k}: ${String(value[k])}`).join(', ')
}

function confidenceBadgeClasses(score?: number | null): string {
    if (score === undefined || score === null) return 'bg-slate-100 text-slate-700'
    if (score < 0.5) return 'bg-rose-50 text-rose-700 border border-rose-200'
    if (score < 0.75) return 'bg-amber-50 text-amber-700 border border-amber-200'
    return 'bg-emerald-50 text-emerald-700 border border-emerald-200'
}

const QUEUE_PAGE_SIZE = 50

function itemTypeLabel(itemType: string): string {
    if (itemType === 'extraction') return 'Extraction'
    if (itemType === 'detection') return 'Detection'
    if (itemType === 'finding') return 'Finding'
    return itemType
}

function itemTypeBadgeClasses(itemType: string): string {
    if (itemType === 'extraction') return 'bg-indigo-50 text-indigo-700 border border-indigo-200'
    if (itemType === 'detection') return 'bg-sky-50 text-sky-700 border border-sky-200'
    return 'bg-rose-50 text-rose-700 border border-rose-200'
}

function actionBadgeClasses(action: string): string {
    const normalized = (action || '').toLowerCase()
    if (normalized === 'accepted') return 'bg-emerald-50 text-emerald-700 border border-emerald-200'
    if (normalized === 'corrected') return 'bg-amber-50 text-amber-800 border border-amber-200'
    return 'bg-rose-50 text-rose-700 border border-rose-200'
}

function ReviewQueue({
    currentUser,
    users,
    inspections,
    setInspections,
    evidence,
    findings,
    correctiveActions,
    initialTab = 'ai_queue',
    initialFilter = 'all',
    filterMyReviews = false,
    initialSelectedItemId,
}: Props) {
    const [activeTab, setActiveTab] = useState<WorkspaceTab>(initialTab)
    const [aiFilter, setAiFilter] = useState<AiItemFilter>(initialFilter)
    const [focusedInspectionPrefix, setFocusedInspectionPrefix] = useState<string | null>(() => {
        try {
            const stored = sessionStorage.getItem('sitesense_review_focus_insp')
            if (stored) {
                sessionStorage.removeItem('sitesense_review_focus_insp')
                return stored.toLowerCase()
            }
        } catch {}
        return null
    })
    const [focusedTicketCode, setFocusedTicketCode] = useState<string | null>(() => {
        try {
            const stored = sessionStorage.getItem('sitesense_review_focus_ticket')
            if (stored) {
                sessionStorage.removeItem('sitesense_review_focus_ticket')
                return stored.toUpperCase()
            }
        } catch {}
        return null
    })
    const [myReviewsOnly, setMyReviewsOnly] = useState(filterMyReviews)
    const [queueItems, setQueueItems] = useState<BackendReviewQueueItem[]>([])
    const [hasMoreQueue, setHasMoreQueue] = useState(false)
    const [queueListCollapsed, setQueueListCollapsed] = useState(false)
    const [isLoadingMoreQueue, setIsLoadingMoreQueue] = useState(false)
    const [historyItems, setHistoryItems] = useState<BackendReviewRecord[]>([])
    const [selectedItemId, setSelectedItemId] = useState<string>(initialSelectedItemId ?? '')
    const [isLoadingQueue, setIsLoadingQueue] = useState(false)
    const [isSubmitting, setIsSubmitting] = useState(false)
    const [isCorrecting, setIsCorrecting] = useState(false)
    const [correctedInput, setCorrectedInput] = useState('')
    const [correctedZoneInput, setCorrectedZoneInput] = useState('')
    const [correctedFindingStatus, setCorrectedFindingStatus] = useState<'pass' | 'fail'>('fail')
    const [reviewerNotes, setReviewerNotes] = useState('')
    const [fetchErrorState, setFetchErrorState] = useState<ClassifiedApiError | null>(null)
    const { mode: uiStateMode, resetMode } = useUiState()
    const [aiFeedback, setAiFeedback] = useState<{
        type: 'success' | 'error'
        message: string
    } | null>(null)
    const [lightboxImages, setLightboxImages] = useState<LightboxImage[]>([])
    const [lightboxOpen, setLightboxOpen] = useState(false)

    // Inspection-level queue state (preserved workflow)
    const [inspectionFilter, setInspectionFilter] = useState<InspectionFilter>('All')
    const [selectedInspectionId, setSelectedInspectionId] = useState('')
    const [inspectionReviewNotes, setInspectionReviewNotes] = useState('')
    const [inspectionFeedback, setInspectionFeedback] = useState<{
        type: 'success' | 'error'
        message: string
    } | null>(null)
    const [isInspectionSubmitting, setIsInspectionSubmitting] = useState(false)
    const inspectionSubmittingRef = useRef(false)
    const skipNextSelfRefreshRef = useRef(false)
    const queueMutationSeqRef = useRef(0)
    // Matches backend review authorization (admin/manager/reviewer).
    // Live supervisor accounts map to the backend reviewer role.
    const canSubmitReviewDecisions = ['admin', 'manager', 'reviewer'].includes(
        currentUser.role,
    )

    // Fetch a window of up to `windowCount` pending items, one server page at
    // a time. Returns false when the queue fetch failed (caller falls back to
    // local state). Silent mode keeps the current workbench visible (used for
    // the post-decision re-fetch so counts/list match the server again).
    const loadReviewData = useCallback(
        async (windowCount: number = QUEUE_PAGE_SIZE, options?: { silent?: boolean }) => {
            const silent = options?.silent ?? false
            const seqAtStart = queueMutationSeqRef.current
            if (!silent) {
                setIsLoadingQueue(true)
                setFetchErrorState(null)
            }
            try {
                const fetchWindow = async () => {
                    const collected: BackendReviewQueueItem[] = []
                    const seen = new Set<string>()
                    let lastPageFull = false
                    while (collected.length < windowCount) {
                        const page = await getReviewQueueApi(
                            undefined,
                            undefined,
                            QUEUE_PAGE_SIZE,
                            collected.length,
                        )
                        if (!Array.isArray(page)) break
                        for (const item of page) {
                            if (!seen.has(item.id)) {
                                seen.add(item.id)
                                collected.push(item)
                            }
                        }
                        lastPageFull = page.length === QUEUE_PAGE_SIZE
                        if (!lastPageFull) break
                    }
                    return { collected, lastPageFull }
                }
                const [qRes, hRes] = await Promise.allSettled([
                    fetchWindow(),
                    getReviewHistoryApi(50),
                ])
                let queueOk = false
                if (qRes.status === 'fulfilled') {
                    if (!silent || queueMutationSeqRef.current === seqAtStart) {
                        setQueueItems(qRes.value.collected)
                        setHasMoreQueue(qRes.value.lastPageFull)
                    }
                    queueOk = true
                } else if (!silent) {
                    setFetchErrorState(
                        classifyApiError(
                            qRes.reason,
                            'Review queue service is temporarily unavailable.',
                        ),
                    )
                }
                if (hRes.status === 'fulfilled' && Array.isArray(hRes.value)) {
                    if (!silent || queueMutationSeqRef.current === seqAtStart) {
                        setHistoryItems(hRes.value)
                    }
                }
                return queueOk
            } catch (err) {
                if (!silent) {
                    setFetchErrorState(
                        classifyApiError(err, 'Review queue service is temporarily unavailable.'),
                    )
                }
                return false
            } finally {
                if (!silent) setIsLoadingQueue(false)
            }
        },
        [],
    )

    const handleLoadMoreQueue = async () => {
        if (isLoadingMoreQueue || isLoadingQueue) return
        setIsLoadingMoreQueue(true)
        try {
            const page = await getReviewQueueApi(
                undefined,
                undefined,
                QUEUE_PAGE_SIZE,
                queueItems.length,
            )
            if (Array.isArray(page)) {
                setQueueItems(prev => {
                    const seen = new Set(prev.map(item => item.id))
                    return [...prev, ...page.filter(item => !seen.has(item.id))]
                })
                setHasMoreQueue(page.length === QUEUE_PAGE_SIZE)
            }
        } catch (err) {
            setAiFeedback({
                type: 'error',
                message:
                    err instanceof Error
                        ? err.message
                        : 'Failed to load more review items.',
            })
        } finally {
            setIsLoadingMoreQueue(false)
        }
    }

    useEffect(() => {
        try {
            const focusedTab = sessionStorage.getItem('sitesense_review_focus_tab') as WorkspaceTab | null
            if (focusedTab === 'ai_queue' || focusedTab === 'inspections' || focusedTab === 'history') {
                sessionStorage.removeItem('sitesense_review_focus_tab')
                setActiveTab(focusedTab)
                return
            }
        } catch {}
        setActiveTab(initialTab)
    }, [initialTab])

    useEffect(() => {
        setAiFilter(initialFilter)
    }, [initialFilter])

    useEffect(() => {
        setMyReviewsOnly(filterMyReviews)
    }, [filterMyReviews])

    useEffect(() => {
        loadReviewData()
    }, [loadReviewData])

    useEffect(() => {
        const handleRefresh = () => {
            if (skipNextSelfRefreshRef.current) {
                skipNextSelfRefreshRef.current = false
                return
            }
            void loadReviewData(Math.max(QUEUE_PAGE_SIZE, queueItems.length), { silent: true })
        }
        const handleFocusInspection = (evt: Event) => {
            const detail = (evt as CustomEvent<{
                inspectionPrefix?: string | null
                ticketCode?: string | null
                tab?: WorkspaceTab
            }>).detail
            if (detail?.tab) {
                setActiveTab(detail.tab)
            }
            if (detail?.inspectionPrefix) {
                setFocusedInspectionPrefix(detail.inspectionPrefix.toLowerCase())
            }
            if (detail?.ticketCode) {
                setFocusedTicketCode(detail.ticketCode.toUpperCase())
            }
            void loadReviewData(Math.max(QUEUE_PAGE_SIZE, queueItems.length), { silent: true })
        }
        window.addEventListener('sitesense-notifications-refresh', handleRefresh)
        window.addEventListener('sitesense-open-review-item', handleFocusInspection)
        return () => {
            window.removeEventListener('sitesense-notifications-refresh', handleRefresh)
            window.removeEventListener('sitesense-open-review-item', handleFocusInspection)
        }
    }, [loadReviewData, queueItems.length])

    const filteredQueueItems = useMemo(() => {
        let base = aiFilter === 'all' ? queueItems : queueItems.filter(item => item.item_type === aiFilter)
        if (focusedTicketCode) {
            const matchingTicket = base.filter(item => {
                const payloadCode = String(item.original_payload?.ticket_code || '').toUpperCase()
                return (
                    payloadCode === focusedTicketCode ||
                    (item.title || '').toUpperCase().includes(focusedTicketCode)
                )
            })
            if (matchingTicket.length > 0) {
                base = matchingTicket
            }
        }
        if (focusedInspectionPrefix) {
            const matching = base.filter(item =>
                (item.inspection_id || '').toLowerCase().startsWith(focusedInspectionPrefix),
            )
            if (matching.length > 0) {
                base = matching
            }
        }
        return base
    }, [aiFilter, queueItems, focusedInspectionPrefix, focusedTicketCode])

    const selectedAiItem =
        filteredQueueItems.find(item => item.id === selectedItemId) ??
        filteredQueueItems[0]

    useEffect(() => {
        if (!selectedAiItem) {
            setIsCorrecting(false)
            setCorrectedInput('')
            setCorrectedZoneInput('')
            setReviewerNotes('')
            return
        }
        setSelectedItemId(selectedAiItem.id)
        setIsCorrecting(false)
        setCorrectedInput(getProposedDisplayValue(selectedAiItem))
        setCorrectedZoneInput(String(selectedAiItem.original_payload?.zone ?? ''))
        setCorrectedFindingStatus(
            getProposedDisplayValue(selectedAiItem).toLowerCase() === 'pass'
                ? 'pass'
                : 'fail',
        )
        setReviewerNotes('')
    }, [selectedAiItem?.id])

    const typeCounts = useMemo(() => {
        return {
            all: queueItems.length,
            extraction: queueItems.filter(i => i.item_type === 'extraction').length,
            detection: queueItems.filter(i => i.item_type === 'detection').length,
            finding: queueItems.filter(i => i.item_type === 'finding').length,
        }
    }, [queueItems])

    const fallbackEvidenceUrl = useMemo(() => {
        if (!selectedAiItem) return undefined
        const matched = evidence.find(
            ev =>
                (selectedAiItem.media_id && ev.id === selectedAiItem.media_id) ||
                (selectedAiItem.inspection_id && ev.inspectionId === selectedAiItem.inspection_id),
        )
        return matched?.previewUrl
    }, [evidence, selectedAiItem])

    const handleSubmitAiDecision = async (
        action: 'accepted' | 'corrected' | 'rejected',
    ) => {
        if (!selectedAiItem) return
        if (!canSubmitReviewDecisions) {
            setAiFeedback({
                type: 'error',
                message: 'Your role does not have permission to submit review decisions.',
            })
            return
        }
        setAiFeedback(null)

        let correctedValue: Record<string, any> | undefined
        if (action === 'corrected') {
            if (selectedAiItem.item_type === 'finding') {
                correctedValue = {
                    status: correctedFindingStatus,
                    ...(reviewerNotes.trim()
                        ? { reasoning: reviewerNotes.trim() }
                        : {}),
                }
            } else {
                const nextVal = correctedInput.trim()
                if (!nextVal) {
                    setAiFeedback({
                        type: 'error',
                        message: 'Please enter a corrected value before saving.',
                    })
                    return
                }
                if (selectedAiItem.item_type === 'detection') {
                    correctedValue = {
                        class_name: nextVal,
                        value: nextVal,
                        ...(correctedZoneInput.trim()
                            ? { zone: correctedZoneInput.trim() }
                            : {}),
                    }
                } else {
                    correctedValue = {
                        field_name:
                            selectedAiItem.field_label ||
                            selectedAiItem.original_payload?.field_name,
                        value: nextVal,
                    }
                }
            }
        }

        const originalPayload = selectedAiItem.original_payload ?? {
            proposed_value: getProposedDisplayValue(selectedAiItem),
        }

        const decidedItem = selectedAiItem
        setIsSubmitting(true)
        try {
            const savedRecord = await submitReviewDecisionApi(
                decidedItem.id,
                action,
                reviewerNotes.trim() || undefined,
                correctedValue,
                decidedItem.item_type,
                decidedItem.inspection_id,
                originalPayload,
            )

            // Immediately advance the queue and update attributed history without blocking on a full reload.
            queueMutationSeqRef.current += 1
            const remainingCount = Math.max(QUEUE_PAGE_SIZE, queueItems.length)
            setQueueItems(prev => prev.filter(item => item.id !== decidedItem.id))

            const attributedRecord: BackendReviewRecord = {
                id: savedRecord?.id || `rev-${Date.now()}`,
                item_type: savedRecord?.item_type || decidedItem.item_type,
                item_id: savedRecord?.item_id || decidedItem.id,
                inspection_id: savedRecord?.inspection_id ?? decidedItem.inspection_id,
                original_value: savedRecord?.original_value || originalPayload,
                corrected_value: savedRecord?.corrected_value ?? correctedValue ?? null,
                action: savedRecord?.action || action,
                reviewer_id: savedRecord?.reviewer_id || currentUser.id,
                reviewer_name: savedRecord?.reviewer_name || currentUser.name,
                reviewer_email: savedRecord?.reviewer_email || currentUser.email,
                reviewer_role: savedRecord?.reviewer_role || currentUser.role,
                reviewer_notes: savedRecord?.reviewer_notes ?? (reviewerNotes.trim() || null),
                created_at: savedRecord?.created_at || new Date().toISOString(),
            }

            setHistoryItems(prev => [
                attributedRecord,
                ...prev.filter(entry => entry.id !== attributedRecord.id),
            ])
            setIsCorrecting(false)
            setReviewerNotes('')
            setAiFeedback({
                type: 'success',
                message:
                    action === 'corrected'
                        ? `Correction saved for ${decidedItem.field_label || decidedItem.title} and attributed to ${attributedRecord.reviewer_name || currentUser.name}.`
                        : `Review decision (${action}) recorded and attributed to ${attributedRecord.reviewer_name || currentUser.name}.`,
            })
            skipNextSelfRefreshRef.current = true
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))

            // Silently sync server queue & history in the background without blocking rapid sequential reviews.
            void loadReviewData(remainingCount, { silent: true })
        } catch (err) {
            setAiFeedback({
                type: 'error',
                message:
                    err instanceof Error
                        ? err.message
                        : 'Failed to persist review decision to the backend.',
            })
        } finally {
            setIsSubmitting(false)
        }
    }

    // Preserved inspection-level queue logic
    const queue = useMemo(
        () => getReviewQueue(inspections, currentUser, users),
        [inspections, currentUser, users],
    )

    const filteredInspections = useMemo(() => {
        return queue.filter(inspection => {
            if (inspectionFilter === 'All') return true
            return getReviewStatus(inspection) === inspectionFilter
        })
    }, [inspectionFilter, queue])

    const activeInspection =
        filteredInspections.find(item => item.id === selectedInspectionId) ??
        filteredInspections[0]

    const openInspectionReview = (inspection: InspectionRecord) => {
        setSelectedInspectionId(inspection.id)
        setInspectionFeedback(null)
        if (getReviewStatus(inspection) === 'Pending') {
            setInspections(prev =>
                prev.map(item =>
                    item.id === inspection.id
                        ? startInspectionReview(item, currentUser.id)
                        : item,
                ),
            )
        }
    }

    const handleApproveInspection = async (inspectionId: string) => {
        if (!canSubmitReviewDecisions) {
            setInspectionFeedback({
                type: 'error',
                message: 'Your role does not have permission to review inspections.',
            })
            return
        }
        if (inspectionSubmittingRef.current) return
        inspectionSubmittingRef.current = true
        setIsInspectionSubmitting(true)
        const notes = inspectionReviewNotes
        try {
            await submitReviewDecisionApi(inspectionId, 'accepted', notes, undefined, 'finding')
            setInspections(prev =>
                prev.map(item =>
                    item.id === inspectionId
                        ? approveInspection(item, currentUser.id, notes)
                        : item,
                ),
            )
            setInspectionReviewNotes('')
            skipNextSelfRefreshRef.current = true
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setInspectionFeedback({
                type: 'success',
                message: 'Inspection approved and recorded.',
            })
        } catch (error) {
            setInspectionFeedback({
                type: 'error',
                message:
                    error instanceof Error
                        ? error.message
                        : 'Failed to record inspection approval.',
            })
        } finally {
            inspectionSubmittingRef.current = false
            setIsInspectionSubmitting(false)
        }
    }

    const handleRequestInspectionChanges = async (inspectionId: string) => {
        if (!canSubmitReviewDecisions) {
            setInspectionFeedback({
                type: 'error',
                message: 'Your role does not have permission to review inspections.',
            })
            return
        }
        if (inspectionSubmittingRef.current) return
        const notes = inspectionReviewNotes
        if (!notes.trim()) {
            setInspectionFeedback({
                type: 'error',
                message: 'Review notes are required when requesting changes.',
            })
            return
        }
        inspectionSubmittingRef.current = true
        setIsInspectionSubmitting(true)
        try {
            await submitReviewDecisionApi(inspectionId, 'rejected', notes, undefined, 'finding')
            setInspections(prev =>
                prev.map(item =>
                    item.id === inspectionId
                        ? requestInspectionChanges(item, currentUser.id, notes)
                        : item,
                ),
            )
            setInspectionReviewNotes('')
            skipNextSelfRefreshRef.current = true
            window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
            setInspectionFeedback({
                type: 'success',
                message: 'Changes requested. Task returned to inspector.',
            })
        } catch (error) {
            setInspectionFeedback({
                type: 'error',
                message:
                    error instanceof Error
                        ? error.message
                        : 'Unable to request changes.',
            })
        } finally {
            inspectionSubmittingRef.current = false
            setIsInspectionSubmitting(false)
        }
    }

    return (
        <div className="space-y-6 pb-8">
            {/* Action Bar */}
            <div className="flex justify-end">
                <button
                    type="button"
                    onClick={() => void loadReviewData()}
                    disabled={isLoadingQueue}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold disabled:opacity-60 ${
                        currentUser.role === 'manager'
                            ? 'border-blue-200 bg-blue-50/70 text-blue-900 hover:bg-blue-100'
                            : 'border-amber-200 bg-amber-50/70 text-amber-900 hover:bg-amber-100'
                    }`}
                >
                    <RefreshCw
                        className={`h-3.5 w-3.5 ${isLoadingQueue ? 'animate-spin' : ''}`}
                    />
                    Refresh Queue
                </button>
            </div>

            {uiStateMode !== 'normal' ? (
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'Loading low-confidence extractions and detections...'
                            : uiStateMode === 'empty'
                              ? 'No pending low-confidence items'
                              : uiStateMode === 'no_results'
                                ? 'No review items match the active type filter'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Review queue service unavailable'
                                  : 'Reviewer permission denied'
                    }
                    actionLabel={
                        uiStateMode === 'no_results'
                            ? 'Show all items'
                            : uiStateMode === 'service_unavailable'
                              ? 'Retry'
                              : 'Return to live view'
                    }
                    onAction={() => {
                        setAiFilter('all')
                        resetMode()
                        if (uiStateMode === 'service_unavailable') void loadReviewData()
                    }}
                />
            ) : (
            <>
            {/* Reviewer KPI Strip */}
            <ReviewerKpiStrip
                queueItems={queueItems}
                historyItems={historyItems}
                inspectionQueueCount={queue.length}
            />
            {/* Workspace Tabs */}
            <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-3">
                <button
                    type="button"
                    onClick={() => setActiveTab('ai_queue')}
                    className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                        activeTab === 'ai_queue'
                            ? 'bg-slate-900 text-white shadow-xs'
                            : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
                    }`}
                >
                    <ScanSearch className="h-3.5 w-3.5" />
                    AI Verification Queue ({queueItems.length})
                </button>

                <button
                    type="button"
                    onClick={() => setActiveTab('inspections')}
                    className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                        activeTab === 'inspections'
                            ? 'bg-slate-900 text-white shadow-xs'
                            : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
                    }`}
                >
                    <ClipboardCheck className="h-3.5 w-3.5" />
                    Inspection Sign-offs ({queue.length})
                </button>

                <button
                    type="button"
                    onClick={() => setActiveTab('history')}
                    className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                        activeTab === 'history'
                            ? 'bg-slate-900 text-white shadow-xs'
                            : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
                    }`}
                >
                    <History className="h-3.5 w-3.5" />
                    Attributed History ({historyItems.length})
                </button>
            </div>

            {activeTab === 'ai_queue' && (
                <div className="space-y-5">
                    {/* Type Filter Strip */}
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex flex-wrap gap-2">
                            {(['all', 'extraction', 'detection', 'finding'] as AiItemFilter[]).map(
                                filterKey => (
                                    <button
                                        key={filterKey}
                                        type="button"
                                        onClick={() => setAiFilter(filterKey)}
                                        className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                                            aiFilter === filterKey
                                                ? 'bg-indigo-600 text-white'
                                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                                        }`}
                                    >
                                        {filterKey === 'all'
                                            ? `All (${typeCounts.all})`
                                            : `${itemTypeLabel(filterKey)}s (${typeCounts[filterKey]})`}
                                    </button>
                                ),
                            )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                            {focusedTicketCode && (
                                <button
                                    type="button"
                                    onClick={() => setFocusedTicketCode(null)}
                                    className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                                >
                                    Ticket {focusedTicketCode} · Clear focus
                                </button>
                            )}
                            {focusedInspectionPrefix && (
                                <button
                                    type="button"
                                    onClick={() => setFocusedInspectionPrefix(null)}
                                    className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                                >
                                    Inspection {focusedInspectionPrefix} · Show all
                                </button>
                            )}
                            <span>
                                Showing {filteredQueueItems.length} item{filteredQueueItems.length === 1 ? '' : 's'} needing review
                            </span>
                        </div>
                    </div>

                    {aiFeedback && (
                        <div
                            role="status"
                            className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm font-medium ${
                                aiFeedback.type === 'success'
                                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                                    : 'border-rose-200 bg-rose-50 text-rose-800'
                            }`}
                        >
                            {aiFeedback.type === 'success' ? (
                                <CheckCircle2 className="h-4 w-4 shrink-0" />
                            ) : (
                                <AlertTriangle className="h-4 w-4 shrink-0" />
                            )}
                            <span>{aiFeedback.message}</span>
                        </div>
                    )}

                    {fetchErrorState ? (
                        <ScreenState
                            kind={fetchErrorState.kind}
                            title={
                                fetchErrorState.kind === 'permission_denied'
                                    ? 'Permission denied for review queue'
                                    : 'Review queue service unavailable'
                            }
                            description={fetchErrorState.message}
                            actionLabel={
                                fetchErrorState.kind === 'service_unavailable' ? 'Retry' : undefined
                            }
                            onAction={
                                fetchErrorState.kind === 'service_unavailable'
                                    ? () => void loadReviewData()
                                    : undefined
                            }
                        />
                    ) : isLoadingQueue && queueItems.length === 0 ? (
                        <ScreenState
                            kind="loading"
                            title="Loading low-confidence extractions and detections..."
                            description="Querying pending verification items from backend review queue."
                        />
                    ) : filteredQueueItems.length === 0 ? (
                        <ScreenState
                            kind={queueItems.length === 0 ? 'empty' : 'no_results'}
                            title={
                                queueItems.length === 0
                                    ? 'No pending low-confidence items'
                                    : `No ${itemTypeLabel(aiFilter).toLowerCase()}s pending review`
                            }
                            description={
                                queueItems.length === 0
                                    ? 'All flagged extractions, vision detections, and uncertain findings have been verified.'
                                    : 'Switch back to All to inspect other pending items.'
                            }
                            actionLabel={aiFilter !== 'all' ? 'Show all items' : undefined}
                            onAction={aiFilter !== 'all' ? () => setAiFilter('all') : undefined}
                        />
                    ) : (
                        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                            {/* Queue List */}
                            <div className="space-y-2.5 rounded-2xl border border-amber-100/90 bg-white p-4 shadow-xs lg:col-span-4">
                                <div className="flex items-center justify-between pb-1">
                                    <h3 className="text-sm font-bold text-slate-900">
                                        Review Queue ({filteredQueueItems.length})
                                    </h3>
                                    <div className="flex items-center gap-1">
                                        {aiFilter !== 'all' && (
                                            <button
                                                type="button"
                                                onClick={() => setAiFilter('all')}
                                                className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                                            >
                                                View All &rarr;
                                            </button>
                                        )}
                                        <button
                                            type="button"
                                            aria-label={
                                                queueListCollapsed
                                                    ? 'Expand review queue'
                                                    : 'Collapse review queue'
                                            }
                                            aria-expanded={!queueListCollapsed}
                                            onClick={() =>
                                                setQueueListCollapsed(collapsed => !collapsed)
                                            }
                                            className="rounded-full p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 lg:hidden"
                                        >
                                            <ChevronDown
                                                size={16}
                                                className={`transition-transform duration-200 ${
                                                    queueListCollapsed ? 'rotate-180' : ''
                                                }`}
                                            />
                                        </button>
                                    </div>
                                </div>
                                <div
                                    data-testid="review-queue-list"
                                    className={`space-y-2.5 lg:max-h-[430px] lg:overflow-y-auto lg:pr-1 ${queueListCollapsed ? 'hidden lg:block' : ''}`}
                                >
                                {filteredQueueItems.map(item => {
                                    const active = item.id === selectedAiItem?.id
                                    const proposed = getProposedDisplayValue(item)
                                    return (
                                        <button
                                            key={item.id}
                                            type="button"
                                            onClick={() => {
                                                setSelectedItemId(item.id)
                                                setAiFeedback(null)
                                            }}
                                            className={`w-full rounded-xl border p-3.5 text-left transition ${
                                                active
                                                    ? 'border-orange-400 bg-amber-50/50 ring-2 ring-orange-400/20'
                                                    : 'border-slate-200 bg-white hover:border-amber-200'
                                            }`}
                                        >
                                            <div className="flex items-center justify-between gap-2">
                                                <div className="flex items-center gap-1.5">
                                                    <span
                                                        className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${itemTypeBadgeClasses(item.item_type)}`}
                                                    >
                                                        {itemTypeLabel(item.item_type)}
                                                    </span>
                                                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                                                        Pending
                                                    </span>
                                                </div>
                                                {item.confidence_score !== undefined &&
                                                    item.confidence_score !== null && (
                                                        <span
                                                            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${confidenceBadgeClasses(item.confidence_score)}`}
                                                        >
                                                            {Math.round(item.confidence_score * 100)}%
                                                        </span>
                                                    )}
                                            </div>

                                            <div className="mt-2 text-sm font-semibold text-slate-900">
                                                {item.field_label || item.title}
                                            </div>
                                            <div className="mt-0.5 truncate text-xs font-medium text-slate-700">
                                                Proposed: <span className="font-mono">{proposed}</span>
                                            </div>
                                            <div className="mt-1.5 flex items-center justify-between text-[11px] text-slate-500">
                                                <span className="truncate">
                                                    {item.media_filename || item.site_name || 'Media evidence'}
                                                </span>
                                                <span className="shrink-0">
                                                    {formatDate(item.created_at)}
                                                </span>
                                            </div>
                                        </button>
                                    )
                                })}
                                {hasMoreQueue && (
                                    <button
                                        type="button"
                                        onClick={() => void handleLoadMoreQueue()}
                                        disabled={isLoadingMoreQueue || isLoadingQueue}
                                        className="w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-700 transition hover:border-amber-200 hover:bg-amber-50 disabled:opacity-60"
                                    >
                                        {isLoadingMoreQueue ? 'Loading more items…' : 'Load more pending items'}
                                    </button>
                                )}
                                </div>
                            </div>

                            {/* Side-by-Side Source Media + Proposed Value Workbench */}
                            {selectedAiItem && (
                                <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 lg:col-span-8">
                                    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
                                        <div>
                                            <div className="flex flex-wrap items-center gap-2">
                                                <span
                                                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${itemTypeBadgeClasses(selectedAiItem.item_type)}`}
                                                >
                                                    {itemTypeLabel(selectedAiItem.item_type)}
                                                </span>
                                                {selectedAiItem.confidence_score !== undefined &&
                                                    selectedAiItem.confidence_score !== null && (
                                                        <span
                                                            className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${confidenceBadgeClasses(selectedAiItem.confidence_score)}`}
                                                        >
                                                            Confidence:{' '}
                                                            {(
                                                                selectedAiItem.confidence_score * 100
                                                            ).toFixed(1)}
                                                            %
                                                        </span>
                                                    )}
                                                {selectedAiItem.severity && (
                                                    <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
                                                        <ShieldAlert className="h-3 w-3" />
                                                        {selectedAiItem.severity}
                                                    </span>
                                                )}
                                            </div>
                                            <h2 className="mt-2 text-lg font-bold text-slate-900">
                                                {selectedAiItem.title}
                                            </h2>
                                            <p className="mt-0.5 text-xs text-slate-500">
                                                {selectedAiItem.flagged_reason}
                                            </p>
                                        </div>

                                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                                            <UserCheck className="h-3.5 w-3.5 text-slate-600" />
                                            Attributed to: {currentUser.name}
                                        </span>
                                    </div>

                                    {/* Side-by-side comparison grid */}
                                    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
                                        {/* Left: Source Media */}
                                        <ReviewQueueMediaPane
                                            item={selectedAiItem}
                                            fallbackUrl={fallbackEvidenceUrl}
                                            onInspectMedia={media => {
                                                setLightboxImages([media])
                                                setLightboxOpen(true)
                                            }}
                                        />

                                        {/* Right: Proposed Value & Review Actions */}
                                        <div className="flex flex-col justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50/50 p-4">
                                            <div className="space-y-3">
                                                <div>
                                                    <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                                        {selectedAiItem.field_label || 'Proposed Value'}
                                                    </div>
                                                    <div
                                                        data-testid="proposed-value-box"
                                                        className="mt-1.5 rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-sm font-semibold text-slate-900"
                                                    >
                                                        {getProposedDisplayValue(selectedAiItem)}
                                                    </div>
                                                </div>

                                                {selectedAiItem.description && (
                                                    <p className="text-xs leading-relaxed text-slate-600">
                                                        {selectedAiItem.description}
                                                    </p>
                                                )}

                                                {selectedAiItem.confidence_score !== undefined &&
                                                    selectedAiItem.confidence_score !== null && (
                                                        <div>
                                                            <div className="mb-1 flex items-center justify-between text-[11px] text-slate-600">
                                                                <span>Model Confidence</span>
                                                                <span className="font-semibold">
                                                                    {(
                                                                        selectedAiItem.confidence_score * 100
                                                                    ).toFixed(1)}
                                                                    %
                                                                </span>
                                                            </div>
                                                            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                                                                <div
                                                                    className={`h-full rounded-full ${
                                                                        selectedAiItem.confidence_score < 0.5
                                                                            ? 'bg-rose-500'
                                                                            : 'bg-amber-500'
                                                                    }`}
                                                                    style={{
                                                                        width: `${Math.min(
                                                                            100,
                                                                            Math.max(
                                                                                4,
                                                                                selectedAiItem.confidence_score *
                                                                                    100,
                                                                            ),
                                                                        )}%`,
                                                                    }}
                                                                />
                                                            </div>
                                                        </div>
                                                    )}

                                                {(selectedAiItem.original_payload?.chat_ticket_id ||
                                                    selectedAiItem.original_payload?.ticket_code) && (
                                                    <div
                                                        data-testid="dispatched-ticket-review-content"
                                                        className="space-y-1.5 rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 text-xs text-slate-700"
                                                    >
                                                        <div className="flex flex-wrap items-center justify-between gap-2">
                                                            <span className="font-bold uppercase tracking-wide text-indigo-900">
                                                                Dispatched Human Review Ticket
                                                            </span>
                                                            {selectedAiItem.original_payload?.ticket_code && (
                                                                <code className="rounded bg-indigo-100 px-1.5 py-0.5 font-mono font-bold text-indigo-900">
                                                                    {String(selectedAiItem.original_payload.ticket_code)}
                                                                </code>
                                                            )}
                                                        </div>
                                                        {selectedAiItem.original_payload?.ticket_title && (
                                                            <div className="font-semibold text-slate-900">
                                                                {String(selectedAiItem.original_payload.ticket_title)}
                                                            </div>
                                                        )}
                                                        {selectedAiItem.original_payload?.ticket_description && (
                                                            <p className="leading-relaxed text-slate-700">
                                                                {String(selectedAiItem.original_payload.ticket_description)}
                                                            </p>
                                                        )}
                                                        <div className="flex flex-wrap gap-x-4 gap-y-1 pt-1 text-[11px] text-slate-600">
                                                            {selectedAiItem.original_payload?.approved_by && (
                                                                <span>
                                                                    Dispatched by:{' '}
                                                                    <strong className="text-slate-800">
                                                                        {String(selectedAiItem.original_payload.approved_by)}
                                                                    </strong>
                                                                </span>
                                                            )}
                                                            {selectedAiItem.original_payload?.dispatched_to && (
                                                                <span>
                                                                    Dispatched to:{' '}
                                                                    <strong className="text-slate-800">
                                                                        {String(selectedAiItem.original_payload.dispatched_to)}
                                                                    </strong>
                                                                </span>
                                                            )}
                                                            {selectedAiItem.original_payload?.zone && (
                                                                <span>
                                                                    Zone:{' '}
                                                                    <strong className="text-slate-800">
                                                                        {String(selectedAiItem.original_payload.zone)}
                                                                    </strong>
                                                                </span>
                                                            )}
                                                        </div>
                                                    </div>
                                                )}

                                                {/* Inline Correction Input */}
                                                {isCorrecting && (
                                                    <div className="space-y-2.5 rounded-xl border border-indigo-200 bg-white p-3">
                                                        {selectedAiItem.item_type === 'finding' ? (
                                                            <div>
                                                                <label
                                                                    htmlFor="corrected-finding-status"
                                                                    className="block text-xs font-semibold text-slate-700"
                                                                >
                                                                    Corrected Compliance Outcome
                                                                </label>
                                                                <select
                                                                    id="corrected-finding-status"
                                                                    value={correctedFindingStatus}
                                                                    onChange={e =>
                                                                        setCorrectedFindingStatus(
                                                                            e.target.value as 'pass' | 'fail',
                                                                        )
                                                                    }
                                                                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                                                                >
                                                                    <option value="pass">pass (Compliant)</option>
                                                                    <option value="fail">fail (Non-Compliant)</option>
                                                                </select>
                                                            </div>
                                                        ) : (
                                                            <>
                                                                <div>
                                                                    <label
                                                                        htmlFor="corrected-field-value"
                                                                        className="block text-xs font-semibold text-slate-700"
                                                                    >
                                                                        {selectedAiItem.item_type === 'detection'
                                                                            ? 'Corrected Class Label'
                                                                            : 'Corrected Field Value'}
                                                                    </label>
                                                                    <input
                                                                        id="corrected-field-value"
                                                                        type="text"
                                                                        value={correctedInput}
                                                                        onChange={e =>
                                                                            setCorrectedInput(e.target.value)
                                                                        }
                                                                        placeholder="Enter verified value..."
                                                                        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                                                                    />
                                                                </div>

                                                                {selectedAiItem.item_type === 'detection' && (
                                                                    <div>
                                                                        <label
                                                                            htmlFor="corrected-zone-value"
                                                                            className="block text-xs font-semibold text-slate-700"
                                                                        >
                                                                            Zone (optional)
                                                                        </label>
                                                                        <input
                                                                            id="corrected-zone-value"
                                                                            type="text"
                                                                            value={correctedZoneInput}
                                                                            onChange={e =>
                                                                                setCorrectedZoneInput(
                                                                                    e.target.value,
                                                                                )
                                                                            }
                                                                            placeholder="e.g., Loading Bay A"
                                                                            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                                                                        />
                                                                    </div>
                                                                )}
                                                            </>
                                                        )}
                                                    </div>
                                                )}

                                                <div>
                                                    <label
                                                        htmlFor="ai-reviewer-notes"
                                                        className="block text-xs font-semibold text-slate-700"
                                                    >
                                                        Reviewer Notes
                                                    </label>
                                                    <textarea
                                                        id="ai-reviewer-notes"
                                                        rows={2}
                                                        value={reviewerNotes}
                                                        onChange={e => setReviewerNotes(e.target.value)}
                                                        placeholder="Document rationale or observation from source media..."
                                                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                                                    />
                                                </div>
                                            </div>

                                            {/* Decision Buttons */}
                                            <div className="space-y-2 border-t border-slate-200 pt-3">
                                                {isCorrecting ? (
                                                    <div className="flex flex-wrap gap-2">
                                                        <button
                                                            type="button"
                                                            disabled={isSubmitting}
                                                            onClick={() => handleSubmitAiDecision('corrected')}
                                                            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                                                        >
                                                            <CheckCircle2 className="h-3.5 w-3.5" />
                                                            Save Correction
                                                        </button>
                                                        <button
                                                            type="button"
                                                            disabled={isSubmitting}
                                                            onClick={() => setIsCorrecting(false)}
                                                            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                                                        >
                                                            Cancel
                                                        </button>
                                                    </div>
                                                ) : (
                                                    <div className="grid grid-cols-3 gap-2">
                                                        <button
                                                            type="button"
                                                            disabled={isSubmitting}
                                                            onClick={() => handleSubmitAiDecision('accepted')}
                                                            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                                                        >
                                                            <CheckCircle2 className="h-3.5 w-3.5" />
                                                            Accept
                                                        </button>

                                                        <button
                                                            type="button"
                                                            disabled={isSubmitting}
                                                            onClick={() => setIsCorrecting(true)}
                                                            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-500 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-600 disabled:opacity-60"
                                                        >
                                                            <Pencil className="h-3.5 w-3.5" />
                                                            Correct
                                                        </button>

                                                        <button
                                                            type="button"
                                                            disabled={isSubmitting}
                                                            onClick={() => handleSubmitAiDecision('rejected')}
                                                            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-rose-300 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-60"
                                                        >
                                                            <XCircle className="h-3.5 w-3.5" />
                                                            Reject
                                                        </button>
                                                    </div>
                                                )}
                                            </div>
                                        </div>
                                    </div>
                                </div>
                            )}
                        </div>
                    )}

                    {/* Inline Recent Attributed Review Log */}
                    {historyItems.length > 0 && (
                        <div className="rounded-2xl border border-slate-200 bg-white p-4">
                            <div className="mb-3 flex items-center justify-between">
                                <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                                    <FileSearch className="h-4 w-4 text-indigo-600" />
                                    Recent Persisted Review Decisions
                                </div>
                                <button
                                    type="button"
                                    onClick={() => setActiveTab('history')}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
                                >
                                    View all ({historyItems.length})
                                </button>
                            </div>
                            <div className="space-y-2">
                                {historyItems.slice(0, 4).map(record => (
                                    <div
                                        key={record.id}
                                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-100 bg-slate-50/80 px-3.5 py-2.5 text-xs"
                                    >
                                        <div className="flex flex-wrap items-center gap-2">
                                            <span
                                                className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${itemTypeBadgeClasses(record.item_type)}`}
                                            >
                                                {itemTypeLabel(record.item_type)}
                                            </span>
                                            <span
                                                className={`rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase ${actionBadgeClasses(record.action)}`}
                                            >
                                                {record.action}
                                            </span>
                                            <span className="text-slate-700">
                                                {formatReviewPayloadSummary(record.original_value)}
                                                {record.corrected_value
                                                    ? ` → ${formatReviewPayloadSummary(record.corrected_value)}`
                                                    : ''}
                                            </span>
                                        </div>
                                        <div className="flex items-center gap-3 text-[11px] text-slate-600">
                                            <span className="font-semibold text-slate-800">
                                                Attributed to:{' '}
                                                {record.reviewer_name ||
                                                    record.reviewer_email ||
                                                    getUserName(users, record.reviewer_id)}
                                            </span>
                                            <span>{formatDate(record.created_at)}</span>
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </div>
                    )}
                </div>
            )}

            {activeTab === 'inspections' && (
                <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex gap-2">
                            {(['All', 'Pending', 'Under Review'] as InspectionFilter[]).map(
                                filter => (
                                    <button
                                        key={filter}
                                        type="button"
                                        onClick={() => setInspectionFilter(filter)}
                                        className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                                            inspectionFilter === filter
                                                ? 'bg-slate-900 text-white'
                                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                                        }`}
                                    >
                                        {filter}
                                    </button>
                                ),
                            )}
                        </div>
                    </div>

                    {filteredInspections.length === 0 ? (
                        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center">
                            <p className="text-base font-semibold text-slate-900">
                                Review queue is clear
                            </p>
                            <p className="mt-1 text-sm text-slate-500">
                                Completed inspections submitted by your team will appear here.
                            </p>
                        </div>
                    ) : (
                        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                            <div className="space-y-3 lg:col-span-5">
                                {filteredInspections.map(inspection => {
                                    const reviewStatus = getReviewStatus(inspection)
                                    const active = inspection.id === activeInspection?.id
                                    return (
                                        <button
                                            key={inspection.id}
                                            type="button"
                                            onClick={() => openInspectionReview(inspection)}
                                            className={`w-full rounded-xl border p-4 text-left transition ${
                                                active
                                                    ? 'border-slate-900 bg-slate-50'
                                                    : 'border-slate-200 bg-white hover:border-slate-300'
                                            }`}
                                        >
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="font-semibold text-slate-900">
                                                    {inspection.title}
                                                </span>
                                                <span
                                                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                                                        reviewStatus === 'Under Review'
                                                            ? 'bg-blue-50 text-blue-700'
                                                            : 'bg-amber-50 text-amber-700'
                                                    }`}
                                                >
                                                    {reviewStatus}
                                                </span>
                                            </div>
                                            <div className="mt-1 text-xs text-slate-500">
                                                {inspection.siteName} · {inspection.zone} ·{' '}
                                                {getUserName(users, inspection.assignedToUserId)}
                                            </div>
                                            <div className="mt-2 flex items-center justify-between text-xs text-slate-600">
                                                <span>
                                                    Submitted:{' '}
                                                    {formatDate(
                                                        inspection.submittedAt ??
                                                            inspection.createdAt,
                                                    )}
                                                </span>
                                                <span className="font-semibold text-slate-900">
                                                    {inspection.type}
                                                </span>
                                            </div>
                                        </button>
                                    )
                                })}
                            </div>

                            {activeInspection && (
                                <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 lg:col-span-7">
                                    {(() => {
                                        const inspFindings = findings.filter(
                                            f => f.inspectionId === activeInspection.id,
                                        )
                                        const inspEvidence = evidence.filter(
                                            e => e.inspectionId === activeInspection.id,
                                        )
                                        const inspActions = correctiveActions.filter(
                                            a => a.inspectionId === activeInspection.id,
                                        )
                                        return (
                                            <>
                                                <div className="flex flex-wrap items-start justify-between gap-3">
                                                    <div>
                                                        <div className="text-xs font-medium text-slate-500">
                                                            {activeInspection.id} ·{' '}
                                                            {activeInspection.type}
                                                        </div>
                                                        <h2 className="mt-1 text-lg font-bold text-slate-900">
                                                            {activeInspection.title}
                                                        </h2>
                                                        <p className="mt-1 text-xs text-slate-500">
                                                            Inspector:{' '}
                                                            {getUserName(
                                                                users,
                                                                activeInspection.assignedToUserId,
                                                            )}{' '}
                                                            · {inspEvidence.length} media ·{' '}
                                                            {inspFindings.length} findings ·{' '}
                                                            {inspActions.length} actions
                                                        </p>
                                                    </div>

                                                    <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700">
                                                        Status: {activeInspection.status}
                                                    </span>
                                                </div>

                                                {(activeInspection.reviewNotes || activeInspection.description) && (
                                                    <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                                                        {activeInspection.reviewNotes || activeInspection.description}
                                                    </div>
                                                )}

                                                <div>
                                                    <label className="text-xs font-semibold text-slate-700">
                                                        Review Notes
                                                    </label>
                                                    <textarea
                                                        value={inspectionReviewNotes}
                                                        onChange={e =>
                                                            setInspectionReviewNotes(e.target.value)
                                                        }
                                                        rows={3}
                                                        placeholder="Add approval comment or explain what needs correction..."
                                                        className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                                                    />
                                                </div>

                                                {inspectionFeedback && (
                                                    <div
                                                        className={`rounded-lg px-3 py-2 text-sm ${
                                                            inspectionFeedback.type === 'success'
                                                                ? 'bg-emerald-50 text-emerald-800'
                                                                : 'bg-rose-50 text-rose-700'
                                                        }`}
                                                    >
                                                        {inspectionFeedback.message}
                                                    </div>
                                                )}

                                                <div className="flex flex-wrap gap-3">
                                                    <button
                                                        type="button"
                                                        disabled={isInspectionSubmitting}
                                                        onClick={() =>
                                                            void handleApproveInspection(
                                                                activeInspection.id,
                                                            )
                                                        }
                                                        className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                                                    >
                                                        Approve inspection
                                                    </button>

                                                    <button
                                                        type="button"
                                                        disabled={isInspectionSubmitting}
                                                        onClick={() =>
                                                            void handleRequestInspectionChanges(
                                                                activeInspection.id,
                                                            )
                                                        }
                                                        className="rounded-lg border border-rose-300 bg-white px-4 py-2 text-sm font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-60"
                                                    >
                                                        Request changes
                                                    </button>
                                                </div>
                                            </>
                                        )
                                    })()}
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}

            {activeTab === 'history' && (
                <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
                    <div className="border-b border-slate-200 px-5 py-3.5">
                        <h2 className="text-sm font-semibold text-slate-900">
                            Human Review Attribution Log
                        </h2>
                        <p className="text-xs text-slate-500">
                            Every accepted, corrected, and rejected item persisted in the database with reviewer identity.
                        </p>
                    </div>
                    {historyItems.length === 0 ? (
                        <div className="p-8 text-center text-sm text-slate-500">
                            No review decisions recorded yet.
                        </div>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="w-full border-collapse text-left text-xs">
                                <thead>
                                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                                        <th className="px-4 py-2.5 font-semibold">Type</th>
                                        <th className="px-4 py-2.5 font-semibold">Action</th>
                                        <th className="px-4 py-2.5 font-semibold">Original Value</th>
                                        <th className="px-4 py-2.5 font-semibold">Corrected Value</th>
                                        <th className="px-4 py-2.5 font-semibold">Notes</th>
                                        <th className="px-4 py-2.5 font-semibold">Reviewer</th>
                                        <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                    {historyItems.map(record => (
                                        <tr key={record.id} className="hover:bg-slate-50/70">
                                            <td className="px-4 py-2.5">
                                                <span
                                                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${itemTypeBadgeClasses(record.item_type)}`}
                                                >
                                                    {itemTypeLabel(record.item_type)}
                                                </span>
                                            </td>
                                            <td className="px-4 py-2.5">
                                                <span
                                                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase ${actionBadgeClasses(record.action)}`}
                                                >
                                                    {record.action}
                                                </span>
                                            </td>
                                            <td className="px-4 py-2.5 font-mono text-slate-700">
                                                {formatReviewPayloadSummary(record.original_value)}
                                            </td>
                                            <td className="px-4 py-2.5 font-mono font-semibold text-slate-900">
                                                {formatReviewPayloadSummary(record.corrected_value)}
                                            </td>
                                            <td className="px-4 py-2.5 text-slate-600">
                                                {record.reviewer_notes || '—'}
                                            </td>
                                            <td className="px-4 py-2.5 font-medium text-slate-900">
                                                {record.reviewer_name ||
                                                    record.reviewer_email ||
                                                    getUserName(users, record.reviewer_id)}
                                            </td>
                                            <td className="px-4 py-2.5 text-slate-500">
                                                {formatDate(record.created_at)}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </div>
            )}
            </>
            )}

            {/* Reviewer Progress & Type Analytics */}
            <ReviewerBottomAnalytics
                queueItems={queueItems}
                historyItems={
                    myReviewsOnly
                        ? historyItems.filter(
                              (h) =>
                                  h.reviewer_id === currentUser.id ||
                                  h.reviewer_email === currentUser.email,
                          )
                        : historyItems
                }
                inspectionQueueCount={queue.length}
            />

            <ImageLightboxModal
                images={lightboxImages}
                currentIndex={0}
                isOpen={lightboxOpen}
                onClose={() => setLightboxOpen(false)}
                onChangeIndex={() => {}}
            />
        </div>
    )
}

export default ReviewQueue
