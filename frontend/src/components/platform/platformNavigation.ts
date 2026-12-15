export const PLATFORM_PAGES = [
  'Dashboard',
  'Companies',
  'Company Requests',
  'Super Admin Management',
  'Platform Settings',
] as const

export type PlatformPage = typeof PLATFORM_PAGES[number]
