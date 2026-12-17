import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReviewQueue from '../../src/components/inspections/ReviewQueue'
import type { DemoUser } from '../../src/data/users'
import type {
    BackendReviewQueueItem,
    BackendReviewRecord,
} from '../../src/api/client'
import { INSPECTIONS } from '../../src/data/inspectionData'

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
        // Server truth: after the extraction is decided, the silent re-fetch
        // returned by the queue no longer contains it.
        mockGetReviewQueueApi
            .mockResolvedValueOnce([sampleExtractionItem, sampleDetectionItem])
            .mockResolvedValue([sampleDetectionItem])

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

    it('loads further pending items via Load More paging', async () => {
        const allItems = Array.from({ length: 60 }, (_, idx) => ({
            ...sampleDetectionItem,
            id: `det-page-${idx + 1}`,
            title: `Low-Confidence Object: item-${idx + 1}`,
        }))
        mockGetReviewQueueApi.mockImplementation(
            async (_siteId?: string, _itemType?: string, limit?: number, offset?: number) =>
                allItems.slice(offset ?? 0, (offset ?? 0) + (limit ?? 50)),
        )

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
            expect(screen.getByText('AI Verification Queue (50)')).toBeInTheDocument()
        })
        fireEvent.click(screen.getByRole('button', { name: /Load more pending items/i }))

        await waitFor(() => {
            expect(screen.getByText('AI Verification Queue (60)')).toBeInTheDocument()
        })
        expect(
            screen.queryByRole('button', { name: /Load more pending items/i }),
        ).not.toBeInTheDocument()
        expect(mockGetReviewQueueApi).toHaveBeenCalledWith(undefined, undefined, 50, 50)
    })

    it('supports Accept and Reject actions for low-confidence detections', async () => {
        mockGetReviewQueueApi
            .mockResolvedValueOnce([sampleDetectionItem])
            .mockResolvedValue([])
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

    const reviewInspection = {
        ...INSPECTIONS[0],
        id: 'insp-rev-1',
        siteId: 'site-1',
        status: 'Submitted' as const,
        reviewStatus: 'Pending' as const,
    }

    function renderInspectionQueue(user: DemoUser = reviewerUser) {
        const setInspections = vi.fn()
        mockGetReviewQueueApi.mockResolvedValue([])
        render(
            <ReviewQueue
                currentUser={user}
                users={[user]}
                inspections={[reviewInspection]}
                setInspections={setInspections}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
                initialTab="inspections"
            />,
        )
        return setInspections
    }

    it('does not change inspection status or show success when approval API returns 403', async () => {
        mockSubmitReviewDecisionApi.mockRejectedValue(
            Object.assign(new Error('Access denied: insufficient permissions.'), { status: 403 }),
        )
        const setInspections = renderInspectionQueue()

        fireEvent.click(await screen.findByRole('button', { name: /Approve inspection/i }))

        expect(await screen.findByText(/Access denied: insufficient permissions\./i)).toBeInTheDocument()
        expect(setInspections).not.toHaveBeenCalled()
        expect(screen.queryByText(/Inspection approved and recorded\./i)).not.toBeInTheDocument()
    })

    it('does not change inspection status or show success when approval API fails (network)', async () => {
        mockSubmitReviewDecisionApi.mockRejectedValue(new Error('Network connection interrupted'))
        const setInspections = renderInspectionQueue()

        fireEvent.click(await screen.findByRole('button', { name: /Approve inspection/i }))

        expect(await screen.findByText(/Network connection interrupted/i)).toBeInTheDocument()
        expect(setInspections).not.toHaveBeenCalled()
        expect(screen.queryByText(/Inspection approved and recorded\./i)).not.toBeInTheDocument()
    })

    it('changes inspection status and shows success only after approval API confirms', async () => {
        mockSubmitReviewDecisionApi.mockResolvedValue({
            id: 'rev-approve-1',
            item_type: 'finding',
            item_id: 'insp-rev-1',
            inspection_id: 'insp-rev-1',
            original_value: {},
            corrected_value: null,
            action: 'accepted',
            reviewer_id: 'user-rev-1',
            reviewer_name: 'Priya Nair',
        })
        const setInspections = renderInspectionQueue()

        fireEvent.click(await screen.findByRole('button', { name: /Approve inspection/i }))

        expect(await screen.findByText(/Inspection approved and recorded\./i)).toBeInTheDocument()
        expect(mockSubmitReviewDecisionApi).toHaveBeenCalledWith(
            'insp-rev-1',
            'accepted',
            expect.anything(),
            undefined,
            'finding',
        )
        const updater = setInspections.mock.calls.at(-1)?.[0] as (prev: any[]) => any[]
        expect(updater([reviewInspection])[0].reviewStatus).toBe('Approved')
    })

    it('prevents duplicate approval submissions on rapid double-click', async () => {
        mockSubmitReviewDecisionApi.mockImplementation(() => new Promise(() => {}))
        renderInspectionQueue()

        const approveBtn = await screen.findByRole('button', { name: /Approve inspection/i })
        fireEvent.click(approveBtn)
        fireEvent.click(approveBtn)

        expect(mockSubmitReviewDecisionApi).toHaveBeenCalledTimes(1)
    })

    it('does not change status or show success when request-changes API fails', async () => {
        mockSubmitReviewDecisionApi.mockRejectedValue(new Error('Failed to record decision'))
        const setInspections = renderInspectionQueue()

        fireEvent.change(screen.getByPlaceholderText(/Add approval comment/i), {
            target: { value: 'Photos are blurry, please retake.' },
        })
        fireEvent.click(await screen.findByRole('button', { name: /Request changes/i }))

        expect(await screen.findByText(/Failed to record decision/i)).toBeInTheDocument()
        expect(setInspections).not.toHaveBeenCalled()
        expect(screen.queryByText(/Changes requested\. Task returned/i)).not.toBeInTheDocument()
    })

    it('keeps the AI queue item visible and shows error feedback when AI decision API fails', async () => {
        mockGetReviewQueueApi.mockResolvedValue([sampleDetectionItem])
        mockSubmitReviewDecisionApi.mockRejectedValue(
            Object.assign(new Error('Backend returned an error (403): Forbidden'), { status: 403 }),
        )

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
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('no_helmet')
        })
        fireEvent.click(screen.getByRole('button', { name: /^Reject$/i }))

        expect(await screen.findByText(/Backend returned an error \(403\)/i)).toBeInTheDocument()
        expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('no_helmet')
        expect(screen.queryByText(/Review decision \(rejected\) recorded/i)).not.toBeInTheDocument()
    })

    it('blocks review decisions for disallowed roles without calling the API', async () => {
        const employeeUser: DemoUser = { ...reviewerUser, id: 'user-emp-1', role: 'employee' }
        mockGetReviewQueueApi.mockResolvedValue([sampleDetectionItem])

        render(
            <ReviewQueue
                currentUser={employeeUser}
                users={[employeeUser]}
                inspections={[]}
                setInspections={vi.fn()}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
            />,
        )

        await waitFor(() => {
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('no_helmet')
        })
        fireEvent.click(screen.getByRole('button', { name: /^Reject$/i }))

        expect(
            await screen.findByText(/does not have permission to submit review decisions/i),
        ).toBeInTheDocument()
        expect(mockSubmitReviewDecisionApi).not.toHaveBeenCalled()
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

    it('collapses and expands the queue list from the mobile toggle arrow', async () => {
        mockGetReviewQueueApi.mockResolvedValue([sampleDetectionItem])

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
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('no_helmet')
        })

        const list = screen.getByTestId('review-queue-list')
        expect(list.className).not.toContain('hidden')

        fireEvent.click(screen.getByRole('button', { name: 'Collapse review queue' }))
        expect(list.className).toContain('hidden')
        expect(list.className).toContain('lg:block')
        expect(screen.getByRole('button', { name: 'Expand review queue' })).toHaveAttribute(
            'aria-expanded',
            'false',
        )

        fireEvent.click(screen.getByRole('button', { name: 'Expand review queue' }))
        expect(list.className).not.toContain('hidden')
        expect(screen.getByRole('button', { name: 'Collapse review queue' })).toHaveAttribute(
            'aria-expanded',
            'true',
        )
    })

    it('focuses matching inspection review items on notification event and supports Accept/Reject', async () => {
        const detInsp1 = {
            ...sampleDetectionItem,
            id: 'det-insp-1',
            inspection_id: '04ac1140-43aa-4e44-9a57-72681d49b008',
            proposed_value: 'safety_vest',
            title: 'Low-Confidence Object: safety_vest',
        }
        const detInsp2 = {
            ...sampleDetectionItem,
            id: 'det-insp-2',
            inspection_id: '99999999-43aa-4e44-9a57-72681d49b008',
            proposed_value: 'pallet',
            title: 'Low-Confidence Object: pallet',
        }
        mockGetReviewQueueApi.mockResolvedValue([detInsp2, detInsp1])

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
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('pallet')
        })

        // Clicking a notification focuses Review Queue directly onto the inspection's flagged item
        window.dispatchEvent(
            new CustomEvent('sitesense-open-review-item', {
                detail: { inspectionPrefix: '04ac1140', tab: 'ai_queue' },
            }),
        )

        await waitFor(() => {
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('safety_vest')
        })
        expect(screen.getByRole('button', { name: /Inspection 04ac1140 · Show all/i })).toBeInTheDocument()
    })

    it('focuses chat-originated ticket item by ticketCode and shows clear error state if media fetch fails', async () => {
        const regularItem = {
            ...sampleDetectionItem,
            id: 'det-regular-1',
            proposed_value: 'pallet',
            title: 'Low-Confidence Object: pallet',
        }
        const chatTicketItem: BackendReviewQueueItem = {
            ...sampleDetectionItem,
            id: 'det-chat-tck-1',
            media_id: 'media-chat-1',
            media_filename: 'Screenshot 2026-11-24 170004.png',
            media_url: '/api/v1/media/media-chat-1/download',
            annotated_media_url: undefined,
            proposed_value: 'safety_helmet',
            title: '[TCK-B7B116AA] Low-Confidence Object: safety_helmet',
            flagged_reason: 'Approved from Intelligence Chat for human review verification',
            original_payload: {
                class_name: 'safety_helmet',
                zone: 'General Site Area',
                media_id: 'media-chat-1',
                ticket_code: 'TCK-B7B116AA',
            },
        }
        mockGetReviewQueueApi.mockResolvedValue([regularItem, chatTicketItem])
        sessionStorage.setItem('sitesense_access_token', 'test-jwt-token')
        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue({
            ok: false,
            status: 400,
        } as Response)

        try {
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
                expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('pallet')
            })

            window.dispatchEvent(
                new CustomEvent('sitesense-open-review-item', {
                    detail: { ticketCode: 'TCK-B7B116AA', tab: 'ai_queue' },
                }),
            )

            await waitFor(() => {
                expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('safety_helmet')
            })
            expect(
                screen.getByRole('button', { name: /Ticket TCK-B7B116AA · Clear focus/i }),
            ).toBeInTheDocument()
            await waitFor(() => {
                expect(
                    screen.getByText(/Source image could not be loaded on this server/i),
                ).toBeInTheDocument()
            })
        } finally {
            sessionStorage.removeItem('sitesense_access_token')
            fetchSpy.mockRestore()
        }
    })
})
