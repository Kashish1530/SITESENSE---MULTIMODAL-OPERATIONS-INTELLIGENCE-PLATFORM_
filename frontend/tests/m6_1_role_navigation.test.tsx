import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import App from '../src/App'
import Sidebar from '../src/components/layout/Sidebar'
import { getRoleConfig } from '../src/data/roles'
import { DEMO_USERS, type DemoUser } from '../src/data/users'
import { toBackendRole, toFrontendRole } from '../src/api/client'

const adminUser = DEMO_USERS.find(u => u.email === 'admin@sitesense.io')!
const managerUser = DEMO_USERS.find(u => u.email === 'manager@sitesense.io')!
const reviewerUser = DEMO_USERS.find(u => u.email === 'reviewer1@sitesense.io')!
const fieldUser = DEMO_USERS.find(u => u.email === 'field1@sitesense.io')!

function signInAs(user: DemoUser) {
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
  localStorage.clear()
  window.location.hash = ''
})

afterEach(() => {
  cleanup()
})

describe('M6.1 Login and Role-Aware Navigation across all four roles', () => {
  it('maps all four backend roles to distinct frontend roles cleanly', () => {
    expect(toFrontendRole('admin')).toBe('admin')
    expect(toFrontendRole('manager')).toBe('manager')
    expect(toFrontendRole('reviewer')).toBe('reviewer')
    expect(toFrontendRole('field')).toBe('employee')

    expect(toBackendRole('admin')).toBe('admin')
    expect(toBackendRole('manager')).toBe('manager')
    expect(toBackendRole('reviewer')).toBe('reviewer')
    expect(toBackendRole('employee')).toBe('field')
  })

  it('gives each of the four roles distinct navigation scoped to permitted actions', () => {
    const adminNav = getRoleConfig('admin').navigation
    const managerNav = getRoleConfig('manager').navigation
    const reviewerNav = getRoleConfig('reviewer').navigation
    const fieldNav = getRoleConfig('employee').navigation

    // 4 distinct navigation arrays
    expect(new Set([
      JSON.stringify(adminNav),
      JSON.stringify(managerNav),
      JSON.stringify(reviewerNav),
      JSON.stringify(fieldNav),
    ]).size).toBe(4)

    // Field user sees upload & own inspections/dashboard/tasks, NOT review queue/team/admin settings
    expect(fieldNav).toContain('Upload')
    expect(fieldNav).toContain('Inspections')
    expect(fieldNav).toContain('My Dashboard')
    expect(fieldNav).not.toContain('Review Queue')
    expect(fieldNav).not.toContain('Team')
    expect(fieldNav).not.toContain('Settings')

    // Reviewer sees Review Queue & Inspections, NOT executive Overview/Upload/Team/Agent Trace/Settings
    expect(reviewerNav[0]).toBe('Review Queue')
    expect(reviewerNav).toContain('Inspections')
    expect(reviewerNav).not.toContain('Overview')
    expect(reviewerNav).not.toContain('Upload')
    expect(reviewerNav).not.toContain('Team')
    expect(reviewerNav).not.toContain('Agent Trace')
    expect(reviewerNav).not.toContain('Settings')

    // Manager sees Overview dashboard & operations, NOT admin Sites & Zones/Settings
    expect(managerNav[0]).toBe('Overview')
    expect(managerNav).not.toContain('Sites & Zones')
    expect(managerNav).not.toContain('Settings')

    // Admin has full Settings & Sites & Zones & Team, without Upload / Review Queue / Agent Trace
    expect(adminNav).toContain('Settings')
    expect(adminNav).toContain('Sites & Zones')
    expect(adminNav).toContain('Team')
    expect(adminNav).not.toContain('Upload')
    expect(adminNav).not.toContain('Review Queue')
    expect(adminNav).not.toContain('Agent Trace')
  })

  it('logging in as field user, reviewer, manager, and admin shows a correspondingly different interface', () => {
    // 1. Field user -> Field Supervisor Dashboard + Upload/My Inspections sidebar
    render(<App />)
    signInAs(fieldUser)
    expect(screen.getByRole('heading', { name: 'Field Supervisor Dashboard' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Upload' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Review Queue' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeInTheDocument()
    cleanup()

    // 2. Reviewer -> Compliance Review Queue landing interface + reviewer sidebar
    sessionStorage.clear()
    render(<App />)
    signInAs(reviewerUser)
    expect(screen.getByRole('heading', { name: 'Compliance Review Queue' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Review Queue' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Overview' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Upload' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Agent Trace' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeInTheDocument()
    cleanup()

    // 3. Manager -> Manager Dashboard + manager sidebar (no Settings / Sites & Zones)
    sessionStorage.clear()
    render(<App />)
    signInAs(managerUser)
    expect(screen.getByText(/Monitor assigned teams, site pass rates, and inspection remediation/i)).toBeInTheDocument()
    expect(screen.getByText('Team Members')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Overview' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sites & Zones' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeInTheDocument()
    cleanup()

    // 4. Admin -> Executive Compliance Overview + Admin-only Settings / Sites & Zones / Team
    sessionStorage.clear()
    render(<App />)
    signInAs(adminUser)
    expect(screen.getByRole('heading', { name: 'Admin Dashboard' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sites & Zones' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Team' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Upload' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Review Queue' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Agent Trace' })).not.toBeInTheDocument()
  })

  it('has no duplicate entries in supervisor navigation', () => {
    const supervisorNav = getRoleConfig('supervisor').navigation
    expect(new Set(supervisorNav).size).toBe(supervisorNav.length)
  })

  it('guards URL hash routing: a role cannot deep-link to a page it cannot access', () => {
    render(<App />)
    signInAs(fieldUser)
    expect(screen.getByRole('heading', { name: 'Field Supervisor Dashboard' })).toBeInTheDocument()

    // Field user deep-links to admin-only Settings via the URL hash.
    act(() => {
      window.location.hash = '#/Settings'
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })

    // Guard redirects to the field user's default page and rewrites the hash.
    expect(screen.getByRole('heading', { name: 'Field Supervisor Dashboard' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeInTheDocument()
    expect(window.location.hash).toBe('#/My%20Dashboard')
    window.location.hash = ''
  })

  it('renders Reviewer role badge and nav list in Sidebar without Settings or Team', () => {
    render(
      <Sidebar
        collapsed={false}
        onToggle={vi.fn()}
        mobileOpen={false}
        onMobileClose={vi.fn()}
        activePage="Review Queue"
        onNavigate={vi.fn()}
        currentUser={reviewerUser}
      />,
    )
    expect(screen.getAllByText('Reviewer').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByRole('button', { name: 'Review Queue' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Team' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Settings' })).not.toBeInTheDocument()
  })
})
