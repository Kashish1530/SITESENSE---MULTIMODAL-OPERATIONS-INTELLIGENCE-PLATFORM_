import { useEffect, useMemo, useState } from 'react'
import { RefreshCw, Search } from 'lucide-react'
import {
  getAdminAuditLogsApi,
  getStoredAccessToken,
  type BackendAuditLogEntry,
} from '../../api/client'
import { formatStandardDateTime } from '../../data/platformSettings'
import { useUiState } from '../../contexts/UiStateContext'
import ScreenState from '../common/ScreenState'

export default function AdminAuditLogs() {
  const [logs, setLogs] = useState<BackendAuditLogEntry[]>([])
  const [total, setTotal] = useState(0)
  const [entityFilter, setEntityFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [expandedDetailIds, setExpandedDetailIds] = useState<Set<string>>(new Set())
  const [loading, setLoading] = useState(false)

  const fetchLogs = async (entityType?: string) => {
    if (!getStoredAccessToken()) {
      setLogs([])
      setTotal(0)
      return
    }
    setLoading(true)
    try {
      const res = await getAdminAuditLogsApi({
        limit: 50,
        entity_type: entityType && entityType !== 'all' ? entityType : undefined,
      })
      setLogs(res.items)
      setTotal(res.total)
    } catch {
      setLogs([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchLogs(entityFilter)
    const onAuthSynced = () => {
      fetchLogs(entityFilter)
    }
    window.addEventListener('sitesense-auth-synced', onAuthSynced)
    return () => window.removeEventListener('sitesense-auth-synced', onAuthSynced)
  }, [entityFilter])

  const filteredLogs = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return logs
    return logs.filter(
      (entry) =>
        entry.action.toLowerCase().includes(q) ||
        entry.entity_type.toLowerCase().includes(q) ||
        (entry.user_name || '').toLowerCase().includes(q) ||
        JSON.stringify(entry.details || {}).toLowerCase().includes(q),
    )
  }, [logs, search])

  const { mode: uiStateMode, resetMode } = useUiState()

  if (uiStateMode !== 'normal') {
    return (
      <div className="space-y-6 pb-8">
        <ScreenState
          kind={uiStateMode}
          title={
            uiStateMode === 'loading'
              ? 'Loading audit logs...'
              : uiStateMode === 'empty'
                ? 'No audit logs recorded yet'
                : uiStateMode === 'no_results'
                  ? 'No audit logs match your filters'
                  : uiStateMode === 'service_unavailable'
                    ? 'Audit log service unavailable'
                    : 'Audit log permission denied'
          }
          description={
            uiStateMode === 'loading'
              ? 'Querying recorded audit activity.'
              : uiStateMode === 'empty'
                ? 'Audit activity will appear here once actions are recorded.'
                : uiStateMode === 'no_results'
                  ? 'Try broadening the entity filter or search text.'
                  : uiStateMode === 'service_unavailable'
                    ? 'Unable to reach the audit log service. Please retry.'
                    : 'Your role does not have permission to view audit logs.'
          }
          actionLabel={
            uiStateMode === 'no_results'
              ? 'Show all items'
              : uiStateMode === 'service_unavailable'
                ? 'Retry'
                : 'Return to live view'
          }
          onAction={() => {
            if (uiStateMode === 'no_results') {
              setEntityFilter('all')
              setSearch('')
            }
            resetMode()
            if (uiStateMode === 'service_unavailable') void fetchLogs(entityFilter)
          }}
        />
      </div>
    )
  }

  // Below lg the table rows restyle into stacked cards (see classes below).
  const mobileLabel =
    'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

  return (
    <div className="space-y-6 pb-8">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xs font-medium text-slate-500">
          {total} entries recorded
        </span>
        <button
          type="button"
          onClick={() => fetchLogs(entityFilter)}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh Logs
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-indigo-100/80 bg-white p-4 shadow-xs">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by action, user, entity, or detail..."
            className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pr-3 pl-9 text-sm text-slate-800 outline-none focus:border-indigo-500"
          />
        </div>
        <select
          value={entityFilter}
          onChange={(e) => setEntityFilter(e.target.value)}
          className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-medium text-slate-700 outline-none focus:border-indigo-500"
        >
          <option value="all">All entity types</option>
          <option value="company">Companies</option>
          <option value="company_request">Company Requests</option>
          <option value="company_invitation">Company Invitations</option>
          <option value="super_admin">Super Admins</option>
          <option value="platform_settings">Platform Settings</option>
          <option value="organization_settings">Organization Settings</option>
          <option value="authentication">Platform Auth</option>
          <option value="user">Users</option>
          <option value="site">Sites</option>
          <option value="policy">Policies</option>
          <option value="media">Media</option>
          <option value="finding">Findings</option>
          <option value="ticket">Tickets</option>
          <option value="agent_run">Agent Runs</option>
          <option value="rule">Rules</option>
        </select>
      </div>

      <div className="overflow-hidden rounded-2xl border border-indigo-100/80 bg-white shadow-xs max-lg:border-0 max-lg:bg-transparent max-lg:shadow-none">
        {filteredLogs.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            {getStoredAccessToken()
              ? 'No audit log entries match the current filters.'
              : 'Sign in with a live backend session to inspect PostgreSQL audit trail entries.'}
          </div>
        ) : (
          <div className="overflow-x-auto max-lg:overflow-x-visible">
            <table className="w-full text-left text-sm max-lg:block">
              <thead className="border-b border-slate-100 bg-slate-50 text-xs font-semibold text-slate-500 max-lg:hidden">
                <tr>
                  <th className="px-6 py-3">Timestamp</th>
                  <th className="px-4 py-3">Action</th>
                  <th className="px-4 py-3">Entity</th>
                  <th className="px-4 py-3">Actor</th>
                  <th className="px-6 py-3">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                {filteredLogs.map((entry) => (
                  <tr
                    key={entry.id}
                    className="hover:bg-slate-50/70 max-lg:block max-lg:rounded-2xl max-lg:border max-lg:border-slate-200 max-lg:bg-white max-lg:p-4 max-lg:shadow-sm"
                  >
                    <td
                      data-label="Timestamp"
                      className={`whitespace-nowrap px-6 py-3 text-xs text-slate-500 max-lg:block max-lg:whitespace-normal max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                    >
                      {formatStandardDateTime(entry.created_at)}
                    </td>
                    <td
                      data-label="Action"
                      className={`px-4 py-3 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                    >
                      <span className="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700">
                        {entry.action}
                      </span>
                    </td>
                    <td
                      data-label="Entity"
                      className={`px-4 py-3 text-xs font-medium text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                    >
                      {entry.entity_type}
                    </td>
                    <td
                      data-label="Actor"
                      className={`px-4 py-3 text-xs text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                    >
                      {entry.user_name || entry.user_id || 'System'}
                    </td>
                    <td
                      data-label="Details"
                      className={`max-w-xs px-6 py-3 font-mono text-xs text-slate-500 max-lg:block max-lg:max-w-none max-lg:px-0 max-lg:py-1 ${mobileLabel}`}
                    >
                      {entry.details ? (
                        (() => {
                          const detailsText = JSON.stringify(entry.details)
                          const isExpanded = expandedDetailIds.has(entry.id)
                          const isExpandable = detailsText.length > 80
                          return (
                            <>
                              <span className={isExpanded ? 'break-all whitespace-normal' : 'line-clamp-2 break-all'}>
                                {detailsText}
                              </span>
                              {isExpandable && (
                                <button
                                  type="button"
                                  aria-expanded={isExpanded}
                                  onClick={() =>
                                    setExpandedDetailIds(previous => {
                                      const next = new Set(previous)
                                      if (next.has(entry.id)) next.delete(entry.id)
                                      else next.add(entry.id)
                                      return next
                                    })
                                  }
                                  className="mt-1 block text-[11px] font-semibold text-indigo-600 hover:text-indigo-800 hover:underline"
                                >
                                  {isExpanded ? 'Show less' : 'Read more'}
                                </button>
                              )}
                            </>
                          )
                        })()
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
