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
                                evidence_ids: ['aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'],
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
        expect(screen.getByText('PRM-2026-88')).toBeInTheDocument()
        expect(screen.getAllByText('PPE Helmet Mandatory').length).toBeGreaterThan(0)
        expect(screen.getByText('Full site visit summary loaded from backend.')).toBeInTheDocument()
        expect(screen.getByText('Pass rate: 85%')).toBeInTheDocument()

        fetchSpy.mockRestore()
        sessionStorage.clear()
    })
})