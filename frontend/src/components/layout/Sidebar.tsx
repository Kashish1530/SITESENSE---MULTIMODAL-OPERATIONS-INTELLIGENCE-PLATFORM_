import {
    Activity,
    BookOpen,
    Building2,
    ClipboardCheck,
    FilePlus2,
    FileText,
    HardHat,
    HelpCircle,
    LayoutDashboard,
    MessageSquare,
    Settings,
    ShieldCheck,
    Sparkles,
    Users,
    Upload,
    Search,
    PanelLeftClose,
    PanelLeftOpen,
    X,
} from 'lucide-react'
import type { DemoUser } from '../../data/users'
import { getRoleConfig } from '../../data/roles'

type SidebarProps = {
    collapsed: boolean
    onToggle: () => void
    mobileOpen: boolean
    onMobileClose: () => void
    activePage: string
    onNavigate: (page: string) => void
    currentUser: DemoUser
}

const iconMap = {
    Overview: LayoutDashboard,
    'My Dashboard': LayoutDashboard,
    Search,
    Inspections: ClipboardCheck,
    Upload,
    'Policies & Knowledge': BookOpen,
    'Review Queue': ShieldCheck,
    'Intelligence Chat': MessageSquare,
    'Agent Trace Viewer': Activity,
    'Report Viewer': FileText,
    'Sites & Zones': Building2,
    Team: Users,
    Settings,
    'My Tasks': FilePlus2,
    'My History': FileText,
    'Help & Support': HelpCircle,
}

const fieldSupervisorLabels: Record<string, string> = {
    'My Dashboard': 'Dashboard',
    'My Tasks': 'My Tasks',
    Inspections: 'My Inspections',
    Upload: 'Upload & Capture',
    'My History': 'Inspection History',
    'Policies & Knowledge': 'Guidelines',
    'Intelligence Chat': 'Intelligence Chat',
    Search: 'Site & Task Search',
    'Help & Support': 'Help & Support',
}

const sectionMap: Record<string, string> = {
    Overview: 'WORKSPACE',
    'My Dashboard': 'WORKSPACE',
    Search: 'WORKSPACE',
    Inspections: 'WORKSPACE',
    Upload: 'WORKSPACE',
    'My Tasks': 'WORKSPACE',
    'My History': 'WORKSPACE',
    'Policies & Knowledge': 'OPERATIONS',
    'Review Queue': 'OPERATIONS',
    'Intelligence Chat': 'INTELLIGENCE',
    'Agent Trace Viewer': 'INTELLIGENCE',
    'Report Viewer': 'REPORTS',
    'Sites & Zones': 'MANAGEMENT',
    Team: 'MANAGEMENT',
    Settings: 'MANAGEMENT',
    'Help & Support': 'OPERATIONS',
}

function getInitials(name: string) {
    return name
        .split(' ')
        .map((part) => part[0])
        .join('')
        .slice(0, 2)
        .toUpperCase()
}

function FieldWorkerIllustration() {
    return (
        <svg
            viewBox="0 0 180 145"
            className="mx-auto h-32 w-40 select-none opacity-95"
            aria-hidden="true"
        >
            {/* Soft glow circle behind inspector */}
            <circle cx="90" cy="85" r="56" fill="#10b981" fillOpacity="0.08" />
            {/* Tablet */}
            <path
                d="M112 88 L145 78 L149 112 L116 122 Z"
                fill="#1e3a34"
                stroke="#34d399"
                strokeWidth="2"
            />
            <path
                d="M117 92 L141 85 L144 108 L120 115 Z"
                fill="#6ee7b7"
                fillOpacity="0.25"
            />
            {/* Body & High-Vis Vest */}
            <path
                d="M44 142 C46 105, 58 92, 82 92 C104 92, 118 104, 122 142 Z"
                fill="#1b4332"
            />
            <path
                d="M57 96 L72 93 L76 142 L50 142 Z"
                fill="#ca8a04"
            />
            <path
                d="M93 93 L108 97 L115 142 L89 142 Z"
                fill="#ca8a04"
            />
            {/* Reflective Stripes */}
            <rect x="54" y="116" width="20" height="5" rx="2" fill="#fde047" />
            <rect x="91" y="116" width="20" height="5" rx="2" fill="#fde047" />
            {/* Neck & Head */}
            <rect x="74" y="75" width="16" height="18" rx="6" fill="#d99b66" />
            <circle cx="82" cy="60" r="18" fill="#e0a978" />
            {/* Safety Hardhat */}
            <path
                d="M60 56 C61 38, 103 38, 104 56 Z"
                fill="#f59e0b"
            />
            <rect x="56" y="54" width="54" height="6" rx="3" fill="#fbbf24" />
            <rect x="77" y="39" width="10" height="15" rx="3" fill="#fcd34d" />
            {/* Arm holding tablet */}
            <path
                d="M104 102 L124 105 L120 116 L96 113 Z"
                fill="#1b4332"
            />
            <circle cx="123" cy="109" r="6" fill="#e0a978" />
        </svg>
    )
}

export default function Sidebar({
    collapsed,
    onToggle,
    mobileOpen,
    onMobileClose,
    activePage,
    onNavigate,
    currentUser,
}: SidebarProps) {
    const roleConfig = getRoleConfig(currentUser.role)
    const isFieldSupervisor = currentUser.role === 'employee'

    const visibleSections = [
        'WORKSPACE',
        'OPERATIONS',
        'INTELLIGENCE',
        'REPORTS',
        'MANAGEMENT',
    ]

    const groupedNavigation = visibleSections
        .map((section) => ({
            section,
            items: roleConfig.navigation.filter(
                (item) => sectionMap[item] === section,
            ),
        }))
        .filter((group) => group.items.length > 0)

    if (isFieldSupervisor) {
        return (
            <>
                {mobileOpen && (
                    <button
                        className="fixed inset-0 z-40 bg-slate-950/50 lg:hidden"
                        onClick={onMobileClose}
                        aria-label="Close navigation"
                    />
                )}

                <aside
                    className={`fixed inset-y-0 left-0 z-50 flex h-full shrink-0 w-64 flex-col border-r border-emerald-950/60 bg-gradient-to-b from-[#0b3b2e] via-[#083025] to-[#052119] text-emerald-50 transition-all duration-200 lg:static lg:z-auto ${
                        collapsed ? 'lg:w-[78px]' : 'lg:w-64'
                    } ${
                        mobileOpen
                            ? 'translate-x-0'
                            : '-translate-x-full lg:translate-x-0'
                    }`}
                >
                    {/* Brand Header */}
                    <div className="flex h-[72px] items-center justify-between border-b border-white/10 px-5">
                        <div className="flex items-center gap-3 overflow-hidden">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-400/15 text-amber-400 ring-1 ring-amber-400/30">
                                <HardHat size={22} />
                            </div>

                            <div className={collapsed ? 'lg:hidden' : ''}>
                                <h1 className="whitespace-nowrap text-lg font-bold tracking-tight text-white">
                                    SiteSense
                                </h1>
                                <p className="whitespace-nowrap text-[10px] font-medium tracking-wide text-emerald-200/75">
                                    Operations Intelligence
                                </p>
                            </div>
                        </div>

                        <button
                            onClick={onMobileClose}
                            className="rounded-lg p-2 text-emerald-200 hover:bg-white/10 lg:hidden"
                            aria-label="Close sidebar"
                        >
                            <X size={19} />
                        </button>

                        <button
                            onClick={onToggle}
                            className={`hidden rounded-lg p-2 text-emerald-200/80 hover:bg-white/10 hover:text-white lg:block ${
                                collapsed ? 'lg:hidden' : ''
                            }`}
                            aria-label="Collapse sidebar"
                            title="Collapse sidebar"
                        >
                            <PanelLeftClose size={18} />
                        </button>
                    </div>

                    {collapsed && (
                        <button
                            onClick={onToggle}
                            className="mt-2 hidden self-center rounded-lg p-2 text-emerald-200 hover:bg-white/10 lg:block"
                            aria-label="Expand sidebar"
                            title="Expand sidebar"
                        >
                            <PanelLeftOpen size={18} />
                        </button>
                    )}

                    {/* Role Pill Badge */}
                    {!collapsed && (
                        <div className="px-4 pt-4">
                            <div className="flex items-center gap-2.5 rounded-full border border-emerald-400/25 bg-gradient-to-r from-emerald-800/80 to-emerald-700/60 px-4 py-2 text-sm font-semibold text-white shadow-inner">
                                <HardHat size={17} className="shrink-0 text-amber-400" />
                                <span className="truncate">Field Supervisor</span>
                            </div>
                        </div>
                    )}

                    {/* Navigation Links */}
                    <nav className="flex-1 space-y-1.5 overflow-y-auto px-3 py-4">
                        {roleConfig.navigation.map((item) => {
                            const Icon =
                                iconMap[item as keyof typeof iconMap] ??
                                LayoutDashboard
                            const displayLabel =
                                fieldSupervisorLabels[item] ?? item
                            const active = activePage === item
                            const isChat = item === 'Intelligence Chat'

                            return (
                                <button
                                    key={item}
                                    onClick={() => {
                                        onNavigate(item)
                                        onMobileClose()
                                    }}
                                    aria-label={item}
                                    title={collapsed ? displayLabel : undefined}
                                    className={`flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-left text-sm font-medium transition-all ${
                                        active
                                            ? 'bg-gradient-to-r from-emerald-500 to-green-500 text-white shadow-md shadow-emerald-950/40 font-semibold'
                                            : 'text-emerald-100/80 hover:bg-white/10 hover:text-white'
                                    } ${
                                        collapsed
                                            ? 'lg:justify-center lg:px-2'
                                            : ''
                                    }`}
                                >
                                    <span className="flex items-center gap-3 min-w-0">
                                        <Icon size={18} className="shrink-0" />
                                        <span
                                            className={`truncate ${
                                                collapsed ? 'lg:hidden' : ''
                                            }`}
                                        >
                                            {displayLabel}
                                        </span>
                                    </span>

                                    {isChat && !collapsed && (
                                        <span
                                            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                                                active
                                                    ? 'bg-white/20 text-white'
                                                    : 'bg-emerald-400/20 text-emerald-200 border border-emerald-400/30'
                                            }`}
                                        >
                                            <Sparkles size={10} />
                                            AI
                                        </span>
                                    )}
                                </button>
                            )
                        })}
                    </nav>

                    {/* Field Worker Illustration */}
                    {!collapsed && (
                        <div className="px-4 pt-2">
                            <FieldWorkerIllustration />
                        </div>
                    )}

                    {/* User Footer */}
                    <div className="border-t border-white/10 p-4">
                        <div
                            className={`flex items-center gap-3 ${
                                collapsed ? 'lg:justify-center' : ''
                            }`}
                        >
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-emerald-500 text-sm font-bold text-white shadow">
                                {getInitials(currentUser.name)}
                            </div>

                            <div className={`min-w-0 ${collapsed ? 'lg:hidden' : ''}`}>
                                <p className="truncate text-sm font-semibold text-white">
                                    {currentUser.name}
                                </p>
                                <p className="text-xs text-emerald-200/75">
                                    Field Supervisor
                                </p>
                            </div>
                        </div>
                    </div>
                </aside>
            </>
        )
    }

    return (
        <>
            {mobileOpen && (
                <button
                    className="fixed inset-0 z-40 bg-slate-950/40 lg:hidden"
                    onClick={onMobileClose}
                    aria-label="Close navigation"
                />
            )}

            <aside
                className={`fixed inset-y-0 left-0 z-50 flex h-full shrink-0 w-64 flex-col border-r border-slate-200 bg-white transition-all duration-200 lg:static lg:z-auto ${collapsed ? 'lg:w-[76px]' : 'lg:w-64'
                    } ${mobileOpen
                        ? 'translate-x-0'
                        : '-translate-x-full lg:translate-x-0'
                    }`}
            >
                <div className="flex h-[72px] items-center justify-between border-b border-slate-100 px-5">
                    <div className="flex items-center gap-3 overflow-hidden">
                        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white">
                            <Activity size={21} />
                        </div>

                        <div className={collapsed ? 'lg:hidden' : ''}>
                            <h1 className="whitespace-nowrap text-lg font-bold tracking-tight text-slate-900">
                                SiteSense
                            </h1>
                            <p className="whitespace-nowrap text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                                Operations Intelligence
                            </p>
                        </div>
                    </div>

                    <button
                        onClick={onMobileClose}
                        className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 lg:hidden"
                        aria-label="Close sidebar"
                    >
                        <X size={19} />
                    </button>

                    <button
                        onClick={onToggle}
                        className={`hidden rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 lg:block ${collapsed ? 'lg:hidden' : ''
                            }`}
                        aria-label="Collapse sidebar"
                        title="Collapse sidebar"
                    >
                        <PanelLeftClose size={18} />
                    </button>
                </div>

                {collapsed && (
                    <button
                        onClick={onToggle}
                        className="hidden self-center rounded-lg p-2 text-slate-500 hover:bg-slate-100 lg:block"
                        aria-label="Expand sidebar"
                        title="Expand sidebar"
                    >
                        <PanelLeftOpen size={18} />
                    </button>
                )}

                <nav className="flex-1 space-y-7 overflow-y-auto px-3 py-6">
                    {groupedNavigation.map((group) => (
                        <div key={group.section}>
                            <p
                                className={`mb-2 px-3 text-[10px] font-bold tracking-[0.14em] text-slate-400 ${collapsed ? 'lg:hidden' : ''
                                    }`}
                            >
                                {group.section}
                            </p>

                            <div className="space-y-1">
                                {group.items.map((item) => {
                                    const Icon =
                                        iconMap[item as keyof typeof iconMap] ??
                                        LayoutDashboard

                                    const active = activePage === item

                                    return (
                                        <button
                                            key={item}
                                            onClick={() => {
                                                onNavigate(item)
                                                onMobileClose()
                                            }}
                                            title={collapsed ? item : undefined}
                                            className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors ${active
                                                    ? 'bg-blue-50 text-blue-700'
                                                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                                                } ${collapsed
                                                    ? 'lg:justify-center lg:px-2'
                                                    : ''
                                                }`}
                                        >
                                            <Icon size={19} className="shrink-0" />
                                            <span className={collapsed ? 'lg:hidden' : ''}>
                                                {item}
                                            </span>
                                        </button>
                                    )
                                })}
                            </div>
                        </div>
                    ))}
                </nav>

                <div className="border-t border-slate-100 p-4">
                    <div
                        className={`flex items-center gap-3 ${collapsed ? 'lg:justify-center' : ''
                            }`}
                    >
                        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-blue-100 text-sm font-bold text-blue-700">
                            {getInitials(currentUser.name)}
                        </div>

                        <div className={`min-w-0 ${collapsed ? 'lg:hidden' : ''}`}>
                            <p className="truncate text-sm font-semibold text-slate-800">
                                {currentUser.name}
                            </p>
                            <p className="text-xs capitalize text-slate-400">
                                {currentUser.role}
                            </p>
                        </div>
                    </div>
                </div>
            </aside>
        </>
    )
}
