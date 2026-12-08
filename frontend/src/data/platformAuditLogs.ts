import type { PlatformAdmin } from './platformAdmin'

export const PLATFORM_AUDIT_CATEGORIES = [
  'authentication',
  'companies',
  'company_requests',
  'super_admins',
  'platform_settings',
  'company_invitations',
] as const

export type PlatformAuditCategory = typeof PLATFORM_AUDIT_CATEGORIES[number]
export type PlatformAuditDetails = Record<string, string | number | boolean | null>

export type PlatformAuditEvent = {
  id: string
  category: PlatformAuditCategory
  action: string
  actor: Pick<PlatformAdmin, 'id' | 'name' | 'email'>
  targetType: string
  targetId: string
  targetName: string
  timestamp: string
  details: PlatformAuditDetails
}

export type NewPlatformAuditEvent = Omit<PlatformAuditEvent, 'id' | 'timestamp'> & {
  timestamp?: string | Date
}

export function generatePlatformAuditEventId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `PLATFORM-AUDIT-${crypto.randomUUID()}`
  }
  return `PLATFORM-AUDIT-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function createPlatformAuditEvent(
  input: NewPlatformAuditEvent,
  id = generatePlatformAuditEventId(),
): PlatformAuditEvent {
  return {
    ...input,
    actor: { ...input.actor },
    details: { ...input.details },
    id,
    timestamp: input.timestamp instanceof Date
      ? input.timestamp.toISOString()
      : input.timestamp ?? new Date().toISOString(),
  }
}

export function sortPlatformAuditEventsNewestFirst(events: PlatformAuditEvent[]): PlatformAuditEvent[] {
  return [...events].sort((left, right) => right.timestamp.localeCompare(left.timestamp))
}

export function formatPlatformAuditCategory(category: PlatformAuditCategory): string {
  const labels: Record<PlatformAuditCategory, string> = {
    authentication: 'Authentication',
    companies: 'Companies',
    company_requests: 'Company Requests',
    super_admins: 'Super Admins',
    platform_settings: 'Platform Settings',
    company_invitations: 'Company Invitations',
  }
  return labels[category]
}

export function formatPlatformAuditAction(action: string): string {
  return action.replace(/_/g, ' ').replace(/\b\w/g, character => character.toUpperCase())
}
