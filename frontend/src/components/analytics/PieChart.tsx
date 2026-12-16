import { useId, useMemo, useState } from 'react'

export type PieChartItem = {
    label: string
    value: number
    color: string
}

type PieChartProps = {
    data: PieChartItem[]
    title?: string
    description?: string
    emptyMessage?: string
    /**
     * Optional selection callback fired when a segment (or its legend row)
     * is clicked, so parents can filter/navigate to the selected slice.
     */
    onSegmentSelect?: (item: PieChartItem) => void
}

type PieChartSegment = PieChartItem & {
    percentage: number
    key: string
    startAngle: number
    endAngle: number
}

const SIZE = 220
const CENTER = SIZE / 2
const RADIUS = 104

function polarToCartesian(cx: number, cy: number, radius: number, angleDeg: number) {
    const rad = ((angleDeg - 90) * Math.PI) / 180
    return {
        x: cx + radius * Math.cos(rad),
        y: cy + radius * Math.sin(rad),
    }
}

function wedgePath(startAngle: number, endAngle: number): string {
    if (endAngle - startAngle >= 360) {
        return [
            `M ${CENTER - RADIUS} ${CENTER}`,
            `a ${RADIUS} ${RADIUS} 0 1 0 ${2 * RADIUS} 0`,
            `a ${RADIUS} ${RADIUS} 0 1 0 ${-2 * RADIUS} 0`,
            'Z',
        ].join(' ')
    }
    const start = polarToCartesian(CENTER, CENTER, RADIUS, startAngle)
    const end = polarToCartesian(CENTER, CENTER, RADIUS, endAngle)
    const largeArc = endAngle - startAngle > 180 ? 1 : 0
    return [
        `M ${CENTER} ${CENTER}`,
        `L ${start.x} ${start.y}`,
        `A ${RADIUS} ${RADIUS} 0 ${largeArc} 1 ${end.x} ${end.y}`,
        'Z',
    ].join(' ')
}

export default function PieChart({
    data,
    title,
    description,
    emptyMessage = 'No data available for this period.',
    onSegmentSelect,
}: PieChartProps) {
    const chartId = useId()
    const [activeItemKey, setActiveItemKey] = useState<string | null>(null)

    const chartData = useMemo(
        () => data.filter(item => Number.isFinite(item.value) && item.value >= 0),
        [data],
    )

    const total = chartData.reduce((sum, item) => sum + item.value, 0)

    const segments = useMemo<PieChartSegment[]>(() => {
        let accumulated = 0
        return chartData.map((item, index) => {
            const percentage = total > 0 ? item.value / total : 0
            const startAngle = accumulated * 360
            accumulated += percentage
            return {
                ...item,
                percentage,
                key: `${index}-${item.label}-${item.value}-${item.color}`,
                startAngle,
                endAngle: accumulated * 360,
            }
        })
    }, [chartData, total])

    const activeItem = segments.find(segment => segment.key === activeItemKey) ?? null

    return (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            {(title || description) && (
                <div className="mb-5">
                    {title && (
                        <h3 className="font-semibold text-slate-900">{title}</h3>
                    )}
                    {description && (
                        <p className="mt-1 text-xs text-slate-400">{description}</p>
                    )}
                </div>
            )}

            {total <= 0 ? (
                <div className="flex min-h-52 items-center justify-center rounded-lg bg-slate-50 text-sm text-slate-400">
                    {emptyMessage}
                </div>
            ) : (
                <div className="flex flex-col items-center gap-6 sm:flex-row sm:justify-around">
                    <svg
                        viewBox={`0 0 ${SIZE} ${SIZE}`}
                        className="w-full max-w-[220px] shrink-0"
                        role="img"
                        aria-labelledby={`${chartId}-title`}
                    >
                        <title id={`${chartId}-title`}>{title ?? 'Pie chart'}</title>
                        {segments.map(segment => {
                            if (segment.value === 0) return null
                            const isActive = activeItemKey === segment.key
                            return (
                                <path
                                    key={segment.key}
                                    d={wedgePath(segment.startAngle, segment.endAngle)}
                                    fill={segment.color}
                                    stroke="white"
                                    strokeWidth={isActive ? 3 : 1}
                                    opacity={activeItemKey && !isActive ? 0.55 : 1}
                                    tabIndex={0}
                                    role="button"
                                    aria-label={`${segment.label}: ${segment.value} (${(segment.percentage * 100).toFixed(1)}%)`}
                                    onMouseEnter={() => setActiveItemKey(segment.key)}
                                    onMouseLeave={() => setActiveItemKey(null)}
                                    onFocus={() => setActiveItemKey(segment.key)}
                                    onBlur={() => setActiveItemKey(null)}
                                    onClick={() => {
                                        setActiveItemKey(activeItemKey === segment.key ? null : segment.key)
                                        onSegmentSelect?.(segment)
                                    }}
                                    onKeyDown={event => {
                                        if (event.key === 'Enter' || event.key === ' ') {
                                            event.preventDefault()
                                            setActiveItemKey(activeItemKey === segment.key ? null : segment.key)
                                            onSegmentSelect?.(segment)
                                        }
                                    }}
                                    className="cursor-pointer transition-opacity duration-200 focus:outline-none"
                                />
                            )
                        })}
                    </svg>

                    <div className="w-full min-w-0 space-y-3">
                        {segments.map(item => (
                            <button
                                key={item.key}
                                type="button"
                                onMouseEnter={() => setActiveItemKey(item.key)}
                                onMouseLeave={() => setActiveItemKey(null)}
                                onFocus={() => setActiveItemKey(item.key)}
                                onBlur={() => setActiveItemKey(null)}
                                onClick={() => {
                                    setActiveItemKey(activeItemKey === item.key ? null : item.key)
                                    onSegmentSelect?.(item)
                                }}
                                className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-left transition hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-blue-500"
                            >
                                <span className="flex min-w-0 items-center gap-2">
                                    <span
                                        className="h-3 w-3 shrink-0 rounded-full"
                                        style={{ backgroundColor: item.color }}
                                    />
                                    <span className="truncate text-sm text-slate-600">{item.label}</span>
                                </span>
                                <span className="shrink-0 text-sm font-semibold text-slate-800">
                                    {item.value}
                                    <span className="ml-2 text-xs font-normal text-slate-400">
                                        {(item.percentage * 100).toFixed(1)}%
                                    </span>
                                </span>
                            </button>
                        ))}
                    </div>
                </div>
            )}

            <div className="mt-4 flex min-h-[44px] items-center rounded-lg bg-white p-3 text-xs text-slate-600">
                {activeItem ? (
                    <p>
                        <span className="font-semibold text-slate-800">{activeItem.label}</span>
                        {' — '}
                        {activeItem.value} records ({(activeItem.percentage * 100).toFixed(1)}%)
                    </p>
                ) : null}
            </div>
        </section>
    )
}
