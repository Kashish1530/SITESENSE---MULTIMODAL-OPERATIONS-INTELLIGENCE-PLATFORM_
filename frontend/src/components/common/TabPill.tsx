import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { LucideIcon } from 'lucide-react'

export type TabPillItem<T extends string = string> = {
    id: T
    label: string
    icon?: LucideIcon
    count?: number
}

type TabPillProps<T extends string = string> = {
    tabs: TabPillItem<T>[]
    activeTab: T
    onChange: (tab: T) => void
    ariaLabel?: string
    className?: string
    /** 'md' (default) is page-tab sized; 'sm' matches dense filter strips. */
    size?: 'sm' | 'md'
    /** Omit the bottom border/padding when the tab bar sits inside another row. */
    bare?: boolean
    /** Glide one filled pill behind the active tab instead of painting each button. */
    glide?: boolean
}

type PillGeometry = {
    top: number
    left: number
    width: number
    height: number
}

/** Subscribes to a CSS media query; false when matchMedia is unavailable (e.g. jsdom). */
function useMediaQuery(query: string): boolean {
    const [matches, setMatches] = useState(() =>
        typeof window !== 'undefined' && typeof window.matchMedia === 'function'
            ? window.matchMedia(query).matches
            : false,
    )

    useEffect(() => {
        if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
        const mediaQuery = window.matchMedia(query)
        const onChange = () => setMatches(mediaQuery.matches)
        onChange()
        mediaQuery.addEventListener?.('change', onChange)
        return () => mediaQuery.removeEventListener?.('change', onChange)
    }, [query])

    return matches
}

/**
 * Pill-shaped tab bar shared by pages that switch views in place
 * (see docs/tab-pill-guide.md). By default the active button paints its
 * own filled pill and the rest stay outlined. With `glide` it becomes a
 * segmented control: a single rounded-full bordered container with
 * padding, inside which one filled pill glides behind the active tab
 * while the buttons themselves stay transparent.
 */
export default function TabPill<T extends string = string>({
    tabs,
    activeTab,
    onChange,
    ariaLabel,
    className = '',
    size = 'md',
    bare = false,
    glide = false,
}: TabPillProps<T>) {
    const isSmall = size === 'sm'
    const isMobile = useMediaQuery('(max-width: 639px)')
    // The gliding segmented control is a desktop affordance; on phones fall
    // back to the plain outlined pill tabs.
    const glideActive = glide && !isMobile
    const listRef = useRef<HTMLDivElement>(null)
    const [geometry, setGeometry] = useState<PillGeometry | null>(null)
    const [animate, setAnimate] = useState(false)
    const frameRef = useRef<number | null>(null)

    // Re-measure when the rendered labels/counts change (they affect widths).
    const tabsKey = tabs.map((tab) => `${tab.id}:${tab.label}:${tab.count ?? ''}`).join('|')

    const measure = useCallback(() => {
        const list = listRef.current
        if (!list) return
        const target = Array.from(list.querySelectorAll<HTMLElement>('[data-tab-id]')).find(
            (element) => element.dataset.tabId === activeTab,
        )
        if (!target) {
            setGeometry(null)
            return
        }
        setGeometry({
            top: target.offsetTop,
            left: target.offsetLeft,
            width: target.offsetWidth,
            height: target.offsetHeight,
        })
    }, [activeTab])

    // Measure before paint so the pill starts on the active tab, then
    // enable the glide transition for subsequent tab changes.
    useLayoutEffect(() => {
        if (!glideActive) return
        measure()
        frameRef.current = window.requestAnimationFrame(() => setAnimate(true))
        return () => {
            if (frameRef.current != null) window.cancelAnimationFrame(frameRef.current)
        }
    }, [measure, activeTab, tabsKey, size, glideActive])

    useEffect(() => {
        if (!glideActive) return
        // Refs are attached by now even when they were not during the
        // child's layout effect, so measure once here as well.
        measure()
        const list = listRef.current
        if (!list) return
        const observer =
            typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => measure()) : null
        observer?.observe(list)
        list.querySelectorAll('[data-tab-id]').forEach((element) => observer?.observe(element))
        window.addEventListener('resize', measure)
        return () => {
            observer?.disconnect()
            window.removeEventListener('resize', measure)
        }
    }, [measure, activeTab, tabsKey, size, glideActive])

    return (
        <div
            role="tablist"
            aria-label={ariaLabel}
            ref={listRef}
            className={
                glideActive
                    ? `relative inline-flex max-w-full flex-nowrap gap-1 overflow-x-auto rounded-full border border-slate-900 bg-white p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden ${className}`
                    : `relative flex flex-wrap gap-2 ${bare ? '' : 'border-b border-slate-200 pb-3'} ${className}`
            }
        >
            {glideActive && geometry ? (
                <span
                    aria-hidden="true"
                    data-testid="tabpill-active-pill"
                    className={`pointer-events-none absolute z-0 rounded-full bg-slate-900 ${
                        animate
                            ? 'transition-[left,width,top,height] duration-500 ease-[cubic-bezier(0.34,1.25,0.64,1)] motion-reduce:transition-none'
                            : ''
                    }`}
                    style={{
                        top: geometry.top,
                        left: geometry.left,
                        width: geometry.width,
                        height: geometry.height,
                    }}
                />
            ) : null}
            {tabs.map((tab) => {
                const Icon = tab.icon
                const isActive = activeTab === tab.id
                return (
                    <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        data-tab-id={tab.id}
                        aria-selected={isActive}
                        onClick={() => onChange(tab.id)}
                        className={`${glideActive ? 'relative z-10 shrink-0 whitespace-nowrap ' : ''}inline-flex items-center gap-1.5 rounded-full font-semibold transition ${
                            isSmall ? 'px-3 py-1.5 text-xs' : 'px-4 py-2 text-sm'
                        } ${
                            isActive
                                ? glideActive
                                    ? 'border border-transparent text-white'
                                    : 'bg-slate-900 text-white shadow-xs'
                                : glideActive
                                  ? 'border border-transparent text-slate-700 hover:text-slate-950'
                                  : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                        }`}
                    >
                        {Icon ? <Icon className={isSmall ? 'h-3.5 w-3.5' : 'h-4 w-4'} aria-hidden="true" /> : null}
                        {tab.label}
                        {typeof tab.count === 'number' ? ` (${tab.count})` : ''}
                    </button>
                )
            })}
        </div>
    )
}
