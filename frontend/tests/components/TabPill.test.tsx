import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

afterEach(cleanup)
import { ClipboardCheck } from 'lucide-react'
import TabPill from '../../src/components/common/TabPill'

const tabs = [
    { id: 'inspection', label: 'Inspection Report' },
    { id: 'detections', label: 'Detection Report', icon: ClipboardCheck, count: 3 },
]

describe('TabPill', () => {
    it('marks only the active tab as selected', () => {
        render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} ariaLabel="Report views" />)

        expect(screen.getByRole('tab', { name: 'Inspection Report' })).toHaveAttribute('aria-selected', 'true')
        expect(screen.getByRole('tab', { name: /Detection Report \(3\)/ })).toHaveAttribute('aria-selected', 'false')
    })

    it('calls onChange with the clicked tab id', () => {
        const onChange = vi.fn()
        render(<TabPill tabs={tabs} activeTab="inspection" onChange={onChange} />)

        fireEvent.click(screen.getByRole('tab', { name: /Detection Report/ }))

        expect(onChange).toHaveBeenCalledWith('detections')
    })

    it('renders pill styling on its tabs', () => {
        const { container } = render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} />)

        expect(container.querySelectorAll('button.rounded-full')).toHaveLength(2)
        expect(container.querySelector('.bg-slate-900')).toBeInTheDocument()
    })

    it('supports the small bare variant used by filter strips', () => {
        const { container } = render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} size="sm" bare />)

        expect(container.querySelector('button.text-xs')).toBeInTheDocument()
        expect(screen.getByRole('tablist')).not.toHaveClass('border-b')
    })
})
