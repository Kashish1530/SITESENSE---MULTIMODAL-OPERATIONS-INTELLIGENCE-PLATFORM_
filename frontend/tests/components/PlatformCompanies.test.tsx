import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import PlatformCompanies from '../../src/components/platform/PlatformCompanies'
import { type PlatformCompany } from '../../src/data/platformCompanies'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'
import type { PlatformCompanyAdminInvitation } from '../../src/data/platformCompanyInvitations'
const actor = { id: 'PLATFORM-ADMIN-001', name: 'Owner Admin', email: 'owner@platform.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const TEST_COMPANIES: PlatformCompany[] = [
  {
    id: 'PLATFORM-COMPANY-001',
    serialNo: 1,
    name: 'Northstar Logistics Group',
    code: 'NORTHSTAR',
    contactPerson: 'Avery Thompson',
    contactEmail: 'avery.thompson@northstar.demo',
    country: 'United States',
    state: 'Washington',
    city: 'Seattle',
    pincode: '98101',
    userId: 'ADMIN-001',
    createdDate: '2025-01-15',
    siteCount: 12,
  },
  {
    id: 'PLATFORM-COMPANY-002',
    serialNo: 2,
    name: 'Apex Construction Partners',
    code: 'APEX',
    contactPerson: 'Jordan Patel',
    contactEmail: 'jordan.patel@apexbuild.demo',
    country: 'United States',
    state: 'Colorado',
    city: 'Denver',
    pincode: '80202',
    userId: 'ADMIN-002',
    createdDate: '2025-04-02',
    siteCount: 8,
  },
  {
    id: 'PLATFORM-COMPANY-003',
    serialNo: 3,
    name: 'BluePeak Cold Storage',
    code: 'BLUEPEAK',
    contactPerson: 'Riley Chen',
    contactEmail: 'riley.chen@bluepeak.demo',
    country: 'United States',
    state: 'Illinois',
    city: 'Chicago',
    pincode: '60607',
    userId: null,
    createdDate: '2025-07-19',
    siteCount: 5,
  },
  {
    id: 'PLATFORM-COMPANY-004',
    serialNo: 4,
    name: 'Cedarline Manufacturing',
    code: 'CEDARLINE',
    contactPerson: 'Samira Hassan',
    contactEmail: 'samira.hassan@cedarline.demo',
    country: 'United States',
    state: 'Michigan',
    city: 'Detroit',
    pincode: '48201',
    userId: null,
    createdDate: '2025-09-28',
    siteCount: 3,
  },
]
const recordedEvents: NewPlatformAuditEvent[] = []
const FIXED_NOW = new Date('2026-06-01T12:00:00.000Z')

type DeliveryResult = {
  sent: boolean
  success: boolean
  error: string | null
  status: string
  expires_at?: string | null
}

const DEFAULT_DELIVERY: DeliveryResult = {
  sent: true, success: true, error: null, status: 'sent',
  expires_at: '2026-06-08T12:00:00.000Z',
}

function Harness({ sendImpl, withAdminUsers = false }: { sendImpl?: () => Promise<DeliveryResult>; withAdminUsers?: boolean } = {}) {
  const [companies, setCompanies] = useState<PlatformCompany[]>(() => TEST_COMPANIES.map(company => ({ ...company })))
  const [invitations, setInvitations] = useState<PlatformCompanyAdminInvitation[]>([])
  const sendInvitation = vi.fn().mockImplementation(sendImpl ?? (() => Promise.resolve(DEFAULT_DELIVERY)))
  const adminUsers = withAdminUsers
    ? [
      {
        id: 'ADMIN-UUID-99',
        serialNo: 12,
        name: 'Devon Patel',
        email: 'devon.patel@northstar.demo',
        country: 'United Kingdom',
        state: 'Greater London',
        city: 'London',
        pincode: 'EC2A 4NE',
      },
    ]
    : []
  return <PlatformCompanies admin={actor} companies={companies} adminUsers={adminUsers} invitations={invitations} onInvitationsChange={setInvitations} invitationValidityDays={7} dateFormat="DD-MM-YYYY" now={() => new Date(FIXED_NOW)} onCompaniesChange={setCompanies} onRecordAuditEvent={event => { recordedEvents.push(event) }} onSendInvitation={sendInvitation} />
}

function renderCompanies(sendImpl?: () => Promise<DeliveryResult>, withAdminUsers = false) {
  return render(<Harness sendImpl={sendImpl} withAdminUsers={withAdminUsers} />)
}

function openAddForm() {
  fireEvent.click(screen.getByRole('button', { name: 'Add Company' }))
}

function fillRequiredFields(overrides: Partial<Record<'Company name' | 'Company code' | 'Contact person' | 'Contact email', string>> = {}) {
  const values = {
    'Company name': 'Summit Demo Group',
    'Company code': ' summit ',
    'Contact person': 'Taylor Rivera',
    'Contact email': 'TAYLOR@SUMMIT.DEMO',
    ...overrides,
  }
  for (const [label, value] of Object.entries(values)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  }
}

describe('PlatformCompanies', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    recordedEvents.length = 0
  })

  afterEach(() => {
    cleanup()
  })

  it('renders the four initial companies and registry totals', () => {
    renderCompanies()
    for (const company of TEST_COMPANIES) {
      expect(screen.getByText(company.name)).toBeInTheDocument()
      expect(screen.getByText(company.code)).toBeInTheDocument()
      expect(screen.getByText(company.contactEmail)).toBeInTheDocument()
    }
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')
    expect(screen.getByText('Assigned Admins').parentElement).toHaveTextContent('2')
    expect(screen.getByText('Total Sites').parentElement).toHaveTextContent('28')
  })

  it('renders the companies list as stacked cards on mobile only (table preserved on desktop)', () => {
    const { container } = renderCompanies()

    const table = container.querySelector('table')!
    expect(table.className).toContain('min-w-[1120px]')
    expect(table.className).toContain('max-lg:block')
    expect(table.className).toContain('max-lg:min-w-0')
    expect(table.querySelector('thead')!.className).toContain('max-lg:hidden')
    expect(table.querySelector('tbody')!.className).toContain('max-lg:space-y-3')

    const row = table.querySelector('tbody tr')!
    expect(row.className).toContain('max-lg:rounded-xl')
    expect(row.className).toContain('max-lg:border')
    const labels = Array.from(row.querySelectorAll('td[data-label]')).map(td => td.getAttribute('data-label'))
    expect(labels).toEqual(['Serial No', 'Company', 'Code', 'Assigned Admin', 'Contact Email', 'Country', 'State', 'City', 'Pincode', 'Sites'])
    row.querySelectorAll('td[data-label]').forEach(td => {
      expect(td.className).toContain('max-lg:block')
      expect(td.className).toContain('max-lg:before:content-[attr(data-label)]')
    })
  })

  it.each([
    ['company name', 'Northstar Logistics'],
    ['company code', 'cedarline'],
    ['contact email', 'riley.chen@bluepeak.demo'],
  ])('searches by %s', (_field, query) => {
    renderCompanies()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search companies' }), { target: { value: query } })
    expect(screen.getByText(query.toLowerCase().includes('northstar') ? 'Northstar Logistics Group' : query.toLowerCase() === 'cedarline' ? 'Cedarline Manufacturing' : 'BluePeak Cold Storage')).toBeInTheDocument()
    expect(screen.getAllByRole('row')).toHaveLength(2)
  })

  it('auto-fills contact and location fields when assigning an existing admin', () => {
    renderCompanies(undefined, true)
    openAddForm()
    fireEvent.change(screen.getByLabelText('Company name'), { target: { value: 'Orion Logistics' } })
    fireEvent.change(screen.getByLabelText('Company code'), { target: { value: 'ORION' } })
    fireEvent.change(screen.getByLabelText('Assign company admin'), { target: { value: 'ADMIN-UUID-99' } })
    expect((screen.getByLabelText('Contact person') as HTMLInputElement).value).toBe('Devon Patel')
    expect((screen.getByLabelText('Contact email') as HTMLInputElement).value).toBe('devon.patel@northstar.demo')
    expect((screen.getByLabelText('Country') as HTMLInputElement).value).toBe('United Kingdom')
    expect((screen.getByLabelText('State') as HTMLInputElement).value).toBe('Greater London')
    expect((screen.getByLabelText('City') as HTMLInputElement).value).toBe('London')
    expect((screen.getByLabelText('Pincode') as HTMLInputElement).value).toBe('EC2A 4NE')
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('Orion Logistics')).toBeInTheDocument()
    expect(screen.getByText('Devon Patel')).toBeInTheDocument()
  })

  it('shows an empty state when no company matches', () => {
    renderCompanies()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search companies' }), { target: { value: 'no-match' } })
    expect(screen.getByText('No companies found')).toBeInTheDocument()
  })

  it('adds a company with a normalized code and email', () => {
    renderCompanies()
    openAddForm()
    fillRequiredFields()
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('Summit Demo Group')).toBeInTheDocument()
    expect(screen.getByText('SUMMIT')).toBeInTheDocument()
    expect(screen.getByText('taylor@summit.demo')).toBeInTheDocument()
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('5')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({ action: 'company_created', actor, targetType: 'Company', targetName: 'Summit Demo Group' })
  })

  it('requires all mandatory fields', () => {
    renderCompanies()
    openAddForm()
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('Company name is required.')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(0)
    expect(screen.getByText('Company code is required.')).toBeInTheDocument()
    expect(screen.getByText('Contact person is required.')).toBeInTheDocument()
    expect(screen.getByText('Contact email is required.')).toBeInTheDocument()
  })

  it('rejects an invalid email address', () => {
    renderCompanies()
    openAddForm()
    fillRequiredFields({ 'Contact email': 'invalid-email' })
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('Enter a valid email address.')).toBeInTheDocument()
  })

  it('rejects duplicate codes case-insensitively', () => {
    renderCompanies()
    openAddForm()
    fillRequiredFields({ 'Company code': 'northstar' })
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('A company with this code already exists.')).toBeInTheDocument()
  })

  it('rejects duplicate contact emails case-insensitively', () => {
    renderCompanies()
    openAddForm()
    fillRequiredFields({ 'Contact email': 'AVERY.THOMPSON@NORTHSTAR.DEMO' })
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(screen.getByText('A company with this contact email already exists.')).toBeInTheDocument()
  })

  it('shows all company details and returns to the list', () => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: 'View Northstar Logistics Group' }))
    expect(screen.getByRole('heading', { name: 'Northstar Logistics Group' })).toBeInTheDocument()
    for (const value of ['#001', 'NORTHSTAR', 'Avery Thompson', 'avery.thompson@northstar.demo', 'United States', 'Washington', 'Seattle', '98101', '15-01-2025']) {
      expect(screen.getByText(value)).toBeInTheDocument()
    }
    fireEvent.click(screen.getByRole('button', { name: 'Back to companies' }))
    expect(screen.getByRole('heading', { name: 'Companies' })).toBeInTheDocument()
  })

  it.each([
    'Northstar Logistics Group',
    'Cedarline Manufacturing',
  ])('edits %s information and records audit trail', (companyName) => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: `Edit ${companyName}` }))
    fireEvent.change(screen.getByLabelText('Company name'), { target: { value: `${companyName} Updated` } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByText(`${companyName} Updated`)).toBeInTheDocument()
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('company_edited')
  })

  it('creates a Company Admin invitation using the configured expiry and records its actor with delivery status', async () => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: 'View Northstar Logistics Group' }))
    fireEvent.click(screen.getByRole('button', { name: 'Invite Company Admin' }))
    fireEvent.change(screen.getByLabelText('Invitee name'), { target: { value: 'Jamie Admin' } })
    fireEvent.change(screen.getByLabelText('Invitee email'), { target: { value: 'JAMIE@NORTHSTAR.DEMO' } })
    expect(screen.getByText(/secure password to activate/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Create Invitation' }))

    // Creation awaits the delivery call before rendering the invitation.
    expect(await screen.findByText('Jamie Admin')).toBeInTheDocument()
    expect(screen.getByText('jamie@northstar.demo')).toBeInTheDocument()
    expect(screen.getByText('Expires: 08-06-2026')).toBeInTheDocument()
    expect(await screen.findByText('Status: Sent')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({
      category: 'company_invitations', action: 'company_admin_invitation_created', actor,
      targetType: 'Company Admin Invitation', targetName: 'Northstar Logistics Group — Jamie Admin',
      details: { companyId: 'PLATFORM-COMPANY-001', inviteeName: 'Jamie Admin', inviteeEmail: 'jamie@northstar.demo', validityDays: 7, delivery: 'Sent', deliveryError: null },
    })
  })

  it('does not audit invalid invitation details', () => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: 'View Northstar Logistics Group' }))
    fireEvent.click(screen.getByRole('button', { name: 'Invite Company Admin' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create Invitation' }))
    expect(screen.getByText('Invitee name is required.')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(0)
  })

  it('resends an invitation and follows the newly issued token expiry', async () => {
    // First call (create) reports the initial token expiry; the resend call
    // reports the fresh token's expiry, which the UI must display.
    const sendImpl = vi.fn()
      .mockResolvedValueOnce({ sent: true, success: true, error: null, status: 'sent', expires_at: '2026-06-08T12:00:00.000Z' })
      .mockResolvedValueOnce({ sent: true, success: true, error: null, status: 'sent', expires_at: '2026-06-15T12:00:00.000Z' })
    renderCompanies(sendImpl)
    fireEvent.click(screen.getByRole('button', { name: 'View Northstar Logistics Group' }))
    fireEvent.click(screen.getByRole('button', { name: 'Invite Company Admin' }))
    fireEvent.change(screen.getByLabelText('Invitee name'), { target: { value: 'Jamie Admin' } })
    fireEvent.change(screen.getByLabelText('Invitee email'), { target: { value: 'jamie@northstar.demo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Invitation' }))
    expect(await screen.findByText('Expires: 08-06-2026')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend' }))

    expect(await screen.findByText('Status: Resent')).toBeInTheDocument()
    // The displayed expiry now matches the freshly issued token.
    expect(await screen.findByText('Expires: 15-06-2026')).toBeInTheDocument()
    expect(screen.queryByText('Expires: 08-06-2026')).not.toBeInTheDocument()
    expect(screen.getByText(/expiry refreshed with the new link/)).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(2)
    expect(recordedEvents[1]).toMatchObject({
      action: 'company_admin_invitation_resent',
      details: { expiresAt: '2026-06-15T12:00:00.000Z', expiryRefreshed: true, delivery: 'Sent', deliveryError: null },
    })
  })

  it('keeps the displayed expiry when a resend reports no new token expiry', async () => {
    const sendImpl = vi.fn()
      .mockResolvedValueOnce({ sent: true, success: true, error: null, status: 'sent', expires_at: '2026-06-08T12:00:00.000Z' })
      .mockResolvedValueOnce({ sent: true, success: true, error: null, status: 'sent', expires_at: null })
    renderCompanies(sendImpl)
    fireEvent.click(screen.getByRole('button', { name: 'View Northstar Logistics Group' }))
    fireEvent.click(screen.getByRole('button', { name: 'Invite Company Admin' }))
    fireEvent.change(screen.getByLabelText('Invitee name'), { target: { value: 'Jamie Admin' } })
    fireEvent.change(screen.getByLabelText('Invitee email'), { target: { value: 'jamie@northstar.demo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Invitation' }))
    expect(await screen.findByText('Expires: 08-06-2026')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend' }))

    expect(await screen.findByText('Status: Resent')).toBeInTheDocument()
    expect(screen.getByText('Expires: 08-06-2026')).toBeInTheDocument()
    expect(screen.getByText(/expiry unchanged/)).toBeInTheDocument()
    expect(recordedEvents[1]).toMatchObject({
      action: 'company_admin_invitation_resent',
      details: { expiresAt: '2026-06-08T12:00:00.000Z', expiryRefreshed: false, delivery: 'Sent', deliveryError: null },
    })
  })

  it('displays SMTP credential delivery confirmation after synced company creation', async () => {
    const onCreateCompany = vi.fn().mockResolvedValue({
      id: 'PLATFORM-COMPANY-NEW',
      serialNo: 5,
      name: 'Nova Logistics',
      code: 'NOVA',
      contactPerson: 'Aarav Mehta',
      contactEmail: 'aarav@nova.example',
      createdDate: '2026-06-01',
      siteCount: 0,
      emailDeliveryStatus: 'sent',
      emailDeliveryRecipient: 'aarav@nova.example',
    })
    function SyncedHarness() {
      const [companies, setCompanies] = useState<PlatformCompany[]>([])
      const [invitations, setInvitations] = useState<PlatformCompanyAdminInvitation[]>([])
      return (
        <PlatformCompanies
          admin={actor}
          companies={companies}
          invitations={invitations}
          onInvitationsChange={setInvitations}
          invitationValidityDays={7}
          dateFormat="DD-MM-YYYY"
          onCompaniesChange={setCompanies}
          onRecordAuditEvent={() => {}}
          isSynced
          onCreateCompany={onCreateCompany}
        />
      )
    }

    render(<SyncedHarness />)
    openAddForm()
    fillRequiredFields({
      'Company name': 'Nova Logistics',
      'Company code': 'NOVA',
      'Contact person': 'Aarav Mehta',
      'Contact email': 'aarav@nova.example',
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'User ID and password were emailed via SMTP to aarav@nova.example.',
    )
    expect(onCreateCompany).toHaveBeenCalledTimes(1)
  })
})
