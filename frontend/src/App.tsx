import ReportViewer from './components/reports/ReportViewer'
import PolicyManagementPage from './components/policies/PolicyManagementPage'
import { useCallback, useEffect, useRef, useState } from 'react'
import AppLayout from './components/layout/AppLayout'
import Overview from './components/dashboard/Overview'
import SupervisorDashboard from './components/dashboard/SupervisorDashboard'
import ManagerDashboard from './components/dashboard/ManagerDashboard'
import EmployeeDashboard from './components/dashboard/EmployeeDashboard'
import TeamManagement from './components/dashboard/TeamManagement'
import InspectionDashboard from './components/inspections/InspectionDashboard'
import MyTasks from './components/inspections/MyTasks'
import UploadPage from './components/upload/UploadPage'
import MyHistory from './components/inspections/MyHistory'
import ReviewQueue from './components/inspections/ReviewQueue'
import ChatPage from './components/chat/ChatPage'
import SitesZonesPage from './components/zones/SitesZonesPage'
import ZoneConfigurationPage from './components/zones/ZoneConfigurationPage'
import Login from './components/auth/Login'
import FirstLoginOnboarding from './components/auth/FirstLoginOnboarding'
import ScreenState from './components/common/ScreenState'
import HelpSupportPage from './components/common/HelpSupportPage'
import PasswordResetRequestsPanel from './components/common/PasswordResetRequestsPanel'
import { UiStateProvider } from './contexts/UiStateContext'
import PlatformLogin from './components/auth/PlatformLogin'
import PlatformLayout from './components/platform/PlatformLayout'
import AdminSettings from './components/admin/AdminSettings'
import AgentTraceViewer from './components/agents/AgentTraceViewer'
import { SubscriptionRequiredScreen } from './components/admin/AdminSubscription'
import {
  authenticatePlatformAdmin,
  clearPlatformSession,
  getPlatformSession,
  INITIAL_PLATFORM_ADMINISTRATORS,
  restorePersistedPlatformSession,
  savePlatformSession,
  toPlatformAdminIdentity,
  type PlatformAdmin,
  type PlatformAdminAccount,
  type PlatformAdminInput,
} from './data/platformAdmin'
import {
  INITIAL_PLATFORM_COMPANIES,
  type PlatformAdminCandidate,
  type PlatformCompany,
  type PlatformCompanyInput,
} from './data/platformCompanies'
import {
  INITIAL_PLATFORM_COMPANY_REQUESTS,
  mapSubscriptionRequestToCompanyRequest,
  type PlatformCompanyRequest,
  type PlatformCompanyRequestStatus,
  type ReminderMilestoneDays,
} from './data/platformCompanyRequests'
import type { SubscriptionApprovalInput, SubscriptionPlanOption } from './components/platform/PlatformCompanyRequests'
import {
  arePlatformSettingsEqual,
  getDefaultPlatformSettings,
  normalizePlatformSettings,
  validatePlatformSettings,
  type PlatformSettings,
} from './data/platformSettings'
import type {
  PlatformCompanyAdminInvitation,
  PlatformCompanyAdminInvitationInput,
} from './data/platformCompanyInvitations'
import { useOrganizationUsers } from './hooks/useOrganizationUsers'
import type { DemoUser } from './data/users'
import { getRoleConfig } from './data/roles'

import {
  INSPECTIONS,
  INSPECTION_FINDINGS,
  INSPECTION_EVIDENCE,
  CORRECTIVE_ACTIONS,
} from './data/inspectionData'

import type {
  InspectionRecord,
  InspectionFinding,
  InspectionEvidence,
  CorrectiveAction,
} from './inspections/types'

import {
  formatFileSize,
} from './inspections/taskPhotoAdapter'

import {
  loginApi,
  logoutApi,
  getCurrentUserApi,
  getFindingsApi,
  getInspectionsApi,
  listChatSessionsApi,
  reportUiEventApi,
  setUiTraceContext,
  batchUploadMediaApi,
  createAdminUserApi,
  deleteAdminUserApi,
  getAdminUsersApi,
  getAdminPasswordResetRequestsApi,
  approveAdminPasswordResetRequestApi,
  rejectAdminPasswordResetRequestApi,
  getUsersDirectoryApi,
  updateAdminUserApi,
  mapBackendUserToRecord,
  type BackendUserRecord,
  type CreateAdminUserInput,
  type UpdateAdminUserInput,
  createCompanyAdminInvitationApi,
  getStoredAccessToken,
  getStoredAuthUser,
  submitInspectionTaskApi,
  clearStoredSession,
  getPublicPlatformConfigApi,
  platformLoginApi,
  platformLogoutApi,
  getPlatformBootstrapApi,
  createPlatformCompanyApi,
  updatePlatformCompanyApi,
  deletePlatformCompanyApi,
  transitionPlatformCompanyRequestApi,
  recordPlatformCompanyRequestReminderApi,
  listPlatformSubscriptionRequestsApi,
  listPlatformSubscriptionPlansApi,
  getCurrentSubscriptionApi,
  approvePlatformSubscriptionRequestApi,
  rejectPlatformSubscriptionRequestApi,
  updatePlatformSubscriptionDatesApi,
  revokePlatformSubscriptionApi,
  createPlatformSubscriptionPlanApi,
  updatePlatformSubscriptionPlanApi,
  createPlatformSuperAdminApi,
  updatePlatformSuperAdminApi,
  updatePlatformSuperAdminStatusApi,
  deletePlatformSuperAdminApi,
  savePlatformSettingsApi,
  isOnboardingPending,
  clearOnboardingPending,
} from './api/client'

const SESSION_KEY = 'sitesense_demo_session'
const ACTIVE_TASK_STATUSES = ['Draft', 'Scheduled', 'In Progress']

function isSuperAdminEntry(): boolean {
  if ((import.meta as any).env?.VITE_APP_PORTAL === 'super_admin') return true
  if (typeof window === 'undefined') return false
  const normalized = window.location.pathname.replace(/\/+$/, '').toLowerCase()
  return normalized === '/super-admin' || normalized === '/platform-admin'
}

function isVitestRuntime(): boolean {
  return (
    Boolean((import.meta as any).env?.VITEST) ||
    (import.meta as any).env?.MODE === 'test' ||
    Boolean((globalThis as any).process?.env?.VITEST)
  )
}

function getInitialUserId(): string | null {
  try {
    const storedId = sessionStorage.getItem(SESSION_KEY)
    if (!storedId) return null
    const inVitest =
      Boolean((import.meta as any).env?.VITEST) ||
      (import.meta as any).env?.MODE === 'test' ||
      Boolean((globalThis as any).process?.env?.VITEST)
    if (!inVitest && (storedId.startsWith('USER-') || !getStoredAccessToken())) {
      sessionStorage.removeItem(SESSION_KEY)
      return null
    }
    return storedId
  } catch {
    return null
  }
}

function getDefaultPage(user: DemoUser): string {
  if (user.role === 'employee') return 'My Dashboard'
  if (user.role === 'reviewer') return 'Review Queue'
  return 'Overview'
}

/** URL hash for a page, e.g. #/Review%20Queue — deep-linkable without a router dependency. */
function hashForPage(page: string): string {
  return `#/${encodeURIComponent(page)}`
}

function pageFromHash(): string | null {
  try {
    const hash = window.location.hash.replace(/^#\/?/, '')
    if (!hash) return null
    return decodeURIComponent(hash)
  } catch {
    return null
  }
}

function getNextNumber(
  users: DemoUser[],
  field: 'id' | 'employeeId',
  prefix: string,
): number {
  const highestNumber = users.reduce((highest, user) => {
    const value = user[field]

    if (!value.startsWith(prefix)) return highest

    const number = Number(value.slice(prefix.length))

    return Number.isFinite(number)
      ? Math.max(number, highest)
      : highest
  }, 0)

  return highestNumber + 1
}

function createEvidenceId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return `EVD-${crypto.randomUUID()}`
  }

  return `EVD-TASK-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

function AppContent() {
  const isPlatformSynced = !isVitestRuntime()
  const [platformAdministrators, setPlatformAdministrators] = useState<PlatformAdminAccount[]>(() =>
    INITIAL_PLATFORM_ADMINISTRATORS.map(admin => ({ ...admin })),
  )
  const [platformAdmin, setPlatformAdmin] = useState<PlatformAdmin | null>(() =>
    isPlatformSynced
      ? restorePersistedPlatformSession()
      : getPlatformSession(platformAdministrators),
  )
  const [platformLoginMode, setPlatformLoginMode] = useState<boolean>(isSuperAdminEntry)
  const [platformCompanies, setPlatformCompanies] = useState<PlatformCompany[]>(() =>
    INITIAL_PLATFORM_COMPANIES.map(company => ({ ...company })),
  )
  const [platformAdminUsers, setPlatformAdminUsers] = useState<PlatformAdminCandidate[]>([])
  const [platformRequests, setPlatformRequests] = useState<PlatformCompanyRequest[]>(() =>
    INITIAL_PLATFORM_COMPANY_REQUESTS.map(request => ({
      ...request,
      reminderHistory: [...request.reminderHistory],
      history: [...request.history],
    })),
  )
  const [platformSubscriptionPlans, setPlatformSubscriptionPlans] = useState<SubscriptionPlanOption[]>([])
  // Company users may only use the app with an active subscription.
  // 'unknown' (demo/no-token/preview/backend unreachable) never blocks.
  const [subscriptionAccess, setSubscriptionAccess] = useState<'unknown' | 'active' | 'blocked'>('unknown')
  const [platformSettings, setPlatformSettings] = useState<PlatformSettings>(getDefaultPlatformSettings)
  const [platformCompanyInvitations, setPlatformCompanyInvitations] = useState<PlatformCompanyAdminInvitation[]>([])
  const [backendAuthTick, setBackendAuthTick] = useState(0)
  const { users, setUsers } = useOrganizationUsers()
  // Mount-time users list, restored on logout so a subsequent login in the
  // same tab never sees the previous user's synced directory.
  const initialUsersRef = useRef(users)

  const [inspections, setInspections] =
    useState<InspectionRecord[]>(INSPECTIONS)

  const [findings, setFindings] =
    useState<InspectionFinding[]>(INSPECTION_FINDINGS)

  const [evidence, setEvidence] =
    useState<InspectionEvidence[]>(INSPECTION_EVIDENCE)

  const [correctiveActions, setCorrectiveActions] =
    useState<CorrectiveAction[]>(CORRECTIVE_ACTIONS)

  const inspectionsRef = useRef(inspections)

  useEffect(() => {
    inspectionsRef.current = inspections
  }, [inspections])

  const submittingTaskIds = useRef(new Set<string>())
  const evidencePreviewUrls = useRef<string[]>([])

  const [apiUser, setApiUser] = useState<DemoUser | null>(() => {
    const stored = getStoredAuthUser()
    if (!stored) return null
    if (!isVitestRuntime() && (stored.id.startsWith('USER-') || !getStoredAccessToken())) {
      return null
    }
    return stored
  })
  const [currentUserId, setCurrentUserId] =
    useState<string | null>(getInitialUserId)
  const [isLoggingIn, setIsLoggingIn] = useState(false)
  const [needsOnboarding, setNeedsOnboarding] = useState<boolean>(() => isOnboardingPending())
  const [previewUserId, setPreviewUserId] = useState<string | null>(null)
  const [loginError, setLoginError] = useState('')
  // Deep-link support: on a fresh page load the URL hash selects the initial
  // page (role guard below still applies). Login handlers override this with
  // the role default, so a previous user's hash never leaks into a new login.
  const [selectedPage, setSelectedPage] = useState<string>(() => pageFromHash() ?? 'Overview')
  const [openTeamAddUserForm, setOpenTeamAddUserForm] = useState(false)
  // Cross-screen workflow targets (6.13): inspection opened from the chart
  // list, and inspection whose detection reports were opened from a report.
  const [reportInspectionId, setReportInspectionId] = useState<string | null>(null)
  const [reviewTargetDetectionId, setReviewTargetDetectionId] = useState<string | null>(null)
  const [chatMounted, setChatMounted] = useState(false)
  const [uploadMounted, setUploadMounted] = useState(false)

  const previewUser = previewUserId
    ? users.find(
      user => user.id === previewUserId && user.isActive,
    ) ?? null
    : null

  const currentUser = currentUserId
    ? users.find(user => user.id === currentUserId && user.isActive) ?? apiUser
    : apiUser

  const effectiveUser = previewUser ?? currentUser

  const allowedPages = effectiveUser
    ? getRoleConfig(effectiveUser.role).navigation
    : []

  const activePage =
    effectiveUser && allowedPages.includes(selectedPage)
      ? selectedPage
      : effectiveUser
        ? getDefaultPage(effectiveUser)
        : 'Overview'

  // URL ↔ page sync with a role guard: the hash may only select a page the
  // signed-in (real backend) user's role is allowed to see; otherwise
  // activePage above already falls back to the role default and the effect
  // below rewrites the hash to that safe page.
  // Sync FROM the URL only on mount and on external hash changes (deep link /
  // back-forward). It must not depend on selectedPage: re-running it after a
  // sidebar click would read the stale pre-click hash and revert the page,
  // fighting the hash-writing effect below in a render loop (flicker).
  useEffect(() => {
    if (!effectiveUser) return
    const syncFromHash = () => {
      const page = pageFromHash()
      if (page) setSelectedPage(prev => (page !== prev ? page : prev))
    }
    // hashchange covers desktop back/forward; popstate additionally covers
    // mobile browsers/webviews where Back may fire only popstate.
    window.addEventListener('hashchange', syncFromHash)
    window.addEventListener('popstate', syncFromHash)
    return () => {
      window.removeEventListener('hashchange', syncFromHash)
      window.removeEventListener('popstate', syncFromHash)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveUser?.id, effectiveUser?.role, previewUserId])

  useEffect(() => {
    if (!effectiveUser) return
    const hash = hashForPage(activePage)
    if (window.location.hash !== hash) {
      window.history.replaceState(null, '', hash)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveUser?.id, effectiveUser?.role, activePage, selectedPage])

  const refreshSubscriptionAccess = useCallback(async () => {
    if (!apiUser || previewUserId || !getStoredAccessToken()) {
      setSubscriptionAccess('unknown')
      return
    }
    try {
      const current = await getCurrentSubscriptionApi()
      setSubscriptionAccess(current.status === 'active' ? 'active' : 'blocked')
    } catch (err: any) {
      // No company association (403) means the account cannot use the app.
      // Other failures (offline demo backend) fail open rather than lock everyone out.
      setSubscriptionAccess(err?.status === 403 ? 'blocked' : 'unknown')
    }
  }, [apiUser?.id, previewUserId])

  useEffect(() => {
    void refreshSubscriptionAccess()
  }, [refreshSubscriptionAccess])

  useEffect(() => {
    if (subscriptionAccess !== 'blocked') return
    const timer = setInterval(() => { void refreshSubscriptionAccess() }, 20000)
    return () => clearInterval(timer)
  }, [subscriptionAccess, refreshSubscriptionAccess])

  useEffect(() => {
    const onFocus = () => { void refreshSubscriptionAccess() }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refreshSubscriptionAccess])

  async function loadPlatformBootstrap() {
    if (!isPlatformSynced || !getStoredAccessToken()) return
    const data = await getPlatformBootstrapApi()
    if (data?.admin) {
      setPlatformAdmin(data.admin)
      savePlatformSession(data.admin)
    }
    if (data?.settings) {
      setPlatformSettings(data.settings)
    }
    if (Array.isArray(data?.companies)) {
      setPlatformCompanies(data.companies)
    }
    if (Array.isArray(data?.adminUsers)) {
      setPlatformAdminUsers(data.adminUsers)
    }
    if (Array.isArray(data?.requests)) {
      setPlatformRequests(data.requests)
    }
    try {
      const [subscriptionRequests, subscriptionPlans] = await Promise.all([
        listPlatformSubscriptionRequestsApi(),
        listPlatformSubscriptionPlansApi(),
      ])
      setPlatformSubscriptionPlans(subscriptionPlans)
      const mapped = subscriptionRequests.map(mapSubscriptionRequestToCompanyRequest)
      setPlatformRequests(current => {
        const registration = current.filter(r => (r.requestType ?? 'company_registration') === 'company_registration')
        return [...mapped, ...registration]
      })
    } catch {
      // Subscription data is auxiliary; keep the registration requests loaded above.
    }
    if (Array.isArray(data?.invitations)) {
      setPlatformCompanyInvitations(data.invitations)
    }
    if (Array.isArray(data?.administrators)) {
      setPlatformAdministrators(data.administrators)
    }
  }

  useEffect(() => {
    if (!isPlatformSynced) return
    getPublicPlatformConfigApi()
      .then(cfg => {
        if (!cfg?.platformName) return
        setPlatformSettings(current => ({
          ...current,
          platformName: cfg.platformName,
          dateFormat: cfg.dateFormat || current.dateFormat,
          dashboardDensity: cfg.dashboardDensity || current.dashboardDensity,
        }))
      })
      .catch(() => {})
  }, [isPlatformSynced, platformLoginMode, effectiveUser?.id])

  useEffect(() => {
    if (!isPlatformSynced || !platformAdmin || !getStoredAccessToken()) return
    loadPlatformBootstrap().catch((err: any) => {
      if (err?.status === 401 || err?.status === 403) {
        clearPlatformSession()
        clearStoredSession()
        setPlatformAdmin(null)
        setPlatformLoginMode(true)
      }
    })
  }, [isPlatformSynced, platformAdmin?.id])

  async function handleSendPlatformCompanyInvitation(input: PlatformCompanyAdminInvitationInput) {
    return await createCompanyAdminInvitationApi({
      email: input.inviteeEmail,
      name: input.inviteeName,
      validityDays: platformSettings.companyAdminInvitationValidityDays,
      company_id: input.companyId,
      company_name: input.companyName,
    })
  }

  async function handleRefreshPlatformInvitations() {
    if (!isPlatformSynced || !getStoredAccessToken()) return
    await loadPlatformBootstrap()
  }

  async function handleCreatePlatformCompany(input: PlatformCompanyInput): Promise<PlatformCompany> {
    const created = await createPlatformCompanyApi(input)
    void loadPlatformBootstrap().catch(() => {})
    return created
  }

  async function handleUpdatePlatformCompany(companyId: string, input: PlatformCompanyInput): Promise<PlatformCompany> {
    const updated = await updatePlatformCompanyApi(companyId, input)
    void loadPlatformBootstrap().catch(() => {})
    return updated
  }

  async function handleDeletePlatformCompany(company: PlatformCompany): Promise<void> {
    await deletePlatformCompanyApi(company.id)
    void loadPlatformBootstrap().catch(() => {})
  }

  async function handleTransitionPlatformRequest(
    request: PlatformCompanyRequest,
    status: PlatformCompanyRequestStatus,
    type: 'status_change' | 'information_requested' | 'rejection',
    messageText?: string,
  ): Promise<PlatformCompanyRequest> {
    const updated = await transitionPlatformCompanyRequestApi(request.id, {
      status,
      type,
      ...(messageText ? { message: messageText } : {}),
    })
    return updated
  }

  async function handleRecordPlatformRequestReminder(
    request: PlatformCompanyRequest,
    days: ReminderMilestoneDays,
  ): Promise<PlatformCompanyRequest> {
    const updated = await recordPlatformCompanyRequestReminderApi(request.id, days)
    return updated
  }

  async function handleApprovePlatformSubscriptionRequest(
    request: PlatformCompanyRequest,
    payload: SubscriptionApprovalInput,
  ): Promise<PlatformCompanyRequest> {
    const updated = await approvePlatformSubscriptionRequestApi(request.id, payload)
    return mapSubscriptionRequestToCompanyRequest(updated)
  }

  async function handleRejectPlatformSubscriptionRequest(
    request: PlatformCompanyRequest,
    rejectionReason: string,
    internalReviewNote?: string,
  ): Promise<PlatformCompanyRequest> {
    const updated = await rejectPlatformSubscriptionRequestApi(request.id, {
      rejectionReason,
      internalReviewNote,
    })
    return mapSubscriptionRequestToCompanyRequest(updated)
  }

  async function handleUpdatePlatformSubscriptionDates(
    request: PlatformCompanyRequest,
    payload: { startDate: string; endDate: string; reason?: string },
  ): Promise<PlatformCompanyRequest> {
    if (!request.subscriptionId) throw new Error('This request has no subscription to update.')
    const updated = await updatePlatformSubscriptionDatesApi(request.subscriptionId, payload)
    return mapSubscriptionRequestToCompanyRequest(updated)
  }

  async function handleRevokePlatformSubscription(
    request: PlatformCompanyRequest,
    reason?: string,
  ): Promise<PlatformCompanyRequest> {
    if (!request.subscriptionId) throw new Error('This request has no subscription to revoke.')
    const updated = await revokePlatformSubscriptionApi(request.subscriptionId, reason)
    return mapSubscriptionRequestToCompanyRequest(updated)
  }

  async function handleCreatePlatformSubscriptionPlan(input: {
    name: string
    description: string
    price: number
    billingCycle: string
    maxUsers: number | null
    maxSites: number | null
    features: string[]
    durationMonths: number
    isActive: boolean
  }) {
    const created = await createPlatformSubscriptionPlanApi(input)
    setPlatformSubscriptionPlans(current => [...current, created])
    return created
  }

  async function handleUpdatePlatformSubscriptionPlan(planId: string, input: { isActive: boolean }) {
    const updated = await updatePlatformSubscriptionPlanApi(planId, input)
    setPlatformSubscriptionPlans(current => current.map(plan => (plan.id === planId ? updated : plan)))
    return updated
  }

  async function handleCreatePlatformAdministrator(input: PlatformAdminInput): Promise<PlatformAdminAccount> {
    const created = await createPlatformSuperAdminApi({
      name: input.name,
      email: input.email,
      password: input.password,
    })
    return created
  }

  async function handleUpdatePlatformAdministrator(
    adminId: string,
    input: PlatformAdminInput,
  ): Promise<PlatformAdminAccount> {
    const updated = await updatePlatformSuperAdminApi(adminId, {
      name: input.name,
      email: input.email,
      ...(input.password.trim() ? { password: input.password } : {}),
    })
    return updated
  }

  async function handleChangePlatformAdministratorStatus(
    targetAdmin: PlatformAdminAccount,
    nextActive: boolean,
  ): Promise<PlatformAdminAccount> {
    const updated = await updatePlatformSuperAdminStatusApi(targetAdmin.id, nextActive)
    return updated
  }

  async function handleDeletePlatformAdministrator(adminId: string): Promise<void> {
    await deletePlatformSuperAdminApi(adminId)
  }

  async function handlePlatformLogin(email: string, password: string): Promise<boolean | string | void> {
    if (isPlatformSynced) {
      const response = await platformLoginApi(email, password)
      savePlatformSession(response.admin)
      setPlatformAdmin(response.admin)
      setPlatformLoginMode(false)
      await loadPlatformBootstrap()
      return true
    }

    const authenticatedAdmin = authenticatePlatformAdmin(email, password, platformAdministrators)
    if (!authenticatedAdmin) return false
    savePlatformSession(authenticatedAdmin)
    setPlatformAdmin(authenticatedAdmin)
    setPlatformLoginMode(false)
    return true
  }

  async function handlePlatformSettingsSave(nextSettings: PlatformSettings): Promise<boolean> {
    const normalizedSettings = normalizePlatformSettings(nextSettings)
    if (
      !platformAdmin ||
      Object.keys(validatePlatformSettings(normalizedSettings)).length > 0 ||
      arePlatformSettingsEqual(platformSettings, normalizedSettings)
    ) {
      return false
    }

    if (isPlatformSynced) {
      try {
        const saved = await savePlatformSettingsApi(normalizedSettings)
        setPlatformSettings(saved)
        return true
      } catch {
        return false
      }
    }

    setPlatformSettings(normalizedSettings)
    return true
  }

  function handlePlatformAdministratorsChange(nextAdministrators: PlatformAdminAccount[]) {
    setPlatformAdministrators(nextAdministrators)
    if (!platformAdmin) return

    const currentAccount = nextAdministrators.find(admin => admin.id === platformAdmin.id)
    if (!currentAccount?.isActive) {
      clearPlatformSession()
      setPlatformAdmin(null)
      setPlatformLoginMode(true)
      return
    }

    const currentIdentity = toPlatformAdminIdentity(currentAccount)
    setPlatformAdmin(currentIdentity)
    savePlatformSession(currentIdentity)
  }

  const authEpochRef = useRef(0)

  // Attempt token verification & restore user on mount
  useEffect(() => {
    if (platformAdmin || platformLoginMode) return
    const token = getStoredAccessToken()
    if (!token) return
    if (isVitestRuntime() && apiUser) return
    let cancelled = false
    const epoch = authEpochRef.current
    getCurrentUserApi()
      .then(user => {
        if (cancelled || authEpochRef.current !== epoch) return
        if (user) {
          setApiUser(user)
          setCurrentUserId(user.id)
          setUsers(prev => {
            const idx = prev.findIndex(u => u.id === user.id || u.email === user.email)
            if (idx >= 0) {
              const clone = [...prev]
              clone[idx] = { ...clone[idx], ...user }
              return clone
            }
            return [user, ...prev]
          })
        } else if (!isVitestRuntime()) {
          clearStoredSession()
          sessionStorage.removeItem(SESSION_KEY)
          setApiUser(null)
          setCurrentUserId(null)
        }
      })
      .catch((err: any) => {
        if (cancelled || authEpochRef.current !== epoch) return
        if (err?.status === 401 || err?.status === 403) {
          clearStoredSession()
          sessionStorage.removeItem(SESSION_KEY)
          setApiUser(null)
          setCurrentUserId(null)
        }
      })
    return () => {
      cancelled = true
    }
  }, [platformAdmin, platformLoginMode])

  // Sync inspections, media evidence, and findings from backend when logged in
  function syncInspectionsFromBackend() {
    // Preview keeps the admin's JWT: syncing here would fetch the admin's
    // inspections and misattribute them to the previewed user below.
    if (platformAdmin || platformLoginMode || previewUserId || !effectiveUser || !getStoredAccessToken()) return
    getInspectionsApi()
      .then(remoteItems => {
        if (!Array.isArray(remoteItems)) return
        const collectedEvidence: InspectionEvidence[] = []
        const mapped: InspectionRecord[] = remoteItems.map(item => {
          const rawSummary = (item.summary || '').trim()
          const summaryHead = rawSummary.split(':')[0].trim()
          const zoneMatch = summaryHead.match(/\(([^)]+)\)\s*$/)
          const parsedZone = zoneMatch ? zoneMatch[1].trim() : 'General Site Area'
          const parsedTitle =
            (zoneMatch ? summaryHead.replace(zoneMatch[0], '').trim() : summaryHead) ||
            (item.serial_no ? `INS-${item.serial_no}` : `Inspection ${item.id.slice(0, 8)}`)

          const statusLow = (item.status || '').toLowerCase()
          const mappedStatus =
            statusLow === 'completed'
              ? 'Completed'
              : statusLow === 'under_review' || statusLow === 'submitted' || statusLow === 'review'
                ? 'Under Review'
                : statusLow === 'processing' || statusLow === 'in_progress'
                  ? 'In Progress'
                  : statusLow === 'failed'
                    ? 'Under Review'
                    : 'Scheduled'

          const mediaList = Array.isArray(item.media) ? item.media : []
          const mediaIds: string[] = []
          for (const m of mediaList) {
            const mId = String(m.id)
            mediaIds.push(mId)
            const mType =
              m.type === 'video' ? 'Video' : m.type === 'doc' ? 'Document' : 'Photo'
            collectedEvidence.push({
              id: mId,
              inspectionId: item.id,
              type: mType,
              fileName: m.filename || m.path || `media-${mId.slice(0, 8)}`,
              fileSizeLabel: 'Stored media',
              mimeType:
                m.type === 'video'
                  ? 'video/mp4'
                  : m.type === 'doc'
                    ? 'application/pdf'
                    : 'image/jpeg',
              uploadedByUserId: item.user_id || effectiveUser.id,
              uploadedAt: m.created_at || item.created_at || new Date().toISOString(),
              isAnnotated: Boolean(m.is_annotated || m.annotated_path),
            })
          }

          return {
            id: item.id,
            serialNo: item.serial_no ?? null,
            title: parsedTitle,
            description: rawSummary || 'Synchronized from backend database',
            type: 'Safety',
            templateId: 'TMPL-001',
            siteId: item.site_id,
            siteName: item.site_name,
            zone: parsedZone,
            status: mappedStatus as any,
            passRate: item.pass_rate ?? null,
            assignedToUserId: item.assigned_to_user_id || item.user_id || effectiveUser.id,
            assignedByUserId: item.assigned_by_user_id || item.user_id || effectiveUser.id,
            createdByUserId: item.user_id || undefined,
            createdAt: item.created_at || new Date().toISOString(),
            scheduledAt: item.created_at || new Date().toISOString(),
            submittedAt:
              mappedStatus === 'Under Review'
                ? item.updated_at || item.created_at || new Date().toISOString()
                : undefined,
            completedAt:
              mappedStatus === 'Completed'
                ? item.updated_at || item.created_at || new Date().toISOString()
                : undefined,
            dueDate: item.due_date
              ? String(item.due_date).slice(0, 10)
              : item.created_at
                ? item.created_at.slice(0, 10)
                : new Date().toISOString().slice(0, 10),
            answers: [],
            observations: [],
            findingIds: [],
            evidenceIds: mediaIds,
            reviewNotes: item.comments || undefined,
            reviewStatus: (
              mappedStatus === 'Completed'
                ? 'Approved'
                : mappedStatus === 'Under Review'
                  ? 'Pending'
                  : undefined
            ) as any,
          }
        })

        setInspections(mapped)
        if (collectedEvidence.length > 0) {
          setEvidence(prev => {
            const byId = new Map(prev.map(e => [e.id, e]))
            for (const ev of collectedEvidence) {
              byId.set(ev.id, { ...(byId.get(ev.id) || {}), ...ev })
            }
            return Array.from(byId.values())
          })
        }
      })
      .catch(err => {
        console.warn('Could not fetch remote inspections:', err)
      })

    getFindingsApi()
      .then(remoteFindings => {
        if (!Array.isArray(remoteFindings)) return
        const mappedFindings: InspectionFinding[] = remoteFindings.map((f: any) => {
          const sevLow = String(f.severity || 'medium').toLowerCase()
          const severity =
            sevLow === 'critical'
              ? 'Critical'
              : sevLow === 'high'
                ? 'High'
                : sevLow === 'low'
                  ? 'Low'
                  : 'Medium'
          const statusLow = String(f.status || 'fail').toLowerCase()
          return {
            id: String(f.id),
            inspectionId: String(f.inspection_id),
            ruleId: f.rule_id ? String(f.rule_id) : undefined,
            ruleName: f.rule_name || 'Compliance Rule',
            ruleStatus: statusLow,
            evidenceIds: Array.isArray(f.evidence_ids)
              ? f.evidence_ids.map((eid: any) => String(eid))
              : [],
            title: f.rule_name || `Compliance Finding (${severity})`,
            description: f.reasoning || 'Automated compliance evaluation result.',
            location: 'Inspection Site',
            severity,
            status: statusLow === 'pass' ? 'Verified' : 'Open',
            recommendedAction:
              statusLow === 'fail'
                ? 'Review evidencing media and remediate non-compliance.'
                : 'No remediation required.',
            requiresCorrectiveAction: statusLow === 'fail',
            reportedByUserId: effectiveUser.id,
            createdAt: f.created_at || new Date().toISOString(),
          }
        })
        setFindings(mappedFindings)
      })
      .catch(() => {})
  }

  useEffect(() => {
    syncInspectionsFromBackend()
  }, [effectiveUser?.id, platformAdmin, platformLoginMode, backendAuthTick, previewUserId])

  useEffect(() => {
    const handleLiveRefresh = () => {
      if (effectiveUser && getStoredAccessToken() && !platformAdmin && !platformLoginMode) {
        syncInspectionsFromBackend()
      }
    }
    window.addEventListener('sitesense-notifications-refresh', handleLiveRefresh)
    return () => {
      window.removeEventListener('sitesense-notifications-refresh', handleLiveRefresh)
    }
  }, [effectiveUser?.id, platformAdmin, platformLoginMode])

  // Prefetch recent chat sessions in background so Chat History opens instantly
  useEffect(() => {
    const isTestRuntime =
      Boolean((import.meta as any).env?.VITEST) ||
      (import.meta as any).env?.MODE === 'test' ||
      Boolean((globalThis as any).process?.env?.VITEST)
    // Preview runs on the admin's JWT: prefetching would cache the admin's
    // chat sessions under the previewed identity. ChatPage reads the fixed
    // 'sitesense_chat_sessions_cache' key, so the cache is also cleared on
    // preview enter/exit (handlePreviewUser/handleExitPreview) rather than
    // re-keyed per user.
    if (isTestRuntime || platformAdmin || platformLoginMode || previewUserId || !effectiveUser || !getStoredAccessToken()) return
    listChatSessionsApi(25, 0)
      .then(res => {
        const nonEmpty = (res.items || []).filter(
          s => s.message_count === undefined || s.message_count > 0,
        )
        try {
          sessionStorage.setItem('sitesense_chat_sessions_cache', JSON.stringify(nonEmpty))
          window.dispatchEvent(new Event('sitesense-chat-sessions-prefetched'))
        } catch {}
      })
      .catch(() => {})
  }, [effectiveUser?.id, platformAdmin, platformLoginMode, previewUserId])

  // Global capture-phase telemetry: logs user clicks, form submits, file/filter changes
  // across all screens and correlates subsequent API calls with the active UI task.
  useEffect(() => {
    if (isVitestRuntime()) return
    const activePageLabel = platformAdmin
      ? 'Super Admin Portal'
      : platformLoginMode
        ? 'Platform Login'
        : !effectiveUser
          ? 'Login'
          : selectedPage
    setUiTraceContext(activePageLabel)

    let lastSig = ''
    let lastAt = 0
    const emit = (label: string, eventType: string, extra?: Record<string, any>) => {
      const clean = label.replace(/\s+/g, ' ').trim().slice(0, 80)
      if (!clean) return
      const now = Date.now()
      const sig = `${activePageLabel}:${eventType}:${clean.toLowerCase()}`
      if (sig === lastSig && now - lastAt < 250) return
      lastSig = sig
      lastAt = now
      setUiTraceContext(activePageLabel, clean)
      reportUiEventApi(
        clean,
        platformAdmin || platformLoginMode ? 'super_admin' : 'standard',
        eventType,
        { page: activePageLabel, ...(extra || {}) },
      )
    }

    const onDocumentClick = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null
      if (!target || typeof target.closest !== 'function') return
      const btn = target.closest('button, [role="button"], a[href]') as HTMLElement | null
      if (!btn) return
      // Skip explicit sidebar nav links handled by handleNavigate / handlePlatformNavigate
      if (btn.closest('nav') && btn.getAttribute('aria-current') !== null) return
      const rawLabel =
        btn.getAttribute('aria-label') ||
        btn.getAttribute('title') ||
        (btn.textContent || '')
      emit(rawLabel, 'button_click')
    }

    const onDocumentSubmit = (ev: SubmitEvent) => {
      const form = ev.target as HTMLFormElement | null
      if (!form) return
      const submitter = ev.submitter as HTMLElement | null
      const label =
        submitter?.getAttribute('aria-label') ||
        submitter?.textContent ||
        form.getAttribute('aria-label') ||
        form.getAttribute('name') ||
        'Form Submit'
      emit(label, 'form_submit')
    }

    const onDocumentChange = (ev: Event) => {
      const el = ev.target as HTMLInputElement | HTMLSelectElement | null
      if (!el) return
      if (el instanceof HTMLInputElement) {
        if (el.type === 'file' && el.files && el.files.length > 0) {
          const names = Array.from(el.files).slice(0, 3).map((f) => f.name).join(', ')
          emit(`Selected file(s): ${names}`, 'file_select', { count: el.files.length })
          return
        }
        if (el.type === 'checkbox' || el.type === 'radio') {
          const label = el.getAttribute('aria-label') || el.name || el.id || 'Toggle'
          emit(`${label} (${el.checked ? 'on' : 'off'})`, 'input_change')
        }
        return
      }
      if (el instanceof HTMLSelectElement) {
        const label = el.getAttribute('aria-label') || el.name || el.id || 'Filter'
        const selected = el.options[el.selectedIndex]?.text || el.value
        emit(`${label}: ${selected}`, 'input_change')
      }
    }

    document.addEventListener('click', onDocumentClick, true)
    document.addEventListener('submit', onDocumentSubmit, true)
    document.addEventListener('change', onDocumentChange, true)
    return () => {
      document.removeEventListener('click', onDocumentClick, true)
      document.removeEventListener('submit', onDocumentSubmit, true)
      document.removeEventListener('change', onDocumentChange, true)
    }
  }, [selectedPage, platformAdmin, platformLoginMode, effectiveUser])

  async function syncUsersFromBackend(): Promise<DemoUser[]> {
    // Skip in preview: the directory would be fetched with the admin's JWT
    // while the UI presents the previewed role as the caller.
    if (platformAdmin || platformLoginMode || previewUserId || !effectiveUser || !getStoredAccessToken()) {
      return []
    }
    const actorRole = currentUser?.role ?? effectiveUser.role
    const fetchUsers =
      actorRole === 'admin' || actorRole === 'manager'
        ? getAdminUsersApi
        : getUsersDirectoryApi
    const remoteUsers: BackendUserRecord[] = await fetchUsers()
    if (!remoteUsers || remoteUsers.length === 0) {
      setUsers([])
      return []
    }

    const mappedBase = remoteUsers.map(ru => mapBackendUserToRecord(ru))
    const byId = new Map(mappedBase.map(u => [u.id, u]))
    const byEmail = new Map(mappedBase.map(u => [u.email.toLowerCase(), u]))

    const mappedUsers: DemoUser[] = mappedBase.map(u => {
      const sameCompany = (cand: DemoUser) =>
        !u.companyId || !cand.companyId || cand.companyId === u.companyId
      const supRaw = (u.supervision || '').trim()
      const supLower = supRaw.toLowerCase()
      const supMatch = supRaw
        ? byId.get(supRaw) ??
          byEmail.get(supLower) ??
          mappedBase.find(cand => sameCompany(cand) && cand.siteId === u.siteId && cand.name.toLowerCase() === supLower) ??
          mappedBase.find(cand => sameCompany(cand) && cand.name.toLowerCase() === supLower)
        : undefined

      let resolvedManagerId: string | null = u.managerId
      let resolvedSupervisorId: string | null = u.supervisorId

      if (u.role === 'employee') {
        if (supMatch?.role === 'manager' && sameCompany(supMatch)) {
          resolvedManagerId = supMatch.id
        } else {
          resolvedManagerId =
            mappedBase.find(cand => cand.role === 'manager' && sameCompany(cand) && cand.siteId === u.siteId && cand.isActive)?.id ??
            mappedBase.find(cand => cand.role === 'manager' && sameCompany(cand) && cand.isActive)?.id ??
            null
        }
        if (supMatch && sameCompany(supMatch) && (supMatch.role === 'reviewer' || supMatch.role === 'supervisor')) {
          resolvedSupervisorId = supMatch.id
        } else {
          resolvedSupervisorId =
            mappedBase.find(cand => (cand.role === 'reviewer' || cand.role === 'supervisor') && sameCompany(cand) && cand.siteId === u.siteId)?.id ??
            mappedBase.find(cand => (cand.role === 'reviewer' || cand.role === 'supervisor') && sameCompany(cand))?.id ??
            null
        }
      } else if (u.role === 'manager') {
        resolvedSupervisorId =
          (supMatch && sameCompany(supMatch) ? supMatch.id : undefined) ??
          mappedBase.find(cand => (cand.role === 'reviewer' || cand.role === 'supervisor') && sameCompany(cand) && cand.siteId === u.siteId)?.id ??
          mappedBase.find(cand => (cand.role === 'reviewer' || cand.role === 'supervisor') && sameCompany(cand))?.id ??
          null
      }

      return {
        ...u,
        managerId: resolvedManagerId,
        supervisorId: resolvedSupervisorId,
      }
    })

    setUsers(mappedUsers)
    return mappedUsers
  }

  // Sync users from backend database
  useEffect(() => {
    if (platformAdmin || platformLoginMode || previewUserId || !effectiveUser || !getStoredAccessToken()) return
    syncUsersFromBackend().catch((err: any) => {
      console.warn('Could not sync users from backend database:', err)
    })
  }, [effectiveUser?.id, effectiveUser?.role, platformAdmin, platformLoginMode, backendAuthTick, previewUserId])

  useEffect(() => {
    const previewUrls = evidencePreviewUrls.current

    return () => {
      previewUrls.forEach(url => URL.revokeObjectURL(url))
    }
  }, [])

  useEffect(() => {
    if (!currentUserId || currentUser) return

    try {
      sessionStorage.removeItem(SESSION_KEY)
    } catch {
      // Keep the login screen available if storage cleanup fails.
    }
  }, [currentUserId, currentUser])

  function handleNavigate(page: string) {
    if (!effectiveUser) return

    if (!getRoleConfig(effectiveUser.role).navigation.includes(page)) {
      return
    }

    // Drop stale cross-screen targets when navigating elsewhere via menu;
    // the workflow handlers below set the target then navigate, preserving it.
    if (page !== 'Report Viewer') setReportInspectionId(null)
    if (page !== 'Review Queue') {
      setReviewTargetDetectionId(null)
    }

    setUiTraceContext(page, `Open ${page}`)
    reportUiEventApi(page, 'standard')
    setSelectedPage(page)
    // Push (not replace) a history entry so the mobile/browser Back button
    // returns to the previous in-app screen instead of exiting the app.
    // pushState does not fire hashchange, so the hash-sync effects above do
    // not loop; on Back, hashchange/popstate syncs selectedPage back.
    const hash = hashForPage(page)
    if (window.location.hash !== hash) {
      window.history.pushState(null, '', hash)
    }
  }

  function handleLogin(identifier: string, password: string) {
    const normalizedIdentifier = identifier.trim().toLowerCase()

    // In Vitest unit tests, allow synchronous local user resolution
    if (isVitestRuntime()) {
      const localUser = users.find(
        item =>
          item.isActive &&
          (
            item.email.toLowerCase() === normalizedIdentifier ||
            item.employeeId.toLowerCase() === normalizedIdentifier
          ),
      )

      if (localUser && localUser.password === password) {
        try {
          sessionStorage.setItem(SESSION_KEY, localUser.id)
        } catch {}
        setLoginError('')
        setPreviewUserId(null)
        setApiUser(localUser)
        setCurrentUserId(localUser.id)
        setSelectedPage(getDefaultPage(localUser))
        return
      }

      if (localUser && localUser.password !== password) {
        setLoginError('Invalid email, employee ID or password.')
        return
      }
    }

    // Authenticate directly against PostgreSQL backend (/api/v1/auth/login)
    authEpochRef.current += 1
    const loginEpoch = authEpochRef.current
    clearStoredSession()
    try {
      sessionStorage.removeItem(SESSION_KEY)
    } catch {}
    setIsLoggingIn(true)
    setLoginError('')
    loginApi(identifier, password)
      .then(({ user, requiresOnboarding }) => {
        if (authEpochRef.current !== loginEpoch) return
        try {
          sessionStorage.setItem(SESSION_KEY, user.id)
        } catch {}
        setNeedsOnboarding(requiresOnboarding)
        setApiUser(user)
        setCurrentUserId(user.id)
        setPreviewUserId(null)
        setSelectedPage(getDefaultPage(user))
        setLoginError('')
        setUsers(prev => {
          const idx = prev.findIndex(u => u.email.toLowerCase() === user.email.toLowerCase() || u.id === user.id)
          if (idx >= 0) {
            const clone = [...prev]
            clone[idx] = { ...clone[idx], ...user }
            return clone
          }
          return [user, ...prev]
        })
        setBackendAuthTick(prev => prev + 1)
        window.dispatchEvent(new Event('sitesense-auth-synced'))
      })
      .catch((apiErr: any) => {
        setLoginError(apiErr.message || 'Invalid email, employee ID or password.')
      })
      .finally(() => {
        setIsLoggingIn(false)
      })
  }

  function handleLogout() {
    authEpochRef.current += 1
    reportUiEventApi('Logout', platformAdmin ? 'super_admin' : 'standard', 'logout', {
      page: selectedPage,
    })
    logoutApi().catch(() => {})
    try {
      sessionStorage.removeItem(SESSION_KEY)
      sessionStorage.removeItem('sitesense_chat_sessions_cache')
      sessionStorage.removeItem('sitesense_active_chat_session')
    } catch {}
    clearOnboardingPending()
    clearStoredSession()
    setNeedsOnboarding(false)
    setApiUser(null)
    setCurrentUserId(null)
    setPreviewUserId(null)
    // Reset in-memory datasets to their mount-time values so a later login in
    // this tab never shows data synced (or retained after a failed sync)
    // under the previous user.
    setInspections(INSPECTIONS)
    setFindings(INSPECTION_FINDINGS)
    setEvidence(INSPECTION_EVIDENCE)
    setCorrectiveActions(CORRECTIVE_ACTIONS)
    setUsers(initialUsersRef.current)
    setLoginError('')
    setChatMounted(false)
    setUploadMounted(false)
    setSelectedPage('Overview')
  }

  function handlePreviewUser(user: DemoUser) {
    const resolvedUser = users.find(u => u.id === user.id) ?? user
    const actorRole = currentUser?.role
    const canActorPreview = actorRole === 'admin' || actorRole === 'manager'
    if (
      !canActorPreview ||
      !resolvedUser.isActive ||
      resolvedUser.role === 'admin' ||
      (actorRole === 'manager' && (resolvedUser.role === 'manager' || resolvedUser.id === currentUser?.id))
    ) {
      return
    }
    if (
      currentUser?.companyId &&
      resolvedUser.companyId &&
      resolvedUser.companyId !== currentUser.companyId
    ) {
      return
    }
    if (actorRole === 'manager') {
      const managerNames = new Set(
        [
          currentUser?.name,
          `${currentUser?.firstName || ''} ${currentUser?.lastName || ''}`.trim(),
        ]
          .filter(Boolean)
          .map(v => String(v).trim().toLowerCase()),
      )
      const inManagerScope =
        resolvedUser.managerId === currentUser?.id ||
        managerNames.has((resolvedUser.supervision || '').trim().toLowerCase()) ||
        (Boolean(currentUser?.siteId) && resolvedUser.siteId === currentUser?.siteId)
      if (!inManagerScope) {
        return
      }
    }

    setPreviewUserId(resolvedUser.id)
    // ChatPage reads a fixed cache key: drop the real user's cached sessions
    // so they cannot surface under the previewed identity.
    try {
      sessionStorage.removeItem('sitesense_chat_sessions_cache')
    } catch {}
    setChatMounted(false)
    setUploadMounted(false)
    setSelectedPage(getDefaultPage(resolvedUser))
  }

  function handleExitPreview() {
    setPreviewUserId(null)
    try {
      sessionStorage.removeItem('sitesense_chat_sessions_cache')
    } catch {}
    setChatMounted(false)
    setUploadMounted(false)

    if (currentUser) {
      setSelectedPage(getDefaultPage(currentUser))
    }
  }

  async function handleSubmitTaskPhotos(
    task: InspectionRecord,
    files: File[],
    onProgress: (progress: number) => void,
  ): Promise<boolean> {
    const user = effectiveUser

    if (
      !user ||
      user.role !== 'employee' ||
      task.assignedToUserId !== user.id ||
      files.length === 0 ||
      submittingTaskIds.current.has(task.id)
    ) {
      return false
    }

    const currentTask = inspectionsRef.current.find(
      item => item.id === task.id,
    )

    if (
      !currentTask ||
      currentTask.assignedToUserId !== user.id ||
      !ACTIVE_TASK_STATUSES.includes(currentTask.status)
    ) {
      return false
    }

    submittingTaskIds.current.add(task.id)

    try {
      let uploadSuccessful = false
      const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(task.id)

      if (isUuid && getStoredAccessToken()) {
        try {
          await batchUploadMediaApi(task.id, files, onProgress)
          await submitInspectionTaskApi(task.id)
          window.dispatchEvent(new CustomEvent('sitesense-notifications-refresh'))
          uploadSuccessful = true
        } catch (uploadErr) {
          console.warn('Backend task submission error:', uploadErr)
          return false
        }
      }

      if (!uploadSuccessful) {
        onProgress(100)
      }

      const latestTask = inspectionsRef.current.find(
        item => item.id === task.id,
      )

      if (
        !latestTask ||
        latestTask.assignedToUserId !== user.id ||
        !ACTIVE_TASK_STATUSES.includes(latestTask.status)
      ) {
        return false
      }

      const uploadedAt = new Date().toISOString()

      const newEvidence: InspectionEvidence[] = files.map(file => {
        const previewUrl = URL.createObjectURL(file)
        evidencePreviewUrls.current.push(previewUrl)

        return {
          id: createEvidenceId(),
          inspectionId: task.id,
          type: 'Photo',
          fileName: file.name,
          fileSizeLabel: formatFileSize(file.size),
          mimeType: file.type,
          uploadedByUserId: user.id,
          uploadedAt,
          previewUrl,
        }
      })

      const updatedInspections = inspectionsRef.current.map(
        inspection =>
          inspection.id === task.id
            ? {
              ...inspection,
              status: 'Under Review' as const,
              reviewStatus: 'Pending' as const,
              submittedAt: uploadedAt,
              evidenceIds: [
                ...inspection.evidenceIds,
                ...newEvidence.map(item => item.id),
              ],
            }
            : inspection,
      )

      inspectionsRef.current = updatedInspections
      setInspections(updatedInspections)
      setEvidence(previous => [...previous, ...newEvidence])
      if (isUuid && getStoredAccessToken()) {
        syncInspectionsFromBackend()
      }

      return true
    } catch {
      return false
    } finally {
      submittingTaskIds.current.delete(task.id)
    }
  }

  async function handleCreateOrganizationUser(input: CreateAdminUserInput): Promise<DemoUser> {
    const created = await createAdminUserApi(input)
    const mapped = mapBackendUserToRecord(created)
    await syncUsersFromBackend()
    return mapped
  }

  async function handleUpdateOrganizationUser(
    userId: string,
    payload: UpdateAdminUserInput,
  ): Promise<DemoUser | null> {
    const updated = await updateAdminUserApi(userId, payload)
    if (!updated) return null
    const mapped = mapBackendUserToRecord(updated)
    await syncUsersFromBackend()
    return mapped
  }

  async function handleDeleteOrganizationUser(userId: string): Promise<void> {
    await deleteAdminUserApi(userId)
    setUsers(prev => prev.filter(u => u.id !== userId))
    await syncUsersFromBackend()
  }

  function handleAddEmployee(input: {
    name: string
    email: string
    managerId: string
  }): DemoUser | null {
    const normalizedEmail = input.email.trim().toLowerCase()

    const emailExists = users.some(
      user => user.email.toLowerCase() === normalizedEmail,
    )

    if (emailExists) return null

    const manager = users.find(
      user =>
        user.id === input.managerId &&
        user.role === 'manager' &&
        user.isActive,
    )

    if (!manager) {
      return null
    }

    const fallbackSupervisor = users.find(u => u.role === 'reviewer' || u.role === 'supervisor')
    const supervisorId = manager.supervisorId || fallbackSupervisor?.id || null
    const siteId = manager.siteId || null

    const employeeNumber = getNextNumber(users, 'employeeId', 'EMP-')
    const userNumber = getNextNumber(users, 'id', 'USER-')
    const employeeCode = String(employeeNumber || users.length + 1).padStart(3, '0')

    const initialPassword = `SiteSense@2026`

    const newEmployee: DemoUser = {
      id: `USER-${String(userNumber || users.length + 1).padStart(3, '0')}`,
      employeeId: `EMP-${employeeCode}`,
      name: input.name.trim(),
      email: normalizedEmail,
      password: initialPassword,
      role: 'employee',
      supervision: manager.name,
      companyId: manager.companyId ?? null,
      companyName: manager.companyName ?? null,
      siteId,
      siteIds: siteId ? [siteId] : [],
      supervisorId,
      managerId: manager.id,
      isActive: true,
    }

    setUsers(previousUsers => [...previousUsers, newEmployee])

    // Persist to backend Neon PostgreSQL database via POST /api/v1/admin/users
    if (getStoredAccessToken()) {
      createAdminUserApi({
        name: newEmployee.name,
        email: newEmployee.email,
        password: initialPassword,
        role: 'field',
        site_id: manager.siteId,
        supervision: manager.name,
      })
        .then(() => syncUsersFromBackend())
        .catch(err => {
          console.warn('Could not store new employee in backend database:', err)
        })
    }

    return newEmployee
  }

  function handleReassignEmployee(userId: string, managerId: string) {
    const manager = users.find(
      user =>
        user.id === managerId &&
        user.role === 'manager' &&
        user.isActive,
    )

    if (!manager) {
      return
    }

    setUsers(previousUsers =>
      previousUsers.map(user =>
        user.id === userId &&
          user.role === 'employee' &&
          user.isActive
          ? {
            ...user,
            managerId: manager.id,
            supervisorId: manager.supervisorId,
            supervision: manager.name,
            siteId: manager.siteId ?? user.siteId,
          }
          : user,
      ),
    )

    if (getStoredAccessToken()) {
      updateAdminUserApi(userId, {
        site_id: manager.siteId ?? undefined,
        supervision: manager.name,
      })
        .then(() => syncUsersFromBackend())
        .catch(err => {
          console.warn('Backend reassign error:', err)
        })
    }
  }

  function handleDeactivateEmployee(userId: string) {
    if (previewUserId === userId) {
      setPreviewUserId(null)
      setSelectedPage('Overview')
    }

    if (currentUserId === userId) {
      handleLogout()
    }

    setUsers(previousUsers =>
      previousUsers.map(user =>
        user.id === userId && user.role === 'employee'
          ? { ...user, isActive: false }
          : user,
      ),
    )

    if (getStoredAccessToken()) {
      updateAdminUserApi(userId, { is_active: false })
        .then(() => syncUsersFromBackend())
        .catch(err => {
          console.warn('Backend deactivate error:', err)
        })
    }
  }

  function renderDashboard(user: DemoUser) {
    if (
      activePage === 'Sites & Zones' &&
      ['admin', 'supervisor'].includes(user.role)
    ) {
      return <SitesZonesPage currentUser={user} />
    }
    if (
      activePage === 'Zone Editor' &&
      user.role === 'admin'
    ) {
      return <ZoneConfigurationPage currentUser={user} />
    }
    if (
      activePage === 'Team' &&
      (currentUser?.role === 'admin' || currentUser?.role === 'manager') &&
      !previewUser
    ) {
      return (
        <TeamManagement
          users={users}
          currentUser={currentUser}
          initialShowAddForm={openTeamAddUserForm}
          onAddEmployee={handleAddEmployee}
          onReassignEmployee={handleReassignEmployee}
          onDeactivateEmployee={handleDeactivateEmployee}
          onPreviewUser={handlePreviewUser}
          isLiveSynced={Boolean(getStoredAccessToken())}
          onCreateUser={getStoredAccessToken() ? handleCreateOrganizationUser : undefined}
          onUpdateUser={getStoredAccessToken() ? handleUpdateOrganizationUser : undefined}
          onDeleteUser={getStoredAccessToken() ? handleDeleteOrganizationUser : undefined}
          onRefreshUsers={getStoredAccessToken() ? async () => { await syncUsersFromBackend() } : undefined}
        />
      )
    }
    if (
      activePage === 'Password Resets' &&
      currentUser?.role === 'admin' &&
      !previewUser
    ) {
      return (
        <div className="space-y-6">
          <PasswordResetRequestsPanel
            title="Password Reset Approval Requests"
            subtitle="Review and allow password reset requests submitted by team members before they can reset their password."
            emptyMessage="No password reset requests from team members yet."
            loadRequests={getAdminPasswordResetRequestsApi}
            onApprove={approveAdminPasswordResetRequestApi}
            onReject={rejectAdminPasswordResetRequestApi}
          />
        </div>
      )
    }
    if (activePage === 'Team' && user.role === 'supervisor') {
      return <SupervisorDashboard currentUser={user} users={users} />
    }

    if (activePage === 'My Tasks' && user.role === 'employee') {
      return (
        <MyTasks
          currentUser={user}
          inspections={inspections}
          onSubmitTaskPhotos={handleSubmitTaskPhotos}
        />
      )
    }

    if (activePage === 'Upload') {
      return null
    }

    if (activePage === 'My History' && user.role === 'employee') {
      return (
        <MyHistory
          currentUser={user}
          inspections={inspections}
          evidence={evidence}
        />
      )
    }

    if (activePage === 'Inspections') {
      return (
        <InspectionDashboard
          currentUser={user}
          users={users}
          inspections={inspections}
          setInspections={setInspections}
          findings={findings}
          setFindings={setFindings}
          evidence={evidence}
          setEvidence={setEvidence}
          correctiveActions={correctiveActions}
          setCorrectiveActions={setCorrectiveActions}
          onRefresh={syncInspectionsFromBackend}
          onOpenReport={inspectionId => {
            setReportInspectionId(inspectionId)
            handleNavigate('Report Viewer')
          }}
        />
      )
    }

    // Single review surface: type filtering (all/detections/documents) and
    // the history tab live inside ReviewQueue itself.
    if (activePage === 'Review Queue') {
      return (
        <ReviewQueue
          currentUser={user}
          users={users}
          inspections={inspections}
          setInspections={setInspections}
          evidence={evidence}
          findings={findings}
          correctiveActions={correctiveActions}
          initialSelectedItemId={reviewTargetDetectionId ?? undefined}
        />
      )
    }

    if (activePage === 'Policies & Knowledge') {
      return (
        <PolicyManagementPage
          currentUser={user}
          onNavigate={handleNavigate}
        />
      )
    }
    if (
      activePage === 'Report Viewer' &&
      ['admin', 'supervisor', 'manager', 'reviewer'].includes(user.role)
    ) {
      return (
        <ReportViewer
          currentUser={user}
          users={users}
          inspections={inspections}
          findings={findings}
          evidence={evidence}
          correctiveActions={correctiveActions}
          initialInspectionId={reportInspectionId}
          onOpenReviewQueue={detectionId => {
            setReviewTargetDetectionId(detectionId)
            handleNavigate('Review Queue')
          }}
        />
      )
    }
    if (activePage === 'Agent Trace') {
      return <AgentTraceViewer currentUser={user} />
    }
    if (
      activePage === 'Settings' &&
      currentUser?.role === 'admin' &&
      !previewUser
    ) {
      return <AdminSettings onNavigate={handleNavigate} />
    }
    if (activePage === 'Help & Support') {
      return (
        <HelpSupportPage
          currentUser={user}
          onNavigate={handleNavigate}
        />
      )
    }
    if (activePage === 'Intelligence Chat') {
      return null
    }

    if (
      activePage === 'Overview' ||
      activePage === 'My Dashboard'
    ) {
      switch (user.role) {
        case 'admin':
          return (
            <Overview
              inspections={inspections}
              currentUser={user}
              users={users}
              onNavigate={page => {
                if (page !== 'Team') setOpenTeamAddUserForm(false)
                handleNavigate(page)
              }}
              onQuickAddUser={() => setOpenTeamAddUserForm(true)}
            />
          )

        case 'supervisor':
          return (
            <SupervisorDashboard
              currentUser={user}
              users={users}
            />
          )

        case 'manager':
          return (
            <ManagerDashboard
              currentUser={user}
              users={users}
              inspections={inspections}
              findings={findings}
              correctiveActions={correctiveActions}
              onNavigate={handleNavigate}
            />
          )

        case 'employee':
          return (
            <EmployeeDashboard
              currentUser={user}
              inspections={inspections}
              onNavigate={handleNavigate}
              onCreateInspection={record =>
                setInspections(prev => [record, ...prev])
              }
            />
          )
      }
    }

    if (allowedPages.includes(activePage)) {
      return (
        <div className="flex min-h-[400px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white text-center">
          <h2 className="text-xl font-semibold text-slate-800">
            {activePage}
          </h2>
          <p className="mt-2 text-sm text-slate-500">
            This workspace module is coming soon.
          </p>
        </div>
      )
    }

    return (
      <ScreenState
        kind="permission_denied"
        title={`Access restricted: ${activePage}`}
        description="Your current role does not have permission to access this workspace module."
        actionLabel="Go to default workspace"
        onAction={() => handleNavigate(getDefaultPage(user))}
      />
    )
  }

  useEffect(() => {
    if (
      activePage === 'Intelligence Chat' &&
      allowedPages.includes('Intelligence Chat') &&
      !chatMounted
    ) {
      setChatMounted(true)
    }
  }, [activePage, allowedPages, chatMounted])

  useEffect(() => {
    if (
      activePage === 'Upload' &&
      allowedPages.includes('Upload') &&
      !uploadMounted
    ) {
      setUploadMounted(true)
    }
  }, [activePage, allowedPages, uploadMounted])

  if (platformAdmin) {
    return (
      <PlatformLayout
        admin={platformAdmin}
        platformName={platformSettings.platformName}
        administrators={platformAdministrators}
        onAdministratorsChange={handlePlatformAdministratorsChange}
        settings={platformSettings}
        onSaveSettings={handlePlatformSettingsSave}
        invitations={platformCompanyInvitations}
        onInvitationsChange={setPlatformCompanyInvitations}
        onSendInvitation={handleSendPlatformCompanyInvitation}
        isSynced={isPlatformSynced}
        companies={isPlatformSynced ? platformCompanies : undefined}
        adminUsers={isPlatformSynced ? platformAdminUsers : undefined}
        onCompaniesChange={isPlatformSynced ? setPlatformCompanies : undefined}
        requests={isPlatformSynced ? platformRequests : undefined}
        onRequestsChange={isPlatformSynced ? setPlatformRequests : undefined}
        onCreateCompany={isPlatformSynced ? handleCreatePlatformCompany : undefined}
        onUpdateCompany={isPlatformSynced ? handleUpdatePlatformCompany : undefined}
        onDeleteCompany={isPlatformSynced ? handleDeletePlatformCompany : undefined}
        onRefreshInvitations={isPlatformSynced ? handleRefreshPlatformInvitations : undefined}
        onTransitionRequest={isPlatformSynced ? handleTransitionPlatformRequest : undefined}
        onRecordReminderRequest={isPlatformSynced ? handleRecordPlatformRequestReminder : undefined}
        onApproveSubscriptionRequest={isPlatformSynced ? handleApprovePlatformSubscriptionRequest : undefined}
        onRejectSubscriptionRequest={isPlatformSynced ? handleRejectPlatformSubscriptionRequest : undefined}
        onUpdateSubscriptionDates={isPlatformSynced ? handleUpdatePlatformSubscriptionDates : undefined}
        onRevokeSubscription={isPlatformSynced ? handleRevokePlatformSubscription : undefined}
        subscriptionPlans={platformSubscriptionPlans}
        onCreateSubscriptionPlan={isPlatformSynced ? handleCreatePlatformSubscriptionPlan : undefined}
        onUpdateSubscriptionPlan={isPlatformSynced ? handleUpdatePlatformSubscriptionPlan : undefined}
        onCreateAdministrator={isPlatformSynced ? handleCreatePlatformAdministrator : undefined}
        onUpdateAdministrator={isPlatformSynced ? handleUpdatePlatformAdministrator : undefined}
        onChangeAdministratorStatus={isPlatformSynced ? handleChangePlatformAdministratorStatus : undefined}
        onDeleteAdministrator={isPlatformSynced ? handleDeletePlatformAdministrator : undefined}
        onLogout={() => {
          if (isPlatformSynced) {
            void platformLogoutApi()
          }
          clearPlatformSession()
          setPlatformAdmin(null)
          setPlatformLoginMode(true)
        }}
      />
    )
  }

  if (platformLoginMode) {
    return (
      <PlatformLogin
        platformName={platformSettings.platformName}
        administrators={platformAdministrators}
        isSynced={isPlatformSynced}
        onLogin={handlePlatformLogin}
      />
    )
  }

  if (!currentUser || !effectiveUser) {
    return (
      <Login
        onLogin={handleLogin}
        error={loginError}
        isLoading={isLoggingIn}
      />
    )
  }

  if (needsOnboarding) {
    return (
      <FirstLoginOnboarding
        user={currentUser}
        onComplete={updatedUser => {
          setNeedsOnboarding(false)
          setApiUser(updatedUser)
          setCurrentUserId(updatedUser.id)
          setSelectedPage(getDefaultPage(updatedUser))
          setUsers(prev => {
            const idx = prev.findIndex(
              u => u.email.toLowerCase() === updatedUser.email.toLowerCase() || u.id === updatedUser.id,
            )
            if (idx >= 0) {
              const clone = [...prev]
              clone[idx] = { ...clone[idx], ...updatedUser }
              return clone
            }
            return [updatedUser, ...prev]
          })
          setBackendAuthTick(prev => prev + 1)
          window.dispatchEvent(new Event('sitesense-auth-synced'))
        }}
        onLogout={handleLogout}
      />
    )
  }

  const canUseChat = allowedPages.includes('Intelligence Chat')
  const showChatPage = canUseChat && activePage === 'Intelligence Chat'
  const canUseUpload = allowedPages.includes('Upload')
  const showUploadPage = canUseUpload && activePage === 'Upload'

  if (subscriptionAccess === 'blocked') {
    return <SubscriptionRequiredScreen onRefreshAccess={() => { void refreshSubscriptionAccess() }} />
  }

  return (
    <AppLayout
      activePage={activePage}
      onNavigate={handleNavigate}
      currentUser={effectiveUser}
      actualUser={currentUser}
      isPreviewMode={Boolean(previewUser)}
      onExitPreview={handleExitPreview}
      onLogout={handleLogout}
    >
      {activePage !== 'Intelligence Chat' &&
        activePage !== 'Upload' &&
        renderDashboard(effectiveUser)}
      {(uploadMounted || showUploadPage) && canUseUpload && (
        <div className={showUploadPage ? 'block' : 'hidden'}>
          <UploadPage
            key={effectiveUser.id}
            currentUser={effectiveUser}
            inspections={inspections}
            evidence={evidence}
            onInspect={() => handleNavigate('Inspections')}
            onNavigate={handleNavigate}
            onUploadComplete={syncInspectionsFromBackend}
            onSubmitTaskPhotos={handleSubmitTaskPhotos}
          />
        </div>
      )}
      {(chatMounted || showChatPage) && canUseChat && (
        <div className={showChatPage ? 'flex min-h-0 flex-1 flex-col' : 'hidden'}>
          <ChatPage
            currentUser={effectiveUser}
            onOpenAgentTrace={() => handleNavigate('Agent Trace')}
          />
        </div>
      )}
    </AppLayout>
  )
}

export default function App() {
  return (
    <UiStateProvider>
      <AppContent />
    </UiStateProvider>
  )
}
