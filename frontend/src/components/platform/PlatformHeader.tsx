import { useCallback, useEffect, useRef, useState } from 'react'
import { Bell, CheckCheck, ChevronRight, Crown, LogOut, Menu } from 'lucide-react'
import {
  getNotificationsApi,
  getStoredAccessToken,
  markAllNotificationsReadApi,
  markNotificationReadApi,
  type BackendNotification,
} from '../../api/client'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformPage } from './platformNavigation'
import OriginPopover from '../common/OriginPopover'

type PlatformHeaderProps = {
  admin: PlatformAdmin
  platformName: string
  activePage: PlatformPage
  mobileOpen: boolean
  isSynced?: boolean
  onNavigate?: (page: PlatformPage) => void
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

function formatNotifTime(iso: string | null): string {
  if (!iso) return ''
  try {
    const dt = new Date(iso)
    const diffMs = Date.now() - dt.getTime()
    const mins = Math.floor(diffMs / 60000)
    if (mins < 1) return 'Just now'
    if (mins < 60) return `${mins}m ago`
    const hrs = Math.floor(mins / 60)
    if (hrs < 24) return `${hrs}h ago`
    return dt.toLocaleDateString()
  } catch {
    return ''
  }
}

export default function PlatformHeader({
  admin,
  platformName,
  activePage,
  mobileOpen,
  isSynced = false,
  onNavigate,
  onLogout,
  onMobileMenuToggle,
}: PlatformHeaderProps) {
  const [profileOpen, setProfileOpen] = useState(false)
  const [notificationsOpen, setNotificationsOpen] = useState(false)
  const [notifications, setNotifications] = useState<BackendNotification[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [loadingNotifications, setLoadingNotifications] = useState(false)
  const profileBoxRef = useRef<HTMLDivElement | null>(null)
  const notifBoxRef = useRef<HTMLDivElement | null>(null)

  const loadNotifications = useCallback(async () => {
    if (!isSynced || !getStoredAccessToken()) return
    setLoadingNotifications(true)
    try {
      const res = await getNotificationsApi(25, true)
      setNotifications(res.items || [])
      setUnreadCount(res.unread_count || 0)
    } catch {
      // ignore transient network errors
    } finally {
      setLoadingNotifications(false)
    }
  }, [isSynced])

  useEffect(() => {
    if (!isSynced || !getStoredAccessToken()) return
    void loadNotifications()
    const id = window.setInterval(() => {
      void loadNotifications()
    }, 30000)
    return () => window.clearInterval(id)
  }, [isSynced, loadNotifications])

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setProfileOpen(false)
        setNotificationsOpen(false)
      }
    }
    const handleClickOutside = (e: MouseEvent) => {
      if (profileBoxRef.current && !profileBoxRef.current.contains(e.target as Node)) {
        setProfileOpen(false)
      }
      if (notifBoxRef.current && !notifBoxRef.current.contains(e.target as Node)) {
        setNotificationsOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    document.addEventListener('mousedown', handleClickOutside)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('mousedown', handleClickOutside)
    }
  }, [])

  function getNotificationTarget(n: BackendNotification): PlatformPage {
    const typeLow = (n.notification_type || '').toLowerCase()
    if (typeLow === 'password_reset_request') {
      return 'Password Resets'
    }
    return 'Company Requests'
  }

  async function handleNotificationClick(n: BackendNotification) {
    setNotifications(prev => prev.filter(item => item.id !== n.id))
    if (!n.is_read) {
      setUnreadCount(prev => Math.max(0, prev - 1))
      if (isSynced && getStoredAccessToken()) {
        void markNotificationReadApi(n.id).catch(() => {})
      }
    }
    setNotificationsOpen(false)
    const target = getNotificationTarget(n)
    onNavigate?.(target)
  }

  async function handleMarkAllRead() {
    setNotifications([])
    setUnreadCount(0)
    if (isSynced && getStoredAccessToken()) {
      try {
        await markAllNotificationsReadApi()
      } catch {
        // ignore
      }
    }
  }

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
        <div ref={notifBoxRef} className="relative">
          <button
            type="button"
            onClick={() => {
              const nextOpen = !notificationsOpen
              setProfileOpen(false)
              setNotificationsOpen(nextOpen)
              if (nextOpen) {
                void loadNotifications()
              }
            }}
            className="relative flex h-9 w-9 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-indigo-600"
            aria-label="Open notifications"
            aria-expanded={notificationsOpen}
          >
            <Bell size={18} />
            {unreadCount > 0 && (
              <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white">
                {unreadCount > 99 ? '99+' : unreadCount}
              </span>
            )}
          </button>

          {notificationsOpen && (
            <div className="absolute right-0 top-full z-50 mt-2 w-80 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl sm:w-96">
              <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-bold uppercase tracking-wider text-slate-700">
                    Notifications
                  </span>
                  {unreadCount > 0 && (
                    <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-red-600">
                      {unreadCount} new
                    </span>
                  )}
                </div>
                {notifications.length > 0 && (
                  <button
                    type="button"
                    onClick={() => void handleMarkAllRead()}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600 hover:text-emerald-700"
                  >
                    <CheckCheck size={14} />
                    Mark all read
                  </button>
                )}
              </div>

              <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
                {loadingNotifications && notifications.length === 0 ? (
                  <div className="px-4 py-8 text-center text-xs text-slate-500">
                    Loading notifications...
                  </div>
                ) : notifications.length === 0 ? (
                  <div className="px-4 py-8 text-center text-xs text-slate-500">
                    No unread notifications.
                  </div>
                ) : (
                  notifications.map(n => {
                    const targetPage = getNotificationTarget(n)
                    return (
                      <button
                        key={n.id}
                        type="button"
                        onClick={() => void handleNotificationClick(n)}
                        className="flex w-full items-start justify-between gap-3 px-4 py-3 text-left transition hover:bg-slate-50"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <p className="truncate text-sm font-semibold text-slate-900">
                              {n.title}
                            </p>
                            {!n.is_read && (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
                            )}
                          </div>
                          <p className="mt-1 text-xs leading-relaxed text-slate-600">
                            {n.message}
                          </p>
                          <div className="mt-1.5 flex items-center justify-between text-[11px] text-slate-400">
                            <span>
                              {(n.notification_type || 'alert').replace(/_/g, ' ')} · Open {targetPage}
                            </span>
                            <span>{formatNotifTime(n.created_at)}</span>
                          </div>
                        </div>
                        <ChevronRight size={15} className="mt-1 shrink-0 text-slate-400" />
                      </button>
                    )
                  })
                )}
              </div>
            </div>
          )}
        </div>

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
