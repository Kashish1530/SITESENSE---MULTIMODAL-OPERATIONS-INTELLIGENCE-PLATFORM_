import { LogOut, Menu } from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformPage } from './platformNavigation'

type PlatformHeaderProps = {
  admin: PlatformAdmin
  platformName: string
  activePage: PlatformPage
  mobileOpen: boolean
  onLogout: () => void
  onMobileMenuToggle: () => void
}

export default function PlatformHeader({
  admin,
  platformName,
  activePage,
  mobileOpen,
  onLogout,
  onMobileMenuToggle,
}: PlatformHeaderProps) {
  return (
    <header className="sticky top-0 z-30 flex h-[72px] shrink-0 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-6 lg:px-8">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
          aria-label="Open platform navigation"
          aria-expanded={mobileOpen}
          onClick={onMobileMenuToggle}
        >
          <Menu size={21} />
        </button>
        <div className="min-w-0">
          <p className="text-xs font-semibold text-blue-600">{platformName}</p>
          <h1 className="truncate text-lg font-semibold text-slate-900">{activePage}</h1>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <div className="hidden text-right sm:block">
          <p className="text-sm font-semibold text-slate-800">{admin.name}</p>
          <p className="text-xs text-slate-500">Super Admin</p>
        </div>
        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
        >
          <LogOut size={16} />
          <span>Platform Logout</span>
        </button>
      </div>
    </header>
  )
}
