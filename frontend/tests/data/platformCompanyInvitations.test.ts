import { describe, expect, it } from 'vitest'
import {
  createPlatformCompanyAdminInvitation,
  getPlatformCompanyAdminInvitationStatus,
  resendPlatformCompanyAdminInvitation,
  validatePlatformCompanyAdminInvitation,
} from '../../src/data/platformCompanyInvitations'

const company = { id: 'PLATFORM-COMPANY-001', name: 'Northstar Logistics Group' }
const createdAt = new Date('2026-06-01T12:00:00.000Z')
const input = { inviteeName: 'Jamie Admin', inviteeEmail: 'JAMIE@NORTHSTAR.DEMO' }

describe('platform Company Admin invitations', () => {
  it('validates invitee name and email', () => {
    expect(validatePlatformCompanyAdminInvitation({ inviteeName: ' ', inviteeEmail: '' })).toEqual({
      inviteeName: 'Invitee name is required.', inviteeEmail: 'Invitee email is required.',
    })
    expect(validatePlatformCompanyAdminInvitation({ ...input, inviteeEmail: 'invalid' })).toEqual({ inviteeEmail: 'Enter a valid email address.' })
    expect(validatePlatformCompanyAdminInvitation(input)).toEqual({})
  })

  it.each([1, 7, 30])('calculates a new invitation expiry from validity of %i days', days => {
    const invitation = createPlatformCompanyAdminInvitation(company, input, days, createdAt, `invite-${days}`)
    expect(invitation).toMatchObject({
      id: `invite-${days}`,
      companyId: company.id,
      companyName: company.name,
      inviteeName: 'Jamie Admin',
      inviteeEmail: 'jamie@northstar.demo',
      createdAt: createdAt.toISOString(),
      expiresAt: new Date(createdAt.getTime() + days * 24 * 60 * 60 * 1000).toISOString(),
      lastResentAt: null,
      resendCount: 0,
    })
  })

  it('rejects invalid validity durations', () => {
    for (const days of [0, 31, 1.5]) {
      expect(() => createPlatformCompanyAdminInvitation(company, input, days, createdAt)).toThrow(RangeError)
    }
  })

  it('resends without changing expiry when no new token expiry is reported', () => {
    const initial = createPlatformCompanyAdminInvitation(company, input, 7, createdAt, 'invite-preserve-expiry')
    const resent = resendPlatformCompanyAdminInvitation(initial, new Date('2026-06-03T12:00:00.000Z'))
    expect(resent.expiresAt).toBe(initial.expiresAt)
    expect(resent.lastResendExpiryRefreshed).toBe(false)
    expect(resent.id).toBe(initial.id)
    expect(resent.resendCount).toBe(1)
    expect(resent.lastResentAt).toBe('2026-06-03T12:00:00.000Z')
    expect(getPlatformCompanyAdminInvitationStatus(resent, new Date('2026-06-04T00:00:00.000Z'))).toBe('Resent')
    expect(getPlatformCompanyAdminInvitationStatus(resent, new Date(initial.expiresAt))).toBe('Expired')
  })

  it('adopts the freshly issued token expiry when the backend reports it', () => {
    const initial = createPlatformCompanyAdminInvitation(company, input, 7, createdAt, 'invite-refresh-expiry')
    const resent = resendPlatformCompanyAdminInvitation(
      initial,
      new Date('2026-06-03T12:00:00.000Z'),
      '2026-06-10T12:00:00.000Z',
    )
    expect(resent.expiresAt).toBe('2026-06-10T12:00:00.000Z')
    expect(resent.lastResendExpiryRefreshed).toBe(true)
    expect(resent.resendCount).toBe(1)
    expect(resent.lastResentAt).toBe('2026-06-03T12:00:00.000Z')
    // Status derives from the NEW token expiry: still live after the
    // original expiry has passed, expired only after the new one.
    expect(getPlatformCompanyAdminInvitationStatus(resent, new Date('2026-06-04T00:00:00.000Z'))).toBe('Resent')
    expect(getPlatformCompanyAdminInvitationStatus(resent, new Date('2026-06-09T00:00:00.000Z'))).toBe('Resent')
    expect(getPlatformCompanyAdminInvitationStatus(resent, new Date('2026-06-11T00:00:00.000Z'))).toBe('Expired')
  })
})
