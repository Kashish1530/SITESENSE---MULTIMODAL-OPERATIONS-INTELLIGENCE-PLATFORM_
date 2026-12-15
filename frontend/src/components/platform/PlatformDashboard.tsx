import { Activity, Building2, Clock3, ShieldCheck } from 'lucide-react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformCompany } from '../../data/platformCompanies'
import { countOutstandingCompanyRequests, type PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import type { PlatformDashboardDensity } from '../../data/platformSettings'

type PlatformDashboardProps = {
  admin: PlatformAdmin
  companies: PlatformCompany[]
  requests: PlatformCompanyRequest[]
  density: PlatformDashboardDensity
  isSynced?: boolean
}

const iconTones = {
  blue: 'bg-blue-50 text-blue-600',
  emerald: 'bg-emerald-50 text-emerald-600',
  slate: 'bg-slate-100 text-slate-600',
  amber: 'bg-amber-50 text-amber-600',
}

export default function PlatformDashboard({ admin, companies, requests, density, isSynced = false }: PlatformDashboardProps) {
  const compact = density === 'Compact'
  const linkedAdminsCount = companies.filter(company => Boolean(company.userId)).length
  const totalSitesCount = companies.reduce((sum, company) => sum + (company.siteCount || 0), 0)
  const outstandingRequests = countOutstandingCompanyRequests(requests)
  const summaries = [
    { label: 'Total Companies', value: companies.length, Icon: Building2, tone: 'blue' },
    { label: 'Assigned Admins', value: linkedAdminsCount, Icon: ShieldCheck, tone: 'emerald' },
    { label: 'Total Sites', value: totalSitesCount, Icon: Activity, tone: 'slate' },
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

      <p className="text-xs text-slate-500">
        {isSynced
          ? 'Company totals, requests, and platform settings reflect live PostgreSQL database records.'
          : 'Company totals and outstanding requests reflect the in-memory demo registries only; they are not live backend data.'}
      </p>
    </div>
  )
}
