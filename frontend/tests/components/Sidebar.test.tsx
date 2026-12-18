
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import Sidebar from '../../src/components/layout/Sidebar'
import { DEMO_USERS } from '../../src/data/users'

afterEach(cleanup)

const admin = DEMO_USERS.find((user) => user.role === 'admin')!
const supervisor = DEMO_USERS.find(
    (user) => user.role === 'supervisor',
)!
const manager = DEMO_USERS.find((user) => user.role === 'manager')!
const employee = DEMO_USERS.find((user) => user.role === 'employee')!

function renderSidebar(
    currentUser = admin,
    overrides: {
        collapsed?: boolean
        mobileOpen?: boolean
        activePage?: string
    } = {},
) {
    const onToggle = vi.fn()
    const onMobileClose = vi.fn()
    const onNavigate = vi.fn()

    render(
        <Sidebar
            collapsed={overrides.collapsed ?? false}
            onToggle={onToggle}
            mobileOpen={overrides.mobileOpen ?? false}
            onMobileClose={onMobileClose}
            activePage={overrides.activePage ?? 'Overview'}
            onNavigate={onNavigate}
            currentUser={currentUser}
        />,
    )

    return { onToggle, onMobileClose, onNavigate }
}

describe('Sidebar', () => {
    it('renders the SiteSense branding', () => {
        renderSidebar()

        expect(screen.getByText('SiteSense')).toBeInTheDocument()
        expect(
            screen.getByText('Operations Intelligence'),
        ).toBeInTheDocument()
    })

    it('renders admin navigation items without section classification headings', () => {
        renderSidebar(admin)

        expect(screen.getByRole('button', { name: 'Overview' })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Inspections' })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Team' })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: 'Settings' })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Upload' })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Review Queue' })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Agent Trace' })).not.toBeInTheDocument()

        for (const heading of ['WORKSPACE', 'OPERATIONS', 'INTELLIGENCE', 'REPORTS', 'MANAGEMENT']) {
            expect(screen.queryByText(heading)).not.toBeInTheDocument()
        }
    })

    it('does not show admin-only navigation to employees', () => {
        renderSidebar(employee)

        expect(
            screen.getByRole('button', { name: 'My Dashboard' }),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('button', { name: 'My Tasks' }),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('button', { name: 'Intelligence Chat' }),
        ).toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Team' }),
        ).not.toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Settings' }),
        ).not.toBeInTheDocument()
    })

    it('renders supervisor navigation according to role permissions', () => {
        renderSidebar(supervisor)

        expect(
            screen.getByRole('button', { name: 'Review Queue' }),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('button', { name: 'Sites & Zones' }),
        ).toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Settings' }),
        ).not.toBeInTheDocument()
    })

    it('renders manager navigation according to role permissions', () => {
        renderSidebar(manager)

        expect(
            screen.getByRole('button', { name: 'Team' }),
        ).toBeInTheDocument()

        expect(
            screen.getByRole('button', { name: 'Inspections' }),
        ).toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Review Queue' }),
        ).not.toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Upload' }),
        ).not.toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Agent Trace' }),
        ).not.toBeInTheDocument()

        expect(
            screen.queryByRole('button', { name: 'Settings' }),
        ).not.toBeInTheDocument()
    })

    it('calls onNavigate and closes mobile navigation after selecting an item', () => {
        const { onNavigate, onMobileClose } = renderSidebar(admin, {
            mobileOpen: true,
        })

        fireEvent.click(
            screen.getByRole('button', { name: 'Inspections' }),
        )

        expect(onNavigate).toHaveBeenCalledWith('Inspections')
        expect(onMobileClose).toHaveBeenCalledOnce()
    })

    it('highlights the active navigation item', () => {
        renderSidebar(admin, { activePage: 'Inspections' })

        const inspectionsButton = screen.getByRole('button', {
            name: 'Inspections',
        })

        // The active background is the single sliding pill behind the list;
        // the button itself only switches to white semibold text.
        expect(screen.getByTestId('sidebar-active-pill').className).toContain(
            'from-indigo-500',
        )
        expect(inspectionsButton.className).toContain('text-white')
        expect(inspectionsButton).toHaveAttribute('aria-current', 'page')

        cleanup()
        renderSidebar(manager, { activePage: 'Inspections' })
        expect(
            screen.getByTestId('sidebar-active-pill').className,
        ).toContain('from-blue-600')

        cleanup()
        renderSidebar(employee, { activePage: 'Inspections' })
        expect(
            screen.getByTestId('sidebar-active-pill').className,
        ).toContain('from-emerald-500')
    })

    it('shows the connected company name under the role pill for every role', () => {
        const companyName = 'Apex Logistics Group'
        for (const user of [admin, supervisor, manager, employee]) {
            cleanup()
            renderSidebar({ ...user, companyName })
            expect(screen.getByText(companyName)).toBeInTheDocument()
        }

        const reviewer = DEMO_USERS.find((u) => u.role === 'reviewer')!
        cleanup()
        renderSidebar({ ...reviewer, companyName })
        expect(screen.getByText(companyName)).toBeInTheDocument()
    })

    it('omits the company name when the user has no connected company', () => {
        renderSidebar({ ...admin, companyName: null })

        expect(screen.queryByText('Apex Logistics Group')).not.toBeInTheDocument()
    })

    it('calls onToggle when the collapse button is clicked', () => {
        const { onToggle } = renderSidebar(admin)

        fireEvent.click(
            screen.getByRole('button', { name: 'Collapse sidebar' }),
        )

        expect(onToggle).toHaveBeenCalledOnce()
    })

    it('shows the expand control when collapsed', () => {
        const { onToggle } = renderSidebar(admin, { collapsed: true })

        fireEvent.click(
            screen.getByRole('button', { name: 'Expand sidebar' }),
        )

        expect(onToggle).toHaveBeenCalledOnce()
    })

    it('renders the mobile overlay when navigation is open', () => {
        const { onMobileClose } = renderSidebar(admin, {
            mobileOpen: true,
        })

        fireEvent.click(
            screen.getByRole('button', { name: 'Close navigation' }),
        )

        expect(onMobileClose).toHaveBeenCalledOnce()
    })

    it('renders the sidebar close button for mobile', () => {
        const { onMobileClose } = renderSidebar(admin, {
            mobileOpen: true,
        })

        fireEvent.click(
            screen.getByRole('button', { name: 'Close sidebar' }),
        )

        expect(onMobileClose).toHaveBeenCalledOnce()
    })
})
