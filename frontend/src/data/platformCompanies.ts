export type PlatformCompanyStatus = 'Active' | 'Inactive'

export type PlatformCompany = {
  id: string
  name: string
  code: string
  industry?: string
  contactPerson: string
  contactEmail: string
  contactPhone?: string
  address?: string
  status: PlatformCompanyStatus
  createdDate: string
  sitesCount?: number
}

export type PlatformCompanyInput = Pick<
  PlatformCompany,
  'name' | 'code' | 'contactPerson' | 'contactEmail'
> & Partial<Pick<PlatformCompany, 'contactPhone' | 'address' | 'industry'>> & {
  password?: string
}

export type PlatformCompanyField = keyof PlatformCompanyInput
export type PlatformCompanyErrors = Partial<Record<PlatformCompanyField, string>>

export const INITIAL_PLATFORM_COMPANIES: PlatformCompany[] = []

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function validatePlatformCompany(
  input: PlatformCompanyInput,
  companies: PlatformCompany[],
  editingCompanyId?: string,
): PlatformCompanyErrors {
  const errors: PlatformCompanyErrors = {}
  const name = input.name.trim()
  const code = input.code.trim().toUpperCase()
  const contactPerson = input.contactPerson.trim()
  const contactEmail = input.contactEmail.trim().toLowerCase()

  if (!name) errors.name = 'Company name is required.'
  if (!code) errors.code = 'Company code is required.'
  if (!contactPerson) errors.contactPerson = 'Contact person is required.'
  if (!contactEmail) errors.contactEmail = 'Contact email is required.'
  else if (!EMAIL_PATTERN.test(contactEmail)) errors.contactEmail = 'Enter a valid email address.'

  const otherCompanies = companies.filter(company => company.id !== editingCompanyId)
  if (code && otherCompanies.some(company => company.code.toUpperCase() === code)) {
    errors.code = 'A company with this code already exists.'
  }
  if (contactEmail && otherCompanies.some(company => company.contactEmail.toLowerCase() === contactEmail)) {
    errors.contactEmail = 'A company with this contact email already exists.'
  }

  const password = input.password ?? ''
  if (!editingCompanyId && !password.trim()) {
    errors.password = 'Password is required.'
  } else if (password && password.length < 6) {
    errors.password = 'Password must be at least 6 characters.'
  }

  return errors
}

export function normalizePlatformCompanyInput(input: PlatformCompanyInput): PlatformCompanyInput {
  return {
    name: input.name.trim(),
    code: input.code.trim().toUpperCase(),
    industry: input.industry?.trim().toLowerCase() || 'warehouse',
    contactPerson: input.contactPerson.trim(),
    contactEmail: input.contactEmail.trim().toLowerCase(),
    contactPhone: input.contactPhone?.trim() || undefined,
    address: input.address?.trim() || undefined,
    ...(input.password && input.password.trim() ? { password: input.password } : {}),
  }
}

export function createPlatformCompanyId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `PLATFORM-COMPANY-${crypto.randomUUID()}`
  }
  return `PLATFORM-COMPANY-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
