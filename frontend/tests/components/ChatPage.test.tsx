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

    it('deletes sidebar chat session cleanly across 401 refresh + 204 No Content response', async () => {
        sessionStorage.setItem('sitesense_access_token', 'expired-token')
        sessionStorage.setItem('sitesense_refresh_token', 'valid-refresh-token')
        sessionStorage.setItem('sitesense_auth_user', JSON.stringify(admin))

        let deleteAttempts = 0
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = init?.method || 'GET'
            if (url.includes('/chat/sessions?')) {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'sess-del-401',
                                title: 'Stale Session To Delete',
                                created_at: new Date().toISOString(),
                                updated_at: new Date().toISOString(),
                                message_count: 2,
                            },
                        ],
                        total: 1,
                        limit: 25,
                        offset: 0,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }
            if (url.includes('/auth/refresh') && method === 'POST') {
                return new Response(
                    JSON.stringify({ access_token: 'fresh-token', refresh_token: 'fresh-refresh' }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } }
                )
            }
            if (url.includes('/chat/sessions/sess-del-401') && method === 'DELETE') {
                deleteAttempts += 1
                if (deleteAttempts === 1) {
                    return new Response(JSON.stringify({ detail: 'Expired' }), {
                        status: 401,
                        headers: { 'Content-Type': 'application/json' },
                    })
                }
                return new Response(null, { status: 204 })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        const deleteBtn = await screen.findByRole('button', { name: 'Delete Stale Session To Delete' })
        fireEvent.click(deleteBtn)

        await waitFor(() => {
            expect(screen.queryByText('Stale Session To Delete')).not.toBeInTheDocument()
        })
        expect(deleteAttempts).toBe(2)
    })

    it('shows the Agent Trace button in the history panel without an open trace region', async () => {
        render(<ChatPage currentUser={admin} />)

        expect(screen.getByRole('button', { name: /Agent Trace/i })).toBeInTheDocument()
        expect(screen.queryByRole('region', { name: 'Agent trace details' })).not.toBeInTheDocument()
    })

    it('shows icon-only Add Media and Camera buttons on mobile (labels hidden below sm)', async () => {
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 0 }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        const addMediaButton = await screen.findByRole('button', {
            name: 'Add Media / File (Photo, Video, PDF, Excel)',
        })
        const cameraButton = screen.getByRole('button', { name: 'Camera' })

        // Labels are present in the DOM/accessible name but visually hidden
        // on mobile sizes, leaving only the icons in the composer.
        expect(addMediaButton.querySelector('span')?.className).toContain('max-sm:hidden')
        expect(cameraButton.querySelector('span')?.className).toContain('max-sm:hidden')

        // Suggestion cards and the seeded Operations Agent greeting were
        // removed to save screen space in chat.
        expect(screen.queryByText(/SiteSense Operations Agent/i)).not.toBeInTheDocument()
        expect(screen.queryByText('Operations AI')).not.toBeInTheDocument()
        expect(screen.queryByText('Inspect PPE & helmet compliance')).not.toBeInTheDocument()
        expect(screen.queryByText('Summarize recent inspections')).not.toBeInTheDocument()
        expect(screen.queryByText('Search safety policies')).not.toBeInTheDocument()
        expect(screen.queryByText('Review latest site detections')).not.toBeInTheDocument()
    })

    it('streams intermediate tool steps and tokens progressively over SSE in ChatPage', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const encoder = new TextEncoder()
        let controllerRef: ReadableStreamDefaultController<Uint8Array> | null = null

        const sseStream = new ReadableStream<Uint8Array>({
            start(controller) {
                controllerRef = controller
            },
        })

        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.includes('/chat/sessions') && !url.includes('/messages')) {
                if (url.endsWith('/chat/sessions')) {
                    return new Response(
                        JSON.stringify({ id: 'sess-stream-1', title: 'New Conversation', message_count: 0 }),
                        { status: 201, headers: { 'Content-Type': 'application/json' } },
                    )
                }
                return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 0 }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/messages/stream')) {
                return new Response(sseStream, {
                    status: 200,
                    headers: { 'Content-Type': 'text/event-stream' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        const textbox = screen.getByRole('textbox')
        fireEvent.change(textbox, { target: { value: 'What are the helmet rules?' } })
        fireEvent.click(screen.getByRole('button', { name: /^send$/i }))

        await waitFor(() => {
            expect(controllerRef).not.toBeNull()
        })

        // Emit tool start event first and verify tool progress shows immediately before tokens finish
        controllerRef!.enqueue(
            encoder.encode(
                `event: tool\ndata: ${JSON.stringify({
                    type: 'tool',
                    phase: 'start',
                    step: 1,
                    tool: 'search_policies',
                    label: 'Running search_policies...',
                })}\n\n`,
            ),
        )
        expect(await screen.findByText(/Running search_policies\.\.\./i)).toBeInTheDocument()

        // Complete tool and emit progressive tokens
        controllerRef!.enqueue(
            encoder.encode(
                `event: tool\ndata: ${JSON.stringify({
                    type: 'tool',
                    phase: 'complete',
                    step: 1,
                    tool: 'search_policies',
                    status: 'success',
                    latency_ms: 85,
                    label: 'Completed search_policies (85 ms)',
                })}\n\n`,
            ),
        )
        controllerRef!.enqueue(
            encoder.encode(
                `event: token\ndata: ${JSON.stringify({ type: 'token', text: 'Safety helmets ' })}\n\n`,
            ),
        )
        expect(await screen.findByText(/Completed search_policies \(85 ms\)/i)).toBeInTheDocument()
        expect(await screen.findByText(/Safety helmets/i)).toBeInTheDocument()

        controllerRef!.enqueue(
            encoder.encode(
                `event: token\ndata: ${JSON.stringify({ type: 'token', text: 'are mandatory.' })}\n\n`,
            ),
        )
        controllerRef!.enqueue(
            encoder.encode(
                `event: done\ndata: ${JSON.stringify({
                    type: 'done',
                    session_id: 'sess-stream-1',
                    assistant_message: {
                        id: 'msg-stream-done',
                        role: 'assistant',
                        content: 'Safety helmets are mandatory.',
                        citations: [],
                    },
                    route: 'policy',
                    citations: [],
                    audit_run_id: 'run-stream-999',
                    total_tokens: 90,
                    latency_ms: 210,
                })}\n\n`,
            ),
        )
        controllerRef!.close()

        expect(await screen.findByText(/Safety helmets are mandatory\./i)).toBeInTheDocument()
        // Agent Trace lives in a single history-panel button, not on completed answers.
        expect(screen.getAllByRole('button', { name: /Agent Trace/i })).toHaveLength(1)
    })

    it('submits a question with an attached image, streams an answer citing policy and visual content, shows inline thumbnails, and opens clickable citation', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-site-photo')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const encoder = new TextEncoder()
        const citedPdfId = 'aaaa1111-2222-3333-4444-555566667777'
        const citationItem = {
            source_file: 'WHP-004_Walkway_Clearance.pdf',
            document_title: 'Walkway Clearance Policy',
            page: 3,
            clause: 'Clause 4.2 - Walkway Clearances',
            excerpt: 'Emergency exit walkways must remain completely unobstructed.',
            source_type: 'policy',
            source_id: citedPdfId,
            file_url: `/api/v1/policies/${citedPdfId}/file`,
        }

        const sseBody = new ReadableStream<Uint8Array>({
            start(controller) {
                controller.enqueue(
                    encoder.encode(
                        `event: tool\ndata: ${JSON.stringify({
                            type: 'tool',
                            phase: 'complete',
                            step: 1,
                            tool: 'analyse_media',
                            status: 'success',
                            latency_ms: 95,
                            label: 'Completed analyse_media (95 ms)',
                        })}\n\n`,
                    ),
                )
                controller.enqueue(
                    encoder.encode(
                        `event: token\ndata: ${JSON.stringify({
                            type: 'token',
                            text: 'The attached photo shows a pallet obstructing the emergency exit. This violates Walkway Clearance Policy Clause 4.2.',
                        })}\n\n`,
                    ),
                )
                controller.enqueue(
                    encoder.encode(
                        `event: citations\ndata: ${JSON.stringify({
                            type: 'citations',
                            citations: [citationItem],
                        })}\n\n`,
                    ),
                )
                controller.enqueue(
                    encoder.encode(
                        `event: done\ndata: ${JSON.stringify({
                            type: 'done',
                            session_id: 'sess-mm-64',
                            assistant_message: {
                                id: 'msg-mm-64',
                                role: 'assistant',
                                content:
                                    'The attached photo shows a pallet obstructing the emergency exit. This violates Walkway Clearance Policy Clause 4.2.',
                                citations: [citationItem],
                                attachment_metadata: [
                                    {
                                        kind: 'violation_snapshot',
                                        id: 'snap-64',
                                        name: 'Violation Frame · pallet',
                                        preview_url: '/api/v1/media/med-64/annotated',
                                        storage_path: 'uploads/annotated_med64.jpg',
                                        severity: 'high',
                                        zone_name: 'Emergency Exit Walkway',
                                        class_name: 'pallet',
                                    },
                                ],
                            },
                            route: 'multimodal',
                            citations: [citationItem],
                            audit_run_id: 'run-mm-64',
                            total_tokens: 180,
                            latency_ms: 420,
                        })}\n\n`,
                    ),
                )
                controller.close()
            },
        })

        let streamedBodyText = ''
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            if (url.includes('/messages/stream')) {
                streamedBodyText = String(init?.body || '')
                return new Response(sseBody, {
                    status: 200,
                    headers: { 'Content-Type': 'text/event-stream' },
                })
            }
            if (url.includes('/chat/upload-attachment')) {
                return new Response(
                    JSON.stringify({
                        id: 'att-img-64',
                        name: 'blocked-aisle.jpg',
                        type: 'image',
                        mime_type: 'image/jpeg',
                        size: 2048,
                        path: 'chat/blocked-aisle.jpg',
                        download_url: 'blob:mock-site-photo',
                    }),
                    { status: 201, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/media/med-64/annotated')) {
                return new Response(new Blob(['annotated-img'], { type: 'image/jpeg' }), {
                    status: 200,
                    headers: { 'Content-Type': 'image/jpeg' },
                })
            }
            if (url.includes(`/policies/${citedPdfId}/file`)) {
                return new Response(new Blob(['%PDF-1.4'], { type: 'application/pdf' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/pdf' },
                })
            }
            if (url.includes('/chat/sessions') && init?.method === 'POST' && !url.includes('/messages')) {
                return new Response(
                    JSON.stringify({ id: 'sess-mm-64', title: 'New Conversation', message_count: 0 }),
                    { status: 201, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 0 }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        const fileInput = screen.getByLabelText('Choose chat files (photo, video, PDF, Excel)') as HTMLInputElement
        const photoFile = new File(['img-bytes'], 'blocked-aisle.jpg', { type: 'image/jpeg' })
        fireEvent.change(fileInput, { target: { files: [photoFile] } })

        // Inline composer thumbnail rendered immediately
        expect(await screen.findByAltText('blocked-aisle.jpg')).toBeInTheDocument()

        const textbox = screen.getByRole('textbox')
        fireEvent.change(textbox, {
            target: { value: 'Is this arrangement acceptable under our policy?' },
        })
        fireEvent.click(screen.getByRole('button', { name: /^send$/i }))

        // Streaming answer references both the photo content and policy clause
        expect(
            await screen.findByText(/pallet obstructing the emergency exit/i),
        ).toBeInTheDocument()
        expect(screen.getAllByText(/Clause 4\.2/i).length).toBeGreaterThan(0)
        expect(streamedBodyText).toContain('blocked-aisle.jpg')

        // Inline evidence thumbnails rendered for both user photo & violation snapshot
        expect(screen.getAllByAltText('blocked-aisle.jpg').length).toBeGreaterThan(0)
        expect(screen.getByText(/Top 1 Violation & Alert Snapshot/i)).toBeInTheDocument()
        expect(await screen.findByAltText('Emergency Exit Walkway')).toBeInTheDocument()

        // Clickable citation opens PDF reader drawer
        const citeBtn = await screen.findByTitle('Click to open and read PDF in right-side document viewer')
        fireEvent.click(citeBtn)
        expect(await screen.findByLabelText('Citation details')).toBeInTheDocument()
        expect(await screen.findByTitle('PDF viewer for Walkway Clearance Policy')).toHaveAttribute(
            'src',
            'blob:mock-site-photo#page=3',
        )
    })

    it('shows historical assistant answers with only the single header Agent Trace button (no per-answer clutter)', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-trace-65',
                    title: 'Site 7 Walkway Check',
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
                    id: 'msg-u-65',
                    session_id: 'sess-trace-65',
                    role: 'user',
                    content: 'Did Site 7 pass the walkway check?',
                    created_at: new Date().toISOString(),
                },
                {
                    id: 'msg-a-65',
                    session_id: 'sess-trace-65',
                    role: 'assistant',
                    content: 'Site 7 had one pallet obstruction in Zone B.',
                    audit_run_id: 'run-65-trace',
                    route: 'hybrid',
                    total_tokens: 512,
                    estimated_cost_usd: 0.0018,
                    latency_ms: 1340,
                    tools_called: [
                        {
                            tool: 'search_policies',
                            arguments: { query: 'walkway clearance' },
                            result: { found: true, clause: 'Clause 4.2' },
                            status: 'success',
                            latency_ms: 180,
                        },
                        {
                            tool: 'analyse_media',
                            arguments: { site_id: 'Site 7' },
                            result: { found: true, count: 1, zone: 'Zone B' },
                            status: 'success',
                            latency_ms: 410,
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
            if (url.includes('/chat/sessions/sess-trace-65/messages')) {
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
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)

        fireEvent.click(await screen.findByRole('button', { name: /^site 7 walkway check/i }))
        expect(await screen.findByText('Site 7 had one pallet obstruction in Zone B.')).toBeInTheDocument()

        // Single Agent Trace button in the history panel; no per-answer clutter.
        const traceButtons = screen.getAllByRole('button', { name: /Agent Trace/i })
        expect(traceButtons).toHaveLength(1)
        expect(
            screen.queryByRole('region', { name: 'Agent trace details' }),
        ).not.toBeInTheDocument()

        // Opening the button reveals the trace for the latest assistant answer.
        fireEvent.click(traceButtons[0])
        expect(await screen.findByText(/Tool calls \(2\)/)).toBeInTheDocument()
        expect(screen.getByText('hybrid')).toBeInTheDocument()
    })
})

describe('ChatPage Human Approval Gate (Feature 4.8)', () => {
    it('allows Manager to approve a proposed ticket and displays recorded approver', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const ticketUuid = '11111111-2222-3333-4444-555555555555'

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-tck-1',
                    title: 'Ticket Approval Gate',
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
                    id: 'msg-tck-a1',
                    session_id: 'sess-tck-1',
                    role: 'assistant',
                    content: `- **Proposed Remediation Ticket:** \`TCK-11111111\` (Ticket ID: \`${ticketUuid}\`) — **Status: PROPOSED (Awaiting Manager Approval)**.`,
                    tools_called: [
                        {
                            tool: 'raise_ticket',
                            arguments: { finding_id: 'finding-1', description: 'Blocked fire exit' },
                            result: {
                                success: true,
                                ticket_id: ticketUuid,
                                ticket_code: 'TCK-11111111',
                                status: 'proposed',
                                priority: 'high',
                            },
                            status: 'success',
                            latency_ms: 35,
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 100,
            offset: 0,
        }

        let approveCalls = 0
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()
            if (url.includes('/chat/sessions/sess-tck-1/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes(`/tickets/${ticketUuid}/approve`) && method === 'POST') {
                approveCalls += 1
                return new Response(
                    JSON.stringify({
                        id: ticketUuid,
                        status: 'approved',
                        approved_by: 'mgr-uuid-1',
                        approver_name: 'Priya Manager',
                        approved_at: '2026-12-07T19:10:00Z',
                        dispatched_to: 'Alex Morgan (Manager)',
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={supervisor} />)
        fireEvent.click(await screen.findByRole('button', { name: /^ticket approval gate/i }))

        const gate = await screen.findByTestId(`ticket-approval-gate-${ticketUuid}`)
        expect(gate).toHaveTextContent('PROPOSED')
        expect(gate).toHaveTextContent('TCK-11111111')

        fireEvent.click(screen.getByRole('button', { name: /approve ticket/i }))

        await waitFor(() => {
            expect(approveCalls).toBe(1)
            expect(gate).toHaveTextContent('APPROVED')
            expect(gate).toHaveTextContent(/Approved by Priya Manager/i)
            expect(gate).toHaveTextContent(/Passed \/ Dispatched to: Alex Morgan \(Manager\)/i)
            expect(gate).toHaveTextContent(/Ticket Activated & Dispatched/i)
        })
    })

    it('keeps status PROPOSED on API failure and disables approval buttons for field operator', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const ticketUuid = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-tck-2',
                    title: 'Ticket Error Gate',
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
                    id: 'msg-tck-a2',
                    session_id: 'sess-tck-2',
                    role: 'assistant',
                    content: `- **Proposed Remediation Ticket:** \`TCK-AAAAAAAA\` (Ticket ID: \`${ticketUuid}\`)`,
                    created_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 100,
            offset: 0,
        }

        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()
            if (url.includes('/chat/sessions/sess-tck-2/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes(`/tickets/${ticketUuid}/approve`) && method === 'POST') {
                return new Response(
                    JSON.stringify({ detail: 'Access forbidden: Manager role required.' }),
                    { status: 403, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        // 1. Field operator cannot click Approve/Reject
        const { unmount } = render(<ChatPage currentUser={fieldUser} />)
        fireEvent.click(await screen.findByRole('button', { name: /^ticket error gate/i }))
        const fieldGate = await screen.findByTestId(`ticket-approval-gate-${ticketUuid}`)
        expect(fieldGate).toHaveTextContent('PROPOSED')
        expect(screen.getByRole('button', { name: /approve ticket/i })).toBeDisabled()
        expect(screen.getByRole('button', { name: /^reject$/i })).toBeDisabled()
        unmount()

        // 2. If backend rejects with 403 for admin UI call, ticket stays PROPOSED (never falsely approved)
        render(<ChatPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /^ticket error gate/i }))
        const adminGate = await screen.findByTestId(`ticket-approval-gate-${ticketUuid}`)
        fireEvent.click(screen.getByRole('button', { name: /approve ticket/i }))

        await waitFor(() => {
            expect(adminGate).toHaveTextContent('PROPOSED')
            expect(adminGate).not.toHaveTextContent('APPROVED')
            expect(screen.getByRole('alert')).toHaveTextContent(/403|forbidden/i)
        })
    })

    it('allows Field User to approve low-confidence human-review ticket and permanently removes clickable buttons', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const ticketUuid = '22222222-3333-4444-5555-666666666666'

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-hr-1',
                    title: 'Low Conf Detection',
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 50,
            offset: 0,
        }

        const messagesPayload = {
            items: [
                {
                    id: 'msg-hr-asst-1',
                    session_id: 'sess-hr-1',
                    role: 'assistant',
                    content: `- **Proposed Human Review Ticket:** \`TCK-22222222\` (Ticket ID: \`${ticketUuid}\`) — **Status: PROPOSED (Awaiting Approval for Human Review Queue)**.`,
                    attachment_metadata: [
                        {
                            kind: 'ticket',
                            ticket_id: ticketUuid,
                            code: 'TCK-22222222',
                            status: 'proposed',
                            priority: 'medium',
                            ticket_type: 'human_review',
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 100,
            offset: 0,
        }

        let approveCalls = 0
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = String(input)
            const method = (init?.method || 'GET').toUpperCase()
            if (url.includes('/chat/sessions/sess-hr-1/messages')) {
                return new Response(JSON.stringify(messagesPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes(`/tickets/${ticketUuid}/approve`) && method === 'POST') {
                approveCalls += 1
                return new Response(
                    JSON.stringify({
                        id: ticketUuid,
                        status: 'approved',
                        ticket_type: 'human_review',
                        routed_to_review_queue: true,
                        approved_by: fieldUser.id,
                        approver_name: fieldUser.name,
                        approved_at: '2026-12-14T10:00:00Z',
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/chat/sessions')) {
                return new Response(JSON.stringify(sessionsPayload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={fieldUser} />)
        fireEvent.click(await screen.findByRole('button', { name: /^low conf detection/i }))

        const gate = await screen.findByTestId(`ticket-approval-gate-${ticketUuid}`)
        expect(gate).toHaveTextContent('PROPOSED')

        const approveBtn = screen.getByRole('button', { name: /approve for review/i })
        expect(approveBtn).not.toBeDisabled()
        fireEvent.click(approveBtn)

        await waitFor(() => {
            expect(approveCalls).toBe(1)
            expect(gate).toHaveTextContent('APPROVED')
            expect(gate).toHaveTextContent(/Sent to Review Queue for Verification/i)
            expect(screen.queryByRole('button', { name: /approve for review/i })).not.toBeInTheDocument()
            expect(screen.queryByRole('button', { name: /^reject$/i })).not.toBeInTheDocument()
        })
    })

    it('renders already-decided tickets from chat history as permanently locked with no clickable buttons', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const ticketUuid = '33333333-4444-5555-6666-777777777777'

        const sessionsPayload = {
            items: [
                {
                    id: 'sess-hr-locked',
                    title: 'Locked Ticket Session',
                    created_at: new Date().toISOString(),
                    updated_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 50,
            offset: 0,
        }

        const messagesPayload = {
            items: [
                {
                    id: 'msg-locked-1',
                    session_id: 'sess-hr-locked',
                    role: 'assistant',
                    content: `- **Proposed Human Review Ticket:** \`TCK-33333333\` (Ticket ID: \`${ticketUuid}\`) — **Status: PROPOSED**.`,
                    attachment_metadata: [
                        {
                            kind: 'ticket',
                            ticket_id: ticketUuid,
                            code: 'TCK-33333333',
                            status: 'rejected',
                            priority: 'medium',
                            ticket_type: 'human_review',
                            approver_name: 'Operations Manager',
                            approved_at: '2026-12-14T10:05:00Z',
                        },
                    ],
                    created_at: new Date().toISOString(),
                },
            ],
            total: 1,
            limit: 100,
            offset: 0,
        }

        vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            if (url.includes('/chat/sessions/sess-hr-locked/messages')) {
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
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<ChatPage currentUser={admin} />)
        fireEvent.click(await screen.findByRole('button', { name: /^locked ticket session/i }))

        const gate = await screen.findByTestId(`ticket-approval-gate-${ticketUuid}`)
        expect(gate).toHaveTextContent('REJECTED')
        expect(gate).toHaveTextContent(/Rejected by Operations Manager/i)
        expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /^reject$/i })).not.toBeInTheDocument()
    })
})

describe('ChatPage mobile history second sidebar', () => {
    it('toggles the chat history drawer from the header button', async () => {
        const { container } = render(<ChatPage currentUser={admin} />)

        const rail = container.querySelector('aside')
        expect(rail?.className).toContain('max-xl:-translate-x-full')

        const toggle = screen.getByRole('button', { name: 'Open chat history' })
        expect(toggle).toHaveAttribute('aria-expanded', 'false')
        fireEvent.click(toggle)

        expect(rail?.className).toContain('max-xl:translate-x-0')
        expect(rail?.className).not.toContain('max-xl:-translate-x-full')
        expect(toggle).toHaveAttribute('aria-expanded', 'true')

        fireEvent.click(screen.getByRole('button', { name: 'Close chat history' }))
        expect(rail?.className).toContain('max-xl:-translate-x-full')
    })
})

describe('ChatPage Gemini UX: centered title, user copy/edit, and assistant retry/copy', () => {
    it('replaces SiteSense Assistant header with active centered chat title and supports copy, edit, and retry', async () => {
        sessionStorage.setItem('sitesense_access_token', 'test-token')
        const writeTextSpy = vi.fn().mockResolvedValue(undefined)
        Object.defineProperty(navigator, 'clipboard', {
            value: { writeText: writeTextSpy },
            configurable: true,
        })

        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
            const url = typeof input === 'string' ? input : input.toString()
            const method = (init?.method || 'GET').toUpperCase()
            if (url.includes('/messages/stream') && method === 'POST') {
                const body = JSON.parse(String(init?.body || '{}'))
                const reply = `Regenerated for: ${body.content}`
                const ssePayload = [
                    `event: done\ndata: ${JSON.stringify({
                        type: 'done',
                        session_id: 'sess-gemini-1',
                        assistant_message: {
                            id: `a-${Math.random()}`,
                            role: 'assistant',
                            content: reply,
                            created_at: '2026-12-16T10:01:00Z',
                        },
                        citations: [],
                    })}\n\n`,
                ].join('')
                return new Response(ssePayload, {
                    status: 200,
                    headers: { 'Content-Type': 'text/event-stream' },
                })
            }
            if (url.includes('/chat/sessions/sess-gemini-1/messages') && method === 'GET') {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'u-1',
                                session_id: 'sess-gemini-1',
                                role: 'user',
                                content: 'Initial safety query',
                                created_at: '2026-12-16T10:00:00Z',
                            },
                            {
                                id: 'a-1',
                                session_id: 'sess-gemini-1',
                                role: 'assistant',
                                content: 'Initial assistant compliance response',
                                created_at: '2026-12-16T10:00:02Z',
                            },
                        ],
                        total: 2,
                        limit: 100,
                        offset: 0,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            if (url.includes('/chat/sessions') && method === 'GET') {
                return new Response(
                    JSON.stringify({
                        items: [
                            {
                                id: 'sess-gemini-1',
                                title: 'Discussed Earlier',
                                created_at: '2026-12-16T10:00:00Z',
                                updated_at: '2026-12-16T10:00:00Z',
                            },
                        ],
                        total: 1,
                        limit: 50,
                        offset: 0,
                    }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(JSON.stringify([]), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            })
        })

        render(<ChatPage currentUser={admin} />)

        expect(screen.queryByRole('heading', { name: 'SiteSense Assistant' })).not.toBeInTheDocument()
        expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument()

        const sessionBtn = await screen.findByText('Discussed Earlier')
        fireEvent.click(sessionBtn)

        expect(await screen.findByText('Initial assistant compliance response')).toBeInTheDocument()
        expect(screen.getByRole('heading', { name: 'Discussed Earlier' })).toBeInTheDocument()

        // User copy button
        fireEvent.click(screen.getByRole('button', { name: 'Copy message' }))
        expect(writeTextSpy).toHaveBeenCalledWith('Initial safety query')

        // Assistant copy button
        fireEvent.click(screen.getByRole('button', { name: 'Copy response' }))
        expect(writeTextSpy).toHaveBeenCalledWith('Initial assistant compliance response')

        // Assistant retry button
        fireEvent.click(screen.getByRole('button', { name: 'Retry response' }))
        expect(await screen.findByText('Regenerated for: Initial safety query')).toBeInTheDocument()

        // User edit + resend
        fireEvent.click(screen.getByRole('button', { name: 'Edit message' }))
        const editBox = screen.getByLabelText('Edit user prompt')
        fireEvent.change(editBox, { target: { value: 'Edited safety query' } })
        const editSendBtns = screen.getAllByRole('button', { name: 'Send' })
        fireEvent.click(editSendBtns[0])
        expect(await screen.findByText('Regenerated for: Edited safety query')).toBeInTheDocument()

        fetchSpy.mockRestore()
        sessionStorage.removeItem('sitesense_access_token')
    })
})
