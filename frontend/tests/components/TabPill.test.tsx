import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
})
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
        // Without `glide`, the active button paints its own pill.
        expect(screen.queryByTestId('tabpill-active-pill')).not.toBeInTheDocument()
        expect(screen.getByRole('tab', { name: 'Inspection Report' })).toHaveClass('bg-slate-900')
    })

    it('glides a single pill behind the active tab when glide is enabled', () => {
        render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} glide />)

        // The filled background is the single gliding pill behind the tabs.
        expect(screen.getByTestId('tabpill-active-pill')).toBeInTheDocument()
        expect(screen.getByRole('tab', { name: 'Inspection Report' })).not.toHaveClass('bg-slate-900')
        // Glide renders as one segmented bordered container around the tabs.
        expect(screen.getByRole('tablist')).toHaveClass('rounded-full', 'border', 'p-1')
    })

    it('falls back to outlined pill tabs on mobile even when glide is enabled', () => {
        vi.stubGlobal(
            'matchMedia',
            vi.fn().mockImplementation((query: string) => ({
                matches: true,
                media: query,
                addEventListener: vi.fn(),
                removeEventListener: vi.fn(),
            })),
        )

        render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} glide />)

        expect(screen.queryByTestId('tabpill-active-pill')).not.toBeInTheDocument()
        expect(screen.getByRole('tab', { name: 'Inspection Report' })).toHaveClass('bg-slate-900')
        expect(screen.getByRole('tablist')).not.toHaveClass('rounded-full')
    })

    it('supports the small bare variant used by filter strips', () => {
        const { container } = render(<TabPill tabs={tabs} activeTab="inspection" onChange={vi.fn()} size="sm" bare />)

        expect(container.querySelector('button.text-xs')).toBeInTheDocument()
        expect(screen.getByRole('tablist')).not.toHaveClass('border-b')
    })
})
