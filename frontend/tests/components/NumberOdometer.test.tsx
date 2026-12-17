import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import NumberOdometer from '../../src/components/common/NumberOdometer'

afterEach(cleanup)

describe('NumberOdometer', () => {
    it('exposes the full value as text and rolls one column per digit', () => {
        const { container } = render(<NumberOdometer value="128" />)

        expect(screen.getByText('128')).toBeInTheDocument()
        expect(container.querySelectorAll('.odometer-digit')).toHaveLength(30)
        expect(container.querySelectorAll('[data-digit]')).toHaveLength(30)
    })

    it('renders non-digit characters statically', () => {
        const { container } = render(<NumberOdometer value="92.5%" />)

        expect(screen.getByText('92.5%')).toBeInTheDocument()
        expect(container.querySelectorAll('.odometer-digit')).toHaveLength(30)
        expect(screen.getByText('%')).toBeInTheDocument()
    })

    it('accepts numeric values and updates when the value changes', () => {
        const { rerender } = render(<NumberOdometer value={7} />)
        expect(screen.getByText('7')).toBeInTheDocument()

        rerender(<NumberOdometer value={42} />)
        expect(screen.getByText('42')).toBeInTheDocument()
    })
})
