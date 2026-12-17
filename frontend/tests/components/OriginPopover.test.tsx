import { useRef, useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import OriginPopover from '../../src/components/common/OriginPopover'

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
})

function Harness() {
    const anchorRef = useRef<HTMLDivElement | null>(null)
    const [open, setOpen] = useState(false)
    return (
        <div ref={anchorRef} className="relative">
            <button type="button" onClick={() => setOpen(value => !value)}>
                Open panel
            </button>
            <OriginPopover open={open} anchorRef={anchorRef} ariaLabel="Test panel" className="w-64">
                Panel body
            </OriginPopover>
        </div>
    )
}

function mockAnchorRect(left: number, bottom: number) {
    const anchor = screen.getByRole('button', { name: 'Open panel' }).parentElement!
    vi.spyOn(anchor, 'getBoundingClientRect').mockReturnValue({
        x: left,
        y: bottom - 40,
        width: 40,
        height: 40,
        top: bottom - 40,
        bottom,
        left,
        right: left + 40,
        toJSON: () => ({}),
    } as DOMRect)
}

describe('OriginPopover', () => {
    it('does not render while closed', () => {
        render(<Harness />)
        expect(screen.queryByText('Panel body')).not.toBeInTheDocument()
    })

    it('opens downward from the top-right origin for a right-side anchor', () => {
        render(<Harness />)
        mockAnchorRect(940, 50)

        fireEvent.click(screen.getByRole('button', { name: 'Open panel' }))

        const panel = screen.getByLabelText('Test panel')
        expect(panel).toHaveTextContent('Panel body')
        expect(panel).toHaveClass('right-0', 'top-full', 'origin-top-right', 'popover-in')
    })

    it('opens downward from the top-left origin for a left-side anchor', () => {
        render(<Harness />)
        mockAnchorRect(10, 50)

        fireEvent.click(screen.getByRole('button', { name: 'Open panel' }))

        expect(screen.getByLabelText('Test panel')).toHaveClass('left-0', 'top-full', 'origin-top-left')
    })

    it('flips upward from the bottom origin near the bottom edge', () => {
        render(<Harness />)
        mockAnchorRect(940, 740)

        fireEvent.click(screen.getByRole('button', { name: 'Open panel' }))

        expect(screen.getByLabelText('Test panel')).toHaveClass('bottom-full', 'right-0', 'origin-bottom-right')
    })
})
