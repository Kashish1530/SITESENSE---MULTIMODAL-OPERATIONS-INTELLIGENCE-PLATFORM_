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
}

export type ReminderMilestoneState = {
  days: ReminderMilestoneDays
  due: boolean
  recorded: boolean
  recordedAt?: string
}

export const REMINDER_MILESTONES: ReminderMilestoneDays[] = [7, 14, 21]

export const INITIAL_PLATFORM_COMPANY_REQUESTS: PlatformCompanyRequest[] = []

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
