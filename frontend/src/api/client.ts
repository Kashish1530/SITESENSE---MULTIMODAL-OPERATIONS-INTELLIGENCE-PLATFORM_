/**
 * SiteSense API Client and Integration Layer
 * Connects frontend UI to FastAPI backend running on http://localhost:8000/api/v1
 */

import type { DemoRole } from '../data/roles'
import type { DemoUser, DemoSite } from '../data/users'

const isVitestEnv =
  Boolean((import.meta as any).env?.VITEST) ||
  (import.meta as any).env?.MODE === 'test' ||
  Boolean((globalThis as any).process?.env?.VITEST)
const isBrowserApp =
  !isVitestEnv &&
  typeof window !== 'undefined' &&
  typeof window.location?.origin === 'string' &&
  window.location.origin.startsWith('http') &&
  window.location.port !== '8000'

export const API_BASE_URL =
  (import.meta as any).env?.VITE_API_BASE_URL ||
  (isBrowserApp ? '/api/v1' : 'http://localhost:8000/api/v1')

let _currentUiPage = ''
let _currentUiAction = ''
let _currentUiActionAt = 0

export function setUiTraceContext(page?: string, action?: string): void {
  if (typeof page === 'string' && page.trim()) {
    _currentUiPage = page.trim().slice(0, 80)
  }
  if (typeof action === 'string' && action.trim()) {
    _currentUiAction = action.trim().slice(0, 80)
    _currentUiActionAt = Date.now()
  }
}

function getUiTraceHeaders(): Record<string, string> {
  const out: Record<string, string> = {}
  if (_currentUiPage) {
    out['X-UI-Page'] = _currentUiPage
  } else if (typeof window !== 'undefined' && window.location?.hash) {
    out['X-UI-Page'] = window.location.hash.replace(/^#\/?/, '').slice(0, 80) || 'App'
  }
  if (_currentUiAction && Date.now() - _currentUiActionAt < 10_000) {
    out['X-UI-Action'] = _currentUiAction
  }
  return out
}

const ACCESS_TOKEN_KEY = 'sitesense_access_token'
const REFRESH_TOKEN_KEY = 'sitesense_refresh_token'
const AUTH_USER_KEY = 'sitesense_auth_user'

export type BackendRole = 'admin' | 'manager' | 'field' | 'reviewer'
export type FrontendRole = 'admin' | 'manager' | 'employee' | 'reviewer' | 'supervisor'

/**
 * Role Mapper:
 * employee   <-> field
 * reviewer   <-> reviewer
 * manager    <-> manager
 * admin      <-> admin
 */
export function toFrontendRole(backendRole: string): DemoRole {
  const normalized = (backendRole || '').trim().toLowerCase()
  switch (normalized) {
    case 'field':
      return 'employee'
    case 'reviewer':
      return 'reviewer'
    case 'supervisor':
      return 'supervisor'
    case 'manager':
      return 'manager'
    case 'admin':
      return 'admin'
    default:
      return 'employee'
  }
}

export function toBackendRole(frontendRole: string): BackendRole {
  const normalized = (frontendRole || '').trim().toLowerCase()
  switch (normalized) {
    case 'employee':
      return 'field'
    case 'reviewer':
    case 'supervisor':
      return 'reviewer'
    case 'manager':
      return 'manager'
    case 'admin':
      return 'admin'
    default:
      return 'field'
  }
}

export function getStoredAccessToken(): string | null {
  try {
    return sessionStorage.getItem(ACCESS_TOKEN_KEY)
  } catch {
    return null
  }
}

export function getStoredRefreshToken(): string | null {
  try {
    return sessionStorage.getItem(REFRESH_TOKEN_KEY)
  } catch {
    return null
  }
}

export function getStoredAuthUser(): DemoUser | null {
  try {
    const raw = sessionStorage.getItem(AUTH_USER_KEY)
    if (!raw) return null
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function setStoredSession(
  accessToken: string,
  refreshToken: string,
  user: DemoUser,
) {
  try {
    sessionStorage.setItem(ACCESS_TOKEN_KEY, accessToken)
    sessionStorage.setItem(REFRESH_TOKEN_KEY, refreshToken)
    sessionStorage.setItem(AUTH_USER_KEY, JSON.stringify(user))
    // Remove any legacy shared localStorage tokens so tabs stay strictly isolated
    localStorage.removeItem(ACCESS_TOKEN_KEY)
    localStorage.removeItem(REFRESH_TOKEN_KEY)
    localStorage.removeItem(AUTH_USER_KEY)
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event('sitesense-auth-changed'))
    }
  } catch {
    // Storage quota or restriction fallback
  }
}

export function clearStoredSession() {
  try {
    sessionStorage.removeItem(ACCESS_TOKEN_KEY)
    sessionStorage.removeItem(REFRESH_TOKEN_KEY)
    sessionStorage.removeItem(AUTH_USER_KEY)
    localStorage.removeItem(ACCESS_TOKEN_KEY)
    localStorage.removeItem(REFRESH_TOKEN_KEY)
    localStorage.removeItem(AUTH_USER_KEY)
  } catch {
    // ignore
  }
}

export interface ApiError {
  code: string
  message: string
  detail?: any
}

export class ApiException extends Error {
  code: string
  detail?: any
  status: number

  constructor(status: number, message: string, code = 'API_ERROR', detail?: any) {
    super(message)
    this.name = 'ApiException'
    this.status = status
    this.code = code
    this.detail = detail
  }
}

/**
 * Standard fetch wrapper handling Bearer token and JSON responses
 */
export async function apiFetch<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getStoredAccessToken()
  const url = endpoint.startsWith('http') ? endpoint : `${API_BASE_URL}${endpoint}`

  const headers = new Headers(options.headers || {})
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }
  const uiHeaders = getUiTraceHeaders()
  if (uiHeaders['X-UI-Page'] && !headers.has('X-UI-Page')) {
    headers.set('X-UI-Page', uiHeaders['X-UI-Page'])
  }
  if (uiHeaders['X-UI-Action'] && !headers.has('X-UI-Action')) {
    headers.set('X-UI-Action', uiHeaders['X-UI-Action'])
  }

  // If body is not FormData, default to application/json
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(url, {
    ...options,
    headers,
  })

  // Handle 401 Unauthorized token refresh attempt if refresh token available
  if (response.status === 401 && !endpoint.includes('/auth/login') && !endpoint.includes('/auth/refresh')) {
    const refreshToken = getStoredRefreshToken()
    if (refreshToken) {
      try {
        const refreshRes = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        })
        if (refreshRes.ok) {
          const tokenData = await refreshRes.json()
          const newAccessToken = tokenData.access_token || tokenData.token
          const newRefreshToken = tokenData.refresh_token
          const currentUser = getStoredAuthUser()
          if (currentUser) {
            setStoredSession(newAccessToken, newRefreshToken, currentUser)
          }
          headers.set('Authorization', `Bearer ${newAccessToken}`)
          const retryRes = await fetch(url, {
            ...options,
            headers,
          })
          if (retryRes.ok) {
            if (retryRes.status === 204) {
              return undefined as unknown as T
            }
            const retryType = retryRes.headers.get('content-type') || ''
            if (retryType.includes('application/json')) {
              return (await retryRes.json()) as T
            }
            return (await retryRes.text()) as unknown as T
          }
        }
      } catch {
        // Fall through to error
      }
    }
  }

  if (!response.ok) {
    let errorCode = 'HTTP_ERROR'
    let errorMessage = `HTTP Error ${response.status}: ${response.statusText}`
    let errorDetail: any = null

    try {
      const data = await response.json()
      if (data?.error) {
        errorCode = data.error.code || errorCode
        errorMessage = data.error.message || errorMessage
        errorDetail = data.error.detail
      } else if (data?.detail) {
        errorMessage = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
        errorDetail = data.detail
      }
    } catch {
      // Non-JSON response
    }

    throw new ApiException(response.status, errorMessage, errorCode, errorDetail)
  }

  // Check if response has content
  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    return (await response.json()) as T
  }
  return (await response.text()) as unknown as T
}

// ==========================================
// AUTH API
// ==========================================

export function formatUserCode(id: string, role: string, serialNo?: number | null): string {
  if (serialNo != null && Number.isFinite(serialNo)) {
    const r = (role || '').toLowerCase()
    const prefix = r === 'admin' ? 'ADM' : r === 'manager' ? 'MGR' : r === 'reviewer' || r === 'supervisor' ? 'REV' : 'EMP'
    return `${prefix}-${String(serialNo).padStart(3, '0')}`
  }
  return `EMP-${String(id).slice(0, 6).toUpperCase()}`
}

export interface BackendUserRecord {
  id: string
  user_id?: string | null
  serial_no?: number | null
  first_name?: string | null
  last_name?: string | null
  name: string
  email: string
  role: string
  supervision?: string | null
  company_id?: string | null
  company_name?: string | null
  site_id?: string | null
  site_ids?: string[]
  site_names?: string[]
  gender?: string | null
  is_active?: boolean
  address?: {
    city?: string
    state?: string
    country?: string
    pincode?: string
  } | null
  city?: string | null
  state?: string | null
  country?: string | null
  pincode?: string | null
  created_at?: string | null
  updated_at?: string | null
  last_login_at?: string | null
  sites?: Array<{ id: string; name: string }>
  email_delivery_status?: 'sent' | 'failed' | 'skipped' | null
  email_delivery_recipient?: string | null
  email_delivery_error?: string | null
}

export function mapBackendUserToRecord(
  ru: BackendUserRecord,
  stored?: DemoUser | null,
): DemoUser {
  const frontendRole = toFrontendRole(ru.role)
  const siteId = ru.site_id !== undefined ? ru.site_id : (stored?.siteId ?? null)
  const siteIds = Array.isArray(ru.site_ids)
    ? ru.site_ids
    : Array.isArray(ru.sites)
      ? ru.sites.map(s => s.id)
      : siteId
        ? [siteId]
        : []
  const siteNames = Array.isArray(ru.site_names)
    ? ru.site_names
    : Array.isArray(ru.sites)
      ? ru.sites.map(s => s.name)
      : stored?.siteNames ?? []
  const addr = ru.address ?? (
    ru.city || ru.state || ru.country || ru.pincode
      ? {
          ...(ru.city ? { city: ru.city } : {}),
          ...(ru.state ? { state: ru.state } : {}),
          ...(ru.country ? { country: ru.country } : {}),
          ...(ru.pincode ? { pincode: ru.pincode } : {}),
        }
      : stored?.address ?? null
  )

  return {
    id: ru.id,
    employeeId: formatUserCode(ru.id, ru.role, ru.serial_no),
    serialNo: ru.serial_no ?? stored?.serialNo ?? null,
    firstName: ru.first_name ?? stored?.firstName ?? null,
    lastName: ru.last_name ?? stored?.lastName ?? null,
    name: ru.name,
    email: ru.email,
    password: '',
    role: frontendRole,
    supervision: ru.supervision ?? stored?.supervision ?? null,
    companyId: ru.company_id ?? stored?.companyId ?? null,
    companyName: ru.company_name ?? stored?.companyName ?? null,
    siteId,
    siteIds,
    siteNames,
    supervisorId: stored?.supervisorId ?? null,
    managerId: stored?.managerId ?? null,
    gender: ru.gender ?? stored?.gender ?? null,
    address: addr,
    isActive: ru.is_active ?? true,
    createdAt: ru.created_at ?? stored?.createdAt ?? null,
    updatedAt: ru.updated_at ?? stored?.updatedAt ?? null,
    lastLoginAt: ru.last_login_at ?? stored?.lastLoginAt ?? null,
    emailDeliveryStatus: ru.email_delivery_status ?? null,
    emailDeliveryRecipient: ru.email_delivery_recipient ?? null,
    emailDeliveryError: ru.email_delivery_error ?? null,
  }
}

const AUTH_ONBOARDING_KEY = 'sitesense_auth_onboarding'

export function isOnboardingPending(): boolean {
  try {
    return typeof window !== 'undefined' && window.sessionStorage.getItem(AUTH_ONBOARDING_KEY) === '1'
  } catch {
    return false
  }
}

export function clearOnboardingPending(): void {
  try {
    if (typeof window !== 'undefined') window.sessionStorage.removeItem(AUTH_ONBOARDING_KEY)
  } catch {}
}

export async function loginApi(
  identifier: string,
  password: string,
): Promise<{ user: DemoUser; token: string; requiresOnboarding: boolean }> {
  // Always clear any prior session before authenticating a new account
  clearStoredSession()
  clearOnboardingPending()

  const payload = {
    email: identifier.trim(),
    password: password.trim(),
  }

  const data = await apiFetch<{
    token: string
    access_token: string
    refresh_token: string
    requires_onboarding?: boolean
    user: BackendUserRecord & { requires_onboarding?: boolean }
  }>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  })

  const mappedUser = mapBackendUserToRecord(data.user)
  const requiresOnboarding = Boolean(data.requires_onboarding ?? data.user?.requires_onboarding)

  setStoredSession(data.access_token || data.token, data.refresh_token, mappedUser)
  try {
    if (typeof window !== 'undefined') {
      if (requiresOnboarding) window.sessionStorage.setItem(AUTH_ONBOARDING_KEY, '1')
      else window.sessionStorage.removeItem(AUTH_ONBOARDING_KEY)
    }
  } catch {}

  return { user: mappedUser, token: data.access_token || data.token, requiresOnboarding }
}

export async function firstLoginSetupApi(payload: {
  new_password: string
  first_name?: string
  last_name?: string
  gender: string
  country: string
  state: string
  city: string
  pincode: string
  address?: string
}): Promise<{ user: DemoUser; token: string }> {
  const data = await apiFetch<{
    token: string
    access_token: string
    refresh_token: string
    user: BackendUserRecord
  }>('/auth/first-login-setup', {
    method: 'POST',
    body: JSON.stringify(payload),
  })

  const mappedUser = mapBackendUserToRecord(data.user)
  setStoredSession(data.access_token || data.token, data.refresh_token, mappedUser)
  clearOnboardingPending()
  return { user: mappedUser, token: data.access_token || data.token }
}

export async function forgotPasswordApi(
  identifier: string,
): Promise<{ success: boolean; message: string }> {
  return await apiFetch<{ success: boolean; message: string }>('/auth/forgot-password', {
    method: 'POST',
    body: JSON.stringify({ identifier: identifier.trim() }),
  })
}

export async function getResetPasswordStatusApi(
  token: string,
): Promise<{ status: string; portal: string }> {
  return await apiFetch<{ status: string; portal: string }>(
    `/auth/reset-password/status?token=${encodeURIComponent(token)}`,
  )
}

export async function confirmResetPasswordApi(
  token: string,
  newPassword: string,
): Promise<{ success: boolean; portal: string; message: string }> {
  return await apiFetch<{ success: boolean; portal: string; message: string }>(
    '/auth/reset-password',
    {
      method: 'POST',
      body: JSON.stringify({ token, new_password: newPassword }),
    },
  )
}

export async function logoutApi(): Promise<void> {
  const refresh = getStoredRefreshToken()
  try {
    await apiFetch('/auth/logout', {
      method: 'POST',
      body: JSON.stringify(refresh ? { refresh_token: refresh } : {}),
    })
  } catch {
    // Ignore backend failure on logout
  } finally {
    clearOnboardingPending()
    clearStoredSession()
  }
}

export async function getCurrentUserApi(): Promise<DemoUser | null> {
  try {
    const data = await apiFetch<BackendUserRecord>('/auth/me')
    const stored = getStoredAuthUser()
    const matchingStored = stored && stored.id === data.id ? stored : null
    return mapBackendUserToRecord(data, matchingStored)
  } catch {
    return null
  }
}

// ==========================================
// SITES API
// ==========================================

export interface ApiSite {
  id: string
  name: string
  type: string
  location?: string
  city?: string | null
  state?: string | null
  country?: string | null
  pincode?: string | null
  active: boolean
  company_id?: string | null
  company_name?: string | null
  user_id?: string | null
  supervisor_name?: string | null
  total_inspections?: number
}

export interface ApiCompany {
  id: string
  serial_no?: number | null
  name: string
  code: string
  industry: string
}

export async function getCompaniesApi(): Promise<ApiCompany[]> {
  const data = await apiFetch<any>('/sites/companies')
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getSitesApi(): Promise<DemoSite[]> {
  const data = await apiFetch<any>('/sites')
  const list: ApiSite[] = Array.isArray(data) ? data : (data?.items || [])
  return list.map(s => ({
    id: s.id,
    name: s.name,
    region: s.location || [s.city, s.state, s.country].filter(Boolean).join(', '),
    type: s.type,
    location: s.location || [s.city, s.state, s.country].filter(Boolean).join(', ') || 'Operational Zone',
    active: s.active,
    companyId: s.company_id ?? null,
    companyName: s.company_name ?? null,
    userId: s.user_id ?? null,
    supervisorName: s.supervisor_name ?? null,
  }))
}

export async function createSiteApi(payload: {
  name: string
  type: string
  location?: string
  city?: string | null
  state?: string | null
  country?: string | null
  pincode?: string | null
  company_id?: string | null
  user_id?: string | null
  supervisor_name?: string | null
  active?: boolean
  is_active?: boolean
}): Promise<DemoSite> {
  const computedLocation =
    payload.location?.trim() ||
    [payload.city, payload.state, payload.country].filter(Boolean).join(', ') ||
    'Operational Zone'
  const s = await apiFetch<ApiSite>('/sites', {
    method: 'POST',
    body: JSON.stringify({
      ...payload,
      location: computedLocation,
    }),
  })
  return {
    id: s.id,
    name: s.name,
    region: s.location || [s.city, s.state, s.country].filter(Boolean).join(', '),
    type: s.type,
    location: s.location || computedLocation,
    active: s.active,
    companyId: s.company_id ?? null,
    companyName: s.company_name ?? null,
    userId: s.user_id ?? null,
    supervisorName: s.supervisor_name ?? null,
  }
}

export async function updateSiteApi(
  siteId: string,
  payload: {
    name?: string
    type?: string
    city?: string | null
    state?: string | null
    country?: string | null
    pincode?: string | null
    supervisor_name?: string | null
    active?: boolean
  },
): Promise<DemoSite> {
  const s = await apiFetch<ApiSite>(`/sites/${siteId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
  return {
    id: s.id,
    name: s.name,
    region: s.location || [s.city, s.state, s.country].filter(Boolean).join(', '),
    type: s.type,
    location: s.location || [s.city, s.state, s.country].filter(Boolean).join(', ') || 'Operational Zone',
    active: s.active,
    companyId: s.company_id ?? null,
    companyName: s.company_name ?? null,
    userId: s.user_id ?? null,
    supervisorName: s.supervisor_name ?? null,
  }
}

// ==========================================
// INSPECTIONS API
// ==========================================

export interface BackendInspectionItem {
  id: string
  inspection_id?: string
  serial_no?: number | null
  site_id: string
  site_name?: string
  user_id?: string
  assigned_to_user_id?: string | null
  assigned_by_user_id?: string | null
  due_date?: string | null
  status: string
  job_id?: string
  pass_rate?: number | null
  summary?: string | null
  comments?: string | null
  created_at: string
  updated_at?: string | null
  media?: BackendMediaItem[]
}

export async function getInspectionsApi(siteId?: string): Promise<BackendInspectionItem[]> {
  const query = siteId ? `?site_id=${siteId}` : ''
  const data = await apiFetch<any>(`/inspections${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getInspectionDetailApi(id: string): Promise<any> {
  return await apiFetch<any>(`/inspections/${id}`)
}

export interface BackendDetectionItem {
  id: string
  media_id: string
  site_id?: string | null
  class_name: string
  bbox?: number[] | null
  confidence: number
  zone?: string | null
  frame_no?: number | null
  track_id?: number | null
  timestamp_seconds?: number | null
  created_at?: string | null
}

export interface BackendMediaItem {
  id: string
  inspection_id: string
  type: string
  path: string
  filename?: string | null
  is_annotated?: boolean
  annotated_path?: string | null
  created_at?: string
}

export interface BackendExtractionItem {
  id: string
  media_id: string
  field_name: string
  value: string
  confidence: number
  status?: string | null
  reviewed_by?: string | null
}

export interface BackendFindingItem {
  id: string
  inspection_id: string
  rule_id: string
  rule_name?: string | null
  status: string
  evidence_ids: string[]
  reasoning?: string | null
  severity?: string | null
}

export interface BackendInspectionDetail {
  inspection: BackendInspectionItem
  media: BackendMediaItem[]
  detections: BackendDetectionItem[]
  extractions: BackendExtractionItem[]
  findings: BackendFindingItem[]
}

export interface DetectionReportCompliance {
  finding_id?: string | null
  status?: string | null
  severity?: string | null
  rule_id?: string | null
  rule_name?: string | null
  interpretation?: string | null
  policy_reference?: string | null
}

export interface DetectionReportEvidence {
  media_id: string
  media_type: string
  filename?: string | null
  mime_type?: string | null
  is_annotated: boolean
  annotated_available: boolean
  original_available: boolean
  frame_no?: number | null
  timestamp_sec?: number | null
  bbox: number[]
}

export interface DetectionReport {
  detection_id: string
  inspection_id: string
  site_id?: string | null
  media_id: string
  report_id?: string | null
  generation_status?: string | null
  generation_error?: string | null
  class_name: string
  confidence: number
  zone?: string | null
  frame_no?: number | null
  track_id?: number | null
  timestamp_seconds?: number | null
  bbox: number[]
  model_version?: string | null
  created_at: string
  observation: string
  compliance?: DetectionReportCompliance | null
  recommendation: string
  recommendation_source: string
  report_status: string
  message?: string | null
  evidence?: DetectionReportEvidence | null
  policy_reference?: string | null
  agent_run_id?: string | null
  trace_id?: string | null
  tools_used?: string[]
  sources_used?: string[]
  download_url?: string | null
  stored_summary?: string | null
  agent_run_trace?: Record<string, unknown> | null
  generated_at: string
}

export interface DetectionAgentReportItem {
  detection_id: string
  inspection_id: string
  site_id?: string | null
  eligible: boolean
  reason?: string | null
  status: string
  report_id?: string | null
  policy_reference?: string | null
  download_url?: string | null
  summary?: string | null
  agent_run_id?: string | null
  trace_id?: string | null
  tools_used: string[]
  sources_used: string[]
  report?: DetectionReport | null
}

export interface InspectionDetectionAgentReportBatchResponse {
  inspection_id: string
  site_id?: string | null
  total_detections: number
  eligible_count: number
  generated_count: number
  skipped_count: number
  uncertain_count?: number
  failed_count: number
  items: DetectionAgentReportItem[]
}

export async function getDetectionReportApi(
  inspectionId: string,
  detectionId: string,
): Promise<DetectionReport> {
  return await apiFetch<DetectionReport>(
    `/inspections/${encodeURIComponent(inspectionId)}/detections/${encodeURIComponent(detectionId)}/report`,
  )
}

export async function generateDetectionAgentReportApi(
  inspectionId: string,
  detectionId: string,
  options: { export_pdf?: boolean; force?: boolean } = {},
): Promise<DetectionAgentReportItem> {
  return await apiFetch<DetectionAgentReportItem>(
    `/inspections/${encodeURIComponent(inspectionId)}/detections/${encodeURIComponent(detectionId)}/report`,
    {
      method: 'POST',
      body: JSON.stringify({ export_pdf: options.export_pdf ?? true, force: options.force ?? true }),
    },
  )
}

export async function generateInspectionDetectionReportsApi(
  inspectionId: string,
  options: { export_pdf?: boolean; force?: boolean; only_violations?: boolean } = {},
): Promise<InspectionDetectionAgentReportBatchResponse> {
  return await apiFetch<InspectionDetectionAgentReportBatchResponse>(
    `/inspections/${encodeURIComponent(inspectionId)}/detections/reports/generate`,
    {
      method: 'POST',
      body: JSON.stringify({
        export_pdf: options.export_pdf ?? true,
        force: options.force ?? true,
        only_violations: options.only_violations ?? false,
      }),
    },
  )
}

export async function createInspectionApi(
  siteId: string,
  summary?: string,
  options?: {
    assignedToUserId?: string
    dueDate?: string
  },
): Promise<BackendInspectionItem> {
  const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
  const bodyPayload: Record<string, unknown> = {
    site_id: siteId,
    summary,
  }
  if (options?.assignedToUserId && uuidRe.test(options.assignedToUserId)) {
    bodyPayload.assigned_to_user_id = options.assignedToUserId
  }
  if (options?.dueDate) {
    bodyPayload.due_date = options.dueDate
  }
  return await apiFetch<BackendInspectionItem>('/inspections', {
    method: 'POST',
    body: JSON.stringify(bodyPayload),
  })
}

export async function updateInspectionApi(
  inspectionId: string,
  payload: {
    siteId?: string
    summary?: string
    assignedToUserId?: string | null
    dueDate?: string | null
    status?: string
    comments?: string
  },
): Promise<BackendInspectionItem> {
  const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
  const bodyPayload: Record<string, unknown> = {}
  if (payload.siteId && uuidRe.test(payload.siteId)) {
    bodyPayload.site_id = payload.siteId
  }
  if (payload.summary !== undefined) {
    bodyPayload.summary = payload.summary
  }
  if (payload.assignedToUserId !== undefined) {
    bodyPayload.assigned_to_user_id =
      payload.assignedToUserId && uuidRe.test(payload.assignedToUserId)
        ? payload.assignedToUserId
        : null
  }
  if (payload.dueDate !== undefined) {
    bodyPayload.due_date = payload.dueDate || null
  }
  if (payload.status !== undefined) {
    bodyPayload.status = payload.status
  }
  if (payload.comments !== undefined) {
    bodyPayload.comments = payload.comments
  }
  return await apiFetch<BackendInspectionItem>(
    `/inspections/${encodeURIComponent(inspectionId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(bodyPayload),
    },
  )
}

export async function submitInspectionTaskApi(
  inspectionId: string,
  notes?: string,
): Promise<BackendInspectionItem> {
  return await apiFetch<BackendInspectionItem>(
    `/inspections/${encodeURIComponent(inspectionId)}/submit`,
    {
      method: 'POST',
      body: JSON.stringify({ notes }),
    },
  )
}

export async function completeInspectionApi(
  inspectionId: string,
): Promise<BackendInspectionItem> {
  return await apiFetch<BackendInspectionItem>(
    `/inspections/${encodeURIComponent(inspectionId)}/complete`,
    { method: 'POST' },
  )
}

export async function deleteInspectionApi(inspectionId: string): Promise<any> {
  return await apiFetch<any>(`/inspections/${inspectionId}`, {
    method: 'DELETE',
  })
}

// ==========================================
// MEDIA & UPLOAD API
// ==========================================

function canUseXhrUpload(): boolean {
  return (
    !isVitestEnv &&
    typeof XMLHttpRequest !== 'undefined' &&
    typeof window !== 'undefined' &&
    typeof fetch !== 'undefined'
  )
}

/** POST FormData via XMLHttpRequest so onProgress reports real byte progress
 *  for the files in this single request (0–95 while sending, 100 on success). */
function xhrUploadForm(
  urlPath: string,
  formData: FormData,
  onProgress?: (progress: number) => void,
): Promise<any> {
  const token = getStoredAccessToken()
  return new Promise<any>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE_URL}${urlPath}`, true)
    if (token) {
      xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    }
    xhr.upload.onprogress = evt => {
      if (evt.lengthComputable && evt.total > 0 && onProgress) {
        onProgress(Math.min(95, Math.round((evt.loaded / evt.total) * 100)))
      }
    }
    xhr.onload = () => {
      let payload: any = {}
      try {
        payload = xhr.responseText ? JSON.parse(xhr.responseText) : {}
      } catch {
        payload = {}
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        if (onProgress) onProgress(100)
        resolve(payload)
      } else {
        const errObj = payload?.error
        reject(
          new ApiException(
            xhr.status,
            errObj?.message || payload?.detail || `HTTP ${xhr.status} upload error`,
            errObj?.code || 'UPLOAD_ERROR',
            errObj?.detail,
          ),
        )
      }
    }
    xhr.onerror = () => {
      reject(new ApiException(0, 'Network connection interrupted during upload. Retry failed files.', 'NETWORK_ERROR'))
    }
    xhr.send(formData)
  })
}

export async function uploadMediaFileApi(
  inspectionId: string,
  file: File,
  onProgress?: (progress: number) => void,
): Promise<any> {
  const formData = new FormData()
  formData.append('inspection_id', inspectionId)
  formData.append('file', file, file.name)

  if (canUseXhrUpload()) {
    return xhrUploadForm('/media/upload', formData, onProgress)
  }
  const result = await apiFetch<any>('/media/upload', {
    method: 'POST',
    body: formData,
  })
  if (onProgress) onProgress(100)
  return result
}

export async function batchUploadMediaApi(
  inspectionId: string,
  files: File[],
  onProgress?: (progress: number) => void,
  captureMetadata?: {
    deviceType?: string
    cameraId?: string
    gpsLatitude?: number
    gpsLongitude?: number
    capturedAt?: string
  },
): Promise<any> {
  const formData = new FormData()
  formData.append('inspection_id', inspectionId)
  if (captureMetadata?.deviceType) {
    formData.append('device_type', captureMetadata.deviceType)
  }
  if (captureMetadata?.cameraId) {
    formData.append('camera_id', captureMetadata.cameraId)
  }
  if (captureMetadata?.gpsLatitude !== undefined && captureMetadata?.gpsLongitude !== undefined) {
    formData.append('gps_latitude', String(captureMetadata.gpsLatitude))
    formData.append('gps_longitude', String(captureMetadata.gpsLongitude))
  }
  if (captureMetadata?.capturedAt) {
    formData.append('captured_at', captureMetadata.capturedAt)
  }
  files.forEach(f => formData.append('files', f, f.name))

  // XMLHttpRequest in real browsers reports aggregate byte progress for the
  // multipart batch, including all selected files.
  if (canUseXhrUpload()) {
    return xhrUploadForm('/media/batch-upload', formData, onProgress)
  }

  const result = await apiFetch<any>('/media/batch-upload', {
    method: 'POST',
    body: formData,
  })
  if (onProgress) onProgress(100)
  return result
}

export interface BackendJobStatus {
  id: string
  inspection_id?: string | null
  job_type: string
  status: 'queued' | 'processing' | 'completed' | 'failed' | string
  progress: number
  current_stage?: string | null
  result_payload?: {
    total_images?: number
    processed_count?: number
    failed_count?: number
    total_detections?: number
    total_ocr_reports?: number
    total_doc_chunks?: number
    items?: Array<any>
    errors?: Array<any>
  } | null
  error_message?: string | null
  created_at?: string | null
  started_at?: string | null
  completed_at?: string | null
  updated_at?: string | null
}

export async function getJobStatusApi(jobId: string): Promise<BackendJobStatus> {
  return await apiFetch<BackendJobStatus>(`/jobs/${jobId}`)
}

// ==========================================
// REVIEWS API
// ==========================================

export interface BackendReviewQueueItem {
  id: string
  item_type: 'extraction' | 'detection' | 'finding' | string
  inspection_id?: string | null
  site_id?: string | null
  site_name?: string | null
  media_id?: string | null
  media_filename?: string | null
  media_type?: string | null
  media_url?: string | null
  annotated_media_url?: string | null
  field_label?: string | null
  proposed_value?: string | null
  title: string
  description?: string | null
  severity?: string | null
  confidence_score?: number | null
  original_payload?: Record<string, any>
  flagged_reason: string
  created_at?: string | null
}

export interface BackendReviewRecord {
  id: string
  item_type: 'extraction' | 'detection' | 'finding' | string
  item_id: string
  inspection_id?: string | null
  original_value: Record<string, any>
  corrected_value?: Record<string, any> | null
  action: 'accepted' | 'corrected' | 'rejected' | string
  reviewer_id: string
  reviewer_name?: string | null
  reviewer_email?: string | null
  reviewer_role?: string | null
  reviewer_notes?: string | null
  created_at?: string | null
}

export async function getReviewQueueApi(
  siteId?: string,
  itemType?: string,
  limit?: number,
  offset?: number,
): Promise<BackendReviewQueueItem[]> {
  const params = new URLSearchParams()
  if (siteId) params.set('site_id', siteId)
  if (itemType) params.set('item_type', itemType)
  if (limit !== undefined) params.set('limit', String(limit))
  if (offset !== undefined) params.set('offset', String(offset))
  const query = params.toString() ? `?${params.toString()}` : ''
  const data = await apiFetch<any>(`/reviews/queue${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function submitReviewDecisionApi(
  itemId: string,
  action: 'accepted' | 'corrected' | 'rejected',
  reviewerNotes?: string,
  correctedValue?: Record<string, any>,
  itemType: 'extraction' | 'detection' | 'finding' | string = 'finding',
  inspectionId?: string | null,
  originalValue?: Record<string, any>,
): Promise<BackendReviewRecord> {
  return await apiFetch<BackendReviewRecord>('/reviews', {
    method: 'POST',
    body: JSON.stringify({
      item_type: itemType,
      item_id: itemId,
      inspection_id: inspectionId ?? undefined,
      action,
      reviewer_notes: reviewerNotes,
      corrected_value: correctedValue,
      original_value: originalValue ?? {},
    }),
  })
}

// ==========================================
// CHAT API
// ==========================================

export interface ChatSessionSummary {
  id: string
  user_id?: string
  site_id?: string | null
  title: string
  message_count?: number
  created_at?: string | null
  updated_at?: string | null
  summary?: string | null
  summary_status?: 'pending' | 'generating' | 'completed' | 'failed' | string
}

export interface ChatMessageDto {
  id: string
  session_id: string
  role: 'user' | 'assistant' | 'system' | string
  content: string
  attached_media_id?: string | null
  attachment_metadata?: Array<Record<string, any>> | null
  citations?: Array<Record<string, any>> | null
  created_at?: string | null
  audit_run_id?: string | null
  route?: string | null
  total_tokens?: number | null
  estimated_cost_usd?: number | null
  latency_ms?: number | null
  tools_called?: Array<Record<string, any>> | null
  trace_id?: string | null
  trace_spans?: TraceSpanItem[]
}

export type TraceSpanItem = {
  span_id: string
  parent_span_id?: string | null
  trace_id: string
  service: string
  name: string
  start_offset_ms: number
  duration_ms: number
  status: string
  error?: string | null
  attributes?: Record<string, any>
}

export type RequestTraceSummary = {
  trace_id: string
  request_id?: string | null
  agent_run_id?: string | null
  user_id?: string | null
  root_name: string
  method?: string | null
  path?: string | null
  status_code?: number | null
  status: string
  total_duration_ms: number
  span_count: number
  error?: string | null
  started_at?: string | null
  completed_at?: string | null
}

export type RequestTraceDetail = RequestTraceSummary & {
  spans: TraceSpanItem[]
}

export async function listChatSessionsApi(
  limit = 30,
  offset = 0,
  signal?: AbortSignal,
): Promise<{ items: ChatSessionSummary[]; total: number; limit: number; offset: number }> {
  return await apiFetch<{ items: ChatSessionSummary[]; total: number; limit: number; offset: number }>(
    `/chat/sessions?limit=${limit}&offset=${offset}`,
    signal ? { signal } : {},
  )
}

export async function getChatMessagesApi(
  sessionId: string,
  limit = 100,
  offset = 0,
): Promise<{ items: ChatMessageDto[]; total: number; limit: number; offset: number }> {
  return await apiFetch<{ items: ChatMessageDto[]; total: number; limit: number; offset: number }>(
    `/chat/sessions/${sessionId}/messages?limit=${limit}&offset=${offset}`,
  )
}

export async function deleteChatSessionApi(sessionId: string): Promise<void> {
  await apiFetch<void>(`/chat/sessions/${sessionId}`, {
    method: 'DELETE',
  })
}

export async function createChatSessionApi(
  title?: string,
  siteId?: string,
): Promise<{ id: string; title: string }> {
  return await apiFetch<{ id: string; title: string }>('/chat/sessions', {
    method: 'POST',
    body: JSON.stringify({
      title: title || 'New Conversation',
      site_id: siteId || undefined,
    }),
  })
}

export type AgentToolCallAuditItem = {
  id: string
  tool_name: string
  arguments: Record<string, any>
  result?: Record<string, any> | null
  status: string
  latency_ms: number
  created_at?: string | null
}

export type AgentRunAuditRecord = {
  id: string
  user_id?: string | null
  session_id?: string | null
  question: string
  route: string
  status: string
  output?: string | null
  total_tokens: number
  estimated_cost_usd: number
  latency_ms: number
  error?: string | null
  started_at?: string | null
  completed_at?: string | null
  tool_count: number
  tool_calls: AgentToolCallAuditItem[]
  trace_id?: string | null
  trace_spans?: TraceSpanItem[]
}

export async function getTraceDetailApi(traceId: string): Promise<RequestTraceDetail> {
  return await apiFetch<RequestTraceDetail>(`/traces/${traceId}`)
}

export async function getTraceByAgentRunApi(agentRunId: string): Promise<RequestTraceDetail> {
  return await apiFetch<RequestTraceDetail>(`/traces/by-agent-run/${agentRunId}`)
}

export async function listTracesApi(params?: {
  status?: string
  slowOnly?: boolean
  limit?: number
}): Promise<{ items: RequestTraceSummary[]; total: number }> {
  const qs = new URLSearchParams()
  if (params?.status) qs.set('status', params.status)
  if (params?.slowOnly) qs.set('slow_only', 'true')
  if (params?.limit != null) qs.set('limit', String(params.limit))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return await apiFetch<{ items: RequestTraceSummary[]; total: number }>(`/traces${suffix}`)
}

export async function listAgentRunsApi(params?: {
  sessionId?: string
  route?: string
  status?: string
  limit?: number
  offset?: number
}): Promise<{ items: AgentRunAuditRecord[]; total: number; limit: number; offset: number }> {
  const qs = new URLSearchParams()
  if (params?.sessionId) qs.set('session_id', params.sessionId)
  if (params?.route) qs.set('route', params.route)
  if (params?.status) qs.set('status', params.status)
  if (params?.limit != null) qs.set('limit', String(params.limit))
  if (params?.offset != null) qs.set('offset', String(params.offset))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return await apiFetch<{ items: AgentRunAuditRecord[]; total: number; limit: number; offset: number }>(
    `/chat/agent-runs${suffix}`,
  )
}

export async function getAgentRunDetailApi(runId: string): Promise<AgentRunAuditRecord> {
  return await apiFetch<AgentRunAuditRecord>(`/chat/agent-runs/${runId}`)
}

export async function sendChatMessageApi(
  sessionId: string,
  content: string,
  attachedMediaId?: string,
  attachments?: Array<{
    id?: string
    name: string
    type: string
    size?: number
    preview_url?: string
    storage_path?: string
  }>,
): Promise<{
  session_id: string
  assistant_message: {
    id: string
    role: string
    content: string
    citations?: any[]
    attachment_metadata?: any[]
  }
  route?: string
  citations: any[]
  audit_run_id?: string
  total_tokens?: number
  estimated_cost_usd?: number
  latency_ms?: number
  tools_called?: Array<Record<string, any>>
  trace_id?: string
  trace_spans?: TraceSpanItem[]
}> {
  return await apiFetch<any>(`/chat/sessions/${sessionId}/messages`, {
    method: 'POST',
    body: JSON.stringify({
      content,
      attached_media_id: attachedMediaId,
      attachments: attachments && attachments.length > 0 ? attachments : undefined,
    }),
  })
}

export type ChatStreamEvent =
  | { type: 'status'; stage?: string; label?: string }
  | { type: 'route'; route: string }
  | {
      type: 'tool'
      phase: 'start' | 'complete'
      step?: number
      iteration?: number
      tool: string
      arguments?: Record<string, any>
      status?: string
      latency_ms?: number
      label?: string
    }
  | { type: 'token'; text: string }
  | { type: 'citations'; citations: any[] }
  | {
      type: 'done'
      session_id: string
      assistant_message: {
        id: string
        role: string
        content: string
        citations?: any[]
        attachment_metadata?: any[]
      }
      route?: string
      citations: any[]
      audit_run_id?: string
      total_tokens?: number
      estimated_cost_usd?: number
      latency_ms?: number
      tools_called?: Array<Record<string, any>>
      trace_id?: string
      trace_spans?: TraceSpanItem[]
    }
  | { type: 'error'; error: string }

export async function sendChatMessageStreamApi(
  sessionId: string,
  content: string,
  attachedMediaId?: string,
  attachments?: Array<{
    id?: string
    name: string
    type: string
    size?: number
    preview_url?: string
    storage_path?: string
  }>,
  options?: {
    onEvent?: (event: ChatStreamEvent) => void
    signal?: AbortSignal
  },
): Promise<{
  session_id: string
  assistant_message: {
    id: string
    role: string
    content: string
    citations?: any[]
    attachment_metadata?: any[]
  }
  route?: string
  citations: any[]
  audit_run_id?: string
  total_tokens?: number
  estimated_cost_usd?: number
  latency_ms?: number
  tools_called?: Array<Record<string, any>>
  trace_id?: string
  trace_spans?: TraceSpanItem[]
}> {
  const url = `${API_BASE_URL}/chat/sessions/${sessionId}/messages/stream`
  const reqBody = JSON.stringify({
    content,
    attached_media_id: attachedMediaId,
    attachments: attachments && attachments.length > 0 ? attachments : undefined,
  })

  const buildHeaders = (tok: string | null) => {
    const h = new Headers({
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    })
    if (tok) {
      h.set('Authorization', `Bearer ${tok}`)
    }
    const uiHeaders = getUiTraceHeaders()
    if (uiHeaders['X-UI-Page']) h.set('X-UI-Page', uiHeaders['X-UI-Page'])
    if (uiHeaders['X-UI-Action']) h.set('X-UI-Action', uiHeaders['X-UI-Action'])
    return h
  }

  let response = await fetch(url, {
    method: 'POST',
    headers: buildHeaders(getStoredAccessToken()),
    body: reqBody,
    signal: options?.signal,
  })

  if (response.status === 401) {
    const refreshToken = getStoredRefreshToken()
    if (refreshToken) {
      try {
        const refreshRes = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        })
        if (refreshRes.ok) {
          const tokenData = await refreshRes.json()
          const newAccessToken = tokenData.access_token || tokenData.token
          const newRefreshToken = tokenData.refresh_token
          const currentUser = getStoredAuthUser()
          if (currentUser) {
            setStoredSession(newAccessToken, newRefreshToken, currentUser)
          }
          response = await fetch(url, {
            method: 'POST',
            headers: buildHeaders(newAccessToken),
            body: reqBody,
            signal: options?.signal,
          })
        }
      } catch {
        // Ignore refresh error and handle non-ok below
      }
    }
  }

  if (!response.ok) {
    throw new ApiException(
      response.status,
      `HTTP Error ${response.status}: ${response.statusText}`,
      'HTTP_ERROR',
    )
  }

  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    return await response.json()
  }

  if (!response.body) {
    const fallbackText = await response.text()
    return JSON.parse(fallbackText)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let finalResult: any = null
  let accumulatedText = ''
  let latestCitations: any[] = []
  let latestRoute = 'multimodal'

  const processBlock = (block: string) => {
    const lines = block.split(/\r?\n/)
    const dataLines = lines
      .filter(l => l.startsWith('data:'))
      .map(l => l.slice(5).trimStart())
    if (dataLines.length === 0) return
    const rawJson = dataLines.join('\n').trim()
    if (!rawJson) return
    try {
      const evt = JSON.parse(rawJson) as ChatStreamEvent
      if (evt.type === 'route') latestRoute = evt.route
      if (evt.type === 'token') accumulatedText += evt.text
      if (evt.type === 'citations') latestCitations = evt.citations || []
      if (evt.type === 'error') {
        throw new ApiException(500, evt.error || 'Streaming error', 'STREAM_ERROR')
      }
      if (evt.type === 'done') {
        finalResult = evt
      }
      options?.onEvent?.(evt)
    } catch (err) {
      if (err instanceof ApiException) throw err
    }
  }

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const blocks = buffer.split(/\r?\n\r?\n/)
    buffer = blocks.pop() || ''
    for (const blk of blocks) {
      processBlock(blk)
    }
  }
  if (buffer.trim()) {
    processBlock(buffer)
  }

  if (finalResult) {
    return finalResult
  }

  return {
    session_id: sessionId,
    assistant_message: {
      id: `msg-${Date.now()}`,
      role: 'assistant',
      content: accumulatedText,
      citations: latestCitations,
    },
    route: latestRoute,
    citations: latestCitations,
  }
}

export async function uploadChatAttachmentApi(
  file: File,
  sessionId?: string,
): Promise<{
  id: string
  name: string
  type: string
  mime_type: string
  size: number
  path: string
  download_url: string
}> {
  const formData = new FormData()
  formData.append('file', file)
  if (sessionId) {
    formData.append('session_id', sessionId)
  }
  return await apiFetch<any>('/chat/upload-attachment', {
    method: 'POST',
    body: formData,
  })
}

// ==========================================
// REPORTS API
// ==========================================

export async function generateReportApi(
  inspectionId: string,
  format = 'pdf',
  summary?: string,
): Promise<any> {
  return await apiFetch<any>('/reports/generate', {
    method: 'POST',
    body: JSON.stringify({
      inspection_id: inspectionId,
      format,
      summary,
    }),
  })
}

export type ReportPeriodCode = '1d' | '7d' | '15d' | '30d' | '90d'

export async function generatePeriodReportApi(payload: {
  period: ReportPeriodCode
  siteId?: string | null
  userId?: string | null
  format?: 'pdf' | 'json'
  summary?: string
}): Promise<any> {
  return await apiFetch<any>('/reports/generate-period', {
    method: 'POST',
    body: JSON.stringify({
      period: payload.period,
      site_id: payload.siteId || undefined,
      user_id: payload.userId?.trim() || undefined,
      format: payload.format || 'pdf',
      summary: payload.summary,
    }),
  })
}

export function getReportDownloadUrl(reportId: string): string {
  const token = getStoredAccessToken()
  return `${API_BASE_URL}/reports/${reportId}/download?token=${encodeURIComponent(token || '')}`
}

export type AdvancedReportKind =
  | 'comprehensive'
  | 'inspection'
  | 'detection_evidence'
  | 'compliance_findings'
  | 'storage_manifest'

export type AdvancedReportFormat = 'pdf' | 'xlsx' | 'json'

export type AdvancedReportScope =
  | 'current_upload'
  | 'filtered_recent'
  | 'inspection'
  | 'site'
  | 'company'

export interface AdvancedReportRequestPayload {
  report_kind: AdvancedReportKind
  format: AdvancedReportFormat
  scope: AdvancedReportScope
  company_id?: string | null
  site_id?: string | null
  site_ids?: string[] | null
  inspection_id?: string | null
  inspection_ids?: string[] | null
  zone?: string | null
  from_date?: string | null
  to_date?: string | null
  severity?: string | null
  category?: string | null
  compliance_status?: string | null
  ticket_status?: string | null
  user_id?: string | null
  summary?: string | null
  include_appendix?: boolean
  detail_limit?: number
  detail_offset?: number
  async_mode?: boolean
  client_request_id?: string | null
}

export async function previewAdvancedReportApi(
  payload: AdvancedReportRequestPayload,
): Promise<any> {
  return await apiFetch<any>('/reports/preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function generateAdvancedReportApi(
  payload: AdvancedReportRequestPayload,
): Promise<any> {
  return await apiFetch<any>('/reports/generate-advanced', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getReportDetailApi(reportId: string): Promise<any> {
  return await apiFetch<any>(`/reports/${encodeURIComponent(reportId)}`)
}

export async function retryReportApi(reportId: string): Promise<any> {
  return await apiFetch<any>(`/reports/${encodeURIComponent(reportId)}/retry`, {
    method: 'POST',
  })
}

export async function getReportsPagedApi(params?: {
  inspection_id?: string
  site_id?: string
  q?: string
  report_kind?: string
  format?: string
  status?: string
  sort_by?: string
  sort_dir?: 'asc' | 'desc'
  limit?: number
  offset?: number
}): Promise<{ items: any[]; total: number; limit: number; offset: number }> {
  const sp = new URLSearchParams()
  if (params?.inspection_id) sp.set('inspection_id', params.inspection_id)
  if (params?.site_id) sp.set('site_id', params.site_id)
  if (params?.q) sp.set('q', params.q)
  if (params?.report_kind) sp.set('report_kind', params.report_kind)
  if (params?.format) sp.set('format', params.format)
  if (params?.status) sp.set('status', params.status)
  if (params?.sort_by) sp.set('sort_by', params.sort_by)
  if (params?.sort_dir) sp.set('sort_dir', params.sort_dir)
  if (params?.limit !== undefined) sp.set('limit', String(params.limit))
  if (params?.offset !== undefined) sp.set('offset', String(params.offset))
  const qs = sp.toString() ? `?${sp.toString()}` : ''
  const data = await apiFetch<any>(`/reports${qs}`)
  if (Array.isArray(data)) {
    return { items: data, total: data.length, limit: data.length, offset: 0 }
  }
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    total: Number(data?.total ?? 0),
    limit: Number(data?.limit ?? 50),
    offset: Number(data?.offset ?? 0),
  }
}

export async function getSiteReportAnalyticsApi(params: {
  siteId: string
  fromDate?: string
  toDate?: string
}): Promise<any> {
  const sp = new URLSearchParams({ site_id: params.siteId })
  if (params.fromDate) sp.set('from_date', params.fromDate)
  if (params.toDate) sp.set('to_date', params.toDate)
  return await apiFetch<any>(`/reports/site-analytics?${sp.toString()}`)
}

// ==========================================
// ADMIN USER MANAGEMENT API
// ==========================================

export interface CreateAdminUserInput {
  name?: string
  first_name?: string
  last_name?: string
  email: string
  password?: string
  role?: string
  company_id?: string | null
  site_id?: string | null
  site_ids?: string[]
  supervision?: string | null
  gender?: string | null
  is_active?: boolean
  address?: {
    city?: string
    state?: string
    country?: string
    pincode?: string
  } | null
  city?: string
  state?: string
  country?: string
  pincode?: string
}

export async function createAdminUserApi(input: CreateAdminUserInput): Promise<BackendUserRecord> {
  const backendRole = input.role ? toBackendRole(input.role as any) : 'field'
  const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
  const isUuid = Boolean(input.site_id && uuidRe.test(input.site_id))

  const bodyPayload: Record<string, unknown> = {
    email: input.email.trim().toLowerCase(),
    password: input.password || 'SiteSense@2026',
    role: backendRole,
    site_id: isUuid ? input.site_id : null,
  }
  if (input.company_id !== undefined) bodyPayload.company_id = input.company_id && uuidRe.test(input.company_id) ? input.company_id : null
  if (Array.isArray(input.site_ids)) bodyPayload.site_ids = input.site_ids.filter(id => uuidRe.test(id))
  if (input.name !== undefined) bodyPayload.name = input.name.trim()
  if (input.first_name !== undefined) bodyPayload.first_name = input.first_name.trim()
  if (input.last_name !== undefined) bodyPayload.last_name = input.last_name.trim()
  if (input.supervision !== undefined) bodyPayload.supervision = input.supervision
  if (input.gender !== undefined) bodyPayload.gender = input.gender
  if (input.is_active !== undefined) bodyPayload.is_active = input.is_active
  if (input.address !== undefined) bodyPayload.address = input.address
  if (input.city !== undefined) bodyPayload.city = input.city
  if (input.state !== undefined) bodyPayload.state = input.state
  if (input.country !== undefined) bodyPayload.country = input.country
  if (input.pincode !== undefined) bodyPayload.pincode = input.pincode

  const actorRole = getStoredAuthUser()?.role
  const endpoint = actorRole === 'manager' ? '/admin/team' : '/admin/users'
  return await apiFetch<BackendUserRecord>(endpoint, {
    method: 'POST',
    body: JSON.stringify(bodyPayload),
  })
}

export async function getAdminUsersApi(limit = 100): Promise<BackendUserRecord[]> {
  const actorRole = getStoredAuthUser()?.role
  const endpoint = actorRole === 'manager' ? `/admin/team?limit=${limit}` : `/admin/users?limit=${limit}`
  const data = await apiFetch<any>(endpoint)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getAdminUserApi(userId: string): Promise<BackendUserRecord> {
  return await apiFetch<BackendUserRecord>(`/admin/users/${encodeURIComponent(userId)}`)
}

export async function getUsersDirectoryApi(): Promise<BackendUserRecord[]> {
  const data = await apiFetch<any>('/admin/directory?limit=200')
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getAdminStatsApi(): Promise<{
  total_users: number
  total_sites: number
  total_inspections: number
  total_findings: number
  total_tickets: number
  pass_rate: number
}> {
  return await apiFetch<any>('/admin/stats')
}

export async function getFindingsApi(inspectionId?: string): Promise<any[]> {
  const query = inspectionId ? `?inspection_id=${inspectionId}` : ''
  const data = await apiFetch<any>(`/findings${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getTicketsApi(inspectionId?: string): Promise<any[]> {
  const query = inspectionId ? `?inspection_id=${inspectionId}` : ''
  const data = await apiFetch<any>(`/tickets${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getReportsApi(inspectionId?: string): Promise<any[]> {
  const query = inspectionId ? `?inspection_id=${inspectionId}` : ''
  const data = await apiFetch<any>(`/reports${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getPoliciesApi(q?: string): Promise<any[]> {
  const query = q ? `?q=${encodeURIComponent(q)}` : ''
  const data = await apiFetch<any>(`/policies${query}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getPolicyChunksApi(policyId: string): Promise<any[]> {
  const data = await apiFetch<any>(`/policies/${policyId}/chunks`)
  return Array.isArray(data) ? data : []
}

export async function getPolicyDocumentApi(policyId: string): Promise<any> {
  return await apiFetch<any>(`/policies/${policyId}/document`)
}

export async function deletePolicyApi(policyId: string): Promise<any> {
  return await apiFetch<any>(`/policies/${policyId}`, {
    method: 'DELETE',
  })
}

export function getPolicyFileUrl(policyId: string): string {
  const token = getStoredAccessToken()
  const tokenParam = token ? `?token=${encodeURIComponent(token)}` : ''
  return `${API_BASE_URL}/policies/${policyId}/file${tokenParam}`
}

export async function uploadPolicyApi(payload: {
  title: string
  version?: string
  effectiveDate?: string
  description?: string
  file: File
}): Promise<any> {
  const formData = new FormData()
  formData.append('title', payload.title)
  formData.append('version', payload.version || '1.0')
  if (payload.effectiveDate) {
    formData.append('effective_date', payload.effectiveDate)
  }
  if (payload.description) {
    formData.append('description', payload.description)
  }
  formData.append('file', payload.file)

  const token = getStoredAccessToken()
  const res = await fetch(`${API_BASE_URL}/policies/upload`, {
    method: 'POST',
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...getUiTraceHeaders(),
    },
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(
      err.detail || err.error?.message || err.message || 'Policy document ingestion failed.'
    )
  }
  return await res.json()
}

export async function uploadPoliciesBatchApi(payload: {
  version?: string
  effectiveDate?: string
  description?: string
  items: Array<{ file: File; title?: string }>
}): Promise<{
  uploaded: any[]
  failed: Array<{ filename: string; error: string }>
  total_uploaded: number
  total_failed: number
  message?: string
}> {
  const formData = new FormData()
  formData.append('version', payload.version || '1.0')
  if (payload.effectiveDate) {
    formData.append('effective_date', payload.effectiveDate)
  }
  if (payload.description) {
    formData.append('description', payload.description)
  }
  const titles = payload.items.map((item) => (item.title || '').trim())
  formData.append('titles_json', JSON.stringify(titles))
  payload.items.forEach((item) => {
    formData.append('files', item.file)
  })

  const token = getStoredAccessToken()
  const res = await fetch(`${API_BASE_URL}/policies/upload`, {
    method: 'POST',
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...getUiTraceHeaders(),
    },
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(
      err.detail || err.error?.message || err.message || 'Policy documents ingestion failed.'
    )
  }
  const data = await res.json()
  if (Array.isArray(data?.uploaded)) {
    return data
  }
  return {
    uploaded: [data],
    failed: [],
    total_uploaded: 1,
    total_failed: 0,
    message: data?.message,
  }
}

export async function getRulesApi(): Promise<any[]> {
  const data = await apiFetch<any>('/rules')
  return Array.isArray(data) ? data : (data?.items || [])
}

export async function getZonesApi(
  siteId: string,
  cameraId?: string,
): Promise<{
  site_id: string
  zones: any[]
  lines: any[]
}> {
  const params = new URLSearchParams({ site_id: siteId })
  if (cameraId) params.set('camera_id', cameraId)
  return await apiFetch<any>(`/zones?${params.toString()}`)
}

export async function saveZoneApi(payload: {
  site_id: string
  camera_id?: string
  name: string
  zone_type: 'polygon' | 'counting_line'
  coordinates: number[][]
  applicable_classes?: string[]
  rules_config?: Record<string, any>
  is_active?: boolean
}): Promise<any> {
  return await apiFetch<any>('/zones', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateZoneApi(
  zoneId: string,
  payload: {
    camera_id?: string
    name?: string
    zone_type?: 'polygon' | 'counting_line'
    coordinates?: number[][]
    applicable_classes?: string[]
    rules_config?: Record<string, any>
    is_active?: boolean
  },
): Promise<any> {
  return await apiFetch<any>(`/zones/${encodeURIComponent(zoneId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function deleteZoneApi(zoneId: string): Promise<{ status: string; id: string }> {
  return await apiFetch<any>(`/zones/${encodeURIComponent(zoneId)}`, {
    method: 'DELETE',
  })
}

export async function runInspectionDetectionApi(
  inspectionId: string,
  confidenceThreshold = 0.25,
): Promise<any> {
  return await apiFetch<any>(`/inspections/${inspectionId}/detect`, {
    method: 'POST',
    body: JSON.stringify({ confidence_threshold: confidenceThreshold }),
  })
}

export async function getReviewHistoryApi(limit = 50): Promise<BackendReviewRecord[]> {
  const data = await apiFetch<any>(`/reviews/history?limit=${limit}`)
  return Array.isArray(data) ? data : (data?.items || [])
}

export interface UpdateAdminUserInput {
  name?: string
  first_name?: string
  last_name?: string
  email?: string
  password?: string
  role?: string
  is_active?: boolean
  company_id?: string | null
  site_id?: string | null
  site_ids?: string[]
  supervision?: string | null
  gender?: string | null
  address?: {
    city?: string
    state?: string
    country?: string
    pincode?: string
  } | null
  city?: string | null
  state?: string | null
  country?: string | null
  pincode?: string | null
}

export async function updateAdminUserApi(
  userId: string,
  payload: UpdateAdminUserInput,
): Promise<BackendUserRecord | null> {
  const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(userId)
  if (!isUuid) return null

  const normalizedPayload: Record<string, unknown> = { ...payload }
  if (typeof payload.role === 'string') {
    normalizedPayload.role = toBackendRole(payload.role as any)
  }

  const actorRole = getStoredAuthUser()?.role
  const endpoint = actorRole === 'manager' ? `/admin/team/${userId}` : `/admin/users/${userId}`
  return await apiFetch<BackendUserRecord>(endpoint, {
    method: 'PATCH',
    body: JSON.stringify(normalizedPayload),
  })
}

export async function deleteAdminUserApi(userId: string): Promise<void> {
  const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(userId)
  if (!isUuid) return
  const actorRole = getStoredAuthUser()?.role
  const endpoint = actorRole === 'manager' ? `/admin/team/${userId}` : `/admin/users/${userId}`
  await apiFetch<any>(endpoint, {
    method: 'DELETE',
  })
}

export type BackendManagementDashboard = {
  total: number
  completed: number
  passed: number
  failed: number
  pass_rate: number
  failure_rate: number
  total_findings: number
  passed_findings: number
  failed_findings: number
  pending_reviews: number
  overdue: number
  trend: {
    month: string
    label: string
    created: number
    completed: number
    passed?: number
    failed?: number
  }[]
  failed_rules: {
    rule_id: string
    rule_name: string
    policy_ref?: string | null
    severity?: string | null
    count: number
  }[]
  site_risks: {
    site_id: string
    site_name: string
    total_inspections?: number
    failed_inspections: number
    failed_findings: number
    overdue_inspections: number
    pending_reviews: number
    open_tickets?: number
    pass_rate?: number
    score: number
  }[]
  pending_review_items: {
    id: string
    item_type: string
    title: string
    site_id?: string | null
    site_name?: string | null
    inspection_id?: string | null
    confidence_score?: number | null
    flagged_reason?: string | null
    created_at?: string | null
  }[]
}

export async function getManagementDashboardApi(params?: {
  siteId?: string
  fromDate?: string
  toDate?: string
}): Promise<BackendManagementDashboard> {
  const sp = new URLSearchParams()
  if (params?.siteId && params.siteId !== 'all') sp.set('site_id', params.siteId)
  if (params?.fromDate) sp.set('from_date', params.fromDate)
  if (params?.toDate) sp.set('to_date', params.toDate)
  const qs = sp.toString() ? `?${sp.toString()}` : ''
  return await apiFetch<BackendManagementDashboard>(`/admin/dashboard${qs}`)
}

export async function approveTicketApi(
  ticketId: string,
  resolutionNotes: string = 'Approved via In-Chat Approval Gate',
): Promise<any> {
  return await apiFetch<any>(`/tickets/${ticketId}/approve`, {
    method: 'POST',
    body: JSON.stringify({
      approved: true,
      resolution_notes: resolutionNotes,
    }),
  })
}

export async function rejectTicketApi(
  ticketId: string,
  resolutionNotes: string = 'Rejected via In-Chat Approval Gate',
): Promise<any> {
  return await apiFetch<any>(`/tickets/${ticketId}/approve`, {
    method: 'POST',
    body: JSON.stringify({
      approved: false,
      resolution_notes: resolutionNotes,
    }),
  })
}

export type BackendNotification = {
  id: string
  title: string
  message: string
  notification_type: string
  status: string
  is_read: boolean
  created_at: string | null
}

export async function getNotificationsApi(
  limit: number = 25,
  unreadOnly: boolean = false,
): Promise<{ items: BackendNotification[]; total: number; unread_count: number }> {
  const query = unreadOnly ? `?limit=${limit}&unread_only=true` : `?limit=${limit}`
  const data = await apiFetch<any>(`/notifications${query}`)
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    total: Number(data?.total ?? 0),
    unread_count: Number(data?.unread_count ?? 0),
  }
}

export async function markNotificationReadApi(notificationId: string): Promise<BackendNotification> {
  return await apiFetch<BackendNotification>(`/notifications/${notificationId}/read`, {
    method: 'PATCH',
  })
}

export async function markAllNotificationsReadApi(): Promise<{ success: boolean; marked_read: number }> {
  return await apiFetch<{ success: boolean; marked_read: number }>('/notifications/read-all', {
    method: 'POST',
  })
}

// ==========================================
// COMPANY ADMIN INVITATIONS API (REAL SMTP DELIVERY)
// ==========================================

export type CompanyInvitationDeliveryStatus = 'sent' | 'delivery_failed'

export interface CompanyInvitationResponse {
  email: string
  status: string
  sent: boolean
  success: boolean
  error: string | null
  invitation_id: string | null
  expires_at?: string | null
}

export interface CompanyInvitationAcceptResponse {
  status: string
  user_id: string | null
  email: string | null
}

export interface CompanyInvitationStatusResponse {
  status: string
}

export async function getInvitationStatusApi(
  token: string,
): Promise<CompanyInvitationStatusResponse> {
  return await apiFetch<CompanyInvitationStatusResponse>(
    `/invitations/status/${encodeURIComponent(token)}`,
  )
}

export async function createCompanyInvitationApi(input: {
  email: string
  name: string
  site_id?: string | null
}): Promise<CompanyInvitationResponse> {
  return await apiFetch<CompanyInvitationResponse>('/invitations', {
    method: 'POST',
    body: JSON.stringify({
      email: input.email,
      name: input.name,
      site_id: input.site_id ?? undefined,
    }),
  })
}

export async function acceptInvitationApi(
  token: string,
  new_password: string,
): Promise<CompanyInvitationAcceptResponse> {
  return await apiFetch<CompanyInvitationAcceptResponse>(
    `/invitations/${encodeURIComponent(token)}/accept`,
    {
      method: 'POST',
      body: JSON.stringify({ new_password }),
    },
  )
}

export async function revokeInvitationApi(
  token: string,
): Promise<CompanyInvitationAcceptResponse> {
  return await apiFetch<CompanyInvitationAcceptResponse>(
    `/invitations/${encodeURIComponent(token)}/revoke`,
    {
      method: 'POST',
    },
  )
}

export type CompanyAdminInvitationDelivery = {
  sent: boolean
  success: boolean
  error: string | null
  status: string
  /** Actual expiry of the newly issued single-use token (UTC ISO-8601). */
  expires_at?: string | null
}

export async function createCompanyAdminInvitationApi(input: {
  email: string
  name: string
  site_id?: string
  company_id?: string
  company_name?: string
  validityDays?: number
}): Promise<CompanyAdminInvitationDelivery> {
  const data = await apiFetch<{
    email: string
    status: string
    sent: boolean
    success: boolean
    error?: string | null
    expires_at?: string | null
  }>('/invitations', {
    method: 'POST',
    body: JSON.stringify({
      email: input.email.trim(),
      name: input.name.trim(),
      ...(input.site_id ? { site_id: input.site_id } : {}),
      ...(input.company_id ? { company_id: input.company_id } : {}),
      ...(input.company_name ? { company_name: input.company_name } : {}),
      ...(Number.isInteger(input.validityDays) ? { validity_days: input.validityDays } : {}),
    }),
  })

  return {
    sent: Boolean(data.sent),
    success: Boolean(data.success),
    error: data.error ?? null,
    status: data.status,
    expires_at: data.expires_at ?? null,
  }
}

export interface BackendHealthStatus {
  status: string
  timestamp: string
  environment: string
  version: string
  uptime_seconds: number
  database: {
    status: string
    connected: boolean
    dialect: string
    latency_ms?: number | null
    error?: string | null
  }
}

export interface BackendModuleInfo {
  code: string
  name: string
  category: string
  supported: boolean
  status: string
  notes: string
}

export async function getHealthApi(): Promise<BackendHealthStatus> {
  return await apiFetch<BackendHealthStatus>('/health')
}

export async function getModulesApi(): Promise<{
  total_modules: number
  active_integration_layer: string
  modules: BackendModuleInfo[]
}> {
  return await apiFetch<any>('/modules')
}

// ==========================================
// PLATFORM SUPER ADMIN & ADMIN SYNC API
// ==========================================

export interface BackendAdminCompany {
  id: string
  company_id?: string | null
  serial_no?: number | null
  name: string
  code: string
  industry: string
  contact_person?: string | null
  contact_email?: string | null
  country?: string | null
  state?: string | null
  city?: string | null
  pincode?: string | null
  user_id?: string | null
  site_count: number
  active_site_count: number
  created_at?: string | null
  updated_at?: string | null
}

export interface BackendOrganizationSettings {
  organization_name: string
  default_review_threshold: number
  require_dual_approval_high_risk: boolean
  email_alerts_for_critical_hazards: boolean
  audit_retention_days: number
}

export interface BackendPlatformGovernanceSummary {
  platform_name: string
  company_admin_invitation_validity_days: number
  date_format: 'DD-MM-YYYY' | 'DD/MM/YYYY' | 'MM/DD/YYYY' | 'YYYY-MM-DD'
  dashboard_density: 'Comfortable' | 'Compact'
  notifications: {
    platformActivity: boolean
    companyRequests: boolean
    superAdminActivity: boolean
  }
  updated_at?: string | null
}

export interface BackendAdminSettingsSync {
  platform_settings: BackendPlatformGovernanceSummary
  organization_settings: BackendOrganizationSettings
}

export async function getAdminCompaniesApi(): Promise<BackendAdminCompany[]> {
  const data = await apiFetch<BackendAdminCompany[]>('/admin/companies')
  return Array.isArray(data) ? data : []
}

export async function getAdminSettingsSyncApi(): Promise<BackendAdminSettingsSync> {
  return await apiFetch<BackendAdminSettingsSync>('/admin/settings')
}

export async function saveOrganizationSettingsApi(
  payload: BackendOrganizationSettings,
): Promise<BackendAdminSettingsSync> {
  return await apiFetch<BackendAdminSettingsSync>('/admin/settings', {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function getPublicPlatformConfigApi(): Promise<{
  platformName: string
  dateFormat: 'DD-MM-YYYY' | 'DD/MM/YYYY' | 'MM/DD/YYYY' | 'YYYY-MM-DD'
  dashboardDensity: 'Comfortable' | 'Compact'
}> {
  return await apiFetch('/platform/public-config')
}

export async function platformLoginApi(email: string, password: string): Promise<{
  token: string
  refresh_token: string
  admin: {
    id: string
    name: string
    email: string
    role: 'super_admin'
    isActive: boolean
    isOwner: boolean
  }
}> {
  const data = await apiFetch<{
    token: string
    access_token: string
    refresh_token: string
    admin: {
      id: string
      name: string
      email: string
      role: 'super_admin'
      isActive: boolean
      isOwner: boolean
    }
  }>('/platform/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email: email.trim(), password }),
  })

  setStoredSession(data.token, data.refresh_token, {
    id: data.admin.id,
    employeeId: data.admin.id,
    name: data.admin.name,
    email: data.admin.email,
    password: '',
    role: 'admin',
    siteId: null,
    supervisorId: null,
    managerId: null,
    isActive: data.admin.isActive,
  })
  return {
    token: data.token,
    refresh_token: data.refresh_token,
    admin: data.admin,
  }
}

export async function platformForgotPasswordApi(
  email: string,
): Promise<{ success: boolean; message: string }> {
  return await apiFetch<{ success: boolean; message: string }>('/platform/auth/forgot-password', {
    method: 'POST',
    body: JSON.stringify({ email: email.trim() }),
  })
}

export async function platformLogoutApi(): Promise<void> {
  const refresh = getStoredRefreshToken()
  try {
    await apiFetch('/platform/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refresh }),
    })
  } catch {
    // ignore network failure during logout cleanup
  } finally {
    clearStoredSession()
  }
}

export async function getPlatformBootstrapApi(): Promise<any> {
  return await apiFetch<any>('/platform/bootstrap')
}

export async function listPlatformAdminCandidatesApi(): Promise<any[]> {
  const data = await apiFetch<any[]>('/platform/admin-users')
  return Array.isArray(data) ? data : []
}

export async function createPlatformCompanyApi(payload: {
  name: string
  code: string
  userId?: string | null
  contactPerson?: string
  contactEmail?: string
  country?: string
  state?: string
  city?: string
  pincode?: string
  password?: string
}): Promise<any> {
  return await apiFetch<any>('/platform/companies', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updatePlatformCompanyApi(
  companyId: string,
  payload: {
    name?: string
    code?: string
    userId?: string | null
    contactPerson?: string
    contactEmail?: string
    country?: string
    state?: string
    city?: string
    pincode?: string
    password?: string
  },
): Promise<any> {
  return await apiFetch<any>(`/platform/companies/${encodeURIComponent(companyId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function deletePlatformCompanyApi(companyId: string): Promise<void> {
  await apiFetch<void>(`/platform/companies/${encodeURIComponent(companyId)}`, {
    method: 'DELETE',
  })
}

export async function transitionPlatformCompanyRequestApi(
  requestId: string,
  payload: {
    status: string
    type: 'status_change' | 'information_requested' | 'rejection'
    message?: string
    internalReviewNotes?: string
  },
): Promise<any> {
  return await apiFetch<any>(`/platform/requests/${encodeURIComponent(requestId)}/transition`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function recordPlatformCompanyRequestReminderApi(
  requestId: string,
  milestoneDays: 7 | 14 | 21,
): Promise<any> {
  return await apiFetch<any>(`/platform/requests/${encodeURIComponent(requestId)}/reminder`, {
    method: 'POST',
    body: JSON.stringify({ milestoneDays }),
  })
}

// ---------------------------------------------------------------------------
// Subscriptions (company-side + platform-admin)
// ---------------------------------------------------------------------------

export interface BackendSubscriptionPlan {
  id: string
  name: string
  description: string
  price: number
  billingCycle: string
  maxUsers: number | null
  maxSites: number | null
  features: string[]
  durationMonths: number
  isActive: boolean
}

export interface BackendCompanySubscription {
  id: string
  companyId: string
  planId: string
  planName: string | null
  requestId: string | null
  status: string
  billingCycle: string
  startDate: string
  endDate: string
  approvedBy: { id: string | null; name: string; email: string } | null
  revokedAt: string | null
  revokedBy: { id: string | null; name: string; email: string } | null
  revocationReason: string | null
  createdAt: string | null
  updatedAt: string | null
}

export interface BackendSubscriptionRequest {
  id: string
  companyId: string
  companyName: string
  companyCode: string | null
  requestedPlanId: string
  planName: string
  plan: BackendSubscriptionPlan | null
  billingCycle: string
  requestedDurationMonths: number | null
  comments: string | null
  status: string
  requestedBy: { id: string | null; name: string; email: string }
  reviewedBy: { id: string | null; name: string; email: string } | null
  reviewedAt: string | null
  rejectionReason: string | null
  internalReviewNote: string | null
  history: any[]
  previousSubscription: BackendCompanySubscription | null
  createdAt: string | null
  updatedAt: string | null
}

export interface BackendSubscriptionCurrent {
  status: 'free' | 'pending' | 'active' | 'rejected' | 'expired' | 'revoked'
  companyId: string
  companyName: string
  subscription: BackendCompanySubscription | null
  pendingRequest: BackendSubscriptionRequest | null
  latestRequest: BackendSubscriptionRequest | null
}

export async function listSubscriptionPlansApi(): Promise<BackendSubscriptionPlan[]> {
  const data = await apiFetch<BackendSubscriptionPlan[]>('/subscriptions/plans')
  return Array.isArray(data) ? data : []
}

export async function getCurrentSubscriptionApi(): Promise<BackendSubscriptionCurrent> {
  return await apiFetch<BackendSubscriptionCurrent>('/subscriptions/current')
}

export async function listMySubscriptionRequestsApi(): Promise<BackendSubscriptionRequest[]> {
  const data = await apiFetch<BackendSubscriptionRequest[]>('/subscriptions/requests')
  return Array.isArray(data) ? data : []
}

export async function createSubscriptionRequestApi(payload: {
  planId: string
  billingCycle?: string
  requestedDurationMonths?: number
  comments?: string
}): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>('/subscriptions/requests', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function listPlatformSubscriptionRequestsApi(): Promise<BackendSubscriptionRequest[]> {
  const data = await apiFetch<BackendSubscriptionRequest[]>('/platform/subscription-requests')
  return Array.isArray(data) ? data : []
}

export async function getPlatformSubscriptionRequestApi(
  requestId: string,
): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>(
    `/platform/subscription-requests/${encodeURIComponent(requestId)}`,
  )
}

export async function approvePlatformSubscriptionRequestApi(
  requestId: string,
  payload: {
    planId?: string
    billingCycle?: string
    startDate: string
    endDate?: string
    internalReviewNote?: string
  },
): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>(
    `/platform/subscription-requests/${encodeURIComponent(requestId)}/approve`,
    { method: 'POST', body: JSON.stringify(payload) },
  )
}

export async function rejectPlatformSubscriptionRequestApi(
  requestId: string,
  payload: { rejectionReason: string; internalReviewNote?: string },
): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>(
    `/platform/subscription-requests/${encodeURIComponent(requestId)}/reject`,
    { method: 'POST', body: JSON.stringify(payload) },
  )
}

export async function updatePlatformSubscriptionDatesApi(
  subscriptionId: string,
  payload: { startDate: string; endDate: string; reason?: string },
): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>(
    `/platform/company-subscriptions/${encodeURIComponent(subscriptionId)}`,
    { method: 'PATCH', body: JSON.stringify(payload) },
  )
}

export async function revokePlatformSubscriptionApi(
  subscriptionId: string,
  reason?: string,
): Promise<BackendSubscriptionRequest> {
  return await apiFetch<BackendSubscriptionRequest>(
    `/platform/company-subscriptions/${encodeURIComponent(subscriptionId)}/revoke`,
    { method: 'POST', body: JSON.stringify({ reason }) },
  )
}

export async function listPlatformSubscriptionPlansApi(): Promise<BackendSubscriptionPlan[]> {
  const data = await apiFetch<BackendSubscriptionPlan[]>('/platform/subscription-plans')
  return Array.isArray(data) ? data : []
}

export async function createPlatformSubscriptionPlanApi(payload: {
  name: string
  description?: string
  price?: number
  billingCycle?: string
  maxUsers?: number | null
  maxSites?: number | null
  features?: string[]
  durationMonths?: number
  isActive?: boolean
}): Promise<BackendSubscriptionPlan> {
  return await apiFetch<BackendSubscriptionPlan>('/platform/subscription-plans', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updatePlatformSubscriptionPlanApi(
  planId: string,
  payload: Partial<BackendSubscriptionPlan>,
): Promise<BackendSubscriptionPlan> {
  return await apiFetch<BackendSubscriptionPlan>(
    `/platform/subscription-plans/${encodeURIComponent(planId)}`,
    { method: 'PATCH', body: JSON.stringify(payload) },
  )
}

export async function createPlatformSuperAdminApi(payload: {
  name: string
  email: string
  password: string
}): Promise<any> {
  return await apiFetch<any>('/platform/super-admins', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updatePlatformSuperAdminApi(
  adminId: string,
  payload: {
    name?: string
    email?: string
    password?: string
  },
): Promise<any> {
  return await apiFetch<any>(`/platform/super-admins/${encodeURIComponent(adminId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function updatePlatformSuperAdminStatusApi(
  adminId: string,
  isActive: boolean,
): Promise<any> {
  return await apiFetch<any>(`/platform/super-admins/${encodeURIComponent(adminId)}/status`, {
    method: 'POST',
    body: JSON.stringify({ isActive }),
  })
}

export async function deletePlatformSuperAdminApi(adminId: string): Promise<void> {
  await apiFetch<void>(`/platform/super-admins/${encodeURIComponent(adminId)}`, {
    method: 'DELETE',
  })
}

export async function savePlatformSettingsApi(payload: {
  platformName: string
  companyAdminInvitationValidityDays: number
  dateFormat: string
  dashboardDensity: string
  notifications: {
    platformActivity: boolean
    companyRequests: boolean
    superAdminActivity: boolean
  }
}): Promise<any> {
  return await apiFetch<any>('/platform/settings', {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function fetchMediaBlobApi(mediaId: string): Promise<Blob> {
  const token = getStoredAccessToken()
  const res = await fetch(`${API_BASE_URL}/media/${encodeURIComponent(mediaId)}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    throw new Error(`Failed to load media (${res.status})`)
  }
  return res.blob()
}

export async function fetchAnnotatedMediaBlobApi(mediaId: string): Promise<Blob> {
  const token = getStoredAccessToken()
  const res = await fetch(`${API_BASE_URL}/media/${encodeURIComponent(mediaId)}/annotated`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    throw new Error(`Failed to load media (${res.status})`)
  }
  return res.blob()
}

export interface LocationCountryOption {
  name: string
  iso2: string
  iso3: string
}

export interface LocationStateOption {
  name: string
  iso2: string
}

export interface LocationCityOption {
  name: string
}

export interface PincodeLookupResult {
  found: boolean
  pincode: string
  country: string | null
  country_iso2: string | null
  state: string | null
  state_iso2: string | null
  city: string | null
  source: string | null
}

let cachedCountriesList: LocationCountryOption[] | null = null
const cachedStatesByCountry = new Map<string, LocationStateOption[]>()
const cachedCitiesByRegion = new Map<string, LocationCityOption[]>()

export async function getCountriesApi(): Promise<LocationCountryOption[]> {
  if (cachedCountriesList) return cachedCountriesList
  const data = await apiFetch<{ items?: LocationCountryOption[] }>('/locations/countries')
  const items = Array.isArray(data?.items) ? data.items : []
  if (items.length > 0) cachedCountriesList = items
  return items
}

export async function getStatesApi(country: string): Promise<LocationStateOption[]> {
  const key = country.trim().toLowerCase()
  if (!key) return []
  const hit = cachedStatesByCountry.get(key)
  if (hit) return hit
  const data = await apiFetch<{ items?: LocationStateOption[] }>(
    `/locations/states?country=${encodeURIComponent(country.trim())}`,
  )
  const items = Array.isArray(data?.items) ? data.items : []
  if (items.length > 0) cachedStatesByCountry.set(key, items)
  return items
}

export async function getCitiesApi(country: string, state?: string): Promise<LocationCityOption[]> {
  const cKey = country.trim().toLowerCase()
  if (!cKey) return []
  const sKey = (state || '').trim().toLowerCase()
  const cacheKey = `${cKey}::${sKey}`
  const hit = cachedCitiesByRegion.get(cacheKey)
  if (hit) return hit
  const params = new URLSearchParams({ country: country.trim() })
  if (state && state.trim()) params.set('state', state.trim())
  const data = await apiFetch<{ items?: LocationCityOption[] }>(`/locations/cities?${params.toString()}`)
  const items = Array.isArray(data?.items) ? data.items : []
  if (items.length > 0) cachedCitiesByRegion.set(cacheKey, items)
  return items
}

export async function lookupPincodeApi(
  pincode: string,
  country?: string,
): Promise<PincodeLookupResult> {
  const cleanPin = pincode.trim()
  if (cleanPin.length < 3) {
    return {
      found: false,
      pincode: cleanPin,
      country: null,
      country_iso2: null,
      state: null,
      state_iso2: null,
      city: null,
      source: null,
    }
  }
  const params = new URLSearchParams({ pincode: cleanPin })
  if (country && country.trim()) params.set('country', country.trim())
  return apiFetch<PincodeLookupResult>(`/locations/lookup-pincode?${params.toString()}`)
}

export function reportUiEventApi(
  tabName: string,
  portal: 'standard' | 'super_admin' = 'standard',
  eventType = 'nav_click',
  details?: Record<string, any>,
): void {
  try {
    const isTestEnv =
      Boolean((import.meta as any).env?.VITEST) ||
      (import.meta as any).env?.MODE === 'test' ||
      Boolean((globalThis as any).process?.env?.VITEST)
    if (isTestEnv) return
    if (!tabName.trim()) return
    const token = getStoredAccessToken()
    const base = (API_BASE_URL || '/api/v1').replace(/\/+$/, '')
    const route =
      typeof window !== 'undefined' && window.location
        ? `${window.location.pathname}${window.location.hash || ''}`
        : undefined
    void fetch(`${base}/traces/ui-event`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        event_type: eventType,
        tab_name: tabName.trim(),
        portal,
        details: {
          ...(route ? { route } : {}),
          ...(details || {}),
        },
      }),
      keepalive: true,
    }).catch(() => {})
  } catch {
    // Telemetry is strictly best-effort and must never interrupt navigation.
  }
}

export interface PasswordResetApprovalRequest {
  id: string
  user_id: string
  user_name: string
  user_email: string
  requester_role: string
  approver_role: string
  company_id: string | null
  company_name: string | null
  status: 'pending' | 'approved' | 'rejected' | 'completed' | 'cancelled' | string
  rejection_reason: string | null
  reviewed_by_user_id: string | null
  reviewed_by_name: string | null
  reviewed_at: string | null
  created_at: string
  updated_at: string | null
  expires_at: string | null
}

export interface PasswordResetApprovalResult {
  request: PasswordResetApprovalRequest
  email_sent: boolean
  email_error?: string | null
  reset_url: string | null
  message: string
}

export async function getAdminPasswordResetRequestsApi(
  status?: string,
): Promise<PasswordResetApprovalRequest[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  return await apiFetch<PasswordResetApprovalRequest[]>(`/admin/password-reset-requests${qs}`)
}

export async function approveAdminPasswordResetRequestApi(
  requestId: string,
): Promise<PasswordResetApprovalResult> {
  return await apiFetch<PasswordResetApprovalResult>(
    `/admin/password-reset-requests/${encodeURIComponent(requestId)}/approve`,
    { method: 'POST' },
  )
}

export async function rejectAdminPasswordResetRequestApi(
  requestId: string,
  reason?: string,
): Promise<PasswordResetApprovalRequest> {
  return await apiFetch<PasswordResetApprovalRequest>(
    `/admin/password-reset-requests/${encodeURIComponent(requestId)}/reject`,
    {
      method: 'POST',
      body: JSON.stringify({ reason: reason?.trim() || undefined }),
    },
  )
}

export async function getPlatformPasswordResetRequestsApi(
  status?: string,
): Promise<PasswordResetApprovalRequest[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  return await apiFetch<PasswordResetApprovalRequest[]>(`/platform/password-reset-requests${qs}`)
}

export async function approvePlatformPasswordResetRequestApi(
  requestId: string,
): Promise<PasswordResetApprovalResult> {
  return await apiFetch<PasswordResetApprovalResult>(
    `/platform/password-reset-requests/${encodeURIComponent(requestId)}/approve`,
    { method: 'POST' },
  )
}

export async function rejectPlatformPasswordResetRequestApi(
  requestId: string,
  reason?: string,
): Promise<PasswordResetApprovalRequest> {
  return await apiFetch<PasswordResetApprovalRequest>(
    `/platform/password-reset-requests/${encodeURIComponent(requestId)}/reject`,
    {
      method: 'POST',
      body: JSON.stringify({ reason: reason?.trim() || undefined }),
    },
  )
}
