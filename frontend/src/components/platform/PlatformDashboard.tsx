import { Activity, Building2, CircleOff, ClipboardList, Clock3, Plus, ScrollText, Settings2, ShieldCheck } from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformCompany } from '../../data/platformCompanies'
import { countOutstandingCompanyRequests, type PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import { formatPlatformAuditAction, sortPlatformAuditEventsNewestFirst, type PlatformAuditEvent } from '../../data/platformAuditLogs'
import { formatPlatformDateTime, type PlatformDashboardDensity, type PlatformDateFormat } from '../../data/platformSettings'
import type { PlatformPage } from './platformNavigation'

type PlatformDashboardProps = {
  admin: PlatformAdmin
  companies: PlatformCompany[]
  requests: PlatformCompanyRequest[]
  auditEvents: PlatformAuditEvent[]
  dateFormat: PlatformDateFormat
  density: PlatformDashboardDensity
  onNavigate?: (page: PlatformPage) => void
}

const iconTones = {
  indigo: 'bg-indigo-100/90 text-indigo-600',
  emerald: 'bg-emerald-100/90 text-emerald-600',
  slate: 'bg-slate-100 text-slate-600',
  amber: 'bg-amber-100/90 text-amber-600',
}

export default function PlatformDashboard({ admin, companies, requests, auditEvents, dateFormat, density, onNavigate }: PlatformDashboardProps) {
  const compact = density === 'Compact'
  const activeCompanies = companies.filter(company => company.status === 'Active').length
  const inactiveCompanies = companies.filter(company => company.status === 'Inactive').length
  const outstandingRequests = countOutstandingCompanyRequests(requests)
  const recentEvents = sortPlatformAuditEventsNewestFirst(auditEvents).slice(0, 5)
  const summaries = [
    { label: 'Total Companies', value: companies.length, Icon: Building2, tone: 'indigo' },
    { label: 'Active Companies', value: activeCompanies, Icon: Activity, tone: 'emerald' },
    { label: 'Inactive Companies', value: inactiveCompanies, Icon: CircleOff, tone: 'slate' },
    { label: 'Pending Requests', value: outstandingRequests, Icon: Clock3, tone: 'amber' },
  ] as const

  const quickActions: Array<{ label: string; Icon: typeof Plus; page: PlatformPage }> = [
    { label: 'Manage Companies', Icon: Plus, page: 'Companies' },
    { label: 'Company Requests', Icon: ClipboardList, page: 'Company Requests' },
    { label: 'Super Admins', Icon: ShieldCheck, page: 'Super Admin Management' },
    { label: 'View Audit Logs', Icon: ScrollText, page: 'Audit Logs' },
    { label: 'Platform Settings', Icon: Settings2, page: 'Platform Settings' },
  ]

  return (
    <div className={compact ? 'space-y-4' : 'space-y-6'}>
      <section className={`rounded-2xl border border-indigo-100/80 bg-gradient-to-r from-white via-indigo-50/40 to-violet-50/50 shadow-sm ${compact ? 'p-5 sm:p-6' : 'p-6 sm:p-7'}`}>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">Platform Overview</p>
            <h2 className="mt-1.5 text-2xl font-bold tracking-tight text-slate-900">Welcome to your platform dashboard.</h2>
            <p className="mt-1 text-sm text-slate-600">Signed in as {admin.name}, Super Admin.</p>
          </div>
          {onNavigate && (
            <button
              type="button"
              onClick={() => onNavigate('Companies')}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700"
            >
              <Plus size={16} />
              Manage Companies
            </button>
          )}
        </div>
      </section>

      <section aria-label="Company registry counts" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {summaries.map(({ label, value, Icon, tone }) => (
          <article key={label} className={`rounded-2xl border border-slate-200/80 bg-white shadow-sm transition hover:border-indigo-200/80 ${compact ? 'p-4' : 'p-5'}`}>
            <div className="flex items-center gap-3.5">
              <span className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ${iconTones[tone]}`}>
                <Icon size={20} />
              </span>
              <div className="min-w-0">
                <p className="text-2xl font-bold tracking-tight text-slate-900">{value}</p>
                <p className="truncate text-xs font-medium text-slate-500">{label}</p>
              </div>
            </div>
          </article>
        ))}
      </section>

      <div className="grid gap-5 lg:grid-cols-12">
        <section className={`rounded-2xl border border-slate-200/80 bg-white shadow-sm lg:col-span-7 ${compact ? 'p-4' : 'p-6'}`}>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity size={18} className="text-indigo-600" />
              <h2 className="text-base font-bold text-slate-900">Recent activity</h2>
            </div>
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate('Audit Logs')}
                className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
              >
                View all logs
              </button>
            )}
          </div>
          {recentEvents.length === 0 ? (
            <p className="mt-4 text-sm text-slate-600">No platform activity recorded yet. Successful actions will appear here.</p>
          ) : (
            <ol aria-label="Recent platform activity" className="mt-4 divide-y divide-slate-100">
              {recentEvents.map(event => (
                <li key={event.id} className="flex items-start gap-3 py-3 first:pt-0">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                    <ShieldCheck size={15} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-slate-800">{formatPlatformAuditAction(event.action)} · {event.targetName}</p>
                    <p className="mt-0.5 text-xs text-slate-500">{event.actor.name} · {formatPlatformDateTime(event.timestamp, dateFormat)}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
          <p className="mt-4 border-t border-slate-100 pt-3 text-xs font-medium text-slate-500">Platform audit activity stored in PostgreSQL.</p>
        </section>

        <section className={`rounded-2xl border border-slate-200/80 bg-white shadow-sm lg:col-span-5 ${compact ? 'p-4' : 'p-6'}`}>
          <h2 className="text-base font-bold text-slate-900">Quick Actions</h2>
          <p className="mt-0.5 text-xs text-slate-500">Jump directly to platform administration modules</p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
            {quickActions.map(({ label, Icon, page }) => (
              <button
                key={label}
                type="button"
                onClick={() => onNavigate?.(page)}
                className="flex items-center gap-2.5 rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-3 text-left text-sm font-semibold text-slate-700 transition hover:border-indigo-200 hover:bg-indigo-50/60 hover:text-indigo-700"
              >
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white text-indigo-600 shadow-2xs ring-1 ring-slate-200/70">
                  <Icon size={15} />
                </span>
                <span className="truncate">{label}</span>
              </button>
            ))}
          </div>
        </section>
      </div>

      <p className="text-xs text-slate-500">Company totals and onboarding requests reflect live PostgreSQL records.</p>
    </div>
  )
}
