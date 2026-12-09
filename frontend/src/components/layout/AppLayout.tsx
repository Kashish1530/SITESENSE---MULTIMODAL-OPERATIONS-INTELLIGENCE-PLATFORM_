
import { useState } from 'react'
import { AlertTriangle, Eye, RotateCcw, X } from 'lucide-react'
import Sidebar from './Sidebar'
import Header from './Header'
import type { DemoUser } from '../../data/users'
import { UI_STATE_LABELS, useUiState } from '../../contexts/UiStateContext'

type AppLayoutProps = {
    children: React.ReactNode
    activePage: string
    onNavigate: (page: string) => void
    currentUser: DemoUser
    actualUser: DemoUser
    isPreviewMode: boolean
    onExitPreview: () => void
    onLogout: () => void
}

export default function AppLayout({
    children,
    activePage,
    onNavigate,
    currentUser,
    actualUser,
    isPreviewMode,
    onExitPreview,
    onLogout,
}: AppLayoutProps) {
    const [collapsed, setCollapsed] = useState(false)
    const [mobileOpen, setMobileOpen] = useState(false)
    const isAdmin = currentUser.role === 'admin'
    const isReviewer = currentUser.role === 'reviewer'
    const isManager = currentUser.role === 'manager'
    const isFieldSupervisor = currentUser.role === 'employee'
    const { mode: uiStateMode, resetMode } = useUiState()

    return (
        <div className={`relative h-screen overflow-hidden lg:flex ${isAdmin ? 'bg-[#f4f6fc]' : isReviewer ? 'bg-[#fdf9f4]' : isManager ? 'bg-[#eef4fc]' : 'bg-[#f4f7f6]'}`}>
            {/* Subtle Ambient Operations Mesh */}
            <div className={`pointer-events-none fixed -top-40 -right-40 h-96 w-96 rounded-full blur-3xl ${isAdmin ? 'bg-indigo-500/10' : isReviewer ? 'bg-orange-400/10' : isManager ? 'bg-blue-500/12' : 'bg-emerald-500/8'}`} />
            <div className={`pointer-events-none fixed top-1/2 -left-40 h-96 w-96 rounded-full blur-3xl ${isAdmin ? 'bg-violet-500/10' : isReviewer ? 'bg-amber-400/10' : isManager ? 'bg-sky-400/12' : 'bg-teal-500/8'}`} />

            <Sidebar
                collapsed={collapsed}
                onToggle={() => setCollapsed(!collapsed)}
                mobileOpen={mobileOpen}
                onMobileClose={() => setMobileOpen(false)}
                activePage={activePage}
                onNavigate={onNavigate}
                currentUser={currentUser}
            />

            <div className="relative z-10 flex h-screen min-w-0 flex-1 flex-col overflow-hidden">
                {uiStateMode !== 'normal' && (
                    <div
                        role="status"
                        className="shrink-0 flex flex-wrap items-center justify-between gap-3 border-b border-indigo-200 bg-indigo-50 px-4 py-2 sm:px-6"
                    >
                        <div className="flex items-center gap-2 text-xs text-indigo-900">
                            <AlertTriangle size={15} className="text-indigo-700" />
                            <span>
                                Non-happy state preview active:{' '}
                                <strong>{UI_STATE_LABELS[uiStateMode]}</strong>
                            </span>
                        </div>
                        <button
                            type="button"
                            onClick={resetMode}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-white px-2.5 py-1 text-xs font-semibold text-indigo-900 transition hover:bg-indigo-100"
                        >
                            <RotateCcw size={13} />
                            Return to live view
                        </button>
                    </div>
                )}

                {isPreviewMode && (
                    <div className="shrink-0 flex flex-wrap items-center justify-between gap-3 border-b border-amber-200 bg-amber-50 px-4 py-3 sm:px-6">
                        <div className="flex items-center gap-3">
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
                                <Eye size={18} />
                            </div>
                            <div>
                                <p className="text-sm font-semibold text-amber-900">
                                    Preview Mode
                                </p>
                                <p className="text-xs text-amber-800">
                                    Viewing {currentUser.name} ({currentUser.role}) as {actualUser.name}
                                </p>
                            </div>
                        </div>

                        <button
                            type="button"
                            onClick={onExitPreview}
                            className="inline-flex items-center gap-2 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm font-semibold text-amber-900 transition hover:bg-amber-100"
                        >
                            <X size={15} />
                            Exit Preview
                        </button>
                    </div>
                )}

                <Header
                    onMenuClick={() => setMobileOpen(true)}
                    activePage={activePage}
                    currentUser={currentUser}
                    onLogout={onLogout}
                    onNavigate={onNavigate}
                />

                <main className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8">
                    <div className="mx-auto w-full max-w-[1600px] space-y-5">
                        {/* Operational Telemetry Header */}
                        {!isFieldSupervisor && activePage !== 'Intelligence Chat' && (
                            <div className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-white/90 px-4 py-2.5 shadow-xs backdrop-blur-md ${isAdmin ? 'border-indigo-200/80' : isReviewer ? 'border-amber-200/80' : isManager ? 'border-[#d6e2f5]' : 'border-emerald-200/80'}`}>
                                <div className="flex items-center gap-2.5">
                                    <span className="relative flex h-2.5 w-2.5">
                                        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                                        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500"></span>
                                    </span>
                                    <span className="text-[11px] font-bold tracking-wider text-slate-800 uppercase">
                                        SYSTEM TELEMETRY: ONLINE
                                    </span>
                                    <span className="text-slate-300">|</span>
                                    <span className="hidden text-xs text-slate-500 sm:inline">
                                        Multimodal AI Vision &amp; pgvector Policy Engine Active
                                    </span>
                                </div>
                                <div className="flex items-center gap-2.5 font-mono text-[11px] text-slate-600">
                                    <span className="flex items-center gap-1.5 rounded-md border border-sky-200/70 bg-sky-50 px-2 py-0.5 text-sky-700">
                                        <span className="h-1.5 w-1.5 rounded-full bg-sky-500"></span>
                                        4 Sensor Nodes
                                    </span>
                                    <span className="flex items-center gap-1.5 rounded-md border border-teal-200/70 bg-teal-50 px-2 py-0.5 text-teal-700">
                                        <span className="h-1.5 w-1.5 rounded-full bg-teal-500"></span>
                                        RAG Grounded
                                    </span>
                                    <span className="flex items-center gap-1.5 rounded-md border border-emerald-200/70 bg-emerald-50 px-2 py-0.5 text-emerald-700">
                                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500"></span>
                                        99.4% Compliance
                                    </span>
                                </div>
                            </div>
                        )}

                        {children}
                    </div>
                </main>
            </div>
        </div>
    )
}
