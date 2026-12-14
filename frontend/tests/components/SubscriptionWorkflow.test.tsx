import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import AdminSubscription, { SubscriptionRequiredScreen } from '../../src/components/admin/AdminSubscription'
import PlatformCompanyRequests, {
  type SubscriptionApprovalInput,
} from '../../src/components/platform/PlatformCompanyRequests'
import type { PlatformCompanyRequest } from '../../src/data/platformCompanyRequests'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'

const mocks = vi.hoisted(() => ({
  listSubscriptionPlansApi: vi.fn(),
  getCurrentSubscriptionApi: vi.fn(),
  listMySubscriptionRequestsApi: vi.fn(),
  createSubscriptionRequestApi: vi.fn(),
}))

vi.mock('../../src/api/client', () => ({
  getStoredAccessToken: () => 'test-token',
  getStoredAuthUser: () => ({ role: 'admin' }),
  listSubscriptionPlansApi: mocks.listSubscriptionPlansApi,
  getCurrentSubscriptionApi: mocks.getCurrentSubscriptionApi,
  listMySubscriptionRequestsApi: mocks.listMySubscriptionRequestsApi,
  createSubscriptionRequestApi: mocks.createSubscriptionRequestApi,
}))

const PLAN = {
  id: 'plan-1',
  name: 'Growth',
  description: 'Growth plan',
  price: 1499,
  billingCycle: 'yearly',
  maxUsers: 50,
  maxSites: 5,
  features: ['Inspections', 'AI chat'],
  durationMonths: 12,
  isActive: true,
}

const PENDING_REQUEST = {
  id: 'sub-req-1',
  companyId: 'company-1',
  companyName: 'Atlas Freight Cooperative',
  companyCode: 'ATLAS',
  requestedPlanId: 'plan-1',
  planName: 'Growth',
  plan: PLAN,
  billingCycle: 'yearly',
  requestedDurationMonths: 12,
  comments: 'We need it for expansion.',
  status: 'pending',
  requestedBy: { id: 'admin-1', name: 'Atlas Admin', email: 'admin@atlas.example' },
  reviewedBy: null,
  reviewedAt: null,
  rejectionReason: null,
  internalReviewNote: null,
  history: [{ id: 'h1', date: '2026-04-01', type: 'submitted', message: 'Submitted' }],
  previousSubscription: null,
  createdAt: '2026-04-01T00:00:00Z',
  updatedAt: '2026-04-01T00:00:00Z',
}

function platformRequest(): PlatformCompanyRequest {
  return {
    id: 'sub-req-1',
    companyName: 'Atlas Freight Cooperative',
    requesterName: 'Atlas Admin',
    contactEmail: 'admin@atlas.example',
    message: 'We need it for expansion.',
    submittedAt: '2026-04-01',
    status: 'pending',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'h1', date: '2026-04-01', type: 'submitted', message: 'Submitted' }],
    requestType: 'subscription',
    companyId: 'company-1',
    planId: 'plan-1',
    planName: 'Growth',
    billingCycle: 'yearly',
    requestedDurationMonths: 12,
    comments: 'We need it for expansion.',
  }
}

const actor = { id: 'sa-1', name: 'Owner Admin', email: 'owner@platform.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const recorded: NewPlatformAuditEvent[] = []
const fixedNow = () => new Date('2026-04-10T12:00:00.000Z')

function approvedPlatformRequest(): PlatformCompanyRequest {
  return {
    ...platformRequest(),
    status: 'approved',
    subscriptionId: 'sub-1',
    subscriptionStatus: 'active',
    subscriptionStartDate: '2026-04-10',
    subscriptionEndDate: '2027-04-10',
  }
}

function PlatformHarness({
  onApprove,
  onReject,
  onUpdateDates,
  onRevoke,
  initial,
}: {
  onApprove: (req: PlatformCompanyRequest, payload: SubscriptionApprovalInput) => Promise<PlatformCompanyRequest>
  onReject: (req: PlatformCompanyRequest, reason: string, note?: string) => Promise<PlatformCompanyRequest>
  onUpdateDates?: (req: PlatformCompanyRequest, payload: { startDate: string; endDate: string; reason?: string }) => Promise<PlatformCompanyRequest>
  onRevoke?: (req: PlatformCompanyRequest, reason?: string) => Promise<PlatformCompanyRequest>
  initial?: PlatformCompanyRequest
}) {
  const [requests, setRequests] = useState<PlatformCompanyRequest[]>([initial ?? platformRequest()])
  return (
    <PlatformCompanyRequests
      admin={actor}
      requests={requests}
      onRequestsChange={setRequests}
      onRecordAuditEvent={event => recorded.push(event)}
      now={fixedNow}
      onApproveSubscriptionRequest={onApprove}
      onRejectSubscriptionRequest={onReject}
      onUpdateSubscriptionDates={onUpdateDates}
      onRevokeSubscription={onRevoke}
      subscriptionPlans={[PLAN]}
    />
  )
}

describe('AdminSubscription (company side)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.listSubscriptionPlansApi.mockResolvedValue([PLAN])
    mocks.getCurrentSubscriptionApi.mockResolvedValue({
      status: 'free',
      companyId: 'company-1',
      companyName: 'Atlas Freight Cooperative',
      subscription: null,
      pendingRequest: null,
      latestRequest: null,
    })
    mocks.listMySubscriptionRequestsApi.mockResolvedValue([])
    mocks.createSubscriptionRequestApi.mockResolvedValue(PENDING_REQUEST)
  })

  afterEach(() => cleanup())

  it('shows free status, backend plans, and submits a real request', async () => {
    render(<AdminSubscription canRequest />)
    expect(await screen.findByText('No active subscription. Request a subscription plan to access additional platform capabilities.')).toBeInTheDocument()
    expect(screen.getByText('Growth')).toBeInTheDocument()
    expect(screen.getByText('No payment required')).toBeInTheDocument()
    expect(screen.queryByText(/\$1,499/)).not.toBeInTheDocument()
    // Single subscription: no plan/billing/duration selection is offered.
    expect(screen.queryByLabelText(/Requested subscription plan/i)).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/Billing cycle/i)).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Request Subscription' }))
    fireEvent.change(screen.getByLabelText('Additional requirements / comments'), { target: { value: 'Expansion' } })
    fireEvent.click(screen.getByRole('button', { name: 'Submit Request' }))

    await waitFor(() => expect(mocks.createSubscriptionRequestApi).toHaveBeenCalledWith(
      expect.objectContaining({ planId: 'plan-1', comments: 'Expansion' }),
    ))
    expect(await screen.findByText('Your subscription request has been submitted successfully. The platform administrator will review your request.')).toBeInTheDocument()
  })

  it('lock screen explains access is unavailable without a subscription and can refresh', async () => {
    const onRefresh = vi.fn()
    render(<SubscriptionRequiredScreen onRefreshAccess={onRefresh} />)
    expect(await screen.findByRole('heading', { name: 'Subscription required' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /refresh access/i }))
    expect(onRefresh).toHaveBeenCalledOnce()
  })

  it('hides the request action for non-company-admin users', async () => {
    render(<AdminSubscription canRequest={false} />)
    expect(await screen.findByText('Only a Company Admin can submit a subscription request.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Request Subscription' })).not.toBeInTheDocument()
  })
})

describe('PlatformCompanyRequests subscription integration', () => {
  beforeEach(() => {
    recorded.length = 0
    vi.restoreAllMocks()
  })

  afterEach(() => cleanup())

  it('filters by subscription type and approves from the confirmation dialog', async () => {
    const onApprove = vi.fn(async (req: PlatformCompanyRequest) => ({ ...req, status: 'approved' as const }))
    const onReject = vi.fn(async (req: PlatformCompanyRequest) => req)
    render(<PlatformHarness onApprove={onApprove} onReject={onReject} />)

    fireEvent.change(screen.getByRole('combobox', { name: 'Filter requests by type' }), { target: { value: 'subscription' } })
    expect(screen.getByText('Atlas Freight Cooperative')).toBeInTheDocument()
    expect(screen.getByText('Subscription Request')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'View request from Atlas Freight Cooperative' }))
    expect(screen.getByText('Subscription')).toBeInTheDocument()
    expect(screen.getAllByText('Growth').length).toBeGreaterThan(0)
    expect(screen.getByText('company-1')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Approve Request' }))
    const startInput = screen.getByLabelText('Subscription start date') as HTMLInputElement
    expect(startInput.value).toBe('2026-04-10')
    expect((screen.getByLabelText('Subscription expiry date') as HTMLInputElement).value).toBe('2027-04-10')

    fireEvent.click(screen.getByRole('button', { name: 'Confirm Approval' }))
    await waitFor(() => expect(onApprove).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'sub-req-1' }),
      expect.objectContaining({ planId: 'plan-1', billingCycle: 'yearly', startDate: '2026-04-10', endDate: '2027-04-10' }),
    ))
    expect(await screen.findByText('Approved')).toBeInTheDocument()
  })

  it('requires a rejection reason and forwards an internal note', async () => {
    const onApprove = vi.fn(async (req: PlatformCompanyRequest) => req)
    const onReject = vi.fn(async (req: PlatformCompanyRequest) => ({ ...req, status: 'rejected' as const, rejectionReason: 'Insufficient sites' }))
    render(<PlatformHarness onApprove={onApprove} onReject={onReject} />)

    fireEvent.click(screen.getByRole('button', { name: 'View request from Atlas Freight Cooperative' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reject Request' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Rejection' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a rejection reason.')
    expect(onReject).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('Rejection reason'), { target: { value: 'Insufficient sites' } })
    fireEvent.change(screen.getByLabelText('Internal review note (optional)'), { target: { value: 'Called twice' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Rejection' }))
    await waitFor(() => expect(onReject).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'sub-req-1' }), 'Insufficient sites', 'Called twice',
    ))
  })

  it('lets Super Admin change subscription dates', async () => {
    const onApprove = vi.fn(async (req: PlatformCompanyRequest) => req)
    const onReject = vi.fn(async (req: PlatformCompanyRequest) => req)
    const onUpdateDates = vi.fn(async (req: PlatformCompanyRequest, payload: { startDate: string; endDate: string }) => (
      { ...req, subscriptionStartDate: payload.startDate, subscriptionEndDate: payload.endDate }
    ))
    render(<PlatformHarness onApprove={onApprove} onReject={onReject} onUpdateDates={onUpdateDates} initial={approvedPlatformRequest()} />)

    fireEvent.click(screen.getByRole('button', { name: 'View request from Atlas Freight Cooperative' }))
    expect(screen.getByText('10-04-2027')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Change Subscription Dates' }))
    fireEvent.change(screen.getByLabelText('Subscription end date'), { target: { value: '2028-04-10' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Dates' }))

    await waitFor(() => expect(onUpdateDates).toHaveBeenCalledWith(
      expect.objectContaining({ subscriptionId: 'sub-1' }),
      expect.objectContaining({ startDate: '2026-04-10', endDate: '2028-04-10' }),
    ))
    expect(await screen.findByText('10-04-2028')).toBeInTheDocument()
  })

  it('lets Super Admin revoke a subscription with a reason', async () => {
    const onApprove = vi.fn(async (req: PlatformCompanyRequest) => req)
    const onReject = vi.fn(async (req: PlatformCompanyRequest) => req)
    const onRevoke = vi.fn(async (req: PlatformCompanyRequest, reason?: string) => (
      { ...req, subscriptionStatus: 'revoked', revocationReason: reason }
    ))
    render(<PlatformHarness onApprove={onApprove} onReject={onReject} onRevoke={onRevoke} initial={approvedPlatformRequest()} />)

    fireEvent.click(screen.getByRole('button', { name: 'View request from Atlas Freight Cooperative' }))
    fireEvent.click(screen.getByRole('button', { name: 'Revoke Subscription' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Revocation' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a reason for revoking this subscription.')
    expect(onRevoke).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('Revocation reason'), { target: { value: 'Misuse of platform' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Revocation' }))
    await waitFor(() => expect(onRevoke).toHaveBeenCalledWith(
      expect.objectContaining({ subscriptionId: 'sub-1' }), 'Misuse of platform',
    ))
    expect(await screen.findByText('revoked')).toBeInTheDocument()
    expect(screen.getByText('Misuse of platform')).toBeInTheDocument()
  })
})
