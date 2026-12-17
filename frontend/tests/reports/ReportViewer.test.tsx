
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'

import ReportViewer from '../../src/components/reports/ReportViewer'
import { DEMO_USERS } from '../../src/data/users'
import {
    INSPECTIONS,
    INSPECTION_FINDINGS,
    INSPECTION_EVIDENCE,
    CORRECTIVE_ACTIONS,
} from '../../src/data/inspectionData'

beforeEach(() => {
    sessionStorage.clear()
    localStorage.clear()
})

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    sessionStorage.clear()
    localStorage.clear()
})

describe('ReportViewer', () => {
    const admin = DEMO_USERS.find(user => user.role === 'admin')!
    const supervisor = DEMO_USERS.find(user => user.id === 'USER-002')!
    const manager = DEMO_USERS.find(user => user.id === 'USER-005')!
    const employee = DEMO_USERS.find(user => user.role === 'employee')!

    const renderViewer = (
        currentUser = admin,
        evidence = INSPECTION_EVIDENCE,
    ) =>
        render(
            <ReportViewer
                currentUser={currentUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                evidence={evidence}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )

    it('allows an admin to view all inspection reports', () => {
        renderViewer(admin)

        expect(
            screen.queryByRole('heading', { name: 'Report Viewer' }),
        ).not.toBeInTheDocument()
        expect(
            screen.getByRole('button', { name: /Print \/ Save as PDF/i }),
        ).toBeInTheDocument()

        const selector = screen.getByRole('combobox', {
            name: /select inspection/i,
        })

        expect(within(selector).getAllByRole('option')).toHaveLength(
            INSPECTIONS.length,
        )
    })

    it('restricts supervisors to inspections at their own site', () => {
        renderViewer(supervisor)

        const selector = screen.getByRole('combobox', {
            name: /select inspection/i,
        })

        const options = within(selector).getAllByRole('option')

        expect(options.length).toBeGreaterThan(0)

        INSPECTIONS.filter(item => item.siteId === supervisor.siteId).forEach(
            inspection => {
                expect(
                    within(selector).getByRole('option', {
                        name: new RegExp(inspection.id),
                    }),
                ).toBeInTheDocument()
            },
        )

        INSPECTIONS.filter(item => item.siteId !== supervisor.siteId).forEach(
            inspection => {
                expect(
                    within(selector).queryByRole('option', {
                        name: new RegExp(inspection.id),
                    }),
                ).not.toBeInTheDocument()
            },
        )
    })

    it('restricts managers to their direct reports and themselves', () => {
        renderViewer(manager)

        const selector = screen.getByRole('combobox', {
            name: /select inspection/i,
        })

        const visibleInspections = INSPECTIONS.filter(inspection => {
            const assignedUser = DEMO_USERS.find(
                user => user.id === inspection.assignedToUserId,
            )

            return (
                inspection.assignedToUserId === manager.id ||
                assignedUser?.managerId === manager.id
            )
        })

        expect(within(selector).getAllByRole('option')).toHaveLength(
            visibleInspections.length,
        )

        INSPECTIONS.filter(
            inspection => !visibleInspections.includes(inspection),
        ).forEach(inspection => {
            expect(
                within(selector).queryByRole('option', {
                    name: new RegExp(inspection.id),
                }),
            ).not.toBeInTheDocument()
        })
    })

    it('shows no reports for employees', () => {
        renderViewer(employee)

        expect(
            screen.getByText('No reports available'),
        ).toBeInTheDocument()

        const selector = screen.getByRole('combobox', {
            name: /select inspection/i,
        })

        expect(within(selector).queryAllByRole('option')).toHaveLength(0)

        expect(
            screen.getByRole('button', {
                name: /print \/ save as pdf/i,
            }),
        ).toBeDisabled()
    })

    it('updates the report preview when another inspection is selected', () => {
        renderViewer(admin)

        expect(
            screen.getByRole('heading', {
                name: 'North Warehouse Safety Inspection',
            }),
        ).toBeInTheDocument()

        const selector = screen.getByRole('combobox', {
            name: /select inspection/i,
        })

        fireEvent.change(selector, {
            target: { value: INSPECTIONS[1].id },
        })

        expect(
            screen.getByRole('heading', {
                name: INSPECTIONS[1].title,
            }),
        ).toBeInTheDocument()
    })

    it('renders checklist, findings, corrective actions and evidence', () => {
        renderViewer(admin)

        expect(
            screen.getByRole('heading', { name: 'Checklist summary' }),
        ).toBeInTheDocument()

        expect(
            screen.getByText(/Are walkways and emergency exits unobstructed\?/),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('heading', { name: /Findings/ }),
        ).toBeInTheDocument()

        expect(
            screen.getByText('Emergency walkway partially obstructed'),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('heading', { name: /Corrective actions/ }),
        ).toBeInTheDocument()

        expect(
            screen.getByText('Clear the emergency walkway'),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('heading', { name: /Evidence/ }),
        ).toBeInTheDocument()

        expect(
            screen.getAllByText('blocked-emergency-walkway.jpg'),
        ).toHaveLength(2)
    })

    it('renders evidence under the finding it belongs to', () => {
        renderViewer(admin)

        const finding = screen
            .getByText('Emergency walkway partially obstructed')
            .closest('div.rounded-lg')

        expect(finding).not.toBeNull()

        expect(
            within(finding as HTMLElement).getByText(
                'Finding evidence (1)',
            ),
        ).toBeInTheDocument()

        expect(
            within(finding as HTMLElement).getByText(
                'blocked-emergency-walkway.jpg',
            ),
        ).toBeInTheDocument()
    })

    it('renders an Open preview link for finding evidence with a preview URL', () => {
        const evidence = INSPECTION_EVIDENCE.map(item =>
            item.id === 'EVD-001'
                ? { ...item, previewUrl: 'blob:test-evidence-preview' }
                : item,
        )

        renderViewer(admin, evidence)

        const finding = screen
            .getByText('Emergency walkway partially obstructed')
            .closest('div.rounded-lg')

        expect(finding).not.toBeNull()

        const previewLink = within(finding as HTMLElement).getByRole('link', {
            name: 'Open preview',
        })

        expect(previewLink).toHaveAttribute(
            'href',
            'blob:test-evidence-preview',
        )
        expect(previewLink).toHaveAttribute('target', '_blank')
        expect(previewLink).toHaveAttribute('rel', 'noreferrer')
    })

    it('shows metadata-only fallback when finding evidence has no preview URL', () => {
        const evidence = INSPECTION_EVIDENCE.map(item =>
            item.id === 'EVD-001'
                ? { ...item, previewUrl: undefined }
                : item,
        )

        renderViewer(admin, evidence)

        const finding = screen
            .getByText('Emergency walkway partially obstructed')
            .closest('div.rounded-lg')

        expect(finding).not.toBeNull()

        expect(
            within(finding as HTMLElement).getByText(
                'Metadata only · preview unavailable',
            ),
        ).toBeInTheDocument()

        expect(
            within(finding as HTMLElement).queryByRole('link', {
                name: 'Open preview',
            }),
        ).not.toBeInTheDocument()
    })

    it('does not attach evidence from another finding', () => {
        renderViewer(admin)

        const finding = screen
            .getByText('Emergency walkway partially obstructed')
            .closest('div.rounded-lg')

        expect(finding).not.toBeNull()

        expect(
            within(finding as HTMLElement).queryByText(
                'fire-extinguisher-tag.jpg',
            ),
        ).not.toBeInTheDocument()
    })

    it('calls window.print when Print / Save as PDF is clicked', () => {
        const printSpy = vi
            .spyOn(window, 'print')
            .mockImplementation(() => undefined)

        renderViewer(admin)

        fireEvent.click(
            screen.getByRole('button', {
                name: /print \/ save as pdf/i,
            }),
        )

        expect(printSpy).toHaveBeenCalledOnce()
    })

    it('shows an explicit authentication error instead of silently printing when Export PDF has no token', async () => {
        const printSpy = vi
            .spyOn(window, 'print')
            .mockImplementation(() => undefined)

        renderViewer(admin)

        fireEvent.click(
            screen.getByRole('button', { name: /^export pdf$/i }),
        )

        expect(
            await screen.findByText(/Authentication required to export the PDF report/i),
        ).toBeInTheDocument()
        expect(printSpy).not.toHaveBeenCalled()
    })

    it('renders video evidence with a player and documents with an open link', () => {
        const related = INSPECTION_EVIDENCE.filter(
            item => item.inspectionId === INSPECTIONS[0].id,
        )
        const videoEvidence = related.map((item, idx) =>
            idx === 0
                ? {
                      ...item,
                      type: 'Video' as const,
                      fileName: 'walkthrough.mp4',
                      mimeType: 'video/mp4',
                      previewUrl: 'data:video/mp4;base64,vid',
                  }
                : item,
        )

        renderViewer(admin, videoEvidence)

        expect(screen.getByLabelText('Video evidence: walkthrough.mp4')).toHaveAttribute(
            'src',
            'data:video/mp4;base64,vid',
        )
    })

    it('shows an explicit missing-preview state when no preview file is attached', () => {
        const related = INSPECTION_EVIDENCE.filter(
            item => item.inspectionId === INSPECTIONS[0].id,
        )
        const missingEvidence = related.map((item, idx) =>
            idx === 0 ? { ...item, previewUrl: undefined } : item,
        )

        renderViewer(admin, missingEvidence)

        expect(screen.getByText('Photo preview unavailable')).toBeInTheDocument()
        expect(
            screen.getByText('No preview file is attached to this evidence record.'),
        ).toBeInTheDocument()
    })

    it('switches to the Detection Report tab from the tab bar and from a finding button', async () => {
        renderViewer(admin)

        fireEvent.click(screen.getByRole('tab', { name: 'Detection Report' }))
        expect(
            await screen.findByRole('heading', { name: 'Detection Reports' }),
        ).toBeInTheDocument()

        fireEvent.click(screen.getByRole('tab', { name: 'Inspection Report' }))
        const findingButton = await screen.findByRole('button', {
            name: 'View detection reports',
        })
        fireEvent.click(findingButton)
        expect(
            await screen.findByRole('heading', { name: 'Detection Reports' }),
        ).toBeInTheDocument()
    })

    it('renders checklist outcome pie chart and findings-by-severity bar chart for the selected inspection', () => {
        renderViewer(admin)

        expect(
            screen.getByRole('heading', { name: 'Checklist outcomes' }),
        ).toBeInTheDocument()
        expect(
            screen.getByRole('heading', { name: 'Severity breakdown' }),
        ).toBeInTheDocument()
    })

    it('loads live inspection evidence images and exports backend PDF deliverable', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const inspUuid = '11111111-2222-3333-4444-555555555555'
        const mediaUuid = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        const reportUuid = '99999999-8888-7777-6666-555555555555'

        const liveInspection = {
            ...INSPECTIONS[0],
            id: inspUuid,
            title: 'Live Chemical Bay Inspection',
            answers: [],
            findingIds: [],
            evidenceIds: [],
        }

        const createObjectUrlSpy = vi.fn(() => 'blob:mock-url')
        const revokeObjectUrlSpy = vi.fn()
        vi.stubGlobal('URL', {
            ...URL,
            createObjectURL: createObjectUrlSpy,
            revokeObjectURL: revokeObjectUrlSpy,
        })

        let generateCalls = 0
        let downloadCalls = 0

        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()

            if (url.includes(`/inspections/${inspUuid}`) && method === 'GET') {
                return new Response(
                    JSON.stringify({
                        inspection: {
                            id: inspUuid,
                            site_id: 'SITE-001',
                            site_name: 'Chemical Bay Plant',
                            status: 'completed',
                            created_at: '2026-11-20T10:00:00Z',
                        },
                        media: [
                            {
                                id: mediaUuid,
                                inspection_id: inspUuid,
                                type: 'image',
                                path: 'inspections/1/spill.jpg',
                                filename: 'annotated_spill.jpg',
                                is_annotated: true,
                                annotated_path: 'inspections/1/annotated_spill.jpg',
                                created_at: '2026-11-20T10:00:00Z',
                            },
                        ],
                        findings: [
                            {
                                id: 'f-1',
                                inspection_id: inspUuid,
                                rule_id: 'r-1',
                                rule_name: 'Spill Kit Accessibility',
                                status: 'fail',
                                severity: 'high',
                                reasoning: 'Blocked by pallet',
                            },
                        ],
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }

            if (url.includes(`/media/${mediaUuid}/annotated`)) {
                return new Response(new Blob(['fake-jpg'], { type: 'image/jpeg' }), { status: 200 })
            }

            if (url.includes('/reports/generate') && method === 'POST') {
                generateCalls += 1
                return new Response(
                    JSON.stringify({
                        id: reportUuid,
                        inspection_id: inspUuid,
                        format: 'pdf',
                        file_path: 'media_storage/reports/report_test.pdf',
                        file_size_bytes: 24576,
                    }),
                    { status: 201, headers: { 'Content-Type': 'application/json' } },
                )
            }

            if (url.includes(`/reports/${reportUuid}/download`)) {
                downloadCalls += 1
                return new Response(new Blob(['%PDF-1.4\n'], { type: 'application/pdf' }), { status: 200 })
            }

            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(
            <ReportViewer
                currentUser={admin}
                users={DEMO_USERS}
                inspections={[liveInspection]}
                findings={[]}
                evidence={[]}
                correctiveActions={[]}
            />,
        )

        expect(await screen.findByText('annotated_spill.jpg')).toBeInTheDocument()
        expect(screen.getByText('Spill Kit Accessibility')).toBeInTheDocument()
        const evidenceImg = await screen.findByAltText('YOLO Annotated Inspection Frame')
        expect(evidenceImg).toHaveAttribute('src', 'blob:mock-url')

        fireEvent.click(screen.getByRole('button', { name: /^export pdf$/i }))

        await waitFor(() => {
            expect(generateCalls).toBe(1)
            expect(downloadCalls).toBe(1)
            expect(screen.getByRole('status')).toHaveTextContent(/exported pdf/i)
        })
    })

    it('filters inspections by user ID and submits user_id when generating a period report', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const targetInspectorId = INSPECTIONS[0].assignedToUserId
        const targetInspector = DEMO_USERS.find(u => u.id === targetInspectorId)!
        const targetInspectorUuid = 'eda9f6c2-d87a-48d4-9a56-4b7ca7ea48a7'
        const customUsers = DEMO_USERS.map(u =>
            u.id === targetInspectorId ? { ...u, id: targetInspectorUuid } : u,
        )
        const customInspections = INSPECTIONS.map(i =>
            i.assignedToUserId === targetInspectorId
                ? { ...i, assignedToUserId: targetInspectorUuid }
                : i,
        )
        const targetCount = customInspections.filter(
            i => i.assignedToUserId === targetInspectorUuid,
        ).length

        let capturedPeriodBody: any = null
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            if (url.includes('/sites')) {
                return new Response(JSON.stringify([{ id: 'site-1', name: 'KS Buildtech', type: 'warehouse' }]), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/reports/generate-period')) {
                capturedPeriodBody = JSON.parse(String(init?.body || '{}'))
                return new Response(
                    JSON.stringify({
                        id: 'per-rep-1',
                        format: 'pdf',
                        summary: 'User report',
                        metrics: { inspections: targetCount, inspector_name: targetInspector.name },
                    }),
                    { status: 201, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/reports/per-rep-1/download')) {
                return new Response('%PDF-1.4', { status: 200, headers: { 'Content-Type': 'application/pdf' } })
            }
            return new Response(JSON.stringify({}), { status: 200, headers: { 'Content-Type': 'application/json' } })
        })

        render(
            <ReportViewer
                currentUser={admin}
                users={customUsers}
                inspections={customInspections}
                findings={INSPECTION_FINDINGS}
                evidence={INSPECTION_EVIDENCE}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )

        const filterInput = screen.getByLabelText(/Filter reports/i)
        fireEvent.change(filterInput, { target: { value: targetInspectorUuid } })

        const selector = screen.getByRole('combobox', { name: /select inspection/i })
        expect(within(selector).getAllByRole('option')).toHaveLength(targetCount)

        fireEvent.click(screen.getByRole('button', { name: /Generate & Download PDF/i }))
        await waitFor(() => {
            expect(capturedPeriodBody).not.toBeNull()
            expect(capturedPeriodBody.user_id).toBe(targetInspectorUuid)
            expect(capturedPeriodBody.period).toBe('7d')
        })
    })
})
