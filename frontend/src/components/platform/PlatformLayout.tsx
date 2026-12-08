import { useState } from 'react'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformAdminAccount } from '../../data/platformAdmin'
import { INITIAL_PLATFORM_COMPANIES, type PlatformCompany } from '../../data/platformCompanies'
import { INITIAL_PLATFORM_COMPANY_REQUESTS, type PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import PlatformCompanies from './PlatformCompanies'
import PlatformCompanyRequests from './PlatformCompanyRequests'
import PlatformDashboard from './PlatformDashboard'
import PlatformSuperAdmins from './PlatformSuperAdmins'
import PlatformAuditLogs from './PlatformAuditLogs'
import type { NewPlatformAuditEvent, PlatformAuditEvent } from '../../data/platformAuditLogs'
import PlatformSettingsPage from './PlatformSettings'
import { arePlatformSettingsEqual, type PlatformSettings } from '../../data/platformSettings'
import type { PlatformCompanyAdminInvitation, PlatformCompanyAdminInvitationInput } from '../../data/platformCompanyInvitations'
import type { CompanyAdminInvitationDelivery } from '../../api/client'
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
  const [companies, setCompanies] = useState<PlatformCompany[]>(() => INITIAL_PLATFORM_COMPANIES.map(company => ({ ...company })))
  const [requests, setRequests] = useState<PlatformCompanyRequest[]>(() => INITIAL_PLATFORM_COMPANY_REQUESTS.map(request => ({
    ...request,
    reminderHistory: [...request.reminderHistory],
    history: [...request.history],
  })))
  const [draftSettings, setDraftSettings] = useState<PlatformSettings>(() => ({
    ...settings,
    notifications: { ...settings.notifications },
  }))

  function handleLogout() {
    if (!arePlatformSettingsEqual(settings, draftSettings) &&
      !window.confirm('Discard unsaved platform settings and log out?')) return
    onLogout()
  }

  return (
    <div className="relative flex h-screen overflow-hidden bg-slate-50">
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
            {activePage === 'Dashboard' ? (
              <PlatformDashboard admin={admin} companies={companies} requests={requests} auditEvents={auditEvents} dateFormat={settings.dateFormat} density={settings.dashboardDensity} />
            ) : activePage === 'Companies' ? (
              <PlatformCompanies admin={admin} companies={companies} invitations={invitations} onInvitationsChange={onInvitationsChange} invitationValidityDays={settings.companyAdminInvitationValidityDays} onRecordAuditEvent={onRecordAuditEvent} onCompaniesChange={setCompanies} dateFormat={settings.dateFormat} onSendInvitation={onSendInvitation} />
            ) : activePage === 'Company Requests' ? (
              <PlatformCompanyRequests admin={admin} requests={requests} onRequestsChange={setRequests} onRecordAuditEvent={onRecordAuditEvent} dateFormat={settings.dateFormat} />
            ) : activePage === 'Super Admin Management' ? (
              <PlatformSuperAdmins admin={admin} administrators={administrators} onAdministratorsChange={onAdministratorsChange} onRecordAuditEvent={onRecordAuditEvent} />
            ) : activePage === 'Audit Logs' ? (
              <PlatformAuditLogs events={auditEvents} dateFormat={settings.dateFormat} />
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
