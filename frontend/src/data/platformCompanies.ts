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
}

export const INITIAL_PLATFORM_COMPANIES: PlatformCompany[] = [
  {
    id: 'PLATFORM-COMPANY-001',
    serialNo: 1,
    name: 'Northstar Logistics Group',
    code: 'NORTHSTAR',
    contactPerson: 'Avery Thompson',
    contactEmail: 'avery.thompson@northstar.demo',
    country: 'United States',
    state: 'Washington',
    city: 'Seattle',
    pincode: '98101',
    userId: 'ADMIN-001',
    createdDate: '2025-01-15',
    siteCount: 12,
  },
  {
    id: 'PLATFORM-COMPANY-002',
    serialNo: 2,
    name: 'Apex Construction Partners',
    code: 'APEX',
    contactPerson: 'Jordan Patel',
    contactEmail: 'jordan.patel@apexbuild.demo',
    country: 'United States',
    state: 'Colorado',
    city: 'Denver',
    pincode: '80202',
    userId: 'ADMIN-002',
    createdDate: '2025-04-02',
    siteCount: 8,
  },
  {
    id: 'PLATFORM-COMPANY-003',
    serialNo: 3,
    name: 'BluePeak Cold Storage',
    code: 'BLUEPEAK',
    contactPerson: 'Riley Chen',
    contactEmail: 'riley.chen@bluepeak.demo',
    country: 'United States',
    state: 'Illinois',
    city: 'Chicago',
    pincode: '60607',
    userId: null,
    createdDate: '2025-07-19',
    siteCount: 5,
  },
  {
    id: 'PLATFORM-COMPANY-004',
    serialNo: 4,
    name: 'Cedarline Manufacturing',
    code: 'CEDARLINE',
    contactPerson: 'Samira Hassan',
    contactEmail: 'samira.hassan@cedarline.demo',
    country: 'United States',
    state: 'Michigan',
    city: 'Detroit',
    pincode: '48201',
    userId: null,
    createdDate: '2025-09-28',
    siteCount: 3,
  },
]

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
  }
}

export function createPlatformCompanyId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') return globalThis.crypto.randomUUID()
  return `PLATFORM-COMPANY-${Date.now()}-${Math.random().toString(36).slice(2, 8).toUpperCase()}`
}
