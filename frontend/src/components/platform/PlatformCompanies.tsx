import { useMemo, useState, type FormEvent } from 'react'
import { ArrowLeft, Building2, Eye, EyeOff, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import {
  createPlatformCompanyId,
  normalizePlatformCompanyInput,
  validatePlatformCompany,
  type PlatformCompany,
  type PlatformCompanyErrors,
  type PlatformCompanyInput,
  type PlatformCompanyStatus,
} from '../../data/platformCompanies'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { NewPlatformAuditEvent } from '../../data/platformAuditLogs'
import { formatPlatformDate, type PlatformDateFormat } from '../../data/platformSettings'
import {
  createPlatformCompanyAdminInvitation,
  getPlatformCompanyAdminInvitationStatus,
  resendPlatformCompanyAdminInvitation,
  validatePlatformCompanyAdminInvitation,
  type PlatformCompanyAdminInvitation,
  type PlatformCompanyAdminInvitationErrors,
  type PlatformCompanyAdminInvitationInput,
  type PlatformCompanyAdminInvitationStatus,
} from '../../data/platformCompanyInvitations'
import type { CompanyAdminInvitationDelivery } from '../../api/client'

type PlatformCompaniesProps = {
  admin: PlatformAdmin
  companies: PlatformCompany[]
  invitations: PlatformCompanyAdminInvitation[]
  onInvitationsChange: (invitations: PlatformCompanyAdminInvitation[]) => void
  invitationValidityDays: number
  onCompaniesChange: (companies: PlatformCompany[]) => void
  onCreateCompany?: (input: PlatformCompanyInput) => Promise<PlatformCompany>
  onUpdateCompany?: (companyId: string, input: PlatformCompanyInput) => Promise<PlatformCompany>
  onToggleCompanyStatus?: (company: PlatformCompany, nextActive: boolean) => Promise<PlatformCompany>
  onDeleteCompany?: (company: PlatformCompany) => Promise<void>
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
  dateFormat?: PlatformDateFormat
  now?: () => Date
  onSendInvitation?: (input: PlatformCompanyAdminInvitationInput) => Promise<CompanyAdminInvitationDelivery>
}

type CompanyFilter = 'All' | PlatformCompanyStatus
type CompanyView = { type: 'list' } | { type: 'details'; companyId: string }

const EMPTY_FORM: PlatformCompanyInput = {
  name: '',
  code: '',
  industry: 'warehouse',
  contactPerson: '',
  contactEmail: '',
  contactPhone: '',
  address: '',
  password: '',
}
const EMPTY_INVITATION: PlatformCompanyAdminInvitationInput = { inviteeName: '', inviteeEmail: '' }

function toInput(company: PlatformCompany): PlatformCompanyInput {
  return {
    name: company.name,
    code: company.code,
    industry: company.industry || 'warehouse',
    contactPerson: company.contactPerson,
    contactEmail: company.contactEmail,
    contactPhone: company.contactPhone ?? '',
    address: company.address ?? '',
    password: '',
  }
}

export default function PlatformCompanies({ admin, companies, invitations, onInvitationsChange, invitationValidityDays, onCompaniesChange, onCreateCompany, onUpdateCompany, onToggleCompanyStatus, onDeleteCompany, onRecordAuditEvent, dateFormat = 'YYYY-MM-DD', now = () => new Date(), onSendInvitation }: PlatformCompaniesProps) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<CompanyFilter>('All')
  const [view, setView] = useState<CompanyView>({ type: 'list' })
  const [form, setForm] = useState<PlatformCompanyInput | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [errors, setErrors] = useState<PlatformCompanyErrors>({})
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [invitationInput, setInvitationInput] = useState<PlatformCompanyAdminInvitationInput | null>(null)
  const [invitationErrors, setInvitationErrors] = useState<PlatformCompanyAdminInvitationErrors>({})

  const counts = useMemo(() => ({
    total: companies.length,
    active: companies.filter(company => company.status === 'Active').length,
    inactive: companies.filter(company => company.status === 'Inactive').length,
  }), [companies])

  const visibleCompanies = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase()
    return companies.filter(company => {
      const matchesFilter = filter === 'All' || company.status === filter
      const matchesQuery = !normalizedQuery || [company.name, company.code, company.contactEmail]
        .some(value => value.toLowerCase().includes(normalizedQuery))
      return matchesFilter && matchesQuery
    })
  }, [companies, filter, query])

  const selectedCompany = view.type === 'details'
    ? companies.find(company => company.id === view.companyId) ?? null
    : null

  function startAdd() {
    setEditingId(null)
    setErrors({})
    setSubmitError('')
    setShowPassword(false)
    setForm({ ...EMPTY_FORM })
  }

  function startEdit(company: PlatformCompany) {
    setEditingId(company.id)
    setErrors({})
    setSubmitError('')
    setShowPassword(false)
    setForm(toInput(company))
    setView({ type: 'list' })
  }

  function updateField(field: keyof PlatformCompanyInput, value: string) {
    setForm(current => current ? { ...current, [field]: value } : current)
    setErrors(current => ({ ...current, [field]: undefined }))
    if (submitError) setSubmitError('')
  }

  async function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!form) return
    const validationErrors = validatePlatformCompany(form, companies, editingId ?? undefined)
    setErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) return

    const normalized = normalizePlatformCompanyInput(form)
    setSubmitError('')
    setIsSubmitting(true)
    try {
      if (editingId) {
        const existing = companies.find(company => company.id === editingId)
        if (!existing) return
        const changedFields = (Object.keys(normalized) as (keyof typeof normalized)[])
          .filter(field =>
            field === 'password'
              ? Boolean(normalized.password)
              : (existing[field] ?? '') !== (normalized[field] ?? ''),
          )
        const updatedCompany = onUpdateCompany
          ? await onUpdateCompany(editingId, normalized)
          : { ...existing, ...normalized }
        onCompaniesChange(companies.map(company => company.id === editingId ? updatedCompany : company))
        onRecordAuditEvent({
          category: 'companies', action: 'company_edited', actor: admin,
          targetType: 'Company', targetId: updatedCompany.id, targetName: updatedCompany.name,
          details: { changedFields: changedFields.join(', ') || 'No fields changed' },
        })
      } else {
        const { password: _omitPassword, ...companyData } = normalized
        const createdCompany: PlatformCompany = onCreateCompany
          ? await onCreateCompany(normalized)
          : {
            ...companyData,
            id: createPlatformCompanyId(),
            status: 'Active',
            createdDate: new Date().toISOString().slice(0, 10),
          }
        onCompaniesChange([createdCompany, ...companies])
        onRecordAuditEvent({
          category: 'companies', action: 'company_created', actor: admin,
          targetType: 'Company', targetId: createdCompany.id, targetName: createdCompany.name,
          details: { code: createdCompany.code, contactEmail: createdCompany.contactEmail },
        })
        setQuery('')
        setFilter('All')
      }
      setForm(null)
      setEditingId(null)
    } catch (err: any) {
      setSubmitError(err?.message || 'Unable to save company to database.')
    } finally {
      setIsSubmitting(false)
    }
  }

  async function changeStatus(company: PlatformCompany) {
    const nextStatus: PlatformCompanyStatus = company.status === 'Active' ? 'Inactive' : 'Active'
    const verb = nextStatus === 'Inactive' ? 'deactivate' : 'reactivate'
    if (!window.confirm(`Are you sure you want to ${verb} ${company.name}?`)) return
    try {
      const updated = onToggleCompanyStatus
        ? await onToggleCompanyStatus(company, nextStatus === 'Active')
        : { ...company, status: nextStatus }
      onCompaniesChange(companies.map(item => item.id === company.id ? updated : item))
      onRecordAuditEvent({
        category: 'companies', action: nextStatus === 'Inactive' ? 'company_deactivated' : 'company_reactivated',
        actor: admin, targetType: 'Company', targetId: company.id, targetName: company.name,
        details: { previousStatus: company.status, status: nextStatus },
      })
    } catch (err: any) {
      window.alert(err?.message || 'Unable to update company status.')
    }
  }

  async function deleteCompany(company: PlatformCompany) {
    if (!window.confirm(`Permanently delete ${company.name} (${company.code})? This cannot be undone.`)) return
    try {
      if (onDeleteCompany) {
        await onDeleteCompany(company)
      }
      onCompaniesChange(companies.filter(item => item.id !== company.id))
      onRecordAuditEvent({
        category: 'companies',
        action: 'company_deleted',
        actor: admin,
        targetType: 'Company',
        targetId: company.id,
        targetName: company.name,
        details: { code: company.code },
      })
      if (view.type === 'details' && view.companyId === company.id) {
        setView({ type: 'list' })
      }
      if (editingId === company.id) {
        setForm(null)
        setEditingId(null)
      }
    } catch (err: any) {
      window.alert(err?.message || 'Unable to delete company from database.')
    }
  }

  async function createInvitation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedCompany || !invitationInput) return
    const validationErrors = validatePlatformCompanyAdminInvitation(invitationInput)
    setInvitationErrors(validationErrors)
    if (Object.keys(validationErrors).length > 0) return

    const invitation = createPlatformCompanyAdminInvitation(
      { id: selectedCompany.id, name: selectedCompany.name }, invitationInput, invitationValidityDays, now(),
    )

    const delivery = onSendInvitation
      ? await onSendInvitation({ inviteeName: invitationInput.inviteeName, inviteeEmail: invitationInput.inviteeEmail })
      : null
    // Prefer the backend-reported expiry of the persisted token over the
    // locally computed one so the displayed expiry is always the real one.
    const finalInvitation: PlatformCompanyAdminInvitation = delivery
      ? {
          ...invitation,
          status: (delivery.success ? 'Sent' : 'DeliveryFailed') as PlatformCompanyAdminInvitationStatus,
          ...(delivery.expires_at ? { expiresAt: delivery.expires_at } : {}),
        }
      : invitation

    onInvitationsChange([finalInvitation, ...invitations])
    onRecordAuditEvent({
      category: 'company_invitations', action: 'company_admin_invitation_created', actor: admin,
      targetType: 'Company Admin Invitation', targetId: invitation.id,
      targetName: `${selectedCompany.name} — ${invitation.inviteeName}`,
      timestamp: invitation.createdAt,
      details: {
        companyId: selectedCompany.id,
        companyName: selectedCompany.name,
        inviteeName: invitation.inviteeName,
        inviteeEmail: invitation.inviteeEmail,
        expiresAt: finalInvitation.expiresAt,
        validityDays: invitationValidityDays,
        delivery: delivery ? (delivery.success ? 'Sent' : 'Failed') : 'Not sent',
        deliveryError: delivery?.error ?? null,
      },
    })
    setInvitationInput(null)
    setInvitationErrors({})
  }

  async function resendInvitation(invitation: PlatformCompanyAdminInvitation) {
    const resentAt = now()
    const delivery = onSendInvitation
      ? await onSendInvitation({ inviteeName: invitation.inviteeName, inviteeEmail: invitation.inviteeEmail })
      : null
    const updatedInvitation: PlatformCompanyAdminInvitation = {
      ...resendPlatformCompanyAdminInvitation(invitation, resentAt, delivery?.expires_at),
      status: delivery ? (delivery.success ? 'Resent' : 'DeliveryFailed') as PlatformCompanyAdminInvitationStatus : invitation.status,
    }
    onInvitationsChange(invitations.map(item => item.id === invitation.id ? updatedInvitation : item))
    onRecordAuditEvent({
      category: 'company_invitations', action: 'company_admin_invitation_resent', actor: admin,
      targetType: 'Company Admin Invitation', targetId: invitation.id,
      targetName: `${invitation.companyName} — ${invitation.inviteeName}`,
      timestamp: updatedInvitation.lastResentAt ?? resentAt,
      details: {
        companyId: invitation.companyId,
        companyName: invitation.companyName,
        inviteeName: invitation.inviteeName,
        inviteeEmail: invitation.inviteeEmail,
        expiresAt: updatedInvitation.expiresAt,
        expiryRefreshed: Boolean(delivery?.expires_at),
        delivery: delivery ? (delivery.success ? 'Sent' : 'Failed') : 'Not sent',
        deliveryError: delivery?.error ?? null,
      },
    })
  }

  if (form) {
    const isEditing = editingId !== null
    return (
      <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="mb-6 flex items-start gap-3">
          <button type="button" aria-label="Return to companies" onClick={() => { setForm(null); setEditingId(null) }} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100">
            <ArrowLeft size={19} />
          </button>
          <div>
            <h2 className="text-xl font-bold text-slate-900">{isEditing ? 'Edit Company' : 'Add Company'}</h2>
            <p className="mt-1 text-sm text-slate-500">Company details are persisted to PostgreSQL.</p>
          </div>
        </div>
        <form onSubmit={submitForm} noValidate className="grid gap-5 sm:grid-cols-2">
          <Field label="Company name" field="name" value={form.name} error={errors.name} onChange={updateField} required />
          <Field label="Company code" field="code" value={form.code} error={errors.code} onChange={updateField} required />
          <Field label="Contact person" field="contactPerson" value={form.contactPerson} error={errors.contactPerson} onChange={updateField} required />
          <Field label="Contact email" field="contactEmail" value={form.contactEmail} error={errors.contactEmail} onChange={updateField} required type="email" />
          <div>
            <label htmlFor="platform-company-password" className="block text-sm font-medium text-slate-700">
              {isEditing ? 'Admin password (optional)' : 'Admin password'}
            </label>
            <div className="relative mt-1">
              <input
                id="platform-company-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                required={!isEditing}
                value={form.password ?? ''}
                onChange={event => updateField('password', event.target.value)}
                placeholder={isEditing ? 'Leave blank to keep current password' : 'Minimum 6 characters'}
                aria-invalid={Boolean(errors.password)}
                aria-describedby={errors.password ? 'platform-company-password-error' : undefined}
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
            {errors.password && (
              <p id="platform-company-password-error" role="alert" className="mt-1.5 text-xs text-red-700">
                {errors.password}
              </p>
            )}
          </div>
          <Field label="Contact phone (optional)" field="contactPhone" value={form.contactPhone ?? ''} error={errors.contactPhone} onChange={updateField} />
          <Field label="Address (optional)" field="address" value={form.address ?? ''} error={errors.address} onChange={updateField} />
          <label className="block text-sm font-medium text-slate-700 sm:col-span-2">
            Industry
            <select
              aria-label="Industry"
              value={form.industry || 'warehouse'}
              onChange={event => updateField('industry', event.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
            >
              <option value="warehouse">Warehouse</option>
              <option value="construction">Construction</option>
            </select>
          </label>
          {submitError && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 sm:col-span-2">
              {submitError}
            </p>
          )}
          <div className="flex flex-wrap justify-between gap-3 sm:col-span-2">
            <div>
              {isEditing && editingId && (() => {
                const editingCompany = companies.find(c => c.id === editingId)
                return editingCompany ? (
                  <button
                    type="button"
                    onClick={() => void deleteCompany(editingCompany)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm font-semibold text-red-700 hover:bg-red-100"
                  >
                    <Trash2 size={15} />
                    Delete Company
                  </button>
                ) : null
              })()}
            </div>
            <div className="flex flex-wrap gap-3">
              <button type="button" onClick={() => { setForm(null); setEditingId(null); setSubmitError('') }} className="rounded-lg border border-slate-200 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
              <button type="submit" disabled={isSubmitting} className="rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60">
                {isSubmitting ? 'Saving...' : isEditing ? 'Save Changes' : 'Create Company'}
              </button>
            </div>
          </div>
        </form>
      </section>
    )
  }

  if (selectedCompany) {
    const details: Array<[string, string]> = [
      ['Company name', selectedCompany.name],
      ['Company code', selectedCompany.code],
      ['Industry', (selectedCompany.industry || 'warehouse').replace(/^\w/, c => c.toUpperCase())],
      ['Contact person', selectedCompany.contactPerson],
      ['Contact email', selectedCompany.contactEmail],
      ['Contact phone', selectedCompany.contactPhone || 'Not provided'],
      ['Address', selectedCompany.address || 'Not provided'],
      ['Status', selectedCompany.status],
      ['Created date', formatPlatformDate(selectedCompany.createdDate, dateFormat)],
    ]
    return (
      <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <button type="button" onClick={() => setView({ type: 'list' })} className="mb-6 inline-flex items-center gap-2 rounded-lg px-2 py-2 text-sm font-semibold text-indigo-700 hover:bg-indigo-50">
          <ArrowLeft size={17} /> Back to companies
        </button>
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600"><Building2 size={22} /></span>
            <div>
              <h2 className="text-xl font-bold text-slate-900">{selectedCompany.name}</h2>
              <p className="text-sm text-slate-500">Company details</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void deleteCompany(selectedCompany)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-semibold text-red-700 hover:bg-red-100"
          >
            <Trash2 size={15} /> Delete
          </button>
        </div>
        <dl className="grid gap-x-8 sm:grid-cols-2">
          {details.map(([label, value]) => (
            <div key={label} className="border-t border-slate-100 py-4">
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
              <dd className="mt-1 break-words text-sm font-medium text-slate-900">{value}</dd>
            </div>
          ))}
        </dl>
        <section className="mt-6 border-t border-slate-200 pt-5" aria-labelledby="company-admin-invitations-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 id="company-admin-invitations-heading" className="font-semibold text-slate-900">Company Admin Invitations</h3>
              <p className="mt-1 text-xs text-slate-500">Invitations are delivered to the invitee by email. Delivery status is tracked here.</p>
            </div>
            {!invitationInput && <button type="button" onClick={() => { setInvitationInput({ ...EMPTY_INVITATION }); setInvitationErrors({}) }} className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white hover:bg-blue-700">Invite Company Admin</button>}
          </div>
          {invitationInput && (
            <form onSubmit={createInvitation} noValidate className="mt-4 grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2">
              <InvitationField label="Invitee name" value={invitationInput.inviteeName} error={invitationErrors.inviteeName} onChange={value => setInvitationInput(current => current ? { ...current, inviteeName: value } : current)} />
              <InvitationField label="Invitee email" type="email" value={invitationInput.inviteeEmail} error={invitationErrors.inviteeEmail} onChange={value => setInvitationInput(current => current ? { ...current, inviteeEmail: value } : current)} />
              <p className="text-xs text-slate-500 sm:col-span-2">This invitation will expire after {invitationValidityDays} days. The invitee sets a secure password to activate the Company Admin account.</p>
              <div className="flex justify-end gap-2 sm:col-span-2">
                <button type="button" onClick={() => setInvitationInput(null)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700">Cancel</button>
                <button type="submit" className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white">Create Invitation</button>
              </div>
            </form>
          )}
          {invitations.filter(invitation => invitation.companyId === selectedCompany.id).length === 0 ? (
            <p className="mt-4 rounded-lg bg-slate-50 px-4 py-5 text-sm text-slate-500">No invitations have been recorded for this company.</p>
          ) : (
            <ul className="mt-4 space-y-3">
              {invitations.filter(invitation => invitation.companyId === selectedCompany.id).map(invitation => (
                <li key={invitation.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <p className="font-semibold text-slate-900">{invitation.inviteeName}</p>
                      <p className="text-sm text-slate-600">{invitation.inviteeEmail}</p>
                      <p className="mt-1 break-all font-mono text-[11px] text-slate-400">Invitation ID: {invitation.id}</p>
                      <p className="mt-2 text-xs text-slate-500">Status: {getPlatformCompanyAdminInvitationStatus(invitation, now())}</p>
                      <p className="text-xs text-slate-500">Expires: {formatPlatformDate(invitation.expiresAt, dateFormat)}</p>
                      {invitation.lastResentAt && <p className="text-xs text-slate-500">Last resend: {formatPlatformDate(invitation.lastResentAt, dateFormat)} · {invitation.lastResendExpiryRefreshed ? 'expiry refreshed with the new link' : 'expiry unchanged'}</p>}
                    </div>
                    <button type="button" onClick={() => { void resendInvitation(invitation) }} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Resend</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">Companies</h2>
          <p className="mt-1 text-sm text-slate-500">Manage registered companies on the SiteSense platform.</p>
        </div>
        <button type="button" onClick={startAdd} className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700">
          <Plus size={17} /> Add Company
        </button>
      </section>

      <section aria-label="Company counts" className="grid gap-3 sm:grid-cols-3">
        <Count label="Total Companies" value={counts.total} />
        <Count label="Active Companies" value={counts.active} />
        <Count label="Inactive Companies" value={counts.inactive} />
      </section>

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <label className="relative block w-full sm:max-w-sm">
            <span className="sr-only">Search companies by name, code, or contact email</span>
            <Search size={17} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input aria-label="Search companies" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name, code, or email" className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15" />
          </label>
          <div role="group" aria-label="Filter companies" className="flex flex-wrap gap-2">
            {(['All', 'Active', 'Inactive'] as const).map(option => (
              <button key={option} type="button" aria-pressed={filter === option} onClick={() => setFilter(option)} className={`rounded-lg px-3 py-2 text-sm font-medium ${filter === option ? 'bg-indigo-50 text-indigo-700 font-semibold' : 'text-slate-600 hover:bg-slate-50'}`}>
                {option} {option === 'All' ? counts.total : option === 'Active' ? counts.active : counts.inactive}
              </button>
            ))}
          </div>
        </div>

        {visibleCompanies.length === 0 ? (
          <div className="px-6 py-16 text-center">
            <Building2 size={28} className="mx-auto text-slate-300" />
            <h3 className="mt-3 font-semibold text-slate-800">No companies found</h3>
            <p className="mt-1 text-sm text-slate-500">Try another search or filter.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-3">Company</th>
                  <th scope="col" className="px-4 py-3">Code</th>
                  <th scope="col" className="px-4 py-3">Contact person</th>
                  <th scope="col" className="px-4 py-3">Contact email</th>
                  <th scope="col" className="px-4 py-3">Status</th>
                  <th scope="col" className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleCompanies.map(company => (
                  <tr key={company.id}>
                    <td className="px-4 py-4 font-semibold text-slate-900">{company.name}</td>
                    <td className="px-4 py-4 font-mono text-xs text-slate-600">{company.code}</td>
                    <td className="px-4 py-4 text-slate-700">{company.contactPerson}</td>
                    <td className="px-4 py-4 text-slate-600">{company.contactEmail}</td>
                    <td className="px-4 py-4"><StatusBadge status={company.status} /></td>
                    <td className="px-4 py-4">
                      <div className="flex flex-wrap gap-1">
                        <button type="button" aria-label={`View ${company.name}`} onClick={() => setView({ type: 'details', companyId: company.id })} className="rounded-md p-2 text-slate-500 hover:bg-indigo-50 hover:text-indigo-700"><Eye size={16} /></button>
                        <button type="button" aria-label={`Edit ${company.name}`} onClick={() => startEdit(company)} className="rounded-md p-2 text-slate-500 hover:bg-indigo-50 hover:text-indigo-700"><Pencil size={16} /></button>
                        <button type="button" onClick={() => changeStatus(company)} className="rounded-md px-2 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100">
                          {company.status === 'Active' ? 'Deactivate' : 'Reactivate'}
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${company.name}`}
                          onClick={() => void deleteCompany(company)}
                          className="rounded-md p-2 text-red-600 hover:bg-red-50"
                        >
                          <Trash2 size={16} />
                        </button>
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

type FieldProps = {
  label: string
  field: keyof PlatformCompanyInput
  value: string
  error?: string
  onChange: (field: keyof PlatformCompanyInput, value: string) => void
  required?: boolean
  type?: 'text' | 'email'
}

function InvitationField({ label, value, error, type = 'text', onChange }: {
  label: string
  value: string
  error?: string
  type?: 'text' | 'email'
  onChange: (value: string) => void
}) {
  const inputId = `company-admin-invitation-${label.toLowerCase().replace(/\s+/g, '-')}`
  const errorId = `${inputId}-error`
  return (
    <div>
      <label htmlFor={inputId} className="mb-1.5 block text-sm font-medium text-slate-700">{label}</label>
      <input id={inputId} type={type} value={value} onChange={event => onChange(event.target.value)} aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined} className={`w-full rounded-lg border px-3 py-2.5 text-sm outline-none focus:ring-2 ${error ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-blue-500 focus:ring-blue-500/10'}`} />
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-700">{error}</p>}
    </div>
  )
}

function Field({ label, field, value, error, onChange, required = false, type = 'text' }: FieldProps) {
  const inputId = `platform-company-${field}`
  const errorId = `${inputId}-error`
  return (
    <div>
      <label htmlFor={inputId} className="mb-1.5 block text-sm font-medium text-slate-700">{label}</label>
      <input
        id={inputId}
        type={type}
        required={required}
        value={value}
        onChange={event => onChange(field, event.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : undefined}
        className={`w-full rounded-xl border px-3 py-2.5 text-sm outline-none focus:ring-2 ${error ? 'border-red-400 focus:border-red-500 focus:ring-red-500/10' : 'border-slate-200 focus:border-indigo-500 focus:ring-indigo-500/15'}`}
      />
      {error && <p id={errorId} role="alert" className="mt-1.5 text-xs text-red-700">{error}</p>}
    </div>
  )
}

function Count({ label, value }: { label: string; value: number }) {
  return (
    <article className="rounded-2xl border border-slate-200/80 bg-white px-5 py-4 shadow-sm">
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-bold text-slate-900">{value}</p>
    </article>
  )
}

function StatusBadge({ status }: { status: PlatformCompanyStatus }) {
  return (
    <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${status === 'Active' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'}`}>
      {status}
    </span>
  )
}
