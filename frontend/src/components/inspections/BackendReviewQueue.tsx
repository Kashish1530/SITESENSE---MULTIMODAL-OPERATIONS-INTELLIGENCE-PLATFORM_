import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
    fetchMediaBlobApi,
    getReviewHistoryApi,
    getReviewQueueApi,
    submitReviewDecisionApi,
} from '../../api/client'
import type { BackendReviewQueueItem } from '../../api/client'
import { DEMO_SITES, type DemoUser } from '../../data/users'
import type { InspectionRecord } from '../../inspections/types'

type Props = {
    currentUser: DemoUser
    users: DemoUser[]
    inspections: InspectionRecord[]
}

type DecisionAction = 'accepted' | 'corrected' | 'rejected'
type TypeFilter = 'all' | 'finding' | 'extraction' | 'detection'
type MediaPreviewState =
    | 'loading'
    | 'ready'
    | 'missing'
    | 'error'
    | 'unsupported'

type HistoryEntry = {
    id: string
    item_type: string
    action: string
    reviewer_id?: string
    reviewer_notes?: string | null
    created_at?: string | null
}

const TYPE_LABELS: Record<string, string> = {
    finding: 'Finding',
    extraction: 'Extraction',
    detection: 'Detection',
}

const TYPE_FILTERS: TypeFilter[] = ['all', 'finding', 'extraction', 'detection']

// Same role set the dashboard and navigation already grant review access to.
const REVIEW_ROLES = ['admin', 'supervisor', 'manager']

function formatDate(value?: string | null) {
    if (!value) return 'Date unavailable'

    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return 'Date unavailable'

    return date.toLocaleString('en-IN', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
    })
}

function shortId(value?: string | null) {
    return value ? value.slice(0, 8) : 'Unavailable'
}

function errorMessage(error: unknown, fallback: string) {
    return error instanceof Error && error.message ? error.message : fallback
}

function resolveSourceMediaId(item: BackendReviewQueueItem): string | null {
    if (item.item_type !== 'extraction' && item.item_type !== 'detection') {
        return null
    }

    // Only the backend-supplied media reference is trusted here. Never infer a
    // media id from inspection, evidence, title, or storage-path fields.
    const mediaId = item.original_payload?.media_id
    return typeof mediaId === 'string' && mediaId.trim()
        ? mediaId.trim()
        : null
}

function resolveProposedLabel(item: BackendReviewQueueItem): string | null {
    const payload = item.original_payload ?? {}

    if (item.item_type === 'extraction' && payload.field_name) {
        return `${payload.field_name}: ${payload.value ?? '—'}`
    }

    if (item.item_type === 'detection' && payload.class_name) {
        const zone = payload.zone ? `zone ${payload.zone}` : 'zone unavailable'
        const bbox = Array.isArray(payload.bbox)
            ? `bbox [${payload.bbox.join(', ')}]`
            : 'bbox unavailable'
        return `${payload.class_name} · ${zone} · ${bbox}`
    }

    return null
}

function ReviewSourceMedia({
    mediaId,
    itemTitle,
}: {
    mediaId: string | null
    itemTitle: string
}) {
    const [state, setState] = useState<MediaPreviewState>(
        mediaId ? 'loading' : 'missing',
    )
    const [objectUrl, setObjectUrl] = useState('')
    const [errorText, setErrorText] = useState('')
    const [retryToken, setRetryToken] = useState(0)

    useEffect(() => {
        let active = true
        let createdUrl = ''

        if (!mediaId) {
            return () => {
                active = false
            }
        }

        void fetchMediaBlobApi(mediaId)
            .then(blob => {
                if (!active) return

                const mimeType = (blob.type || '').toLowerCase()
                // A generic octet-stream is attempted as an image because the
                // backend uses it as a fallback when a stored MIME type is
                // missing. Known non-image MIME types are rejected up front.
                if (
                    mimeType &&
                    mimeType !== 'application/octet-stream' &&
                    !mimeType.startsWith('image/')
                ) {
                    setState('unsupported')
                    return
                }

                try {
                    createdUrl = URL.createObjectURL(blob)
                } catch {
                    setErrorText('Source image could not be displayed.')
                    setState('error')
                    return
                }

                setObjectUrl(createdUrl)
                setState('ready')
            })
            .catch(error => {
                if (!active) return
                setErrorText(
                    errorMessage(error, 'Source image could not be loaded.'),
                )
                setState('error')
            })

        return () => {
            active = false
            if (createdUrl) URL.revokeObjectURL(createdUrl)
        }
    }, [mediaId, retryToken])

    function retryMedia() {
        setObjectUrl('')
        setErrorText('')
        setState('loading')
        setRetryToken(value => value + 1)
    }

    function handleImageError() {
        if (objectUrl) URL.revokeObjectURL(objectUrl)
        setObjectUrl('')
        setErrorText('Source image could not be displayed.')
        setState('error')
    }

    return (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Original source media
                </p>
                {mediaId && (
                    <span className="text-[11px] text-slate-400">
                        Media {shortId(mediaId)}
                    </span>
                )}
            </div>

            <div className="mt-3">
                {state === 'loading' && (
                    <div
                        role="status"
                        className="flex min-h-40 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white px-4 py-6 text-sm text-slate-500"
                    >
                        Loading source image...
                    </div>
                )}

                {state === 'missing' && (
                    <div
                        role="status"
                        className="flex min-h-40 items-center justify-center rounded-lg border border-dashed border-amber-300 bg-amber-50 px-4 py-6 text-center text-sm text-amber-800"
                    >
                        Source media reference unavailable for this item.
                    </div>
                )}

                {state === 'error' && (
                    <div className="flex min-h-40 flex-col items-center justify-center rounded-lg border border-dashed border-red-300 bg-red-50 px-4 py-6 text-center">
                        <p role="alert" className="text-sm text-red-700">
                            {errorText || 'Source image could not be loaded.'}
                        </p>
                        <button
                            type="button"
                            onClick={retryMedia}
                            className="mt-3 rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100"
                        >
                            Retry image
                        </button>
                    </div>
                )}

                {state === 'unsupported' && (
                    <div
                        role="status"
                        className="flex min-h-40 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white px-4 py-6 text-center text-sm text-slate-600"
                    >
                        Unsupported media type. This file cannot be previewed as
                        an image.
                    </div>
                )}

                {state === 'ready' && objectUrl && (
                    <img
                        src={objectUrl}
                        alt={`Source image for ${itemTitle}`}
                        onError={handleImageError}
                        className="max-h-80 w-full rounded-lg border border-slate-200 bg-white object-contain"
                    />
                )}
            </div>
        </div>
    )
}

/**
 * Live review queue backed by `GET /reviews/queue`.
 *
 * It is only rendered when an authenticated backend session exists; the
 * inspection-based demo workflow stays in `ReviewQueue` for sessions without
 * one. Decisions are always awaited before any success state is shown, and the
 * queue is reloaded from the server after each accepted decision.
 */
export default function BackendReviewQueue({
    currentUser,
    users,
    inspections,
}: Props) {
    const [items, setItems] = useState<BackendReviewQueueItem[]>([])
    const [loading, setLoading] = useState(true)
    const [loadError, setLoadError] = useState('')

    const [history, setHistory] = useState<HistoryEntry[]>([])
    const [historyError, setHistoryError] = useState('')

    const [typeFilter, setTypeFilter] = useState<TypeFilter>('all')
    const [selectedId, setSelectedId] = useState<string | null>(null)
    const [notes, setNotes] = useState('')
    const [correctedValue, setCorrectedValue] = useState('')
    const [submitting, setSubmitting] = useState(false)
    const submittingRef = useRef(false)
    const [decisionError, setDecisionError] = useState('')
    const [notice, setNotice] = useState('')

    const canReview = REVIEW_ROLES.includes(currentUser.role)

    const fetchQueue = useCallback(() => getReviewQueueApi(), [])
    const fetchHistory = useCallback(() => getReviewHistoryApi(), [])

    const loadQueue = useCallback(async () => {
        try {
            const data = await fetchQueue()
            setLoadError('')
            setItems(Array.isArray(data) ? data : [])
        } catch (error) {
            setLoadError(
                errorMessage(
                    error,
                    'The review queue could not be loaded from the backend.',
                ),
            )
        } finally {
            setLoading(false)
        }
    }, [fetchQueue])

    const loadHistory = useCallback(async () => {
        try {
            const data = await fetchHistory()
            setHistoryError('')
            setHistory(Array.isArray(data) ? data : [])
        } catch (error) {
            setHistoryError(
                errorMessage(
                    error,
                    'Review history could not be loaded from the backend.',
                ),
            )
        }
    }, [fetchHistory])

    useEffect(() => {
        let active = true

        void fetchQueue()
            .then(data => {
                if (!active) return
                setLoadError('')
                setItems(Array.isArray(data) ? data : [])
            })
            .catch(error => {
                if (!active) return
                setLoadError(
                    errorMessage(
                        error,
                        'The review queue could not be loaded from the backend.',
                    ),
                )
            })
            .finally(() => {
                if (active) setLoading(false)
            })

        void fetchHistory()
            .then(data => {
                if (!active) return
                setHistoryError('')
                setHistory(Array.isArray(data) ? data : [])
            })
            .catch(error => {
                if (!active) return
                setHistoryError(
                    errorMessage(
                        error,
                        'Review history could not be loaded from the backend.',
                    ),
                )
            })

        return () => {
            active = false
        }
    }, [fetchQueue, fetchHistory])

    const inspectionById = useMemo(() => {
        const map = new Map<string, InspectionRecord>()
        inspections.forEach(inspection => map.set(inspection.id, inspection))
        return map
    }, [inspections])

    const reviewerName = useMemo(() => {
        const match = users.find(user => user.id === currentUser.id)
        return match?.name ?? currentUser.name ?? 'Current reviewer'
    }, [users, currentUser])

    const visibleItems = useMemo(() => {
        if (typeFilter === 'all') return items
        return items.filter(item => item.item_type === typeFilter)
    }, [items, typeFilter])

    const selectedItem = selectedId
        ? items.find(item => item.id === selectedId) ?? null
        : null
    const selectedMediaId = selectedItem
        ? resolveSourceMediaId(selectedItem)
        : null
    const selectedProposedLabel = selectedItem
        ? resolveProposedLabel(selectedItem)
        : null

    const counts = useMemo(
        () => ({
            finding: items.filter(item => item.item_type === 'finding').length,
            extraction: items.filter(item => item.item_type === 'extraction').length,
            detection: items.filter(item => item.item_type === 'detection').length,
        }),
        [items],
    )

    function resolveInspection(item: BackendReviewQueueItem) {
        return item.inspection_id
            ? inspectionById.get(item.inspection_id)
            : undefined
    }

    function resolveSiteLabel(item: BackendReviewQueueItem) {
        const inspection = resolveInspection(item)

        if (inspection?.siteName) return inspection.siteName
        if (inspection) {
            const site = DEMO_SITES.find(
                candidate => candidate.id === inspection.siteId,
            )
            if (site) return site.name
        }
        if (item.site_id) {
            const site = DEMO_SITES.find(
                candidate => candidate.id === item.site_id,
            )
            if (site) return site.name
            return `Site ${shortId(item.site_id)}`
        }

        return 'Site unavailable'
    }

    function resolveEvidenceLabel(item: BackendReviewQueueItem) {
        const payload = item.original_payload ?? {}

        if (item.item_type === 'finding' && Array.isArray(payload.evidence)) {
            return payload.evidence.length > 0
                ? `Evidence: ${payload.evidence.join(', ')}`
                : 'No evidence reference recorded'
        }

        return null
    }

    function openItem(item: BackendReviewQueueItem) {
        setSelectedId(item.id)
        setNotes('')
        setCorrectedValue('')
        setDecisionError('')
        setNotice('')
    }

    function closeItem() {
        setSelectedId(null)
        setNotes('')
        setCorrectedValue('')
        setDecisionError('')
        setNotice('')
    }

    function buildCorrectedValue(item: BackendReviewQueueItem) {
        const text = correctedValue.trim()
        if (!text) return undefined

        // Only fields the backend actually supports are sent.
        if (item.item_type === 'extraction') return { value: text }
        if (item.item_type === 'finding') return { reasoning: text }
        return undefined
    }

    async function submitDecision(action: DecisionAction) {
        if (!selectedItem || submittingRef.current) return

        // The ref closes the gap before React commits the disabled state, so a
        // fast double click cannot record the same decision twice.
        submittingRef.current = true
        setSubmitting(true)
        setDecisionError('')
        setNotice('')

        try {
            await submitReviewDecisionApi(
                selectedItem.id,
                action,
                notes.trim() || undefined,
                buildCorrectedValue(selectedItem),
                selectedItem.item_type,
            )

            // Success is only shown after the backend confirmed the decision,
            // and the queue is reloaded so the accepted item disappears.
            closeItem()
            setNotice(
                `Decision recorded: ${action} for ${TYPE_LABELS[selectedItem.item_type] ?? selectedItem.item_type}.`,
            )
            await loadQueue()
            await loadHistory()
        } catch (error) {
            setDecisionError(
                errorMessage(
                    error,
                    'The review decision could not be saved. Nothing was recorded.',
                ),
            )
        } finally {
            submittingRef.current = false
            setSubmitting(false)
        }
    }

    if (!canReview) {
        return (
            <div className="space-y-6">
                <h1 className="text-2xl font-bold text-slate-900">
                    Human Review Queue
                </h1>
                <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
                    <h2 className="font-semibold text-slate-800">
                        Review access not granted
                    </h2>
                    <p className="mt-2 text-sm text-slate-500">
                        Your role does not include review permissions for this
                        workspace.
                    </p>
                </div>
            </div>
        )
    }

    return (
        <div className="space-y-6">
            <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
                <div>
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                        Operations
                    </p>
                    <h1 className="mt-1 text-2xl font-bold text-slate-900">
                        Human Review Queue
                    </h1>
                    <p className="mt-1 text-sm text-slate-500">
                        Reviewing as {reviewerName} · decisions are stored in the
                        backend.
                    </p>
                </div>

                <span className="w-fit rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800">
                    Live review · Backend connected
                </span>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <p className="text-sm text-slate-500">Findings pending</p>
                    <p className="mt-1 text-2xl font-bold text-slate-900">
                        {counts.finding}
                    </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <p className="text-sm text-slate-500">Extractions pending</p>
                    <p className="mt-1 text-2xl font-bold text-slate-900">
                        {counts.extraction}
                    </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                    <p className="text-sm text-slate-500">
                        Low-confidence detections
                    </p>
                    <p className="mt-1 text-2xl font-bold text-slate-900">
                        {counts.detection}
                    </p>
                </div>
            </div>

            <div className="flex flex-wrap gap-2">
                {TYPE_FILTERS.map(filter => (
                    <button
                        key={filter}
                        type="button"
                        onClick={() => setTypeFilter(filter)}
                        aria-pressed={typeFilter === filter}
                        className={`rounded-lg px-4 py-2 text-sm font-medium transition ${typeFilter === filter
                            ? 'bg-slate-900 text-white'
                            : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                            }`}
                    >
                        {filter === 'all'
                            ? 'All'
                            : TYPE_LABELS[filter] ?? filter}
                    </button>
                ))}
            </div>

            {notice && (
                <div
                    role="status"
                    className="rounded-lg border border-green-200 bg-green-50 p-4 text-sm text-green-800"
                >
                    {notice}
                </div>
            )}

            {selectedItem ? (
                <section className="rounded-xl border border-slate-200 bg-white p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                                <span className="rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800">
                                    {TYPE_LABELS[selectedItem.item_type] ??
                                        selectedItem.item_type}
                                </span>
                                <span className="text-xs text-slate-400">
                                    Item {shortId(selectedItem.id)}
                                </span>
                            </div>
                            <h2 className="mt-2 font-semibold text-slate-900">
                                {selectedItem.title}
                            </h2>
                            {selectedItem.description && (
                                <p className="mt-1 text-sm text-slate-600">
                                    {selectedItem.description}
                                </p>
                            )}
                        </div>

                        <button
                            type="button"
                            onClick={closeItem}
                            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50"
                        >
                            Back to queue
                        </button>
                    </div>

                    <dl className="mt-4 grid gap-4 sm:grid-cols-2">
                        <div>
                            <dt className="text-xs text-slate-500">Site</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {resolveSiteLabel(selectedItem)}
                            </dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Inspection</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {resolveInspection(selectedItem)?.title ??
                                    `Inspection ${shortId(selectedItem.inspection_id)}`}
                            </dd>
                        </div>
                        {typeof selectedItem.confidence_score === 'number' && (
                            <div>
                                <dt className="text-xs text-slate-500">
                                    Confidence
                                </dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {(
                                        selectedItem.confidence_score * 100
                                    ).toFixed(1)}
                                    %
                                </dd>
                            </div>
                        )}
                        {selectedItem.severity && (
                            <div>
                                <dt className="text-xs text-slate-500">
                                    Severity
                                </dt>
                                <dd className="mt-1 text-sm font-medium text-slate-800">
                                    {selectedItem.severity}
                                </dd>
                            </div>
                        )}
                        <div>
                            <dt className="text-xs text-slate-500">
                                Flagged because
                            </dt>
                            <dd className="mt-1 text-sm text-slate-700">
                                {selectedItem.flagged_reason}
                            </dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Raised</dt>
                            <dd className="mt-1 text-sm text-slate-700">
                                {formatDate(selectedItem.created_at)}
                            </dd>
                        </div>
                    </dl>

                    <div
                        className={`mt-4 grid gap-4 ${
                            selectedItem.item_type === 'extraction' ||
                            selectedItem.item_type === 'detection'
                                ? 'lg:grid-cols-2'
                                : ''
                        }`}
                    >
                        {(selectedItem.item_type === 'extraction' ||
                            selectedItem.item_type === 'detection') && (
                            <ReviewSourceMedia
                                key={`${selectedItem.id}:${selectedMediaId ?? 'missing'}`}
                                mediaId={selectedMediaId}
                                itemTitle={selectedItem.title}
                            />
                        )}

                        <div className="space-y-4">
                            {selectedProposedLabel && (
                                <div className="rounded-lg border border-blue-100 bg-blue-50/60 p-3">
                                    <p className="text-xs font-semibold uppercase tracking-wide text-blue-700">
                                        {selectedItem.item_type === 'extraction'
                                            ? 'Proposed extraction value'
                                            : 'Proposed detection details'}
                                    </p>
                                    <p className="mt-1 break-all text-sm text-slate-700">
                                        {selectedProposedLabel}
                                    </p>
                                </div>
                            )}

                            {resolveEvidenceLabel(selectedItem) && (
                                <div className="rounded-lg bg-slate-50 p-3">
                                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Original evidence
                                    </p>
                                    <p className="mt-1 break-all text-sm text-slate-700">
                                        {resolveEvidenceLabel(selectedItem)}
                                    </p>
                                </div>
                            )}
                        </div>
                    </div>

                    <label
                        htmlFor="live-review-notes"
                        className="mt-4 block text-sm font-medium text-slate-700"
                    >
                        Review notes
                    </label>
                    <textarea
                        id="live-review-notes"
                        value={notes}
                        onChange={event => {
                            setNotes(event.target.value)
                            setDecisionError('')
                        }}
                        rows={3}
                        placeholder="Explain the decision or what needs correction..."
                        className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    />

                    {selectedItem.item_type !== 'detection' && (
                        <>
                            <label
                                htmlFor="live-review-correction"
                                className="mt-4 block text-sm font-medium text-slate-700"
                            >
                                {selectedItem.item_type === 'extraction'
                                    ? 'Corrected value'
                                    : 'Corrected reasoning'}
                            </label>
                            <input
                                id="live-review-correction"
                                type="text"
                                value={correctedValue}
                                onChange={event => {
                                    setCorrectedValue(event.target.value)
                                    setDecisionError('')
                                }}
                                placeholder={
                                    selectedItem.item_type === 'extraction'
                                        ? 'Enter the verified field value...'
                                        : 'Enter the corrected finding reasoning...'
                                }
                                className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                            />
                        </>
                    )}

                    {decisionError && (
                        <p role="alert" className="mt-3 text-sm text-red-600">
                            {decisionError}
                        </p>
                    )}

                    <div className="mt-4 flex flex-wrap gap-3">
                        <button
                            type="button"
                            onClick={() => void submitDecision('accepted')}
                            disabled={submitting}
                            className="rounded-lg bg-green-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-green-700 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                            Accept
                        </button>
                        <button
                            type="button"
                            onClick={() => void submitDecision('corrected')}
                            disabled={submitting}
                            className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                            Correct
                        </button>
                        <button
                            type="button"
                            onClick={() => void submitDecision('rejected')}
                            disabled={submitting}
                            className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2.5 text-sm font-semibold text-amber-800 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                            Reject
                        </button>
                        {submitting && (
                            <span className="self-center text-xs text-slate-500">
                                Saving decision...
                            </span>
                        )}
                    </div>
                </section>
            ) : (
                <>
                    {loading && (
                        <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center text-sm text-slate-500">
                            Loading review queue...
                        </div>
                    )}

                    {!loading && loadError && (
                        <div className="rounded-xl border border-red-200 bg-red-50 p-5">
                            <p role="alert" className="text-sm font-medium text-red-800">
                                {loadError}
                            </p>
                            <button
                                type="button"
                                onClick={() => void loadQueue()}
                                className="mt-3 rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700"
                            >
                                Retry
                            </button>
                        </div>
                    )}

                    {!loading && !loadError && visibleItems.length === 0 && (
                        <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-12 text-center">
                            <h2 className="font-semibold text-slate-800">
                                No items awaiting review
                            </h2>
                            <p className="mt-2 text-sm text-slate-500">
                                Nothing in your permitted sites currently needs a
                                human decision.
                            </p>
                        </div>
                    )}

                    {!loading && !loadError && visibleItems.length > 0 && (
                        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                            <div className="divide-y divide-slate-100">
                                {visibleItems.map(item => (
                                    <article
                                        key={item.id}
                                        className="flex flex-col justify-between gap-4 p-5 sm:flex-row sm:items-center"
                                    >
                                        <div className="min-w-0">
                                            <div className="flex flex-wrap items-center gap-2">
                                                <span className="rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800">
                                                    {TYPE_LABELS[item.item_type] ??
                                                        item.item_type}
                                                </span>
                                                <h2 className="font-semibold text-slate-900">
                                                    {item.title}
                                                </h2>
                                            </div>

                                            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-slate-500">
                                                <span>{resolveSiteLabel(item)}</span>
                                                <span>
                                                    Inspection{' '}
                                                    {shortId(item.inspection_id)}
                                                </span>
                                                <span>{formatDate(item.created_at)}</span>
                                            </div>

                                            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                                                {typeof item.confidence_score ===
                                                    'number' && (
                                                        <span className="rounded-full bg-slate-100 px-2.5 py-1 font-semibold text-slate-700">
                                                            Confidence{' '}
                                                            {(
                                                                item.confidence_score * 100
                                                            ).toFixed(1)}
                                                            %
                                                        </span>
                                                    )}
                                                {item.severity && (
                                                    <span className="rounded-full bg-amber-50 px-2.5 py-1 font-semibold text-amber-800">
                                                        {item.severity}
                                                    </span>
                                                )}
                                                <span className="text-slate-400">
                                                    {item.flagged_reason}
                                                </span>
                                            </div>
                                        </div>

                                        <button
                                            type="button"
                                            onClick={() => openItem(item)}
                                            className="shrink-0 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700"
                                        >
                                            Review item
                                        </button>
                                    </article>
                                ))}
                            </div>
                        </div>
                    )}
                </>
            )}

            <section className="rounded-xl border border-slate-200 bg-white p-5">
                <h2 className="font-semibold text-slate-900">Review history</h2>
                <p className="mt-1 text-sm text-slate-500">
                    Past decisions for the sites you can access.
                </p>

                {historyError && (
                    <p role="alert" className="mt-3 text-sm text-red-600">
                        {historyError}
                    </p>
                )}

                {!historyError && history.length === 0 && (
                    <p className="mt-3 text-sm text-slate-500">
                        No review decisions recorded yet.
                    </p>
                )}

                {!historyError && history.length > 0 && (
                    <ul className="mt-4 divide-y divide-slate-100">
                        {history.map(entry => (
                            <li
                                key={entry.id}
                                className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between"
                            >
                                <div className="min-w-0">
                                    <p className="text-sm font-medium text-slate-800">
                                        {TYPE_LABELS[entry.item_type] ??
                                            entry.item_type}{' '}
                                        · {entry.action}
                                    </p>
                                    {entry.reviewer_notes && (
                                        <p className="mt-0.5 truncate text-xs text-slate-500">
                                            {entry.reviewer_notes}
                                        </p>
                                    )}
                                </div>
                                <span className="shrink-0 text-xs text-slate-400">
                                    {users.find(user => user.id === entry.reviewer_id)
                                        ?.name ?? `Reviewer ${shortId(entry.reviewer_id)}`}
                                    {' · '}
                                    {formatDate(entry.created_at)}
                                </span>
                            </li>
                        ))}
                    </ul>
                )}
            </section>
        </div>
    )
}
