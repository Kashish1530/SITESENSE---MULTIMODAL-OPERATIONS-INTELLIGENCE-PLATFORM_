import {
    Activity,
    BookOpen,
    Building2,
    ClipboardCheck,
    Cpu,
    FilePlus2,
    FileSearch,
    FileText,
    HardHat,
    HelpCircle,
    History,
    LayoutDashboard,
    MessageSquare,
    ScanSearch,
    ScrollText,
    Settings,
    ShieldCheck,
    Sliders,
    Sparkles,
    Users,
    Upload,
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
    Inspections: ClipboardCheck,
    Upload,
    'Policies & Knowledge': BookOpen,
    'Review Queue': ShieldCheck,
    'Detections Review': ScanSearch,
    'Document Review': FileSearch,
    'My Reviews': ClipboardCheck,
    'Review History': History,
    'Intelligence Chat': MessageSquare,
    'Report Viewer': FileText,
    'Sites & Zones': Building2,
    Team: Users,
    'Model Management': Cpu,
    'System Configuration': Sliders,
    'Audit Logs': ScrollText,
    Settings,
    'My Tasks': FilePlus2,
    'My History': FileText,
    'Help & Support': HelpCircle,
}

const adminDisplayLabels: Record<string, string> = {
    Overview: 'Dashboard',
    Team: 'Users & Roles',
    'Policies & Knowledge': 'Policies & Rules',
    'Report Viewer': 'Reports',
}

const managerDisplayLabels: Record<string, string> = {
    Team: 'Users & Roles',
}

const reviewerDisplayLabels: Record<string, string> = {
    'Report Viewer': 'Reports',
}

const fieldSupervisorLabels: Record<string, string> = {
    'My Dashboard': 'Dashboard',
    'My Tasks': 'My Tasks',
    Inspections: 'My Inspections',
    Upload: 'Upload & Capture',
    'My History': 'Inspection History',
    'Policies & Knowledge': 'Guidelines',
    'Intelligence Chat': 'Intelligence Chat',
    'Help & Support': 'Help & Support',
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

function AdminConstructionIllustration() {
    return (
        <svg
            viewBox="0 0 220 92"
            className="mx-auto h-20 w-full select-none opacity-45"
            aria-hidden="true"
        >
            {/* Horizon buildings */}
            <rect x="14" y="54" width="16" height="36" rx="2" fill="#4f64a8" fillOpacity="0.4" />
            <rect x="34" y="42" width="20" height="48" rx="2" fill="#4f64a8" fillOpacity="0.5" />
            <rect x="60" y="60" width="22" height="30" rx="2" fill="#4f64a8" fillOpacity="0.35" />
            <rect x="166" y="48" width="18" height="42" rx="2" fill="#4f64a8" fillOpacity="0.45" />
            <rect x="188" y="58" width="18" height="32" rx="2" fill="#4f64a8" fillOpacity="0.35" />
            {/* Tower crane */}
            <rect x="122" y="18" width="6" height="72" fill="#6d82c7" fillOpacity="0.65" />
            <rect x="74" y="20" width="94" height="5" rx="2" fill="#8196db" fillOpacity="0.7" />
            <line x1="125" y1="10" x2="86" y2="22" stroke="#8196db" strokeOpacity="0.6" strokeWidth="1.5" />
            <line x1="125" y1="10" x2="156" y2="22" stroke="#8196db" strokeOpacity="0.6" strokeWidth="1.5" />
            <line x1="150" y1="25" x2="150" y2="48" stroke="#9eb0eb" strokeOpacity="0.6" strokeWidth="1.5" />
            <rect x="145" y="48" width="10" height="8" rx="1.5" fill="#9eb0eb" fillOpacity="0.55" />
        </svg>
    )
}

function ReviewerInspectorIllustration() {
    return (
        <svg
            viewBox="0 0 180 120"
            className="mx-auto h-28 w-40 select-none opacity-85"
            aria-hidden="true"
        >
            <circle cx="88" cy="72" r="46" fill="#f97316" fillOpacity="0.08" />
            <path d="M110 74 L144 65 L148 98 L114 108 Z" fill="#1e2948" stroke="#fb923c" strokeWidth="1.8" />
            <path d="M115 78 L139 72 L142 94 L118 100 Z" fill="#fdba74" fillOpacity="0.22" />
            <path d="M44 120 C46 90, 58 78, 80 78 C102 78, 114 90, 118 120 Z" fill="#2c3a67" />
            <path d="M60 80 L76 80 L78 120 L54 120 Z" fill="#c25926" fillOpacity="0.85" />
            <path d="M90 80 L104 82 L108 120 L86 120 Z" fill="#c25926" fillOpacity="0.85" />
            <circle cx="80" cy="48" r="16" fill="#b77952" />
            <path d="M60 44 C61 28, 99 28, 100 44 Z" fill="#ea580c" />
            <rect x="57" y="42" width="46" height="5" rx="2.5" fill="#fb923c" />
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
    const isAdmin = currentUser.role === 'admin'
    const isReviewer = currentUser.role === 'reviewer'
    const isManager = currentUser.role === 'manager'
    const isFieldSupervisor = currentUser.role === 'employee'
    const roleLabel = isFieldSupervisor ? 'Field Supervisor' : roleConfig.name || currentUser.role

    const renderNavButton = (item: string) => {
        const Icon =
            iconMap[item as keyof typeof iconMap] ??
            LayoutDashboard
        const displayLabel = isFieldSupervisor
            ? (fieldSupervisorLabels[item] ?? item)
            : isAdmin
              ? (adminDisplayLabels[item] ?? item)
              : isReviewer
                ? (reviewerDisplayLabels[item] ?? item)
                : isManager
                  ? (managerDisplayLabels[item] ?? item)
                  : item
        const active = activePage === item
        const isChat = item === 'Intelligence Chat'

        const activeButtonClass = isAdmin
            ? 'bg-gradient-to-r from-indigo-500 via-violet-500 to-purple-500 text-white shadow-md shadow-indigo-950/50 font-semibold'
            : isReviewer
              ? 'bg-gradient-to-r from-orange-500 to-amber-600 text-white shadow-md shadow-orange-950/40 font-semibold'
              : isManager
                ? 'bg-gradient-to-r from-blue-600 to-blue-500 text-white shadow-md shadow-blue-950/50 font-semibold'
                : 'bg-gradient-to-r from-emerald-500 to-green-500 text-white shadow-md shadow-emerald-950/40 font-semibold'

        const inactiveButtonClass = isAdmin || isReviewer
            ? 'text-indigo-100/80 hover:bg-white/10 hover:text-white'
            : isManager
              ? 'text-sky-100/85 hover:bg-white/10 hover:text-white'
              : 'text-emerald-100/80 hover:bg-white/10 hover:text-white'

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
                    active ? activeButtonClass : inactiveButtonClass
                } ${collapsed ? 'lg:justify-center lg:px-2' : ''}`}
            >
                <span className="flex min-w-0 items-center gap-3">
                    <Icon size={18} className="shrink-0" />
                    <span className={`truncate ${collapsed ? 'lg:hidden' : ''}`}>
                        {displayLabel}
                    </span>
                </span>

                {isChat && !collapsed && (
                    <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                            active
                                ? 'bg-white/20 text-white'
                                : isManager
                                  ? 'border border-blue-400/35 bg-blue-400/20 text-sky-100'
                                  : 'border border-emerald-400/30 bg-emerald-400/20 text-emerald-200'
                        }`}
                    >
                        <Sparkles size={10} />
                        AI
                    </span>
                )}
            </button>
        )
    }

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
                className={`fixed inset-y-0 left-0 z-50 flex h-full shrink-0 w-64 flex-col border-r text-emerald-50 transition-all duration-200 lg:static lg:z-auto ${
                    isAdmin || isReviewer
                        ? 'border-indigo-950/70 bg-gradient-to-b from-[#172245] via-[#121a36] to-[#0c1329] text-indigo-50'
                        : isManager
                          ? 'border-[#10274d] bg-gradient-to-b from-[#132c56] via-[#0e2347] to-[#091834] text-sky-50'
                          : 'border-emerald-950/60 bg-gradient-to-b from-[#0b3b2e] via-[#083025] to-[#052119]'
                } ${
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
                            {isFieldSupervisor || isAdmin || isReviewer || isManager ? <HardHat size={22} /> : <Activity size={21} />}
                        </div>

                        <div className={collapsed ? 'lg:hidden' : ''}>
                            <h1 className="whitespace-nowrap text-lg font-bold tracking-tight text-white">
                                SiteSense
                            </h1>
                            <p className={`whitespace-nowrap text-[10px] font-medium tracking-wide ${isAdmin || isReviewer ? 'text-indigo-200/75' : isManager ? 'text-sky-200/80' : 'text-emerald-200/75'}`}>
                                Operations Intelligence
                            </p>
                        </div>
                    </div>

                    <button
                        onClick={onMobileClose}
                        className={`rounded-lg p-2 hover:bg-white/10 lg:hidden ${isManager ? 'text-sky-200' : 'text-emerald-200'}`}
                        aria-label="Close sidebar"
                    >
                        <X size={19} />
                    </button>

                    <button
                        onClick={onToggle}
                        className={`hidden rounded-lg p-2 hover:bg-white/10 hover:text-white lg:block ${
                            isManager ? 'text-sky-200/80' : 'text-emerald-200/80'
                        } ${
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
                        className={`mt-2 hidden self-center rounded-lg p-2 hover:bg-white/10 lg:block ${isManager ? 'text-sky-200' : 'text-emerald-200'}`}
                        aria-label="Expand sidebar"
                        title="Expand sidebar"
                    >
                        <PanelLeftOpen size={18} />
                    </button>
                )}

                {/* Role Pill Badge */}
                {!collapsed && (
                    <div className="px-4 pt-4">
                        <div
                            className={`flex items-center gap-2.5 rounded-full border px-4 py-2 text-sm font-semibold capitalize text-white shadow-inner ${
                                isAdmin
                                    ? 'border-indigo-400/35 bg-gradient-to-r from-indigo-700/75 to-violet-700/60'
                                    : isReviewer
                                      ? 'border-amber-500/40 bg-gradient-to-r from-[#92431f] to-[#743419]'
                                      : isManager
                                        ? 'border-blue-400/35 bg-gradient-to-r from-[#1d458a] to-[#16356d]'
                                        : 'border-emerald-400/25 bg-gradient-to-r from-emerald-800/80 to-emerald-700/60'
                            }`}
                        >
                            {isFieldSupervisor || isAdmin || isReviewer || isManager ? (
                                <HardHat size={17} className="shrink-0 text-amber-400" />
                            ) : (
                                <ShieldCheck size={17} className="shrink-0 text-emerald-300" />
                            )}
                            <span className="truncate">{roleLabel}</span>
                        </div>
                    </div>
                )}

                {/* Navigation Links (flat ungrouped list for all users) */}
                <nav className="flex-1 overflow-y-auto px-3 py-4">
                    <div className="space-y-1.5">
                        {roleConfig.navigation.map(renderNavButton)}
                    </div>
                </nav>

                {/* Field Worker, Admin Skyline, Manager Construction, or Reviewer Illustration */}
                {isFieldSupervisor && !collapsed && (
                    <div className="px-4 pt-2">
                        <FieldWorkerIllustration />
                    </div>
                )}
                {(isAdmin || isManager) && !collapsed && (
                    <div className="px-3 pt-1">
                        <AdminConstructionIllustration />
                    </div>
                )}
                {isReviewer && !collapsed && (
                    <div className="px-4 pt-1">
                        <ReviewerInspectorIllustration />
                    </div>
                )}

                {/* User Footer */}
                <div className="border-t border-white/10 p-4">
                    <div
                        className={`flex items-center gap-3 ${
                            collapsed ? 'lg:justify-center' : ''
                        }`}
                    >
                        <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-bold text-white shadow ${isAdmin ? 'bg-indigo-500' : isReviewer ? 'bg-orange-500' : isManager ? 'bg-blue-600' : 'bg-emerald-500'}`}>
                            {getInitials(currentUser.name)}
                        </div>

                        <div className={`min-w-0 ${collapsed ? 'lg:hidden' : ''}`}>
                            <p className="truncate text-sm font-semibold text-white">
                                {currentUser.name}
                            </p>
                            <p className={`text-xs capitalize ${isAdmin || isReviewer ? 'text-indigo-200/75' : isManager ? 'text-sky-200/80' : 'text-emerald-200/75'}`}>
                                {roleLabel}
                            </p>
                        </div>
                    </div>
                </div>
            </aside>
        </>
    )
}
