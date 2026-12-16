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

    it('shows upload to manager/reviewer but not employee, hides delete from all non-admins, and makes no mutation API calls', async () => {
        // Merged (harsh) guards in PolicyManagementPage:
        //   canUploadPolicies = admin, manager, reviewer, supervisor, super_admin
        //   isAdmin (delete button + delete handler) = admin only
        //   list visibility = company-scoped/active only, not role-gated,
        //   so every role sees the View Document action for a visible policy.
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const employee = DEMO_USERS.find((u) => u.role === 'employee')!
        const manager = DEMO_USERS.find((u) => u.role === 'manager')!
        const reviewer = DEMO_USERS.find((u) => u.role === 'reviewer')!
        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.endsWith('/api/v1/policies') || url.includes('/api/v1/policies?')) {
                return new Response(
                    JSON.stringify({ items: [policyRow], total: 1 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }
            if (url.endsWith('/api/v1/sites')) {
                return new Response(
                    JSON.stringify({ items: [{ id: 'site-1', name: 'Apex Central Hub' }], total: 1 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        // employee: no upload, no delete, but policyRow is visible (View Document present)
        {
            const { unmount } = render(<PolicyManagementPage currentUser={employee} />)
            expect(await screen.findByText('Uploaded Site Helmet Standard')).toBeInTheDocument()
            expect(screen.queryByRole('button', { name: /Upload New Policy/i })).not.toBeInTheDocument()
            expect(screen.getByRole('button', { name: /View Document/i })).toBeInTheDocument()
            expect(screen.queryByTitle(/delete/i)).not.toBeInTheDocument()
            unmount()
        }

        // manager + reviewer: upload present, delete still admin-only, view present
        for (const nonAdmin of [manager, reviewer]) {
            const { unmount } = render(<PolicyManagementPage currentUser={nonAdmin} />)
            expect(await screen.findByText('Uploaded Site Helmet Standard')).toBeInTheDocument()
            expect(screen.getByRole('button', { name: /Upload New Policy/i })).toBeInTheDocument()
            expect(screen.getByRole('button', { name: /View Document/i })).toBeInTheDocument()
            expect(screen.queryByTitle(/delete/i)).not.toBeInTheDocument()
            unmount()
        }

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

    // Merged (harsh) visibility is company-scoped, not uploader-based:
    // isPolicyVisible hides a policy only when it is inactive, or when both
    // the user and the policy carry a company_id and they differ. Role does
    // not gate list visibility. The API mapping preserves company_id.
    const companyAdmin = { ...admin, companyId: 'company-1' }
    const ownPolicy = { ...policyRow, id: 'pol-own', title: 'Admin Own Policy', company_id: 'company-1', status: 'active', chunks_count: 2 }
    const otherCompanyPolicy = { ...policyRow, id: 'pol-other', title: 'Other Admin Policy', company_id: 'company-2', status: 'active', chunks_count: 100 }
    const scopedItems = [ownPolicy, otherCompanyPolicy]
    const okFile = () => new Response(new Blob(['%PDF-1.4'], { type: 'application/pdf' }), { status: 200 })

    it('shows only policies for the current user company and hides other company policies', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const fetchSpy = mockPolicyFetch(okFile, scopedItems)

        render(<PolicyManagementPage currentUser={companyAdmin} />)

        expect(await screen.findByText('Admin Own Policy')).toBeInTheDocument()
        expect(screen.queryByText('Other Admin Policy')).not.toBeInTheDocument()

        const kpiCard = screen.getByText('Active Policy Documents').closest('div')?.parentElement
        expect(kpiCard).toHaveTextContent('1')
        const clausesCard = screen.getByText('Operating Clauses Indexed').closest('div')?.parentElement
        expect(clausesCard).toHaveTextContent('2')
        expect(clausesCard).not.toHaveTextContent('102')

        fireEvent.change(screen.getByPlaceholderText(/Search uploaded documents/i), {
            target: { value: 'Other Admin Policy' },
        })
        expect(screen.queryByText('Other Admin Policy')).not.toBeInTheDocument()
        expect(
            fetchSpy.mock.calls.some(([u]) => String(u).includes('/policies/pol-other')),
        ).toBe(false)
    })

    it('shows company-visible policy documents to manager, reviewer, and employee roles', async () => {
        // Merged component does not role-gate list visibility: a manager,
        // reviewer, or employee in the policy's company sees it (KPI = 1);
        // the other company's policy stays hidden for every role.
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        for (const roleName of ['manager', 'reviewer', 'employee'] as const) {
            const roleUser = DEMO_USERS.find((u) => u.role === roleName)!
            const { unmount } = render(
                <PolicyManagementPage currentUser={{ ...roleUser, companyId: 'company-1' }} />,
            )
            expect(await screen.findByText('Admin Own Policy')).toBeInTheDocument()
            expect(screen.queryByText('Other Admin Policy')).not.toBeInTheDocument()
            const kpiCard = screen.getByText('Active Policy Documents').closest('div')?.parentElement
            expect(kpiCard).toHaveTextContent('1')
            unmount()
        }
    })

    it('keeps the reader for a same-company user change and closes it when the effective user changes company', async () => {
        // Merged reader-close effect (PolicyManagementPage): closes only when
        // the selected policy is no longer visible to the effective user,
        // i.e. deps [selectedDocForView, currentUser.companyId] and
        // !isPolicyVisible(selected). A different admin in the same company
        // can still view it, so the reader stays open; switching to a user
        // from another company closes it with a permission-denied state.
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        mockPolicyFetch(okFile, scopedItems)

        const { rerender } = render(<PolicyManagementPage currentUser={companyAdmin} />)
        fireEvent.click((await screen.findAllByRole('button', { name: /View Document/i }))[0])
        expect(await screen.findByText(/Document Reference:/i)).toBeInTheDocument()

        // Another admin, same company: policy remains visible, reader stays open.
        rerender(
            <PolicyManagementPage
                currentUser={{ ...companyAdmin, id: 'other-admin-999', name: 'Other Admin' }}
            />,
        )
        expect(await screen.findByText(/Document Reference:/i)).toBeInTheDocument()

        // User from a different company: policy no longer visible, reader closes.
        rerender(
            <PolicyManagementPage
                currentUser={{ ...admin, id: 'other-company-user', companyId: 'company-2' }}
            />,
        )

        await waitFor(() => {
            expect(screen.queryByText(/Document Reference:/i)).not.toBeInTheDocument()
        })
        expect(
            await screen.findByText(/do not have permission to view this policy/i),
        ).toBeInTheDocument()
    })
})
