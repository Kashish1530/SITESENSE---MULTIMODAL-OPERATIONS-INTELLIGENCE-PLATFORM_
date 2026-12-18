import { useEffect, useRef, useState, type CSSProperties, type RefObject } from 'react'

const MAX_OFFSET = 90

/** Diminishing-returns curve: the further past the edge you pull, the harder it stretches. */
export function rubberBandOffset(pull: number): number {
    const distance = Math.max(0, pull)
    return (MAX_OFFSET * distance) / (MAX_OFFSET + distance)
}

type OverscrollState = {
    /** 1 = pulled down past the top edge, -1 = pulled up past the bottom edge. */
    direction: 1 | -1
    startY: number
}

function isMobileTouchDevice(): boolean {
    return (
        window.matchMedia('(pointer: coarse)').matches &&
        window.matchMedia('(max-width: 1023px)').matches
    )
}

/**
 * Mobile rubber-band overscroll for a scroll container: when the user
 * drags past the top/bottom edge, the content follows the finger with
 * resistance and springs back (with a slight overshoot) on release.
 * Attach `scrollRef` to the scrolling element and apply the returned
 * `style`/`className` to its inner content wrapper. Touch-only and
 * limited to coarse pointers on small viewports, so desktop unchanged.
 */
export function useRubberBandScroll<T extends HTMLElement = HTMLElement>(): {
    scrollRef: RefObject<T | null>
    style: CSSProperties
    className: string
} {
    const scrollRef = useRef<T | null>(null)
    const overscrollRef = useRef<OverscrollState | null>(null)
    const lastYRef = useRef(0)
    const [offset, setOffset] = useState(0)
    const [releasing, setReleasing] = useState(false)

    useEffect(() => {
        const element = scrollRef.current
        if (!element) return

        const onTouchStart = (event: TouchEvent) => {
            if (event.touches.length !== 1 || !isMobileTouchDevice()) return
            lastYRef.current = event.touches[0].clientY
            setReleasing(false)
        }

        const onTouchMove = (event: TouchEvent) => {
            if (event.touches.length !== 1 || !isMobileTouchDevice()) return
            const y = event.touches[0].clientY
            const delta = y - lastYRef.current
            lastYRef.current = y

            const atTop = element.scrollTop <= 0.5
            const atBottom =
                element.scrollTop + element.clientHeight >= element.scrollHeight - 0.5

            const active = overscrollRef.current
            if (active) {
                const pull = (y - active.startY) * active.direction
                if (pull <= 0) {
                    overscrollRef.current = null
                    setOffset(0)
                } else {
                    // Hold the native scroller at the edge while stretching.
                    event.preventDefault()
                    setOffset(active.direction * rubberBandOffset(pull))
                }
                return
            }

            if (atTop && delta > 0) {
                overscrollRef.current = { direction: 1, startY: y - delta }
                event.preventDefault()
                setOffset(rubberBandOffset(delta))
            } else if (atBottom && delta < 0) {
                overscrollRef.current = { direction: -1, startY: y - delta }
                event.preventDefault()
                setOffset(-rubberBandOffset(-delta))
            }
        }

        const onTouchEnd = () => {
            if (!overscrollRef.current) return
            overscrollRef.current = null
            setReleasing(true)
            setOffset(0)
        }

        element.addEventListener('touchstart', onTouchStart, { passive: true })
        element.addEventListener('touchmove', onTouchMove, { passive: false })
        element.addEventListener('touchend', onTouchEnd, { passive: true })
        element.addEventListener('touchcancel', onTouchEnd, { passive: true })
        return () => {
            element.removeEventListener('touchstart', onTouchStart)
            element.removeEventListener('touchmove', onTouchMove)
            element.removeEventListener('touchend', onTouchEnd)
            element.removeEventListener('touchcancel', onTouchEnd)
        }
    }, [])

    return {
        scrollRef,
        style: { transform: `translateY(${offset}px)` },
        className: releasing
            ? 'transition-transform duration-500 [transition-timing-function:cubic-bezier(0.22,1.4,0.36,1)]'
            : 'transition-none',
    }
}
