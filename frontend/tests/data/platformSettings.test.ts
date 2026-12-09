import { describe, expect, it } from 'vitest'
import {
  arePlatformSettingsEqual,
  formatPlatformDate,
  formatPlatformDateTime,
  getChangedPlatformSettingFields,
  getDefaultPlatformSettings,
  validatePlatformSettings,
} from '../../src/data/platformSettings'

describe('platform settings model', () => {
  it('provides valid demo defaults', () => {
    const defaults = getDefaultPlatformSettings()
    expect(defaults).toEqual({
      platformName: 'SiteSense',
      companyAdminInvitationValidityDays: 7,
      dateFormat: 'DD-MM-YYYY',
      dashboardDensity: 'Comfortable',
      notifications: { platformActivity: true, companyRequests: true, superAdminActivity: true },
    })
    expect(validatePlatformSettings(defaults)).toEqual({})
  })

  it('compares nested preferences and identifies changed fields', () => {
    const saved = getDefaultPlatformSettings()
    const next = { ...saved, platformName: 'Northstar Platform', companyAdminInvitationValidityDays: 30, dateFormat: 'DD/MM/YYYY' as const, dashboardDensity: 'Compact' as const, notifications: { ...saved.notifications, companyRequests: false } }
    expect(arePlatformSettingsEqual(saved, next)).toBe(false)
    expect(getChangedPlatformSettingFields(saved, next)).toEqual([
      'platformName', 'companyAdminInvitationValidityDays', 'dateFormat', 'dashboardDensity', 'notifications.companyRequests',
    ])
    expect(arePlatformSettingsEqual(saved, getDefaultPlatformSettings())).toBe(true)
  })

  it('requires a nonblank platform name and an integer invitation validity from 1 through 30', () => {
    const defaults = getDefaultPlatformSettings()
    expect(validatePlatformSettings({ ...defaults, platformName: '   ' }).platformName).toBe('Platform name is required.')
    expect(validatePlatformSettings({ ...defaults, platformName: '  Northstar  ' })).toEqual({})
    for (const days of [1, 30]) expect(validatePlatformSettings({ ...defaults, companyAdminInvitationValidityDays: days })).toEqual({})
    for (const days of [0, 31, 1.5]) {
      expect(validatePlatformSettings({ ...defaults, companyAdminInvitationValidityDays: days }).companyAdminInvitationValidityDays).toContain('1 through 30')
    }
  })

  it('formats all supported date formats and handles invalid or missing values', () => {
    expect(formatPlatformDate('2026-07-09', 'DD-MM-YYYY')).toBe('09-07-2026')
    expect(formatPlatformDate('2026-07-09', 'DD/MM/YYYY')).toBe('09/07/2026')
    expect(formatPlatformDate('2026-07-09', 'MM/DD/YYYY')).toBe('07/09/2026')
    expect(formatPlatformDate('2026-07-09', 'YYYY-MM-DD')).toBe('2026-07-09')
    expect(formatPlatformDateTime(new Date(2026, 11, 9, 14, 5, 9), 'DD-MM-YYYY')).toBe('09-12-2026 14:05:09')
    expect(formatPlatformDate('not a date', 'DD/MM/YYYY')).toBe('—')
    expect(formatPlatformDate('2026-02-30', 'YYYY-MM-DD')).toBe('—')
    expect(formatPlatformDate(undefined, 'YYYY-MM-DD')).toBe('—')
    expect(formatPlatformDateTime('invalid timestamp', 'DD/MM/YYYY')).toBe('—')
  })
})
