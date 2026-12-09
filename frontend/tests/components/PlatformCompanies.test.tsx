import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import PlatformCompanies from '../../src/components/platform/PlatformCompanies'
import type { PlatformCompany, PlatformCompanyInput } from '../../src/data/platformCompanies'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'
import type { PlatformCompanyAdminInvitation } from '../../src/data/platformCompanyInvitations'

const actor = { id: 'PLATFORM-ADMIN-001', name: 'Owner Admin', email: 'owner@platform.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const recordedEvents: NewPlatformAuditEvent[] = []
const FIXED_NOW = new Date('2026-06-01T12:00:00.000Z')

const TEST_COMPANIES: PlatformCompany[] = [
  {
    id: 'PLATFORM-COMPANY-001',
    name: 'Northstar Logistics Group',
    code: 'NORTHSTAR',
    industry: 'warehouse',
    contactPerson: 'Avery Thompson',
    contactEmail: 'avery.thompson@northstar.demo',
    contactPhone: '+1 555 010 1001',
    address: '1200 Harbor Avenue, Seattle, WA',
    status: 'Active',
    createdDate: '2025-01-15',
  },
  {
    id: 'PLATFORM-COMPANY-002',
    name: 'Cedarline Manufacturing',
    code: 'CEDARLINE',
    industry: 'construction',
    contactPerson: 'Jordan Patel',
    contactEmail: 'jordan.patel@cedarline.demo',
    contactPhone: '+1 555 010 1002',
    address: '450 Foundry Road, Detroit, MI',
    status: 'Inactive',
    createdDate: '2025-02-02',
  },
  {
    id: 'PLATFORM-COMPANY-003',
    name: 'BluePeak Cold Storage',
    code: 'BLUEPEAK',
    industry: 'warehouse',
    contactPerson: 'Riley Chen',
    contactEmail: 'riley.chen@bluepeak.demo',
    contactPhone: '+1 555 010 1003',
    address: '890 Alpine Way, Denver, CO',
    status: 'Active',
    createdDate: '2025-03-10',
  },
  {
    id: 'PLATFORM-COMPANY-004',
    name: 'Harborview Construction',
    code: 'HARBORVIEW',
    industry: 'construction',
    contactPerson: 'Samira Hassan',
    contactEmail: 'samira.hassan@harborview.demo',
    contactPhone: '+1 555 010 1004',
    address: '210 Pier Boulevard, Boston, MA',
    status: 'Active',
    createdDate: '2025-04-18',
  },
]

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

function Harness({
  sendImpl,
  onCreateCompany,
  onDeleteCompany,
}: {
  sendImpl?: () => Promise<DeliveryResult>
  onCreateCompany?: (input: PlatformCompanyInput) => Promise<PlatformCompany>
  onDeleteCompany?: (company: PlatformCompany) => Promise<void>
} = {}) {
  const [companies, setCompanies] = useState<PlatformCompany[]>(() => TEST_COMPANIES.map(company => ({ ...company })))
  const [invitations, setInvitations] = useState<PlatformCompanyAdminInvitation[]>([])
  const sendInvitation = vi.fn().mockImplementation(sendImpl ?? (() => Promise.resolve(DEFAULT_DELIVERY)))
  return <PlatformCompanies admin={actor} companies={companies} invitations={invitations} onInvitationsChange={setInvitations} invitationValidityDays={7} now={() => new Date(FIXED_NOW)} onCompaniesChange={setCompanies} onCreateCompany={onCreateCompany} onDeleteCompany={onDeleteCompany} onRecordAuditEvent={event => { recordedEvents.push(event) }} onSendInvitation={sendInvitation} />
}

function renderCompanies(
  sendImpl?: () => Promise<DeliveryResult>,
  onCreateCompany?: (input: PlatformCompanyInput) => Promise<PlatformCompany>,
  onDeleteCompany?: (company: PlatformCompany) => Promise<void>,
) {
  return render(<Harness sendImpl={sendImpl} onCreateCompany={onCreateCompany} onDeleteCompany={onDeleteCompany} />)
}

function openAddForm() {
  fireEvent.click(screen.getByRole('button', { name: 'Add Company' }))
}

function fillRequiredFields(overrides: Partial<Record<'Company name' | 'Company code' | 'Contact person' | 'Contact email' | 'Admin password', string>> = {}) {
  const values = {
    'Company name': 'Summit Demo Group',
    'Company code': ' summit ',
    'Contact person': 'Taylor Rivera',
    'Contact email': 'TAYLOR@SUMMIT.DEMO',
    'Admin password': 'Company@2026',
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

  it('renders the provided companies and registry totals', () => {
    renderCompanies()
    for (const company of TEST_COMPANIES) {
      expect(screen.getByText(company.name)).toBeInTheDocument()
      expect(screen.getByText(company.code)).toBeInTheDocument()
      expect(screen.getByText(company.contactEmail)).toBeInTheDocument()
    }
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')
    expect(screen.getByText('Active Companies').parentElement).toHaveTextContent('3')
    expect(screen.getByText('Inactive Companies').parentElement).toHaveTextContent('1')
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

  it('filters all, active, and inactive companies', () => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: 'Active 3' }))
    expect(screen.getAllByRole('row')).toHaveLength(4)
    expect(screen.queryByText('Cedarline Manufacturing')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inactive 1' }))
    expect(screen.getAllByRole('row')).toHaveLength(2)
    expect(screen.getByText('Cedarline Manufacturing')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'All 4' }))
    expect(screen.getAllByRole('row')).toHaveLength(5)
  })

  it('shows an empty state when no company matches', () => {
    renderCompanies()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search companies' }), { target: { value: 'no-match' } })
    expect(screen.getByText('No companies found')).toBeInTheDocument()
  })

  it('adds a company with a normalized code and email', async () => {
    renderCompanies()
    openAddForm()
    fillRequiredFields()
    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(await screen.findByText('Summit Demo Group')).toBeInTheDocument()
    expect(screen.getByText('SUMMIT')).toBeInTheDocument()
    expect(screen.getByText('taylor@summit.demo')).toBeInTheDocument()
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('5')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({ action: 'company_created', actor, targetType: 'Company', targetName: 'Summit Demo Group' })
  })

  it('persists new companies via onCreateCompany and surfaces backend errors without closing the form', async () => {
    const createMock = vi.fn()
      .mockRejectedValueOnce(new Error('A company with this code already exists in database.'))
      .mockResolvedValueOnce({
        id: 'db-uuid-123',
        name: 'Summit Group',
        code: 'SUMMITDB',
        industry: 'construction',
        contactPerson: 'Taylor Rivera',
        contactEmail: 'taylor@summitdb.io',
        contactPhone: '+1 555 222 3333',
        address: '100 Main St',
        status: 'Active',
        createdDate: '2026-06-01',
      })
    renderCompanies(undefined, createMock)
    openAddForm()
    fillRequiredFields({ 'Company name': 'Summit Group', 'Company code': 'summitdb', 'Contact email': 'taylor@summitdb.io' })
    fireEvent.change(screen.getByLabelText('Contact phone (optional)'), { target: { value: '+1 555 222 3333' } })
    fireEvent.change(screen.getByLabelText('Address (optional)'), { target: { value: '100 Main St' } })
    fireEvent.change(screen.getByLabelText('Industry'), { target: { value: 'construction' } })

    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('A company with this code already exists in database.')

    fireEvent.click(screen.getByRole('button', { name: 'Create Company' }))
    expect(await screen.findByText('Summit Group')).toBeInTheDocument()
    expect(createMock).toHaveBeenCalledTimes(2)
    expect(createMock).toHaveBeenLastCalledWith({
      name: 'Summit Group',
      code: 'SUMMITDB',
      industry: 'construction',
      contactPerson: 'Taylor Rivera',
      contactEmail: 'taylor@summitdb.io',
      contactPhone: '+1 555 222 3333',
      address: '100 Main St',
      password: 'Company@2026',
    })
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
    for (const value of ['NORTHSTAR', 'Avery Thompson', 'avery.thompson@northstar.demo', '+1 555 010 1001', '1200 Harbor Avenue, Seattle, WA', 'Active', '2025-01-15']) {
      expect(screen.getByText(value)).toBeInTheDocument()
    }
    fireEvent.click(screen.getByRole('button', { name: 'Back to companies' }))
    expect(screen.getByRole('heading', { name: 'Companies' })).toBeInTheDocument()
  })

  it.each([
    ['Northstar Logistics Group', 'Active'],
    ['Cedarline Manufacturing', 'Inactive'],
  ])('edits company information without changing %s status', async (companyName, status) => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: `Edit ${companyName}` }))
    fireEvent.change(screen.getByLabelText('Company name'), { target: { value: `${companyName} Updated` } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findByText(`${companyName} Updated`)).toBeInTheDocument()
    const row = screen.getByText(`${companyName} Updated`).closest('tr')
    expect(row).toHaveTextContent(status)
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('company_edited')
  })

  it('requires confirmation to deactivate and preserves the record', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderCompanies()
    const row = screen.getByText('Northstar Logistics Group').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    expect(confirm).toHaveBeenCalledOnce()
    expect(row).toHaveTextContent('Active')
    expect(recordedEvents).toHaveLength(0)
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')

    confirm.mockReturnValue(true)
    fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }))
    await waitFor(() => expect(row).toHaveTextContent('Inactive'))
    expect(screen.getByText('Northstar Logistics Group')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('company_deactivated')
    expect(screen.getByText('Active Companies').parentElement).toHaveTextContent('2')
    expect(screen.getByText('Inactive Companies').parentElement).toHaveTextContent('2')
  })

  it('deletes a company when confirmed and records an audit event', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const deleteSpy = vi.fn().mockResolvedValue(undefined)
    renderCompanies(undefined, undefined, deleteSpy)
    fireEvent.click(screen.getByRole('button', { name: 'Delete Cedarline Manufacturing' }))
    await waitFor(() => expect(deleteSpy).toHaveBeenCalledTimes(1))
    expect(screen.queryByText('Cedarline Manufacturing')).not.toBeInTheDocument()
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('3')
    expect(recordedEvents.at(-1)?.action).toBe('company_deleted')
  })

  it('reactivates an inactive company', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderCompanies()
    const row = screen.getByText('Cedarline Manufacturing').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Reactivate' }))
    await waitFor(() => expect(row).toHaveTextContent('Active'))
    expect(screen.getByText('Active Companies').parentElement).toHaveTextContent('4')
    expect(screen.getByText('Inactive Companies').parentElement).toHaveTextContent('0')
    expect(recordedEvents.at(-1)?.action).toBe('company_reactivated')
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
    expect(screen.getByText('Expires: 2026-06-08')).toBeInTheDocument()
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
    expect(await screen.findByText('Expires: 2026-06-08')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend' }))

    expect(await screen.findByText('Status: Resent')).toBeInTheDocument()
    // The displayed expiry now matches the freshly issued token.
    expect(await screen.findByText('Expires: 2026-06-15')).toBeInTheDocument()
    expect(screen.queryByText('Expires: 2026-06-08')).not.toBeInTheDocument()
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
    expect(await screen.findByText('Expires: 2026-06-08')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend' }))

    expect(await screen.findByText('Status: Resent')).toBeInTheDocument()
    expect(screen.getByText('Expires: 2026-06-08')).toBeInTheDocument()
    expect(screen.getByText(/expiry unchanged/)).toBeInTheDocument()
    expect(recordedEvents[1]).toMatchObject({
      action: 'company_admin_invitation_resent',
      details: { expiresAt: '2026-06-08T12:00:00.000Z', expiryRefreshed: false, delivery: 'Sent', deliveryError: null },
    })
  })
})
