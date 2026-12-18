import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

type SlidingNavPillProps = {
    /** Scrollable/relative nav list container that owns the buttons. */
    listRef: React.RefObject<HTMLElement | null>
    /** Value of the active button's `data-nav-key`. */
    activeKey: string
    /** Role gradient/shadow classes for the pill itself. */
    className?: string
    /**
     * How far the pill extends past the button on the left (to the
     * sidebar's left edge, given the nav's horizontal padding).
     */
    bleedLeft?: number
    /** How far the pill extends past the button on the right. */
    bleedRight?: number
    testId?: string
}

type PillGeometry = {
    top: number
    left: number
    width: number
    height: number
}

/**
 * Single sliding highlight behind the active nav item: one pill spanning
 * the sidebar edge-to-edge with a rounded cap on both ends, gliding (and
 * stretching) to whichever item is active instead of each button
 * painting its own background. Buttons stay transparent and only switch
 * their text colour; the caller renders them with `data-nav-key`
 * attributes inside `listRef`'s container.
 */
export default function SlidingNavPill({
    listRef,
    activeKey,
    className = '',
    bleedLeft = 12,
    bleedRight = 12,
    testId,
}: SlidingNavPillProps) {
    const [geometry, setGeometry] = useState<PillGeometry | null>(null)
    const [animate, setAnimate] = useState(false)
    const frameRef = useRef<number | null>(null)

    const measure = useCallback(() => {
        const list = listRef.current
        if (!list) return
        const target = Array.from(list.querySelectorAll<HTMLElement>('[data-nav-key]')).find(
            (element) => element.dataset.navKey === activeKey,
        )
        if (!target) {
            setGeometry(null)
            return
        }
        setGeometry({
            top: target.offsetTop,
            left: target.offsetLeft - bleedLeft,
            width: target.offsetWidth + bleedLeft + bleedRight,
            height: target.offsetHeight,
        })
    }, [listRef, activeKey, bleedLeft, bleedRight])

    // Measure before paint so the pill starts on the active item, then
    // enable the slide transition for subsequent navigation changes.
    useLayoutEffect(() => {
        measure()
        frameRef.current = window.requestAnimationFrame(() => setAnimate(true))
        return () => {
            if (frameRef.current != null) window.cancelAnimationFrame(frameRef.current)
        }
    }, [measure, activeKey])

    useEffect(() => {
        // Refs are attached by now even when they were not during the
        // child's layout effect, so measure once here as the reliable
        // initial position (ResizeObserver below covers later resizes).
        measure()
        const list = listRef.current
        if (!list) return
        const observer =
            typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => measure()) : null
        observer?.observe(list)
        list.querySelectorAll('[data-nav-key]').forEach((element) => observer?.observe(element))
        window.addEventListener('resize', measure)
        return () => {
            observer?.disconnect()
            window.removeEventListener('resize', measure)
        }
    }, [listRef, measure, activeKey])

    if (!geometry) return null

    return (
        <span
            aria-hidden="true"
            data-testid={testId}
            className={`pointer-events-none absolute z-0 rounded-full ${
                animate
                    ? 'transition-[top,height,left,width] duration-500 ease-[cubic-bezier(0.34,1.25,0.64,1)] motion-reduce:transition-none'
                    : ''
            } ${className}`}
            style={{
                top: geometry.top,
                left: geometry.left,
                width: geometry.width,
                height: geometry.height,
            }}
        />
    )
}
