import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { BadgeCheck, Building2, CalendarClock, CreditCard, Layers, Lock } from 'lucide-react'
import {
  createSubscriptionRequestApi,
  getCurrentSubscriptionApi,
  getStoredAccessToken,
  getStoredAuthUser,
  listMySubscriptionRequestsApi,
  listSubscriptionPlansApi,
  type BackendSubscriptionCurrent,
  type BackendSubscriptionPlan,
  type BackendSubscriptionRequest,
} from '../../api/client'

type AdminSubscriptionProps = {
  /** Defaults to the stored session user's role when omitted. */
  canRequest?: boolean
}

const STATUS_LABELS: Record<string, string> = {
  free: 'Free',
  pending: 'Pending',
  active: 'Active',
  rejected: 'Rejected',
  expired: 'Expired',
  revoked: 'Revoked',
  approved: 'Approved',
}

const STATUS_CLASSES: Record<string, string> = {
  free: 'bg-slate-100 text-slate-700',
  pending: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200',
  active: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  rejected: 'bg-red-50 text-red-700 ring-1 ring-red-200',
  expired: 'bg-slate-100 text-slate-600 ring-1 ring-slate-300',
  revoked: 'bg-red-50 text-red-700 ring-1 ring-red-200',
  approved: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
}

export const SUBSCRIPTION_SUBMITTED_MESSAGE =
  'Your subscription request has been submitted successfully. The platform administrator will review your request.'

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString()
}

function priceLabel(_plan: BackendSubscriptionPlan): string {
  return 'No payment required'
}

export default function AdminSubscription({ canRequest }: AdminSubscriptionProps) {
  const storedUser = (() => {
    try {
      return getStoredAuthUser()
    } catch {
      return null
    }
  })()
  const allowedToRequest = canRequest ?? storedUser?.role === 'admin'

  const [plans, setPlans] = useState<BackendSubscriptionPlan[]>([])
  const [current, setCurrent] = useState<BackendSubscriptionCurrent | null>(null)
  const [requests, setRequests] = useState<BackendSubscriptionRequest[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [selectedPlanId, setSelectedPlanId] = useState('')
  const [comments, setComments] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [successMessage, setSuccessMessage] = useState('')
  const [submitError, setSubmitError] = useState('')

  const load = useCallback(async () => {
    if (!getStoredAccessToken()) {
      setLoading(false)
      return
    }
    setLoading(true)
    setLoadError('')
    try {
      const [loadedPlans, loadedCurrent, loadedRequests] = await Promise.all([
        listSubscriptionPlansApi(),
        getCurrentSubscriptionApi(),
        listMySubscriptionRequestsApi(),
      ])
      setPlans(loadedPlans)
      setCurrent(loadedCurrent)
      setRequests(loadedRequests)
      if (loadedPlans.length > 0 && !selectedPlanId) {
        // There is only one subscription; never ask the company to pick a plan.
        setSelectedPlanId(loadedPlans[0].id)
      }
    } catch (err: any) {
      setLoadError(err?.message || 'Unable to load subscription details.')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const subscription = current?.subscription ?? null
  const activeSubscription = subscription && subscription.status === 'active' ? subscription : null
  const pendingRequest = current?.pendingRequest ?? requests.find(r => r.status === 'pending') ?? null

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSubmitError('')
    setSuccessMessage('')
    if (!selectedPlanId) {
      setSubmitError('Select a subscription plan.')
      return
    }
    setSubmitting(true)
    try {
      await createSubscriptionRequestApi({
        planId: selectedPlanId,
        comments: comments.trim() || undefined,
      })
      setSuccessMessage(SUBSCRIPTION_SUBMITTED_MESSAGE)
      setFormOpen(false)
      setComments('')
      await load()
    } catch (err: any) {
      setSubmitError(err?.message || 'Unable to submit your subscription request.')
    } finally {
      setSubmitting(false)
    }
  }

  const solePlan = plans[0] ?? null

  if (loading) {
    return (
      <div role="status" aria-busy="true" aria-live="polite" className="space-y-6">
        <span className="sr-only">Loading subscription details...</span>

        {/* Current Subscription skeleton */}
        <section className="rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs" aria-hidden="true">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="h-5 w-44 animate-pulse rounded bg-slate-200" />
            <div className="h-6 w-20 animate-pulse rounded-full bg-slate-200" />
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 4 }).map((_, index) => (
              <div key={index} className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-4 py-3">
                <div className="h-3 w-24 animate-pulse rounded bg-slate-200" />
                <div className="mt-2 h-4 w-36 animate-pulse rounded bg-slate-200" />
              </div>
            ))}
          </div>
        </section>

        {/* Subscription plan skeleton */}
        <section className="space-y-3" aria-hidden="true">
          <div className="h-4 w-32 animate-pulse rounded bg-slate-200" />
          <div className="rounded-2xl border border-indigo-100 bg-white p-5 shadow-xs">
            <div className="h-5 w-48 animate-pulse rounded bg-slate-200" />
            <div className="mt-2 h-4 w-full max-w-md animate-pulse rounded bg-slate-200" />
            <div className="mt-3 h-4 w-28 animate-pulse rounded bg-slate-200" />
            <div className="mt-2 h-4 w-64 animate-pulse rounded bg-slate-200" />
            <div className="mt-4 flex flex-wrap gap-2">
              <div className="h-6 w-24 animate-pulse rounded-full bg-slate-200" />
              <div className="h-6 w-28 animate-pulse rounded-full bg-slate-200" />
              <div className="h-6 w-20 animate-pulse rounded-full bg-slate-200" />
            </div>
          </div>
        </section>

        {/* Request history skeleton */}
        <section className="rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs" aria-hidden="true">
          <div className="h-4 w-48 animate-pulse rounded bg-slate-200" />
          <div className="mt-4 space-y-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <div
                key={index}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 last:border-0 last:pb-0"
              >
                <div className="space-y-2">
                  <div className="h-4 w-40 animate-pulse rounded bg-slate-200" />
                  <div className="h-3 w-28 animate-pulse rounded bg-slate-200" />
                </div>
                <div className="h-6 w-16 animate-pulse rounded-full bg-slate-200" />
              </div>
            ))}
          </div>
        </section>
      </div>
    )
  }

  if (loadError) {
    return (
      <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
        {loadError}
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {successMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
          <BadgeCheck className="h-4 w-4 shrink-0" />
          {successMessage}
        </div>
      )}

      {/* A. Current Subscription */}
      <section className="rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs" aria-label="Current subscription">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <CreditCard className="h-4 w-4 text-indigo-600" />
            Current Subscription
          </div>
          <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_CLASSES[current?.status || 'free']}`}>
            {STATUS_LABELS[current?.status || 'free'] || current?.status}
          </span>
        </div>

        {!activeSubscription ? (
          <p className="mt-4 text-sm text-slate-600">
            No active subscription. Request a subscription plan to access additional platform capabilities.
          </p>
        ) : (
          <>
            <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-4 py-3">
                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Current Plan</dt>
                <dd className="mt-1 text-sm font-bold text-slate-900">{activeSubscription.planName || '—'}</dd>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-4 py-3">
                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Start Date</dt>
                <dd className="mt-1 text-sm font-bold text-slate-900">{formatDate(activeSubscription.startDate)}</dd>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-4 py-3">
                <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Expiry Date</dt>
                <dd className="mt-1 text-sm font-bold text-slate-900">{formatDate(activeSubscription.endDate)}</dd>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-slate-50/60 px-4 py-3">
                <dt className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  <CalendarClock className="h-3.5 w-3.5" /> Renewal Status
                </dt>
                <dd className="mt-1 text-sm font-bold text-slate-900">
                  Active until {formatDate(activeSubscription.endDate)} — renewal requires an approved request
                </dd>
              </div>
            </dl>
            <div className="mt-4">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Available Features</p>
              <ul className="mt-2 flex flex-wrap gap-2">
                {(plans.find(p => p.id === activeSubscription.planId)?.features || []).map(feature => (
                  <li key={feature} className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700">
                    <Layers className="h-3.5 w-3.5" />
                    {feature}
                  </li>
                ))}
                {(plans.find(p => p.id === activeSubscription.planId)?.features || []).length === 0 && (
                  <li className="text-sm text-slate-500">No features listed for this plan.</li>
                )}
              </ul>
            </div>
          </>
        )}

        {subscription && subscription.status === 'revoked' && (
          <p className="mt-3 text-sm text-red-700">
            Your subscription was revoked by the platform administrator
            {subscription.revocationReason ? `: ${subscription.revocationReason}` : ''}.
            Submit a new request below to regain access once approved.
          </p>
        )}
        {subscription && subscription.status === 'expired' && (
          <p className="mt-3 text-sm text-slate-600">
            Your previous subscription ({subscription.planName || 'plan'}) expired on {formatDate(subscription.endDate)}. Submit a new request to renew — it becomes active only after platform approval.
          </p>
        )}
        {current?.status === 'rejected' && current.latestRequest?.rejectionReason && (
          <p className="mt-3 text-sm text-red-700">
            Latest request rejected: {current.latestRequest.rejectionReason}
          </p>
        )}
      </section>

      {/* B. The single subscription */}
      <section aria-label="Subscription">
        <h3 className="text-sm font-bold text-slate-900">Subscription</h3>
        {solePlan ? (
          <article className="mt-3 rounded-2xl border border-indigo-100 bg-white p-5 shadow-xs">
            <h4 className="text-base font-bold text-slate-900">{solePlan.name}</h4>
            <p className="mt-1 text-sm text-slate-600">{solePlan.description || 'Access to the SiteSense platform.'}</p>
            <p className="mt-3 text-sm font-bold text-emerald-700">{priceLabel(solePlan)}</p>
            <p className="mt-1 text-sm text-slate-600">
              Companies with an approved subscription can use SiteSense. Companies without one cannot — request the
              subscription below and it becomes active once a Super Admin approves it.
            </p>
            <ul className="mt-3 list-inside list-disc text-sm text-slate-600">
              {solePlan.features.map(feature => (
                <li key={feature}>{feature}</li>
              ))}
            </ul>
          </article>
        ) : (
          <p className="mt-3 rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
            Subscription is not currently configured. Please contact the platform administrator.
          </p>
        )}
      </section>

      {/* C. Request Subscription */}
      <section className="rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs" aria-label="Request subscription">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Building2 className="h-4 w-4 text-indigo-600" />
            Subscription Requests
          </div>
          {allowedToRequest && plans.length > 0 && (
            <button
              type="button"
              onClick={() => setFormOpen(open => !open)}
              disabled={Boolean(pendingRequest)}
              className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60"
            >
              Request Subscription
            </button>
          )}
        </div>

        {!allowedToRequest && (
          <p className="mt-3 text-sm text-slate-500">Only a Company Admin can submit a subscription request.</p>
        )}
        {pendingRequest && (
          <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
            A subscription request is already pending review for your company.
          </p>
        )}

        {formOpen && allowedToRequest && (
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            {submitError && (
              <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                {submitError}
              </div>
            )}
            <p className="text-sm text-slate-600">
              You are requesting the <strong className="text-slate-900">{solePlan?.name || 'SiteSense Subscription'}</strong> for
              your company. There is no payment — a Super Admin just needs to approve it.
            </p>
            <label className="block text-xs font-semibold text-slate-600">
              Additional requirements / comments
              <textarea
                value={comments}
                onChange={e => setComments(e.target.value)}
                rows={3}
                className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 outline-none focus:border-indigo-500"
                placeholder="Tell the platform administrator about your requirements"
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <button
                type="submit"
                disabled={submitting}
                className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60"
              >
                {submitting ? 'Submitting...' : 'Submit Request'}
              </button>
              <button
                type="button"
                onClick={() => setFormOpen(false)}
                className="rounded-xl border border-slate-200 px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
            </div>
          </form>
        )}

        <div className="mt-4">
          <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Request History</h4>
          {requests.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">No subscription requests submitted yet.</p>
          ) : (
            <ul className="mt-2 divide-y divide-slate-100">
              {requests.map(request => (
                <li key={request.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                  <div>
                    <p className="text-sm font-semibold text-slate-900">
                      {request.planName}
                    </p>
                    <p className="text-xs text-slate-500">Submitted {formatDate(request.createdAt)}</p>
                    {request.status === 'rejected' && request.rejectionReason && (
                      <p className="mt-0.5 text-xs text-red-700">Reason: {request.rejectionReason}</p>
                    )}
                  </div>
                  <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_CLASSES[request.status] || STATUS_CLASSES.free}`}>
                    {STATUS_LABELS[request.status] || request.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  )
}

/**
 * Full-screen gate shown to company users who do not yet have an active
 * subscription. They can view/request the subscription here, but cannot use
 * the rest of the app until a Super Admin approves the request.
 */
export function SubscriptionRequiredScreen({ onRefreshAccess }: { onRefreshAccess: () => void }) {
  return (
    <div className="min-h-screen overflow-y-auto bg-slate-50 px-4 py-10">
      <div className="mx-auto w-full max-w-3xl space-y-6">
        <div className="text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-sm">
            <Lock className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-2xl font-extrabold tracking-tight text-slate-900">Subscription required</h1>
          <p className="mx-auto mt-2 max-w-xl text-sm text-slate-600">
            Your company does not have an active SiteSense subscription yet, so the app is unavailable.
            Request the subscription below — access opens as soon as a Super Admin approves it. No payment is required.
          </p>
        </div>
        <AdminSubscription />
        <div className="flex justify-center">
          <button
            type="button"
            onClick={onRefreshAccess}
            className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:opacity-95"
          >
            I’ve subscribed — refresh access
          </button>
        </div>
      </div>
    </div>
  )
}
