import { useMemo, useState, type FormEvent } from 'react'
import { ArrowLeft, ClipboardList, Eye, Search } from 'lucide-react'
import {
  getCompanyRequestStatusLabel,
  getCompanyRequestType,
  getReminderMilestoneStates,
  PLATFORM_COMPANY_REQUEST_STATUSES,
  recordCompanyRequestReminder,
  toRequestDateKey,
  validateRequestMessage,
  type PlatformCompanyRequest,
  type PlatformCompanyRequestStatus,
  type PlatformCompanyRequestType,
  type ReminderMilestoneDays,
} from '../../data/platformCompanyRequests'

export type SubscriptionApprovalInput = {
  planId?: string
  billingCycle?: string
  startDate: string
  endDate?: string
  internalReviewNote?: string
}

export type SubscriptionPlanOption = {
  id: string
  name: string
  billingCycle: string
  durationMonths: number
  isActive: boolean
  description?: string
  price?: number
  maxUsers?: number | null
  maxSites?: number | null
  features?: string[]
}
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { NewPlatformAuditEvent } from '../../data/platformAuditLogs'
import { formatPlatformDate, type PlatformDateFormat } from '../../data/platformSettings'

type PlatformCompanyRequestsProps = {
  admin: PlatformAdmin
  requests: PlatformCompanyRequest[]
  onRequestsChange: (requests: PlatformCompanyRequest[]) => void
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
  dateFormat?: PlatformDateFormat
  now?: () => Date
  isSynced?: boolean
  onTransitionRequest?: (
    request: PlatformCompanyRequest,
    status: PlatformCompanyRequestStatus,
    type: 'status_change' | 'information_requested' | 'rejection',
    messageText?: string,
  ) => Promise<PlatformCompanyRequest>
  onRecordReminderRequest?: (
    request: PlatformCompanyRequest,
    days: ReminderMilestoneDays,
  ) => Promise<PlatformCompanyRequest>
  onApproveSubscriptionRequest?: (
    request: PlatformCompanyRequest,
    payload: SubscriptionApprovalInput,
  ) => Promise<PlatformCompanyRequest>
  onRejectSubscriptionRequest?: (
    request: PlatformCompanyRequest,
    rejectionReason: string,
    internalReviewNote?: string,
  ) => Promise<PlatformCompanyRequest>
  subscriptionPlans?: SubscriptionPlanOption[]
  onUpdateSubscriptionDates?: (
    request: PlatformCompanyRequest,
    payload: { startDate: string; endDate: string; reason?: string },
  ) => Promise<PlatformCompanyRequest>
  onRevokeSubscription?: (
    request: PlatformCompanyRequest,
    reason?: string,
  ) => Promise<PlatformCompanyRequest>
}

type RequestFilter = 'all' | PlatformCompanyRequestStatus
type TypeFilter = 'all' | PlatformCompanyRequestType
type MessageAction = 'information' | 'rejection' | 'approve_subscription'

const STATUS_COLORS: Record<PlatformCompanyRequestStatus, string> = {
  pending: 'bg-amber-50 text-amber-700',
  under_review: 'bg-blue-50 text-blue-700',
  more_information_required: 'bg-violet-50 text-violet-700',
  approved: 'bg-emerald-50 text-emerald-700',
  rejected: 'bg-red-50 text-red-700',
  closed: 'bg-slate-100 text-slate-600',
}

function createHistoryId(requestId: string, action: string, date: string) {
  return `${requestId}-${action}-${date}-${Math.random().toString(36).slice(2, 8)}`
}

export default function PlatformCompanyRequests({
  admin,
  requests,
  onRequestsChange,
  onRecordAuditEvent,
  dateFormat = 'DD-MM-YYYY',
  now = () => new Date(),
  onTransitionRequest,
  onRecordReminderRequest,
  onApproveSubscriptionRequest,
  onRejectSubscriptionRequest,
  onUpdateSubscriptionDates,
  onRevokeSubscription,
}: PlatformCompanyRequestsProps) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<RequestFilter>('all')
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [messageAction, setMessageAction] = useState<MessageAction | null>(null)
  const [message, setMessage] = useState('')
  const [internalNote, setInternalNote] = useState('')
  const [approveStartDate, setApproveStartDate] = useState('')
  const [approveEndDate, setApproveEndDate] = useState('')
  const [approveBillingCycle, setApproveBillingCycle] = useState('yearly')
  const [approvePlanId, setApprovePlanId] = useState('')
  const [subscriptionAction, setSubscriptionAction] = useState<'dates' | 'revoke' | null>(null)
  const [revokeReason, setRevokeReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [messageError, setMessageError] = useState('')
  const [apiError, setApiError] = useState('')

  const counts = useMemo(() => Object.fromEntries(
    PLATFORM_COMPANY_REQUEST_STATUSES.map(status => [
      status,
      requests.filter(request => request.status === status).length,
    ]),
  ) as Record<PlatformCompanyRequestStatus, number>, [requests])

  const visibleRequests = useMemo(() => {
    const normalized = query.trim().toLowerCase()
    return requests.filter(request => {
      const matchesStatus = filter === 'all' || request.status === filter
      const matchesType = typeFilter === 'all' || getCompanyRequestType(request) === typeFilter
      const matchesQuery = !normalized || [request.companyName, request.requesterName, request.contactEmail, request.companyId || '', request.planName || '']
        .some(value => value.toLowerCase().includes(normalized))
      return matchesStatus && matchesType && matchesQuery
    })
  }, [filter, query, requests, typeFilter])

  const selectedRequest = requests.find(request => request.id === selectedId) ?? null

  function updateRequest(requestId: string, update: (request: PlatformCompanyRequest) => PlatformCompanyRequest) {
    onRequestsChange(requests.map(request => request.id === requestId ? update(request) : request))
  }

  async function transition(request: PlatformCompanyRequest, status: PlatformCompanyRequestStatus, type: 'status_change' | 'rejection', messageText?: string) {
    setApiError('')
    if (onTransitionRequest) {
      try {
        const updated = await onTransitionRequest(request, status, type, messageText)
        updateRequest(request.id, () => updated)
        setMessageAction(null)
        setMessage('')
        setMessageError('')
      } catch (err: any) {
        setApiError(err?.message || 'Unable to update company request.')
      }
      return
    }
    const date = toRequestDateKey(now())
    const action = status === 'under_review' ? 'request_marked_under_review'
      : status === 'approved' ? 'request_approved'
        : status === 'rejected' ? 'request_rejected'
          : status === 'closed' ? 'request_closed' : `request_status_changed_${status}`
    updateRequest(request.id, current => ({
      ...current,
      status,
      history: [...current.history, {
        id: createHistoryId(request.id, status, date),
        date,
        type,
        fromStatus: current.status,
        toStatus: status,
        ...(messageText ? { message: messageText } : {}),
      }],
    }))
    onRecordAuditEvent({
      category: 'company_requests', action, actor: admin,
      targetType: 'Company Request', targetId: request.id, targetName: request.companyName,
      timestamp: now(), details: {
        fromStatus: request.status,
        toStatus: status,
        ...(messageText ? { message: messageText } : {}),
      },
    })
    setMessageAction(null)
    setMessage('')
    setMessageError('')
  }

  function addMonths(dateKey: string, months: number): string {
    const [year, month, day] = dateKey.split('-').map(Number)
    if (!year || !month || !day) return dateKey
    const target = new Date(Date.UTC(year, month - 1 + months, 1))
    const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate()
    const clamped = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth(), Math.min(day, lastDay)))
    return toRequestDateKey(clamped)
  }

  function beginMessageAction(action: MessageAction) {
    setMessageAction(action)
    setMessage('')
    setInternalNote('')
    setMessageError('')
    if (action === 'approve_subscription' && selectedRequest) {
      const start = toRequestDateKey(now())
      const duration = selectedRequest.requestedDurationMonths || 12
      setApproveStartDate(start)
      setApproveEndDate(addMonths(start, duration))
      setApproveBillingCycle(selectedRequest.billingCycle || 'yearly')
      setApprovePlanId(selectedRequest.planId || '')
    }
  }

  async function submitSubscriptionApproval(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedRequest) return
    if (!approveStartDate) {
      setMessageError('Enter a subscription start date.')
      return
    }
    if (approveEndDate && approveEndDate <= approveStartDate) {
      setMessageError('Subscription end date must be after the start date.')
      return
    }
    const payload: SubscriptionApprovalInput = {
      planId: approvePlanId || undefined,
      billingCycle: approveBillingCycle || undefined,
      startDate: approveStartDate,
      endDate: approveEndDate || undefined,
      internalReviewNote: internalNote.trim() || undefined,
    }
    setMessageError('')
    if (onApproveSubscriptionRequest) {
      setBusy(true)
      try {
        const updated = await onApproveSubscriptionRequest(selectedRequest, payload)
        updateRequest(selectedRequest.id, () => updated)
        setMessageAction(null)
      } catch (err: any) {
        setApiError(err?.message || 'Unable to approve subscription request.')
      } finally {
        setBusy(false)
      }
      return
    }
    await transition(selectedRequest, 'approved', 'status_change', `Subscription approved for ${selectedRequest.planName || 'the requested plan'} from ${approveStartDate} to ${approveEndDate}.`)
  }

  async function submitMessageAction(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedRequest || !messageAction) return
    const purpose = messageAction === 'information' ? 'information request' : 'rejection reason'
    const validationError = validateRequestMessage(message, purpose)
    if (validationError) {
      setMessageError(validationError)
      return
    }

    if (messageAction === 'information') {
      if (onTransitionRequest) {
        try {
          const updated = await onTransitionRequest(
            selectedRequest,
            'more_information_required',
            'information_requested',
            message.trim(),
          )
          updateRequest(selectedRequest.id, () => updated)
          setMessageAction(null)
          setMessage('')
          setMessageError('')
        } catch (err: any) {
          setApiError(err?.message || 'Unable to record information request.')
        }
        return
      }
      const date = toRequestDateKey(now())
      updateRequest(selectedRequest.id, request => ({
        ...request,
        status: 'more_information_required',
        lastInformationRequestDate: date,
        reminderHistory: [],
        history: [...request.history, {
          id: createHistoryId(request.id, 'information-requested', date),
          date,
          type: 'information_requested',
          fromStatus: request.status,
          toStatus: 'more_information_required',
          message: message.trim(),
        }],
      }))
      onRecordAuditEvent({
        category: 'company_requests', action: 'request_more_information', actor: admin,
        targetType: 'Company Request', targetId: selectedRequest.id, targetName: selectedRequest.companyName,
        timestamp: now(), details: {
          fromStatus: selectedRequest.status,
          toStatus: 'more_information_required',
          message: message.trim(),
        },
      })
      setMessageAction(null)
      setMessage('')
      setMessageError('')
      return
    }
    if (getCompanyRequestType(selectedRequest) === 'subscription' && onRejectSubscriptionRequest) {
      setBusy(true)
      try {
        const updated = await onRejectSubscriptionRequest(selectedRequest, message.trim(), internalNote.trim() || undefined)
        updateRequest(selectedRequest.id, () => updated)
        setMessageAction(null)
        setMessage('')
        setInternalNote('')
        setMessageError('')
      } catch (err: any) {
        setApiError(err?.message || 'Unable to reject subscription request.')
      } finally {
        setBusy(false)
      }
      return
    }
    await transition(selectedRequest, 'rejected', 'rejection', message.trim())
  }

  function beginSubscriptionAction(action: 'dates' | 'revoke') {
    setSubscriptionAction(action)
    setMessageAction(null)
    setMessageError('')
    setRevokeReason('')
    if (action === 'dates' && selectedRequest) {
      setApproveStartDate(selectedRequest.subscriptionStartDate || toRequestDateKey(now()))
      setApproveEndDate(selectedRequest.subscriptionEndDate || addMonths(toRequestDateKey(now()), 12))
    }
  }

  async function submitSubscriptionDates(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedRequest?.subscriptionId) return
    if (!approveStartDate || !approveEndDate) {
      setMessageError('Enter both a start and an end date.')
      return
    }
    if (approveEndDate <= approveStartDate) {
      setMessageError('Subscription end date must be after the start date.')
      return
    }
    const payload = { startDate: approveStartDate, endDate: approveEndDate, reason: internalNote.trim() || undefined }
    setMessageError('')
    if (onUpdateSubscriptionDates) {
      setBusy(true)
      try {
        const updated = await onUpdateSubscriptionDates(selectedRequest, payload)
        updateRequest(selectedRequest.id, () => updated)
        setSubscriptionAction(null)
        setInternalNote('')
      } catch (err: any) {
        setApiError(err?.message || 'Unable to change subscription dates.')
      } finally {
        setBusy(false)
      }
      return
    }
    const date = toRequestDateKey(now())
    updateRequest(selectedRequest.id, current => ({
      ...current,
      subscriptionStartDate: approveStartDate,
      subscriptionEndDate: approveEndDate,
      history: [...current.history, {
        id: createHistoryId(current.id, 'dates-changed', date),
        date,
        type: 'status_change',
        message: `Subscription dates changed to ${approveStartDate} to ${approveEndDate}.`,
      }],
    }))
    setSubscriptionAction(null)
    setInternalNote('')
  }

  async function submitSubscriptionRevocation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedRequest?.subscriptionId) return
    if (!revokeReason.trim()) {
      setMessageError('Enter a reason for revoking this subscription.')
      return
    }
    setMessageError('')
    if (onRevokeSubscription) {
      setBusy(true)
      try {
        const updated = await onRevokeSubscription(selectedRequest, revokeReason.trim())
        updateRequest(selectedRequest.id, () => updated)
        setSubscriptionAction(null)
        setRevokeReason('')
      } catch (err: any) {
        setApiError(err?.message || 'Unable to revoke subscription.')
      } finally {
        setBusy(false)
      }
      return
    }
    const date = toRequestDateKey(now())
    updateRequest(selectedRequest.id, current => ({
      ...current,
      subscriptionStatus: 'revoked',
      revocationReason: revokeReason.trim(),
      history: [...current.history, {
        id: createHistoryId(current.id, 'revoked', date),
        date,
        type: 'status_change',
        fromStatus: 'approved',
        toStatus: 'approved',
        message: `Subscription revoked. Reason: ${revokeReason.trim()}`,
      }],
    }))
    setSubscriptionAction(null)
    setRevokeReason('')
  }

  async function approveRequest(request: PlatformCompanyRequest) {
    if (!window.confirm(`Approve the request from ${request.companyName}? This will not create a company or invite a Company Admin.`)) return
    await transition(request, 'approved', 'status_change', 'Request approved in the demo workflow. No company or admin account was created.')
  }

  async function closeRequest(request: PlatformCompanyRequest) {
    await transition(request, 'closed', 'status_change', 'Request closed.')
  }

  async function recordReminder(request: PlatformCompanyRequest, days: ReminderMilestoneDays) {
    setApiError('')
    if (onRecordReminderRequest) {
      try {
        const updated = await onRecordReminderRequest(request, days)
        updateRequest(request.id, () => updated)
      } catch (err: any) {
        setApiError(err?.message || 'Unable to record reminder milestone.')
      }
      return
    }
    const referenceDate = now()
    const updated = recordCompanyRequestReminder(request, days, referenceDate)
    if (updated === request) return
    updateRequest(request.id, () => updated)
    onRecordAuditEvent({
      category: 'company_requests', action: 'simulated_reminder_recorded', actor: admin,
      targetType: 'Company Request', targetId: request.id, targetName: request.companyName,
      timestamp: referenceDate,
      details: { milestoneDays: days, note: 'Simulated only; no email was sent.' },
    })
  }

  if (selectedRequest) {
    const reminderStates = getReminderMilestoneStates(selectedRequest, now())
    return (
      <section className="mx-auto max-w-5xl space-y-5">
        <div>
          <button type="button" onClick={() => { setSelectedId(null); setMessageAction(null); setSubscriptionAction(null) }} className="mb-4 inline-flex items-center gap-2 rounded-lg px-2 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50">
            <ArrowLeft size={17} /> Back to requests
          </button>
          <div className="flex flex-wrap items-start justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div>
              <p className="text-sm font-semibold text-blue-600">Company request details</p>
              <h2 className="mt-1 text-2xl font-bold text-slate-900">{selectedRequest.companyName}</h2>
              <p className="mt-1 text-sm text-slate-500">Request ID: {selectedRequest.id}</p>
            </div>
            <StatusBadge status={selectedRequest.status} />
          </div>
        </div>

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="text-base font-semibold text-slate-900">Request information</h3>
          <dl className="mt-4 grid gap-x-8 sm:grid-cols-2">
            <Detail label="Requester" value={selectedRequest.requesterName} />
            <Detail label="Contact email" value={selectedRequest.contactEmail} />
            <Detail label="Phone number" value={selectedRequest.phoneNumber || 'Not provided'} />
            <Detail label="Submission date" value={formatPlatformDate(selectedRequest.submittedAt, dateFormat)} />
            <Detail label="Business description" value={selectedRequest.message} />
            <Detail label="Last information-request date" value={formatPlatformDate(selectedRequest.lastInformationRequestDate, dateFormat)} />
            <Detail label="Internal review notes" value={selectedRequest.internalReviewNotes || 'None'} />
          </dl>
        </section>

        {getCompanyRequestType(selectedRequest) === 'subscription' && (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="text-base font-semibold text-slate-900">Subscription request details</h3>
            <dl className="mt-4 grid gap-x-8 sm:grid-cols-2">
              <Detail label="Request type" value="Subscription Request" />
              <Detail label="Company identifier" value={selectedRequest.companyId || '—'} />
              <Detail label="Subscription" value={selectedRequest.planName || 'SiteSense Subscription'} />
              <Detail label="Additional comments" value={selectedRequest.comments || selectedRequest.message} />
              <Detail label="Previous subscription" value={selectedRequest.previousSubscriptionSummary || 'None'} />
              {selectedRequest.rejectionReason && <Detail label="Rejection reason" value={selectedRequest.rejectionReason} />}
              {selectedRequest.reviewedByName && (
                <Detail label="Reviewed by" value={`${selectedRequest.reviewedByName}${selectedRequest.reviewedByEmail ? ` (${selectedRequest.reviewedByEmail})` : ''}`} />
              )}
            </dl>
          </section>
        )}

        {getCompanyRequestType(selectedRequest) === 'subscription' && selectedRequest.subscriptionId && (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="text-base font-semibold text-slate-900">Subscription management</h3>
            <dl className="mt-4 grid gap-x-8 sm:grid-cols-2">
              <Detail label="Subscription status" value={selectedRequest.subscriptionStatus || '—'} />
              <Detail label="Start date" value={selectedRequest.subscriptionStartDate ? formatPlatformDate(selectedRequest.subscriptionStartDate, dateFormat) : '—'} />
              <Detail label="End date" value={selectedRequest.subscriptionEndDate ? formatPlatformDate(selectedRequest.subscriptionEndDate, dateFormat) : '—'} />
              {selectedRequest.revocationReason && <Detail label="Revocation reason" value={selectedRequest.revocationReason} />}
            </dl>
            {subscriptionAction === 'dates' ? (
              <form onSubmit={submitSubscriptionDates} className="mt-4 space-y-3" aria-label="Change subscription dates">
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block text-sm font-medium text-slate-700">
                    Subscription start date
                    <input type="date" value={approveStartDate} onChange={event => setApproveStartDate(event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                  </label>
                  <label className="block text-sm font-medium text-slate-700">
                    Subscription end date
                    <input type="date" value={approveEndDate} onChange={event => setApproveEndDate(event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                  </label>
                </div>
                <label className="block text-sm font-medium text-slate-700">
                  Reason (optional)
                  <textarea value={internalNote} onChange={event => setInternalNote(event.target.value)} rows={2} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                </label>
                {messageError && <p role="alert" className="text-sm text-red-700">{messageError}</p>}
                <div className="flex flex-wrap gap-2">
                  <button type="submit" disabled={busy} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">{busy ? 'Saving...' : 'Save Dates'}</button>
                  <button type="button" onClick={() => { setSubscriptionAction(null); setMessageError('') }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                </div>
              </form>
            ) : subscriptionAction === 'revoke' ? (
              <form onSubmit={submitSubscriptionRevocation} className="mt-4 space-y-3" aria-label="Revoke subscription">
                <p className="text-sm text-slate-600">
                  Revoking immediately removes this company’s access to SiteSense. The company must submit a new
                  request to regain access.
                </p>
                <label htmlFor="revoke-reason" className="block text-sm font-medium text-slate-700">Revocation reason</label>
                <textarea id="revoke-reason" value={revokeReason} onChange={event => { setRevokeReason(event.target.value); setMessageError('') }} rows={3} aria-invalid={Boolean(messageError)} className="block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                {messageError && <p role="alert" className="text-sm text-red-700">{messageError}</p>}
                <div className="flex flex-wrap gap-2">
                  <button type="submit" disabled={busy} className="rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-60">{busy ? 'Revoking...' : 'Confirm Revocation'}</button>
                  <button type="button" onClick={() => { setSubscriptionAction(null); setMessageError('') }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                </div>
              </form>
            ) : (
              <div className="mt-4 flex flex-wrap gap-2">
                {(selectedRequest.subscriptionStatus === 'active' || selectedRequest.subscriptionStatus === 'expired') && (
                  <button type="button" onClick={() => beginSubscriptionAction('dates')} className="rounded-lg border border-blue-200 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50">Change Subscription Dates</button>
                )}
                {selectedRequest.subscriptionStatus === 'active' && (
                  <button type="button" onClick={() => beginSubscriptionAction('revoke')} className="rounded-lg border border-red-200 px-3 py-2 text-sm font-semibold text-red-700 hover:bg-red-50">Revoke Subscription</button>
                )}
              </div>
            )}
          </section>
        )}

        {selectedRequest.status === 'more_information_required' && (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="font-semibold text-slate-900">Simulated reminder tracking</h3>
            <p className="mt-1 text-sm text-slate-500">Recording a reminder only updates this demo history. No email is sent and no requester is contacted.</p>
            <ul className="mt-4 space-y-3">
              {reminderStates.map(({ days, due, recorded, recordedAt }) => (
                <li key={days} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-100 px-4 py-3">
                  <span className="text-sm text-slate-700">{days}-day milestone</span>
                  {recorded ? (
                    <span className="text-sm font-medium text-emerald-700">Recorded on {formatPlatformDate(recordedAt, dateFormat)}</span>
                  ) : due ? (
                    <button type="button" onClick={() => recordReminder(selectedRequest, days)} className="rounded-lg border border-blue-200 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50">
                      Record simulated {days}-day reminder
                    </button>
                  ) : (
                    <span className="text-sm text-slate-500">Not due yet</span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="font-semibold text-slate-900">Request history</h3>
          <ol className="mt-4 space-y-4">
            {selectedRequest.history.map(entry => (
              <li key={entry.id} className="border-l-2 border-blue-100 pl-4">
                <p className="text-xs font-medium text-slate-500">{formatPlatformDate(entry.date, dateFormat)}</p>
                <p className="mt-0.5 text-sm font-semibold text-slate-800">{historyTitle(entry.type, entry.reminderDays)}</p>
                {entry.fromStatus && entry.toStatus && <p className="text-xs text-slate-500">{getCompanyRequestStatusLabel(entry.fromStatus)} → {getCompanyRequestStatusLabel(entry.toStatus)}</p>}
                {entry.message && <p className="mt-1 text-sm text-slate-600">{entry.message}</p>}
              </li>
            ))}
          </ol>
        </section>

        {(messageAction || canTakeAction(selectedRequest.status)) && (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="font-semibold text-slate-900">Review actions</h3>
            {messageAction === 'approve_subscription' ? (
              <form onSubmit={submitSubscriptionApproval} className="mt-4 space-y-3" aria-label="Approve subscription request">
                <p className="text-sm text-slate-600">
                  Approve the <strong>{selectedRequest.planName || 'SiteSense Subscription'}</strong> for{' '}
                  <strong>{selectedRequest.companyName}</strong>. Set the start date and confirm the expiry date —
                  access opens for the company as soon as you approve.
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block text-sm font-medium text-slate-700">
                    Subscription start date
                    <input type="date" value={approveStartDate} onChange={event => { setApproveStartDate(event.target.value); if (event.target.value) setApproveEndDate(addMonths(event.target.value, selectedRequest.requestedDurationMonths || 12)) }} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                  </label>
                  <label className="block text-sm font-medium text-slate-700">
                    Subscription expiry date
                    <input type="date" value={approveEndDate} onChange={event => setApproveEndDate(event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                  </label>
                </div>
                <label className="block text-sm font-medium text-slate-700">
                  Internal review note (optional)
                  <textarea value={internalNote} onChange={event => setInternalNote(event.target.value)} rows={2} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                </label>
                {messageError && <p role="alert" className="text-sm text-red-700">{messageError}</p>}
                <div className="flex flex-wrap gap-2">
                  <button type="submit" disabled={busy} className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60">{busy ? 'Approving...' : 'Confirm Approval'}</button>
                  <button type="button" onClick={() => { setMessageAction(null); setMessageError('') }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                </div>
              </form>
            ) : messageAction ? (
              <form onSubmit={submitMessageAction} className="mt-4 space-y-3">
                <label htmlFor="request-action-message" className="block text-sm font-medium text-slate-700">
                  {messageAction === 'information' ? 'Message requesting more information' : 'Rejection reason'}
                </label>
                <textarea id="request-action-message" value={message} onChange={event => { setMessage(event.target.value); setMessageError('') }} rows={4} aria-invalid={Boolean(messageError)} aria-describedby={messageError ? 'request-action-error' : undefined} className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                {getCompanyRequestType(selectedRequest) === 'subscription' && messageAction === 'rejection' && (
                  <label htmlFor="request-internal-note" className="block text-sm font-medium text-slate-700">
                    Internal review note (optional)
                    <textarea id="request-internal-note" value={internalNote} onChange={event => setInternalNote(event.target.value)} rows={2} className="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                  </label>
                )}
                <p className="text-xs text-slate-500">This message is recorded in demo history only. No email is sent.</p>
                {messageError && <p id="request-action-error" role="alert" className="text-sm text-red-700">{messageError}</p>}
                <div className="flex flex-wrap gap-2">
                  <button type="submit" disabled={busy} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-60">{busy ? 'Working...' : messageAction === 'information' ? 'Record Information Request' : 'Confirm Rejection'}</button>
                  <button type="button" onClick={() => { setMessageAction(null); setMessageError('') }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                </div>
              </form>
            ) : getCompanyRequestType(selectedRequest) === 'subscription' ? (
              <div className="mt-4 flex flex-wrap gap-2">
                {selectedRequest.status === 'pending' && <>
                  <button type="button" onClick={() => beginMessageAction('approve_subscription')} className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700">Approve Request</button>
                  <button type="button" onClick={() => beginMessageAction('rejection')} className="rounded-lg border border-red-200 px-3 py-2 text-sm font-semibold text-red-700 hover:bg-red-50">Reject Request</button>
                </>}
              </div>
            ) : (
              <div className="mt-4 flex flex-wrap gap-2">
                {selectedRequest.status === 'pending' && <button type="button" onClick={() => transition(selectedRequest, 'under_review', 'status_change', 'Review started.')} className="rounded-lg border border-blue-200 px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50">Mark Under Review</button>}
                {(selectedRequest.status === 'pending' || selectedRequest.status === 'under_review') && <button type="button" onClick={() => beginMessageAction('information')} className="rounded-lg border border-violet-200 px-3 py-2 text-sm font-semibold text-violet-700 hover:bg-violet-50">Request More Information</button>}
                {canApproveOrReject(selectedRequest.status) && <>
                  <button type="button" onClick={() => approveRequest(selectedRequest)} className="rounded-lg bg-emerald-600 px-3 py-2 text-sm font-semibold text-white hover:bg-emerald-700">Approve</button>
                  <button type="button" onClick={() => beginMessageAction('rejection')} className="rounded-lg border border-red-200 px-3 py-2 text-sm font-semibold text-red-700 hover:bg-red-50">Reject</button>
                </>}
                {selectedRequest.status !== 'closed' && selectedRequest.status !== 'approved' && selectedRequest.status !== 'rejected' && <button type="button" onClick={() => closeRequest(selectedRequest)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Close Request</button>}
                {(selectedRequest.status === 'approved' || selectedRequest.status === 'rejected') && <button type="button" onClick={() => closeRequest(selectedRequest)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Close Request</button>}
              </div>
            )}
          </section>
        )}
      </section>
    )
  }

  // Requests table on desktop; the same rows restyle into stacked cards
  // below lg (mobile: no horizontal scrolling, all fields visible in the
  // card, labelled via data-label).
  const mobileLabel =
    'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Company Requests</h2>
          <p className="mt-1 text-sm text-slate-500">Review and track demo company access requests.</p>
        </div>
      </section>
      {apiError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{apiError}</p>}

      <section aria-label="Request status counts" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {PLATFORM_COMPANY_REQUEST_STATUSES.map(status => (
          <article key={status} className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <p className="text-xs font-medium text-slate-500">{getCompanyRequestStatusLabel(status)}</p>
            <p className="mt-1 text-xl font-bold text-slate-900">{counts[status]}</p>
          </article>
        ))}
      </section>

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <label className="relative block w-full sm:max-w-sm">
            <span className="sr-only">Search requests by company name, requester, or email</span>
            <Search size={17} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input type="search" aria-label="Search company requests" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search company, requester, or email" className="w-full rounded-lg border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 text-sm font-medium text-slate-600">
              Request Type
              <select aria-label="Filter requests by type" value={typeFilter} onChange={event => setTypeFilter(event.target.value as TypeFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800">
                <option value="all">All requests ({requests.length})</option>
                <option value="company_registration">Company Registration Requests ({requests.filter(r => getCompanyRequestType(r) === 'company_registration').length})</option>
                <option value="subscription">Subscription Requests ({requests.filter(r => getCompanyRequestType(r) === 'subscription').length})</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm font-medium text-slate-600">
              Status
              <select aria-label="Filter requests by status" value={filter} onChange={event => setFilter(event.target.value as RequestFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800">
                <option value="all">All statuses ({requests.length})</option>
                {PLATFORM_COMPANY_REQUEST_STATUSES.map(status => <option key={status} value={status}>{getCompanyRequestStatusLabel(status)} ({counts[status]})</option>)}
              </select>
            </label>
          </div>
        </div>
        <p className="border-b border-slate-100 bg-slate-50/70 px-4 py-2.5 text-xs text-slate-500">Demo requests are stored in memory only. No email is sent from this workspace.</p>
        {visibleRequests.length === 0 ? (
          <div className="px-6 py-16 text-center">
            <ClipboardList size={28} className="mx-auto text-slate-300" />
            <h3 className="mt-3 font-semibold text-slate-800">No requests found</h3>
            <p className="mt-1 text-sm text-slate-500">Try another search or status filter.</p>
          </div>
        ) : (
          <div className="overflow-x-auto max-lg:overflow-x-visible">
            <table className="w-full min-w-[780px] text-left text-sm max-lg:block max-lg:min-w-0">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500 max-lg:hidden">
                <tr>
                  <th scope="col" className="px-4 py-3">Company</th>
                  <th scope="col" className="px-4 py-3">Type</th>
                  <th scope="col" className="px-4 py-3">Requester</th>
                  <th scope="col" className="px-4 py-3">Contact email</th>
                  <th scope="col" className="px-4 py-3">Submitted</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                {visibleRequests.map(request => (
                  <tr key={request.id} className="max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs">
                    <td data-label="Company" className={`px-4 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                      <span className="font-semibold text-slate-900">{request.companyName}</span>
                      {getCompanyRequestType(request) === 'subscription' && (
                        <span className="block text-xs font-normal text-slate-500">
                          {request.companyId}
                        </span>
                      )}
                    </td>
                    <td data-label="Type" className={`px-4 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                      <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${getCompanyRequestType(request) === 'subscription' ? 'bg-violet-50 text-violet-700' : 'bg-slate-100 text-slate-600'}`}>
                        {getCompanyRequestType(request) === 'subscription' ? 'Subscription Request' : 'Company Registration'}
                      </span>
                    </td>
                    <td data-label="Requester" className={`px-4 py-4 text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{request.requesterName}</td>
                    <td data-label="Contact Email" className={`px-4 py-4 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-all ${mobileLabel}`}>{request.contactEmail}</td>
                    <td data-label="Submitted" className={`px-4 py-4 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{formatPlatformDate(request.submittedAt, dateFormat)}</td>
                    <td data-label="Status" className={`px-4 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}><StatusBadge status={request.status} /></td>
                    <td className="px-4 py-4 max-lg:block max-lg:px-0 max-lg:pt-2"><button type="button" aria-label={`View request from ${request.companyName}`} onClick={() => { setSelectedId(request.id); setMessageAction(null) }} className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50"><Eye size={16} /> View</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

function canApproveOrReject(status: PlatformCompanyRequestStatus) {
  return status === 'under_review' || status === 'more_information_required'
}

function canTakeAction(status: PlatformCompanyRequestStatus) {
  return status !== 'closed'
}

function historyTitle(type: PlatformCompanyRequest['history'][number]['type'], reminderDays?: number) {
  if (type === 'submitted') return 'Request submitted'
  if (type === 'information_requested') return 'More information requested'
  if (type === 'rejection') return 'Request rejected'
  if (type === 'reminder_recorded') return `${reminderDays}-day reminder recorded (simulated)`
  return 'Status updated'
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div className="border-t border-slate-100 py-3">
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-900">{value}</dd>
    </div>
  )
}

function StatusBadge({ status }: { status: PlatformCompanyRequestStatus }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_COLORS[status]}`}>{getCompanyRequestStatusLabel(status)}</span>
}
