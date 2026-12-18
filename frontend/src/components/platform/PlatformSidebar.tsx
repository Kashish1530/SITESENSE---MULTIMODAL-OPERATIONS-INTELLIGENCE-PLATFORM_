import {
  Building2,
  ClipboardList,
  HardHat,
  KeyRound,
  Settings2,
  LayoutDashboard,
  ShieldCheck,
  X,
} from 'lucide-react'
import { useRef } from 'react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import { PLATFORM_PAGES, type PlatformPage } from './platformNavigation'
import SlidingNavPill from '../layout/SlidingNavPill'

type PlatformSidebarProps = {
  admin: PlatformAdmin
  platformName: string
  activePage: PlatformPage
  mobileOpen: boolean
  onNavigate: (page: PlatformPage) => void
  onMobileClose: () => void
}

const pageIcons = {
  Dashboard: LayoutDashboard,
  Companies: Building2,
  'Company Requests': ClipboardList,
  'Password Resets': KeyRound,
  'Super Admin Management': ShieldCheck,
  'Platform Settings': Settings2,
}

// Display-only rename; the page identifier stays 'Password Resets'.
const pageLabels: Record<string, string> = {
  'Password Resets': 'Password request',
}

function PlatformSkylineIllustration() {
  return (
    <svg
      viewBox="0 0 220 92"
      className="mx-auto h-20 w-full select-none opacity-45"
      aria-hidden="true"
    >
      <rect x="14" y="54" width="16" height="36" rx="2" fill="#4f64a8" fillOpacity="0.4" />
      <rect x="34" y="42" width="20" height="48" rx="2" fill="#4f64a8" fillOpacity="0.5" />
      <rect x="60" y="60" width="22" height="30" rx="2" fill="#4f64a8" fillOpacity="0.35" />
      <rect x="166" y="48" width="18" height="42" rx="2" fill="#4f64a8" fillOpacity="0.45" />
      <rect x="188" y="58" width="18" height="32" rx="2" fill="#4f64a8" fillOpacity="0.35" />
      <rect x="122" y="18" width="6" height="72" fill="#6d82c7" fillOpacity="0.65" />
      <rect x="74" y="20" width="94" height="5" rx="2" fill="#8196db" fillOpacity="0.7" />
      <line x1="125" y1="10" x2="86" y2="22" stroke="#8196db" strokeOpacity="0.6" strokeWidth="1.5" />
      <line x1="125" y1="10" x2="156" y2="22" stroke="#8196db" strokeOpacity="0.6" strokeWidth="1.5" />
      <line x1="150" y1="25" x2="150" y2="48" stroke="#9eb0eb" strokeOpacity="0.6" strokeWidth="1.5" />
      <rect x="145" y="48" width="10" height="8" rx="1.5" fill="#9eb0eb" fillOpacity="0.55" />
    </svg>
  )
}

export default function PlatformSidebar({
  platformName,
  activePage,
  mobileOpen,
  onNavigate,
  onMobileClose,
}: PlatformSidebarProps) {
  const navListRef = useRef<HTMLDivElement>(null)

  return (
    <>
      {mobileOpen && (
        <button
          type="button"
          aria-label="Close platform navigation"
          className="fixed inset-0 z-40 bg-slate-950/50 lg:hidden"
          onClick={onMobileClose}
        />
      )}
      <aside
        aria-label="Platform sidebar"
        className={`fixed inset-y-0 left-0 z-50 flex h-full w-64 shrink-0 flex-col border-r border-indigo-950/70 bg-gradient-to-b from-[#172245] via-[#121a36] to-[#0c1329] text-indigo-50 transition-transform duration-200 lg:static lg:z-auto lg:translate-x-0 ${mobileOpen ? 'translate-x-0' : '-translate-x-full'}`}
      >
        <div className="flex h-[72px] items-center justify-between border-b border-white/10 px-5">
          <div className="flex items-center gap-3 overflow-hidden">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-400/15 text-amber-400 ring-1 ring-amber-400/30">
              <HardHat size={22} />
            </div>
            <div className="min-w-0">
              <p className="truncate text-lg font-bold tracking-tight text-white">{platformName}</p>
              <p className="truncate text-[10px] font-medium tracking-wide text-indigo-200/75">Operations Intelligence</p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close platform sidebar"
            className="rounded-lg p-2 text-indigo-200 hover:bg-white/10 lg:hidden"
            onClick={onMobileClose}
          >
            <X size={19} />
          </button>
        </div>

        <div className="px-4 pt-4">
          <div className="flex items-center gap-2.5 rounded-full border border-indigo-400/35 bg-gradient-to-r from-indigo-700/75 to-violet-700/60 px-4 py-2 text-sm font-semibold text-white shadow-inner">
            <ShieldCheck size={17} className="shrink-0 text-amber-400" />
            <span className="truncate">Super Admin</span>
          </div>
        </div>

        <nav aria-label="Platform navigation" className="flex-1 overflow-y-auto px-3 py-4">
          <div className="relative space-y-1.5" ref={navListRef}>
            <SlidingNavPill
              listRef={navListRef}
              activeKey={activePage}
              className="bg-gradient-to-r from-indigo-600 to-violet-600 shadow-md shadow-indigo-950/50"
              bleedLeft={12}
              bleedRight={12}
              testId="platform-sidebar-active-pill"
            />
            {PLATFORM_PAGES.map(page => {
              const Icon = pageIcons[page]
              const active = activePage === page
              return (
                <button
                  key={page}
                  type="button"
                  data-nav-key={page}
                  aria-current={active ? 'page' : undefined}
                  onClick={() => {
                    onNavigate(page)
                    onMobileClose()
                  }}
                  className={`relative z-10 flex w-full items-center gap-3 rounded-full px-3.5 py-2.5 text-left text-sm font-medium transition-colors ${
                    active
                      ? 'font-semibold text-white'
                      : 'text-indigo-100/80 hover:bg-white/10 hover:text-white'
                  }`}
                >
                  <Icon size={18} className="shrink-0" />
                  <span className="truncate">{pageLabels[page] ?? page}</span>
                </button>
              )
            })}
          </div>
        </nav>

        <div className="px-3 pt-1">
          <PlatformSkylineIllustration />
        </div>

      </aside>
    </>
  )
}
