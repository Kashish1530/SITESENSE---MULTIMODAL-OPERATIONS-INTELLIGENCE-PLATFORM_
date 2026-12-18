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

describe('ReportViewer (Download-Only Reporting Interface)', () => {
    const admin = DEMO_USERS.find(user => user.role === 'admin')!
    const supervisor = DEMO_USERS.find(user => user.id === 'USER-002')!
    const manager = DEMO_USERS.find(user => user.id === 'USER-005')!
    const reviewer = DEMO_USERS.find(user => user.role === 'reviewer')!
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

    it('allows an admin to scope all inspections and never renders per-user inspection report inline', () => {
        renderViewer(admin)

        expect(
            screen.queryByRole('heading', { name: 'Report Viewer' }),
        ).not.toBeInTheDocument()
        expect(
            screen.getByRole('button', { name: /^export pdf$/i }),
        ).toBeEnabled()

        // Inline inspection report sections must not be displayed on the page
        expect(
            screen.queryByRole('heading', { name: 'Checklist summary' }),
        ).not.toBeInTheDocument()
        expect(
            screen.queryByText('Emergency walkway partially obstructed'),
        ).not.toBeInTheDocument()
        expect(
            screen.queryByRole('button', { name: /collapse live preview/i }),
        ).not.toBeInTheDocument()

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

    it('shows no reports for employees and disables generation', () => {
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
                name: /^export pdf$/i,
            }),
        ).toBeDisabled()
    })

    it('shows an explicit authentication error when Export PDF has no token', async () => {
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

    it('switches to the Detection Report tab from the tab bar', async () => {
        renderViewer(admin)

        fireEvent.click(screen.getByRole('tab', { name: 'Detection Report' }))
        expect(
            await screen.findByRole('heading', { name: 'Detection Reports' }),
        ).toBeInTheDocument()
    })

    it('generates backend PDF report without auto-downloading until Admin clicks Download', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const inspUuid = '11111111-2222-3333-4444-555555555555'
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
                        media: [],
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

            if (url.includes('/reports/generate-advanced') && method === 'POST') {
                generateCalls += 1
                return new Response(
                    JSON.stringify({
                        id: reportUuid,
                        inspection_id: inspUuid,
                        format: 'pdf',
                        file_name: 'report_test.pdf',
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

            if (url.includes('/reports?') && method === 'GET') {
                return new Response(JSON.stringify({ items: [], total: 0 }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            return new Response(JSON.stringify({}), { status: 200, headers: { 'Content-Type': 'application/json' } })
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

        // Detailed live findings must not appear inline in the reporting UI
        expect(screen.queryByText('Spill Kit Accessibility')).not.toBeInTheDocument()

        expect(screen.queryByRole('status')).not.toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: /^export pdf$/i }))

        await waitFor(() => {
            expect(generateCalls).toBe(1)
            expect(screen.getByRole('status')).toHaveTextContent(/ready for download|click download/i)
        })

        expect(downloadCalls).toBe(0)
        expect(await screen.findByText(/Ready:\s*report_test\.pdf/i)).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /^Download$/i }))

        await waitFor(() => {
            expect(downloadCalls).toBe(1)
        })
    })

    it('restricts persisted history download buttons to Admin, Manager, and Reviewer only', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            if (url.includes('/reports?')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'hist-rep-1',
                                format: 'pdf',
                                report_kind: 'comprehensive',
                                file_name: 'site_compliance.pdf',
                                file_size_bytes: 4096,
                                site_name: 'North Hub',
                                status: 'completed',
                                summary: 'Persisted compliance deliverable',
                                created_at: '2026-12-17T10:00:00Z',
                            },
                        ],
                        total: 1,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } })
        })

        renderViewer(employee)

        expect(await screen.findByText('Persisted compliance deliverable')).toBeInTheDocument()
        expect(screen.getByText('Restricted')).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /^Download$/i })).not.toBeInTheDocument()

        cleanup()
        renderViewer(reviewer)
        expect(await screen.findByText('Persisted compliance deliverable')).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /^Download$/i })).toBeInTheDocument()
    })

    it('filters inspections by user ID in More Filters and submits user_id when exporting without inline display', async () => {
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

        let capturedPayload: any = null
        let downloadCalls = 0
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            if (url.includes('/sites')) {
                return new Response(JSON.stringify([{ id: 'site-1', name: 'KS Buildtech', type: 'warehouse' }]), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/reports/generate-advanced')) {
                capturedPayload = JSON.parse(String(init?.body || '{}'))
                return new Response(
                    JSON.stringify({
                        id: 'adv-rep-user-1',
                        format: 'pdf',
                        report_kind: 'comprehensive',
                        file_name: 'adv_user_report.pdf',
                        summary: 'User report secret inline text',
                        metrics: { inspections: targetCount, inspector_name: targetInspector.name },
                    }),
                    { status: 201, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/reports/adv-rep-user-1/download')) {
                downloadCalls += 1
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

        fireEvent.click(screen.getByRole('button', { name: /More Filters/i }))
        const filterInput = screen.getByLabelText(/Filter reports/i)
        fireEvent.change(filterInput, { target: { value: targetInspectorUuid } })

        const selector = screen.getByRole('combobox', { name: /select inspection/i })
        expect(within(selector).getAllByRole('option')).toHaveLength(targetCount)

        fireEvent.click(screen.getByRole('button', { name: /^export pdf$/i }))
        await waitFor(() => {
            expect(capturedPayload).not.toBeNull()
            expect(capturedPayload.user_id).toBe(targetInspectorUuid)
            expect(capturedPayload.include_appendix).toBe(false)
        })

        expect(downloadCalls).toBe(0)
        expect(screen.queryByText('User report secret inline text')).not.toBeInTheDocument()
        expect(await screen.findByText(/Ready:\s*adv_user_report\.pdf/i)).toBeInTheDocument()
    })
})
