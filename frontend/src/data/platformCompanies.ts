export type PlatformCompanyStatus = 'Active' | 'Inactive'

export type PlatformCompany = {
  id: string
  name: string
  code: string
  contactPerson: string
  contactEmail: string
  contactPhone?: string
  address?: string
  status: PlatformCompanyStatus
  createdDate: string
}

export type PlatformCompanyInput = Pick<
  PlatformCompany,
  'name' | 'code' | 'contactPerson' | 'contactEmail'
> & Partial<Pick<PlatformCompany, 'contactPhone' | 'address'>>

export type PlatformCompanyField = keyof PlatformCompanyInput
export type PlatformCompanyErrors = Partial<Record<PlatformCompanyField, string>>

export const INITIAL_PLATFORM_COMPANIES: PlatformCompany[] = [
  {
    id: 'PLATFORM-COMPANY-001',
    name: 'Northstar Logistics Group',
    code: 'NORTHSTAR',
    contactPerson: 'Avery Thompson',
    contactEmail: 'avery.thompson@northstar.demo',
    contactPhone: '+1 555 010 1001',
    address: '1200 Harbor Avenue, Seattle, WA',
    status: 'Active',
    createdDate: '2025-01-15',
  },
  {
    id: 'PLATFORM-COMPANY-002',
    name: 'Meridian Retail Partners',
    code: 'MERIDIAN',
    contactPerson: 'Jordan Lee',
    contactEmail: 'jordan.lee@meridian.demo',
    contactPhone: '+1 555 010 1002',
    address: '88 Market Street, Chicago, IL',
    status: 'Active',
    createdDate: '2025-02-03',
  },
  {
    id: 'PLATFORM-COMPANY-003',
    name: 'Cedarline Manufacturing',
    code: 'CEDARLINE',
    contactPerson: 'Casey Morgan',
    contactEmail: 'casey.morgan@cedarline.demo',
    contactPhone: '+1 555 010 1003',
    address: '450 Industrial Way, Portland, OR',
    status: 'Inactive',
    createdDate: '2025-03-12',
  },
  {
    id: 'PLATFORM-COMPANY-004',
    name: 'BluePeak Cold Storage',
    code: 'BLUEPEAK',
    contactPerson: 'Riley Chen',
    contactEmail: 'riley.chen@bluepeak.demo',
    contactPhone: '+1 555 010 1004',
    address: '7100 Glacier Road, Denver, CO',
    status: 'Active',
    createdDate: '2025-04-08',
  },
]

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

  return errors
}

export function normalizePlatformCompanyInput(input: PlatformCompanyInput): PlatformCompanyInput {
  return {
    name: input.name.trim(),
    code: input.code.trim().toUpperCase(),
    contactPerson: input.contactPerson.trim(),
    contactEmail: input.contactEmail.trim().toLowerCase(),
    contactPhone: input.contactPhone?.trim() || undefined,
    address: input.address?.trim() || undefined,
  }
}

export function createPlatformCompanyId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `PLATFORM-COMPANY-${crypto.randomUUID()}`
  }
  return `PLATFORM-COMPANY-${Date.now()}-${Math.random().toString(36).slice(2)}`
}
