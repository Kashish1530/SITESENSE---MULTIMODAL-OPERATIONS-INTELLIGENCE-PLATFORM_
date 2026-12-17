import { useEffect, useRef, useState } from 'react'
import { Crown, LogOut, Menu } from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformPage } from './platformNavigation'
import OriginPopover from '../common/OriginPopover'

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
    .filter(Boolean)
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
  const [profileOpen, setProfileOpen] = useState(false)
  const profileBoxRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setProfileOpen(false)
      }
    }
    const handleClickOutside = (e: MouseEvent) => {
      if (profileBoxRef.current && !profileBoxRef.current.contains(e.target as Node)) {
        setProfileOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    document.addEventListener('mousedown', handleClickOutside)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('mousedown', handleClickOutside)
    }
  }, [])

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
        <div ref={profileBoxRef} className="relative">
          <button
            type="button"
            onClick={() => setProfileOpen(open => !open)}
            className="flex h-9 w-9 items-center justify-center rounded-full p-0.5 transition hover:ring-2 hover:ring-indigo-200"
            aria-expanded={profileOpen}
            aria-label="Open account menu"
            title={admin.name}
          >
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-600 text-xs font-bold text-white shadow-xs">
              {getInitials(admin.name)}
            </div>
          </button>

          <OriginPopover
            open={profileOpen}
            anchorRef={profileBoxRef}
            className="w-64 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl"
          >
              <div className="border-b border-slate-100 px-3 py-3">
                <p className="truncate text-sm font-semibold text-slate-800">
                  {admin.name}
                </p>
                <p className="mt-1 truncate text-xs text-slate-500">
                  {admin.email}
                </p>
                <p className="mt-1 text-xs font-medium text-indigo-600">
                  Super Admin
                </p>
              </div>

              <button
                type="button"
                onClick={() => {
                  setProfileOpen(false)
                  onLogout()
                }}
                className="mt-1 flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm font-medium text-red-600 hover:bg-red-50"
              >
                <LogOut size={17} />
                Sign out
              </button>
          </OriginPopover>
        </div>
      </div>
    </header>
  )
}
