export type PlatformAdminCandidate = {
  id: string
  serialNo?: number | null
  firstName?: string | null
  lastName?: string | null
  name: string
  email: string
  country?: string | null
  state?: string | null
  city?: string | null
  pincode?: string | null
  companyId?: string | null
  companyName?: string | null
}

export type PlatformCompany = {
  id: string
  companyId?: string
  serialNo?: number | null
  name: string
  code: string
  contactPerson: string
  contactEmail: string
  country?: string | null
  state?: string | null
  city?: string | null
  pincode?: string | null
  userId?: string | null
  industry?: string
  createdDate: string
  siteCount: number
  emailDeliveryStatus?: 'sent' | 'failed' | 'skipped' | null
  emailDeliveryRecipient?: string | null
  emailDeliveryMessage?: string | null
  emailDeliveryError?: string | null
}

export type PlatformCompanyInput = {
  name: string
  code: string
  userId?: string | null
  contactPerson: string
  contactEmail: string
  country?: string
  state?: string
  city?: string
  pincode?: string
  password?: string
}

export const INITIAL_PLATFORM_COMPANIES: PlatformCompany[] = []

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function normalizeCompanyCode(code: string): string {
  return code.trim().toUpperCase()
}

export function validatePlatformCompany(
  input: PlatformCompanyInput,
  companies: PlatformCompany[],
  editingCompanyId?: string,
): Record<string, string> {
  const errors: Record<string, string> = {}
  const name = input.name.trim()
  const code = normalizeCompanyCode(input.code)
  const contactPerson = input.contactPerson.trim()
  const contactEmail = input.contactEmail.trim().toLowerCase()
  const otherCompanies = companies.filter(company => company.id !== editingCompanyId)

  if (!name) errors.name = 'Company name is required.'
  if (!code) errors.code = 'Company code is required.'
  else if (otherCompanies.some(company => normalizeCompanyCode(company.code) === code)) errors.code = 'A company with this code already exists.'

  if (!input.userId) {
    if (!contactPerson) errors.contactPerson = 'Contact person is required.'
    if (!contactEmail) errors.contactEmail = 'Contact email is required.'
  }

  if (contactEmail) {
    if (!EMAIL_PATTERN.test(contactEmail)) errors.contactEmail = 'Enter a valid email address.'
    else if (otherCompanies.some(company => company.contactEmail.trim().toLowerCase() === contactEmail)) {
      errors.contactEmail = 'A company with this contact email already exists.'
    }
  }

  const password = input.password ?? ''
  if (password && password.length < 6) {
    errors.password = 'Password must be at least 6 characters.'
  }

  return errors
}

export function normalizePlatformCompanyInput(input: PlatformCompanyInput): PlatformCompanyInput {
  return {
    name: input.name.trim(),
    code: normalizeCompanyCode(input.code),
    userId: input.userId || null,
    contactPerson: input.contactPerson.trim(),
    contactEmail: input.contactEmail.trim().toLowerCase(),
    country: input.country?.trim() || undefined,
    state: input.state?.trim() || undefined,
    city: input.city?.trim() || undefined,
    pincode: input.pincode?.trim() || undefined,
    ...(input.password && input.password.trim() ? { password: input.password } : {}),
  }
}

export function createPlatformCompanyId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') return globalThis.crypto.randomUUID()
  return `PLATFORM-COMPANY-${Date.now()}-${Math.random().toString(36).slice(2, 8).toUpperCase()}`
}
