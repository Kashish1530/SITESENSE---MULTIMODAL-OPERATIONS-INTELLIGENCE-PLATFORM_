export const PLATFORM_COMPANY_REQUEST_STATUSES = [
  'pending',
  'under_review',
  'more_information_required',
  'approved',
  'rejected',
  'closed',
] as const

export type PlatformCompanyRequestStatus = typeof PLATFORM_COMPANY_REQUEST_STATUSES[number]
export type ReminderMilestoneDays = 7 | 14 | 21

export type PlatformCompanyRequestHistoryEntry = {
  id: string
  date: string
  type: 'submitted' | 'status_change' | 'information_requested' | 'rejection' | 'reminder_recorded'
  message?: string
  fromStatus?: PlatformCompanyRequestStatus
  toStatus?: PlatformCompanyRequestStatus
  reminderDays?: ReminderMilestoneDays
}

export type PlatformCompanyRequestReminder = {
  milestoneDays: ReminderMilestoneDays
  recordedAt: string
}

export type PlatformCompanyRequestType = 'company_registration' | 'subscription'

export type PlatformCompanyRequest = {
  id: string
  companyName: string
  requesterName: string
  contactEmail: string
  phoneNumber?: string
  message: string
  submittedAt: string
  status: PlatformCompanyRequestStatus
  lastInformationRequestDate: string | null
  reminderHistory: PlatformCompanyRequestReminder[]
  history: PlatformCompanyRequestHistoryEntry[]
  internalReviewNotes?: string
  // Subscription-request categorization (absent => company registration request)
  requestType?: PlatformCompanyRequestType
  companyId?: string
  planId?: string
  planName?: string
  billingCycle?: string
  requestedDurationMonths?: number
  comments?: string
  rejectionReason?: string
  reviewedByName?: string
  reviewedByEmail?: string
  previousSubscriptionSummary?: string
  // The activated subscription linked to an approved subscription request
  subscriptionId?: string
  subscriptionStatus?: string
  subscriptionStartDate?: string
  subscriptionEndDate?: string
  revocationReason?: string
}

export function getCompanyRequestType(request: PlatformCompanyRequest): PlatformCompanyRequestType {
  return request.requestType ?? 'company_registration'
}

/** Structural shape of the backend subscription-request response (see client.ts). */
export type BackendSubscriptionRequestLike = {
  id: string
  companyId: string
  companyName?: string
  requestedPlanId: string
  planName?: string
  billingCycle?: string
  requestedDurationMonths?: number | null
  comments?: string | null
  status: string
  requestedBy?: { name?: string; email?: string } | null
  reviewedBy?: { name?: string; email?: string } | null
  reviewedAt?: string | null
  rejectionReason?: string | null
  internalReviewNote?: string | null
  history?: PlatformCompanyRequestHistoryEntry[] | null
  subscription?: {
    id: string
    status?: string
    startDate?: string
    endDate?: string
    revocationReason?: string | null
  } | null
  previousSubscription?: {
    planName?: string | null
    status?: string
    startDate?: string
    endDate?: string
  } | null
  createdAt?: string | null
}

export function mapSubscriptionRequestToCompanyRequest(
  sub: BackendSubscriptionRequestLike,
): PlatformCompanyRequest {
  const planLabel = sub.planName || 'Subscription'
  const durationLabel = sub.requestedDurationMonths ? ` for ${sub.requestedDurationMonths} months` : ''
  const prev = sub.previousSubscription
  return {
    id: sub.id,
    companyName: sub.companyName || 'Unknown company',
    requesterName: sub.requestedBy?.name || 'Company Admin',
    contactEmail: sub.requestedBy?.email || '',
    message: sub.comments?.trim()
      ? sub.comments
      : `Requesting the ${planLabel} subscription plan (${sub.billingCycle || 'yearly'})${durationLabel}.`,
    submittedAt: (sub.createdAt || '').slice(0, 10),
    status: (['pending', 'approved', 'rejected'].includes(sub.status)
      ? sub.status
      : 'pending') as PlatformCompanyRequestStatus,
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: (sub.history || []).map(entry => ({
      ...entry,
      date: (entry.date || '').slice(0, 10),
    })),
    internalReviewNotes: sub.internalReviewNote || undefined,
    requestType: 'subscription',
    companyId: sub.companyId,
    planId: sub.requestedPlanId,
    planName: sub.planName,
    billingCycle: sub.billingCycle,
    requestedDurationMonths: sub.requestedDurationMonths ?? undefined,
    comments: sub.comments || undefined,
    rejectionReason: sub.rejectionReason || undefined,
    reviewedByName: sub.reviewedBy?.name || undefined,
    reviewedByEmail: sub.reviewedBy?.email || undefined,
    previousSubscriptionSummary: prev
      ? `${prev.planName || 'Previous plan'} — ${prev.status || ''} (${prev.startDate || ''} to ${prev.endDate || ''})`
      : undefined,
    subscriptionId: sub.subscription?.id,
    subscriptionStatus: sub.subscription?.status,
    subscriptionStartDate: sub.subscription?.startDate,
    subscriptionEndDate: sub.subscription?.endDate,
    revocationReason: sub.subscription?.revocationReason || undefined,
  }
}

export type ReminderMilestoneState = {
  days: ReminderMilestoneDays
  due: boolean
  recorded: boolean
  recordedAt?: string
}

export const REMINDER_MILESTONES: ReminderMilestoneDays[] = [7, 14, 21]

export const INITIAL_PLATFORM_COMPANY_REQUESTS: PlatformCompanyRequest[] = [
  {
    id: 'PLATFORM-REQUEST-001',
    companyName: 'Atlas Freight Cooperative',
    requesterName: 'Drew Patel',
    contactEmail: 'drew.patel@atlasfreight.demo',
    phoneNumber: '+1 555 020 1001',
    message: 'We would like to onboard our regional logistics operations.',
    submittedAt: '2026-01-12',
    status: 'pending',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [
      { id: 'PLATFORM-REQUEST-001-H1', date: '2026-01-12', type: 'submitted', message: 'Company access request submitted.' },
    ],
  },
  {
    id: 'PLATFORM-REQUEST-002',
    companyName: 'Juniper Home Markets',
    requesterName: 'Samira Khan',
    contactEmail: 'samira.khan@juniper.demo',
    message: 'Requesting a platform workspace for our retail locations.',
    submittedAt: '2026-02-04',
    status: 'under_review',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [
      { id: 'PLATFORM-REQUEST-002-H1', date: '2026-02-04', type: 'submitted', message: 'Company access request submitted.' },
      { id: 'PLATFORM-REQUEST-002-H2', date: '2026-02-06', type: 'status_change', fromStatus: 'pending', toStatus: 'under_review', message: 'Review started.' },
    ],
    internalReviewNotes: 'Confirm requested site count during review.',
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
    reminderHistory: [
      { milestoneDays: 7, recordedAt: '2026-03-19' },
    ],
    history: [
      { id: 'PLATFORM-REQUEST-003-H1', date: '2026-03-10', type: 'submitted', message: 'Company access request submitted.' },
      { id: 'PLATFORM-REQUEST-003-H2', date: '2026-03-12', type: 'information_requested', message: 'Please provide the primary operating address.' },
      { id: 'PLATFORM-REQUEST-003-H3', date: '2026-03-19', type: 'reminder_recorded', reminderDays: 7, message: 'Simulated 7-day reminder recorded. No email was sent.' },
    ],
  },
  {
    id: 'PLATFORM-REQUEST-004',
    companyName: 'Redwood Civic Services',
    requesterName: 'Morgan Diaz',
    contactEmail: 'morgan.diaz@redwood.demo',
    message: 'Please review our application for a public works workspace.',
    submittedAt: '2026-04-07',
    status: 'approved',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [
      { id: 'PLATFORM-REQUEST-004-H1', date: '2026-04-07', type: 'submitted', message: 'Company access request submitted.' },
      { id: 'PLATFORM-REQUEST-004-H2', date: '2026-04-11', type: 'status_change', fromStatus: 'under_review', toStatus: 'approved', message: 'Request approved in the demo workflow.' },
    ],
  },
  {
    id: 'PLATFORM-REQUEST-005',
    companyName: 'Pinecrest Design Studio',
    requesterName: 'Alex Romero',
    contactEmail: 'alex.romero@pinecrest.demo',
    message: 'We would like to use SiteSense for studio facilities.',
    submittedAt: '2026-04-14',
    status: 'rejected',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [
      { id: 'PLATFORM-REQUEST-005-H1', date: '2026-04-14', type: 'submitted', message: 'Company access request submitted.' },
      { id: 'PLATFORM-REQUEST-005-H2', date: '2026-04-16', type: 'rejection', message: 'The submitted request did not include an eligible operating site.' },
    ],
  },
  {
    id: 'PLATFORM-REQUEST-006',
    companyName: 'Harborlight Event Group',
    requesterName: 'Jamie Wilson',
    contactEmail: 'jamie.wilson@harborlight.demo',
    message: 'Requesting an account for venue operations.',
    submittedAt: '2026-05-02',
    status: 'closed',
    lastInformationRequestDate: null,
    reminderHistory: [],
    history: [
      { id: 'PLATFORM-REQUEST-006-H1', date: '2026-05-02', type: 'submitted', message: 'Company access request submitted.' },
      { id: 'PLATFORM-REQUEST-006-H2', date: '2026-05-15', type: 'status_change', fromStatus: 'under_review', toStatus: 'closed', message: 'Request closed.' },
    ],
  },
]

const STATUS_LABELS: Record<PlatformCompanyRequestStatus, string> = {
  pending: 'Pending',
  under_review: 'Under Review',
  more_information_required: 'More Information Required',
  approved: 'Approved',
  rejected: 'Rejected',
  closed: 'Closed',
}

const DAY_MS = 24 * 60 * 60 * 1000

export function getCompanyRequestStatusLabel(status: PlatformCompanyRequestStatus): string {
  return STATUS_LABELS[status]
}

export function countOutstandingCompanyRequests(requests: PlatformCompanyRequest[]): number {
  return requests.filter(request =>
    request.status === 'pending' ||
    request.status === 'under_review' ||
    request.status === 'more_information_required',
  ).length
}

function utcDay(value: string | Date): number {
  if (value instanceof Date) {
    return Date.UTC(value.getUTCFullYear(), value.getUTCMonth(), value.getUTCDate())
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  if (!match) return Number.NaN
  return Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
}

export function getReminderMilestoneStates(
  request: PlatformCompanyRequest,
  referenceDate: string | Date,
): ReminderMilestoneState[] {
  const startDate = request.lastInformationRequestDate
    ? utcDay(request.lastInformationRequestDate)
    : Number.NaN
  const currentDate = utcDay(referenceDate)
  const elapsedDays = Number.isFinite(startDate) && Number.isFinite(currentDate)
    ? Math.floor((currentDate - startDate) / DAY_MS)
    : -1

  return REMINDER_MILESTONES.map(days => {
    const reminder = request.reminderHistory.find(item => item.milestoneDays === days)
    return {
      days,
      due: Boolean(request.status === 'more_information_required' && elapsedDays >= days && !reminder),
      recorded: Boolean(reminder),
      recordedAt: reminder?.recordedAt,
    }
  })
}

export function getEligibleReminderMilestones(
  request: PlatformCompanyRequest,
  referenceDate: string | Date,
): ReminderMilestoneDays[] {
  return getReminderMilestoneStates(request, referenceDate)
    .filter(milestone => milestone.due)
    .map(milestone => milestone.days)
}

export function recordCompanyRequestReminder(
  request: PlatformCompanyRequest,
  milestoneDays: ReminderMilestoneDays,
  recordedAt: Date,
): PlatformCompanyRequest {
  if (!getEligibleReminderMilestones(request, recordedAt).includes(milestoneDays)) return request
  const date = toRequestDateKey(recordedAt)
  return {
    ...request,
    reminderHistory: [...request.reminderHistory, { milestoneDays, recordedAt: date }],
    history: [...request.history, {
      id: `${request.id}-reminder-${milestoneDays}-${date}`,
      date,
      type: 'reminder_recorded',
      reminderDays: milestoneDays,
      message: `Simulated ${milestoneDays}-day reminder recorded. No email was sent.`,
    }],
  }
}

export function validateRequestMessage(message: string, purpose: 'information request' | 'rejection reason'): string | null {
  if (message.trim()) return null
  return purpose === 'information request'
    ? 'Enter a message requesting more information.'
    : 'Enter a rejection reason.'
}

export function toRequestDateKey(date: Date): string {
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(date.getUTCDate()).padStart(2, '0')}`
}
