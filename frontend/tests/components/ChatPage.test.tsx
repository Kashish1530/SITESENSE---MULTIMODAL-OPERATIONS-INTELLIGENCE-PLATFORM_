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

    it('enlarges an uploaded image when clicked in Intelligence Chat preview', async () => {
        if (!URL.createObjectURL) {
            Object.defineProperty(URL, 'createObjectURL', {
                writable: true,
                value: vi.fn(() => 'blob:mock-chat-image'),
            })
        } else {
            vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-chat-image')
        }
        if (!URL.revokeObjectURL) {
            Object.defineProperty(URL, 'revokeObjectURL', {
                writable: true,
                value: vi.fn(),
            })
        }

        const { container } = render(<ChatPage currentUser={admin} />)

        const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
        expect(fileInput).not.toBeNull()

        const file = new File(['fake-image-bytes'], 'warehouse-aisle.png', {
            type: 'image/png',
        })
        fireEvent.change(fileInput, { target: { files: [file] } })

        const enlargeBtn = await screen.findByRole('button', {
            name: 'Enlarge warehouse-aisle.png',
        })
        fireEvent.click(enlargeBtn)

        const dialog = await screen.findByRole('dialog', {
            name: 'Enlarged preview of warehouse-aisle.png',
        })
        expect(dialog).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Close image preview' }))
        expect(
            screen.queryByRole('dialog', { name: 'Enlarged preview of warehouse-aisle.png' }),
        ).not.toBeInTheDocument()
    })
})
