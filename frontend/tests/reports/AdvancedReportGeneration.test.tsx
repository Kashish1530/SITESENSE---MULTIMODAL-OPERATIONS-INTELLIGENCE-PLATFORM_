import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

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

describe('Advanced Report Generation Workflow', () => {
    const admin = DEMO_USERS.find(user => user.role === 'admin')!
    const manager = DEMO_USERS.find(user => user.id === 'USER-005')!

    it('renders all 5 report types, 3 formats, 5 scopes, and gates company aggregation for managers', () => {
        render(
            <ReportViewer
                currentUser={manager}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                evidence={INSPECTION_EVIDENCE}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )

        expect(screen.getByText('Comprehensive Inspection & Compliance Report')).toBeInTheDocument()
        expect(screen.getByText('Inspection Report', { selector: 'span' })).toBeInTheDocument()
        expect(screen.getByText('Detection & Evidence Report')).toBeInTheDocument()
        expect(screen.getByText('Compliance & Findings Report')).toBeInTheDocument()
        expect(screen.getByText('Data & Storage Manifest')).toBeInTheDocument()

        expect(screen.getByText('PDF Document')).toBeInTheDocument()
        expect(screen.getByText('Excel Workbook (.xlsx)')).toBeInTheDocument()
        expect(screen.getByText('Structured JSON')).toBeInTheDocument()

        const companyScopeBtn = screen.getByRole('button', { name: /Company Aggregation/i })
        expect(companyScopeBtn).toBeDisabled()
    })

    it('generates XLSX export in Site Aggregation scope without auto-downloading until Download is clicked', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.stubGlobal('URL', {
            ...URL,
            createObjectURL: vi.fn(() => 'blob:adv-url'),
            revokeObjectURL: vi.fn(),
        })

        let advPayload: any = null
        let downloadCalls = 0
        let generatedReports: any[] = []

        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()

            if (url.includes('/reports/generate-advanced') && method === 'POST') {
                advPayload = JSON.parse(String(init?.body || '{}'))
                const created = {
                    id: 'rep-adv-1111',
                    format: advPayload.format,
                    report_kind: advPayload.report_kind,
                    file_name: `adv_${advPayload.report_kind}.${advPayload.format}`,
                    file_size_bytes: 12288,
                    site_name: 'North Distribution Hub',
                    company_name: 'SiteSense Corp',
                    generated_by_name: admin.name,
                    created_at: '2026-12-17T10:00:00Z',
                    status: 'completed',
                    summary: 'Generated Excel report',
                }
                generatedReports = [created]
                return new Response(JSON.stringify(created), {
                    status: 201,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.includes('/reports/rep-adv-1111/download')) {
                downloadCalls += 1
                return new Response(new Blob(['xlsx-bytes']), { status: 200 })
            }

            if (url.includes('/reports') && !url.includes('/reports/rep-adv-1111') && !url.includes('/reports/preview') && !url.includes('/reports/generate') && method === 'GET') {
                return new Response(JSON.stringify({ items: generatedReports, total: generatedReports.length }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.includes('/sites') || url.includes('/companies')) {
                return new Response(JSON.stringify([]), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            return new Response(JSON.stringify({}), { status: 200 })
        })

        render(
            <ReportViewer
                currentUser={admin}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                evidence={INSPECTION_EVIDENCE}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )

        fireEvent.click(screen.getByRole('button', { name: /^Site Aggregation/i }))
        expect(screen.getByRole('heading', { name: /Report Scope Summary/i })).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /Data & Storage Manifest/i }))
        fireEvent.click(screen.getByRole('button', { name: /Excel Workbook/i }))
        fireEvent.click(screen.getByRole('button', { name: /Export Excel/i }))

        await waitFor(() => {
            expect(advPayload).not.toBeNull()
            expect(advPayload.report_kind).toBe('storage_manifest')
            expect(advPayload.format).toBe('xlsx')
            expect(advPayload.scope).toBe('site')
            expect(screen.getByRole('status')).toHaveTextContent(/Storage Manifest \(XLSX\)/i)
        })

        expect(downloadCalls).toBe(0)
        expect(await screen.findByText(/Ready:\s*adv_storage_manifest\.xlsx/i)).toBeInTheDocument()
        expect(await screen.findByText('Generated Excel report')).toBeInTheDocument()

        const downloadButtons = await screen.findAllByRole('button', { name: /^Download$/i })
        fireEvent.click(downloadButtons[0])
        await waitFor(() => {
            expect(downloadCalls).toBe(1)
        })
    })
})
