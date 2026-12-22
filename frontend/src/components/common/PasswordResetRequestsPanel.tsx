import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  CheckCircle2,
  Clock,
  KeyRound,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from 'lucide-react'
import type {
  PasswordResetApprovalRequest,
  PasswordResetApprovalResult,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'

type PasswordResetRequestsPanelProps = {
  title: string
  subtitle: string
  emptyMessage: string
  loadRequests: (status?: string) => Promise<PasswordResetApprovalRequest[]>
  onApprove: (requestId: string) => Promise<PasswordResetApprovalResult>
  onReject: (requestId: string, reason?: string) => Promise<PasswordResetApprovalRequest>
}

const STATUS_BADGE: Record<string, string> = {
  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  rejected: 'bg-red-50 text-red-700 border-red-200',
  completed: 'bg-blue-50 text-blue-700 border-blue-200',
  cancelled: 'bg-slate-100 text-slate-600 border-slate-200',
}

export default function PasswordResetRequestsPanel({
  title,
  subtitle,
  emptyMessage,
  loadRequests,
  onApprove,
  onReject,
}: PasswordResetRequestsPanelProps) {
  const [requests, setRequests] = useState<PasswordResetApprovalRequest[]>([])
  const [statusFilter, setStatusFilter] = useState<'all' | 'pending' | 'approved' | 'rejected' | 'completed'>('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [actionBusyId, setActionBusyId] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ message: string; isWarning?: boolean } | null>(null)
  const [rejectingId, setRejectingId] = useState<string | null>(null)
  const [rejectReason, setRejectReason] = useState('')

  const refresh = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await loadRequests()
      setRequests(data)
    } catch (err: any) {
      setError(err?.message || 'Unable to load password reset requests.')
    } finally {
      setLoading(false)
    }
  }, [loadRequests])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const pendingCount = useMemo(
    () => requests.filter((r) => r.status === 'pending').length,
    [requests],
  )

  const visibleRequests = useMemo(() => {
    if (statusFilter === 'all') return requests
    return requests.filter((r) => r.status === statusFilter)
  }, [requests, statusFilter])

  async function handleApprove(requestId: string) {
    setActionBusyId(requestId)
    setError('')
    setNotice(null)
    try {
      const result = await onApprove(requestId)
      setRequests((prev) =>
        prev.map((item) => (item.id === requestId ? result.request : item)),
      )
      setNotice({
        message: result.message,
        isWarning: !result.email_sent,
      })
    } catch (err: any) {
      setError(err?.message || 'Failed to approve password reset request.')
    } finally {
      setActionBusyId(null)
    }
  }

  async function handleRejectConfirm(requestId: string) {
    setActionBusyId(requestId)
    setError('')
    setNotice(null)
    try {
      const updated = await onReject(requestId, rejectReason)
      setRequests((prev) =>
        prev.map((item) => (item.id === requestId ? updated : item)),
      )
      setRejectingId(null)
      setRejectReason('')
      setNotice({ message: `Password reset request for ${updated.user_email} was rejected.` })
    } catch (err: any) {
      setError(err?.message || 'Failed to reject password reset request.')
    } finally {
      setActionBusyId(null)
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-col gap-3 border-b border-slate-100 pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
            <KeyRound size={20} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-semibold text-slate-900">{title}</h3>
              {pendingCount > 0 && (
                <span className="inline-flex items-center rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                  {pendingCount} pending
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter password reset requests by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as any)}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 outline-none focus:border-blue-500"
          >
            <option value="all">All statuses</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="completed">Completed</option>
            <option value="rejected">Rejected</option>
          </select>
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
          <ShieldAlert size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div
          className={`mt-4 rounded-xl border px-3.5 py-3 text-xs ${
            notice.isWarning
              ? 'border-amber-200 bg-amber-50 text-amber-800'
              : 'border-emerald-200 bg-emerald-50 text-emerald-800'
          }`}
        >
          <div className="flex items-start gap-2">
            {notice.isWarning ? (
              <ShieldAlert size={16} className="mt-0.5 shrink-0 text-amber-600" />
            ) : (
              <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-600" />
            )}
            <p className="font-medium">{notice.message}</p>
          </div>
        </div>
      )}

      {loading ? (
        <div
          role="status"
          aria-busy="true"
          aria-live="polite"
          className="mt-4 divide-y divide-slate-100"
        >
          <span className="sr-only">Loading password reset requests...</span>
          {Array.from({ length: 4 }).map((_, index) => (
            <div
              key={index}
              aria-hidden="true"
              className="flex flex-col gap-3 py-3.5 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0 flex-1 space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="h-4 w-32 animate-pulse rounded bg-slate-200" />
                  <div className="h-4 w-16 animate-pulse rounded bg-slate-200" />
                  <div className="h-4 w-20 animate-pulse rounded-full bg-slate-200" />
                </div>
                <div className="h-3 w-48 animate-pulse rounded bg-slate-200" />
                <div className="h-3 w-40 animate-pulse rounded bg-slate-200" />
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <div className="h-7 w-24 animate-pulse rounded-lg bg-slate-200" />
                <div className="h-7 w-16 animate-pulse rounded-lg bg-slate-200" />
              </div>
            </div>
          ))}
        </div>
      ) : visibleRequests.length === 0 ? (
        <div className="py-8 text-center text-xs text-slate-500">
          {emptyMessage}
        </div>
      ) : (
        <div className="mt-4 divide-y divide-slate-100">
          {visibleRequests.map((req) => {
            const isBusy = actionBusyId === req.id
            const badgeCls =
              STATUS_BADGE[req.status] || 'bg-slate-100 text-slate-700 border-slate-200'
            return (
              <div
                key={req.id}
                className="flex flex-col gap-3 py-3.5 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-slate-900">
                      {req.user_name}
                    </span>
                    <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide text-slate-700">
                      {req.requester_role}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold capitalize ${badgeCls}`}
                    >
                      {req.status === 'pending' && <Clock size={11} />}
                      {req.status}
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-slate-600">
                    {req.user_email}
                    {req.company_name ? ` · ${req.company_name}` : ''}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-400">
                    Requested {formatStandardDateTime(req.created_at, req.created_at)}
                    {req.reviewed_by_name && req.reviewed_at
                      ? ` · Reviewed by ${req.reviewed_by_name} on ${formatStandardDateTime(req.reviewed_at, req.reviewed_at)}`
                      : ''}
                  </p>
                  {req.rejection_reason && (
                    <p className="mt-1 text-xs text-red-600">
                      Reason: {req.rejection_reason}
                    </p>
                  )}

                  {rejectingId === req.id && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        value={rejectReason}
                        onChange={(e) => setRejectReason(e.target.value)}
                        placeholder="Optional rejection reason..."
                        className="w-64 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-900 outline-none focus:border-red-400"
                      />
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleRejectConfirm(req.id)}
                        className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50"
                      >
                        {isBusy ? 'Rejecting...' : 'Confirm reject'}
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => {
                          setRejectingId(null)
                          setRejectReason('')
                        }}
                        className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>

                {req.status === 'pending' && (
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleApprove(req.id)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                    >
                      <CheckCircle2 size={14} />
                      {isBusy ? 'Approving...' : 'Allow reset'}
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setRejectingId(req.id)
                        setRejectReason('')
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 transition hover:bg-red-100 disabled:opacity-50"
                    >
                      <XCircle size={14} />
                      Deny
                    </button>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
