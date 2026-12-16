import { useEffect, useState } from 'react'
import { Building2, CheckCircle2, Database, Layers, RefreshCw, ShieldCheck } from 'lucide-react'
import {
  getAdminCompaniesApi,
  getHealthApi,
  getModulesApi,
  getRulesApi,
  getStoredAccessToken,
  type BackendAdminCompany,
  type BackendHealthStatus,
  type BackendModuleInfo,
} from '../../api/client'

type AdminSystemConfigProps = {
  onNavigate?: (page: string) => void
}

export default function AdminSystemConfig({ onNavigate }: AdminSystemConfigProps) {
  const [rules, setRules] = useState<any[]>([])
  const [modules, setModules] = useState<BackendModuleInfo[]>([])
  const [health, setHealth] = useState<BackendHealthStatus | null>(null)
  const [companies, setCompanies] = useState<BackendAdminCompany[]>([])
  const [loading, setLoading] = useState(false)

  const loadData = async () => {
    setLoading(true)
    try {
      const hasToken = Boolean(getStoredAccessToken())
      const [hlth, mods, ruleList, companyList] = await Promise.all([
        getHealthApi().catch(() => null),
        getModulesApi().catch(() => null),
        hasToken ? getRulesApi().catch(() => []) : Promise.resolve([]),
        hasToken ? getAdminCompaniesApi().catch(() => []) : Promise.resolve([]),
      ])
      if (hlth) setHealth(hlth)
      if (mods?.modules) setModules(mods.modules)
      if (Array.isArray(ruleList)) setRules(ruleList)
      if (Array.isArray(companyList)) setCompanies(companyList)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
    const onAuthSynced = () => {
      void loadData()
    }
    window.addEventListener('sitesense-auth-synced', onAuthSynced)
    return () => window.removeEventListener('sitesense-auth-synced', onAuthSynced)
  }, [])

  return (
    <div className="space-y-6 pb-8">
      <div className="flex justify-end">
        <button
          type="button"
          onClick={loadData}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh Diagnostics
        </button>
      </div>

      {/* Infrastructure Summary */}
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-2xl border border-indigo-100/80 bg-white p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500">
            <Database className="h-4 w-4 text-indigo-600" />
            Database Connection
          </div>
          <p className="mt-2 text-lg font-bold text-slate-900">
            {health?.database?.connected ? 'PostgreSQL Connected' : 'Demo / Offline Mode'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {health?.database?.latency_ms != null
              ? `Latency: ${Math.round(health.database.latency_ms)} ms`
              : 'Live telemetry unavailable without running backend'}
          </p>
        </div>

        <div className="rounded-2xl border border-indigo-100/80 bg-white p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500">
            <ShieldCheck className="h-4 w-4 text-violet-600" />
            Environment &amp; Version
          </div>
          <p className="mt-2 text-lg font-bold capitalize text-slate-900">
            {health ? `${health.environment} · v${health.version}` : 'Development · v1.0.0'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            FastAPI + SQLAlchemy + Alembic
          </p>
        </div>

        <div className="rounded-2xl border border-indigo-100/80 bg-white p-5 shadow-xs">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500">
            <Layers className="h-4 w-4 text-emerald-600" />
            Configured Rules
          </div>
          <p className="mt-2 text-lg font-bold text-slate-900">
            {rules.length} Active Safety Rules
          </p>
          <button
            type="button"
            onClick={() => onNavigate?.('Sites & Zones')}
            className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
          >
            Manage site zones &rarr;
          </button>
        </div>
      </div>

      {/* Rules Table */}
      <div className="rounded-2xl border border-indigo-100/80 bg-white shadow-xs overflow-hidden">
        <div className="border-b border-slate-100 px-6 py-4">
          <h3 className="text-base font-bold text-slate-900">Compliance &amp; Zone Rules</h3>
          <p className="text-xs text-slate-500">
            Automated spatial and PPE compliance checks evaluated during media analysis
          </p>
        </div>
        {rules.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No custom database rules loaded yet. Rules evaluate default PPE, hazard, and spatial zone constraints.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-100 bg-slate-50 text-xs font-semibold text-slate-500">
                <tr>
                  <th className="px-6 py-3">Rule</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Severity</th>
                  <th className="px-6 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rules.map((r: any, idx) => (
                  <tr key={r.id || idx} className="hover:bg-slate-50/70">
                    <td className="px-6 py-3 font-semibold text-slate-800">
                      {r.name || r.rule_name || 'Compliance Rule'}
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {r.rule_type || 'ppe_check'}
                    </td>
                    <td className="px-4 py-3 capitalize text-slate-600">
                      {r.severity || 'high'}
                    </td>
                    <td className="px-6 py-3">
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                        <CheckCircle2 className="h-3 w-3" />
                        {r.is_active === false ? 'Paused' : 'Active'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Registered Companies synced from Super Admin */}
      {companies.length > 0 && (
        <div className="overflow-hidden rounded-2xl border border-indigo-100/80 bg-white shadow-xs">
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <div className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-indigo-600" />
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  Registered Companies (Synced from Super Admin)
                </h3>
                <p className="text-xs text-slate-500">
                  Live company registry status and contact details synchronized from PostgreSQL
                </p>
              </div>
            </div>
            <span className="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700">
              {companies.length} Total
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-100 bg-slate-50 text-xs font-semibold text-slate-500">
                <tr>
                  <th className="px-6 py-3">Company</th>
                  <th className="px-4 py-3">Code</th>
                  <th className="px-4 py-3">Primary Contact</th>
                  <th className="px-4 py-3">Sites</th>
                  <th className="px-6 py-3">Location</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {companies.map((company) => (
                  <tr key={company.id} className="hover:bg-slate-50/70">
                    <td className="px-6 py-3 font-semibold text-slate-900">
                      {company.serial_no != null ? (
                        <span className="mr-2 font-mono text-xs text-slate-400">
                          #{String(company.serial_no).padStart(3, '0')}
                        </span>
                      ) : null}
                      {company.name}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">{company.code}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      <span className="font-medium text-slate-800">{company.contact_person || '—'}</span>
                      {company.contact_email ? ` · ${company.contact_email}` : ''}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {company.active_site_count}/{company.site_count} active
                    </td>
                    <td className="px-6 py-3 text-xs text-slate-600">
                      {[company.city, company.state, company.country, company.pincode]
                        .filter(Boolean)
                        .join(', ') || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Platform Module Readiness */}
      {modules.length > 0 && (
        <div className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <h3 className="mb-4 text-base font-bold text-slate-900">
            Platform Module Readiness (M1–M8)
          </h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {modules.map((mod) => (
              <div
                key={mod.code}
                className="rounded-xl border border-slate-200/80 bg-slate-50/60 p-4"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-indigo-600">{mod.code}</span>
                  <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
                    {mod.status === 'operational' ? 'Operational' : 'Ready'}
                  </span>
                </div>
                <p className="mt-1.5 text-sm font-bold text-slate-900">{mod.name}</p>
                <p className="mt-1 text-xs text-slate-500">{mod.notes}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
