import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

import InspectionDetail from '../../src/components/inspections/InspectionDetail'
import { DEMO_USERS } from '../../src/data/users'
import {
    INSPECTIONS,
    INSPECTION_FINDINGS,
    INSPECTION_EVIDENCE,
    CORRECTIVE_ACTIONS,
} from '../../src/data/inspectionData'

afterEach(() => {
    cleanup()
})

describe('InspectionDetail', () => {
    const inspection = INSPECTIONS[0]

    const relatedFindings = INSPECTION_FINDINGS.filter(
        item => item.inspectionId === inspection.id,
    )

    const relatedEvidence = INSPECTION_EVIDENCE.filter(
        item => item.inspectionId === inspection.id,
    )

    const relatedActions = CORRECTIVE_ACTIONS.filter(
        item => item.inspectionId === inspection.id,
    )

    it('renders the inspection title, status and metadata', () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                onBack={vi.fn()}
            />,
        )

        expect(
            screen.getByRole('heading', {
                name: 'North Warehouse Safety Inspection',
            }),
        ).toBeInTheDocument()

        expect(
            screen.getByText('Completed', { selector: 'span' }),
        ).toBeInTheDocument()

        expect(
            screen.getByText(/North Warehouse\s*\/\s*Main Warehouse/, {
                selector: 'p',
            }),
        ).toBeInTheDocument()

        expect(
            screen.getByText('General Workplace Safety'),
        ).toBeInTheDocument()

        const inspector = DEMO_USERS.find(
            user => user.id === inspection.assignedToUserId,
        )

        expect(inspector).toBeDefined()
        expect(screen.getByText(inspector!.name)).toBeInTheDocument()
        expect(
            screen.getByText(/North Warehouse\s*\/\s*Main Warehouse/),
        ).toBeInTheDocument()
    })

    it('calculates Passed, Failed and Not Applicable counts from answers', () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                onBack={vi.fn()}
            />,
        )

        const passedCard = screen.getByText('Passed', { selector: 'p' }).parentElement
        const failedCard = screen.getByText('Failed', { selector: 'p' }).parentElement
        const notApplicableCard = screen.getByText('Not Applicable', { selector: 'p' }).parentElement

        expect(passedCard).toHaveTextContent('2')
        expect(failedCard).toHaveTextContent('1')
        expect(notApplicableCard).toHaveTextContent('0')
    })

    it('resolves checklist question text and displays answer comments', () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                onBack={vi.fn()}
            />,
        )

        expect(
            screen.getByText('Are walkways and emergency exits unobstructed?'),
        ).toBeInTheDocument()

        expect(
            screen.getByText('A pallet was partially blocking an emergency walkway.'),
        ).toBeInTheDocument()
    })

    it('renders linked evidence, findings and corrective actions', () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                onBack={vi.fn()}
            />,
        )

        expect(
            screen.getAllByText('blocked-emergency-walkway.jpg').length,
        ).toBeGreaterThan(0)

        expect(
            screen.getByText('Emergency walkway partially obstructed'),
        ).toBeInTheDocument()

        expect(
            screen.getByText('Clear the emergency walkway'),
        ).toBeInTheDocument()
    })

    it('calls onBack when the back button is clicked', () => {
        const onBack = vi.fn()

        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                onBack={onBack}
            />,
        )

        fireEvent.click(
            screen.getByRole('button', { name: /back to inspections/i }),
        )

        expect(onBack).toHaveBeenCalledTimes(1)
    })

    it('handles a missing template and unknown user references', () => {
        const incompleteInspection = {
            ...inspection,
            templateId: 'MISSING-TEMPLATE',
            assignedToUserId: 'MISSING-USER',
            assignedByUserId: 'MISSING-ASSIGNER',
            reviewerUserId: 'MISSING-REVIEWER',
            answers: [
                {
                    questionId: 'MISSING-QUESTION',
                    result: 'Passed' as const,
                    evidenceIds: [],
                },
            ],
        }

        render(
            <InspectionDetail
                inspection={incompleteInspection}
                users={DEMO_USERS}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
                onBack={vi.fn()}
            />,
        )

        expect(screen.getByText('Template unavailable')).toBeInTheDocument()
        expect(screen.getAllByText('Unknown user')).toHaveLength(3)
        expect(screen.getByText('Question details unavailable')).toBeInTheDocument()
        expect(
            screen.getByText('No findings are linked to this inspection.'),
        ).toBeInTheDocument()
    })

    it('displays original and annotated media side by side, detections, extracted fields, rule pass/fail, report, and 1-click finding-to-media linking', () => {
        const mediaId = relatedEvidence[0].id
        const mediaWithAnnotated = relatedEvidence.map((item, idx) =>
            idx === 0
                ? {
                      ...item,
                      previewUrl: 'data:image/jpeg;base64,orig',
                      annotatedPreviewUrl: 'data:image/jpeg;base64,annot',
                      isAnnotated: true,
                  }
                : item,
        )

        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={mediaWithAnnotated}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                detections={[
                    {
                        id: 'det-m63-1',
                        mediaId,
                        className: 'forklift',
                        bbox: [120, 80, 340, 290],
                        confidence: 0.94,
                        zone: 'Zone B',
                        frameNo: 421,
                    },
                ]}
                extractions={[
                    {
                        id: 'ext-m63-1',
                        mediaId,
                        fieldName: 'vendor_name',
                        value: 'Apex Logistics Ltd',
                        confidence: 0.96,
                        status: 'approved',
                    },
                ]}
                report={{
                    id: 'rep-m63-1',
                    inspectionId: inspection.id,
                    title: 'North Warehouse Compliance Report',
                    summary: 'Two checks passed, one walkway obstruction failure detected.',
                    passRate: 66.7,
                    status: 'completed',
                    fileUrl: '/api/v1/reports/rep-m63-1/download',
                    filePath: 'reports/north-warehouse.pdf',
                }}
                onBack={vi.fn()}
            />,
        )

        // Side-by-side Original vs Annotated media
        expect(screen.getAllByText('Original Media').length).toBeGreaterThan(0)
        expect(screen.getAllByText('Annotated Media').length).toBeGreaterThan(0)
        expect(
            screen.getByAltText(`Original Media - ${mediaWithAnnotated[0].fileName}`),
        ).toHaveAttribute('src', 'data:image/jpeg;base64,orig')
        expect(
            screen.getByAltText(`Annotated Media - ${mediaWithAnnotated[0].fileName}`),
        ).toHaveAttribute('src', 'data:image/jpeg;base64,annot')

        // Detections & Extractions
        expect(screen.getByText('forklift')).toBeInTheDocument()
        expect(screen.getByText('94.0%')).toBeInTheDocument()
        expect(screen.getByRole('columnheader', { name: 'Frame' })).toBeInTheDocument()
        expect(screen.getByText('421')).toBeInTheDocument()
        expect(screen.getByText('vendor_name')).toBeInTheDocument()
        expect(screen.getByText('Apex Logistics Ltd')).toBeInTheDocument()

        // Rule Pass/Fail results
        expect(screen.getAllByText('PASS').length).toBeGreaterThan(0)
        expect(screen.getAllByText('FAIL').length).toBeGreaterThan(0)

        // Generated Report
        expect(screen.getByText('North Warehouse Compliance Report')).toBeInTheDocument()
        expect(screen.getByText(/Two checks passed/i)).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /download pdf report/i })).toBeInTheDocument()

        // 1-click Finding -> specific evidencing media linking
        const linkButtons = screen.getAllByRole('button', {
            name: new RegExp(`View evidence: ${mediaWithAnnotated[0].fileName}`, 'i'),
        })
        fireEvent.click(linkButtons[0])

        const card = document.getElementById(`evidence-media-${mediaId}`)
        expect(card).toHaveAttribute('data-highlighted', 'true')
        expect(screen.getByRole('status')).toHaveTextContent(mediaWithAnnotated[0].fileName)
        // One click also opens the evidencing media itself in the lightbox
        expect(
            screen.getByRole('dialog', {
                name: `Enlarged preview of ${mediaWithAnnotated[0].fileName}`,
            }),
        ).toBeInTheDocument()
    })

    it('opens the per-detection report from the detections table and returns via Back', async () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                detections={[
                    {
                        id: 'det-report-1',
                        mediaId: relatedEvidence[0].id,
                        className: 'forklift',
                        bbox: [1, 2, 3, 4],
                        confidence: 0.5,
                        zone: 'Zone B',
                        frameNo: 12,
                    },
                ]}
                onBack={vi.fn()}
            />,
        )

        fireEvent.click(
            screen.getByRole('button', { name: 'View detection report for forklift' }),
        )

        expect(
            await screen.findByRole('heading', { name: 'Detection Reports' }),
        ).toBeInTheDocument()

        fireEvent.click(
            screen.getByRole('button', { name: /Back to inspection/i }),
        )
        expect(
            await screen.findByText('Detections Listed'),
        ).toBeInTheDocument()
    })

    it('renders video evidence with a video player in both comparison panes and the lightbox', () => {
        const videoEvidence = [
            {
                ...relatedEvidence[0],
                type: 'Video' as const,
                fileName: 'bay-walkthrough.mp4',
                mimeType: 'video/mp4',
                previewUrl: 'data:video/mp4;base64,origvid',
                annotatedPreviewUrl: 'data:video/mp4;base64,annotvid',
                isAnnotated: true,
            },
        ]

        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={videoEvidence}
                findings={[]}
                correctiveActions={[]}
                onBack={vi.fn()}
            />,
        )

        expect(
            screen.getByLabelText('Video: Original Media - bay-walkthrough.mp4'),
        ).toHaveAttribute('src', 'data:video/mp4;base64,origvid')
        expect(
            screen.getByLabelText('Video: Annotated Media - bay-walkthrough.mp4'),
        ).toHaveAttribute('src', 'data:video/mp4;base64,annotvid')

        fireEvent.click(screen.getAllByRole('button', { name: 'Inspect' })[0])
        expect(
            screen.getByLabelText('Video player for bay-walkthrough.mp4 (Original)'),
        ).toBeInTheDocument()
    })

    it('shows a helpful fallback instead of a black player when annotated video codec fails', () => {
        const videoEvidence = [
            {
                ...relatedEvidence[0],
                type: 'Video' as const,
                fileName: 'bay-walkthrough.mp4',
                mimeType: 'video/mp4',
                previewUrl: 'data:video/mp4;base64,origvid',
                annotatedPreviewUrl: 'data:video/mp4;base64,annotvid',
                isAnnotated: true,
            },
        ]

        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={videoEvidence}
                findings={[]}
                correctiveActions={[]}
                onBack={vi.fn()}
            />,
        )

        const annotatedVideo = screen.getByLabelText(
            'Video: Annotated Media - bay-walkthrough.mp4',
        )
        fireEvent.error(annotatedVideo)

        expect(
            screen.getByText('Video codec unsupported in browser player'),
        ).toBeInTheDocument()
        expect(
            screen.getByRole('link', { name: 'Download video file' }),
        ).toHaveAttribute('href', 'data:video/mp4;base64,annotvid')
    })

    it('renders PDF document evidence in an embedded preview and shows the annotated-missing state', () => {
        const docEvidence = [
            {
                ...relatedEvidence[0],
                type: 'Document' as const,
                fileName: 'permit.pdf',
                mimeType: 'application/pdf',
                previewUrl: 'data:application/pdf;base64,docbytes',
                annotatedPreviewUrl: undefined,
                isAnnotated: false,
            },
        ]

        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={docEvidence}
                findings={[]}
                correctiveActions={[]}
                onBack={vi.fn()}
            />,
        )

        expect(screen.getByTitle('Document preview of permit.pdf')).toHaveAttribute(
            'src',
            'data:application/pdf;base64,docbytes',
        )
        expect(screen.getByText('No annotated output generated yet')).toBeInTheDocument()
    })

    it('hydrates full inspection detail and report from backend APIs when given a UUID inspection', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const uuidInsp = {
            ...inspection,
            id: '11111111-2222-3333-4444-555555555555',
            evidenceIds: [],
            findingIds: [],
            answers: [],
        }

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            if (url.includes('/inspections/11111111-2222-3333-4444-555555555555')) {
                return new Response(
                    JSON.stringify({
                        inspection: { id: uuidInsp.id, pass_rate: 85.0, user_id: inspection.assignedToUserId },
                        media: [
                            {
                                id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
                                inspection_id: uuidInsp.id,
                                type: 'image',
                                path: 'uploads/bay_b.jpg',
                                filename: 'bay_b.jpg',
                                is_annotated: true,
                                annotated_path: 'uploads/annotated_bay_b.jpg',
                                created_at: new Date().toISOString(),
                            },
                        ],
                        detections: [
                            {
                                id: 'det-api-1',
                                media_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
                                class_name: 'safety_helmet',
                                bbox: [10, 20, 80, 90],
                                confidence: 0.91,
                                zone: 'Bay B',
                                frame_no: 137,
                            },
                        ],
                        extractions: [
                            {
                                id: 'ext-api-1',
                                media_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
                                field_name: 'permit_number',
                                value: 'PRM-2026-88',
                                confidence: 0.97,
                                status: 'approved',
                            },
                        ],
                        findings: [
                            {
                                id: 'find-api-1',
                                inspection_id: uuidInsp.id,
                                rule_id: 'rule-1',
                                rule_name: 'PPE Helmet Mandatory',
                                status: 'pass',
                                // No evidence_ids array — single media_id fallback must link the evidence
                                media_id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
                                reasoning: 'All detected workers wore helmets in Bay B.',
                                severity: 'high',
                            },
                        ],
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/reports?inspection_id=11111111-2222-3333-4444-555555555555')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: '99999999-8888-7777-6666-555555555555',
                                inspection_id: uuidInsp.id,
                                summary: 'Full site visit summary loaded from backend.',
                                pass_rate: 85.0,
                                status: 'completed',
                                file_path: 'reports/bay_b_report.pdf',
                                created_at: new Date().toISOString(),
                            },
                        ],
                        total: 1,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(new Blob(['img']), { status: 200 })
        })

        render(
            <InspectionDetail
                inspection={uuidInsp}
                users={DEMO_USERS}
                evidence={[]}
                findings={[]}
                correctiveActions={[]}
                onBack={vi.fn()}
            />,
        )

        expect(await screen.findByText('safety_helmet')).toBeInTheDocument()
        expect(screen.getByText('137')).toBeInTheDocument()
        expect(screen.getByText('PRM-2026-88')).toBeInTheDocument()
        // Finding linked via media_id fallback renders a View evidence button
        expect(
            screen.getAllByRole('button', { name: /View evidence: bay_b\.jpg/i }).length,
        ).toBeGreaterThan(0)
        expect(screen.getAllByText('PPE Helmet Mandatory').length).toBeGreaterThan(0)
        expect(screen.getByText('Full site visit summary loaded from backend.')).toBeInTheDocument()
        expect(screen.getByText('Pass rate: 85%')).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Run AI Detection/i })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /Complete Inspection/i })).not.toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Upload Evidence/i })).toBeInTheDocument()

        fetchSpy.mockRestore()
        sessionStorage.clear()
    })

    it('renders detection review statuses (Approved, Rejected, Needs Review) in the Detections Listed table', () => {
        render(
            <InspectionDetail
                inspection={inspection}
                users={DEMO_USERS}
                evidence={relatedEvidence}
                findings={relatedFindings}
                correctiveActions={relatedActions}
                detections={[
                    {
                        id: 'det-rev-1',
                        mediaId: relatedEvidence[0]?.id || 'ev-1',
                        className: 'person',
                        bbox: [0, 0, 10, 10],
                        confidence: 0.45,
                        reviewStatus: 'accepted',
                        reviewerName: 'Site Reviewer',
                    },
                    {
                        id: 'det-rev-2',
                        mediaId: relatedEvidence[0]?.id || 'ev-1',
                        className: 'obstacle',
                        bbox: [10, 10, 20, 20],
                        confidence: 0.42,
                        reviewStatus: 'rejected',
                        reviewerName: 'Site Reviewer',
                    },
                    {
                        id: 'det-rev-3',
                        mediaId: relatedEvidence[0]?.id || 'ev-1',
                        className: 'forklift',
                        bbox: [20, 20, 30, 30],
                        confidence: 0.51,
                    },
                ]}
                onBack={vi.fn()}
            />,
        )

        expect(screen.getByText('Approved')).toBeInTheDocument()
        expect(screen.getByText('Rejected')).toBeInTheDocument()
        expect(screen.getByText('Needs Review')).toBeInTheDocument()
        expect(screen.getAllByText('by Site Reviewer').length).toBe(2)
    })
})