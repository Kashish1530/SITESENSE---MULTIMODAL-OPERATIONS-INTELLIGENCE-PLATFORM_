import { useMemo } from 'react'
import { CheckCircle2, Clock3, Layers, Target } from 'lucide-react'
import type {
  BackendReviewQueueItem,
  BackendReviewRecord,
} from '../../api/client'
import NumberOdometer from '../common/NumberOdometer'

type ReviewerStatsProps = {
  queueItems: BackendReviewQueueItem[]
  historyItems: BackendReviewRecord[]
  inspectionQueueCount: number
}

export function ReviewerKpiStrip({
  queueItems,
  historyItems,
  inspectionQueueCount,
}: ReviewerStatsProps) {
  const pendingTotal = queueItems.length + inspectionQueueCount
  const reviewedCount = historyItems.length

  const accuracyLabel = useMemo(() => {
    if (historyItems.length === 0) return '—'
    const accepted = historyItems.filter(
      (h) => (h.action || '').toLowerCase() === 'accepted',
    ).length
    return `${((accepted / historyItems.length) * 100).toFixed(1)}%`
  }, [historyItems])

  const avgReviewTime = useMemo(() => {
    if (historyItems.length < 2) return '—'
    const timestamps = historyItems
      .map((h) => (h.created_at ? new Date(h.created_at).getTime() : NaN))
      .filter((t) => !Number.isNaN(t))
      .sort((a, b) => a - b)
    if (timestamps.length < 2) return '—'
    const diffsMin: number[] = []
    for (let i = 1; i < timestamps.length; i++) {
      const deltaMin = (timestamps[i] - timestamps[i - 1]) / 60000
      if (deltaMin > 0 && deltaMin <= 60) diffsMin.push(deltaMin)
    }
    if (diffsMin.length === 0) return '< 1 min'
    const avg = diffsMin.reduce((a, b) => a + b, 0) / diffsMin.length
    return `${avg.toFixed(1)} min`
  }, [historyItems])

  const cards = [
    {
      value: pendingTotal,
      label: 'Pending Reviews',
      icon: Layers,
      iconBg: 'bg-orange-100/80 text-orange-600',
    },
    {
      value: reviewedCount,
      label: 'Reviewed (This Month)',
      icon: CheckCircle2,
      iconBg: 'bg-amber-100/80 text-amber-600',
    },
    {
      value: accuracyLabel,
      label: 'Review Accuracy',
      icon: Target,
      iconBg: 'bg-orange-50 text-orange-700',
    },
    {
      value: avgReviewTime,
      label: 'Avg. Review Time',
      icon: Clock3,
      iconBg: 'bg-amber-100/90 text-amber-600',
    },
  ]

  return (
    <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon
        return (
          <div
            key={card.label}
            className="flex items-center gap-4 rounded-2xl border border-orange-200/80 bg-white p-5 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md"
          >
            <div
              className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${card.iconBg}`}
            >
              <Icon className="h-6 w-6" />
            </div>
            <div className="min-w-0">
              <p className="text-2xl font-extrabold leading-none tracking-tight text-slate-900">
                <NumberOdometer value={card.value} />
              </p>
              <p className="mt-1.5 text-xs font-semibold text-slate-600">
                {card.label}
              </p>
            </div>
          </div>
        )
      })}
    </section>
  )
}

export function ReviewerBottomAnalytics({
  queueItems,
  historyItems,
  inspectionQueueCount,
}: ReviewerStatsProps) {
  const pendingTotal = queueItems.length + inspectionQueueCount
  const reviewedCount = historyItems.length
  const totalWorkload = reviewedCount + pendingTotal
  const progressPct =
    totalWorkload > 0 ? Math.round((reviewedCount / totalWorkload) * 100) : 0

  const breakdown = useMemo(() => {
    const sourceItems =
      historyItems.length > 0
        ? historyItems.map((h) => h.item_type)
        : queueItems.map((q) => q.item_type)

    const detCount = sourceItems.filter((t) => t === 'detection').length
    const extCount = sourceItems.filter((t) => t === 'extraction').length
    const zoneCount = sourceItems.filter(
      (t) => t !== 'detection' && t !== 'extraction',
    ).length
    const sum = detCount + extCount + zoneCount

    const pct = (val: number) => (sum > 0 ? Math.round((val / sum) * 100) : 0)

    return {
      totalCenter: historyItems.length > 0 ? historyItems.length : queueItems.length,
      centerSubtitle: historyItems.length > 0 ? 'Reviewed' : 'In Queue',
      items: [
        {
          label: 'Detection',
          count: detCount,
          pct: pct(detCount),
          color: '#2563eb',
          dotClass: 'bg-blue-600',
        },
        {
          label: 'Extraction',
          count: extCount,
          pct: pct(extCount),
          color: '#eab308',
          dotClass: 'bg-amber-400',
        },
        {
          label: 'Zone / Rules',
          count: zoneCount,
          pct: pct(zoneCount),
          color: '#8b5cf6',
          dotClass: 'bg-violet-500',
        },
      ],
    }
  }, [historyItems, queueItems])

  const radius = 42
  const circumference = 2 * Math.PI * radius
  const totalParts = breakdown.items.reduce((acc, i) => acc + i.count, 0)
  let cumulativeFraction = 0

  return (
    <section className="grid gap-6 lg:grid-cols-2">
      {/* Review Progress */}
      <div className="flex flex-col justify-between rounded-2xl border border-orange-200/80 bg-white p-6 shadow-xs">
        <div>
          <h3 className="text-base font-bold text-slate-900">
            Review Progress (This Month)
          </h3>
          <p className="mt-1 text-xs text-slate-500">
            Completion progress across assigned AI items and inspections
          </p>
        </div>

        <div className="my-6">
          <div className="flex items-center gap-4">
            <div className="h-5 flex-1 overflow-hidden rounded-full bg-slate-100">
              <div
                className="h-full rounded-full bg-gradient-to-r from-orange-500 to-amber-600 transition-all duration-300"
                style={{ width: `${Math.min(100, Math.max(progressPct, totalWorkload > 0 ? 4 : 0))}%` }}
              />
            </div>
            <span className="text-lg font-extrabold text-slate-900">
              {progressPct}%
            </span>
          </div>
          <p className="mt-3 text-sm font-semibold text-slate-700">
            {reviewedCount} / {totalWorkload} Reviewed
          </p>
        </div>

        <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
          <span>Remaining Queue: {pendingTotal}</span>
          <span>Completed: {reviewedCount}</span>
        </div>
      </div>

      {/* Review by Type */}
      <div className="rounded-2xl border border-orange-200/80 bg-white p-6 shadow-xs">
        <h3 className="text-base font-bold text-slate-900">Review by Type</h3>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-6">
          <div className="relative flex h-32 w-32 shrink-0 items-center justify-center">
            <svg viewBox="0 0 110 110" className="h-32 w-32 -rotate-90">
              <circle
                cx="55"
                cy="55"
                r={radius}
                fill="none"
                stroke="#f1f5f9"
                strokeWidth="16"
              />
              {totalParts > 0 &&
                breakdown.items.map((segment) => {
                  const fraction = segment.count / totalParts
                  const dash = fraction * circumference
                  const gap = circumference - dash
                  const offset = -cumulativeFraction * circumference
                  cumulativeFraction += fraction
                  if (segment.count === 0) return null
                  return (
                    <circle
                      key={segment.label}
                      cx="55"
                      cy="55"
                      r={radius}
                      fill="none"
                      stroke={segment.color}
                      strokeWidth="16"
                      strokeDasharray={`${dash} ${gap}`}
                      strokeDashoffset={offset}
                    />
                  )
                })}
            </svg>
            <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
              <span className="text-xl font-extrabold leading-none text-slate-900">
                {breakdown.totalCenter}
              </span>
              <span className="mt-1 text-[11px] font-medium text-slate-500">
                {breakdown.centerSubtitle}
              </span>
            </div>
          </div>

          <div className="flex-1 space-y-3 min-w-[160px]">
            {breakdown.items.map((item) => (
              <div
                key={item.label}
                className="flex items-center justify-between gap-4 text-sm"
              >
                <div className="flex items-center gap-2.5">
                  <span className={`h-3 w-3 rounded-full ${item.dotClass}`} />
                  <span className="font-medium text-slate-700">{item.label}</span>
                </div>
                <span className="font-semibold text-slate-800">
                  ({item.pct}%)
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
