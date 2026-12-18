
import { useId, useMemo, useState } from 'react'

export type BarChartItem = {
    id: string
    label: string
    value: number
    color?: string
}

type BarChartProps = {
    data: BarChartItem[]
    title?: string
    description?: string
    valueSuffix?: string
    emptyMessage?: string
    /**
     * Optional selection callback fired when a bar is clicked, so parents
     * can filter/navigate to the records behind the selected bar.
     */
    onBarSelect?: (item: BarChartItem) => void
    /**
     * Label-above-bar layout (segmented style): each label sits above its
     * thin bar with the value at the top-right of the row, bars cycle a
     * multi-colour palette on same-hue tinted tracks. Default keeps the
     * side-label layout.
     */
    stackedLabels?: boolean
}

const DEFAULT_COLOR = '#3b82f6'
const CHART_WIDTH = 720
const LEFT_PADDING = 190
const RIGHT_PADDING = 55
const ROW_HEIGHT = 48
const TOP_PADDING = 12
const STACKED_PALETTE = ['#38b6e3', '#f25c8a', '#8b7cf6', '#2ecc9b', '#f5a623', '#f26d6d']
const STACKED_ROW_HEIGHT = 46
const STACKED_BAR_HEIGHT = 10

export default function BarChart({
    data,
    title,
    description,
    valueSuffix = '',
    emptyMessage = 'No data available for this period.',
    onBarSelect,
    stackedLabels = false,
}: BarChartProps) {
    const chartId = useId()
    const [activeId, setActiveId] = useState<string | null>(null)

    const chartData = useMemo(
        () => data.filter(
            item =>
                Number.isFinite(item.value) &&
                item.value >= 0,
        ),
        [data],
    )

    const selectedItem = activeId === null
        ? null
        : chartData.find(item => item.id === activeId) ?? null

    const maxValue = Math.max(
        1,
        ...chartData.map(item => item.value),
    )

    const totalValue = chartData.reduce((sum, item) => sum + item.value, 0)

    const percentageOf = (value: number) =>
        totalValue > 0 ? ((value / totalValue) * 100).toFixed(1) : '0.0'

    const rowHeight = stackedLabels ? STACKED_ROW_HEIGHT : ROW_HEIGHT

    const chartHeight = Math.max(
        100,
        chartData.length * rowHeight + TOP_PADDING * 2,
    )

    const availableWidth = stackedLabels
        ? CHART_WIDTH
        : CHART_WIDTH - LEFT_PADDING - RIGHT_PADDING
    const barLeft = stackedLabels ? 0 : LEFT_PADDING

    return (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            {(title || description) && (
                <div className="mb-5">
                    {title && (
                        <h3 className="font-semibold text-slate-900">
                            {title}
                        </h3>
                    )}

                    {description && (
                        <p className="mt-1 text-sm text-slate-500">
                            {description}
                        </p>
                    )}
                </div>
            )}

            {chartData.length === 0 ? (
                <div className="flex min-h-40 items-center justify-center rounded-lg bg-slate-50 text-sm text-slate-400">
                    {emptyMessage}
                </div>
            ) : (
                <>
                    <div className="w-full overflow-x-auto">
                        <svg
                            viewBox={`0 0 ${CHART_WIDTH} ${chartHeight}`}
                            className="h-auto w-full"
                            role="img"
                            aria-labelledby={`${chartId}-title`}
                        >
                            <title id={`${chartId}-title`}>
                                {title ?? 'Bar chart'}
                            </title>

                            {chartData.map((item, index) => {
                                const y = TOP_PADDING + index * rowHeight
                                const barWidth =
                                    (item.value / maxValue) * availableWidth

                                const itemId = item.id
                                const isActive = activeId === itemId
                                const barColor = stackedLabels
                                    ? STACKED_PALETTE[index % STACKED_PALETTE.length]
                                    : (item.color ?? DEFAULT_COLOR)
                                const barY = stackedLabels ? y + 18 : y
                                const barHeight = stackedLabels ? STACKED_BAR_HEIGHT : 26

                                return (
                                    <g
                                        key={itemId}
                                        role="button"
                                        tabIndex={0}
                                        aria-label={`${item.label}: ${item.value}${valueSuffix} (${percentageOf(item.value)}%)`}
                                        onMouseEnter={() => setActiveId(itemId)}
                                        onMouseLeave={() => setActiveId(null)}
                                        onFocus={() => setActiveId(itemId)}
                                        onBlur={() => setActiveId(null)}
                                        onClick={() => {
                                            setActiveId(isActive ? null : itemId)
                                            onBarSelect?.(item)
                                        }}
                                        onKeyDown={(event) => {
                                            if (event.key === 'Enter' || event.key === ' ') {
                                                event.preventDefault()
                                                setActiveId(isActive ? null : itemId)
                                                onBarSelect?.(item)
                                            }
                                        }}
                                        className="cursor-pointer"
                                    >
                                        <text
                                            x={stackedLabels ? 0 : LEFT_PADDING - 12}
                                            y={stackedLabels ? y + 12 : y + 19}
                                            textAnchor={stackedLabels ? 'start' : 'end'}
                                            className={
                                                stackedLabels
                                                    ? 'fill-slate-700 text-xs font-medium'
                                                    : 'fill-slate-600 text-xs'
                                            }
                                        >
                                            {stackedLabels
                                                ? item.label
                                                : item.label.length > 24
                                                  ? `${item.label.slice(0, 22)}…`
                                                  : item.label}
                                        </text>

                                        <rect
                                            x={barLeft}
                                            y={barY}
                                            width={availableWidth}
                                            height={barHeight}
                                            rx={stackedLabels ? 2 : 5}
                                            fill={barColor}
                                            fillOpacity={stackedLabels ? 0.16 : 1}
                                            opacity={stackedLabels ? 1 : undefined}
                                            {...(stackedLabels ? {} : { fill: '#f1f5f9', fillOpacity: 1 })}
                                        />

                                        <rect
                                            x={barLeft}
                                            y={barY}
                                            width={Math.max(barWidth, item.value > 0 ? 2 : 0)}
                                            height={barHeight}
                                            rx={stackedLabels ? 2 : 5}
                                            fill={barColor}
                                            opacity={isActive ? 1 : stackedLabels ? 0.92 : 0.8}
                                        />

                                        <text
                                            x={
                                                stackedLabels
                                                    ? CHART_WIDTH
                                                    : LEFT_PADDING + availableWidth + 8
                                            }
                                            y={stackedLabels ? y + 12 : y + 18}
                                            textAnchor={stackedLabels ? 'end' : undefined}
                                            className={
                                                stackedLabels
                                                    ? 'fill-slate-700 text-xs font-medium'
                                                    : 'fill-slate-600 text-xs'
                                            }
                                        >
                                            {item.value}{valueSuffix}
                                        </text>
                                    </g>
                                )
                            })}
                        </svg>
                    </div>

                    <div className="mt-3 flex min-h-[44px] items-center rounded-lg bg-white p-3 text-xs text-slate-600">
                        {selectedItem ? (
                            <p>
                                <span className="font-semibold text-slate-800">
                                    {selectedItem.label}
                                </span>
                                {' — '}
                                {selectedItem.value}{valueSuffix} ({percentageOf(selectedItem.value)}% of total)
                            </p>
                        ) : null}
                    </div>
                </>
            )}
        </section>
    )
}
