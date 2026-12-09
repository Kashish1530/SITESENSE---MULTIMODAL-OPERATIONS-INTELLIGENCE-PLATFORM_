import { useCallback, useEffect, useMemo, useState } from 'react'
import type { PlatformAdmin, PlatformAdminAccount, PlatformAdminInput } from '../../data/platformAdmin'
import type { PlatformCompany, PlatformCompanyInput } from '../../data/platformCompanies'
import type { PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import PlatformCompanies from './PlatformCompanies'
import PlatformCompanyRequests from './PlatformCompanyRequests'
import PlatformDashboard from './PlatformDashboard'
import PlatformSuperAdmins from './PlatformSuperAdmins'
import PlatformAuditLogs from './PlatformAuditLogs'
import type { NewPlatformAuditEvent, PlatformAuditEvent } from '../../data/platformAuditLogs'
import PlatformSettingsPage from './PlatformSettings'
import { arePlatformSettingsEqual, type PlatformSettings } from '../../data/platformSettings'
import type { PlatformCompanyAdminInvitation, PlatformCompanyAdminInvitationInput } from '../../data/platformCompanyInvitations'
import {
  createPlatformAdminApi,
  createPlatformCompanyApi,
  deletePlatformAdminApi,
  deletePlatformCompanyApi,
  getPlatformAdminsApi,
  getPlatformAuditLogsApi,
  getPlatformCompaniesApi,
  getPlatformRequestsApi,
  getStoredAccessToken,
  updatePlatformAdminApi,
  updatePlatformCompanyApi,
  updatePlatformRequestApi,
  type ApiPlatformAdmin,
  type ApiPlatformCompany,
  type ApiPlatformCompanyRequest,
  type CompanyAdminInvitationDelivery,
} from '../../api/client'
import PlatformHeader from './PlatformHeader'
import PlatformSidebar from './PlatformSidebar'
import type { PlatformPage } from './platformNavigation'

type PlatformLayoutProps = {
  admin: PlatformAdmin
  platformName: string
  administrators: PlatformAdminAccount[]
  onAdministratorsChange: (administrators: PlatformAdminAccount[]) => void
  auditEvents: PlatformAuditEvent[]
  onRecordAuditEvent: (event: NewPlatformAuditEvent) => void
  settings: PlatformSettings
  onSaveSettings: (settings: PlatformSettings) => boolean
  invitations: PlatformCompanyAdminInvitation[]
  onInvitationsChange: (invitations: PlatformCompanyAdminInvitation[]) => void
  onSendInvitation?: (input: PlatformCompanyAdminInvitationInput) => Promise<CompanyAdminInvitationDelivery>
  onLogout: () => void
}

function mapApiCompany(row: ApiPlatformCompany): PlatformCompany {
  return {
    id: row.id,
    name: row.name,
    code: row.code,
    industry: row.industry || 'warehouse',
    contactPerson: row.contact_person || '',
    contactEmail: row.contact_email || '',
    contactPhone: row.contact_phone || undefined,
    address: row.address || undefined,
    status: row.status,
    createdDate: row.created_date,
    sitesCount: row.sites_count ?? 0,
  }
}

function mapApiAdmin(row: ApiPlatformAdmin): PlatformAdminAccount {
  return {
    id: row.id,
    firstName: row.first_name || undefined,
    lastName: row.last_name || undefined,
    name: row.name,
    email: row.email,
    password: '',
    role: 'super_admin',
    gender: row.gender || undefined,
    supervision: row.supervision || undefined,
    companyName: row.company_name || undefined,
    city: row.city || undefined,
    state: row.state || undefined,
    country: row.country || undefined,
    pincode: row.pincode || undefined,
    isActive: row.is_active,
    isOwner: row.is_owner,
  }
}

function mapApiRequest(row: ApiPlatformCompanyRequest): PlatformCompanyRequest {
  return {
    id: row.id,
    companyName: row.company_name,
    requesterName: row.requester_name,
    contactEmail: row.contact_email,
    phoneNumber: row.phone_number || undefined,
    message: row.message,
    submittedAt: row.submitted_at,
    status: row.status as PlatformCompanyRequest['status'],
    lastInformationRequestDate: row.last_information_request_date ?? null,
    reminderHistory: Array.isArray(row.reminder_history) ? row.reminder_history : [],
    history: Array.isArray(row.history) ? row.history : [],
    internalReviewNotes: row.internal_review_notes || undefined,
  }
}

function PlatformPlaceholder({ page, platformName }: { page: Exclude<PlatformPage, 'Dashboard'>; platformName: string }) {
  return (
    <section className="flex min-h-[360px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white px-6 text-center shadow-sm">
      <p className="text-sm font-semibold text-blue-600">{platformName}</p>
      <h2 className="mt-2 text-2xl font-bold text-slate-900">{page}</h2>
      <p className="mt-2 text-sm text-slate-500">This module has not been implemented yet.</p>
    </section>
  )
}

export default function PlatformLayout({ admin, platformName, administrators, onAdministratorsChange, auditEvents, onRecordAuditEvent, settings, onSaveSettings, invitations, onInvitationsChange, onSendInvitation, onLogout }: PlatformLayoutProps) {
  const [activePage, setActivePage] = useState<PlatformPage>('Dashboard')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [companies, setCompanies] = useState<PlatformCompany[]>([])
  const [requests, setRequests] = useState<PlatformCompanyRequest[]>([])
  const [dbAuditEvents, setDbAuditEvents] = useState<PlatformAuditEvent[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [draftSettings, setDraftSettings] = useState<PlatformSettings>(() => ({
    ...settings,
    notifications: { ...settings.notifications },
  }))

  const refreshAuditLogs = useCallback(async () => {
    try {
      const logs = await getPlatformAuditLogsApi()
      setDbAuditEvents(logs as PlatformAuditEvent[])
    } catch {
      // Keep UI interactive if audit refresh encounters a transient issue
    }
  }, [])

  const loadPlatformData = useCallback(async () => {
    if (!getStoredAccessToken()) return
    setIsLoading(true)
    setLoadError('')
    try {
      const [companyRows, requestRows, adminRows, auditRows] = await Promise.all([
        getPlatformCompaniesApi(),
        getPlatformRequestsApi(),
        getPlatformAdminsApi(),
        getPlatformAuditLogsApi(),
      ])
      setCompanies(companyRows.map(mapApiCompany))
      setRequests(requestRows.map(mapApiRequest))
      onAdministratorsChange(adminRows.map(mapApiAdmin))
      setDbAuditEvents(auditRows as PlatformAuditEvent[])
    } catch (err: any) {
      setLoadError(err?.message || 'Unable to load platform records from PostgreSQL.')
    } finally {
      setIsLoading(false)
    }
  }, [onAdministratorsChange])

  useEffect(() => {
    void loadPlatformData()
  }, [loadPlatformData])

  const mergedAuditEvents = useMemo(() => {
    const seen = new Set<string>()
    const merged: PlatformAuditEvent[] = []
    for (const item of [...auditEvents, ...dbAuditEvents]) {
      if (!seen.has(item.id)) {
        seen.add(item.id)
        merged.push(item)
      }
    }
    return merged
  }, [auditEvents, dbAuditEvents])

  async function handleCreateCompany(input: PlatformCompanyInput): Promise<PlatformCompany> {
    const created = await createPlatformCompanyApi({
      name: input.name,
      code: input.code,
      industry: input.industry || 'warehouse',
      contact_person: input.contactPerson,
      contact_email: input.contactEmail,
      contact_phone: input.contactPhone,
      address: input.address,
      ...(input.password ? { password: input.password } : {}),
    })
    void refreshAuditLogs()
    return mapApiCompany(created)
  }

  async function handleUpdateCompany(companyId: string, input: PlatformCompanyInput): Promise<PlatformCompany> {
    const updated = await updatePlatformCompanyApi(companyId, {
      name: input.name,
      code: input.code,
      industry: input.industry || 'warehouse',
      contact_person: input.contactPerson,
      contact_email: input.contactEmail,
      contact_phone: input.contactPhone,
      address: input.address,
      ...(input.password ? { password: input.password } : {}),
    })
    void refreshAuditLogs()
    return mapApiCompany(updated)
  }

  async function handleToggleCompanyStatus(company: PlatformCompany, nextActive: boolean): Promise<PlatformCompany> {
    const updated = await updatePlatformCompanyApi(company.id, { is_active: nextActive })
    void refreshAuditLogs()
    return mapApiCompany(updated)
  }

  async function handleDeleteCompany(company: PlatformCompany): Promise<void> {
    await deletePlatformCompanyApi(company.id)
    void refreshAuditLogs()
  }

  async function handleCreateAdmin(input: PlatformAdminInput): Promise<PlatformAdminAccount> {
    const created = await createPlatformAdminApi({
      name: input.name,
      first_name: input.firstName,
      last_name: input.lastName,
      email: input.email,
      password: input.password,
      gender: input.gender || null,
      supervision: input.supervision || null,
      company_name: input.companyName || null,
      city: input.city || null,
      state: input.state || null,
      country: input.country || null,
      pincode: input.pincode || null,
    })
    void refreshAuditLogs()
    return mapApiAdmin(created)
  }

  async function handleUpdateAdmin(
    adminId: string,
    updates: Partial<PlatformAdminInput> & { isActive?: boolean },
  ): Promise<PlatformAdminAccount> {
    const updated = await updatePlatformAdminApi(adminId, {
      ...(updates.name !== undefined ? { name: updates.name } : {}),
      ...(updates.firstName !== undefined ? { first_name: updates.firstName } : {}),
      ...(updates.lastName !== undefined ? { last_name: updates.lastName } : {}),
      ...(updates.email !== undefined ? { email: updates.email } : {}),
      ...(updates.password !== undefined ? { password: updates.password } : {}),
      ...(updates.gender !== undefined ? { gender: updates.gender || null } : {}),
      ...(updates.supervision !== undefined ? { supervision: updates.supervision || null } : {}),
      ...(updates.companyName !== undefined ? { company_name: updates.companyName || null } : {}),
      ...(updates.city !== undefined ? { city: updates.city || null } : {}),
      ...(updates.state !== undefined ? { state: updates.state || null } : {}),
      ...(updates.country !== undefined ? { country: updates.country || null } : {}),
      ...(updates.pincode !== undefined ? { pincode: updates.pincode || null } : {}),
      ...(updates.isActive !== undefined ? { is_active: updates.isActive } : {}),
    })
    void refreshAuditLogs()
    return mapApiAdmin(updated)
  }

  async function handleDeleteAdmin(adminId: string): Promise<void> {
    await deletePlatformAdminApi(adminId)
    void refreshAuditLogs()
  }

  async function handlePersistRequestUpdate(request: PlatformCompanyRequest): Promise<PlatformCompanyRequest> {
    const updated = await updatePlatformRequestApi(request.id, {
      status: request.status,
      internal_review_notes: request.internalReviewNotes ?? null,
      last_information_request_date: request.lastInformationRequestDate ?? null,
      reminder_history: request.reminderHistory,
      history: request.history,
    })
    void refreshAuditLogs()
    return mapApiRequest(updated)
  }

  function handleLogout() {
    if (!arePlatformSettingsEqual(settings, draftSettings) &&
      !window.confirm('Discard unsaved platform settings and log out?')) return
    onLogout()
  }

  return (
    <div className="relative flex h-screen overflow-hidden bg-[#f4f6fc]">
      <PlatformSidebar
        admin={admin}
        platformName={platformName}
        activePage={activePage}
        mobileOpen={mobileOpen}
        onNavigate={setActivePage}
        onMobileClose={() => setMobileOpen(false)}
      />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <PlatformHeader
          admin={admin}
          platformName={platformName}
          activePage={activePage}
          mobileOpen={mobileOpen}
          onLogout={handleLogout}
          onMobileMenuToggle={() => setMobileOpen(open => !open)}
        />
        <main className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8">
          <div className="mx-auto w-full max-w-[1600px]">
            {loadError && (
              <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                <span>{loadError}</span>
                <button
                  type="button"
                  onClick={() => void loadPlatformData()}
                  className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50"
                >
                  Retry
                </button>
              </div>
            )}
            {isLoading && companies.length === 0 && (
              <p className="mb-4 text-xs font-medium text-slate-500">Syncing platform data from PostgreSQL...</p>
            )}
            {activePage === 'Dashboard' ? (
              <PlatformDashboard admin={admin} companies={companies} requests={requests} auditEvents={mergedAuditEvents} dateFormat={settings.dateFormat} density={settings.dashboardDensity} onNavigate={setActivePage} />
            ) : activePage === 'Companies' ? (
              <PlatformCompanies
                admin={admin}
                companies={companies}
                invitations={invitations}
                onInvitationsChange={onInvitationsChange}
                invitationValidityDays={settings.companyAdminInvitationValidityDays}
                onRecordAuditEvent={onRecordAuditEvent}
                onCompaniesChange={setCompanies}
                onCreateCompany={handleCreateCompany}
                onUpdateCompany={handleUpdateCompany}
                onToggleCompanyStatus={handleToggleCompanyStatus}
                onDeleteCompany={handleDeleteCompany}
                dateFormat={settings.dateFormat}
                onSendInvitation={onSendInvitation}
              />
            ) : activePage === 'Company Requests' ? (
              <PlatformCompanyRequests
                admin={admin}
                requests={requests}
                onRequestsChange={setRequests}
                onPersistRequestUpdate={handlePersistRequestUpdate}
                onRecordAuditEvent={onRecordAuditEvent}
                dateFormat={settings.dateFormat}
              />
            ) : activePage === 'Super Admin Management' ? (
              <PlatformSuperAdmins
                admin={admin}
                administrators={administrators}
                onAdministratorsChange={onAdministratorsChange}
                onCreateAdmin={handleCreateAdmin}
                onUpdateAdmin={handleUpdateAdmin}
                onDeleteAdmin={handleDeleteAdmin}
                onRecordAuditEvent={onRecordAuditEvent}
              />
            ) : activePage === 'Audit Logs' ? (
              <PlatformAuditLogs events={mergedAuditEvents} dateFormat={settings.dateFormat} />
            ) : activePage === 'Platform Settings' ? (
              <PlatformSettingsPage settings={settings} draft={draftSettings} onDraftChange={setDraftSettings} onSave={onSaveSettings} />
            ) : (
              <PlatformPlaceholder page={activePage} platformName={platformName} />
            )}
          </div>
        </main>
      </div>
    </div>
  )
}
