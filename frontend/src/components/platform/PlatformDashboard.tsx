import { Activity, Building2, CircleOff, Clock3 } from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformCompany } from '../../data/platformCompanies'
import { countOutstandingCompanyRequests, type PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import { formatPlatformAuditAction, sortPlatformAuditEventsNewestFirst, type PlatformAuditEvent } from '../../data/platformAuditLogs'
import { formatPlatformDateTime, type PlatformDashboardDensity, type PlatformDateFormat } from '../../data/platformSettings'

type PlatformDashboardProps = {
  admin: PlatformAdmin
  companies: PlatformCompany[]
  requests: PlatformCompanyRequest[]
  auditEvents: PlatformAuditEvent[]
  dateFormat: PlatformDateFormat
  density: PlatformDashboardDensity
  isSynced?: boolean
}

const iconTones = {
  blue: 'bg-blue-50 text-blue-600',
  emerald: 'bg-emerald-50 text-emerald-600',
  slate: 'bg-slate-100 text-slate-600',
  amber: 'bg-amber-50 text-amber-600',
}

export default function PlatformDashboard({ admin, companies, requests, auditEvents, dateFormat, density, isSynced = false }: PlatformDashboardProps) {
  const compact = density === 'Compact'
  const activeCompanies = companies.filter(company => company.status === 'Active').length
  const inactiveCompanies = companies.filter(company => company.status === 'Inactive').length
  const outstandingRequests = countOutstandingCompanyRequests(requests)
  const recentEvents = sortPlatformAuditEventsNewestFirst(auditEvents).slice(0, 5)
  const summaries = [
    { label: 'Total Companies', value: companies.length, Icon: Building2, tone: 'blue' },
    { label: 'Active Companies', value: activeCompanies, Icon: Activity, tone: 'emerald' },
    { label: 'Inactive Companies', value: inactiveCompanies, Icon: CircleOff, tone: 'slate' },
    { label: 'Pending Requests', value: outstandingRequests, Icon: Clock3, tone: 'amber' },
  ] as const

  return (
    <div className={compact ? 'space-y-4' : 'space-y-6'}>
      <section className={`rounded-2xl border border-blue-100 bg-gradient-to-br from-white to-blue-50/70 shadow-sm ${compact ? 'p-5 sm:p-6' : 'p-6 sm:p-8'}`}>
        <p className="text-sm font-semibold text-blue-600">Platform overview</p>
        <h2 className="mt-2 text-2xl font-bold tracking-tight text-slate-900">Welcome to your platform dashboard.</h2>
        <p className="mt-2 text-slate-600">Signed in as {admin.name}, Super Admin.</p>
      </section>

      <section aria-label="Company registry counts" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {summaries.map(({ label, value, Icon, tone }) => (
          <article key={label} className={`rounded-2xl border border-slate-200 bg-white shadow-sm ${compact ? 'p-3' : 'p-5'}`}>
            <div className="flex items-start justify-between gap-3">
              <p className="text-sm font-medium text-slate-500">{label}</p>
              <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${iconTones[tone]}`}>
                <Icon size={19} />
              </span>
            </div>
            <p className={`${compact ? 'mt-2' : 'mt-4'} text-3xl font-bold tracking-tight text-slate-900`}>{value}</p>
          </article>
        ))}
      </section>

      <section className={`rounded-2xl border border-slate-200 bg-white shadow-sm ${compact ? 'p-4' : 'p-6'}`}>
        <div className="flex items-center gap-2">
          <Activity size={18} className="text-blue-600" />
          <h2 className="text-base font-semibold text-slate-900">Recent activity</h2>
        </div>
        {recentEvents.length === 0 ? (
          <p className="mt-3 text-sm text-slate-600">No platform activity recorded yet. Successful actions will appear here.</p>
        ) : (
          <ol aria-label="Recent platform activity" className="mt-3 divide-y divide-slate-100">
            {recentEvents.map(event => (
              <li key={event.id} className="py-3 first:pt-0">
                <p className="text-sm font-medium text-slate-800">{formatPlatformAuditAction(event.action)} · {event.targetName}</p>
                <p className="mt-1 text-xs text-slate-500">{event.actor.name} · {formatPlatformDateTime(event.timestamp, dateFormat)}</p>
              </li>
            ))}
          </ol>
        )}
        <p className="mt-4 border-t border-slate-100 pt-4 text-xs font-medium text-slate-500">
          {isSynced
            ? 'Synced with PostgreSQL audit_logs and mirrored to the Company Admin portal.'
            : 'Demo-only activity for this app session; events reset on reload.'}
        </p>
      </section>
      <p className="text-xs text-slate-500">
        {isSynced
          ? 'Company totals, requests, and platform settings reflect live PostgreSQL database records.'
          : 'Company totals and outstanding requests reflect the in-memory demo registries only; they are not live backend data.'}
      </p>
    </div>
  )
}
