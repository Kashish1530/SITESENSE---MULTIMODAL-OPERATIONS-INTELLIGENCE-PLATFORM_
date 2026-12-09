import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReviewQueue from '../../src/components/inspections/ReviewQueue'
import type { DemoUser } from '../../src/data/users'
import type {
    BackendReviewQueueItem,
    BackendReviewRecord,
} from '../../src/api/client'

const {
    mockGetReviewQueueApi,
    mockGetReviewHistoryApi,
    mockSubmitReviewDecisionApi,
} = vi.hoisted(() => ({
    mockGetReviewQueueApi: vi.fn(),
    mockGetReviewHistoryApi: vi.fn(),
    mockSubmitReviewDecisionApi: vi.fn(),
}))

vi.mock('../../src/api/client', async () => {
    const actual = await vi.importActual<typeof import('../../src/api/client')>(
        '../../src/api/client',
    )
    return {
        ...actual,
        getReviewQueueApi: mockGetReviewQueueApi,
        getReviewHistoryApi: mockGetReviewHistoryApi,
        submitReviewDecisionApi: mockSubmitReviewDecisionApi,
    }
})

const reviewerUser: DemoUser = {
    id: 'user-rev-1',
    employeeId: 'EMP-REV-1',
    name: 'Priya Nair',
    email: 'priya.nair@sitesense.io',
    password: '',
    role: 'reviewer',
    siteId: 'site-1',
    supervisorId: null,
    managerId: null,
    isActive: true,
}

const sampleExtractionItem: BackendReviewQueueItem = {
    id: 'ext-1',
    item_type: 'extraction',
    inspection_id: 'insp-1',
    site_id: 'site-1',
    site_name: 'North Yard',
    media_id: 'media-doc-1',
    media_filename: 'delivery_manifest.jpg',
    media_type: 'image',
    media_url: '/api/v1/media/media-doc-1/download',
    field_label: 'vendor_or_issuer',
    proposed_value: 'Approx ??? Freight',
    title: 'Document Extraction: vendor_or_issuer',
    description: "Field 'vendor_or_issuer' extracted with value 'Approx ??? Freight'",
    confidence_score: 0.44,
    original_payload: {
        field_name: 'vendor_or_issuer',
        value: 'Approx ??? Freight',
        media_id: 'media-doc-1',
    },
    flagged_reason: 'OCR / Key-Value extraction awaiting field verification',
    created_at: '2026-12-07T10:00:00Z',
}

const sampleDetectionItem: BackendReviewQueueItem = {
    id: 'det-1',
    item_type: 'detection',
    inspection_id: 'insp-1',
    site_id: 'site-1',
    site_name: 'North Yard',
    media_id: 'media-img-1',
    media_filename: 'warehouse_bay_7.jpg',
    media_type: 'image',
    media_url: '/api/v1/media/media-img-1/download',
    annotated_media_url: '/api/v1/media/media-img-1/annotated',
    field_label: 'Detected Object',
    proposed_value: 'no_helmet',
    title: 'Low-Confidence Object: no_helmet',
    description: 'Confidence 41.0% below auto-verification threshold',
    confidence_score: 0.41,
    original_payload: {
        bbox: [12, 24, 96, 110],
        class_name: 'no_helmet',
        zone: 'Bay 7',
        media_id: 'media-img-1',
    },
    flagged_reason: 'Vision detection confidence score is low',
    created_at: '2026-12-07T09:50:00Z',
}

describe('ReviewQueue (6.6 Human review queue)', () => {
    beforeEach(() => {
        vi.clearAllMocks()
        mockGetReviewHistoryApi.mockResolvedValue([])
    })

    afterEach(() => {
        cleanup()
    })

    it('shows low-confidence extraction & detection items with source media beside proposed value and persists correction attributed to reviewer', async () => {
        mockGetReviewQueueApi.mockResolvedValue([
            sampleExtractionItem,
            sampleDetectionItem,
        ])

        const persistedHistory: BackendReviewRecord = {
            id: 'rev-101',
            item_type: 'extraction',
            item_id: 'ext-1',
            inspection_id: 'insp-1',
            original_value: { field_name: 'vendor_or_issuer', value: 'Approx ??? Freight' },
            corrected_value: { field_name: 'vendor_or_issuer', value: 'Summit Freight Logistics' },
            action: 'corrected',
            reviewer_id: 'user-rev-1',
            reviewer_name: 'Priya Nair',
            reviewer_email: 'priya.nair@sitesense.io',
            reviewer_role: 'reviewer',
            reviewer_notes: 'Verified stamp on delivery scan.',
            created_at: '2026-12-07T10:05:00Z',
        }

        mockSubmitReviewDecisionApi.mockResolvedValue(persistedHistory)
        mockGetReviewHistoryApi
            .mockResolvedValueOnce([])
            .mockResolvedValueOnce([persistedHistory])

        render(
            <ReviewQueue
                currentUser={reviewerUser}
                users={[reviewerUser]}
                inspections={[]}
                setInspections={vi.fn()}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
            />,
        )

        expect(
            screen.queryByRole('heading', { name: 'Human Review Queue' }),
        ).not.toBeInTheDocument()
        expect(
            screen.getByRole('button', { name: /Refresh Queue/i }),
        ).toBeInTheDocument()

        await waitFor(() => {
            expect(
                screen.getByText('Source Media: delivery_manifest.jpg'),
            ).toBeInTheDocument()
        })

        // Source media pane renders side by side with proposed value
        expect(screen.getByTestId('review-source-media-pane')).toBeInTheDocument()
        expect(screen.getByTestId('proposed-value-box')).toHaveTextContent(
            'Approx ??? Freight',
        )

        // Open Correct mode, change proposed field value, add notes, and save
        fireEvent.click(screen.getByRole('button', { name: /Correct/i }))

        const correctedInput = screen.getByLabelText('Corrected Field Value')
        fireEvent.change(correctedInput, {
            target: { value: 'Summit Freight Logistics' },
        })
        fireEvent.change(screen.getByLabelText('Reviewer Notes'), {
            target: { value: 'Verified stamp on delivery scan.' },
        })
        fireEvent.click(screen.getByRole('button', { name: /Save Correction/i }))

        await waitFor(() => {
            expect(mockSubmitReviewDecisionApi).toHaveBeenCalledWith(
                'ext-1',
                'corrected',
                'Verified stamp on delivery scan.',
                {
                    field_name: 'vendor_or_issuer',
                    value: 'Summit Freight Logistics',
                },
                'extraction',
                'insp-1',
                sampleExtractionItem.original_payload,
            )
        })

        // Confirmation banner & persisted attributed decision appear
        await waitFor(() => {
            expect(
                screen.getByText(/Correction saved.*attributed to Priya Nair/i),
            ).toBeInTheDocument()
        })

        // Queue advances automatically to the detection item with Annotated toggle
        expect(
            screen.getByText('Source Media: warehouse_bay_7.jpg'),
        ).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Annotated' })).toBeInTheDocument()

        // Attributed History tab displays persisted correction & reviewer attribution
        fireEvent.click(
            screen.getByRole('button', { name: /Attributed History/i }),
        )
        expect(screen.getByText('Summit Freight Logistics')).toBeInTheDocument()
        expect(screen.getAllByText('Priya Nair').length).toBeGreaterThanOrEqual(1)
    })

    it('supports Accept and Reject actions for low-confidence detections', async () => {
        mockGetReviewQueueApi.mockResolvedValue([sampleDetectionItem])
        mockSubmitReviewDecisionApi.mockResolvedValue({
            id: 'rev-202',
            item_type: 'detection',
            item_id: 'det-1',
            inspection_id: 'insp-1',
            original_value: { class_name: 'no_helmet' },
            corrected_value: null,
            action: 'rejected',
            reviewer_id: 'user-rev-1',
            reviewer_name: 'Priya Nair',
            reviewer_notes: 'False positive shadow.',
            created_at: '2026-12-07T10:10:00Z',
        })

        render(
            <ReviewQueue
                currentUser={reviewerUser}
                users={[reviewerUser]}
                inspections={[]}
                setInspections={vi.fn()}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
            />,
        )

        await waitFor(() => {
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent(
                'no_helmet',
            )
        })

        fireEvent.change(screen.getByLabelText('Reviewer Notes'), {
            target: { value: 'False positive shadow.' },
        })
        fireEvent.click(screen.getByRole('button', { name: /^Reject$/i }))

        await waitFor(() => {
            expect(mockSubmitReviewDecisionApi).toHaveBeenCalledWith(
                'det-1',
                'rejected',
                'False positive shadow.',
                undefined,
                'detection',
                'insp-1',
                sampleDetectionItem.original_payload,
            )
        })
    })

    it('renders Reviewer KPI cards, progress bar, and Review by Type analytics', async () => {
        mockGetReviewQueueApi.mockResolvedValue([sampleDetectionItem, sampleExtractionItem])
        mockGetReviewHistoryApi.mockResolvedValue([
            {
                id: 'rev-1',
                item_type: 'detection',
                item_id: 'det-0',
                inspection_id: 'insp-1',
                original_value: { class_name: 'helmet' },
                corrected_value: null,
                action: 'accepted',
                reviewer_id: 'user-rev-1',
                reviewer_name: 'Priya Nair',
                created_at: '2026-12-07T09:00:00Z',
            },
        ])

        render(
            <ReviewQueue
                currentUser={reviewerUser}
                users={[reviewerUser]}
                inspections={[]}
                setInspections={vi.fn()}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
            />,
        )

        await waitFor(() => {
            expect(screen.getByText('Pending Reviews')).toBeInTheDocument()
        })
        expect(screen.getByText('Reviewed (This Month)')).toBeInTheDocument()
        expect(screen.getByText('Review Accuracy')).toBeInTheDocument()
        expect(screen.getByText('Avg. Review Time')).toBeInTheDocument()
        expect(screen.getByText('Review Progress (This Month)')).toBeInTheDocument()
        expect(screen.getByText('Review by Type')).toBeInTheDocument()
    })
})
