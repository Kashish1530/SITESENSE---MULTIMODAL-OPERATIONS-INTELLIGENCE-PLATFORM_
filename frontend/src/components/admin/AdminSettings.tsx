import { useEffect, useState } from 'react'
import { Bell, CheckCircle2, Cpu, CreditCard, Globe, Lock, RefreshCw, Shield, Sliders } from 'lucide-react'
import AdminModelManagement from './AdminModelManagement'
import AdminSubscription from './AdminSubscription'
import AdminSystemConfig from './AdminSystemConfig'
import {
  getAdminSettingsSyncApi,
  getStoredAccessToken,
  saveOrganizationSettingsApi,
  type BackendPlatformGovernanceSummary,
} from '../../api/client'
import { useUiState } from '../../contexts/UiStateContext'
import ScreenState from '../common/ScreenState'

type AdminSettingsState = {
  organizationName: string
  defaultReviewThreshold: number
  requireDualApprovalHighRisk: boolean
  emailAlertsForCriticalHazards: boolean
  auditRetentionDays: number
}

const DEFAULT_SETTINGS: AdminSettingsState = {
  organizationName: 'SiteSense Operations',
  defaultReviewThreshold: 70,
  requireDualApprovalHighRisk: true,
  emailAlertsForCriticalHazards: true,
  auditRetentionDays: 365,
}

const STORAGE_KEY = 'sitesense_org_admin_settings'

type SettingsTab = 'general' | 'subscription' | 'models' | 'system'

type AdminSettingsProps = {
  onNavigate?: (page: string) => void
}

const SETTINGS_TABS: { id: SettingsTab; label: string; icon: typeof Shield }[] = [
  { id: 'general', label: 'General Settings', icon: Shield },
  { id: 'subscription', label: 'Subscription', icon: CreditCard },
  { id: 'models', label: 'Model Management', icon: Cpu },
  { id: 'system', label: 'System Configuration', icon: Sliders },
]

export default function AdminSettings({ onNavigate }: AdminSettingsProps) {
  const [activeTab, setActiveTab] = useState<SettingsTab>('general')
  const [form, setForm] = useState<AdminSettingsState>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY)
      if (raw) return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) }
    } catch {
      // ignore storage errors
    }
    return DEFAULT_SETTINGS
  })
  const [savedMessage, setSavedMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const [saving, setSaving] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [platformGovernance, setPlatformGovernance] =
    useState<BackendPlatformGovernanceSummary | null>(null)

  const syncFromBackend = async () => {
    if (!getStoredAccessToken()) return
    setSyncing(true)
    try {
      const synced = await getAdminSettingsSyncApi()
      setPlatformGovernance(synced.platform_settings)
      const org = synced.organization_settings
      if (org) {
        const nextForm: AdminSettingsState = {
          organizationName: org.organization_name,
          defaultReviewThreshold: org.default_review_threshold,
          requireDualApprovalHighRisk: org.require_dual_approval_high_risk,
          emailAlertsForCriticalHazards: org.email_alerts_for_critical_hazards,
          auditRetentionDays: org.audit_retention_days,
        }
        setForm(nextForm)
        try {
          localStorage.setItem(STORAGE_KEY, JSON.stringify(nextForm))
        } catch {
          // ignore storage errors
        }
      }
    } catch {
      // Keep local state if backend sync fails
    } finally {
      setSyncing(false)
    }
  }

  useEffect(() => {
    void syncFromBackend()
    const onAuthSynced = () => {
      void syncFromBackend()
    }
    window.addEventListener('sitesense-auth-synced', onAuthSynced)
    return () => window.removeEventListener('sitesense-auth-synced', onAuthSynced)
  }, [])

  async function handleSave(e: React.FormEvent) {
    e.preventDefault()
    setSavedMessage('')
    setErrorMessage('')
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(form))
    } catch {
      // ignore storage errors
    }
    if (getStoredAccessToken()) {
      setSaving(true)
      try {
        const synced = await saveOrganizationSettingsApi({
          organization_name: form.organizationName,
          default_review_threshold: form.defaultReviewThreshold,
          require_dual_approval_high_risk: form.requireDualApprovalHighRisk,
          email_alerts_for_critical_hazards: form.emailAlertsForCriticalHazards,
          audit_retention_days: form.auditRetentionDays,
        })
        setPlatformGovernance(synced.platform_settings)
        setSavedMessage('Organization settings saved to PostgreSQL.')
      } catch (err: any) {
        setErrorMessage(err?.message || 'Unable to persist organization settings.')
      } finally {
        setSaving(false)
      }
      return
    }
    setSavedMessage('Organization settings saved successfully.')
  }

  const { mode: uiStateMode, resetMode } = useUiState()

  if (uiStateMode !== 'normal') {
    return (
      <div className="space-y-6 pb-8">
        <ScreenState
          kind={uiStateMode}
          title={
            uiStateMode === 'loading'
              ? 'Loading settings...'
              : uiStateMode === 'empty'
                ? 'No settings configured yet'
                : uiStateMode === 'no_results'
                  ? 'No settings match your search'
                  : uiStateMode === 'service_unavailable'
                    ? 'Settings service unavailable'
                    : 'Settings permission denied'
          }
          description={
            uiStateMode === 'loading'
              ? 'Synchronizing organization and platform settings.'
              : uiStateMode === 'empty'
                ? 'Organization settings will appear here once configured.'
                : uiStateMode === 'no_results'
                  ? 'No settings sections matched the active search.'
                  : uiStateMode === 'service_unavailable'
                    ? 'Unable to reach the settings service. Please retry.'
                    : 'Only administrators can access system settings.'
          }
          actionLabel={
            uiStateMode === 'service_unavailable' ? 'Retry' : 'Return to live view'
          }
          onAction={() => {
            resetMode()
            if (uiStateMode === 'service_unavailable') void syncFromBackend()
          }}
        />
      </div>
    )
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Settings sections">
        {SETTINGS_TABS.map((tab) => {
          const Icon = tab.icon
          const isActive = activeTab === tab.id
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold transition-colors ${
                isActive
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-indigo-50 hover:text-indigo-700'
              }`}
            >
              <Icon className="h-4 w-4" />
              {tab.label}
            </button>
          )
        })}
      </div>

      {activeTab === 'subscription' ? (
        <AdminSubscription />
      ) : activeTab === 'models' ? (
        <AdminModelManagement onNavigate={onNavigate} />
      ) : activeTab === 'system' ? (
        <AdminSystemConfig onNavigate={onNavigate} />
      ) : (
        <>
      {savedMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
          <CheckCircle2 className="h-4 w-4" />
          {savedMessage}
        </div>
      )}
      {errorMessage && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-semibold text-red-700">
          {errorMessage}
        </div>
      )}

      {platformGovernance && (
        <section className="rounded-2xl border border-indigo-100 bg-gradient-to-br from-white to-indigo-50/40 p-6 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Globe className="h-4 w-4 text-indigo-600" />
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Platform Governance (Synced from Super Admin)
                </h3>
                <p className="text-xs text-slate-500">
                  Global defaults configured in Super Admin Platform Settings and stored in PostgreSQL
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => void syncFromBackend()}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
              Refresh Sync
            </button>
          </div>
          <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200/80 bg-white px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Platform Name</dt>
              <dd className="mt-1 text-sm font-bold text-slate-900">{platformGovernance.platform_name}</dd>
            </div>
            <div className="rounded-xl border border-slate-200/80 bg-white px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Admin Invite Validity</dt>
              <dd className="mt-1 text-sm font-bold text-slate-900">
                {platformGovernance.company_admin_invitation_validity_days} days
              </dd>
            </div>
            <div className="rounded-xl border border-slate-200/80 bg-white px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Date Format</dt>
              <dd className="mt-1 text-sm font-bold text-slate-900">{platformGovernance.date_format}</dd>
            </div>
            <div className="rounded-xl border border-slate-200/80 bg-white px-4 py-3">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Dashboard Density</dt>
              <dd className="mt-1 text-sm font-bold text-slate-900">{platformGovernance.dashboard_density}</dd>
            </div>
          </dl>
        </section>
      )}

      <form onSubmit={handleSave} className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-4 rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Shield className="h-4 w-4 text-indigo-600" />
            Governance &amp; Quality Gates
          </div>

          <label className="block text-xs font-semibold text-slate-600">
            Organization Display Name
            <input
              type="text"
              value={form.organizationName}
              onChange={(e) => setForm({ ...form, organizationName: e.target.value })}
              className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 outline-none focus:border-indigo-500"
            />
          </label>

          <label className="block text-xs font-semibold text-slate-600">
            Human Review Escalation Threshold ({form.defaultReviewThreshold}%)
            <input
              type="range"
              min={40}
              max={95}
              value={form.defaultReviewThreshold}
              onChange={(e) =>
                setForm({ ...form, defaultReviewThreshold: Number(e.target.value) })
              }
              className="mt-2 block w-full accent-indigo-600"
            />
          </label>

          <label className="block text-xs font-semibold text-slate-600">
            Audit Log Retention (Days)
            <input
              type="number"
              min={30}
              max={3650}
              value={form.auditRetentionDays}
              onChange={(e) =>
                setForm({ ...form, auditRetentionDays: Number(e.target.value) || 365 })
              }
              className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 outline-none focus:border-indigo-500"
            />
          </label>
        </div>

        <div className="flex flex-col justify-between space-y-4 rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs">
          <div className="space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Bell className="h-4 w-4 text-indigo-600" />
              Notifications &amp; Security Controls
            </div>

            <label className="flex items-start gap-3 rounded-xl border border-slate-100 bg-slate-50/70 p-3.5 text-sm">
              <input
                type="checkbox"
                checked={form.emailAlertsForCriticalHazards}
                onChange={(e) =>
                  setForm({ ...form, emailAlertsForCriticalHazards: e.target.checked })
                }
                className="mt-1 h-4 w-4 accent-indigo-600"
              />
              <span>
                <span className="block font-semibold text-slate-800">
                  Critical Hazard Alerts
                </span>
                <span className="text-xs text-slate-500">
                  Notify site supervisors immediately on PPE or obstacle violations
                </span>
              </span>
            </label>

            <label className="flex items-start gap-3 rounded-xl border border-slate-100 bg-slate-50/70 p-3.5 text-sm">
              <input
                type="checkbox"
                checked={form.requireDualApprovalHighRisk}
                onChange={(e) =>
                  setForm({ ...form, requireDualApprovalHighRisk: e.target.checked })
                }
                className="mt-1 h-4 w-4 accent-indigo-600"
              />
              <span>
                <span className="block font-semibold text-slate-800">
                  High-Risk Ticket Confirmation Gate
                </span>
                <span className="text-xs text-slate-500">
                  Require explicit reviewer sign-off before closing critical findings
                </span>
              </span>
            </label>

            <div className="flex items-center gap-2 rounded-xl border border-indigo-100 bg-indigo-50/50 px-3.5 py-2.5 text-xs text-indigo-800">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                JWT token-version revocation &amp; site-scoped authorization are enforced globally.
              </span>
            </div>
          </div>

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60"
            >
              {saving ? 'Saving...' : 'Save Settings'}
            </button>
          </div>
        </div>
      </form>
        </>
      )}
    </div>
  )
}
