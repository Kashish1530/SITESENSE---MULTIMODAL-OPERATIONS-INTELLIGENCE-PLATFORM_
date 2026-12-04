import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import ChatPage from '../../src/components/chat/ChatPage'
import { DEMO_USERS } from '../../src/data/users'

const admin = DEMO_USERS.find(u => u.role === 'admin')!
const supervisor = DEMO_USERS.find(u => u.role === 'supervisor')!
const fieldUser = DEMO_USERS.find(u => u.role === 'employee')!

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

describe('ChatPage Chat History sidebar', () => {
    it('renders Chat History below New conversation button and omits removed chrome blocks', () => {
        render(<ChatPage currentUser={admin} />)

        expect(screen.getByRole('button', { name: /new conversation/i })).toBeInTheDocument()
        expect(screen.getByText(/chat history/i)).toBeInTheDocument()
        expect(screen.getByText(/current conversation/i)).toBeInTheDocument()
        expect(screen.queryByText(/tool activity/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/source citations/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/operations intelligence/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/live agent connected/i)).not.toBeInTheDocument()
    })

    it('loads saved chat sessions, switches history, deletes a session, and starts new chat', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-111',
                    title: 'Warehouse PPE Policy Check',
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                },
                {
                    id: 'sess-222',
                    title: 'Forklift Aisle Clearance',
                    created_at: new Date(Date.now() - 3600_000).toISOString(),
                    updated_at: new Date(Date.now() - 3600_000).toISOString(),
                },
            ],
            total: 2,
            limit: 30,
            offset: 0,
        }

        const messagesPayload = {
            items: [
                {
                    id: 'msg-1',
                    session_id: 'sess-111',
                    role: 'user',
                    content: 'What PPE is mandatory in loading bays?',
                    created_at: new Date().toISOString(),
                },
                {
                    id: 'msg-2',
                    session_id: 'sess-111',
                    role: 'assistant',
                    content: 'High-visibility vests and safety helmets are mandatory.',
                    citations: [
                        {
                            source_file: 'Site_Operations_SOP.pdf',
                            page: 22,
                            clause: 'Clause 3.1 - PPE Requirements',
                            excerpt: 'High-visibility vests and safety helmets are mandatory.',
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 2,
            limit: 100,
            offset: 0,
        }

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()

            if (url.includes('/chat/sessions/sess-111/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            if (url.includes('/chat/sessions/sess-222') && method === 'DELETE') {
                return new Response(null, { status: 204 })
            }

            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }

            return new Response(JSON.stringify({}), {
                status: 404,
                headers: { 'Content-Type': 'application/json' },
            })
        })

        render(<ChatPage currentUser={admin} />)

        await waitFor(() => {
            expect(screen.getByText('Warehouse PPE Policy Check')).toBeInTheDocument()
            expect(screen.getByText('Forklift Aisle Clearance')).toBeInTheDocument()
        })

        fireEvent.click(screen.getByRole('button', { name: /^warehouse ppe policy check/i }))

        await waitFor(() => {
            expect(screen.getByText('What PPE is mandatory in loading bays?')).toBeInTheDocument()
            expect(screen.getAllByText('High-visibility vests and safety helmets are mandatory.').length).toBeGreaterThan(0)
        })

        fireEvent.click(screen.getByRole('button', { name: /new conversation/i }))
        expect(screen.getByText('New conversation started. What would you like help with?')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Delete Forklift Aisle Clearance' }))

        await waitFor(() => {
            expect(screen.queryByText('Forklift Aisle Clearance')).not.toBeInTheDocument()
        })

        expect(fetchSpy).toHaveBeenCalledWith(
            expect.stringContaining('/chat/sessions/sess-222'),
            expect.objectContaining({ method: 'DELETE' }),
        )
    })

    it('loads chat history automatically when sitesense-auth-changed fires after background login', async () => {
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            if (String(input).includes('/chat/sessions')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'sess-restored',
                                title: 'Restored Background Session',
                                message_count: 2,
                                created_at: new Date().toISOString(),
                                updated_at: new Date().toISOString(),
                            },
                        ],
                        total: 1,
                        limit: 50,
                        offset: 0,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)
        expect(screen.getByText(/No saved conversations yet/i)).toBeInTheDocument()

        sessionStorage.setItem('sitesense_access_token', 'late-token')
        window.dispatchEvent(new Event('sitesense-auth-changed'))

        expect(await screen.findByText('Restored Background Session')).toBeInTheDocument()
    })

    it('enlarges photos, videos, and docs to 3/4 size and swaps across all uploaded files in Intelligence Chat', async () => {
        vi.spyOn(URL, 'createObjectURL')
            .mockReturnValueOnce('blob:mock-chat-image-1')
            .mockReturnValueOnce('blob:mock-chat-video-2')
            .mockReturnValueOnce('blob:mock-chat-pdf-3')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const { container } = render(<ChatPage currentUser={admin} />)

        const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
        expect(fileInput).not.toBeNull()

        const file1 = new File(['fake-image-1'], 'warehouse-aisle.png', {
            type: 'image/png',
        })
        const file2 = new File(['fake-video-2'], 'forklift-patrol.mp4', {
            type: 'video/mp4',
        })
        const file3 = new File(['%PDF-1.4'], 'safety-sop.pdf', {
            type: 'application/pdf',
        })
        fireEvent.change(fileInput, { target: { files: [file1, file2, file3] } })

        const enlargeVideoBtn = await screen.findByRole('button', {
            name: 'Enlarge forklift-patrol.mp4',
        })
        fireEvent.click(enlargeVideoBtn)

        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of forklift-patrol.mp4',
            }),
        ).toBeInTheDocument()
        expect(screen.getByLabelText('Video player for forklift-patrol.mp4')).toBeInTheDocument()
        expect(screen.getByText('2 / 3')).toBeInTheDocument()

        // Swap to PDF doc
        fireEvent.click(screen.getByRole('button', { name: 'Swap to next photo' }))
        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of safety-sop.pdf',
            }),
        ).toBeInTheDocument()
        expect(screen.getByTitle('PDF preview of safety-sop.pdf')).toBeInTheDocument()
        expect(screen.getByText('3 / 3')).toBeInTheDocument()

        // Swap to photo via bottom strip
        fireEvent.click(screen.getByRole('button', { name: 'View photo 1: warehouse-aisle.png' }))
        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of warehouse-aisle.png',
            }),
        ).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Close image preview' }))
        expect(
            screen.queryByRole('dialog', { name: 'Enlarged preview of warehouse-aisle.png' }),
        ).not.toBeInTheDocument()
    })

    it('opens right-side PDF reader panel only when user clicks a citation PDF', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-cited-pdf')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-pdf',
                    title: 'Warehouse Safety Inquiry',
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 30,
            offset: 0,
        }

        const messagesPayload = {
            items: [
                {
                    id: 'msg-u',
                    session_id: 'sess-pdf',
                    role: 'user',
                    content: 'What are the warehouse safety rules?',
                    created_at: new Date().toISOString(),
                },
                {
                    id: 'msg-a',
                    session_id: 'sess-pdf',
                    role: 'assistant',
                    content: 'Helmets and high-vis vests are mandatory.',
                    citations: [
                        {
                            source_file: 'SHB-01_Warehouse_Safety.pdf',
                            document_title: 'Warehouse Safety Handbook',
                            page: 4,
                            clause: 'Chapter 2',
                            excerpt: 'High-visibility vests and helmets are mandatory.',
                            source_type: 'policy',
                            source_id: '96276253-93e6-4053-b999-8e953266ac39',
                            file_url: '/api/v1/policies/96276253-93e6-4053-b999-8e953266ac39/file',
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 2,
            limit: 100,
            offset: 0,
        }

        vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            if (url.includes('/chat/sessions/sess-pdf/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/policies/96276253-93e6-4053-b999-8e953266ac39/file')) {
                return new Response(new Blob(['%PDF-1.4 mock'], { type: 'application/pdf' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/pdf' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        expect(screen.queryByLabelText('Citation details')).not.toBeInTheDocument()

        const sessionBtn = await screen.findByRole('button', { name: /^warehouse safety inquiry/i })
        fireEvent.click(sessionBtn)

        const citationBtn = await screen.findByTitle('Click to open and read PDF in right-side document viewer')
        expect(screen.queryByLabelText('Citation details')).not.toBeInTheDocument()

        fireEvent.click(citationBtn)

        const readerAside = await screen.findByLabelText('Citation details')
        expect(readerAside).toBeInTheDocument()

        const iframe = await screen.findByTitle('PDF viewer for Warehouse Safety Handbook')
        expect(iframe).toHaveAttribute('src', 'blob:mock-cited-pdf#page=4')

        fireEvent.click(screen.getByRole('button', { name: 'Close citation details' }))
        expect(screen.queryByLabelText('Citation details')).not.toBeInTheDocument()
    })

    it('restricts opening cited PDFs on click to supervisor and admin only', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-sup-pdf')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-rbac-pdf',
                    title: 'RBAC Citation Test',
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 30,
            offset: 0,
        }

        const messagesPayload = {
            items: [
                {
                    id: 'msg-u-rbac',
                    session_id: 'sess-rbac-pdf',
                    role: 'user',
                    content: 'Check helmet policy PDF',
                    created_at: new Date().toISOString(),
                },
                {
                    id: 'msg-a-rbac',
                    session_id: 'sess-rbac-pdf',
                    role: 'assistant',
                    content: 'Safety helmets are required.',
                    citations: [
                        {
                            source_file: 'Safety_Policy.pdf',
                            document_title: 'Safety Policy',
                            page: 2,
                            clause: 'Clause 2.1',
                            excerpt: 'Wear safety helmets.',
                            source_type: 'policy',
                            source_id: '11111111-1111-1111-1111-111111111111',
                            file_url: '/api/v1/policies/11111111-1111-1111-1111-111111111111/file',
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 2,
            limit: 100,
            offset: 0,
        }

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            if (url.includes('/chat/sessions/sess-rbac-pdf/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/policies/11111111-1111-1111-1111-111111111111/file')) {
                return new Response(new Blob(['%PDF-1.4 mock'], { type: 'application/pdf' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/pdf' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        // 1. Field user cannot open PDF viewer when clicking citation
        render(<ChatPage currentUser={fieldUser} />)
        fireEvent.click(await screen.findByRole('button', { name: /^rbac citation test/i }))
        const lockedCitationBtn = await screen.findByTitle(
            'Restricted: Only Supervisor and Admin can open cited PDFs'
        )
        fireEvent.click(lockedCitationBtn)
        expect(screen.queryByLabelText('Citation details')).not.toBeInTheDocument()
        expect(screen.getByText('Only Supervisor and Admin can open cited PDFs.')).toBeInTheDocument()
        expect(fetchSpy.mock.calls.some(([u]) => String(u).includes('/policies/'))).toBe(false)

        cleanup()

        // 2. Supervisor user CAN open complete PDF on right-hand side
        render(<ChatPage currentUser={supervisor} />)
        fireEvent.click(await screen.findByRole('button', { name: /^rbac citation test/i }))
        const supCitationBtn = await screen.findByTitle(
            'Click to open and read PDF in right-side document viewer'
        )
        fireEvent.click(supCitationBtn)
        expect(await screen.findByLabelText('Citation details')).toBeInTheDocument()
        const iframe = await screen.findByTitle('PDF viewer for Safety Policy')
        expect(iframe).toHaveAttribute('src', 'blob:mock-sup-pdf#page=2')
    })
})
