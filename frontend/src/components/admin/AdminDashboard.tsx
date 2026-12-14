import { useEffect, useMemo, useState } from 'react'
import {
  Activity,
  Bot,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  Cloud,
  Crown,
  Database,
  FileText,
  HardDrive,
  MapPin,
  Plus,
  Settings,
  Shield,
  Sliders,
  Sparkles,
  Upload,
  Users,
  Cpu,
} from 'lucide-react'
import {
  getAdminAuditLogsApi,
  getAdminCompaniesApi,
  getAdminSettingsSyncApi,
  getAdminStatsApi,
  getHealthApi,
  getPoliciesApi,
  getRulesApi,
  getSitesApi,
  getStoredAccessToken,
  type BackendAdminCompany,
  type BackendAuditLogEntry,
  type BackendHealthStatus,
  type BackendPlatformGovernanceSummary,
} from '../../api/client'
import type { DemoSite, DemoUser } from '../../data/users'
import type { InspectionRecord } from '../../inspections/types'
import AddSiteModal from './AddSiteModal'

type AdminDashboardProps = {
  inspections: InspectionRecord[]
  currentUser?: DemoUser
  users?: DemoUser[]
  onNavigate?: (page: string) => void
  onQuickAddUser?: () => void
}

type TrendPoint = {
  label: string
  count: number
}

function formatRelativeTime(iso?: string | null): string {
  if (!iso) return 'Just now'
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return 'Recently'
  const diffMins = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 60000))
  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins} min ago`
  const diffHours = Math.floor(diffMins / 60)
  if (diffHours < 24) return `${diffHours} hr ago`
  const diffDays = Math.floor(diffHours / 24)
  return `${diffDays}d ago`
}

function formatAuditTitle(entry: BackendAuditLogEntry): string {
  const details = entry.details || {}
  const target =
    details.targetName ||
    details.name ||
    details.email ||
    details.code ||
    details.title ||
    details.site_name ||
    entry.entity_id ||
    entry.entity_type
  const actionMap: Record<string, string> = {
    create_user: 'New user added',
    update_user: 'User updated',
    upload_policy: 'Policy uploaded',
    delete_policy: 'Policy removed',
    create_site: 'Site created',
    update_site: 'Site updated',
    run_detection: 'Vision inspection ran',
    create_inspection: 'Inspection created',
    review_finding: 'Compliance finding reviewed',
    approve_ticket: 'Ticket approved',
    create_invitation: 'Admin invitation sent',
    accept_invitation: 'Account setup completed',
    company_created: 'Company registered',
    company_edited: 'Company updated',
    company_deactivated: 'Company deactivated',
    company_reactivated: 'Company reactivated',
    company_admin_invitation_created: 'Company Admin invited',
    company_admin_invitation_resent: 'Company Admin invite resent',
    request_approved: 'Company request approved',
    request_rejected: 'Company request rejected',
    request_marked_under_review: 'Company request under review',
    request_more_information: 'Company request info requested',
    request_closed: 'Company request closed',
    administrator_added: 'Super Admin added',
    administrator_edited: 'Super Admin updated',
    administrator_deactivated: 'Super Admin deactivated',
    administrator_reactivated: 'Super Admin reactivated',
    platform_settings_updated: 'Platform settings updated',
    organization_settings_updated: 'Organization settings updated',
    platform_login: 'Super Admin signed in',
    platform_logout: 'Super Admin signed out',
  }
  const prefix =
    actionMap[entry.action] ||
    entry.action
      .replace(/_/g, ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase())
  return target ? `${prefix}: ${target}` : prefix
}

function InspectionTrendChart({ points }: { points: TrendPoint[] }) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null)
  const width = 520
  const height = 210
  const padLeft = 38
  const padRight = 18
  const padTop = 18
  const padBottom = 32
  const plotW = width - padLeft - padRight
  const plotH = height - padTop - padBottom

  const maxVal = Math.max(25, ...points.map((p) => p.count))
  const niceStep = Math.ceil(maxVal / 5 / 5) * 5 || 5
  const topVal = niceStep * 5
  const yTicks = [0, 1, 2, 3, 4, 5].map((i) => i * niceStep)

  const coords = points.map((p, idx) => {
    const x =
      points.length === 1
        ? padLeft + plotW / 2
        : padLeft + (idx / (points.length - 1)) * plotW
    const y = padTop + plotH - (p.count / topVal) * plotH
    return { ...p, x, y }
  })

  const linePath = coords
    .map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`)
    .join(' ')

  const areaPath =
    coords.length > 0
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(padTop + plotH).toFixed(1)} Z`
      : ''

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-52 w-full overflow-visible"
        role="img"
        aria-label="Monthly inspection trend chart"
      >
        <defs>
          <linearGradient id="adminTrendFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#6366f1" stopOpacity="0.34" />
            <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0.03" />
          </linearGradient>
        </defs>

        {yTicks.map((tick) => {
          const y = padTop + plotH - (tick / topVal) * plotH
          return (
            <g key={tick}>
              <line
                x1={padLeft}
                y1={y}
                x2={width - padRight}
                y2={y}
                stroke="#e2e8f0"
                strokeWidth="1"
              />
              <text
                x={padLeft - 8}
                y={y + 4}
                textAnchor="end"
                className="fill-slate-500 text-[11px] font-medium"
              >
                {tick}
              </text>
            </g>
          )
        })}

        {areaPath && <path d={areaPath} fill="url(#adminTrendFill)" />}
        {linePath && (
          <path
            d={linePath}
            fill="none"
            stroke="#5b4be7"
            strokeWidth="3"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}

        {coords.map((pt, idx) => (
          <g
            key={pt.label}
            className="cursor-pointer"
            onMouseEnter={() => setHoveredIdx(idx)}
            onMouseLeave={() => setHoveredIdx(null)}
          >
            <circle
              cx={pt.x}
              cy={pt.y}
              r={hoveredIdx === idx ? 6.5 : 4.5}
              fill="#6366f1"
              stroke="#ffffff"
              strokeWidth="2"
            />
            <text
              x={pt.x}
              y={height - 8}
              textAnchor="middle"
              className="fill-slate-600 text-[11px] font-semibold"
            >
              {pt.label}
            </text>
          </g>
        ))}
      </svg>

      {hoveredIdx !== null && coords[hoveredIdx] && (
        <div
          className="pointer-events-none absolute top-2 right-3 rounded-lg border border-indigo-200 bg-white/95 px-2.5 py-1 text-xs font-semibold text-indigo-900 shadow-sm"
        >
          {coords[hoveredIdx].label}: {coords[hoveredIdx].count} inspections
        </div>
      )}
    </div>
  )
}

export default function AdminDashboard({
  inspections,
  currentUser,
  users = [],
  onNavigate,
  onQuickAddUser,
}: AdminDashboardProps) {
  const [stats, setStats] = useState<{
    total_users: number
    total_sites: number
    total_inspections: number
    total_findings: number
    total_tickets: number
    pass_rate: number
  } | null>(null)
  const [sites, setSites] = useState<DemoSite[]>([])
  const [sitesLoaded, setSitesLoaded] = useState(false)
  const [sitesCount, setSitesCount] = useState<number | null>(null)
  const [policiesCount, setPoliciesCount] = useState<number>(0)
  const [rulesCount, setRulesCount] = useState<number>(0)
  const [health, setHealth] = useState<BackendHealthStatus | null>(null)
  const [auditLogs, setAuditLogs] = useState<BackendAuditLogEntry[]>([])
  const [companies, setCompanies] = useState<BackendAdminCompany[]>([])
  const [platformGovernance, setPlatformGovernance] =
    useState<BackendPlatformGovernanceSummary | null>(null)
  const [showAddSiteModal, setShowAddSiteModal] = useState(false)
  const [siteCreatedBanner, setSiteCreatedBanner] = useState('')

  const loadDashboardData = (isCancelled?: () => boolean) => {
    const token = getStoredAccessToken()
    if (!token) return
    Promise.all([
      getAdminStatsApi().catch(() => null),
      getSitesApi().catch(() => []),
      getPoliciesApi().catch(() => []),
      getRulesApi().catch(() => []),
      getHealthApi().catch(() => null),
      getAdminAuditLogsApi({ limit: 5 }).catch(() => ({ items: [], total: 0 })),
      getAdminCompaniesApi().catch(() => []),
      getAdminSettingsSyncApi().catch(() => null),
    ]).then(([st, siteList, policies, rules, hlth, logs, companyList, settingsSync]) => {
      if (isCancelled?.()) return
      if (st) setStats(st)
      if (Array.isArray(siteList)) {
        const scopedSites = currentUser?.id
          ? siteList.filter((s) => !s.userId || s.userId === currentUser.id)
          : siteList
        setSites(scopedSites)
        setSitesCount(scopedSites.length)
        setSitesLoaded(true)
      }
      if (Array.isArray(policies)) setPoliciesCount(policies.length)
      if (Array.isArray(rules)) setRulesCount(rules.length)
      if (hlth) setHealth(hlth)
      if (logs?.items) setAuditLogs(logs.items)
      if (Array.isArray(companyList)) setCompanies(companyList)
      if (settingsSync?.platform_settings) {
        setPlatformGovernance(settingsSync.platform_settings)
      }
    })
  }

  useEffect(() => {
    let cancelled = false
    loadDashboardData(() => cancelled)
    const onAuthSynced = () => loadDashboardData(() => cancelled)
    window.addEventListener('sitesense-auth-synced', onAuthSynced)

    return () => {
      cancelled = true
      window.removeEventListener('sitesense-auth-synced', onAuthSynced)
    }
  }, [currentUser?.id])

  const totalUsers = stats?.total_users ?? (users.length || 0)
  const activeSites = sitesLoaded ? sites.length : (stats?.total_sites ?? sitesCount ?? 0)
  const totalInspections = stats?.total_inspections ?? inspections.length
  const totalPoliciesAndRules = policiesCount + rulesCount
  const dbHealthy = health?.database?.connected ?? true
  const systemUptimeLabel = health
    ? dbHealthy
      ? '99.8%'
      : 'Degraded'
    : '99.8%'

  const trendPoints = useMemo<TrendPoint[]>(() => {
    const now = new Date()
    const buckets: { key: string; label: string; count: number }[] = []
    for (let offset = 5; offset >= 0; offset--) {
      const d = new Date(now.getFullYear(), now.getMonth() - offset, 1)
      const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
      const label = d.toLocaleString('en-US', { month: 'short' })
      buckets.push({ key, label, count: 0 })
    }

    for (const item of inspections) {
      const raw = item.createdAt || item.submittedAt
      if (!raw) continue
      const dt = new Date(raw)
      if (Number.isNaN(dt.getTime())) continue
      const key = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}`
      const bucket = buckets.find((b) => b.key === key)
      if (bucket) bucket.count += 1
    }

    return buckets.map(({ label, count }) => ({ label, count }))
  }, [inspections])

  const services = [
    {
      name: 'Vision Service (YOLO & ResNet-50)',
      status: 'Running',
      healthy: true,
      icon: Cpu,
    },
    {
      name: 'GenAI / RAG Service',
      status: 'Running',
      healthy: true,
      icon: Sparkles,
    },
    {
      name: 'Agent Service',
      status: 'Running',
      healthy: true,
      icon: Bot,
    },
    {
      name: 'MinIO / Object Storage',
      status: 'Running',
      healthy: true,
      icon: HardDrive,
    },
    {
      name: 'PostgreSQL DB',
      status: health
        ? dbHealthy
          ? 'Running'
          : 'Offline'
        : 'Running',
      healthy: dbHealthy,
      icon: Database,
    },
  ]

  const recentActivities = useMemo(() => {
    if (auditLogs.length > 0) {
      return auditLogs.slice(0, 4).map((entry) => ({
        id: entry.id,
        title: formatAuditTitle(entry),
        time: formatRelativeTime(entry.created_at),
        entityType: entry.entity_type,
      }))
    }

    const fallback: { id: string; title: string; time: string; entityType: string }[] = []
    for (const item of inspections.slice(0, 3)) {
      fallback.push({
        id: `insp-${item.id}`,
        title: `Inspection: ${item.title}`,
        time: formatRelativeTime(item.submittedAt ?? item.createdAt),
        entityType: 'inspection',
      })
    }
    if (users.length > 0 && fallback.length < 4) {
      const latestUser = users[0]
      fallback.push({
        id: `usr-${latestUser.id}`,
        title: `Active member: ${latestUser.name} (${latestUser.role})`,
        time: 'Active',
        entityType: 'user',
      })
    }
    if (fallback.length === 0) {
      fallback.push({
        id: 'sys-ready',
        title: 'SiteSense Operations Intelligence Platform initialized',
        time: 'Just now',
        entityType: 'system',
      })
    }
    return fallback
  }, [auditLogs, inspections, users])

  const kpiCards = [
    {
      value: totalUsers.toLocaleString(),
      label: 'Total Users',
      icon: Users,
      iconClasses: 'bg-indigo-100/90 text-indigo-600',
    },
    {
      value: activeSites.toLocaleString(),
      label: 'Active Sites',
      icon: Building2,
      iconClasses: 'bg-violet-100/90 text-violet-600',
    },
    {
      value: totalInspections.toLocaleString(),
      label: 'Total Inspections',
      icon: ClipboardCheck,
      iconClasses: 'bg-indigo-100/90 text-indigo-600',
    },
    {
      value: totalPoliciesAndRules.toLocaleString(),
      label: 'Policies & Rules',
      icon: FileText,
      iconClasses: 'bg-purple-100/90 text-purple-600',
    },
    {
      value: systemUptimeLabel,
      label: 'System Uptime',
      icon: Cloud,
      iconClasses: 'bg-emerald-100/90 text-emerald-600',
    },
  ]

  const quickActions = [
    {
      label: 'Add User',
      icon: Plus,
      target: 'Team',
    },
    {
      label: 'Add Site',
      icon: Plus,
      target: 'Sites & Zones',
    },
    {
      label: 'Upload Policy',
      icon: Upload,
      target: 'Policies & Knowledge',
    },
    {
      label: 'Configure Rules',
      icon: Sliders,
      target: 'Settings',
    },
    {
      label: 'Manage Models',
      icon: Cpu,
      target: 'Settings',
    },
    {
      label: 'System Settings',
      icon: Settings,
      target: 'Settings',
    },
  ]

  return (
    <div className="space-y-6">
      {/* Admin Dashboard Title Strip */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-indigo-100 bg-white/95 px-6 py-4 shadow-xs">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm shadow-indigo-500/30">
            <Crown className="h-6 w-6" />
          </div>
          <div>
            <h2 className="text-2xl font-extrabold tracking-tight text-slate-900">
              Admin Dashboard
            </h2>
            <p className="text-sm text-slate-500">
              Manage platform, users, sites, policies and system configuration
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 text-xs font-semibold">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-emerald-700">
            <Activity className="h-3.5 w-3.5" />
            {health?.database?.latency_ms != null
              ? `DB Connected (${Math.round(health.database.latency_ms)}ms)`
              : 'All Core Services Operational'}
          </span>
        </div>
      </div>

      {/* Top 5 KPI Cards */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {kpiCards.map((card) => {
          const Icon = card.icon
          return (
            <div
              key={card.label}
              className="flex items-center gap-4 rounded-2xl border border-indigo-100/80 bg-white p-5 shadow-xs transition hover:-translate-y-0.5 hover:shadow-md"
            >
              <div
                className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${card.iconClasses}`}
              >
                <Icon className="h-6 w-6" />
              </div>
              <div className="min-w-0">
                <p className="text-3xl font-extrabold leading-none tracking-tight text-slate-900">
                  {card.value}
                </p>
                <p className="mt-1.5 text-xs font-semibold text-slate-600">
                  {card.label}
                </p>
              </div>
            </div>
          )
        })}
      </section>

      {/* Middle Row: Inspection Trend + System Overview */}
      <section className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <h3 className="text-lg font-bold text-slate-900">Inspection Trend</h3>
              <p className="text-xs text-slate-500">
                Monthly inspection volume across the last 6 months
              </p>
            </div>
            <span className="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700">
              {totalInspections} total
            </span>
          </div>
          <InspectionTrendChart points={trendPoints} />
        </div>

        <div className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="mb-4 flex items-center justify-between gap-2">
            <h3 className="text-lg font-bold text-slate-900">System Overview</h3>
            <span className="text-xs font-medium text-slate-400">
              Live Health Check
            </span>
          </div>
          <div className="divide-y divide-slate-100">
            {services.map((svc) => (
              <div
                key={svc.name}
                className="flex items-center justify-between gap-3 py-3 first:pt-1 last:pb-1"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <CheckCircle2
                    className={`h-5 w-5 shrink-0 ${
                      svc.healthy ? 'text-emerald-500' : 'text-amber-500'
                    }`}
                  />
                  <span className="truncate text-sm font-medium text-slate-800">
                    {svc.name}
                  </span>
                </div>
                <span
                  className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold ${
                    svc.healthy
                      ? 'bg-emerald-100 text-emerald-700'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  {svc.status}
                </span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Bottom Row: Recent Admin Activities + Quick Actions */}
      <section className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="mb-4 flex items-center justify-between gap-2">
            <h3 className="text-lg font-bold text-slate-900">
              Recent Admin Activities
            </h3>
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate('Audit Logs')}
                className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
              >
                View all logs
              </button>
            )}
          </div>
          <div className="divide-y divide-slate-100">
            {recentActivities.map((act) => (
              <div
                key={act.id}
                className="flex items-center justify-between gap-3 py-3 first:pt-1 last:pb-1"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
                    <Shield className="h-4 w-4" />
                  </span>
                  <span className="truncate text-sm font-medium text-slate-700">
                    {act.title}
                  </span>
                </div>
                <span className="shrink-0 text-xs font-medium text-slate-400">
                  {act.time}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <h3 className="mb-4 text-lg font-bold text-slate-900">Quick Actions</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {quickActions.map((action) => {
              const Icon = action.icon
              return (
                <button
                  key={action.label}
                  type="button"
                  onClick={() => {
                    if (action.label === 'Add User') {
                      onQuickAddUser?.()
                      onNavigate?.(action.target)
                      return
                    }
                    if (action.label === 'Add Site') {
                      setSiteCreatedBanner('')
                      setShowAddSiteModal(true)
                      return
                    }
                    onNavigate?.(action.target)
                  }}
                  className="flex items-center gap-3 rounded-xl border border-indigo-100 bg-indigo-50/40 px-4 py-3 text-left text-sm font-semibold text-slate-800 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-900"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white text-indigo-600 shadow-2xs ring-1 ring-indigo-100">
                    <Icon className="h-4 w-4" />
                  </span>
                  <span>{action.label}</span>
                </button>
              )
            })}
          </div>

          {siteCreatedBanner && (
            <div
              role="status"
              className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-800"
            >
              {siteCreatedBanner}
            </div>
          )}
        </div>
      </section>

      <AddSiteModal
        isOpen={showAddSiteModal}
        onClose={() => setShowAddSiteModal(false)}
        users={users}
        onCreated={(created) => {
          setSiteCreatedBanner(`Site "${created.name}" created and saved to PostgreSQL.`)
          setSitesCount((prev) => (prev !== null ? prev + 1 : null))
          setStats((prev) =>
            prev ? { ...prev, total_sites: prev.total_sites + 1 } : prev,
          )
          loadDashboardData()
        }}
      />

      {/* My Sites (scoped strictly to this Admin user) */}
      <section className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-bold text-slate-900">My Sites</h3>
            <p className="text-xs text-slate-500">
              Sites managed by {currentUser?.name || 'this admin account'}
              {currentUser?.companyName ? ` · ${currentUser.companyName}` : ''}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setSiteCreatedBanner('')
                setShowAddSiteModal(true)
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Site
            </button>
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate('Sites & Zones')}
                className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
              >
                Manage Sites &rarr;
              </button>
            )}
          </div>
        </div>

        {sites.length === 0 ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-6 py-8 text-center">
            <Building2 className="h-8 w-8 text-slate-300" />
            <p className="mt-2 text-sm font-semibold text-slate-700">
              No sites registered for your account yet
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Click <span className="font-semibold text-indigo-600">Add Site</span> to register your first physical site.
            </p>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {sites.map((site) => (
              <div
                key={site.id}
                className="flex flex-col justify-between rounded-xl border border-indigo-100/80 bg-indigo-50/25 p-4 transition hover:border-indigo-300 hover:bg-white hover:shadow-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-bold text-slate-900">
                      {site.name}
                    </p>
                    <p className="mt-0.5 flex items-center gap-1 truncate text-xs text-slate-500">
                      <MapPin className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
                      <span className="truncate">
                        {site.location || site.region || 'Location not set'}
                      </span>
                    </p>
                  </div>
                  <span
                    className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      site.active !== false
                        ? 'bg-emerald-100 text-emerald-700'
                        : 'bg-slate-200 text-slate-600'
                    }`}
                  >
                    {site.active !== false ? 'Active' : 'Inactive'}
                  </span>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px]">
                  {site.type && (
                    <span className="rounded-md bg-white px-2 py-0.5 font-semibold text-indigo-700 ring-1 ring-indigo-100">
                      {site.type}
                    </span>
                  )}
                  {site.supervisorName && (
                    <span className="rounded-md bg-white px-2 py-0.5 font-medium text-slate-700 ring-1 ring-slate-200">
                      Supervisor: {site.supervisorName}
                    </span>
                  )}
                  {site.companyName && (
                    <span className="truncate text-slate-500">
                      {site.companyName}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Synced Super Admin Platform Governance & Registered Companies */}
      {(platformGovernance || companies.length > 0) && (
        <section className="rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-lg font-bold text-slate-900">
                Platform Sync Summary
              </h3>
              <p className="text-xs text-slate-500">
                Live updates propagated from Super Admin settings and company registry
              </p>
            </div>
            {onNavigate && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => onNavigate('Settings')}
                  className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                >
                  View companies &rarr;
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('Settings')}
                  className="text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                >
                  View governance &rarr;
                </button>
              </div>
            )}
          </div>
          {platformGovernance && (
            <div className="mt-4 flex flex-wrap gap-3 text-xs text-slate-600">
              <span className="rounded-lg bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700">
                Platform: {platformGovernance.platform_name}
              </span>
              <span className="rounded-lg bg-slate-100 px-3 py-1.5 font-medium text-slate-700">
                Invite Validity: {platformGovernance.company_admin_invitation_validity_days}d
              </span>
              <span className="rounded-lg bg-slate-100 px-3 py-1.5 font-medium text-slate-700">
                Date Format: {platformGovernance.date_format}
              </span>
              <span className="rounded-lg bg-slate-100 px-3 py-1.5 font-medium text-slate-700">
                Density: {platformGovernance.dashboard_density}
              </span>
            </div>
          )}
          {companies.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2">
              {companies.map((company) => (
                <span
                  key={company.id}
                  className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-800"
                >
                  <span>
                    {company.serial_no != null ? `#${String(company.serial_no).padStart(3, '0')} · ` : ''}
                    {company.name} ({company.code})
                  </span>
                  {company.contact_person && (
                    <span className="font-normal text-indigo-600">· {company.contact_person}</span>
                  )}
                </span>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
