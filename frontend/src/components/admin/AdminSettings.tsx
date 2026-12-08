import { useState } from 'react'
import { Bell, CheckCircle2, Lock, Settings, Shield } from 'lucide-react'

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

export default function AdminSettings() {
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

  function handleSave(e: React.FormEvent) {
    e.preventDefault()
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(form))
    } catch {
      // ignore storage errors
    }
    setSavedMessage('Organization settings saved successfully.')
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-100 text-indigo-600">
            <Settings className="h-6 w-6" />
          </div>
          <div>
            <h2 className="text-xl font-bold text-slate-900">Settings</h2>
            <p className="text-sm text-slate-500">
              Configure organization governance, compliance escalation thresholds, and notification defaults
            </p>
          </div>
        </div>
      </div>

      {savedMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
          <CheckCircle2 className="h-4 w-4" />
          {savedMessage}
        </div>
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
              className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:opacity-95"
            >
              Save Settings
            </button>
          </div>
        </div>
      </form>
    </div>
  )
}
