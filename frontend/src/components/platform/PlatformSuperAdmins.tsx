import { useMemo, useState, type FormEvent } from 'react'
import { Eye, EyeOff, Pencil, Plus, Search, ShieldCheck, Trash2, UserRoundCog } from 'lucide-react'
import {
  createPlatformAdminAccount,
  updatePlatformAdminAccount,
  updatePlatformAdminStatus,
  validatePlatformAdminInput,
  type PlatformAdminAccount,
  type PlatformAdminInput,
  type PlatformAdminInputErrors,
} from '../../data/platformAdmin'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { NewPlatformAuditEvent } from '../../data/platformAuditLogs'

type PlatformSuperAdminsProps = {
  admin: PlatformAdmin
  administrators: PlatformAdminAccount[]
  onAdministratorsChange: (administrators: PlatformAdminAccount[]) => void
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
  isSynced?: boolean
  onCreateAdministrator?: (input: PlatformAdminInput) => Promise<PlatformAdminAccount>
  onUpdateAdministrator?: (adminId: string, input: PlatformAdminInput) => Promise<PlatformAdminAccount>
  onChangeAdministratorStatus?: (targetAdmin: PlatformAdminAccount, nextActive: boolean) => Promise<PlatformAdminAccount>
  onDeleteAdministrator?: (adminId: string) => Promise<void>
}

type AdminFilter = 'All' | 'Active' | 'Inactive'

const EMPTY_INPUT: PlatformAdminInput = { name: '', email: '', password: '' }

export default function PlatformSuperAdmins({
  admin,
  administrators,
  onAdministratorsChange,
  onRecordAuditEvent,
  isSynced = false,
  onCreateAdministrator,
  onUpdateAdministrator,
  onChangeAdministratorStatus,
  onDeleteAdministrator,
}: PlatformSuperAdminsProps) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<AdminFilter>('All')
  const [form, setForm] = useState<PlatformAdminInput | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [errors, setErrors] = useState<PlatformAdminInputErrors>({})
  const [statusError, setStatusError] = useState('')
  const [showPassword, setShowPassword] = useState(false)

  const counts = useMemo(() => ({
    total: administrators.length,
    active: administrators.filter(admin => admin.isActive).length,
    inactive: administrators.filter(admin => !admin.isActive).length,
  }), [administrators])

  const visibleAdministrators = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase()
    return administrators.filter(admin => {
      const matchesFilter = filter === 'All' || (filter === 'Active' ? admin.isActive : !admin.isActive)
      const matchesQuery = !normalizedQuery || [admin.name, admin.email, admin.id]
        .some(value => value.toLowerCase().includes(normalizedQuery))
      return matchesFilter && matchesQuery
    })
  }, [administrators, filter, query])

  function startAdd() {
    setEditingId(null)
    setErrors({})
    setStatusError('')
    setShowPassword(false)
    setForm({ ...EMPTY_INPUT })
  }

  function startEdit(targetAdmin: PlatformAdminAccount) {
    setEditingId(targetAdmin.id)
    setErrors({})
    setStatusError('')
    setShowPassword(false)
    setForm({ name: targetAdmin.name, email: targetAdmin.email, password: '' })
  }

  function updateField(field: keyof PlatformAdminInput, value: string) {
    setForm(current => current ? { ...current, [field]: value } : current)
    setErrors(current => ({ ...current, [field]: undefined }))
  }

  async function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form) return
    setStatusError('')
    const validationErrors = validatePlatformAdminInput(form, administrators, editingId ?? undefined)
    setErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) return

    if (editingId && onUpdateAdministrator) {
      try {
        const updatedAdmin = await onUpdateAdministrator(editingId, form)
        onAdministratorsChange(administrators.map(item => item.id === editingId ? updatedAdmin : item))
        setForm(null)
        setEditingId(null)
      } catch (err: any) {
        setStatusError(err?.message || 'Unable to update administrator.')
      }
      return
    }
    if (!editingId && onCreateAdministrator) {
      try {
        const createdAdmin = await onCreateAdministrator(form)
        onAdministratorsChange([...administrators, createdAdmin])
        setForm(null)
        setEditingId(null)
      } catch (err: any) {
        setStatusError(err?.message || 'Unable to create administrator.')
      }
      return
    }

    const previousAdmin = editingId ? administrators.find(item => item.id === editingId) : undefined
    const updated = editingId
      ? updatePlatformAdminAccount(administrators, editingId, form)
      : [...administrators, createPlatformAdminAccount(form, administrators)]
    onAdministratorsChange(updated)
    if (editingId && previousAdmin) {
      const changedFields = (['name', 'email'] as const).filter(field => previousAdmin[field] !== form[field])
      onRecordAuditEvent({
        category: 'super_admins', action: 'administrator_edited', actor: admin,
        targetType: 'Platform Administrator', targetId: previousAdmin.id, targetName: form.name.trim(),
        details: { changedFields: [...changedFields, ...(form.password ? ['password'] : [])].join(', ') || 'No fields changed' },
      })
    } else {
      const createdAdmin = updated[updated.length - 1]
      onRecordAuditEvent({
        category: 'super_admins', action: 'administrator_added', actor: admin,
        targetType: 'Platform Administrator', targetId: createdAdmin.id, targetName: createdAdmin.name,
        details: { email: createdAdmin.email, role: createdAdmin.role },
      })
    }
    setForm(null)
    setEditingId(null)
  }

  async function changeStatus(targetAdmin: PlatformAdminAccount) {
    const nextActive = !targetAdmin.isActive
    if (!nextActive && !window.confirm(`Deactivate ${targetAdmin.name}'s platform administrator account?`)) return

    if (onChangeAdministratorStatus) {
      if (!nextActive && targetAdmin.isOwner) {
        setStatusError('The platform owner cannot be deactivated.')
        return
      }
      if (!nextActive && targetAdmin.isActive && administrators.filter(item => item.isActive).length <= 1) {
        setStatusError('The last active platform administrator cannot be deactivated.')
        return
      }
      try {
        const updatedAdmin = await onChangeAdministratorStatus(targetAdmin, nextActive)
        onAdministratorsChange(administrators.map(item => item.id === targetAdmin.id ? updatedAdmin : item))
        setStatusError('')
      } catch (err: any) {
        setStatusError(err?.message || 'Unable to update administrator status.')
      }
      return
    }

    if (nextActive) {
      const result = updatePlatformAdminStatus(administrators, targetAdmin.id, true)
      onAdministratorsChange(result.administrators)
      onRecordAuditEvent({
        category: 'super_admins', action: 'administrator_reactivated', actor: admin,
        targetType: 'Platform Administrator', targetId: targetAdmin.id, targetName: targetAdmin.name,
        details: { status: 'Active' },
      })
      setStatusError('')
      return
    }

    const result = updatePlatformAdminStatus(administrators, targetAdmin.id, false)
    if (result.error === 'owner_protected') {
      setStatusError('The platform owner cannot be deactivated.')
      return
    }
    if (result.error === 'last_active') {
      setStatusError('The last active platform administrator cannot be deactivated.')
      return
    }
    if (!result.error) {
      setStatusError('')
      onAdministratorsChange(result.administrators)
      onRecordAuditEvent({
        category: 'super_admins', action: 'administrator_deactivated', actor: admin,
        targetType: 'Platform Administrator', targetId: targetAdmin.id, targetName: targetAdmin.name,
        details: { status: 'Inactive' },
      })
    }
  }

  async function deleteAdmin(targetAdmin: PlatformAdminAccount) {
    if (targetAdmin.isOwner) {
      setStatusError('The platform owner cannot be deleted.')
      return
    }
    if (targetAdmin.id === admin.id) {
      setStatusError('You cannot delete your own active Super Admin account.')
      return
    }
    if (!window.confirm(`Deactivate ${targetAdmin.name}'s Super Admin account? The account will be preserved and marked inactive.`)) return
    try {
      if (onDeleteAdministrator) {
        await onDeleteAdministrator(targetAdmin.id)
      }
      setStatusError('')
      onAdministratorsChange(administrators.filter(item => item.id !== targetAdmin.id))
      onRecordAuditEvent({
        category: 'super_admins',
        action: 'administrator_deleted',
        actor: admin,
        targetType: 'Platform Administrator',
        targetId: targetAdmin.id,
        targetName: targetAdmin.name,
        details: { email: targetAdmin.email },
      })
    } catch (err: any) {
      setStatusError(err?.message || 'Unable to delete administrator.')
    }
  }

  if (form) {
    const isEditing = editingId !== null
    return (
      <section className="mx-auto max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="mb-6">
          <p className="text-sm font-semibold text-blue-600">
            {isSynced ? 'PostgreSQL Super Admin registry' : 'Demo-only administrator registry'}
          </p>
          <h2 className="mt-1 text-xl font-bold text-slate-900">{isEditing ? 'Edit Super Admin' : 'Add Super Admin'}</h2>
          <p className="mt-2 text-sm text-slate-600">
            {isSynced
              ? 'Credentials are hashed and persisted in PostgreSQL. Audit logs update in the Company Admin portal automatically.'
              : 'Credentials exist in frontend memory only and are not sent or stored by a backend. Changes reset on reload.'}
          </p>
        </div>
        {statusError && <p role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{statusError}</p>}
        <form onSubmit={submitForm} noValidate className="space-y-5">
          <AdminField label="Name" field="name" value={form.name} error={errors.name} onChange={updateField} required />
          <AdminField label="Email" field="email" type="email" value={form.email} error={errors.email} onChange={updateField} required />
          <div>
            <label htmlFor="platform-admin-password" className="mb-1.5 block text-sm font-medium text-slate-700">
              {isEditing ? 'New password (optional)' : 'Password'}
            </label>
            <div className="relative">
              <input
                id="platform-admin-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                required={!isEditing}
                value={form.password}
                onChange={event => updateField('password', event.target.value)}
                aria-invalid={Boolean(errors.password)}
                aria-describedby={errors.password ? 'platform-admin-password-error' : undefined}
                className={`w-full rounded-lg border py-2.5 pl-3 pr-11 text-sm outline-none focus:ring-2 ${errors.password ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-blue-500 focus:ring-blue-500/10'}`}
              />
              <button
                type="button"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword(prev => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {errors.password && <p id="platform-admin-password-error" role="alert" className="mt-1.5 text-xs text-red-700">{errors.password}</p>}
          </div>
          {isEditing && <p className="-mt-3 text-xs text-slate-500">Leave blank to keep the current credential. Existing passwords are never displayed.</p>}
          <div className="flex justify-end gap-3">
            <button type="button" onClick={() => { setForm(null); setEditingId(null) }} className="rounded-lg border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
            <button type="submit" className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700">{isEditing ? 'Save Changes' : 'Create Administrator'}</button>
          </div>
        </form>
      </section>
    )
  }

  // Administrators table on desktop; the same rows restyle into stacked
  // cards below lg (mobile: no horizontal scrolling, all fields visible in
  // the card, labelled via data-label).
  const mobileLabel =
    'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Super Admin Management</h2>
          <p className="mt-1 text-sm text-slate-500">Manage platform administrator access.</p>
        </div>
        <button type="button" onClick={startAdd} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700"><Plus size={17} /> Add Super Admin</button>
      </section>

      <section aria-label="Administrator counts" className="grid gap-3 sm:grid-cols-3">
        <Count label="Total Administrators" value={counts.total} />
        <Count label="Active Administrators" value={counts.active} />
        <Count label="Inactive Administrators" value={counts.inactive} />
      </section>

      {statusError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{statusError}</p>}

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <label className="relative block w-full sm:max-w-sm">
            <span className="sr-only">Search administrators by name, email, or ID</span>
            <Search size={17} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input type="search" aria-label="Search administrators" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name, email, or ID" className="w-full rounded-lg border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" />
          </label>
          <div role="group" aria-label="Filter administrators" className="flex flex-wrap gap-2">
            {(['All', 'Active', 'Inactive'] as const).map(option => (
              <button key={option} type="button" aria-pressed={filter === option} onClick={() => setFilter(option)} className={`rounded-lg px-3 py-2 text-sm font-medium ${filter === option ? 'bg-blue-50 text-blue-700' : 'text-slate-600 hover:bg-slate-50'}`}>
                {option} {option === 'All' ? counts.total : option === 'Active' ? counts.active : counts.inactive}
              </button>
            ))}
          </div>
        </div>
        {visibleAdministrators.length === 0 ? (
          <div className="px-6 py-16 text-center">
            <UserRoundCog size={28} className="mx-auto text-slate-300" />
            <h3 className="mt-3 font-semibold text-slate-800">No administrators found</h3>
            <p className="mt-1 text-sm text-slate-500">Try another search or filter.</p>
          </div>
        ) : (
          <div className="overflow-x-auto max-lg:overflow-x-visible">
            <table className="w-full min-w-[760px] text-left text-sm max-lg:block max-lg:min-w-0">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500 max-lg:hidden">
                <tr>
                  <th scope="col" className="px-4 py-3">Administrator</th>
                  <th scope="col" className="px-4 py-3">ID</th>
                  <th scope="col" className="px-4 py-3">Email</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                {visibleAdministrators.map(targetAdmin => (
                  <tr key={targetAdmin.id} className="max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs">
                    <td data-label="Administrator" className={`px-4 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                      <div className="flex items-center gap-2 font-semibold text-slate-900">{targetAdmin.name}{targetAdmin.isOwner && <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-violet-700"><ShieldCheck size={12} /> Owner</span>}</div>
                    </td>
                    <td data-label="ID" className={`px-4 py-4 font-mono text-xs text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-all ${mobileLabel}`}>{targetAdmin.id}</td>
                    <td data-label="Email" className={`px-4 py-4 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-all ${mobileLabel}`}>{targetAdmin.email}</td>
                    <td data-label="Status" className={`px-4 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}><StatusBadge active={targetAdmin.isActive} /></td>
                    <td className="px-4 py-4 max-lg:block max-lg:px-0 max-lg:pt-2">
                      <div className="flex flex-wrap gap-1">
                        <button type="button" aria-label={`Edit ${targetAdmin.name}`} onClick={() => startEdit(targetAdmin)} className="rounded-md p-2 text-slate-500 hover:bg-slate-100 hover:text-blue-700"><Pencil size={16} /></button>
                        {targetAdmin.isOwner ? (
                          <span className="self-center px-2 text-xs font-medium text-slate-500">Owner protected</span>
                        ) : (
                          <>
                            <button type="button" onClick={() => changeStatus(targetAdmin)} className="rounded-md px-2 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100">{targetAdmin.isActive ? 'Deactivate' : 'Reactivate'}</button>
                            {targetAdmin.id !== admin.id && (
                              <button
                                type="button"
                                aria-label={`Delete ${targetAdmin.name}`}
                                onClick={() => void deleteAdmin(targetAdmin)}
                                className="rounded-md p-2 text-red-600 hover:bg-red-50"
                              >
                                <Trash2 size={16} />
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

type AdminFieldProps = {
  label: string
  field: keyof PlatformAdminInput
  value: string
  error?: string
  onChange: (field: keyof PlatformAdminInput, value: string) => void
  type?: 'text' | 'email' | 'password'
  required?: boolean
  autoComplete?: string
}

function AdminField({ label, field, value, error, onChange, type = 'text', required = false, autoComplete }: AdminFieldProps) {
  const inputId = `platform-admin-${field}`
  const errorId = `${inputId}-error`
  return (
    <div>
      <label htmlFor={inputId} className="mb-1.5 block text-sm font-medium text-slate-700">{label}</label>
      <input id={inputId} type={type} autoComplete={autoComplete} required={required} value={value} onChange={event => onChange(field, event.target.value)} aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined} className={`w-full rounded-lg border px-3 py-2.5 text-sm outline-none focus:ring-2 ${error ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-blue-500 focus:ring-blue-500/10'}`} />
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-700">{error}</p>}
    </div>
  )
}

function Count({ label, value }: { label: string; value: number }) {
  return <article className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm"><p className="text-xs font-medium text-slate-500">{label}</p><p className="mt-1 text-xl font-bold text-slate-900">{value}</p></article>
}

function StatusBadge({ active }: { active: boolean }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{active ? 'Active' : 'Inactive'}</span>
}
