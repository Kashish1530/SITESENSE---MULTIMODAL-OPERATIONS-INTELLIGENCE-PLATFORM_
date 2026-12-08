import {
  Building2,
  ClipboardList,
  ScrollText,
  Settings2,
  LayoutDashboard,
  ShieldCheck,
  X,
} from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import { PLATFORM_PAGES, type PlatformPage } from './platformNavigation'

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
  'Super Admin Management': ShieldCheck,
  'Audit Logs': ScrollText,
  'Platform Settings': Settings2,
}

export default function PlatformSidebar({
  admin,
  platformName,
  activePage,
  mobileOpen,
  onNavigate,
  onMobileClose,
}: PlatformSidebarProps) {
  return (
    <>
      {mobileOpen && (
        <button
          type="button"
          aria-label="Close platform navigation"
          className="fixed inset-0 z-40 bg-slate-950/40 lg:hidden"
          onClick={onMobileClose}
        />
      )}
      <aside
        aria-label="Platform sidebar"
        className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-slate-200 bg-white transition-transform duration-200 lg:static lg:z-auto lg:translate-x-0 ${mobileOpen ? 'translate-x-0' : '-translate-x-full'}`}
      >
        <div className="flex h-[72px] items-center justify-between border-b border-slate-100 px-5">
          <div>
            <p className="font-bold tracking-tight text-slate-900">{platformName}</p>
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-600">Platform Administration</p>
          </div>
          <button
            type="button"
            aria-label="Close platform sidebar"
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 lg:hidden"
            onClick={onMobileClose}
          >
            <X size={19} />
          </button>
        </div>

        <nav aria-label="Platform navigation" className="flex-1 space-y-1 overflow-y-auto px-3 py-6">
          {PLATFORM_PAGES.map(page => {
            const Icon = pageIcons[page]
            const active = activePage === page
            return (
              <button
                key={page}
                type="button"
                aria-current={active ? 'page' : undefined}
                onClick={() => {
                  onNavigate(page)
                  onMobileClose()
                }}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors ${active ? 'bg-blue-50 text-blue-700' : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'}`}
              >
                <Icon size={19} className="shrink-0" />
                {page}
              </button>
            )
          })}
        </nav>

        <div className="border-t border-slate-100 p-4">
          <p className="text-sm font-semibold text-slate-800">{admin.name}</p>
          <p className="mt-0.5 text-xs text-slate-500">Super Admin</p>
        </div>
      </aside>
    </>
  )
}
