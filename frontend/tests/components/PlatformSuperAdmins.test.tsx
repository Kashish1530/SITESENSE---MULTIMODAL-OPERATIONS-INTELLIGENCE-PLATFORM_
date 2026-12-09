import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

const actor = { id: 'PLATFORM-ADMIN-001', name: 'Morgan Ellis', email: 'platform-admin@sitesense.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const TEST_ADMINISTRATORS: PlatformAdminAccount[] = [
  {
    id: 'PLATFORM-ADMIN-001',
    name: 'Morgan Ellis',
    email: 'platform-admin@sitesense.demo',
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
  const [first, ...rest] = name.trim().split(/\s+/)
  fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
  fireEvent.change(screen.getByLabelText('First name'), { target: { value: first } })
  fireEvent.change(screen.getByLabelText('Last name'), { target: { value: rest.join(' ') } })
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
    expect(screen.getByText('Morgan Ellis')).toBeInTheDocument()
    expect(screen.getByText('PLATFORM-ADMIN-001')).toBeInTheDocument()
    expect(screen.getByText('platform-admin@sitesense.demo')).toBeInTheDocument()
    expect(screen.getByText('Owner')).toBeInTheDocument()
    expect(screen.getByText('Owner protected')).toBeInTheDocument()
    expect(screen.queryByText('PlatformDemo@2026')).not.toBeInTheDocument()
  })

  it.each([
    ['name', 'Morgan Ellis'],
    ['email', 'platform-admin@sitesense.demo'],
    ['ID', 'PLATFORM-ADMIN-001'],
  ])('searches administrators by %s', (_field, query) => {
    renderPage()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search administrators' }), { target: { value: query } })
    expect(screen.getByText('Morgan Ellis')).toBeInTheDocument()
    expect(screen.getAllByRole('row')).toHaveLength(2)
  })

  it('filters active and inactive administrators', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPage()
    addAdmin()
    expect(await screen.findByText('Taylor Admin')).toBeInTheDocument()
    const row = screen.getByText('Taylor Admin').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Active 1' })).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Active 1' }))
    expect(screen.getByText('Morgan Ellis')).toBeInTheDocument()
    expect(screen.queryByText('Taylor Admin')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inactive 1' }))
    expect(screen.getByText('Taylor Admin')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'All 2' }))
    expect(screen.getAllByRole('row')).toHaveLength(3)
  })

  it('adds a Super Admin with a generated ID and does not expose password', async () => {
    renderPage()
    addAdmin()
    expect(await screen.findByText('PLATFORM-ADMIN-002')).toBeInTheDocument()
    expect(screen.getByText('taylor@platform.demo')).toBeInTheDocument()
    expect(screen.getByText('Total Administrators').parentElement).toHaveTextContent('2')
    expect(screen.queryByText('TaylorDemo@2026')).not.toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({ action: 'administrator_added', actor, targetId: 'PLATFORM-ADMIN-002' })
    expect(JSON.stringify(recordedEvents)).not.toContain('TaylorDemo@2026')
  })

  it('generates sequential unique administrator IDs', async () => {
    renderPage()
    addAdmin()
    expect(await screen.findByText('PLATFORM-ADMIN-002')).toBeInTheDocument()
    addAdmin('Casey Admin', 'casey@platform.demo', 'CaseyDemo@2026')
    expect(await screen.findByText('PLATFORM-ADMIN-003')).toBeInTheDocument()
  })

  it('validates required fields and email format', () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('Administrator name is required.')).toBeInTheDocument()
    expect(screen.getByText('Email is required.')).toBeInTheDocument()
    expect(screen.getByText('Password is required.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'invalid-email' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(0)
  })

  it('rejects duplicate email addresses case-insensitively', () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))
    fireEvent.change(screen.getByLabelText('First name'), { target: { value: 'Duplicate' } })
    fireEvent.change(screen.getByLabelText('Last name'), { target: { value: 'Owner' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'PLATFORM-ADMIN@SITESENSE.DEMO' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'SomeDemo@2026' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))
    expect(screen.getByText('A platform administrator with this email already exists.')).toBeInTheDocument()
  })

  it('edits the owner while preserving its ID and owner flag', async () => {
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Edit Morgan Ellis' }))
    fireEvent.change(screen.getByLabelText('Last name'), { target: { value: 'Ellis Owner' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    const row = (await screen.findByText('Morgan Ellis Owner')).closest('tr')!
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

  it('deactivates and reactivates non-owner administrators without deleting them', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPage()
    addAdmin()
    let row = (await screen.findByText('Taylor Admin')).closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    await waitFor(() => expect(screen.getByText('Inactive Administrators').parentElement).toHaveTextContent('1'))
    row = screen.getByText('Taylor Admin').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Reactivate' }))
    await waitFor(() => expect(screen.getByText('Active Administrators').parentElement).toHaveTextContent('2'))
    expect(screen.getByText('Taylor Admin')).toBeInTheDocument()
    expect(recordedEvents.map(event => event.action)).toEqual(['administrator_added', 'administrator_deactivated', 'administrator_reactivated'])
  })

  it('captures users table fields (without phone number), toggles password visibility, and supports Delete alongside Deactivate', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const deleteSpy = vi.fn().mockResolvedValue(undefined)
    function ExtendedHarness() {
      const [admins, setAdmins] = useState<PlatformAdminAccount[]>(() =>
        TEST_ADMINISTRATORS.map(a => ({ ...a })),
      )
      return (
        <PlatformSuperAdmins
          admin={actor}
          administrators={admins}
          onAdministratorsChange={setAdmins}
          onDeleteAdmin={deleteSpy}
          onRecordAuditEvent={event => recordedEvents.push(event)}
        />
      )
    }

    render(<ExtendedHarness />)
    fireEvent.click(screen.getByRole('button', { name: 'Add Super Admin' }))

    expect(screen.queryByLabelText(/phone/i)).not.toBeInTheDocument()
    const pwInput = screen.getByLabelText('Password') as HTMLInputElement
    expect(pwInput.type).toBe('password')
    fireEvent.click(screen.getByRole('button', { name: 'Show password' }))
    expect(pwInput.type).toBe('text')

    fireEvent.change(screen.getByLabelText('First name'), { target: { value: 'Taylor' } })
    fireEvent.change(screen.getByLabelText('Last name'), { target: { value: 'Admin' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'taylor@platform.demo' } })
    fireEvent.change(pwInput, { target: { value: 'TaylorDemo@2026' } })
    fireEvent.change(screen.getByLabelText('Gender'), { target: { value: 'Female' } })
    fireEvent.change(screen.getByLabelText('Company name (optional)'), { target: { value: 'SiteSense HQ' } })
    fireEvent.change(screen.getByLabelText('City (optional)'), { target: { value: 'Pune' } })
    fireEvent.change(screen.getByLabelText('State (optional)'), { target: { value: 'Maharashtra' } })
    fireEvent.change(screen.getByLabelText('Country (optional)'), { target: { value: 'India' } })
    fireEvent.change(screen.getByLabelText('Pincode (optional)'), { target: { value: '411001' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Administrator' }))

    const row = (await screen.findByText('Taylor Admin')).closest('tr')!
    expect(row).toHaveTextContent('Pune, Maharashtra, India')
    expect(row).toHaveTextContent('Morgan Ellis')
    expect(within(row).getByRole('button', { name: 'Deactivate' })).toBeInTheDocument()
    fireEvent.click(within(row).getByRole('button', { name: 'Delete Taylor Admin' }))

    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith('PLATFORM-ADMIN-002'))
    expect(screen.queryByText('Taylor Admin')).not.toBeInTheDocument()
    expect(recordedEvents.at(-1)?.action).toBe('administrator_deleted')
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
