
import { useState } from 'react'
import { AlertTriangle, Eye, RotateCcw, X } from 'lucide-react'
import Sidebar from './Sidebar'
import Header from './Header'
import type { DemoUser } from '../../data/users'
import { UI_STATE_LABELS, useUiState } from '../../contexts/UiStateContext'
import { useRubberBandScroll } from '../../hooks/useRubberBandScroll'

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
    const { mode: uiStateMode, resetMode } = useUiState()
    const rubberBand = useRubberBandScroll()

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
                                    Viewing {currentUser.name} ({currentUser.role}
                                    {currentUser.companyName?.trim() ? ` @ ${currentUser.companyName.trim()}` : ''}) as {actualUser.name}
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
                    // Remount on identity/preview switch so no notification
                    // state fetched under the previous identity can linger.
                    key={`${currentUser.id}:${isPreviewMode ? 'preview' : 'live'}`}
                    onMenuClick={() => setMobileOpen(true)}
                    activePage={activePage}
                    currentUser={currentUser}
                    onLogout={onLogout}
                    onNavigate={onNavigate}
                    isPreview={isPreviewMode}
                />

                <main
                    ref={rubberBand.scrollRef}
                    className={`flex-1 overscroll-contain ${
                        activePage === 'Intelligence Chat'
                            ? 'flex min-h-0 flex-col overflow-hidden p-0'
                            : activePage === 'Team' || activePage === 'Policies & Knowledge'
                              ? 'flex min-h-0 flex-col overflow-hidden p-4 sm:p-6 lg:p-8 max-lg:overflow-y-auto'
                              : 'overflow-y-auto p-4 sm:p-6 lg:p-8'
                    }`}
                >
                    <div
                        style={activePage === 'Intelligence Chat' ? undefined : rubberBand.style}
                        className={`${activePage === 'Intelligence Chat' ? '' : `${rubberBand.className} `}w-full ${
                            activePage === 'Intelligence Chat'
                                ? 'flex min-h-0 flex-1 flex-col'
                                : activePage === 'Team' || activePage === 'Policies & Knowledge'
                                  ? 'mx-auto flex min-h-0 flex-1 max-w-[1600px] flex-col max-lg:flex-none'
                                  : 'mx-auto max-w-[1600px] space-y-5'
                        }`}
                    >
                        {children}
                    </div>
                </main>
            </div>
        </div>
    )
}
