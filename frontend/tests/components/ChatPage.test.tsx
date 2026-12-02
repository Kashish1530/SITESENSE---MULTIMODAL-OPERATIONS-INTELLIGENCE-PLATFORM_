import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import ChatPage from '../../src/components/chat/ChatPage'
import { DEMO_USERS } from '../../src/data/users'

const admin = DEMO_USERS.find(u => u.role === 'admin')!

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
})
