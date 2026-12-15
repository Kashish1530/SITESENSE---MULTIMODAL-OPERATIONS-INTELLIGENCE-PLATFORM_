import { ArrowLeft, Building2, Eye, EyeOff, Mail, Pencil, Plus, RefreshCw, Search, ShieldCheck, Trash2, Users } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import type { CompanyAdminInvitationDelivery } from '../../api/client'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { NewPlatformAuditEvent } from '../../data/platformAuditLogs'
import {
  createPlatformCompanyId,
  normalizePlatformCompanyInput,
  validatePlatformCompany,
  type PlatformAdminCandidate,
  type PlatformCompany,
  type PlatformCompanyInput,
} from '../../data/platformCompanies'
import {
  createPlatformCompanyAdminInvitation,
  getPlatformCompanyAdminInvitationStatus,
  resendPlatformCompanyAdminInvitation,
  type PlatformCompanyAdminInvitation,
  type PlatformCompanyAdminInvitationInput,
  type PlatformCompanyAdminInvitationStatus,
} from '../../data/platformCompanyInvitations'
import { formatPlatformDate, formatPlatformDateTime, type PlatformDateFormat } from '../../data/platformSettings'
import LocationFields from '../common/LocationFields'

type Props = {
  admin: PlatformAdmin
  companies: PlatformCompany[]
  adminUsers?: PlatformAdminCandidate[]
  invitations: PlatformCompanyAdminInvitation[]
  onInvitationsChange: (invitations: PlatformCompanyAdminInvitation[]) => void
  invitationValidityDays: number
  now?: () => Date
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
  onCompaniesChange: (companies: PlatformCompany[]) => void
  dateFormat: PlatformDateFormat
  onSendInvitation?: (input: PlatformCompanyAdminInvitationInput) => Promise<CompanyAdminInvitationDelivery>
  isSynced?: boolean
  onCreateCompany?: (input: PlatformCompanyInput) => Promise<PlatformCompany>
  onUpdateCompany?: (companyId: string, input: PlatformCompanyInput) => Promise<PlatformCompany>
  onDeleteCompany?: (company: PlatformCompany) => Promise<void>
  onRefreshInvitations?: () => Promise<void>
}

type CompanyForm = {
  name: string
  code: string
  userId: string
  contactPerson: string
  contactEmail: string
  password: string
  country: string
  state: string
  city: string
  pincode: string
}

type InviteForm = { inviteeName: string; inviteeEmail: string }
type ModalMode = { type: 'add' } | { type: 'edit'; company: PlatformCompany } | null

const EMPTY_FORM: CompanyForm = {
  name: '',
  code: '',
  userId: '',
  contactPerson: '',
  contactEmail: '',
  password: '',
  country: '',
  state: '',
  city: '',
  pincode: '',
}

const EMPTY_INVITE_FORM: InviteForm = { inviteeName: '', inviteeEmail: '' }
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

function toForm(company: PlatformCompany): CompanyForm {
  return {
    name: company.name,
    code: company.code,
    userId: company.userId ?? '',
    contactPerson: company.contactPerson,
    contactEmail: company.contactEmail,
    password: '',
    country: company.country ?? '',
    state: company.state ?? '',
    city: company.city ?? '',
    pincode: company.pincode ?? '',
  }
}

function toInput(form: CompanyForm): PlatformCompanyInput {
  return {
    name: form.name,
    code: form.code,
    userId: form.userId || null,
    contactPerson: form.contactPerson,
    contactEmail: form.contactEmail,
    ...(form.password.trim() ? { password: form.password } : {}),
    country: form.country,
    state: form.state,
    city: form.city,
    pincode: form.pincode,
  }
}

function formatSerialNo(serialNo?: number | null, fallbackIndex?: number): string {
  const num = serialNo ?? fallbackIndex
  if (num == null) return '—'
  return `#${String(num).padStart(3, '0')}`
}

function Field({ label, value, error, onChange, type = 'text', placeholder }: {
  label: string; value: string; error?: string; onChange: (value: string) => void; type?: string; placeholder?: string
}) {
  return (
    <label className="block">
      <span className="text-sm font-medium text-slate-700">{label}</span>
      <input
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={e => onChange(e.target.value)}
        className="mt-1.5 w-full rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-blue-500"
      />
      {error && <span className="mt-1 block text-xs font-medium text-red-600">{error}</span>}
    </label>
  )
}

function CountCard({ label, value, icon: Icon }: { label: string; value: number; icon: typeof Building2 }) {
  return (
    <article className="flex items-center justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div>
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <p className="mt-2 text-2xl font-bold text-slate-900">{value}</p>
      </div>
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
        <Icon size={20} />
      </span>
    </article>
  )
}

const INVITATION_STATUS_LABELS: Record<PlatformCompanyAdminInvitationStatus, string> = {
  Pending: 'Pending',
  Sent: 'Sent',
  Resent: 'Resent',
  DeliveryFailed: 'Delivery failed',
  Expired: 'Expired',
  Accepted: 'Accepted',
  Revoked: 'Revoked',
}

function InvitationBadge({ status }: { status: PlatformCompanyAdminInvitationStatus }) {
  const tone = status === 'DeliveryFailed'
    ? 'bg-red-50 text-red-700'
    : status === 'Resent'
      ? 'bg-blue-50 text-blue-700'
      : status === 'Sent' || status === 'Accepted'
        ? 'bg-emerald-50 text-emerald-700'
        : 'bg-amber-50 text-amber-800'
  return <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${tone}`}>Status: {INVITATION_STATUS_LABELS[status] ?? status}</span>
}

export default function PlatformCompanies({
  admin,
  companies,
  adminUsers = [],
  invitations,
  onInvitationsChange,
  invitationValidityDays,
  now = () => new Date(),
  onRecordAuditEvent,
  onCompaniesChange,
  dateFormat,
  onSendInvitation,
  isSynced = false,
  onCreateCompany,
  onUpdateCompany,
  onDeleteCompany,
  onRefreshInvitations,
}: Props) {
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [modal, setModal] = useState<ModalMode>(null)
  const [form, setForm] = useState<CompanyForm>(EMPTY_FORM)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formNotice, setFormNotice] = useState('')
  const [companyNotice, setCompanyNotice] = useState<{ tone: 'success' | 'warning'; text: string } | null>(null)
  const [savingCompany, setSavingCompany] = useState(false)
  const [showPassword, setShowPassword] = useState(false)
  const [inviteOpen, setInviteOpen] = useState(false)
  const [inviteForm, setInviteForm] = useState<InviteForm>(EMPTY_INVITE_FORM)
  const [inviteErrors, setInviteErrors] = useState<Record<string, string>>({})
  const [resendingId, setResendingId] = useState<string | null>(null)
  const [sendingInvite, setSendingInvite] = useState(false)
  const [deliveryErrors, setDeliveryErrors] = useState<Record<string, string | null>>({})
  const [resendFeedback, setResendFeedback] = useState<Record<string, { refreshed: boolean }>>({})

  const query = search.trim().toLowerCase()
  const filteredCompanies = companies.filter(company => {
    const serialText = formatSerialNo(company.serialNo).toLowerCase()
    const haystack = [
      serialText,
      company.name,
      company.code,
      company.contactPerson,
      company.contactEmail,
      company.country ?? '',
      company.state ?? '',
      company.city ?? '',
      company.pincode ?? '',
    ].join(' ').toLowerCase()
    return !query || haystack.includes(query)
  })

  const selectedCompany = companies.find(company => company.id === selectedId) ?? null
  const companyInvitations = selectedCompany
    ? invitations.filter(invitation => invitation.companyId === selectedCompany.id)
    : []

  function startAdd() {
    setForm(EMPTY_FORM)
    setErrors({})
    setFormNotice('')
    setShowPassword(false)
    setModal({ type: 'add' })
  }

  function startEdit(company: PlatformCompany) {
    setForm(toForm(company))
    setErrors({})
    setFormNotice('')
    setShowPassword(false)
    setModal({ type: 'edit', company })
  }

  async function deleteCompany(company: PlatformCompany) {
    if (!window.confirm(`Archive "${company.name}"? The company, its users, and its sites will be marked inactive and preserved.`)) return
    try {
      if (isSynced && onDeleteCompany) {
        await onDeleteCompany(company)
      }
      onCompaniesChange(companies.filter(item => item.id !== company.id))
      if (selectedId === company.id) setSelectedId(null)
      if (modal?.type === 'edit' && modal.company.id === company.id) setModal(null)
      setCompanyNotice({ tone: 'success', text: `Company "${company.name}" and its users and sites were archived.` })
      if (!isSynced) {
        onRecordAuditEvent({
          category: 'companies',
          action: 'company_deleted',
          actor: admin,
          targetType: 'Company',
          targetId: company.id,
          targetName: company.name,
          details: { code: company.code },
        })
      }
    } catch (err: any) {
      setCompanyNotice({ tone: 'warning', text: err?.message || 'Unable to delete company.' })
    }
  }

  function handleSelectAdminUser(selectedUserId: string) {
    if (!selectedUserId) {
      setForm(current => ({ ...current, userId: '' }))
      return
    }
    const matchedAdmin = adminUsers.find(u => u.id === selectedUserId)
    if (!matchedAdmin) {
      setForm(current => ({ ...current, userId: selectedUserId }))
      return
    }
    setForm(current => ({
      ...current,
      userId: matchedAdmin.id,
      contactPerson: matchedAdmin.name || current.contactPerson,
      contactEmail: matchedAdmin.email || current.contactEmail,
      country: matchedAdmin.country ?? current.country,
      state: matchedAdmin.state ?? current.state,
      city: matchedAdmin.city ?? current.city,
      pincode: matchedAdmin.pincode ?? current.pincode,
    }))
    setErrors(current => {
      const next = { ...current }
      delete next.contactPerson
      delete next.contactEmail
      return next
    })
  }

  async function submitForm(event: FormEvent) {
    event.preventDefault()
    const input = toInput(form)
    const nextErrors = validatePlatformCompany(input, companies, modal?.type === 'edit' ? modal.company.id : undefined)
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors)
      return
    }

    const normalized = normalizePlatformCompanyInput(input)
    setFormNotice('')
    setSavingCompany(true)
    try {
      if (isSynced && modal?.type === 'add' && onCreateCompany) {
        const created = await onCreateCompany(normalized)
        onCompaniesChange([created, ...companies])
        if (created.emailDeliveryStatus === 'sent') {
          setCompanyNotice({
            tone: 'success',
            text: `Company "${created.name}" created. User ID and password were emailed via SMTP to ${created.emailDeliveryRecipient || created.contactEmail}.`,
          })
        } else if (created.emailDeliveryStatus === 'failed') {
          setCompanyNotice({
            tone: 'warning',
            text: `Company "${created.name}" created, but sending credentials to ${created.emailDeliveryRecipient || created.contactEmail} failed: ${created.emailDeliveryError || 'Check SMTP settings.'}`,
          })
        } else {
          setCompanyNotice(null)
        }
        setModal(null)
        return
      }
      if (isSynced && modal?.type === 'edit' && onUpdateCompany) {
        const updated = await onUpdateCompany(modal.company.id, normalized)
        onCompaniesChange(companies.map(company => company.id === updated.id ? updated : company))
        setModal(null)
        return
      }
    } catch (err: any) {
      setFormNotice(err?.message || 'Unable to save company record to PostgreSQL.')
      return
    } finally {
      setSavingCompany(false)
    }

    if (modal?.type === 'add') {
      const nextSerial = companies.reduce((m, c) => Math.max(m, c.serialNo ?? 0), 0) + 1
      const created: PlatformCompany = {
        id: createPlatformCompanyId(),
        serialNo: nextSerial,
        ...normalized,
        createdDate: now().toISOString().slice(0, 10),
        siteCount: 0,
      }
      onCompaniesChange([created, ...companies])
      onRecordAuditEvent({
        category: 'companies',
        action: 'company_created',
        actor: admin,
        targetType: 'Company',
        targetId: created.id,
        targetName: created.name,
        details: { code: created.code, contactEmail: created.contactEmail, userId: created.userId ?? null },
      })
    } else if (modal?.type === 'edit') {
      const { password: _omitPassword, ...companyUpdates } = normalized
      const changedFields = (Object.keys(normalized) as Array<keyof PlatformCompanyInput>)
        .filter(key =>
          key === 'password'
            ? Boolean(normalized.password)
            : (modal.company[key] ?? '') !== (normalized[key] ?? ''),
        )
      onCompaniesChange(companies.map(company => (
        company.id === modal.company.id ? { ...company, ...companyUpdates } : company
      )))
      onRecordAuditEvent({
        category: 'companies',
        action: 'company_edited',
        actor: admin,
        targetType: 'Company',
        targetId: modal.company.id,
        targetName: normalized.name,
        details: { changedFields: changedFields.length ? changedFields.join(', ') : 'No fields changed' },
      })
    }
    setModal(null)
  }

  function startInvitation() {
    setInviteForm(EMPTY_INVITE_FORM)
    setInviteErrors({})
    setInviteOpen(true)
  }

  async function createInvitation(event: FormEvent) {
    event.preventDefault()
    if (!selectedCompany) return
    const inviteeName = inviteForm.inviteeName.trim()
    const inviteeEmail = inviteForm.inviteeEmail.trim().toLowerCase()
    const nextErrors: Record<string, string> = {}
    if (!inviteeName) nextErrors.inviteeName = 'Invitee name is required.'
    if (!inviteeEmail) nextErrors.inviteeEmail = 'Invitee email is required.'
    else if (!EMAIL_PATTERN.test(inviteeEmail)) nextErrors.inviteeEmail = 'Enter a valid email address.'
    if (Object.keys(nextErrors).length > 0) {
      setInviteErrors(nextErrors)
      return
    }

    const baseInvitation = createPlatformCompanyAdminInvitation(
      { id: selectedCompany.id, name: selectedCompany.name },
      { companyId: selectedCompany.id, companyName: selectedCompany.name, inviteeName, inviteeEmail },
      invitationValidityDays,
      now(),
    )
    setSendingInvite(true)
    const delivery: CompanyAdminInvitationDelivery = onSendInvitation
      ? await onSendInvitation({ companyId: selectedCompany.id, companyName: selectedCompany.name, inviteeName, inviteeEmail })
      : { sent: true, success: true, error: null, status: 'sent', expires_at: null }
    setSendingInvite(false)

    const finalized: PlatformCompanyAdminInvitation = {
      ...baseInvitation,
      ...(delivery.expires_at ? { expiresAt: delivery.expires_at } : {}),
      status: delivery.success ? 'Sent' : 'DeliveryFailed',
    }
    setDeliveryErrors(prev => ({ ...prev, [finalized.id]: delivery.error ?? null }))
    onInvitationsChange([finalized, ...invitations])
    if (!isSynced) {
      onRecordAuditEvent({
        category: 'company_invitations',
        action: 'company_admin_invitation_created',
        actor: admin,
        targetType: 'Company Admin Invitation',
        targetId: finalized.id,
        targetName: `${selectedCompany.name} — ${inviteeName}`,
        details: {
          companyId: selectedCompany.id,
          inviteeName,
          inviteeEmail,
          validityDays: invitationValidityDays,
          delivery: delivery.success ? 'Sent' : 'Delivery failed',
          deliveryError: delivery.error ?? null,
        },
      })
    } else if (onRefreshInvitations) {
      await onRefreshInvitations()
    }
    setInviteOpen(false)
    setInviteForm(EMPTY_INVITE_FORM)
  }

  async function resendInvitation(invitation: PlatformCompanyAdminInvitation) {
    setResendingId(invitation.id)
    const previousExpiry = invitation.expiresAt
    const delivery: CompanyAdminInvitationDelivery = onSendInvitation
      ? await onSendInvitation({
        companyId: invitation.companyId,
        companyName: invitation.companyName,
        inviteeName: invitation.inviteeName,
        inviteeEmail: invitation.inviteeEmail,
      })
      : { sent: true, success: true, error: null, status: 'sent', expires_at: null }
    const resentBase = resendPlatformCompanyAdminInvitation(invitation, now(), delivery.expires_at)
    const resent: PlatformCompanyAdminInvitation = {
      ...resentBase,
      status: delivery.success ? 'Resent' : 'DeliveryFailed',
    }
    const expiryRefreshed = resent.expiresAt !== previousExpiry
    setDeliveryErrors(prev => ({ ...prev, [resent.id]: delivery.error ?? null }))
    onInvitationsChange(invitations.map(item => (item.id === invitation.id ? resent : item)))
    setResendFeedback(prev => ({ ...prev, [invitation.id]: { refreshed: expiryRefreshed } }))
    if (!isSynced) {
      onRecordAuditEvent({
        category: 'company_invitations',
        action: 'company_admin_invitation_resent',
        actor: admin,
        targetType: 'Company Admin Invitation',
        targetId: resent.id,
        targetName: `${resent.companyName} — ${resent.inviteeName}`,
        details: {
          companyId: resent.companyId,
          inviteeEmail: resent.inviteeEmail,
          resendCount: resent.resendCount,
          expiresAt: resent.expiresAt,
          expiryRefreshed,
          delivery: delivery.success ? 'Sent' : 'Delivery failed',
          deliveryError: delivery.error ?? null,
        },
      })
    } else if (onRefreshInvitations) {
      await onRefreshInvitations()
    }
    setResendingId(null)
  }

  const assignedAdminRecord = selectedCompany?.userId
    ? adminUsers.find(u => u.id === selectedCompany.userId) ?? null
    : null

  const details = selectedCompany ? [
    ['Serial No', formatSerialNo(selectedCompany.serialNo)],
    ['Code', selectedCompany.code],
    ['Contact Person', selectedCompany.contactPerson],
    ['Contact Email', selectedCompany.contactEmail],
    ['Assigned Admin ID (user_id)', selectedCompany.userId || 'Not assigned yet'],
    ['Country', selectedCompany.country || 'Not provided'],
    ['State', selectedCompany.state || 'Not provided'],
    ['City', selectedCompany.city || 'Not provided'],
    ['Pincode', selectedCompany.pincode || 'Not provided'],
    ['Sites', String(selectedCompany.siteCount)],
    ['Created Date', formatPlatformDate(selectedCompany.createdDate, dateFormat)],
  ] : []

  // Companies table on desktop; the same rows restyle into stacked cards
  // below lg (mobile: no horizontal scrolling, all fields visible in the
  // card, labelled via data-label).
  const mobileLabel =
    'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

  return (
    <div className="space-y-6">
      {selectedCompany ? (
        <>
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <button type="button" onClick={() => setSelectedId(null)} className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100">
              <ArrowLeft size={14} /> Back to companies
            </button>
            <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-2xl font-bold text-slate-900">{selectedCompany.name}</h2>
                <p className="mt-1 text-xs font-medium text-slate-500">
                  {assignedAdminRecord
                    ? `Linked to users.user_id=${assignedAdminRecord.id} (${assignedAdminRecord.name})`
                    : selectedCompany.userId
                      ? `Linked user_id: ${selectedCompany.userId}`
                      : 'No existing Admin linked in users yet'}
                </p>
              </div>
              <button type="button" onClick={() => startEdit(selectedCompany)} className="inline-flex items-center gap-2 rounded-xl border border-slate-200 px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                <Pencil size={15} />
                Edit Company
              </button>
            </div>
            <dl className="mt-6 grid gap-4 border-t border-slate-100 pt-6 sm:grid-cols-2 lg:grid-cols-3">
              {details.map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-400">{label}</dt>
                  <dd className="mt-1 text-sm font-medium text-slate-800">{value}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h3 className="text-base font-semibold text-slate-900">Company Admin Invitations</h3>
                <p className="mt-1 text-sm text-slate-500">Invitations expire after {invitationValidityDays} days. Recipients set a secure password to activate their Company Admin account.</p>
              </div>
              <button type="button" onClick={startInvitation} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700">
                <Mail size={15} />
                Invite Company Admin
              </button>
            </div>

            {inviteOpen && (
              <form onSubmit={createInvitation} className="mt-5 grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2" noValidate>
                <Field label="Invitee name" value={inviteForm.inviteeName} error={inviteErrors.inviteeName} onChange={inviteeName => setInviteForm({ ...inviteForm, inviteeName })} />
                <Field label="Invitee email" type="email" value={inviteForm.inviteeEmail} error={inviteErrors.inviteeEmail} onChange={inviteeEmail => setInviteForm({ ...inviteForm, inviteeEmail })} />
                <div className="flex justify-end gap-2 sm:col-span-2">
                  <button type="button" onClick={() => setInviteOpen(false)} className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700">Cancel</button>
                  <button type="submit" disabled={sendingInvite} className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">
                    {sendingInvite ? 'Sending…' : 'Create Invitation'}
                  </button>
                </div>
              </form>
            )}

            {companyInvitations.length === 0 ? (
              <p className="mt-4 text-sm text-slate-500">No invitations created for this company yet.</p>
            ) : (
              <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100">
                {companyInvitations.map(invitation => {
                  const currentStatus = getPlatformCompanyAdminInvitationStatus(invitation, now())
                  const deliveryErr = deliveryErrors[invitation.id] ?? null
                  const feedback = resendFeedback[invitation.id]
                  return (
                    <li key={invitation.id} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
                      <div>
                        <p className="text-sm font-semibold text-slate-900">{invitation.inviteeName}</p>
                        <p className="text-xs text-slate-500">{invitation.inviteeEmail}</p>
                        <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-slate-400">
                          <span>Created: {formatPlatformDate(invitation.createdAt, dateFormat)}</span>
                          <span>·</span>
                          <span>Expires: {formatPlatformDate(invitation.expiresAt, dateFormat)}</span>
                          {invitation.resendCount > 0 ? (
                            <>
                              <span>·</span>
                              <span>Resent {invitation.resendCount}x</span>
                            </>
                          ) : null}
                          {invitation.lastResentAt ? (
                            <>
                              <span>·</span>
                              <span>Last resent {formatPlatformDateTime(invitation.lastResentAt, dateFormat)}</span>
                            </>
                          ) : null}
                        </p>
                        {deliveryErr && (
                          <p className="mt-1 text-xs text-red-600">Delivery failed: {deliveryErr}</p>
                        )}
                        {feedback && !deliveryErr && (
                          <p className="mt-1 text-xs text-blue-700">
                            {feedback.refreshed
                              ? 'Fresh activation link emailed; expiry refreshed with the new link.'
                              : 'Activation link emailed again; expiry unchanged.'}
                          </p>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <InvitationBadge status={currentStatus} />
                        <button
                          type="button"
                          disabled={resendingId === invitation.id}
                          onClick={() => resendInvitation(invitation)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
                        >
                          <RefreshCw size={12} />
                          {resendingId === invitation.id ? 'Resending…' : 'Resend'}
                        </button>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </section>
        </>
      ) : (
        <>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-2xl font-bold text-slate-900">Companies</h2>
              <p className="mt-1 text-sm text-slate-500">
                Manage registered client companies, separated addresses, and linked Company Admin accounts.
              </p>
            </div>
            <button type="button" onClick={startAdd} className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700">
              <Plus size={16} />
              Add Company
            </button>
          </div>

          {companyNotice && (
            <div
              role="status"
              className={`flex items-start justify-between gap-3 rounded-2xl border px-4 py-3 text-sm font-medium ${
                companyNotice.tone === 'success'
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-amber-200 bg-amber-50 text-amber-800'
              }`}
            >
              <span>{companyNotice.text}</span>
              <button
                type="button"
                onClick={() => setCompanyNotice(null)}
                aria-label="Dismiss notification"
                className="text-xs font-semibold opacity-75 hover:opacity-100"
              >
                Dismiss
              </button>
            </div>
          )}

          <section aria-label="Company registry totals" className="grid gap-4 sm:grid-cols-3">
            <CountCard label="Total Companies" value={companies.length} icon={Building2} />
            <CountCard label="Assigned Admins" value={companies.filter(c => Boolean(c.userId)).length} icon={Users} />
            <CountCard label="Total Sites" value={companies.reduce((s, c) => s + (c.siteCount || 0), 0)} icon={ShieldCheck} />
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
              <label className="relative block flex-1 sm:max-w-md">
                <Search size={16} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  type="search"
                  aria-label="Search companies"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search serial no, company, code, email, city, country..."
                  className="w-full rounded-xl border border-slate-200 py-2 pl-10 pr-3.5 text-sm outline-none focus:border-blue-500"
                />
              </label>
            </div>

            {filteredCompanies.length === 0 ? (
              <div className="p-10 text-center">
                <p className="font-semibold text-slate-900">No companies found</p>
                <p className="mt-1 text-sm text-slate-500">Try a different search query or add a new company.</p>
              </div>
            ) : (
              <div className="overflow-x-auto max-lg:overflow-x-visible">
                <table className="w-full min-w-[1120px] text-left text-sm max-lg:block max-lg:min-w-0">
                  <thead className="border-b border-slate-100 bg-slate-50/70 text-xs font-semibold uppercase tracking-wide text-slate-500 max-lg:hidden">
                    <tr>
                      <th className="px-4 py-3.5">Serial No</th>
                      <th className="px-4 py-3.5">Company</th>
                      <th className="px-4 py-3.5">Code</th>
                      <th className="px-4 py-3.5">Assigned Admin</th>
                      <th className="px-4 py-3.5">Contact Email</th>
                      <th className="px-4 py-3.5">Country</th>
                      <th className="px-4 py-3.5">State</th>
                      <th className="px-4 py-3.5">City</th>
                      <th className="px-4 py-3.5">Pincode</th>
                      <th className="px-4 py-3.5">Sites</th>
                      <th className="px-4 py-3.5">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                    {filteredCompanies.map((company, idx) => (
                      <tr key={company.id} className="hover:bg-slate-50/60 max-lg:block max-lg:rounded-xl max-lg:border max-lg:border-slate-200 max-lg:bg-slate-50/60 max-lg:p-4 max-lg:shadow-xs">
                        <td data-label="Serial No" className={`px-4 py-3.5 font-mono text-xs font-semibold text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                          {formatSerialNo(company.serialNo, idx + 1)}
                        </td>
                        <td data-label="Company" className={`px-4 py-3.5 font-semibold text-slate-900 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.name}</td>
                        <td data-label="Code" className={`px-4 py-3.5 font-mono text-xs font-medium text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.code}</td>
                        <td data-label="Assigned Admin" className={`px-4 py-3.5 text-slate-700 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                          <span className="font-medium">{company.contactPerson}</span>
                          {company.userId ? (
                            <span className="ml-1.5 inline-flex rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700" title={`users.user_id=${company.userId}`}>
                              Linked Admin
                            </span>
                          ) : null}
                        </td>
                        <td data-label="Contact Email" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 max-lg:break-all ${mobileLabel}`}>{company.contactEmail}</td>
                        <td data-label="Country" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.country || '—'}</td>
                        <td data-label="State" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.state || '—'}</td>
                        <td data-label="City" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.city || '—'}</td>
                        <td data-label="Pincode" className={`px-4 py-3.5 font-mono text-xs text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.pincode || '—'}</td>
                        <td data-label="Sites" className={`px-4 py-3.5 text-slate-600 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>{company.siteCount}</td>
                        <td className="px-4 py-3.5 max-lg:block max-lg:px-0 max-lg:pt-2">
                          <div className="flex flex-wrap items-center gap-1.5 max-lg:w-full">
                            <button type="button" onClick={() => setSelectedId(company.id)} aria-label={`View ${company.name}`} className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 max-lg:flex-1 max-lg:justify-center max-lg:py-2"><Eye size={14} />View</button>
                            <button type="button" onClick={() => startEdit(company)} aria-label={`Edit ${company.name}`} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 max-lg:flex-1 max-lg:justify-center max-lg:py-2"><Pencil size={14} />Edit</button>
                            <button type="button" onClick={() => void deleteCompany(company)} aria-label={`Delete ${company.name}`} className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-xs font-semibold text-red-600 transition hover:bg-red-100 max-lg:flex-1 max-lg:justify-center max-lg:py-2"><Trash2 size={14} />Delete</button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      {modal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <form onSubmit={submitForm} className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-xl" noValidate>
            <h3 className="text-lg font-bold text-slate-900">{modal.type === 'add' ? 'Add Company' : 'Edit Company'}</h3>
            <p className="mt-1 text-xs text-slate-500">
              {modal.type === 'add'
                ? 'Select an existing Admin or enter new contact details. When a new Company Admin is created from the contact email, their User ID and password are sent automatically via SMTP.'
                : 'Select an existing Admin to automatically match their name, email, and location from PostgreSQL users, or enter contact details directly.'}
            </p>
            {formNotice && (
              <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                {formNotice}
              </div>
            )}
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <Field label="Company name" value={form.name} error={errors.name} onChange={name => setForm({ ...form, name })} />
              <Field label="Company code" value={form.code} error={errors.code} onChange={code => setForm({ ...form, code })} />
              <label className="block sm:col-span-2">
                <span className="text-sm font-medium text-slate-700">Assign company admin</span>
                <select
                  aria-label="Assign company admin"
                  value={form.userId}
                  onChange={e => handleSelectAdminUser(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-blue-500"
                >
                  <option value="">Manual contact / invite admin later</option>
                  {adminUsers.map(u => (
                    <option key={u.id} value={u.id}>
                      {formatSerialNo(u.serialNo)} {u.name} ({u.email})
                    </option>
                  ))}
                </select>
              </label>
              <Field label="Contact person" value={form.contactPerson} error={errors.contactPerson} onChange={contactPerson => setForm({ ...form, contactPerson })} />
              <Field label="Contact email" type="email" value={form.contactEmail} error={errors.contactEmail} onChange={contactEmail => setForm({ ...form, contactEmail })} />
              <div className="sm:col-span-2">
                <label htmlFor="platform-company-password" className="text-sm font-medium text-slate-700">
                  {modal.type === 'edit' ? 'Admin password (optional)' : 'Admin password'}
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="platform-company-password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    value={form.password}
                    placeholder={modal.type === 'edit' ? 'Leave blank to keep current password' : form.userId ? 'Optional when linking an existing admin' : 'Minimum 6 characters'}
                    onChange={e => setForm({ ...form, password: e.target.value })}
                    className="w-full rounded-xl border border-slate-200 py-2.5 pl-3.5 pr-11 text-sm text-slate-900 outline-none focus:border-blue-500"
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
                {errors.password && <span className="mt-1 block text-xs font-medium text-red-600">{errors.password}</span>}
              </div>
              <LocationFields
                country={form.country}
                state={form.state}
                city={form.city}
                pincode={form.pincode}
                countryLabel="Country"
                stateLabel="State"
                cityLabel="City"
                pincodeLabel="Pincode"
                countryPlaceholder="Select country"
                statePlaceholder="Select state"
                cityPlaceholder="Select city"
                pincodePlaceholder="e.g. M1 2AB / 400001 (auto-fills)"
                errors={errors}
                labelTextClassName="mb-1.5 block text-sm font-medium text-slate-700"
                inputClassName="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-3.5 pr-9 text-sm text-slate-900 outline-none focus:border-blue-500"
                onChange={(next) =>
                  setForm({
                    ...form,
                    country: next.country,
                    state: next.state,
                    city: next.city,
                    pincode: next.pincode,
                  })
                }
              />
            </div>
            <div className="mt-6 flex justify-end gap-2">
              <button type="button" onClick={() => setModal(null)} className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700">Cancel</button>
              <button type="submit" disabled={savingCompany} className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60">
                {savingCompany ? 'Saving…' : modal.type === 'add' ? 'Create Company' : 'Save Changes'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
