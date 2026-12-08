import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import PlatformCompanies from '../../src/components/platform/PlatformCompanies'
import { INITIAL_PLATFORM_COMPANIES, type PlatformCompany } from '../../src/data/platformCompanies'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'
import type { PlatformCompanyAdminInvitation } from '../../src/data/platformCompanyInvitations'
const actor = { id: 'PLATFORM-ADMIN-001', name: 'Morgan Ellis', email: 'platform-admin@sitesense.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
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

function Harness({ sendImpl }: { sendImpl?: () => Promise<DeliveryResult> } = {}) {
  const [companies, setCompanies] = useState<PlatformCompany[]>(() => INITIAL_PLATFORM_COMPANIES.map(company => ({ ...company })))
  const [invitations, setInvitations] = useState<PlatformCompanyAdminInvitation[]>([])
  const sendInvitation = vi.fn().mockImplementation(sendImpl ?? (() => Promise.resolve(DEFAULT_DELIVERY)))
  return <PlatformCompanies admin={actor} companies={companies} invitations={invitations} onInvitationsChange={setInvitations} invitationValidityDays={7} now={() => new Date(FIXED_NOW)} onCompaniesChange={setCompanies} onRecordAuditEvent={event => { recordedEvents.push(event) }} onSendInvitation={sendInvitation} />
}

function renderCompanies(sendImpl?: () => Promise<DeliveryResult>) {
  return render(<Harness sendImpl={sendImpl} />)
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
    for (const company of INITIAL_PLATFORM_COMPANIES) {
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
    for (const value of ['NORTHSTAR', 'Avery Thompson', 'avery.thompson@northstar.demo', '+1 555 010 1001', '1200 Harbor Avenue, Seattle, WA', 'Active', '2025-01-15']) {
      expect(screen.getByText(value)).toBeInTheDocument()
    }
    fireEvent.click(screen.getByRole('button', { name: 'Back to companies' }))
    expect(screen.getByRole('heading', { name: 'Companies' })).toBeInTheDocument()
  })

  it.each([
    ['Northstar Logistics Group', 'Active'],
    ['Cedarline Manufacturing', 'Inactive'],
  ])('edits company information without changing %s status', (companyName, status) => {
    renderCompanies()
    fireEvent.click(screen.getByRole('button', { name: `Edit ${companyName}` }))
    fireEvent.change(screen.getByLabelText('Company name'), { target: { value: `${companyName} Updated` } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByText(`${companyName} Updated`)).toBeInTheDocument()
    const row = screen.getByText(`${companyName} Updated`).closest('tr')
    expect(row).toHaveTextContent(status)
    expect(screen.getByText('Total Companies').parentElement).toHaveTextContent('4')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('company_edited')
  })

  it('requires confirmation to deactivate and preserves the record', () => {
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
    expect(screen.getByText('Northstar Logistics Group')).toBeInTheDocument()
    expect(row).toHaveTextContent('Inactive')
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('company_deactivated')
    expect(screen.getByText('Active Companies').parentElement).toHaveTextContent('2')
    expect(screen.getByText('Inactive Companies').parentElement).toHaveTextContent('2')
  })

  it('reactivates an inactive company', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderCompanies()
    const row = screen.getByText('Cedarline Manufacturing').closest('tr')!
    fireEvent.click(within(row).getByRole('button', { name: 'Reactivate' }))
    expect(row).toHaveTextContent('Active')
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
