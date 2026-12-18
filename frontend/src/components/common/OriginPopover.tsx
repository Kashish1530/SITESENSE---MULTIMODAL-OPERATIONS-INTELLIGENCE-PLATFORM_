import { useLayoutEffect, useState, type CSSProperties, type ReactNode, type RefObject } from 'react'

type Placement = 'bottom-right' | 'bottom-left' | 'top-right' | 'top-left'

const PLACEMENT_CLASSES: Record<Placement, string> = {
    'bottom-right': 'right-0 top-full mt-2 origin-top-right',
    'bottom-left': 'left-0 top-full mt-2 origin-top-left',
    'top-right': 'bottom-full right-0 mb-2 origin-bottom-right',
    'top-left': 'bottom-full left-0 mb-2 origin-bottom-left',
}

type OriginPopoverProps<T extends HTMLElement> = {
    open: boolean
    /** Anchor element the popover is positioned from (its relative wrapper). */
    anchorRef: RefObject<T | null>
    className?: string
    ariaLabel?: string
    children: ReactNode
}

/**
 * Popover that is aware of where its trigger sits: on open it measures
 * the anchor and opens downward/upward and left/right accordingly, with
 * the matching `transform-origin` so the entrance animation grows out
 * of the trigger corner. Defaults to bottom-right (top-right triggers).
 */
export default function OriginPopover<T extends HTMLElement = HTMLElement>({
    open,
    anchorRef,
    className = '',
    ariaLabel,
    children,
}: OriginPopoverProps<T>) {
    const [placement, setPlacement] = useState<Placement>('bottom-right')

    useLayoutEffect(() => {
        if (!open) return
        const anchor = anchorRef.current
        if (!anchor || typeof window === 'undefined') return
        const rect = anchor.getBoundingClientRect()
        const horizontal = rect.left + rect.width / 2 < window.innerWidth / 2 ? 'left' : 'right'
        const vertical = rect.bottom > window.innerHeight * 0.6 ? 'top' : 'bottom'
        setPlacement(`${vertical}-${horizontal}` as Placement)
    }, [open, anchorRef])

    if (!open) return null

    const opensAbove = placement.startsWith('top')
    const style = { '--popover-offset-y': opensAbove ? '4px' : '-4px' } as CSSProperties

    return (
        <div
            aria-label={ariaLabel}
            style={style}
            className={`popover-in absolute z-50 ${PLACEMENT_CLASSES[placement]} ${className}`}
        >
            {children}
        </div>
    )
}
