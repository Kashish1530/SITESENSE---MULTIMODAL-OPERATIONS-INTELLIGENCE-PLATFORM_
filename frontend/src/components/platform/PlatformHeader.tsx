import { Crown, LogOut, Menu } from 'lucide-react'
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

function getInitials(name: string) {
  return name
    .split(' ')
    .map(part => part[0])
    .join('')
    .slice(0, 2)
    .toUpperCase()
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
    <header className="sticky top-0 z-30 flex h-[72px] shrink-0 items-center justify-between border-b border-slate-200/80 bg-white/95 px-4 backdrop-blur sm:px-6 lg:px-8">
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
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
          <Crown size={19} />
        </div>
        <div className="min-w-0">
          <h1 className="truncate text-lg font-bold tracking-tight text-slate-900">{activePage}</h1>
          <p className="truncate text-xs font-medium text-slate-500">{platformName} · Platform Administration</p>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="hidden items-center gap-2.5 rounded-xl border border-slate-200/80 bg-white px-2.5 py-1.5 shadow-xs sm:flex">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-600 text-xs font-bold text-white">
            {getInitials(admin.name)}
          </div>
          <div className="text-left">
            <p className="text-sm font-semibold text-slate-800 leading-tight">{admin.name}</p>
            <p className="text-[11px] font-medium text-slate-500 leading-tight">Super Admin</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-200/80 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-xs transition hover:bg-slate-50"
        >
          <LogOut size={16} />
          <span>Platform Logout</span>
        </button>
      </div>
    </header>
  )
}
