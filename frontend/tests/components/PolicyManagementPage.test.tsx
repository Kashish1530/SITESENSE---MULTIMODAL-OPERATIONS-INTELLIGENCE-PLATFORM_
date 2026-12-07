import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import PolicyManagementPage from '../../src/components/policies/PolicyManagementPage'
import { DEMO_USERS } from '../../src/data/users'

const admin = DEMO_USERS.find((u) => u.role === 'admin')!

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

describe('PolicyManagementPage persistence & admin deletion', () => {
    it('shows 0 policies when DB has none and deletes permanently via API without resurrecting mock defaults', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')

        let policiesDb = [
            {
                id: 'pol-1111',
                title: 'Uploaded Site Helmet Standard',
                version: '1.0',
                source_file: 'uploaded_helmet.pdf',
                effective_date: '2026-12-01',
                description: 'Uploaded from frontend',
                chunks_count: 5,
                site_id: 'site-1',
                file_path: 'policies/site-1/uploaded_helmet.pdf',
            },
        ]

        const sitesDb = [
            {
                id: 'site-1',
                name: 'Apex Central Hub',
                region: 'Central',
            },
        ]

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()

            if (url.includes('/api/v1/policies/pol-1111') && method === 'DELETE') {
                policiesDb = []
                return new Response(JSON.stringify({ success: true, deleted_id: 'pol-1111' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(JSON.stringify({ items: policiesDb, total: policiesDb.length }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.endsWith('/api/v1/sites')) {
                return new Response(JSON.stringify({ items: sitesDb, total: sitesDb.length }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<PolicyManagementPage currentUser={admin} />)

        expect(await screen.findByText('Uploaded Site Helmet Standard')).toBeInTheDocument()
        expect(screen.queryByText('Occupational Health, Safety & Storage Handbook')).not.toBeInTheDocument()

        const deleteTrigger = screen.getByTitle(/delete/i)
        fireEvent.click(deleteTrigger)

        const confirmBtn = await screen.findByRole('button', { name: /confirm & delete/i })
        fireEvent.click(confirmBtn)

        await waitFor(() => {
            expect(
                fetchSpy.mock.calls.some(
                    ([u, opts]) =>
                        String(u).includes('/api/v1/policies/pol-1111') &&
                        (opts?.method || 'GET').toUpperCase() === 'DELETE'
                )
            ).toBe(true)
        })

        await waitFor(() => {
            expect(screen.queryByText('Uploaded Site Helmet Standard')).not.toBeInTheDocument()
        })

        // Never resurrect hardcoded mock fallback policies after refresh
        fireEvent.click(screen.getByRole('button', { name: /refresh/i }))
        await waitFor(() => {
            expect(screen.queryByText('Warehouse Safety & Daily Operations Handbook')).not.toBeInTheDocument()
            expect(screen.queryByText('Hazardous Materials Storage & Chemical Protocols')).not.toBeInTheDocument()
        })
    })

    it('uploads and indexes multiple PDF policy files in a single batch submission', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        let policiesDb: any[] = []

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()

            if (url.endsWith('/api/v1/policies/upload') && method === 'POST') {
                const body = init?.body as FormData
                const uploadedFiles = body.getAll('files') as File[]
                const titles = JSON.parse(String(body.get('titles_json') || '[]'))

                const uploaded = uploadedFiles.map((f, idx) => {
                    const item = {
                        policy_id: `pol-batch-${idx + 1}`,
                        title: titles[idx] || f.name.replace('.pdf', ''),
                        filename: f.name,
                        pages_extracted: 4 + idx,
                        chunks_created: 6 + idx,
                    }
                    policiesDb.push({
                        id: item.policy_id,
                        title: item.title,
                        version: '1.0',
                        source_file: f.name,
                        effective_date: '2026-12-04',
                        chunks_count: item.chunks_created,
                        site_id: 'site-1',
                    })
                    return item
                })

                return new Response(
                    JSON.stringify({
                        uploaded,
                        failed: [],
                        total_uploaded: uploaded.length,
                        total_failed: 0,
                        message: `Uploaded ${uploaded.length} policy document(s) successfully.`,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }

            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(JSON.stringify({ items: policiesDb, total: policiesDb.length }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.endsWith('/api/v1/sites')) {
                return new Response(
                    JSON.stringify({ items: [{ id: 'site-1', name: 'Apex Central Hub', region: 'Central' }], total: 1 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }

            return new Response(JSON.stringify({}), { status: 404 })
        })

        if (!URL.createObjectURL) {
            Object.defineProperty(URL, 'createObjectURL', {
                writable: true,
                value: vi.fn(() => 'blob:mock-url'),
            })
        }

        render(<PolicyManagementPage currentUser={admin} />)

        fireEvent.click(await screen.findByRole('button', { name: /upload new policy/i }))

        const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement
        expect(fileInput).toHaveAttribute('multiple')

        const pdf1 = new File(['%PDF-1.4\nSafety 1'], 'ppe_mandate.pdf', { type: 'application/pdf' })
        const pdf2 = new File(['%PDF-1.4\nSafety 2'], 'fire_egress_sop.pdf', { type: 'application/pdf' })

        fireEvent.change(fileInput, { target: { files: [pdf1, pdf2] } })

        expect(await screen.findByText(/2 PDF file\(s\) selected/i)).toBeInTheDocument()
        const submitBtn = screen.getByRole('button', { name: /Ingest 2 Policy Documents/i })
        fireEvent.click(submitBtn)

        await waitFor(() => {
            expect(
                fetchSpy.mock.calls.some(
                    ([u, opts]) =>
                        String(u).endsWith('/api/v1/policies/upload') &&
                        (opts?.method || 'GET').toUpperCase() === 'POST'
                )
            ).toBe(true)
        })

        expect(await screen.findByText('ppe mandate')).toBeInTheDocument()
        expect(screen.getByText('fire egress sop')).toBeInTheDocument()
    })
})
