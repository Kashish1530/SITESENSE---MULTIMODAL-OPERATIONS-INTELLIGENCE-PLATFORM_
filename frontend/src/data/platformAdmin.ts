export type PlatformAdmin = {
  id: string
  name: string
  email: string
  role: 'super_admin'
  isActive: boolean
  isOwner: boolean
}

export type PlatformAdminAccount = PlatformAdmin & {
  password: string
  firstName?: string
  lastName?: string
  gender?: string
  supervision?: string
  companyName?: string
  city?: string
  state?: string
  country?: string
  pincode?: string
}

export type PlatformAdminInput = {
  name: string
  firstName?: string
  lastName?: string
  email: string
  password: string
  gender?: string
  supervision?: string
  companyName?: string
  city?: string
  state?: string
  country?: string
  pincode?: string
}

export type PlatformAdminInputErrors = Partial<Record<keyof PlatformAdminInput, string>>

export type PlatformAdminStatusUpdate = {
  administrators: PlatformAdminAccount[]
  error?: 'not_found' | 'owner_protected' | 'last_active'
}

export const INITIAL_PLATFORM_ADMINISTRATORS: PlatformAdminAccount[] = []

export const PLATFORM_SESSION_KEY = 'sitesense_platform_admin_session'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function normalizePlatformAdminEmail(email: string): string {
  return email.trim().toLowerCase()
}

export function isPlatformAdminEmailUnique(
  email: string,
  administrators: PlatformAdminAccount[],
  ignoreId?: string,
): boolean {
  const normalizedEmail = normalizePlatformAdminEmail(email)
  return !administrators.some(admin =>
    admin.id !== ignoreId && normalizePlatformAdminEmail(admin.email) === normalizedEmail,
  )
}

export function validatePlatformAdminInput(
  input: PlatformAdminInput,
  administrators: PlatformAdminAccount[],
  editingId?: string,
): PlatformAdminInputErrors {
  const errors: PlatformAdminInputErrors = {}
  const resolvedName =
    input.name.trim() ||
    [input.firstName?.trim(), input.lastName?.trim()].filter(Boolean).join(' ')
  if (!resolvedName) errors.name = 'Administrator name is required.'
  const email = normalizePlatformAdminEmail(input.email)
  if (!email) errors.email = 'Email is required.'
  else if (!EMAIL_PATTERN.test(email)) errors.email = 'Enter a valid email address.'
  else if (!isPlatformAdminEmailUnique(email, administrators, editingId)) errors.email = 'A platform administrator with this email already exists.'
  if (!editingId && !input.password.trim()) errors.password = 'Password is required.'
  return errors
}

export function authenticatePlatformAdmin(
  email: string,
  password: string,
  administrators: PlatformAdminAccount[],
): PlatformAdmin | null {
  const normalizedEmail = normalizePlatformAdminEmail(email)
  const admin = administrators.find(candidate =>
    candidate.isActive &&
    normalizePlatformAdminEmail(candidate.email) === normalizedEmail &&
    candidate.password === password,
  )
  return admin ? toPlatformAdminIdentity(admin) : null
}

export function toPlatformAdminIdentity(admin: PlatformAdminAccount): PlatformAdmin {
  return {
    id: admin.id,
    name: admin.name,
    email: admin.email,
    role: admin.role,
    isActive: admin.isActive,
    isOwner: admin.isOwner,
  }
}

export function generatePlatformAdminId(administrators: PlatformAdminAccount[]): string {
  const highestNumber = administrators.reduce((highest, admin) => {
    const match = /^PLATFORM-ADMIN-(\d+)$/.exec(admin.id)
    return match ? Math.max(highest, Number(match[1])) : highest
  }, 0)
  return `PLATFORM-ADMIN-${String(highestNumber + 1).padStart(3, '0')}`
}

export function createPlatformAdminAccount(
  input: PlatformAdminInput,
  administrators: PlatformAdminAccount[],
): PlatformAdminAccount {
  const resolvedName =
    input.name.trim() ||
    [input.firstName?.trim(), input.lastName?.trim()].filter(Boolean).join(' ')
  return {
    id: generatePlatformAdminId(administrators),
    firstName: input.firstName?.trim() || undefined,
    lastName: input.lastName?.trim() || undefined,
    name: resolvedName,
    email: normalizePlatformAdminEmail(input.email),
    password: input.password,
    role: 'super_admin',
    gender: input.gender?.trim() || undefined,
    supervision: input.supervision?.trim() || undefined,
    companyName: input.companyName?.trim() || undefined,
    city: input.city?.trim() || undefined,
    state: input.state?.trim() || undefined,
    country: input.country?.trim() || undefined,
    pincode: input.pincode?.trim() || undefined,
    isActive: true,
    isOwner: false,
  }
}

export function updatePlatformAdminAccount(
  administrators: PlatformAdminAccount[],
  adminId: string,
  input: PlatformAdminInput,
): PlatformAdminAccount[] {
  const resolvedName =
    input.name.trim() ||
    [input.firstName?.trim(), input.lastName?.trim()].filter(Boolean).join(' ')
  return administrators.map(admin => admin.id === adminId
    ? {
      ...admin,
      firstName: input.firstName?.trim() || admin.firstName,
      lastName: input.lastName?.trim() || admin.lastName,
      name: resolvedName,
      email: normalizePlatformAdminEmail(input.email),
      password: input.password.trim() ? input.password : admin.password,
      gender: input.gender !== undefined ? input.gender.trim() || undefined : admin.gender,
      supervision: input.supervision !== undefined ? input.supervision.trim() || undefined : admin.supervision,
      companyName: input.companyName !== undefined ? input.companyName.trim() || undefined : admin.companyName,
      city: input.city !== undefined ? input.city.trim() || undefined : admin.city,
      state: input.state !== undefined ? input.state.trim() || undefined : admin.state,
      country: input.country !== undefined ? input.country.trim() || undefined : admin.country,
      pincode: input.pincode !== undefined ? input.pincode.trim() || undefined : admin.pincode,
    }
    : admin)
}

export function updatePlatformAdminStatus(
  administrators: PlatformAdminAccount[],
  adminId: string,
  isActive: boolean,
): PlatformAdminStatusUpdate {
  const target = administrators.find(admin => admin.id === adminId)
  if (!target) return { administrators, error: 'not_found' }
  if (!isActive && target.isOwner) return { administrators, error: 'owner_protected' }
  if (!isActive && target.isActive && administrators.filter(admin => admin.isActive).length <= 1) {
    return { administrators, error: 'last_active' }
  }
  return {
    administrators: administrators.map(admin => admin.id === adminId ? { ...admin, isActive } : admin),
  }
}

export function getPlatformSession(
  administrators: PlatformAdminAccount[] = INITIAL_PLATFORM_ADMINISTRATORS,
): PlatformAdmin | null {
  try {
    const serialized = sessionStorage.getItem(PLATFORM_SESSION_KEY)
    if (!serialized) return null
    const session = JSON.parse(serialized) as Partial<PlatformAdmin> | null
    if (!session || typeof session !== 'object' || 'password' in session) {
      clearPlatformSession()
      return null
    }
    if (administrators.length === 0) {
      if (
        typeof session.id === 'string' &&
        typeof session.name === 'string' &&
        typeof session.email === 'string' &&
        session.role === 'super_admin' &&
        session.isActive === true
      ) {
        return {
          id: session.id,
          name: session.name,
          email: normalizePlatformAdminEmail(session.email),
          role: 'super_admin',
          isActive: true,
          isOwner: Boolean(session.isOwner),
        }
      }
      clearPlatformSession()
      return null
    }
    const admin = administrators.find(candidate => candidate.id === session.id)
    const valid = admin?.isActive === true &&
      session.name === admin.name &&
      typeof session.email === 'string' &&
      normalizePlatformAdminEmail(session.email) === normalizePlatformAdminEmail(admin.email) &&
      session.role === admin.role &&
      session.isActive === admin.isActive &&
      session.isOwner === admin.isOwner
    if (!valid || !admin) {
      clearPlatformSession()
      return null
    }
    return toPlatformAdminIdentity(admin)
  } catch {
    clearPlatformSession()
    return null
  }
}

export function savePlatformSession(admin: PlatformAdmin): void {
  const identity: PlatformAdmin = {
    id: admin.id,
    name: admin.name,
    email: admin.email,
    role: admin.role,
    isActive: admin.isActive,
    isOwner: admin.isOwner,
  }
  sessionStorage.setItem(PLATFORM_SESSION_KEY, JSON.stringify(identity))
}

export function clearPlatformSession(): void {
  try {
    sessionStorage.removeItem(PLATFORM_SESSION_KEY)
  } catch {
    // Keep the application usable if browser storage is unavailable.
  }
}
