import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import PlatformCompanyRequests from '../../src/components/platform/PlatformCompanyRequests'
import {
  getEligibleReminderMilestones,
  recordCompanyRequestReminder,
  type PlatformCompanyRequest,
} from '../../src/data/platformCompanyRequests'
import type { NewPlatformAuditEvent } from '../../src/data/platformAuditLogs'

const FIXED_NOW = new Date('2026-04-10T12:00:00.000Z')
const fixedNow = () => new Date(FIXED_NOW)
const actor = { id: 'PLATFORM-ADMIN-001', name: 'Morgan Ellis', email: 'platform-admin@sitesense.demo', role: 'super_admin' as const, isActive: true, isOwner: true }
const recordedEvents: NewPlatformAuditEvent[] = []

const TEST_REQUESTS: PlatformCompanyRequest[] = [
  {
    id: 'PLATFORM-REQUEST-001',
    companyName: 'Atlas Freight Cooperative',
    requesterName: 'Drew Patel',
    contactEmail: 'drew.patel@atlasfreight.demo',
    phoneNumber: '+1 555 020 1001',
    message: 'Requesting platform onboarding for 12 regional distribution sites.',
    submittedAt: '2026-03-28',
    status: 'pending',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'PLATFORM-REQUEST-001-submitted', date: '2026-03-28', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' }],
  },
  {
    id: 'PLATFORM-REQUEST-002',
    companyName: 'Juniper Home Markets',
    requesterName: 'Samira Khan',
    contactEmail: 'samira.khan@juniper.demo',
    phoneNumber: '+1 555 020 1002',
    message: 'Evaluating SiteSense for store safety and compliance audits.',
    submittedAt: '2026-03-24',
    status: 'under_review',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'PLATFORM-REQUEST-002-submitted', date: '2026-03-24', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' }],
  },
  {
    id: 'PLATFORM-REQUEST-003',
    companyName: 'Kestrel Biotech Labs',
    requesterName: 'Emerson Clark',
    contactEmail: 'emerson.clark@kestrel.demo',
    phoneNumber: '+1 555 020 1003',
    message: 'We need an account for our laboratory inspection teams.',
    submittedAt: '2026-03-10',
    status: 'more_information_required',
    lastInformationRequestDate: '2026-03-12',
    reminderHistory: [{ milestoneDays: 7, recordedAt: '2026-03-19' }],
    history: [
      { id: 'PLATFORM-REQUEST-003-submitted', date: '2026-03-10', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' },
      { id: 'PLATFORM-REQUEST-003-info', date: '2026-03-12', type: 'information_requested', fromStatus: 'under_review', toStatus: 'more_information_required', message: 'Please provide the primary operating address.' },
      { id: 'PLATFORM-REQUEST-003-rem-7', date: '2026-03-19', type: 'reminder_recorded', reminderDays: 7, message: 'Simulated 7-day reminder recorded. No email was sent.' },
    ],
  },
  {
    id: 'PLATFORM-REQUEST-004',
    companyName: 'Redwood Timber Mills',
    requesterName: 'Noah Brooks',
    contactEmail: 'noah.brooks@redwood.demo',
    message: 'Need compliance workflow tracking.',
    submittedAt: '2026-03-05',
    status: 'approved',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'PLATFORM-REQUEST-004-submitted', date: '2026-03-05', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' }],
  },
  {
    id: 'PLATFORM-REQUEST-005',
    companyName: 'Cobalt Mining Partners',
    requesterName: 'Maya Lin',
    contactEmail: 'maya.lin@cobalt.demo',
    message: 'Inquiry without operating entity details.',
    submittedAt: '2026-03-02',
    status: 'rejected',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'PLATFORM-REQUEST-005-submitted', date: '2026-03-02', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' }],
  },
  {
    id: 'PLATFORM-REQUEST-006',
    companyName: 'Silverline Transit Corp',
    requesterName: 'Jordan West',
    contactEmail: 'jordan.west@silverline.demo',
    message: 'Closed duplicate inquiry.',
    submittedAt: '2026-02-20',
    status: 'closed',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [{ id: 'PLATFORM-REQUEST-006-submitted', date: '2026-02-20', type: 'submitted', toStatus: 'pending', message: 'Request submitted.' }],
  },
]

function Harness() {
  const [requests, setRequests] = useState<PlatformCompanyRequest[]>(() => TEST_REQUESTS.map(request => ({
    ...request,
    reminderHistory: [...request.reminderHistory],
    history: [...request.history],
  })))
  return <PlatformCompanyRequests admin={actor} requests={requests} onRequestsChange={setRequests} onRecordAuditEvent={event => recordedEvents.push(event)} now={fixedNow} />
}

function renderRequests() {
  return render(<Harness />)
}

function openRequest(companyName: string) {
  fireEvent.click(screen.getByRole('button', { name: `View request from ${companyName}` }))
}

function changeFilter(status: string) {
  fireEvent.change(screen.getByRole('combobox', { name: 'Filter requests by status' }), { target: { value: status } })
}

describe('PlatformCompanyRequests', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    recordedEvents.length = 0
  })

  afterEach(() => {
    cleanup()
  })

  it('renders requests and status counts', () => {
    renderRequests()
    for (const request of TEST_REQUESTS) {
      expect(screen.getByText(request.companyName)).toBeInTheDocument()
      expect(screen.getByText(request.requesterName)).toBeInTheDocument()
      expect(screen.getByText(request.contactEmail)).toBeInTheDocument()
      expect(screen.getByText(request.submittedAt)).toBeInTheDocument()
    }
    const statusCounts = screen.getByLabelText('Request status counts')
    expect(within(statusCounts).getByText('Pending').parentElement).toHaveTextContent('1')
    expect(within(statusCounts).getByText('Under Review').parentElement).toHaveTextContent('1')
    expect(within(statusCounts).getByText('More Information Required').parentElement).toHaveTextContent('1')
    expect(screen.queryByText(/Demo-only data/)).not.toBeInTheDocument()
  })

  it.each([
    ['company name', 'Atlas Freight'],
    ['requester', 'Samira Khan'],
    ['email', 'emerson.clark@kestrel.demo'],
  ])('searches by %s', (_field, query) => {
    renderRequests()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search company requests' }), { target: { value: query } })
    expect(screen.getAllByRole('row')).toHaveLength(2)
    expect(screen.getAllByRole('row')[1]).toHaveTextContent(query.includes('Samira') ? 'Juniper Home Markets' : query.includes('emerson') ? 'Kestrel Biotech Labs' : 'Atlas Freight Cooperative')
  })

  it('filters all requests and each individual status', () => {
    renderRequests()
    expect(screen.getAllByRole('row')).toHaveLength(7)
    changeFilter('pending')
    expect(screen.getAllByRole('row')).toHaveLength(2)
    expect(screen.getByText('Atlas Freight Cooperative')).toBeInTheDocument()
    expect(screen.queryByText('Juniper Home Markets')).not.toBeInTheDocument()

    for (const request of TEST_REQUESTS) {
      changeFilter(request.status)
      expect(screen.getAllByRole('row')).toHaveLength(2)
      expect(screen.getByText(request.companyName)).toBeInTheDocument()
    }
    changeFilter('all')
    expect(screen.getAllByRole('row')).toHaveLength(7)
  })

  it('shows an empty state for unmatched search', () => {
    renderRequests()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search company requests' }), { target: { value: 'no request like this' } })
    expect(screen.getByText('No requests found')).toBeInTheDocument()
  })

  it('shows request fields and historical information in details', () => {
    renderRequests()
    openRequest('Kestrel Biotech Labs')
    for (const value of [
      'Emerson Clark',
      'emerson.clark@kestrel.demo',
      '+1 555 020 1003',
      '2026-03-10',
      'We need an account for our laboratory inspection teams.',
      '2026-03-12',
      'Please provide the primary operating address.',
      'Simulated 7-day reminder recorded. No email was sent.',
      '2026-03-19',
    ]) {
      expect(screen.getAllByText(value).length).toBeGreaterThan(0)
    }
    expect(screen.getByText(/Request ID: PLATFORM-REQUEST-003/)).toBeInTheDocument()
    expect(screen.getByText('7-day reminder recorded (simulated)')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back to requests' }))
    expect(screen.getByRole('heading', { name: 'Company Requests' })).toBeInTheDocument()
  })

  it('moves pending requests to under review', () => {
    renderRequests()
    openRequest('Atlas Freight Cooperative')
    fireEvent.click(screen.getByRole('button', { name: 'Mark Under Review' }))
    expect(screen.getAllByText('Under Review').length).toBeGreaterThan(0)
    expect(screen.getByText('Review started.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Mark Under Review' })).not.toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0]).toMatchObject({ action: 'request_marked_under_review', actor, targetId: 'PLATFORM-REQUEST-001', targetName: 'Atlas Freight Cooperative' })
  })

  it('requires a message and records information request date and history', () => {
    renderRequests()
    openRequest('Atlas Freight Cooperative')
    fireEvent.click(screen.getByRole('button', { name: 'Request More Information' }))
    fireEvent.click(screen.getByRole('button', { name: 'Record Information Request' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a message requesting more information.')
    expect(recordedEvents).toHaveLength(0)
    fireEvent.change(screen.getByLabelText('Message requesting more information'), { target: { value: 'Please provide your operating address.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Record Information Request' }))
    expect(screen.getAllByText('More Information Required').length).toBeGreaterThan(0)
    expect(screen.getAllByText('2026-04-10').length).toBeGreaterThan(0)
    expect(screen.getByText('Please provide your operating address.')).toBeInTheDocument()
    expect(screen.getByText('Simulated reminder tracking')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('request_more_information')
  })

  it('calculates each reminder milestone using an explicit reference date', () => {
    const request = {
      ...TEST_REQUESTS[2],
      lastInformationRequestDate: '2026-01-01',
      reminderHistory: [],
    }
    expect(getEligibleReminderMilestones(request, '2026-01-07')).toEqual([])
    expect(getEligibleReminderMilestones(request, '2026-01-08')).toEqual([7])
    expect(getEligibleReminderMilestones(request, '2026-01-15')).toEqual([7, 14])
    expect(getEligibleReminderMilestones(request, '2026-01-22')).toEqual([7, 14, 21])
  })

  it('records a simulated reminder once and prevents duplicate milestones', () => {
    renderRequests()
    openRequest('Kestrel Biotech Labs')
    fireEvent.click(screen.getByRole('button', { name: 'Record simulated 14-day reminder' }))
    expect(screen.getByText('Recorded on 2026-04-10')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record simulated 14-day reminder' })).not.toBeInTheDocument()
    const request = TEST_REQUESTS[2]
    const firstRecord = recordCompanyRequestReminder(request, 14, FIXED_NOW)
    const duplicateRecord = recordCompanyRequestReminder(firstRecord, 14, FIXED_NOW)
    expect(duplicateRecord).toBe(firstRecord)
    expect(duplicateRecord.reminderHistory.filter(item => item.milestoneDays === 14)).toHaveLength(1)
    expect(recordedEvents.filter(event => event.action === 'simulated_reminder_recorded')).toHaveLength(1)
  })

  it('requires approval confirmation and does not create a company', () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    renderRequests()
    openRequest('Juniper Home Markets')
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(confirm).toHaveBeenCalledOnce()
    expect(screen.getByText('Under Review')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(0)
    confirm.mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(screen.getByText('Approved')).toBeInTheDocument()
    expect(screen.getByText('Request approved.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add Company' })).not.toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('request_approved')
  })

  it('requires a rejection reason and preserves it in request history', () => {
    renderRequests()
    openRequest('Juniper Home Markets')
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Rejection' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a rejection reason.')
    expect(recordedEvents).toHaveLength(0)
    fireEvent.change(screen.getByLabelText('Rejection reason'), { target: { value: 'The request needs a valid operating location.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Rejection' }))
    expect(screen.getByText('Rejected')).toBeInTheDocument()
    expect(screen.getByText('The request needs a valid operating location.')).toBeInTheDocument()
    expect(recordedEvents).toHaveLength(1)
    expect(recordedEvents[0].action).toBe('request_rejected')
  })

  it('closes a request without deleting its fields or history', () => {
    renderRequests()
    openRequest('Atlas Freight Cooperative')
    fireEvent.click(screen.getByRole('button', { name: 'Close Request' }))
    expect(screen.getByText('Closed')).toBeInTheDocument()
    expect(screen.getByText('Drew Patel')).toBeInTheDocument()
    expect(screen.getByText('Request submitted')).toBeInTheDocument()
    expect(screen.getByText('Request closed.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close Request' })).not.toBeInTheDocument()
    expect(recordedEvents[0].action).toBe('request_closed')
  })
})
