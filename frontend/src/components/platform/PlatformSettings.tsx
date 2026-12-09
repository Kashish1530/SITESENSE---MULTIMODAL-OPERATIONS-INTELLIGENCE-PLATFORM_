import { useState } from 'react'
import {
  arePlatformSettingsEqual,
  getDefaultPlatformSettings,
  normalizePlatformSettings,
  PLATFORM_DASHBOARD_DENSITIES,
  PLATFORM_DATE_FORMATS,
  validatePlatformSettings,
  type PlatformSettings,
} from '../../data/platformSettings'

type PlatformSettingsProps = {
  settings: PlatformSettings
  draft: PlatformSettings
  onDraftChange: (settings: PlatformSettings) => void
  onSave: (settings: PlatformSettings) => boolean | Promise<boolean>
  isSynced?: boolean
}

const notificationLabels = [
  ['platformActivity', 'Platform activity notifications'],
  ['companyRequests', 'Company request notifications'],
  ['superAdminActivity', 'Super Admin activity notifications'],
] as const

export default function PlatformSettingsPage({ settings, draft, onDraftChange, onSave, isSynced = false }: PlatformSettingsProps) {
  const [statusMessage, setStatusMessage] = useState('')
  const hasUnsavedChanges = !arePlatformSettingsEqual(settings, draft)
  const errors = validatePlatformSettings(draft)
  const isValid = Object.keys(errors).length === 0

  function updateDraft(update: (current: PlatformSettings) => PlatformSettings) {
    onDraftChange(update(draft))
    setStatusMessage('')
  }

  function applySaveResult(ok: boolean, normalized: PlatformSettings) {
    if (ok) {
      onDraftChange(normalized)
      setStatusMessage(
        isSynced
          ? 'Platform settings saved to PostgreSQL and synced with the Company Admin portal.'
          : 'Platform settings saved.',
      )
    } else if (isSynced) {
      setStatusMessage('Unable to save platform settings to backend database.')
    }
  }

  function saveChanges() {
    if (!hasUnsavedChanges || !isValid) return
    const normalized = normalizePlatformSettings(draft)
    const result = onSave(normalized)
    if (typeof result === 'boolean') {
      applySaveResult(result, normalized)
      return
    }
    void Promise.resolve(result)
      .then(ok => applySaveResult(ok, normalized))
      .catch(() => applySaveResult(false, normalized))
  }

  return (
    <section className="mx-auto max-w-4xl space-y-6" aria-labelledby="platform-settings-heading">
      <header>
        <p className="text-sm font-semibold text-blue-600">Platform Administration</p>
        <h2 id="platform-settings-heading" className="mt-1 text-2xl font-bold tracking-tight text-slate-900">Platform Settings</h2>
        <p className="mt-1 text-sm text-slate-600">Adjust presentation preferences for the platform administration workspace.</p>
      </header>

      <aside className={`rounded-xl border px-4 py-3 text-sm ${isSynced ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : 'border-amber-200 bg-amber-50 text-amber-900'}`}>
        {isSynced
          ? 'Connected to PostgreSQL. Saved changes persist across reloads and appear immediately on Company Admin Settings and Audit Logs.'
          : 'Demo-only preferences are held in frontend application memory and reset after a full page reload. Notification options are preferences only; no notifications are delivered.'}
      </aside>

      <div className="space-y-5">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="platform-name-heading">
          <h3 id="platform-name-heading" className="font-semibold text-slate-900">Platform Name</h3>
          <p className="mt-1 text-sm text-slate-500">This name appears in the platform administration experience.</p>
          <label htmlFor="platform-name" className="mt-4 block text-sm font-medium text-slate-700">Platform name</label>
          <input id="platform-name" type="text" maxLength={60} value={draft.platformName} onChange={event => updateDraft(current => ({ ...current, platformName: event.target.value }))} aria-invalid={Boolean(errors.platformName)} aria-describedby={errors.platformName ? 'platform-name-error' : undefined} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10 sm:max-w-md" />
          {errors.platformName && <p id="platform-name-error" role="alert" className="mt-2 text-sm text-red-700">{errors.platformName}</p>}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="invitation-validity-heading">
          <h3 id="invitation-validity-heading" className="font-semibold text-slate-900">Company Admin Invitation Validity</h3>
          <p className="mt-1 text-sm text-slate-500">New invitations expire after the selected number of days. Resending issues a fresh invitation link, and the displayed expiry follows the new link.</p>
          <label htmlFor="invitation-validity-days" className="mt-4 block text-sm font-medium text-slate-700">Validity period in days (1–30)</label>
          <input id="invitation-validity-days" type="number" min={1} max={30} step={1} value={draft.companyAdminInvitationValidityDays} onChange={event => updateDraft(current => ({ ...current, companyAdminInvitationValidityDays: Number(event.target.value) }))} aria-invalid={Boolean(errors.companyAdminInvitationValidityDays)} aria-describedby={errors.companyAdminInvitationValidityDays ? 'invitation-validity-error' : 'invitation-validity-help'} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10 sm:max-w-xs" />
          <p id="invitation-validity-help" className="mt-1 text-xs text-slate-500">Choose a whole number from 1 through 30.</p>
          {errors.companyAdminInvitationValidityDays && <p id="invitation-validity-error" role="alert" className="mt-2 text-sm text-red-700">{errors.companyAdminInvitationValidityDays}</p>}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="date-format-heading">
          <h3 id="date-format-heading" className="font-semibold text-slate-900">Date Format</h3>
          <p className="mt-1 text-sm text-slate-500">Choose how dates appear in platform pages.</p>
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            {PLATFORM_DATE_FORMATS.map(format => (
              <label key={format} className={`flex cursor-pointer items-center gap-3 rounded-lg border p-3 text-sm ${draft.dateFormat === format ? 'border-blue-300 bg-blue-50' : 'border-slate-200'}`}>
                <input type="radio" name="platform-date-format" value={format} checked={draft.dateFormat === format} onChange={() => updateDraft(current => ({ ...current, dateFormat: format }))} />
                <span className="font-medium text-slate-800">{format}</span>
              </label>
            ))}
          </div>
          {errors.dateFormat && <p role="alert" className="mt-2 text-sm text-red-700">{errors.dateFormat}</p>}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="dashboard-density-heading">
          <h3 id="dashboard-density-heading" className="font-semibold text-slate-900">Dashboard Density</h3>
          <p className="mt-1 text-sm text-slate-500">Choose the spacing used by the platform dashboard.</p>
          <div className="mt-4 flex flex-wrap gap-3">
            {PLATFORM_DASHBOARD_DENSITIES.map(density => (
              <label key={density} className={`flex cursor-pointer items-center gap-3 rounded-lg border px-4 py-3 text-sm ${draft.dashboardDensity === density ? 'border-blue-300 bg-blue-50' : 'border-slate-200'}`}>
                <input type="radio" name="platform-dashboard-density" value={density} checked={draft.dashboardDensity === density} onChange={() => updateDraft(current => ({ ...current, dashboardDensity: density }))} />
                <span className="font-medium text-slate-800">{density}</span>
              </label>
            ))}
          </div>
          {errors.dashboardDensity && <p role="alert" className="mt-2 text-sm text-red-700">{errors.dashboardDensity}</p>}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="notification-preferences-heading">
          <h3 id="notification-preferences-heading" className="font-semibold text-slate-900">Notification Preferences</h3>
          <p className="mt-1 text-sm text-slate-500">These switches only store demo preferences in the frontend. They do not send notifications.</p>
          <div className="mt-4 space-y-3">
            {notificationLabels.map(([key, label]) => (
              <label key={key} className="flex items-center justify-between gap-4 rounded-lg border border-slate-100 px-3 py-3 text-sm text-slate-700">
                <span>{label}</span>
                <input aria-label={label} type="checkbox" checked={draft.notifications[key]} onChange={event => updateDraft(current => ({
                  ...current,
                  notifications: { ...current.notifications, [key]: event.target.checked },
                }))} className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500" />
              </label>
            ))}
          </div>
          {errors.notifications && <p role="alert" className="mt-2 text-sm text-red-700">{errors.notifications}</p>}
        </section>
      </div>

      <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-h-5 text-sm" aria-live="polite">
          {hasUnsavedChanges ? <span className="font-medium text-amber-700">Unsaved changes. They stay in this platform session while you navigate.</span> : <span className="text-slate-500">No unsaved changes.</span>}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => { onDraftChange(getDefaultPlatformSettings()); setStatusMessage('Defaults loaded into the working copy. Save changes to apply them.') }} className="rounded-lg border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Reset to Defaults</button>
          <button type="button" disabled={!hasUnsavedChanges} onClick={() => { onDraftChange({ ...settings, notifications: { ...settings.notifications } }); setStatusMessage('Unsaved changes discarded.') }} className="rounded-lg border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50">Cancel Changes</button>
          <button type="button" disabled={!hasUnsavedChanges || !isValid} onClick={saveChanges} className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">Save Changes</button>
        </div>
      </div>
      <div className="min-h-5" aria-live="polite" role="status" data-testid="platform-settings-save-status">{statusMessage}</div>
    </section>
  )
}
