export type PlatformCompanyAdminInvitationStatus =
  | 'Pending'
  | 'Resent'
  | 'Expired'
  | 'Sent'
  | 'DeliveryFailed'
  | 'Accepted'
  | 'Revoked'

export type PlatformCompanyAdminInvitation = {
  id: string
  companyId: string
  companyName: string
  inviteeName: string
  inviteeEmail: string
  createdAt: string
  expiresAt: string
  lastResentAt: string | null
  resendCount: number
  /** True when the last resend reported a fresh token expiry to display. */
  lastResendExpiryRefreshed?: boolean
  status?: PlatformCompanyAdminInvitationStatus
}

export type PlatformCompanyAdminInvitationInput = {
  inviteeName: string
  inviteeEmail: string
  companyId?: string
  companyName?: string
}

export type PlatformCompanyAdminInvitationErrors = Partial<Record<keyof PlatformCompanyAdminInvitationInput, string>>

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const DAY_MS = 24 * 60 * 60 * 1000

export function validatePlatformCompanyAdminInvitation(
  input: PlatformCompanyAdminInvitationInput,
): PlatformCompanyAdminInvitationErrors {
  const errors: PlatformCompanyAdminInvitationErrors = {}
  if (!input.inviteeName.trim()) errors.inviteeName = 'Invitee name is required.'
  const email = input.inviteeEmail.trim()
  if (!email) errors.inviteeEmail = 'Invitee email is required.'
  else if (!EMAIL_PATTERN.test(email)) errors.inviteeEmail = 'Enter a valid email address.'
  return errors
}

export function generatePlatformCompanyInvitationId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `PLATFORM-INVITATION-${crypto.randomUUID()}`
  }
  return `PLATFORM-INVITATION-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function createPlatformCompanyAdminInvitation(
  company: { id: string; name: string },
  input: PlatformCompanyAdminInvitationInput,
  validityDays: number,
  createdAt: Date,
  id = generatePlatformCompanyInvitationId(),
): PlatformCompanyAdminInvitation {
  if (!Number.isInteger(validityDays) || validityDays < 1 || validityDays > 30) {
    throw new RangeError('Invitation validity must be a whole number from 1 through 30 days.')
  }
  return {
    id,
    companyId: company.id,
    companyName: company.name,
    inviteeName: input.inviteeName.trim(),
    inviteeEmail: input.inviteeEmail.trim().toLowerCase(),
    createdAt: createdAt.toISOString(),
    expiresAt: new Date(createdAt.getTime() + validityDays * DAY_MS).toISOString(),
    lastResentAt: null,
    resendCount: 0,
  }
}

export function resendPlatformCompanyAdminInvitation(
  invitation: PlatformCompanyAdminInvitation,
  resentAt: Date,
  newExpiresAt?: string | null,
): PlatformCompanyAdminInvitation {
  // A resend issues a fresh single-use token server-side. When the backend
  // reports that token's expiry, the displayed expiry must follow it so the
  // UI never promises a lifetime the token no longer has.
  return {
    ...invitation,
    lastResentAt: resentAt.toISOString(),
    resendCount: invitation.resendCount + 1,
    ...(newExpiresAt
      ? { expiresAt: newExpiresAt, lastResendExpiryRefreshed: true }
      : { lastResendExpiryRefreshed: false }),
  }
}

export function getPlatformCompanyAdminInvitationStatus(
  invitation: PlatformCompanyAdminInvitation,
  now: Date,
): PlatformCompanyAdminInvitationStatus {
  const status = invitation.status
  if (status === 'Accepted') return 'Accepted'
  if (status === 'Revoked') return 'Revoked'
  if (status === 'Sent') return 'Sent'
  if (status === 'DeliveryFailed') return 'DeliveryFailed'
  if (new Date(invitation.expiresAt).getTime() <= now.getTime()) return 'Expired'
  return invitation.resendCount > 0 ? 'Resent' : 'Pending'
}
