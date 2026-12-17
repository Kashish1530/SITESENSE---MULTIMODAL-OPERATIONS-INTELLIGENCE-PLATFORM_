import { useState, type FocusEvent, type KeyboardEvent } from 'react'
import { Search, X } from 'lucide-react'

type SearchBarProps = {
    value: string
    onChange: (value: string) => void
    placeholder?: string
    ariaLabel?: string
    title?: string
    /** 'md' (default) matches toolbar inputs; 'sm' matches the compact header search. */
    size?: 'sm' | 'md'
    /** Width classes applied while collapsed (blurred and empty). */
    collapsedClassName?: string
    /** Width classes applied while expanded (focused or holds a query). */
    expandedClassName?: string
    className?: string
    onFocus?: (event: FocusEvent<HTMLInputElement>) => void
    onBlur?: (event: FocusEvent<HTMLInputElement>) => void
    onKeyDown?: (event: KeyboardEvent<HTMLInputElement>) => void
}

/**
 * Search input with an expanding visual: the pill rests at its collapsed
 * width and animates wider (with a focus ring and tinted icon) while
 * focused or holding a query. A clear button appears once text is entered.
 * See docs/tab-pill-guide.md for the shared component conventions.
 */
export default function SearchBar({
    value,
    onChange,
    placeholder,
    ariaLabel,
    title,
    size = 'md',
    collapsedClassName = 'w-full',
    expandedClassName = 'w-full',
    className = '',
    onFocus,
    onBlur,
    onKeyDown,
}: SearchBarProps) {
    const [focused, setFocused] = useState(false)
    const isExpanded = focused || value.length > 0
    const isSmall = size === 'sm'

    return (
        <div
            className={`relative transition-all duration-300 ease-in-out ${
                isExpanded ? expandedClassName : collapsedClassName
            } ${className}`}
        >
            <Search
                size={isSmall ? 14 : 16}
                aria-hidden="true"
                className={`pointer-events-none absolute top-1/2 -translate-y-1/2 transition-all duration-300 ${
                    isSmall ? 'left-2.5' : 'left-3'
                } ${isExpanded ? 'scale-110 text-blue-500' : 'text-slate-400'}`}
            />
            <input
                type="search"
                value={value}
                onChange={event => onChange(event.target.value)}
                onFocus={event => {
                    setFocused(true)
                    onFocus?.(event)
                }}
                onBlur={event => {
                    setFocused(false)
                    onBlur?.(event)
                }}
                onKeyDown={onKeyDown}
                placeholder={placeholder}
                aria-label={ariaLabel}
                title={title}
                className={`w-full rounded-full border bg-white outline-none transition-all duration-300 placeholder:text-slate-400 ${
                    isSmall ? 'py-1.5 pl-8 pr-7 text-xs font-medium' : 'py-2 pl-9 pr-8 text-sm'
                } ${
                    isExpanded
                        ? 'border-blue-500 shadow-sm ring-2 ring-blue-500/20'
                        : 'border-slate-200 hover:border-slate-300'
                }`}
            />
            {value.length > 0 && (
                <button
                    type="button"
                    aria-label="Clear search input"
                    onClick={() => onChange('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                >
                    <X size={14} aria-hidden="true" />
                </button>
            )}
        </div>
    )
}
