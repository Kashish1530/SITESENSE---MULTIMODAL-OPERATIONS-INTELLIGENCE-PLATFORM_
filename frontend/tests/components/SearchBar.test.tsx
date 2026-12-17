import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import SearchBar from '../../src/components/common/SearchBar'

afterEach(cleanup)

describe('SearchBar', () => {
    it('renders a searchbox with the given placeholder and label', () => {
        render(<SearchBar value="" onChange={vi.fn()} placeholder="Search things…" ariaLabel="Search things" />)

        const input = screen.getByRole('searchbox', { name: 'Search things' })
        expect(input).toHaveAttribute('placeholder', 'Search things…')
    })

    it('reports edits as plain values and clears on the clear button', () => {
        const onChange = vi.fn()
        render(<SearchBar value="abc" onChange={onChange} ariaLabel="Search things" />)

        fireEvent.change(screen.getByRole('searchbox', { name: 'Search things' }), { target: { value: 'abcd' } })
        expect(onChange).toHaveBeenCalledWith('abcd')

        fireEvent.click(screen.getByRole('button', { name: 'Clear search input' }))
        expect(onChange).toHaveBeenCalledWith('')
    })

    it('expands while focused or holding a query', () => {
        const { rerender } = render(
            <SearchBar value="" onChange={vi.fn()} ariaLabel="Search things" collapsedClassName="w-40" expandedClassName="w-80" />,
        )
        const input = screen.getByRole('searchbox', { name: 'Search things' })

        expect(input.parentElement).toHaveClass('w-40')
        fireEvent.focus(input)
        expect(input.parentElement).toHaveClass('w-80')

        rerender(
            <SearchBar value="x" onChange={vi.fn()} ariaLabel="Search things" collapsedClassName="w-40" expandedClassName="w-80" />,
        )
        fireEvent.blur(screen.getByRole('searchbox', { name: 'Search things' }))
        expect(screen.getByRole('searchbox', { name: 'Search things' }).parentElement).toHaveClass('w-80')
    })
})
