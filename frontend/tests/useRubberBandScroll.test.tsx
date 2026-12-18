import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { rubberBandOffset, useRubberBandScroll } from '../src/hooks/useRubberBandScroll'

function TestScroller() {
    const rubberBand = useRubberBandScroll<HTMLDivElement>()
    return (
        <div ref={rubberBand.scrollRef} data-testid="scroller">
            <div
                data-testid="content"
                style={rubberBand.style}
                className={rubberBand.className}
            >
                Content
            </div>
        </div>
    )
}

describe('rubberBandOffset', () => {
    it('grows with diminishing returns and never exceeds the cap', () => {
        expect(rubberBandOffset(0)).toBe(0)
        expect(rubberBandOffset(90)).toBeCloseTo(45)
        expect(rubberBandOffset(900)).toBeLessThan(90)
        expect(rubberBandOffset(900)).toBeGreaterThan(rubberBandOffset(90))
        expect(rubberBandOffset(-50)).toBe(0)
    })
})

describe('useRubberBandScroll', () => {
    beforeEach(() => {
        vi.stubGlobal('matchMedia', vi.fn().mockImplementation((query: string) => ({
            matches: true,
            media: query,
            onchange: null,
            addListener: vi.fn(),
            removeListener: vi.fn(),
            addEventListener: vi.fn(),
            removeEventListener: vi.fn(),
            dispatchEvent: vi.fn(),
        })))
    })

    afterEach(() => {
        cleanup()
        vi.unstubAllGlobals()
    })

    it('stretches past the top edge while dragging and springs back on release', () => {
        render(<TestScroller />)
        const scroller = screen.getByTestId('scroller')
        const content = screen.getByTestId('content')

        fireEvent.touchStart(scroller, { touches: [{ clientY: 100 }] })
        fireEvent.touchMove(scroller, { touches: [{ clientY: 190 }] })
        // Pull of 90px past the edge -> damped to 45px.
        expect(content).toHaveStyle({ transform: 'translateY(45px)' })

        fireEvent.touchEnd(scroller)
        expect(content).toHaveStyle({ transform: 'translateY(0px)' })
        expect(content.className).toContain('transition-transform')
    })
})
