
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'

import App from '../src/App'
import { DEMO_USERS, type DemoUser } from '../src/data/users'

const appTestMocks = vi.hoisted(() => ({
    deactivateEmployee: null as null | ((userId: string) => void),
}))

vi.mock('../src/components/layout/AppLayout', () => ({
    default: ({
        children,
        activePage,
        onNavigate,
        currentUser,
        actualUser,
        isPreviewMode,
        onExitPreview,
        onLogout,
    }: {
        children: ReactNode
        activePage: string
        onNavigate: (page: string) => void
        currentUser: DemoUser
        actualUser: DemoUser
        isPreviewMode: boolean
        onExitPreview: () => void
        onLogout: () => void
    }) => (
        <div>
            <div data-testid="active-page">{activePage}</div>
            <div data-testid="current-user">{currentUser.id}</div>
            <div data-testid="actual-user">{actualUser.id}</div>

            <button onClick={() => onNavigate('Overview')}>Overview</button>
            <button onClick={() => onNavigate('Team')}>Team</button>
            <button onClick={() => onNavigate('Inspections')}>Inspections</button>
            <button onClick={() => onNavigate('Settings')}>Settings</button>
            <button onClick={() => onNavigate('Sites & Zones')}>Sites & Zones</button>
            <button onClick={() => onNavigate('Upload')}>Upload</button>
            <button onClick={() => onNavigate('Review Queue')}>Review Queue</button>
            <button onClick={() => onNavigate('My Tasks')}>My Tasks</button>
            <button onClick={() => onNavigate('Intelligence Chat')}>Intelligence Chat</button>
            <button onClick={() => onNavigate('Agent Trace')}>Agent Trace</button>
            <button onClick={onLogout}>Logout</button>

            {isPreviewMode && (
                <button onClick={onExitPreview}>Exit Preview</button>
            )}

            {children}
        </div>
    ),
}))

vi.mock('../src/components/dashboard/Overview', () => ({
    default: () => <div data-testid="admin-dashboard">Admin Overview</div>,
}))

vi.mock('../src/components/dashboard/SupervisorDashboard', () => ({
    default: () => (
        <div data-testid="supervisor-dashboard">Supervisor Dashboard</div>
    ),
}))

vi.mock('../src/components/dashboard/ManagerDashboard', () => ({
    default: () => <div data-testid="manager-dashboard">Manager Dashboard</div>,
}))

vi.mock('../src/components/dashboard/EmployeeDashboard', () => ({
    default: () => (
        <div data-testid="employee-dashboard">Employee Dashboard</div>
    ),
}))

vi.mock('../src/components/inspections/InspectionDashboard', () => ({
    default: () => (
        <div data-testid="inspection-dashboard">Inspection Workspace</div>
    ),
}))

vi.mock('../src/components/zones/SitesZonesPage', () => ({
    default: ({ currentUser }: { currentUser: DemoUser }) => (
        <div data-testid="sites-zones-page">
            {currentUser.role} Sites & Zones
        </div>
    ),
}))

vi.mock('../src/components/dashboard/TeamManagement', () => ({
    default: ({
        onPreviewUser,
        onDeactivateEmployee,
    }: {
        onPreviewUser: (user: DemoUser) => void
        onDeactivateEmployee: (userId: string) => void
    }) => {
        appTestMocks.deactivateEmployee = onDeactivateEmployee

        return (
            <div data-testid="team-management">
                <button
                    onClick={() =>
                        onPreviewUser({
                            id: 'USER-011',
                            role: 'employee',
                            isActive: true,
                        } as DemoUser)
                    }
                >
                    Preview employee
                </button>

                <button onClick={() => onDeactivateEmployee('USER-011')}>
                    Deactivate preview employee
                </button>
            </div>
        )
    },
}))

const admin = DEMO_USERS.find(user => user.role === 'admin')!
const employee = DEMO_USERS.find(user => user.id === 'USER-011')!
const supervisor = DEMO_USERS.find(user => user.role === 'supervisor')!
const manager = DEMO_USERS.find(user => user.role === 'manager')!

function loginAs(user: DemoUser) {
    fireEvent.change(screen.getByLabelText('Email or Employee ID'), {
        target: { value: user.email },
    })

    fireEvent.change(screen.getByLabelText('Password'), {
        target: { value: user.password },
    })

    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

beforeEach(() => {
    sessionStorage.clear()
    appTestMocks.deactivateEmployee = null
})

afterEach(() => {
    cleanup()
})

describe('App integration', () => {
    it('shows the login screen when no session exists', () => {
        render(<App />)

        expect(
            screen.getByRole('heading', { name: 'Company login' }),
        ).toBeInTheDocument()
    })

    it('logs in an admin and displays the admin dashboard', () => {
        render(<App />)

        loginAs(admin)

        expect(screen.getByTestId('admin-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(admin.id)
        expect(sessionStorage.getItem('sitesense_demo_session')).toBe(admin.id)
    })

    it('displays an error for invalid credentials', () => {
        render(<App />)

        fireEvent.change(screen.getByLabelText('Email or Employee ID'), {
            target: { value: admin.email },
        })

        fireEvent.change(screen.getByLabelText('Password'), {
            target: { value: 'incorrect-password' },
        })

        fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

        expect(screen.getByRole('alert')).toHaveTextContent(
            'Invalid email, employee ID or password.',
        )

        expect(sessionStorage.getItem('sitesense_demo_session')).toBeNull()
    })

    it('logs in an employee and displays the employee dashboard', () => {
        render(<App />)

        loginAs(employee)

        expect(screen.getByTestId('employee-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
    })

    it('restores an existing admin session', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        expect(screen.getByTestId('admin-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(admin.id)
    })

    it('restores an employee session to the employee landing page', () => {
        sessionStorage.setItem('sitesense_demo_session', employee.id)

        render(<App />)

        expect(screen.getByTestId('employee-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
    })

    it('clears an invalid stored session and displays login', () => {
        sessionStorage.setItem('sitesense_demo_session', 'UNKNOWN-USER')

        render(<App />)

        expect(
            screen.getByRole('heading', { name: 'Company login' }),
        ).toBeInTheDocument()

        expect(sessionStorage.getItem('sitesense_demo_session')).toBeNull()
    })

    it('logs out and clears the session', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Logout' }))

        expect(
            screen.getByRole('heading', { name: 'Company login' }),
        ).toBeInTheDocument()

        expect(sessionStorage.getItem('sitesense_demo_session')).toBeNull()
    })

    it('allows an admin to preview an employee', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))
        fireEvent.click(screen.getByRole('button', { name: 'Preview employee' }))

        expect(screen.getByTestId('employee-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(employee.id)
        expect(screen.getByTestId('actual-user')).toHaveTextContent(admin.id)
        expect(
            screen.getByRole('button', { name: 'Exit Preview' }),
        ).toBeInTheDocument()
    })

    it('exits employee preview and returns to the admin dashboard', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))
        fireEvent.click(screen.getByRole('button', { name: 'Preview employee' }))
        fireEvent.click(screen.getByRole('button', { name: 'Exit Preview' }))

        expect(screen.getByTestId('admin-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(admin.id)
        expect(sessionStorage.getItem('sitesense_demo_session')).toBe(admin.id)
    })

    it('exits preview when the previewed employee is deactivated', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))

        expect(appTestMocks.deactivateEmployee).toBeTypeOf('function')

        fireEvent.click(screen.getByRole('button', { name: 'Preview employee' }))

        act(() => {
            appTestMocks.deactivateEmployee?.('USER-011')
        })

        expect(screen.getByTestId('admin-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(admin.id)
        expect(sessionStorage.getItem('sitesense_demo_session')).toBe(admin.id)
    })

    it('does not allow an employee to navigate directly to Team', () => {
        sessionStorage.setItem('sitesense_demo_session', employee.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
        expect(screen.getByTestId('employee-dashboard')).toBeInTheDocument()
        expect(screen.queryByTestId('team-management')).not.toBeInTheDocument()
    })

    it('does not allow an employee to navigate directly to Settings', () => {
        sessionStorage.setItem('sitesense_demo_session', employee.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Settings' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
    })

    it('does not allow a supervisor to navigate directly to Settings', () => {
        sessionStorage.setItem('sitesense_demo_session', supervisor.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Settings' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.getByTestId('supervisor-dashboard')).toBeInTheDocument()
    })

    it('does not allow a manager to navigate directly to Settings', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Settings' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.getByTestId('manager-dashboard')).toBeInTheDocument()
    })

    it('allows an admin to navigate to Settings', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Settings' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Settings')
        expect(screen.getByRole('button', { name: 'Save Settings' })).toBeInTheDocument()
    })

    it('does not grant admin navigation permissions during employee preview', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))
        fireEvent.click(screen.getByRole('button', { name: 'Preview employee' }))

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
        expect(screen.getByTestId('current-user')).toHaveTextContent(employee.id)
        expect(screen.getByTestId('actual-user')).toHaveTextContent(admin.id)
        expect(screen.queryByTestId('team-management')).not.toBeInTheDocument()
    })

    it('does not include or render the removed dedicated Search page', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        expect(screen.queryByRole('button', { name: 'Search' })).not.toBeInTheDocument()
        expect(screen.queryByTestId('employee-search')).not.toBeInTheDocument()
    })

    it('opens the inspection workspace with the authenticated user', () => {
        sessionStorage.setItem('sitesense_demo_session', supervisor.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Inspections' }))

        expect(screen.getByTestId('inspection-dashboard')).toBeInTheDocument()
        expect(screen.getByTestId('current-user')).toHaveTextContent(supervisor.id)
    })

    it('allows an admin to open Sites & Zones', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Sites & Zones' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Sites & Zones')
        expect(screen.getByTestId('sites-zones-page')).toHaveTextContent('admin Sites & Zones')
    })

    it('allows a supervisor to open Sites & Zones', () => {
        sessionStorage.setItem('sitesense_demo_session', supervisor.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Sites & Zones' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Sites & Zones')
        expect(screen.getByTestId('sites-zones-page')).toHaveTextContent('supervisor Sites & Zones')
    })

    it('blocks a manager from opening Sites & Zones', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Sites & Zones' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.queryByTestId('sites-zones-page')).not.toBeInTheDocument()
    })

    it('blocks an employee from opening Sites & Zones', () => {
        sessionStorage.setItem('sitesense_demo_session', employee.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Sites & Zones' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('My Dashboard')
        expect(screen.queryByTestId('sites-zones-page')).not.toBeInTheDocument()
    })

    it('does not allow a manager to navigate to Upload because it is excluded from manager navigation', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Upload' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.getByTestId('manager-dashboard')).toBeInTheDocument()
    })

    it('allows a field supervisor (employee role) to open Intelligence Chat', () => {
        sessionStorage.setItem('sitesense_demo_session', employee.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Intelligence Chat' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Intelligence Chat')
    })

    it('pushes a history entry on navigate so Back returns to the previous page instead of exiting', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        const pushSpy = vi.spyOn(window.history, 'pushState')
        fireEvent.click(screen.getByRole('button', { name: 'Team' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Team')
        expect(pushSpy).toHaveBeenCalledWith(null, '', '#/Team')
        pushSpy.mockRestore()

        // Simulate mobile/browser Back: the browser restores the previous
        // entry's hash and fires popstate/hashchange.
        act(() => {
            window.history.replaceState(null, '', '#/Overview')
            window.dispatchEvent(new PopStateEvent('popstate'))
            window.dispatchEvent(new HashChangeEvent('hashchange'))
        })

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
    })

    it('preserves active Intelligence Chat state when switching between tabs', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Intelligence Chat' }))
        const chatBox = screen.getByPlaceholderText(/Ask about an inspection/i) as HTMLTextAreaElement
        fireEvent.change(chatBox, { target: { value: 'Ongoing safety check' } })
        expect(chatBox.value).toBe('Ongoing safety check')

        // Switch away to Inspections and back
        fireEvent.click(screen.getByRole('button', { name: 'Inspections' }))
        expect(screen.getByTestId('inspection-dashboard')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Intelligence Chat' }))
        expect((screen.getByPlaceholderText(/Ask about an inspection/i) as HTMLTextAreaElement).value).toBe('Ongoing safety check')
    })

    it('preserves active Upload page selected files and state when switching between tabs', () => {
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-supervisor-upload')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
        sessionStorage.setItem('sitesense_demo_session', supervisor.id)

        const { container } = render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Upload' }))
        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        const imgFile = new File(['img-data'], 'site-helmet.png', { type: 'image/png' })
        fireEvent.change(fileInput, { target: { files: [imgFile] } })
        expect(screen.getByText('site-helmet.png')).toBeInTheDocument()

        // Navigate away to Inspections and back to Upload
        fireEvent.click(screen.getByRole('button', { name: 'Inspections' }))
        expect(screen.getByTestId('inspection-dashboard')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Upload' }))
        expect(screen.getByText('site-helmet.png')).toBeInTheDocument()
    })

    it('allows a manager to preview a direct-report team member and return cleanly', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Team' }))
        fireEvent.click(screen.getByRole('button', { name: 'Preview employee' }))

        expect(screen.getByRole('button', { name: 'Exit Preview' })).toBeInTheDocument()
        expect(screen.getByTestId('employee-dashboard')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Exit Preview' }))
        expect(screen.getByTestId('manager-dashboard')).toBeInTheDocument()
    })

    it('does not allow a manager to navigate to Agent Trace because it is excluded from manager navigation', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Agent Trace' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.getByTestId('manager-dashboard')).toBeInTheDocument()
    })

    it('does not allow a manager to navigate to Review Queue because it is excluded from manager navigation', () => {
        sessionStorage.setItem('sitesense_demo_session', manager.id)

        render(<App />)

        fireEvent.click(screen.getByRole('button', { name: 'Review Queue' }))

        expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
        expect(screen.getByTestId('manager-dashboard')).toBeInTheDocument()
    })

    it('does not allow an admin to navigate to Upload, Review Queue, or Agent Trace', () => {
        sessionStorage.setItem('sitesense_demo_session', admin.id)

        render(<App />)

        for (const blockedPage of ['Upload', 'Review Queue', 'Agent Trace']) {
            fireEvent.click(screen.getByRole('button', { name: blockedPage }))
            expect(screen.getByTestId('active-page')).toHaveTextContent('Overview')
            expect(screen.getByTestId('admin-dashboard')).toBeInTheDocument()
        }
    })
})
