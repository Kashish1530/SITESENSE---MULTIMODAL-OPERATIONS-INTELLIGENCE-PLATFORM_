import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import InspectionDashboard from '../src/components/inspections/InspectionDashboard'
import ReportViewer from '../src/components/reports/ReportViewer'
import ReviewQueue from '../src/components/inspections/ReviewQueue'
import { DEMO_USERS } from '../src/data/users'
import {
    CORRECTIVE_ACTIONS,
    INSPECTIONS,
    INSPECTION_EVIDENCE,
    INSPECTION_FINDINGS,
} from '../src/data/inspectionData'
import { weeklyBucketKey } from '../src/analytics/calculations'
import type {
    BackendReviewQueueItem,
    BackendReviewRecord,
    DetectionReport,
} from '../src/api/client'

// Same working LineChart stand-in as InspectionDashboardChartNavigation:
// real point data + selection callback, so chart -> week -> records is real.
vi.mock('../src/components/analytics/LineChart', () => ({
    default: ({ title, data, onPointSelect }: any) => (
        <div>
            <h2>{title}</h2>
            {data.map((point: any, index: number) => (
                <button
                    key={point.id ?? String(index)}
                    type="button"
                    data-testid={`trend-point-${index}`}
                    data-week={point.id ?? ''}
                    data-created={String(point.created ?? 0)}
                    onClick={() => onPointSelect?.(point, index)}
                >
                    {point.label}
                </button>
            ))}
        </div>
    ),
}))

const apiMocks = vi.hoisted(() => ({
    getInspectionsApi: vi.fn(),
    getInspectionDetailApi: vi.fn(),
    getDetectionReportApi: vi.fn(),
    fetchAnnotatedMediaBlobApi: vi.fn(),
    getReviewQueueApi: vi.fn(),
    getReviewHistoryApi: vi.fn(),
    submitReviewDecisionApi: vi.fn(),
}))

vi.mock('../src/api/client', async importOriginal => {
    const actual = await importOriginal<typeof import('../src/api/client')>()
    return {
        ...actual,
        getInspectionsApi: apiMocks.getInspectionsApi,
        getInspectionDetailApi: apiMocks.getInspectionDetailApi,
        getDetectionReportApi: apiMocks.getDetectionReportApi,
        fetchAnnotatedMediaBlobApi: apiMocks.fetchAnnotatedMediaBlobApi,
        getReviewQueueApi: apiMocks.getReviewQueueApi,
        getReviewHistoryApi: apiMocks.getReviewHistoryApi,
        submitReviewDecisionApi: apiMocks.submitReviewDecisionApi,
    }
})

const admin = DEMO_USERS.find(u => u.role === 'admin')!
const reviewer = DEMO_USERS.find(u => u.role === 'reviewer')!

const relatedEvidence = INSPECTION_EVIDENCE.filter(
    item => item.inspectionId === INSPECTIONS[0].id,
)

const detectionReportFixture: DetectionReport = {
    detection_id: 'det-1',
    inspection_id: INSPECTIONS[0].id,
    media_id: relatedEvidence[0].id,
    class_name: 'forklift',
    confidence: 0.5,
    zone: 'Zone B',
    frame_no: 12,
    bbox: [1, 2, 3, 4],
    model_version: 'yolo-test',
    created_at: '2026-12-01T09:05:00.000Z',
    observation: 'Detected forklift at 50.0% confidence in Zone B.',
    compliance: {
        finding_id: 'finding-1',
        status: 'fail',
        severity: 'high',
        rule_id: 'rule-1',
        rule_name: 'Forklift Exclusion Zone',
        interpretation: 'Forklift inside an exclusion zone.',
        policy_reference: 'WHP-001 Clause 4.2',
    },
    recommendation: 'Remove the forklift and re-inspect.',
    recommendation_source: 'rule_parameters',
    report_status: 'complete',
    message: null,
    evidence: {
        media_id: relatedEvidence[0].id,
        media_type: 'image',
        filename: relatedEvidence[0].fileName,
        mime_type: 'image/jpeg',
        is_annotated: true,
        annotated_available: true,
        original_available: true,
        frame_no: 12,
        timestamp_sec: 0.48,
        bbox: [1, 2, 3, 4],
    },
    generated_at: '2026-12-01T09:06:00.000Z',
}

// Mutable mock "server" state for the review queue: decisions remove items
// and prepend attributed history, exactly like the real backend.
let serverQueue: BackendReviewQueueItem[]
let serverHistory: BackendReviewRecord[]

const queueDetectionItem: BackendReviewQueueItem = {
    id: 'det-1',
    item_type: 'detection',
    inspection_id: INSPECTIONS[0].id,
    site_id: INSPECTIONS[0].siteId,
    site_name: INSPECTIONS[0].siteName,
    media_id: relatedEvidence[0].id,
    media_filename: relatedEvidence[0].fileName,
    media_type: 'image',
    media_url: '/api/v1/media/x/download',
    field_label: 'Detected Object',
    proposed_value: 'forklift',
    title: 'Low-Confidence Object: forklift',
    description: 'Confidence 50.0% below auto-verification threshold',
    confidence_score: 0.5,
    original_payload: { class_name: 'forklift', zone: 'Zone B' },
    flagged_reason: 'Vision detection confidence score is low',
    created_at: '2026-12-01T09:05:00.000Z',
}

function WorkflowHarness() {
    const [page, setPage] = useState<'dashboard' | 'report' | 'review'>('dashboard')
    const [reportInspectionId, setReportInspectionId] = useState<string | null>(null)
    const [reviewTargetId, setReviewTargetId] = useState<string | undefined>(undefined)

    if (page === 'report') {
        return (
            <ReportViewer
                currentUser={admin}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                evidence={INSPECTION_EVIDENCE}
                correctiveActions={CORRECTIVE_ACTIONS}
                initialInspectionId={reportInspectionId}
                onOpenReviewQueue={detectionId => {
                    setReviewTargetId(detectionId)
                    setPage('review')
                }}
            />
        )
    }

    if (page === 'review') {
        return (
            <ReviewQueue
                currentUser={reviewer}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                setInspections={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                initialSelectedItemId={reviewTargetId}
            />
        )
    }

    return (
        <InspectionDashboard
            currentUser={admin}
            users={DEMO_USERS}
            inspections={INSPECTIONS}
            setInspections={vi.fn()}
            findings={INSPECTION_FINDINGS}
            setFindings={vi.fn()}
            evidence={INSPECTION_EVIDENCE}
            setEvidence={vi.fn()}
            correctiveActions={CORRECTIVE_ACTIONS}
            setCorrectiveActions={vi.fn()}
            onOpenReport={inspectionId => {
                setReportInspectionId(inspectionId)
                setPage('report')
            }}
        />
    )
}

beforeEach(() => {
    serverQueue = [queueDetectionItem]
    serverHistory = []

    apiMocks.getInspectionsApi.mockReset().mockResolvedValue(
        INSPECTIONS.map(item => ({
            id: item.id,
            site_id: item.siteId,
            site_name: item.siteName,
            status: 'completed',
            created_at: '2026-12-01T09:00:00.000Z',
        })),
    )
    apiMocks.getInspectionDetailApi.mockReset().mockResolvedValue({
        inspection: { id: INSPECTIONS[0].id, site_id: INSPECTIONS[0].siteId, site_name: INSPECTIONS[0].siteName, status: 'completed', created_at: '2026-12-01T09:00:00.000Z' },
        media: [
            {
                id: relatedEvidence[0].id,
                inspection_id: INSPECTIONS[0].id,
                type: 'image',
                path: 'uploads/site.jpg',
                filename: relatedEvidence[0].fileName,
            },
        ],
        detections: [
            {
                id: 'det-1',
                media_id: relatedEvidence[0].id,
                class_name: 'forklift',
                bbox: [1, 2, 3, 4],
                confidence: 0.5,
                zone: 'Zone B',
                frame_no: 12,
            },
        ],
        extractions: [],
        findings: [],
    })
    apiMocks.getDetectionReportApi.mockReset().mockResolvedValue(detectionReportFixture)
    apiMocks.fetchAnnotatedMediaBlobApi.mockReset().mockResolvedValue(new Blob(['img'], { type: 'image/jpeg' }))
    apiMocks.getReviewQueueApi.mockReset().mockImplementation(async () => [...serverQueue])
    apiMocks.getReviewHistoryApi.mockReset().mockImplementation(async () => [...serverHistory])
    apiMocks.submitReviewDecisionApi.mockReset().mockImplementation(
        async (itemId: string, action: string, notes?: string, correctedValue?: any) => {
            serverQueue = serverQueue.filter(item => item.id !== itemId)
            const record: BackendReviewRecord = {
                id: `rev-${itemId}`,
                item_type: 'detection',
                item_id: itemId,
                inspection_id: INSPECTIONS[0].id,
                original_value: { class_name: 'forklift' },
                corrected_value: correctedValue ?? null,
                action,
                reviewer_id: reviewer.id,
                reviewer_name: reviewer.name,
                reviewer_email: reviewer.email,
                reviewer_role: reviewer.role,
                reviewer_notes: notes ?? null,
                created_at: '2026-12-07T11:00:00.000Z',
            }
            serverHistory = [record, ...serverHistory]
            return record
        },
    )

    vi.spyOn(URL, 'createObjectURL').mockImplementation(() => 'blob:evidence')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
})

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
})

describe('6.13 site report + detection review workflow acceptance', () => {
    it('reviewer journey: chart -> report -> detection report -> review decision -> refreshed counts agree', async () => {
        render(<WorkflowHarness />)

        // 1. Dashboard chart point for a week with inspections
        const points = screen.getAllByTestId(/^trend-point-/)
        const activePoint = points.find(
            p => Number(p.dataset.created) > 0 && Boolean(p.dataset.week),
        )!
        const expected = INSPECTIONS.filter(
            i => weeklyBucketKey(i.createdAt) === activePoint.dataset.week,
        )
        expect(expected.length).toBeGreaterThan(0)
        fireEvent.click(activePoint)

        // 2. Open the report section preselected to the first inspection behind that chart point
        const target = expected[0]
        fireEvent.click(
            screen.getByRole('button', { name: `Open report for ${target.title}` }),
        )

        expect(
            await screen.findByRole('heading', { name: /Report Scope Summary/i }),
        ).toBeInTheDocument()
        expect(
            screen.getByRole('combobox', { name: /select inspection/i }),
        ).toHaveValue(target.id)
        expect(
            screen.queryByText('Emergency walkway partially obstructed'),
        ).not.toBeInTheDocument()

        // 3. Switch to the Detection Report tab for this inspection
        fireEvent.click(screen.getByRole('tab', { name: 'Detection Report' }))

        expect(
            await screen.findByRole('heading', { name: 'Detection Reports' }),
        ).toBeInTheDocument()
        fireEvent.click(await screen.findByRole('button', { name: /forklift/i }))

        expect(
            await screen.findByText(/Detected forklift at 50\.0% confidence/),
        ).toBeInTheDocument()
        expect(apiMocks.getDetectionReportApi).toHaveBeenCalledWith(target.id, 'det-1')
        expect(screen.getByText('WHP-001 Clause 4.2')).toBeInTheDocument()

        // 4. Hop straight from the detection report into the review queue,
        // with this detection preselected
        fireEvent.click(
            screen.getByRole('button', { name: 'Review this detection' }),
        )

        await waitFor(() => {
            expect(screen.getByTestId('proposed-value-box')).toHaveTextContent('forklift')
        })
        fireEvent.click(screen.getByRole('button', { name: /Correct/i }))
        fireEvent.change(screen.getByLabelText('Corrected Class Label'), {
            target: { value: 'safety_helmet' },
        })
        fireEvent.click(screen.getByRole('button', { name: /Save Correction/i }))

        await waitFor(() => {
            expect(apiMocks.submitReviewDecisionApi).toHaveBeenCalledWith(
                'det-1',
                'corrected',
                undefined,
                expect.objectContaining({ class_name: 'safety_helmet' }),
                'detection',
                INSPECTIONS[0].id,
                expect.anything(),
            )
        })

        // Server-truth queue is now empty and stays empty after a refresh (remount)
        await waitFor(() => {
            expect(screen.queryByTestId('proposed-value-box')).not.toBeInTheDocument()
        })
        cleanup()
        render(
            <ReviewQueue
                currentUser={reviewer}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                setInspections={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )
        await waitFor(() => {
            expect(screen.getByText('AI Verification Queue (0)')).toBeInTheDocument()
        })

        // Attributed history still shows the saved correction after refresh
        fireEvent.click(screen.getByRole('button', { name: /Attributed History/i }))
        expect(await screen.findByText('safety_helmet')).toBeInTheDocument()
        expect(screen.getAllByText(reviewer.name).length).toBeGreaterThan(0)
    })
})
