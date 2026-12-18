
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

import InspectionDashboard from '../../src/components/inspections/InspectionDashboard'
import { DEMO_USERS } from '../../src/data/users'
import {
    INSPECTIONS,
    INSPECTION_FINDINGS,
    INSPECTION_EVIDENCE,
    CORRECTIVE_ACTIONS,
} from '../../src/data/inspectionData'
import { weeklyBucketKey } from '../../src/analytics/calculations'
import type { DemoUser } from '../../src/data/users'

type ChartPoint = {
    id?: string
    label: string
    created?: number
}

// The chart is rendered with real point data and a working selection
// callback so the navigation contract (point -> week -> records) is tested
// end to end. Existing suites keep their own title-only LineChart mock.
vi.mock('../../src/components/analytics/LineChart', () => ({
    default: ({
        title,
        data,
        onPointSelect,
    }: {
        title?: string
        data: ChartPoint[]
        onPointSelect?: (point: ChartPoint, index: number) => void
    }) => (
        <div>
            <h2>{title}</h2>
            {data.map((point, index) => (
                <button
                    key={point.id ?? String(index)}
                    type="button"
                    data-testid={`trend-point-${index}`}
                    data-week={point.id ?? ''}
                    data-created={String(point.created ?? 0)}
                    onClick={() => onPointSelect?.(point, index)}
                >
                    {point.label}
                </button>
            ))}
        </div>
    ),
}))

vi.mock('../../src/components/analytics/DonutChart', () => ({
    default: () => null,
}))

vi.mock('../../src/components/analytics/BarChart', () => ({
    default: () => null,
}))

vi.mock('../../src/components/inspections/CreateInspectionModal', () => ({
    default: () => null,
}))

afterEach(() => {
    cleanup()
})

const admin = DEMO_USERS.find(user => user.role === 'admin')!
const employee = DEMO_USERS.find(user => user.id === 'USER-011')!

function renderDashboard(
    currentUser: DemoUser = admin,
    onOpenReport?: (inspectionId: string) => void,
) {
    return render(
        <InspectionDashboard
            currentUser={currentUser}
            users={DEMO_USERS}
            inspections={INSPECTIONS}
            setInspections={vi.fn()}
            findings={INSPECTION_FINDINGS}
            setFindings={vi.fn()}
            evidence={INSPECTION_EVIDENCE}
            setEvidence={vi.fn()}
            correctiveActions={CORRECTIVE_ACTIONS}
            setCorrectiveActions={vi.fn()}
            onOpenReport={onOpenReport}
        />,
    )
}

function pickActiveWeek() {
    const points = screen.getAllByTestId(/^trend-point-/)
    const active = points.find(
        point => Number(point.dataset.created) > 0 && Boolean(point.dataset.week),
    )

    if (!active) {
        throw new Error('No chart week with inspections to select')
    }

    return active
}

function visibleInspectionTitles() {
    return screen
        .getAllByRole('button', { name: /^View / })
        .map(button => button.getAttribute('aria-label')!.replace(/^View /, ''))
}

describe('Inspection chart selection navigation', () => {
    it('narrows the inspection list to the selected chart week', () => {
        renderDashboard(admin)

        const point = pickActiveWeek()
        const weekKey = point.dataset.week!

        const expected = INSPECTIONS.filter(
            inspection => weeklyBucketKey(inspection.createdAt) === weekKey,
        )
        expect(expected.length).toBeGreaterThan(0)

        fireEvent.click(point)

        // Selection jumps into the list tab and explains the active period.
        expect(
            screen.getByPlaceholderText('Search inspection name or ID...'),
        ).toBeInTheDocument()

        const banner = screen.getByText(/Chart selection/)
        expect(banner).toHaveTextContent(point.textContent!)

        const shown = visibleInspectionTitles()
        expect(shown).toHaveLength(expected.length)

        for (const inspection of INSPECTIONS) {
            const shouldShow = expected.some(item => item.id === inspection.id)

            if (shouldShow) {
                expect(shown).toContain(inspection.title)
            } else {
                expect(shown).not.toContain(inspection.title)
            }
        }
    })

    it('clears the period filter and restores the full list', () => {
        renderDashboard(admin)

        fireEvent.click(pickActiveWeek())

        expect(screen.getByText(/Chart selection/)).toBeInTheDocument()

        fireEvent.click(
            screen.getByRole('button', { name: 'Clear period filter' }),
        )

        expect(screen.queryByText(/Chart selection/)).not.toBeInTheDocument()

        const shown = visibleInspectionTitles()
        expect(shown).toHaveLength(INSPECTIONS.length)

        // The report hand-off only exists while a chart period is active.
        expect(
            screen.queryByRole('button', { name: /^Open report for / }),
        ).not.toBeInTheDocument()
    })

    it('opens the report of the inspection behind the selected week', () => {
        const onOpenReport = vi.fn()
        renderDashboard(admin, onOpenReport)

        const weekKey = pickActiveWeek().dataset.week!
        const expected = INSPECTIONS.filter(
            inspection => weeklyBucketKey(inspection.createdAt) === weekKey,
        )
        const target = expected[0]

        fireEvent.click(pickActiveWeek())

        const reportButton = screen.getByRole('button', {
            name: `Open report for ${target.title}`,
        })

        fireEvent.click(reportButton)

        expect(onOpenReport).toHaveBeenCalledTimes(1)
        expect(onOpenReport).toHaveBeenCalledWith(target.id)
    })

    it('does not offer the report hand-off to employees', () => {
        const onOpenReport = vi.fn()
        renderDashboard(employee, onOpenReport)

        fireEvent.click(pickActiveWeek())

        expect(screen.getByText(/Chart selection/)).toBeInTheDocument()
        expect(
            screen.queryByRole('button', { name: /^Open report for / }),
        ).not.toBeInTheDocument()
        expect(onOpenReport).not.toHaveBeenCalled()
    })

    it('chart totals match the filtered table under site/date filters (6.11)', () => {
        renderDashboard(admin)

        const siteSelect = screen.getByLabelText('Filter charts by site') as HTMLSelectElement
        const siteOption = Array.from(siteSelect.options).find(o => o.value !== 'all')!
        const expected = INSPECTIONS.filter(i => i.siteId === siteOption.value)
        expect(expected.length).toBeGreaterThan(0)
        expect(expected.length).toBeLessThan(INSPECTIONS.length)

        fireEvent.change(siteSelect, { target: { value: siteOption.value } })

        // The filter bar reports the same filtered count the charts are fed
        expect(
            screen.getByText(`Showing ${expected.length} of ${INSPECTIONS.length} inspections`),
        ).toBeInTheDocument()

        // KPI total (derived from the same filtered set as the pie/bar/line charts)
        const totalCard = screen.getByText('Total Inspections', { selector: 'p' }).parentElement
        expect(totalCard).toHaveTextContent(String(expected.length))

    })

    it('restores full overview totals after returning from a chart drill-down', () => {
        renderDashboard(admin)

        // Drill into one week from the trend chart (lands on All Inspections).
        fireEvent.click(pickActiveWeek())
        expect(screen.getByText(/Chart selection/)).toBeInTheDocument()

        // Switching back to Overview must show the full, undrilled totals —
        // the week selection filters only the table, not the charts/KPIs.
        fireEvent.click(screen.getByRole('tab', { name: 'Overview' }))

        const totalCard = screen.getByText('Total Inspections', { selector: 'p' }).parentElement
        expect(totalCard).toHaveTextContent(String(INSPECTIONS.length))
    })

    it('restores full overview totals after a pie-slice drill-down', () => {
        renderDashboard(admin)

        fireEvent.click(screen.getByRole('button', { name: /^Completed:/ }))

        fireEvent.click(screen.getByRole('tab', { name: 'Overview' }))

        const totalCard = screen.getByText('Total Inspections', { selector: 'p' }).parentElement
        expect(totalCard).toHaveTextContent(String(INSPECTIONS.length))
    })

    it('keeps the dashboard usable without an open-report handler', () => {
        renderDashboard(admin)

        fireEvent.click(pickActiveWeek())

        expect(screen.getByText(/Chart selection/)).toBeInTheDocument()
        expect(
            screen.queryByRole('button', { name: /^Open report for / }),
        ).not.toBeInTheDocument()
    })
})
