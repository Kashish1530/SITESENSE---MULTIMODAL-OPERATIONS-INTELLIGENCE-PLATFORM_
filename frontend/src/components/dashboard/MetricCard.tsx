
import { TrendingUp, TrendingDown, Minus, AlertCircle } from 'lucide-react'
import NumberOdometer from '../common/NumberOdometer'

type MetricCardProps = {
    title: string
    value: string
    change: string
    trend: string
    description: string
}

export default function MetricCard({
    title,
    value,
    change,
    trend,
    description,
}: MetricCardProps) {
    const trendStyles = {
        up: 'bg-emerald-50 text-emerald-700 border border-emerald-200',
        down: 'bg-red-50 text-red-700 border border-red-200',
        warning: 'bg-amber-50 text-amber-700 border border-amber-200',
        neutral: 'bg-slate-100 text-slate-600 border border-slate-200',
    }

    const TrendIcon =
        trend === 'up'
            ? TrendingUp
            : trend === 'down'
                ? TrendingDown
                : trend === 'warning'
                    ? AlertCircle
                    : Minus

    const style =
        trendStyles[trend as keyof typeof trendStyles] ?? trendStyles.neutral

    return (
        <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md">
            <p className="text-sm font-medium text-slate-600">{title}</p>

            <div className="mt-3 flex items-end justify-between gap-2">
                <h3 className="text-3xl font-extrabold leading-none tracking-tight text-slate-900">
                    <NumberOdometer value={value} />
                </h3>

                <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${style}`}>
                    <TrendIcon size={13} />
                    {change}
                </span>
            </div>

            <p className="mt-3 text-xs text-slate-500">{description}</p>
        </div>
    )
}
