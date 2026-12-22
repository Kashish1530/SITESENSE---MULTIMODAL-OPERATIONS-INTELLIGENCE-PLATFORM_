import { useEffect, useState } from 'react'
import type { PlatformAdminCandidate, PlatformCompanyInput } from '../../data/platformCompanies'
import type { PlatformCompanyRequestStatus, ReminderMilestoneDays } from '../../data/platformCompanyRequests'
import type { PlatformAdminInput } from '../../data/platformAdmin'
import type { PlatformAdmin } from '../../data/platformAdmin'
import type { PlatformAdminAccount } from '../../data/platformAdmin'
import { INITIAL_PLATFORM_COMPANIES, type PlatformCompany } from '../../data/platformCompanies'
import { INITIAL_PLATFORM_COMPANY_REQUESTS, type PlatformCompanyRequest } from '../../data/platformCompanyRequests'
import PlatformCompanies from './PlatformCompanies'
import PlatformCompanyRequests, { type SubscriptionApprovalInput, type SubscriptionPlanOption } from './PlatformCompanyRequests'
import PlatformDashboard from './PlatformDashboard'
import PlatformSuperAdmins from './PlatformSuperAdmins'
import type { NewPlatformAuditEvent, PlatformAuditEvent } from '../../data/platformAuditLogs'
import PlatformSettingsPage from './PlatformSettings'
import { arePlatformSettingsEqual, type PlatformSettings } from '../../data/platformSettings'
import type { PlatformCompanyAdminInvitation, PlatformCompanyAdminInvitationInput } from '../../data/platformCompanyInvitations'
import {
  approvePlatformPasswordResetRequestApi,
  getPlatformPasswordResetRequestsApi,
  rejectPlatformPasswordResetRequestApi,
  reportUiEventApi,
  setUiTraceContext,
  type CompanyAdminInvitationDelivery,
} from '../../api/client'
import { useRubberBandScroll } from '../../hooks/useRubberBandScroll'
import PasswordResetRequestsPanel from '../common/PasswordResetRequestsPanel'
import PlatformHeader from './PlatformHeader'
import PlatformSidebar from './PlatformSidebar'
import type { PlatformPage } from './platformNavigation'

type PlatformLayoutProps = {
  admin: PlatformAdmin
  platformName: string
  administrators: PlatformAdminAccount[]
  onAdministratorsChange: (administrators: PlatformAdminAccount[]) => void
  auditEvents?: PlatformAuditEvent[]
  onRecordAuditEvent?: (event: NewPlatformAuditEvent) => void
  settings: PlatformSettings
  onSaveSettings: (settings: PlatformSettings) => boolean | Promise<boolean>
  invitations: PlatformCompanyAdminInvitation[]
  onInvitationsChange: (invitations: PlatformCompanyAdminInvitation[]) => void
  onSendInvitation?: (input: PlatformCompanyAdminInvitationInput) => Promise<CompanyAdminInvitationDelivery>
  onLogout: () => void
  isSynced?: boolean
  companies?: PlatformCompany[]
  adminUsers?: PlatformAdminCandidate[]
  onCompaniesChange?: (companies: PlatformCompany[]) => void
  requests?: PlatformCompanyRequest[]
  onRequestsChange?: (requests: PlatformCompanyRequest[]) => void
  onCreateCompany?: (input: PlatformCompanyInput) => Promise<PlatformCompany>
  onUpdateCompany?: (companyId: string, input: PlatformCompanyInput) => Promise<PlatformCompany>
  onDeleteCompany?: (company: PlatformCompany) => Promise<void>
  onRefreshInvitations?: () => Promise<void>
  onTransitionRequest?: (
    request: PlatformCompanyRequest,
    status: PlatformCompanyRequestStatus,
    type: 'status_change' | 'information_requested' | 'rejection',
    messageText?: string,
  ) => Promise<PlatformCompanyRequest>
  onRecordReminderRequest?: (
    request: PlatformCompanyRequest,
    days: ReminderMilestoneDays,
  ) => Promise<PlatformCompanyRequest>
  onApproveSubscriptionRequest?: (
    request: PlatformCompanyRequest,
    payload: SubscriptionApprovalInput,
  ) => Promise<PlatformCompanyRequest>
  onRejectSubscriptionRequest?: (
    request: PlatformCompanyRequest,
    rejectionReason: string,
    internalReviewNote?: string,
  ) => Promise<PlatformCompanyRequest>
  subscriptionPlans?: SubscriptionPlanOption[]
  onCreateSubscriptionPlan?: (input: {
    name: string
    description: string
    price: number
    billingCycle: string
    maxUsers: number | null
    maxSites: number | null
    features: string[]
    durationMonths: number
    isActive: boolean
  }) => Promise<unknown>
  onUpdateSubscriptionPlan?: (planId: string, input: { isActive: boolean }) => Promise<unknown>
  onUpdateSubscriptionDates?: (
    request: PlatformCompanyRequest,
    payload: { startDate: string; endDate: string; reason?: string },
  ) => Promise<PlatformCompanyRequest>
  onRevokeSubscription?: (
    request: PlatformCompanyRequest,
    reason?: string,
  ) => Promise<PlatformCompanyRequest>
  onCreateAdministrator?: (input: PlatformAdminInput) => Promise<PlatformAdminAccount>
  onUpdateAdministrator?: (adminId: string, input: PlatformAdminInput) => Promise<PlatformAdminAccount>
  onChangeAdministratorStatus?: (targetAdmin: PlatformAdminAccount, nextActive: boolean) => Promise<PlatformAdminAccount>
  onDeleteAdministrator?: (adminId: string) => Promise<void>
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

export default function PlatformLayout({
  admin,
  platformName,
  administrators,
  onAdministratorsChange,
  auditEvents: _auditEvents = [],
  onRecordAuditEvent = () => {},
  settings,
  onSaveSettings,
  invitations,
  onInvitationsChange,
  onSendInvitation,
  onLogout,
  isSynced = false,
  companies: controlledCompanies,
  adminUsers = [],
  onCompaniesChange,
  requests: controlledRequests,
  onRequestsChange,
  onCreateCompany,
  onUpdateCompany,
  onDeleteCompany,
  onRefreshInvitations,
  onTransitionRequest,
  onRecordReminderRequest,
  onApproveSubscriptionRequest,
  onRejectSubscriptionRequest,
  onUpdateSubscriptionDates,
  onRevokeSubscription,
  subscriptionPlans = [],
  onCreateAdministrator,
  onUpdateAdministrator,
  onChangeAdministratorStatus,
  onDeleteAdministrator,
}: PlatformLayoutProps) {
  const rubberBand = useRubberBandScroll()
  const [activePage, setActivePage] = useState<PlatformPage>('Dashboard')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [localCompanies, setLocalCompanies] = useState<PlatformCompany[]>(() => INITIAL_PLATFORM_COMPANIES.map(company => ({ ...company })))
  const [localRequests, setLocalRequests] = useState<PlatformCompanyRequest[]>(() => INITIAL_PLATFORM_COMPANY_REQUESTS.map(request => ({
    ...request,
    reminderHistory: [...request.reminderHistory],
    history: [...request.history],
  })))
  const [draftSettings, setDraftSettings] = useState<PlatformSettings>(() => ({
    ...settings,
    notifications: { ...settings.notifications },
  }))

  const companies = controlledCompanies ?? localCompanies
  const setCompanies = onCompaniesChange ?? setLocalCompanies
  const requests = controlledRequests ?? localRequests
  const setRequests = onRequestsChange ?? setLocalRequests

  useEffect(() => {
    setDraftSettings({
      ...settings,
      notifications: { ...settings.notifications },
    })
  }, [settings])

  function handleLogout() {
    if (!arePlatformSettingsEqual(settings, draftSettings) &&
      !window.confirm('Discard unsaved platform settings and log out?')) return
    onLogout()
  }

  function handlePlatformNavigate(nextPage: PlatformPage) {
    setUiTraceContext(nextPage, `Open ${nextPage}`)
    reportUiEventApi(nextPage, 'super_admin')
    setActivePage(nextPage)
  }

  return (
    <div className="relative flex h-screen overflow-hidden bg-slate-50">
      <PlatformSidebar
        admin={admin}
        platformName={platformName}
        activePage={activePage}
        mobileOpen={mobileOpen}
        onNavigate={handlePlatformNavigate}
        onMobileClose={() => setMobileOpen(false)}
      />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <PlatformHeader
          admin={admin}
          platformName={platformName}
          activePage={activePage}
          mobileOpen={mobileOpen}
          isSynced={isSynced}
          onNavigate={handlePlatformNavigate}
          onLogout={handleLogout}
          onMobileMenuToggle={() => setMobileOpen(open => !open)}
        />
        <main ref={rubberBand.scrollRef} className="flex-1 overflow-y-auto overscroll-contain p-4 sm:p-6 lg:p-8">
          <div style={rubberBand.style} className={`${rubberBand.className} mx-auto w-full max-w-[1600px]`}>
            {activePage === 'Dashboard' ? (
              <PlatformDashboard admin={admin} companies={companies} requests={requests} density={settings.dashboardDensity} isSynced={isSynced} />
            ) : activePage === 'Companies' ? (
              <PlatformCompanies
                admin={admin}
                companies={companies}
                adminUsers={adminUsers}
                invitations={invitations}
                onInvitationsChange={onInvitationsChange}
                invitationValidityDays={settings.companyAdminInvitationValidityDays}
                onRecordAuditEvent={onRecordAuditEvent}
                onCompaniesChange={setCompanies}
                dateFormat={settings.dateFormat}
                onSendInvitation={onSendInvitation}
                isSynced={isSynced}
                onCreateCompany={onCreateCompany}
                onUpdateCompany={onUpdateCompany}
                onDeleteCompany={onDeleteCompany}
                onRefreshInvitations={onRefreshInvitations}
              />
            ) : activePage === 'Company Requests' ? (
              <PlatformCompanyRequests
                admin={admin}
                requests={requests}
                onRequestsChange={setRequests}
                onRecordAuditEvent={onRecordAuditEvent}
                dateFormat={settings.dateFormat}
                isSynced={isSynced}
                onTransitionRequest={onTransitionRequest}
                onRecordReminderRequest={onRecordReminderRequest}
                onApproveSubscriptionRequest={onApproveSubscriptionRequest}
                onRejectSubscriptionRequest={onRejectSubscriptionRequest}
                onUpdateSubscriptionDates={onUpdateSubscriptionDates}
                onRevokeSubscription={onRevokeSubscription}
                subscriptionPlans={subscriptionPlans}
              />
            ) : activePage === 'Password Resets' ? (
              <PasswordResetRequestsPanel
                title="Admin Password Reset Approval Requests"
                subtitle="Company Admins must be approved by a Super Admin before they can reset their password."
                emptyMessage="No Admin password reset requests pending or recorded."
                loadRequests={getPlatformPasswordResetRequestsApi}
                onApprove={approvePlatformPasswordResetRequestApi}
                onReject={rejectPlatformPasswordResetRequestApi}
              />
            ) : activePage === 'Super Admin Management' ? (
              <PlatformSuperAdmins
                admin={admin}
                administrators={administrators}
                onAdministratorsChange={onAdministratorsChange}
                onRecordAuditEvent={onRecordAuditEvent}
                isSynced={isSynced}
                onCreateAdministrator={onCreateAdministrator}
                onUpdateAdministrator={onUpdateAdministrator}
                onChangeAdministratorStatus={onChangeAdministratorStatus}
                onDeleteAdministrator={onDeleteAdministrator}
              />
            ) : activePage === 'Platform Settings' ? (
              <PlatformSettingsPage settings={settings} draft={draftSettings} onDraftChange={setDraftSettings} onSave={onSaveSettings} isSynced={isSynced} />
            ) : (
              <PlatformPlaceholder page={activePage} platformName={platformName} />
            )}
          </div>
        </main>
      </div>
    </div>
  )
}
