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

    it('hides upload and delete actions from employees and makes no mutation API calls', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const employee = { ...DEMO_USERS.find((u) => u.role === 'employee')!, siteId: 'site-1', siteIds: undefined }

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'pol-1111',
                                title: 'Uploaded Site Helmet Standard',
                                version: '1.0',
                                source_file: 'uploaded_helmet.pdf',
                                effective_date: '2026-12-01',
                                chunks_count: 5,
                                site_id: 'site-1',
                            },
                        ],
                        total: 1,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.endsWith('/api/v1/sites')) {
                return new Response(
                    JSON.stringify({ items: [{ id: 'site-1', name: 'Apex Central Hub' }], total: 1 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<PolicyManagementPage currentUser={employee} />)

        expect(await screen.findByText('Uploaded Site Helmet Standard')).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /Upload New Policy/i })).not.toBeInTheDocument()
        expect(screen.queryByTitle(/delete/i)).not.toBeInTheDocument()
        const mutationCalls = fetchSpy.mock.calls.filter(([, opts]) =>
            ['POST', 'PUT', 'PATCH', 'DELETE'].includes((opts?.method || 'GET').toUpperCase()),
        )
        expect(mutationCalls).toHaveLength(0)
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

    const policyRow = {
        id: 'pol-1111',
        title: 'Uploaded Site Helmet Standard',
        version: '1.0',
        status: 'active',
        source_file: 'uploaded_helmet.pdf',
        effective_date: '2026-12-01',
        description: 'Uploaded from frontend',
        chunks_count: 5,
        site_id: 'site-1',
        file_path: 'policies/site-1/uploaded_helmet.pdf',
    }

    function mockPolicyFetch(fileHandler: () => Response | Promise<Response>, items: any[] = [policyRow]) {
        return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()
            if (url.includes(`/policies/${items[0]?.id}/file`) && method === 'GET') {
                return fileHandler()
            }
            if (url.includes('/document')) {
                return new Response(
                    JSON.stringify({
                        sections: [{ heading: 'Helmet Rule', page: 3, text: 'Wear a helmet at all times.' }],
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(JSON.stringify({ items, total: items.length }), {
                    status: 200, headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.endsWith('/api/v1/sites')) {
                return new Response(
                    JSON.stringify({ items: [{ id: 'site-1', name: 'Apex Central Hub', region: 'Central' }], total: 1 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })
    }

    it('downloads the real policy file via the authenticated file endpoint and cleans up the object URL', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const fetchSpy = mockPolicyFetch(
            () => new Response(new Blob(['%PDF-1.4 fake'], { type: 'application/pdf' }), { status: 200 }),
        )
        const createUrlSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-download')
        const revokeUrlSpy = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        render(<PolicyManagementPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /View Document/i }))

        const downloadBtn = await screen.findByTitle('Download Document')
        fireEvent.click(downloadBtn)

        await waitFor(() => {
            const fileCalls = fetchSpy.mock.calls.filter(([u]) => String(u).includes('/policies/pol-1111/file'))
            expect(fileCalls.length).toBeGreaterThan(0)
            const [, init] = fileCalls[fileCalls.length - 1] as any
            expect(init?.headers?.Authorization).toBe('Bearer mock-jwt-token')
        })
        await waitFor(() => expect(createUrlSpy).toHaveBeenCalled())
        expect(createUrlSpy.mock.calls.some(([b]) => b instanceof Blob)).toBe(true)
        await waitFor(() => expect(revokeUrlSpy).toHaveBeenCalledWith('blob:mock-download'))
    })

    it('shows a permission error and triggers no download on 403', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(
            () => new Response(JSON.stringify({ detail: 'Forbidden' }), { status: 403, headers: { 'Content-Type': 'application/json' } }),
        )
        const createUrlSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-download')

        render(<PolicyManagementPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /View Document/i }))
        fireEvent.click(await screen.findByTitle('Download Document'))

        expect(
            await screen.findByText(/Download not permitted for this policy site or your role\./i),
        ).toBeInTheDocument()
        expect(createUrlSpy).not.toHaveBeenCalled()
    })

    it('shows a missing-file error and triggers no download on 404', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(
            () => new Response(JSON.stringify({ detail: 'Not found' }), { status: 404, headers: { 'Content-Type': 'application/json' } }),
        )
        const createUrlSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-download')

        render(<PolicyManagementPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /View Document/i }))
        fireEvent.click(await screen.findByTitle('Download Document'))

        expect(
            await screen.findByText(/Policy file is missing and could not be downloaded\./i),
        ).toBeInTheDocument()
        expect(createUrlSpy).not.toHaveBeenCalled()
    })

    it('shows a download error and triggers no download on network failure', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(() => Promise.reject(new Error('Network connection interrupted')))
        const createUrlSpy = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-download')

        render(<PolicyManagementPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /View Document/i }))
        fireEvent.click(await screen.findByTitle('Download Document'))

        expect(await screen.findByText(/Network connection interrupted/i)).toBeInTheDocument()
        expect(createUrlSpy).not.toHaveBeenCalled()
    })

    it('disables Download for users without PDF permission', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const fetchSpy = mockPolicyFetch(
            () => new Response(new Blob(['%PDF-1.4'], { type: 'application/pdf' }), { status: 200 }),
        )
        const employee = { ...DEMO_USERS.find((u) => u.role === 'employee')!, siteId: 'site-1', siteIds: undefined }

        render(<PolicyManagementPage currentUser={employee} />)
        fireEvent.click(await screen.findByRole('button', { name: /View Document/i }))

        const downloadBtn = await screen.findByTitle('Download is not permitted for your role')
        expect(downloadBtn).toBeDisabled()
        expect(
            fetchSpy.mock.calls.some(([u]) => String(u).includes('/policies/pol-1111/file')),
        ).toBe(false)
    })

    it('uses only persisted metrics: zero chunks contribute zero, active KPI reflects status, missing dates show Not recorded', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(
            () => new Response(new Blob(['%PDF-1.4'], { type: 'application/pdf' }), { status: 200 }),
            [
                { ...policyRow, id: 'pol-zero', title: 'Zero Chunk Policy', status: 'active', chunks_count: 0, effective_date: null },
                { ...policyRow, id: 'pol-active', title: 'Five Chunk Policy', status: 'active', chunks_count: 5 },
                { ...policyRow, id: 'pol-archived', title: 'Archived Policy', status: 'archived', chunks_count: 7 },
            ],
        )

        render(<PolicyManagementPage currentUser={admin} />)
        expect(await screen.findByText('Zero Chunk Policy')).toBeInTheDocument()

        // Clauses total is the real sum 0 + 5 + 7 = 12 (no fabricated +8 for the zero-chunk policy)
        const clausesCard = screen.getByText('Operating Clauses Indexed').closest('div')?.parentElement
        expect(clausesCard).toHaveTextContent('12')

        // KPI counts only status=active rows (2 of 3)
        const kpiCard = screen.getByText('Active Policy Documents').closest('div')?.parentElement
        expect(kpiCard).toHaveTextContent('2')
        expect(kpiCard).toHaveTextContent('Active')

        // No fabricated page estimates; unknown values render as —
        expect(screen.queryByText(/~20 Pages/i)).not.toBeInTheDocument()
        expect(screen.getAllByText('—').length).toBeGreaterThan(0)
        expect(screen.getAllByText(/Not recorded/i).length).toBeGreaterThan(0)
        expect(screen.queryByText(/Standard Effective/i)).not.toBeInTheDocument()
    })

    const siteOnePolicy = { ...policyRow, id: 'pol-s1', title: 'Site One Policy', site_id: 'site-1', status: 'active', chunks_count: 2 }
    const siteTwoPolicy = { ...policyRow, id: 'pol-s2', title: 'Site Two Policy', site_id: 'site-2', status: 'active', chunks_count: 100 }
    const enterprisePolicy = { ...policyRow, id: 'pol-ent', title: 'Enterprise Policy', site_id: null, status: 'active', chunks_count: 3, effective_date: null }
    const scopedItems = [siteOnePolicy, siteTwoPolicy, enterprisePolicy]
    const employeeBase = DEMO_USERS.find((u) => u.role === 'employee')!
    const okFile = () => new Response(new Blob(['%PDF-1.4'], { type: 'application/pdf' }), { status: 200 })

    it('limits an employee to their permitted site plus enterprise policies, including KPIs and search', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const fetchSpy = mockPolicyFetch(okFile, scopedItems)

        render(
            <PolicyManagementPage
                currentUser={{ ...employeeBase, siteId: 'site-1', siteIds: undefined }}
            />,
        )

        expect(await screen.findByText('Site One Policy')).toBeInTheDocument()
        expect(screen.getByText('Enterprise Policy')).toBeInTheDocument()
        expect(screen.queryByText('Site Two Policy')).not.toBeInTheDocument()

        // KPIs exclude the unauthorized site's policy (active 2 of 3, clauses 2+3=5 not 105)
        const kpiCard = screen.getByText('Active Policy Documents').closest('div')?.parentElement
        expect(kpiCard).toHaveTextContent('2')
        const clausesCard = screen.getByText('Operating Clauses Indexed').closest('div')?.parentElement
        expect(clausesCard).toHaveTextContent('5')
        expect(clausesCard).not.toHaveTextContent('105')

        // Search cannot reintroduce the unauthorized policy
        fireEvent.change(screen.getByPlaceholderText(/Search uploaded documents/i), {
            target: { value: 'Site Two Policy' },
        })
        expect(screen.queryByText('Site Two Policy')).not.toBeInTheDocument()

        // No detail/file request was ever made for the unauthorized policy
        expect(
            fetchSpy.mock.calls.some(([u]) => String(u).includes('/policies/pol-s2')),
        ).toBe(false)
    })

    it('shows all assigned sites for an employee with multiple siteIds', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        render(
            <PolicyManagementPage
                currentUser={{ ...employeeBase, siteId: 'site-1', siteIds: ['site-1', 'site-2'] }}
            />,
        )

        expect(await screen.findByText('Site One Policy')).toBeInTheDocument()
        expect(screen.getByText('Site Two Policy')).toBeInTheDocument()
        expect(screen.getByText('Enterprise Policy')).toBeInTheDocument()
    })

    it('shows only enterprise policies when siteIds is explicitly empty (no siteId fallback)', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        render(
            <PolicyManagementPage
                currentUser={{ ...employeeBase, siteId: 'site-1', siteIds: [] }}
            />,
        )

        expect(await screen.findByText('Enterprise Policy')).toBeInTheDocument()
        expect(screen.queryByText('Site One Policy')).not.toBeInTheDocument()
        expect(screen.queryByText('Site Two Policy')).not.toBeInTheDocument()
    })

    it('keeps admin and manager visibility unrestricted', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        const { rerender } = render(<PolicyManagementPage currentUser={admin} />)
        expect(await screen.findByText('Site Two Policy')).toBeInTheDocument()

        const manager = DEMO_USERS.find((u) => u.role === 'manager')!
        rerender(<PolicyManagementPage currentUser={manager} />)
        await waitFor(() => {
            expect(screen.getByText('Site One Policy')).toBeInTheDocument()
            expect(screen.getByText('Enterprise Policy')).toBeInTheDocument()
        })
    })

    it('closes the reader when the effective user loses permission for the open policy', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        const { rerender } = render(
            <PolicyManagementPage
                currentUser={{ ...employeeBase, siteId: 'site-1', siteIds: undefined }}
            />,
        )
        fireEvent.click((await screen.findAllByRole('button', { name: /View Document/i }))[0])
        expect(await screen.findByText(/Document Reference:/i)).toBeInTheDocument()

        rerender(
            <PolicyManagementPage
                currentUser={{ ...employeeBase, siteId: null, siteIds: [] }}
            />,
        )

        await waitFor(() => {
            expect(screen.queryByText(/Document Reference:/i)).not.toBeInTheDocument()
        })
        expect(
            await screen.findByText(/do not have permission to view this policy/i),
        ).toBeInTheDocument()
    })

    it('blocks upload to an unpermitted site without calling the upload API, and allows permitted uploads', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const reviewer = {
            ...DEMO_USERS.find((u) => u.role === 'reviewer')!,
            siteId: 'site-1',
            siteIds: ['site-1'],
        }
        const uploadCalls: string[] = []
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()
            if (url.endsWith('/api/v1/policies/upload') && method === 'POST') {
                uploadCalls.push(url)
                return new Response(
                    JSON.stringify({ policy_id: 'pol-new', chunks_created: 4, pages_extracted: 2 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(JSON.stringify({ items: [], total: 0 }), {
                    status: 200, headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.endsWith('/api/v1/sites')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            { id: 'site-1', name: 'Apex Central Hub' },
                            { id: 'site-2', name: 'South Warehouse' },
                        ],
                        total: 2,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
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

        const { container } = render(<PolicyManagementPage currentUser={reviewer} />)
        fireEvent.click(await screen.findByRole('button', { name: /Upload New Policy/i }))

        // The upload modal's site select is the last select offering site-2
        // (the library filter select also lists it).
        const siteSelectCandidates = Array.from(container.querySelectorAll('select')).filter(s =>
            Array.from(s.options).some(o => o.value === 'site-2'),
        )
        const siteSelect = siteSelectCandidates[siteSelectCandidates.length - 1] as HTMLSelectElement
        expect(siteSelect).toBeTruthy()
        fireEvent.change(siteSelect, { target: { value: 'site-2' } })
        const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
        fireEvent.change(fileInput, {
            target: { files: [new File(['%PDF-1.4'], 'blocked.pdf', { type: 'application/pdf' })] },
        })
        fireEvent.change(screen.getByPlaceholderText(/Warehouse Operations/i), {
            target: { value: 'Blocked Policy' },
        })
        fireEvent.click(screen.getByRole('button', { name: /Ingest Policy Document/i }))

        expect(
            await screen.findByText(/do not have permission to upload policies to the selected site/i),
        ).toBeInTheDocument()
        expect(uploadCalls).toHaveLength(0)

        // Permitted site upload continues to work
        fireEvent.change(siteSelect, { target: { value: 'site-1' } })
        fireEvent.click(screen.getByRole('button', { name: /Ingest Policy Document/i }))
        expect(await screen.findByText(/Successfully indexed/i)).toBeInTheDocument()
        expect(uploadCalls).toHaveLength(1)
    })
})
