export const PLATFORM_DATE_FORMATS = ['DD-MM-YYYY', 'DD/MM/YYYY', 'MM/DD/YYYY', 'YYYY-MM-DD'] as const
export const PLATFORM_DASHBOARD_DENSITIES = ['Comfortable', 'Compact'] as const

export type PlatformDateFormat = typeof PLATFORM_DATE_FORMATS[number]
export type PlatformDashboardDensity = typeof PLATFORM_DASHBOARD_DENSITIES[number]

export type PlatformNotificationPreferences = {
  platformActivity: boolean
  companyRequests: boolean
  superAdminActivity: boolean
}

export type PlatformSettings = {
  platformName: string
  companyAdminInvitationValidityDays: number
  dateFormat: PlatformDateFormat
  dashboardDensity: PlatformDashboardDensity
  notifications: PlatformNotificationPreferences
}

export type PlatformSettingsField =
  | 'platformName'
  | 'companyAdminInvitationValidityDays'
  | 'dateFormat'
  | 'dashboardDensity'
  | 'notifications.platformActivity'
  | 'notifications.companyRequests'
  | 'notifications.superAdminActivity'

export type PlatformSettingsErrors = Partial<Record<keyof PlatformSettings, string>>

export function getDefaultPlatformSettings(): PlatformSettings {
  return {
    platformName: 'SiteSense',
    companyAdminInvitationValidityDays: 7,
    dateFormat: 'DD-MM-YYYY',
    dashboardDensity: 'Comfortable',
    notifications: {
      platformActivity: true,
      companyRequests: true,
      superAdminActivity: true,
    },
  }
}

export function validatePlatformSettings(settings: PlatformSettings): PlatformSettingsErrors {
  const errors: PlatformSettingsErrors = {}
  if (typeof settings.platformName !== 'string' || !settings.platformName.trim()) errors.platformName = 'Platform name is required.'
  if (!Number.isInteger(settings.companyAdminInvitationValidityDays) ||
    settings.companyAdminInvitationValidityDays < 1 || settings.companyAdminInvitationValidityDays > 30) {
    errors.companyAdminInvitationValidityDays = 'Invitation validity must be a whole number from 1 through 30 days.'
  }
  if (!PLATFORM_DATE_FORMATS.includes(settings.dateFormat)) errors.dateFormat = 'Select a supported date format.'
  if (!PLATFORM_DASHBOARD_DENSITIES.includes(settings.dashboardDensity)) errors.dashboardDensity = 'Select a supported dashboard density.'
  if (typeof settings.notifications?.platformActivity !== 'boolean' ||
    typeof settings.notifications?.companyRequests !== 'boolean' ||
    typeof settings.notifications?.superAdminActivity !== 'boolean') {
    errors.notifications = 'Notification preferences must be enabled or disabled.'
  }
  return errors
}

export function arePlatformSettingsEqual(left: PlatformSettings, right: PlatformSettings): boolean {
  return left.platformName === right.platformName &&
    left.companyAdminInvitationValidityDays === right.companyAdminInvitationValidityDays &&
    left.dateFormat === right.dateFormat &&
    left.dashboardDensity === right.dashboardDensity &&
    left.notifications.platformActivity === right.notifications.platformActivity &&
    left.notifications.companyRequests === right.notifications.companyRequests &&
    left.notifications.superAdminActivity === right.notifications.superAdminActivity
}

export function getChangedPlatformSettingFields(
  saved: PlatformSettings,
  next: PlatformSettings,
): PlatformSettingsField[] {
  const fields: PlatformSettingsField[] = []
  if (saved.platformName !== next.platformName) fields.push('platformName')
  if (saved.companyAdminInvitationValidityDays !== next.companyAdminInvitationValidityDays) fields.push('companyAdminInvitationValidityDays')
  if (saved.dateFormat !== next.dateFormat) fields.push('dateFormat')
  if (saved.dashboardDensity !== next.dashboardDensity) fields.push('dashboardDensity')
  if (saved.notifications.platformActivity !== next.notifications.platformActivity) fields.push('notifications.platformActivity')
  if (saved.notifications.companyRequests !== next.notifications.companyRequests) fields.push('notifications.companyRequests')
  if (saved.notifications.superAdminActivity !== next.notifications.superAdminActivity) fields.push('notifications.superAdminActivity')
  return fields
}

export function normalizePlatformSettings(settings: PlatformSettings): PlatformSettings {
  return {
    ...settings,
    platformName: settings.platformName.trim(),
    notifications: { ...settings.notifications },
  }
}

export function formatPlatformDate(value: string | Date | null | undefined, format: PlatformDateFormat = 'DD-MM-YYYY'): string {
  if (value === null || value === undefined || value === '') return '—'
  let year: number
  let month: number
  let day: number

  if (value instanceof Date) {
    if (!Number.isFinite(value.getTime())) return '—'
    year = value.getFullYear()
    month = value.getMonth() + 1
    day = value.getDate()
  } else {
    const trimmed = value.trim()
    const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
    if (dateOnly) {
      year = Number(dateOnly[1])
      month = Number(dateOnly[2])
      day = Number(dateOnly[3])
      const check = new Date(Date.UTC(year, month - 1, day))
      if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) return '—'
    } else {
      const parsed = new Date(trimmed)
      if (!Number.isFinite(parsed.getTime())) return '—'
      year = parsed.getFullYear()
      month = parsed.getMonth() + 1
      day = parsed.getDate()
    }
  }

  const dd = String(day).padStart(2, '0')
  const mm = String(month).padStart(2, '0')
  const yyyy = String(year).padStart(4, '0')
  if (format === 'DD-MM-YYYY') return `${dd}-${mm}-${yyyy}`
  if (format === 'DD/MM/YYYY') return `${dd}/${mm}/${yyyy}`
  if (format === 'MM/DD/YYYY') return `${mm}/${dd}/${yyyy}`
  return `${yyyy}-${mm}-${dd}`
}

export function formatPlatformDateTime(value: string | Date | null | undefined, format: PlatformDateFormat = 'DD-MM-YYYY'): string {
  if (value === null || value === undefined || value === '') return '—'
  let date: Date
  if (value instanceof Date) {
    date = value
  } else {
    const trimmed = value.trim()
    const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
    if (dateOnly) {
      date = new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3]), 0, 0, 0)
    } else {
      date = new Date(trimmed)
    }
  }
  if (!Number.isFinite(date.getTime())) return '—'
  const formattedDate = formatPlatformDate(date, format)
  if (formattedDate === '—') return formattedDate
  const hh = String(date.getHours()).padStart(2, '0')
  const min = String(date.getMinutes()).padStart(2, '0')
  const ss = String(date.getSeconds()).padStart(2, '0')
  return `${formattedDate} ${hh}:${min}:${ss}`
}

export function formatStandardDateTime(value: string | Date | null | undefined, emptyFallback = '—'): string {
  const formatted = formatPlatformDateTime(value, 'DD-MM-YYYY')
  return formatted === '—' ? emptyFallback : formatted
}
