
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import Header from '../../src/components/layout/Header'
import { DEMO_USERS } from '../../src/data/users'

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    sessionStorage.clear()
})

const admin = DEMO_USERS.find((user) => user.role === 'admin')!

function renderHeader(overrides = {}) {
    const onMenuClick = vi.fn()
    const onLogout = vi.fn()

    render(
        <Header
            onMenuClick={onMenuClick}
            activePage="Overview"
            currentUser={admin}
            onLogout={onLogout}
            {...overrides}
        />,
    )

    return { onMenuClick, onLogout }
}

describe('Header', () => {
    it('hides redundant Overview header for admin and renders other active page titles', () => {
        renderHeader()

        expect(
            screen.queryByRole('heading', { name: 'Overview' }),
        ).not.toBeInTheDocument()

        renderHeader({ activePage: 'Audit Logs' })
        expect(
            screen.getByRole('heading', { name: 'Audit Logs' }),
        ).toBeInTheDocument()
    })

    it('shows the current user name and role when the profile circle is clicked', () => {
        renderHeader()

        expect(screen.queryByText(admin.name)).not.toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Open account menu' }))
        expect(screen.getByText(admin.name)).toBeInTheDocument()
        expect(screen.getByText(admin.role)).toBeInTheDocument()
    })

    it('shows the connected company name for every role in the profile menu', () => {
        const companyName = 'Apex Logistics Group'
        for (const role of ['admin', 'supervisor', 'manager', 'reviewer', 'employee'] as const) {
            cleanup()
            const user = { ...admin, role, companyName }
            renderHeader({ currentUser: user })
            fireEvent.click(screen.getByRole('button', { name: 'Open account menu' }))
            // Role line reads e.g. "manager @ Apex Logistics Group", plus a dedicated company line.
            expect(
                screen.getByText((content) => content.includes(`@ ${companyName}`)),
            ).toBeInTheDocument()
            expect(screen.getAllByText(companyName).length).toBeGreaterThan(0)
            expect(screen.getByText(/Preview identity/i)).toBeInTheDocument()
        }
    })

    it('omits the company line when the user has no connected company', () => {
        renderHeader({ currentUser: { ...admin, companyName: null } })

        fireEvent.click(screen.getByRole('button', { name: 'Open account menu' }))
        expect(screen.getByText(admin.role)).toBeInTheDocument()
        expect(screen.queryByText(new RegExp(`${admin.role} @`))).not.toBeInTheDocument()
    })

    it('renders the current user initials', () => {
        renderHeader()

        const initials = admin.name
            .split(' ')
            .map((part) => part[0])
            .join('')
            .slice(0, 2)
            .toUpperCase()

        expect(screen.getByText(initials)).toBeInTheDocument()
    })

    it('calls onMenuClick when the mobile navigation button is clicked', () => {
        const { onMenuClick } = renderHeader()

        fireEvent.click(
            screen.getByRole('button', { name: 'Open navigation' }),
        )

        expect(onMenuClick).toHaveBeenCalledOnce()
    })

    it('opens the account menu when clicked', () => {
        renderHeader()

        const accountButton = screen.getByRole('button', {
            name: 'Open account menu',
        })

        expect(accountButton).toHaveAttribute('aria-expanded', 'false')

        fireEvent.click(accountButton)

        expect(accountButton).toHaveAttribute('aria-expanded', 'true')
        expect(screen.getByText(admin.email)).toBeInTheDocument()
        expect(
            screen.getByRole('button', { name: /sign out/i }),
        ).toBeInTheDocument()
    })

    it('closes the account menu when clicked again', () => {
        renderHeader()

        const accountButton = screen.getByRole('button', {
            name: 'Open account menu',
        })

        fireEvent.click(accountButton)
        fireEvent.click(accountButton)

        expect(accountButton).toHaveAttribute('aria-expanded', 'false')
        expect(screen.queryByText(admin.email)).not.toBeInTheDocument()
    })

    it('calls onLogout when Sign out is clicked', () => {
        const { onLogout } = renderHeader()

        fireEvent.click(
            screen.getByRole('button', { name: 'Open account menu' }),
        )

        fireEvent.click(
            screen.getByRole('button', { name: /sign out/i }),
        )

        expect(onLogout).toHaveBeenCalledOnce()
        expect(
            screen.getByRole('button', { name: 'Open account menu' }),
        ).toHaveAttribute('aria-expanded', 'false')
    })

    it('renders notification controls without the global search button', () => {
        renderHeader()

        expect(
            screen.queryByRole('button', { name: 'Search' }),
        ).not.toBeInTheDocument()

        expect(
            screen.getByRole('button', { name: 'Notifications' }),
        ).toBeInTheDocument()
    })

    it('opens notifications panel showing notification title and message', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(globalThis, 'fetch').mockResolvedValue(
            new Response(
                JSON.stringify({
                    items: [
                        {
                            id: 'notif-1',
                            title: 'Ticket Review: PPE Alert',
                            message: 'Worker detected without helmet in Bay 2.',
                            notification_type: 'ticket_alert',
                            status: 'unread',
                            is_read: false,
                            created_at: new Date().toISOString(),
                        },
                    ],
                    total: 1,
                    unread_count: 1,
                }),
                { status: 200, headers: { 'Content-Type': 'application/json' } },
            ),
        )

        renderHeader()

        fireEvent.click(screen.getByRole('button', { name: 'Notifications' }))

        expect(await screen.findByText('Ticket Review: PPE Alert')).toBeInTheDocument()
        expect(
            await screen.findByText('Worker detected without helmet in Bay 2.'),
        ).toBeInTheDocument()
    })

    it('navigates and removes a notification when clicked', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const onNavigate = vi.fn()
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.includes('/notifications/notif-1/read')) {
                return new Response(
                    JSON.stringify({ id: 'notif-1', is_read: true, status: 'read' }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(
                JSON.stringify({
                    items: [
                        {
                            id: 'notif-1',
                            title: 'Inspection Completed',
                            message: 'Inspection c2c347f6 completed (Pass rate: 50.0%).',
                            notification_type: 'inspection_complete',
                            status: 'unread',
                            is_read: false,
                            created_at: new Date().toISOString(),
                        },
                    ],
                    total: 1,
                    unread_count: 1,
                }),
                { status: 200, headers: { 'Content-Type': 'application/json' } },
            )
        })

        renderHeader({ onNavigate })
        fireEvent.click(screen.getByRole('button', { name: 'Notifications' }))

        const notifBtn = await screen.findByText('Inspection Completed')
        fireEvent.click(notifBtn)

        expect(onNavigate).toHaveBeenCalledWith('Inspections')
        expect(screen.queryByLabelText('Notifications panel')).not.toBeInTheDocument()
    })

    it('clears all notifications from the panel when Mark all read is clicked', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
            const url = String(input)
            if (url.includes('/notifications/read-all')) {
                return new Response(
                    JSON.stringify({ success: true, marked_read: 2 }),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                )
            }
            return new Response(
                JSON.stringify({
                    items: [
                        {
                            id: 'notif-1',
                            title: 'Approval Required: TCK-4541CC49',
                            message: 'Manager review required.',
                            notification_type: 'ticket_approval',
                            status: 'unread',
                            is_read: false,
                            created_at: new Date().toISOString(),
                        },
                        {
                            id: 'notif-2',
                            title: 'Inspection Completed',
                            message: 'Inspection c2c347f6 completed.',
                            notification_type: 'inspection_complete',
                            status: 'unread',
                            is_read: false,
                            created_at: new Date().toISOString(),
                        },
                    ],
                    total: 2,
                    unread_count: 2,
                }),
                { status: 200, headers: { 'Content-Type': 'application/json' } },
            )
        })

        renderHeader()
        fireEvent.click(screen.getByRole('button', { name: 'Notifications' }))

        expect(await screen.findByText('Approval Required: TCK-4541CC49')).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: /mark all read/i }))

        expect(screen.queryByText('Approval Required: TCK-4541CC49')).not.toBeInTheDocument()
        expect(screen.queryByText('Inspection Completed')).not.toBeInTheDocument()
        expect(screen.getByText(/all caught up/i)).toBeInTheDocument()
    })
})
