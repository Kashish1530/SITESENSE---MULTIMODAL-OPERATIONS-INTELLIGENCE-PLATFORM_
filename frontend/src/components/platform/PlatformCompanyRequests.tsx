import { useMemo, useState, type FormEvent } from 'react'
import { ArrowLeft, ClipboardList, Eye, Search } from 'lucide-react'
import {
  getCompanyRequestStatusLabel,
  getReminderMilestoneStates,
  PLATFORM_COMPANY_REQUEST_STATUSES,
  recordCompanyRequestReminder,
  toRequestDateKey,
  validateRequestMessage,
  type PlatformCompanyRequest,
  type PlatformCompanyRequestStatus,
  type ReminderMilestoneDays,
} from '../../data/platformCompanyRequests'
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
}

type RequestFilter = 'all' | PlatformCompanyRequestStatus
type MessageAction = 'information' | 'rejection'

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
  isSynced = false,
  onTransitionRequest,
  onRecordReminderRequest,
}: PlatformCompanyRequestsProps) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<RequestFilter>('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [messageAction, setMessageAction] = useState<MessageAction | null>(null)
  const [message, setMessage] = useState('')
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
      const matchesQuery = !normalized || [request.companyName, request.requesterName, request.contactEmail]
        .some(value => value.toLowerCase().includes(normalized))
      return matchesStatus && matchesQuery
    })
  }, [filter, query, requests])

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

  function beginMessageAction(action: MessageAction) {
    setMessageAction(action)
    setMessage('')
    setMessageError('')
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
    await transition(selectedRequest, 'rejected', 'rejection', message.trim())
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
          <button type="button" onClick={() => { setSelectedId(null); setMessageAction(null) }} className="mb-4 inline-flex items-center gap-2 rounded-lg px-2 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50">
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
            {messageAction ? (
              <form onSubmit={submitMessageAction} className="mt-4 space-y-3">
                <label htmlFor="request-action-message" className="block text-sm font-medium text-slate-700">
                  {messageAction === 'information' ? 'Message requesting more information' : 'Rejection reason'}
                </label>
                <textarea id="request-action-message" value={message} onChange={event => { setMessage(event.target.value); setMessageError('') }} rows={4} aria-invalid={Boolean(messageError)} aria-describedby={messageError ? 'request-action-error' : undefined} className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
                <p className="text-xs text-slate-500">This message is recorded in demo history only. No email is sent.</p>
                {messageError && <p id="request-action-error" role="alert" className="text-sm text-red-700">{messageError}</p>}
                <div className="flex flex-wrap gap-2">
                  <button type="submit" className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white">{messageAction === 'information' ? 'Record Information Request' : 'Confirm Rejection'}</button>
                  <button type="button" onClick={() => { setMessageAction(null); setMessageError('') }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                </div>
              </form>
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

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Company Requests</h2>
          <p className="mt-1 text-sm text-slate-500">Review and track demo company access requests.</p>
        </div>
        <div className={`rounded-lg border px-3 py-2 text-xs font-medium ${isSynced ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-amber-200 bg-amber-50 text-amber-800'}`}>
          {isSynced
            ? 'Synced with PostgreSQL & System Audit Log.'
            : 'Demo-only data. Changes reset when the app reloads.'}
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
          <label className="flex items-center gap-2 text-sm font-medium text-slate-600">
            Status
            <select aria-label="Filter requests by status" value={filter} onChange={event => setFilter(event.target.value as RequestFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800">
              <option value="all">All statuses ({requests.length})</option>
              {PLATFORM_COMPANY_REQUEST_STATUSES.map(status => <option key={status} value={status}>{getCompanyRequestStatusLabel(status)} ({counts[status]})</option>)}
            </select>
          </label>
        </div>
        <p className="border-b border-slate-100 bg-slate-50/70 px-4 py-2.5 text-xs text-slate-500">Demo requests are stored in memory only. No email is sent from this workspace.</p>
        {visibleRequests.length === 0 ? (
          <div className="px-6 py-16 text-center">
            <ClipboardList size={28} className="mx-auto text-slate-300" />
            <h3 className="mt-3 font-semibold text-slate-800">No requests found</h3>
            <p className="mt-1 text-sm text-slate-500">Try another search or status filter.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-3">Company</th>
                  <th scope="col" className="px-4 py-3">Requester</th>
                  <th scope="col" className="px-4 py-3">Contact email</th>
                  <th scope="col" className="px-4 py-3">Submitted</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleRequests.map(request => (
                  <tr key={request.id}>
                    <td className="px-4 py-4 font-semibold text-slate-900">{request.companyName}</td>
                    <td className="px-4 py-4 text-slate-700">{request.requesterName}</td>
                    <td className="px-4 py-4 text-slate-600">{request.contactEmail}</td>
                    <td className="px-4 py-4 text-slate-600">{formatPlatformDate(request.submittedAt, dateFormat)}</td>
                    <td className="px-4 py-4"><StatusBadge status={request.status} /></td>
                    <td className="px-4 py-4"><button type="button" aria-label={`View request from ${request.companyName}`} onClick={() => { setSelectedId(request.id); setMessageAction(null) }} className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-50"><Eye size={16} /> View</button></td>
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
