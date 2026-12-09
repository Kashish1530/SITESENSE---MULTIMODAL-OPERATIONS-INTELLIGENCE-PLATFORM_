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
  onCreateAdmin?: (input: PlatformAdminInput) => Promise<PlatformAdminAccount>
  onUpdateAdmin?: (adminId: string, updates: Partial<PlatformAdminInput> & { isActive?: boolean }) => Promise<PlatformAdminAccount>
  onDeleteAdmin?: (adminId: string) => Promise<void>
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
}

type AdminFilter = 'All' | 'Active' | 'Inactive'

const EMPTY_INPUT: PlatformAdminInput = {
  name: '',
  firstName: '',
  lastName: '',
  email: '',
  password: '',
  gender: '',
  supervision: '',
  companyName: '',
  city: '',
  state: '',
  country: '',
  pincode: '',
}

function splitFullName(fullName: string): { firstName: string; lastName: string } {
  const parts = fullName.trim().split(/\s+/)
  return {
    firstName: parts[0] || '',
    lastName: parts.slice(1).join(' '),
  }
}

export default function PlatformSuperAdmins({ admin, administrators, onAdministratorsChange, onCreateAdmin, onUpdateAdmin, onDeleteAdmin, onRecordAuditEvent }: PlatformSuperAdminsProps) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<AdminFilter>('All')
  const [form, setForm] = useState<PlatformAdminInput | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [errors, setErrors] = useState<PlatformAdminInputErrors>({})
  const [statusError, setStatusError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [showPassword, setShowPassword] = useState(false)

  const counts = useMemo(() => ({
    total: administrators.length,
    active: administrators.filter(a => a.isActive).length,
    inactive: administrators.filter(a => !a.isActive).length,
  }), [administrators])

  const visibleAdministrators = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase()
    return administrators.filter(item => {
      const matchesFilter = filter === 'All' || (filter === 'Active' ? item.isActive : !item.isActive)
      const matchesQuery = !normalizedQuery || [item.name, item.email, item.id, item.supervision || '', item.companyName || '']
        .some(value => value.toLowerCase().includes(normalizedQuery))
      return matchesFilter && matchesQuery
    })
  }, [administrators, filter, query])

  function startAdd() {
    setEditingId(null)
    setErrors({})
    setStatusError('')
    setSubmitError('')
    setShowPassword(false)
    setForm({ ...EMPTY_INPUT, supervision: admin.name })
  }

  function startEdit(targetAdmin: PlatformAdminAccount) {
    setEditingId(targetAdmin.id)
    setErrors({})
    setStatusError('')
    setSubmitError('')
    setShowPassword(false)
    const split = splitFullName(targetAdmin.name)
    setForm({
      name: targetAdmin.name,
      firstName: targetAdmin.firstName ?? split.firstName,
      lastName: targetAdmin.lastName ?? split.lastName,
      email: targetAdmin.email,
      password: '',
      gender: targetAdmin.gender ?? '',
      supervision: targetAdmin.supervision ?? admin.name,
      companyName: targetAdmin.companyName ?? '',
      city: targetAdmin.city ?? '',
      state: targetAdmin.state ?? '',
      country: targetAdmin.country ?? '',
      pincode: targetAdmin.pincode ?? '',
    })
  }

  function updateField(field: keyof PlatformAdminInput, value: string) {
    setForm(current => {
      if (!current) return current
      const next = { ...current, [field]: value }
      if (field === 'firstName' || field === 'lastName') {
        next.name = [next.firstName?.trim(), next.lastName?.trim()].filter(Boolean).join(' ')
      }
      return next
    })
    setErrors(current => ({ ...current, [field]: undefined, ...(field === 'firstName' ? { name: undefined } : {}) }))
    if (submitError) setSubmitError('')
  }

  async function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form) return
    const normalizedForm: PlatformAdminInput = {
      ...form,
      name: [form.firstName?.trim(), form.lastName?.trim()].filter(Boolean).join(' ') || form.name.trim(),
    }
    const validationErrors = validatePlatformAdminInput(normalizedForm, administrators, editingId ?? undefined)
    setErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) return

    setSubmitError('')
    setIsSubmitting(true)
    try {
      const previousAdmin = editingId ? administrators.find(item => item.id === editingId) : undefined
      if (editingId && previousAdmin) {
        const updatedRecord = onUpdateAdmin
          ? await onUpdateAdmin(editingId, {
            name: normalizedForm.name,
            firstName: normalizedForm.firstName?.trim() || '',
            lastName: normalizedForm.lastName?.trim() || '',
            email: normalizedForm.email.trim(),
            gender: normalizedForm.gender || '',
            supervision: normalizedForm.supervision?.trim() || '',
            companyName: normalizedForm.companyName?.trim() || '',
            city: normalizedForm.city?.trim() || '',
            state: normalizedForm.state?.trim() || '',
            country: normalizedForm.country?.trim() || '',
            pincode: normalizedForm.pincode?.trim() || '',
            ...(normalizedForm.password.trim() ? { password: normalizedForm.password } : {}),
          })
          : null
        const updated = updatedRecord
          ? administrators.map(item => item.id === editingId ? updatedRecord : item)
          : updatePlatformAdminAccount(administrators, editingId, normalizedForm)
        onAdministratorsChange(updated)
        const changedFields = (['name', 'email'] as const).filter(field => previousAdmin[field] !== normalizedForm[field])
        onRecordAuditEvent({
          category: 'super_admins', action: 'administrator_edited', actor: admin,
          targetType: 'Platform Administrator', targetId: previousAdmin.id, targetName: normalizedForm.name,
          details: { changedFields: [...changedFields, ...(normalizedForm.password ? ['password'] : [])].join(', ') || 'No fields changed' },
        })
      } else {
        const createdAdmin = onCreateAdmin
          ? await onCreateAdmin(normalizedForm)
          : createPlatformAdminAccount(normalizedForm, administrators)
        onAdministratorsChange([...administrators, createdAdmin])
        onRecordAuditEvent({
          category: 'super_admins', action: 'administrator_added', actor: admin,
          targetType: 'Platform Administrator', targetId: createdAdmin.id, targetName: createdAdmin.name,
          details: { email: createdAdmin.email, role: createdAdmin.role },
        })
      }
      setForm(null)
      setEditingId(null)
    } catch (err: any) {
      setSubmitError(err?.message || 'Unable to save administrator to database.')
    } finally {
      setIsSubmitting(false)
    }
  }

  async function changeStatus(targetAdmin: PlatformAdminAccount) {
    const nextActive = !targetAdmin.isActive
    if (nextActive) {
      try {
        const updatedRecord = onUpdateAdmin ? await onUpdateAdmin(targetAdmin.id, { isActive: true }) : null
        const result = updatePlatformAdminStatus(administrators, targetAdmin.id, true)
        onAdministratorsChange(updatedRecord
          ? administrators.map(item => item.id === targetAdmin.id ? updatedRecord : item)
          : result.administrators)
        onRecordAuditEvent({
          category: 'super_admins', action: 'administrator_reactivated', actor: admin,
          targetType: 'Platform Administrator', targetId: targetAdmin.id, targetName: targetAdmin.name,
          details: { status: 'Active' },
        })
        setStatusError('')
      } catch (err: any) {
        setStatusError(err?.message || 'Unable to reactivate administrator.')
      }
      return
    }

    if (!window.confirm(`Deactivate ${targetAdmin.name}'s platform administrator account?`)) return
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
      try {
        const updatedRecord = onUpdateAdmin ? await onUpdateAdmin(targetAdmin.id, { isActive: false }) : null
        setStatusError('')
        onAdministratorsChange(updatedRecord
          ? administrators.map(item => item.id === targetAdmin.id ? updatedRecord : item)
          : result.administrators)
        onRecordAuditEvent({
          category: 'super_admins', action: 'administrator_deactivated', actor: admin,
          targetType: 'Platform Administrator', targetId: targetAdmin.id, targetName: targetAdmin.name,
          details: { status: 'Inactive' },
        })
      } catch (err: any) {
        setStatusError(err?.message || 'Unable to deactivate administrator.')
      }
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
    if (!window.confirm(`Permanently delete ${targetAdmin.name}'s Super Admin account? This cannot be undone.`)) return
    try {
      if (onDeleteAdmin) {
        await onDeleteAdmin(targetAdmin.id)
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
      setStatusError(err?.message || 'Unable to delete administrator from database.')
    }
  }

  if (form) {
    const isEditing = editingId !== null
    return (
      <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm sm:p-8">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">Platform Administration</p>
          <h2 className="mt-1 text-xl font-bold text-slate-900">{isEditing ? 'Edit Super Admin' : 'Add Super Admin'}</h2>
          <p className="mt-2 text-sm text-slate-600">Super Admin accounts are persisted directly in the PostgreSQL <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">users</code> table.</p>
        </div>
        <form onSubmit={submitForm} noValidate className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <AdminField label="First name" field="firstName" value={form.firstName ?? ''} error={errors.name} onChange={updateField} required />
            <AdminField label="Last name" field="lastName" value={form.lastName ?? ''} error={errors.lastName} onChange={updateField} />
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
                  className={`w-full rounded-xl border py-2.5 pl-3 pr-11 text-sm outline-none focus:ring-2 ${errors.password ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-indigo-500 focus:ring-indigo-500/15'}`}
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
              {isEditing && <p className="mt-1 text-xs text-slate-500">Leave blank to keep current password.</p>}
            </div>
            <div>
              <label htmlFor="platform-admin-gender" className="mb-1.5 block text-sm font-medium text-slate-700">Gender</label>
              <select
                id="platform-admin-gender"
                value={form.gender ?? ''}
                onChange={event => updateField('gender', event.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
              >
                <option value="">Not specified</option>
                <option value="Male">Male</option>
                <option value="Female">Female</option>
                <option value="Other">Other</option>
              </select>
            </div>
            <AdminField label="Supervision" field="supervision" value={form.supervision ?? ''} error={errors.supervision} onChange={updateField} />
            <AdminField label="Company name (optional)" field="companyName" value={form.companyName ?? ''} error={errors.companyName} onChange={updateField} />
            <AdminField label="City (optional)" field="city" value={form.city ?? ''} error={errors.city} onChange={updateField} />
            <AdminField label="State (optional)" field="state" value={form.state ?? ''} error={errors.state} onChange={updateField} />
            <AdminField label="Country (optional)" field="country" value={form.country ?? ''} error={errors.country} onChange={updateField} />
            <AdminField label="Pincode (optional)" field="pincode" value={form.pincode ?? ''} error={errors.pincode} onChange={updateField} />
          </div>
          {submitError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{submitError}</p>}
          <div className="flex justify-end gap-3 border-t border-slate-100 pt-4">
            <button type="button" onClick={() => { setForm(null); setEditingId(null); setSubmitError('') }} className="rounded-lg border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
            <button type="submit" disabled={isSubmitting} className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60">
              {isSubmitting ? 'Saving...' : isEditing ? 'Save Changes' : 'Create Administrator'}
            </button>
          </div>
        </form>
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Super Admin Management</h2>
          <p className="mt-1 text-sm text-slate-500">Manage platform administrator access.</p>
        </div>
        <button type="button" onClick={startAdd} className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700"><Plus size={17} /> Add Super Admin</button>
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
            <input type="search" aria-label="Search administrators" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name, email, or ID" className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15" />
          </label>
          <div role="group" aria-label="Filter administrators" className="flex flex-wrap gap-2">
            {(['All', 'Active', 'Inactive'] as const).map(option => (
              <button key={option} type="button" aria-pressed={filter === option} onClick={() => setFilter(option)} className={`rounded-lg px-3 py-2 text-sm font-medium ${filter === option ? 'bg-indigo-50 text-indigo-700 font-semibold' : 'text-slate-600 hover:bg-slate-50'}`}>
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
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-3">Administrator</th>
                  <th scope="col" className="px-4 py-3">ID</th>
                  <th scope="col" className="px-4 py-3">Email &amp; Location</th>
                  <th scope="col" className="px-4 py-3">Supervision</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleAdministrators.map(item => (
                  <tr key={item.id}>
                    <td className="px-4 py-4">
                      <div className="flex items-center gap-2 font-semibold text-slate-900">
                        {item.name}
                        {item.isOwner && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-violet-700">
                            <ShieldCheck size={12} /> Owner
                          </span>
                        )}
                      </div>
                      {item.companyName && <p className="mt-0.5 text-xs text-slate-500">{item.companyName}</p>}
                    </td>
                    <td className="px-4 py-4 font-mono text-xs text-slate-600">{item.id}</td>
                    <td className="px-4 py-4 text-slate-600">
                      <p>{item.email}</p>
                      {(item.city || item.state || item.country) && (
                        <p className="mt-0.5 text-xs text-slate-400">
                          {[item.city, item.state, item.country].filter(Boolean).join(', ')}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-4 text-slate-600">{item.supervision || '—'}</td>
                    <td className="px-4 py-4"><StatusBadge active={item.isActive} /></td>
                    <td className="px-4 py-4">
                      <div className="flex flex-wrap items-center gap-1">
                        <button type="button" aria-label={`Edit ${item.name}`} onClick={() => startEdit(item)} className="rounded-md p-2 text-slate-500 hover:bg-indigo-50 hover:text-indigo-700"><Pencil size={16} /></button>
                        {item.isOwner ? (
                          <span className="self-center px-2 text-xs font-medium text-slate-500">Owner protected</span>
                        ) : (
                          <>
                            <button type="button" onClick={() => void changeStatus(item)} className="rounded-md px-2 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100">
                              {item.isActive ? 'Deactivate' : 'Reactivate'}
                            </button>
                            {item.id !== admin.id && (
                              <button
                                type="button"
                                aria-label={`Delete ${item.name}`}
                                onClick={() => void deleteAdmin(item)}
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
      <input id={inputId} type={type} autoComplete={autoComplete} required={required} value={value} onChange={event => onChange(field, event.target.value)} aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined} className={`w-full rounded-xl border px-3 py-2.5 text-sm outline-none focus:ring-2 ${error ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-indigo-500 focus:ring-indigo-500/15'}`} />
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-700">{error}</p>}
    </div>
  )
}

function Count({ label, value }: { label: string; value: number }) {
  return <article className="rounded-2xl border border-slate-200/80 bg-white px-5 py-4 shadow-sm"><p className="text-xs font-medium text-slate-500">{label}</p><p className="mt-1 text-2xl font-bold text-slate-900">{value}</p></article>
}

function StatusBadge({ active }: { active: boolean }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>{active ? 'Active' : 'Inactive'}</span>
}
