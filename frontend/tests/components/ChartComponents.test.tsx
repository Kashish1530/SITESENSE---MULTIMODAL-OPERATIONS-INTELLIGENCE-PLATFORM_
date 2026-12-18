import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import PieChart from '../../src/components/analytics/PieChart'
import BarChart from '../../src/components/analytics/BarChart'
import LineChart from '../../src/components/analytics/LineChart'

afterEach(() => {
    cleanup()
})

const distribution = [
    { label: 'Completed', value: 6, color: '#22c55e' },
    { label: 'Pending', value: 4, color: '#f59e0b' },
]

describe('PieChart (6.11)', () => {
    it('renders legend percentages and wedge paths', () => {
        const { container } = render(<PieChart title="Status" data={distribution} />)

        expect(screen.getByText('60.0%')).toBeInTheDocument()
        expect(screen.getByText('40.0%')).toBeInTheDocument()
        expect(container.querySelectorAll('svg path[fill]').length).toBe(2)
    })

    it('shows category, count and percentage on wedge hover', () => {
        render(<PieChart title="Status" data={distribution} />)

        fireEvent.mouseEnter(
            screen.getByRole('button', { name: 'Completed: 6 (60.0%)' }),
        )

        expect(screen.getByText(/6 records \(60\.0%\)/)).toBeInTheDocument()
    })

    it('shows the empty state when total is zero', () => {
        render(<PieChart data={[{ label: 'None', value: 0, color: '#000000' }]} />)
        expect(screen.getByText('No data available for this period.')).toBeInTheDocument()
    })
})

describe('BarChart tooltip percentages (6.11)', () => {
    it('shows exact value and percentage of total on hover', () => {
        render(
            <BarChart
                title="Sites"
                data={[
                    { id: 'a', label: 'Site A', value: 6 },
                    { id: 'b', label: 'Site B', value: 4 },
                ]}
            />,
        )

        fireEvent.mouseEnter(
            screen.getByRole('button', { name: 'Site A: 6 (60.0%)' }),
        )

        expect(screen.getByText(/6 \(60\.0% of total\)/)).toBeInTheDocument()
    })

    it('renders label above the bar with value at top right in stacked layout', () => {
        const { container } = render(
            <BarChart
                title="Site Performance"
                stackedLabels
                data={[
                    { id: 'a', label: 'Heaven Hill', value: 0 },
                    { id: 'b', label: 'Urban Rise', value: 2 },
                ]}
            />,
        )

        // Label sits above its bar at the left edge; value mirrors it at right.
        expect(screen.getByText('Heaven Hill')).toHaveAttribute('x', '0')
        const value = screen.getByText('2')
        expect(value).toHaveAttribute('x', '720')
        expect(value).toHaveAttribute('text-anchor', 'end')
        // Bars cycle the stacked palette (first bar blue, second pink).
        const fills = Array.from(container.querySelectorAll('rect[fill]')).map(rect => rect.getAttribute('fill'))
        expect(fills).toContain('#38b6e3')
        expect(fills).toContain('#f25c8a')
    })
})

describe('LineChart tooltip percentages (6.11)', () => {
    it('shows per-series value and percentage of the point total on hover', () => {
        render(
            <LineChart
                title="Trend"
                data={[{ id: 'w1', label: 'W1', created: 6, completed: 4 }]}
                series={[
                    { key: 'created', label: 'Created', color: '#3b82f6' },
                    { key: 'completed', label: 'Completed', color: '#22c55e' },
                ]}
            />,
        )

        fireEvent.mouseEnter(
            screen.getByRole('button', { name: 'Show data for W1' }),
        )

        expect(screen.getByText(/Created:/)).toHaveTextContent('6 (60.0%)')
        expect(screen.getByText(/Completed:/)).toHaveTextContent('4 (40.0%)')
    })
})
