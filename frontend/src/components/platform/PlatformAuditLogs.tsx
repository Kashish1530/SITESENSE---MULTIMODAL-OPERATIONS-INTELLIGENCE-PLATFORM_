import { useMemo, useState } from 'react'
import {
  formatPlatformAuditAction,
  formatPlatformAuditCategory,
  PLATFORM_AUDIT_CATEGORIES,
  sortPlatformAuditEventsNewestFirst,
  type PlatformAuditCategory,
  type PlatformAuditEvent,
} from '../../data/platformAuditLogs'
import { formatPlatformDateTime, type PlatformDateFormat } from '../../data/platformSettings'

type PlatformAuditLogsProps = { events: PlatformAuditEvent[]; dateFormat?: PlatformDateFormat; isSynced?: boolean }
type CategoryFilter = 'all' | PlatformAuditCategory

export default function PlatformAuditLogs({ events, dateFormat = 'YYYY-MM-DD', isSynced = false }: PlatformAuditLogsProps) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<CategoryFilter>('all')
  const [action, setAction] = useState('all')
  const sortedEvents = useMemo(() => sortPlatformAuditEventsNewestFirst(events), [events])
  const actions = useMemo(() => [...new Set(sortedEvents.map(event => event.action))].sort(), [sortedEvents])
  const visibleEvents = useMemo(() => {
    const normalized = query.trim().toLowerCase()
    return sortedEvents.filter(event => {
      const matchesCategory = category === 'all' || event.category === category
      const matchesAction = action === 'all' || event.action === action
      const searchable = [event.actor.name, event.actor.email, event.action, formatPlatformAuditAction(event.action), event.targetType, event.targetName, event.targetId]
      const matchesQuery = !normalized || searchable.some(value => value.toLowerCase().includes(normalized))
      return matchesCategory && matchesAction && matchesQuery
    })
  }, [action, category, query, sortedEvents])

  return (
    <section className="space-y-5" aria-labelledby="platform-audit-heading">
      <header>
        <p className="text-sm font-semibold text-blue-600">Platform Administration</p>
        <h2 id="platform-audit-heading" className="mt-1 text-2xl font-bold tracking-tight text-slate-900">Audit Logs</h2>
        <p className="mt-1 text-sm text-slate-600">Review platform actions recorded during this app session.</p>
      </header>
      <aside className={`rounded-xl border px-4 py-3 text-sm ${isSynced ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-amber-200 bg-amber-50 text-sm text-amber-900'}`}>
        {isSynced
          ? 'Synced with PostgreSQL audit_logs. Every Super Admin action persists across reloads and is visible on the Company Admin Audit Logs page.'
          : 'Demo-only audit events are held in memory and reset when the app is reloaded.'}
      </aside>
      <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:flex-row">
        <label className="flex-1">
          <span className="sr-only">Search audit logs by actor, action, or target</span>
          <input aria-label="Search audit logs" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search actor, action, or target" className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
        </label>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-600">
          Category
          <select aria-label="Filter audit logs by category" value={category} onChange={event => setCategory(event.target.value as CategoryFilter)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-slate-800">
            <option value="all">All categories</option>
            {PLATFORM_AUDIT_CATEGORIES.map(item => <option key={item} value={item}>{formatPlatformAuditCategory(item)}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm font-medium text-slate-600">
          Action
          <select aria-label="Filter audit logs by action" value={action} onChange={event => setAction(event.target.value)} className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-slate-800">
            <option value="all">All actions</option>
            {actions.map(item => <option key={item} value={item}>{formatPlatformAuditAction(item)}</option>)}
          </select>
        </label>
      </div>
      {visibleEvents.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center">
          <h3 className="font-semibold text-slate-900">{events.length === 0 ? 'No audit events yet' : 'No matching audit events'}</h3>
          <p className="mt-2 text-sm text-slate-500">{events.length === 0 ? 'Successful platform actions will appear here.' : 'Try changing the search or filters.'}</p>
        </div>
      ) : (
        <ol aria-label="Platform audit events, newest first" className="space-y-3">
          {visibleEvents.map(event => (
            <li key={event.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-start">
                <div>
                  <p className="font-semibold text-slate-900">{formatPlatformAuditAction(event.action)}</p>
                  <p className="mt-1 text-sm text-slate-600">{formatPlatformAuditCategory(event.category)} · {event.targetType}: {event.targetName} ({event.targetId})</p>
                </div>
                <time dateTime={event.timestamp} className="shrink-0 text-xs text-slate-500">{formatPlatformDateTime(event.timestamp, dateFormat)}</time>
              </div>
              <p className="mt-3 text-sm text-slate-700">Actor: {event.actor.name} · {event.actor.email}</p>
              {Object.keys(event.details).length > 0 && (
                <dl className="mt-3 grid gap-x-6 gap-y-1 border-t border-slate-100 pt-3 text-sm sm:grid-cols-2">
                  {Object.entries(event.details).map(([key, value]) => (
                    <div key={key} className="flex gap-2"><dt className="font-medium capitalize text-slate-500">{key.replace(/([A-Z])/g, ' $1').replace(/_/g, ' ')}</dt><dd className="break-words text-slate-700">{String(value ?? '—')}</dd></div>
                  ))}
                </dl>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
