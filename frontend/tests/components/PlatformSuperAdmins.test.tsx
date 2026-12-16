import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import PlatformSuperAdmins from '../../src/components/platform/PlatformSuperAdmins'
import {
  authenticatePlatformAdmin,
  getPlatformSession,
  PLATFORM_SESSION_KEY,
  updatePlatformAdminStatus,
  type PlatformAdminAccount,
} from '../../src/data/platformAdmin'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'
const actor = { id: 'PLATFORM-ADMIN-001', name: 'Owner Admin', email: 'owner@platform.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const TEST_ADMINISTRATORS: PlatformAdminAccount[] = [
  {
    id: 'PLATFORM-ADMIN-001',
    name: 'Owner Admin',
    email: 'owner@platform.demo',
    password: '',
    role: 'super_admin',
    isActive: true,
    isOwner: true,
  },
]
const recordedEvents: NewPlatformAuditEvent[] = []

function Harness() {
  const [administrators, setAdministrators] = useState<PlatformAdminAccount[]>(() =>
    TEST_ADMINISTRATORS.map(admin => ({ ...admin })),
  )
  return <PlatformSuperAdmins admin={actor} administrators={administrators} onAdministratorsChange={setAdministrators} onRecordAuditEvent={event => recordedEvents.push(event)} />
}

function renderPage() {
  return render(<Harness />)
}

function addAdmin(name = 'Taylor Admin', email = 'taylor@platform.demo', password = 'TaylorDemo@2026') {
  fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: name } })
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
}

describe('PlatformSuperAdmins', () => {
  beforeEach(() => {
    sessionStorage.clear()
    vi.restoreAllMocks()
    recordedEvents.length = 0
  })

  afterEach(() => cleanup())

  it('shows the initial platform owner and identifies owner protection', () => {
    renderPage()
    expect(screen.getByText('Owner Admin')).toBeInTheDocument()
    expect(screen.getByText('PLATFORM-ADMIN-001')).toBeInTheDocument()
    expect(screen.getByText('owner@platform.demo')).toBeInTheDocument()
    expect(screen.getByText('Owner')).toBeInTheDocument()
    expect(screen.getByText('Owner protected')).toBeInTheDocument()
    expect(screen.queryByText('PlatformDemo@2026')).not.toBeInTheDocument()
  })

  it('renders the administrators list as stacked cards on mobile only (table preserved on desktop)', () => {
    const { container } = renderPage()

    const table = container.querySelector('table')!
    expect(table.className).toContain('min-w-[760px]')
    expect(table.className).toContain('max-lg:block')
    expect(table.className).toContain('max-lg:min-w-0')
    expect(table.querySelector('thead')!.className).toContain('max-lg:hidden')
    expect(table.querySelector('tbody')!.className).toContain('max-lg:space-y-3')

    const row = table.querySelector('tbody tr')!
    expect(row.className).toContain('max-lg:rounded-xl')
    expect(row.className).toContain('max-lg:border')
    const labels = Array.from(row.querySelectorAll('td[data-label]')).map(td => td.getAttribute('data-label'))
    expect(labels).toEqual(['Administrator', 'ID', 'Email', 'Status'])
    row.querySelectorAll('td[data-label]').forEach(td => {
      expect(td.className).toContain('max-lg:block')
      expect(td.className).toContain('max-lg:before:content-[attr(data-label)]')
    })
  })

  it.each([
    ['name', 'Owner Admin'],
    ['email', 'owner@platform.demo'],
    ['ID', 'PLATFORM-ADMIN-001'],
  ])('searches administrators by %s', (_field, query) => {
    renderPage()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search administrators' }), { target: { value: query } })
    expect(screen.getByText('Owner Admin')).toBeInTheDocument()
    expect(screen.getAllByRole('row')).toHaveLength(2)
  })

  it('filters active and inactive administrators', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPage()
    addAdmin()
    const row = screen.getByText('Taylor Admin').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    fireEvent.click(screen.getByRole('button', { name: 'Active 1' }))
    expect(screen.getByText('Owner Admin')).toBeInTheDocument()
    expect(screen.queryByText('Taylor Admin')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inactive 1' }))
    expect(screen.getByText('Taylor Admin')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'All 2' }))
    expect(screen.getAllByRole('row')).toHaveLength(3)
  })

  it('adds a Super Admin with a generated ID and an in-memory demo credential', () => {
    renderPage()
    addAdmin()
    expect(screen.getByText('PLATFORM-ADMIN-002')).toBeInTheDocument()
    expect(screen.getByText('taylor@platform.demo')).toBeInTheDocument()
    expect(screen.getByText('Total Administrators').parentElement).toHaveTextContent('2')
    expect(screen.queryByText('TaylorDemo@2026')).not.toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({ action: 'administrator_added', actor, targetId: 'PLATFORM-ADMIN-002' })
    expect(JSON.stringify(recordedEvents)).not.toContain('TaylorDemo@2026')
  })

  it('generates sequential unique administrator IDs', () => {
    renderPage()
    addAdmin()
    addAdmin('Casey Admin', 'casey@platform.demo', 'CaseyDemo@2026')
    expect(screen.getByText('PLATFORM-ADMIN-002')).toBeInTheDocument()
    expect(screen.getByText('PLATFORM-ADMIN-003')).toBeInTheDocument()
  })

  it('validates required fields and email format', () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('Administrator name is required.')).toBeInTheDocument()
    expect(screen.getByText('Email is required.')).toBeInTheDocument()
    expect(screen.getByText('Demo password is required.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'invalid-email' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(0)
  })

  it('rejects duplicate email addresses case-insensitively', () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Duplicate Owner' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'OWNER@PLATFORM.DEMO' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'SomeDemo@2026' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('A platform administrator with this email already exists.')).toBeInTheDocument()
  })

  it('edits the owner while preserving its ID and owner flag', () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Edit Owner Admin' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Owner Admin Updated' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    const row = screen.getByText('Owner Admin Updated').closest('tr')!
    expect(row).toHaveTextContent('PLATFORM-ADMIN-001')
    expect(within(row).getByText('Owner')).toBeInTheDocument()
    expect(within(row).getByText('Owner protected')).toBeInTheDocument()
    expect(recordedEvents[0]).toMatchObject({ action: 'administrator_edited', actor, targetId: 'PLATFORM-ADMIN-001' })
  })

  it('does not allow the owner to be deactivated', () => {
    const result = updatePlatformAdminStatus(TEST_ADMINISTRATORS, 'PLATFORM-ADMIN-001', false)
    expect(result.error).toBe('owner_protected')
    expect(result.administrators[0].isActive).toBe(true)
  })

  it('protects the last active administrator', () => {
    const onlyActive: PlatformAdminAccount[] = [
      { ...TEST_ADMINISTRATORS[0], isActive: false },
      { ...TEST_ADMINISTRATORS[0], id: 'PLATFORM-ADMIN-002', name: 'Taylor Admin', isOwner: false },
    ]
    const result = updatePlatformAdminStatus(onlyActive, 'PLATFORM-ADMIN-002', false)
    expect(result.error).toBe('last_active')
    expect(result.administrators[1].isActive).toBe(true)
  })

  it('deactivates and reactivates non-owner administrators without deleting them', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPage()
    addAdmin()
    let row = screen.getByText('Taylor Admin').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    expect(screen.getByText('Inactive Administrators').parentElement).toHaveTextContent('1')
    row = screen.getByText('Taylor Admin').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Reactivate' }))
    expect(screen.getByText('Active Administrators').parentElement).toHaveTextContent('2')
    expect(screen.getByText('Taylor Admin')).toBeInTheDocument()
    expect(recordedEvents.map(event => event.action)).toEqual(['administrator_added', 'administrator_deactivated', 'administrator_reactivated'])
  })

  it('authenticates active administrators and rejects inactive ones', () => {
    const account = { ...TEST_ADMINISTRATORS[0], id: 'PLATFORM-ADMIN-002', name: 'Taylor Admin', email: 'taylor@platform.demo', password: 'TaylorDemo@2026', isOwner: false }
    expect(authenticatePlatformAdmin('TAYLOR@PLATFORM.DEMO', account.password, [account])?.id).toBe(account.id)
    expect(authenticatePlatformAdmin(account.email, account.password, [{ ...account, isActive: false }])).toBeNull()
  })

  it('restores only active registry identities and rejects malformed or credential-bearing sessions', () => {
    const secondary = { ...TEST_ADMINISTRATORS[0], id: 'PLATFORM-ADMIN-002', name: 'Taylor Admin', email: 'taylor@platform.demo', password: 'TaylorDemo@2026', isOwner: false }
    const identity = { id: secondary.id, name: secondary.name, email: secondary.email, role: secondary.role, isActive: true, isOwner: false }
    sessionStorage.setItem(PLATFORM_SESSION_KEY, JSON.stringify(identity))
    expect(getPlatformSession([secondary])).toEqual(identity)
    expect(sessionStorage.getItem(PLATFORM_SESSION_KEY)).not.toContain('TaylorDemo@2026')

    sessionStorage.setItem(PLATFORM_SESSION_KEY, JSON.stringify({ ...identity, password: secondary.password }))
    expect(getPlatformSession([secondary])).toBeNull()
    expect(sessionStorage.getItem(PLATFORM_SESSION_KEY)).toBeNull()

    sessionStorage.setItem(PLATFORM_SESSION_KEY, '{bad json')
    expect(getPlatformSession([secondary])).toBeNull()
    expect(sessionStorage.getItem(PLATFORM_SESSION_KEY)).toBeNull()
  })
})
