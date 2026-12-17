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
}

/**
 * Pill-shaped tab bar shared by pages that switch views in place
 * (see docs/tab-pill-guide.md). Renders one filled pill for the active
 * tab and outlined pills for the rest.
 */
export default function TabPill<T extends string = string>({
    tabs,
    activeTab,
    onChange,
    ariaLabel,
    className = '',
    size = 'md',
    bare = false,
}: TabPillProps<T>) {
    const isSmall = size === 'sm'
    return (
        <div
            role="tablist"
            aria-label={ariaLabel}
            className={`flex flex-wrap gap-2 ${bare ? '' : 'border-b border-slate-200 pb-3'} ${className}`}
        >
            {tabs.map((tab) => {
                const Icon = tab.icon
                const isActive = activeTab === tab.id
                return (
                    <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        aria-selected={isActive}
                        onClick={() => onChange(tab.id)}
                        className={`inline-flex items-center gap-1.5 rounded-full font-semibold transition ${
                            isSmall ? 'px-3 py-1.5 text-xs' : 'px-4 py-2 text-sm'
                        } ${
                            isActive
                                ? 'bg-slate-900 text-white shadow-xs'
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
