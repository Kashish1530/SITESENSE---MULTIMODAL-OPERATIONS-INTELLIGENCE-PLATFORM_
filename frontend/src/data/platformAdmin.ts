export type PlatformAdmin = {
  id: string
  name: string
  email: string
  role: 'super_admin'
  isActive: boolean
  isOwner: boolean
}

export type PlatformAdminAccount = PlatformAdmin & { password: string }

export type PlatformAdminInput = {
  name: string
  email: string
  password: string
}

export type PlatformAdminInputErrors = Partial<Record<keyof PlatformAdminInput, string>>

export type PlatformAdminStatusUpdate = {
  administrators: PlatformAdminAccount[]
  error?: 'not_found' | 'owner_protected' | 'last_active'
}

// Demo-only identity and credential. This is not production authentication.
export const PLATFORM_ADMIN: PlatformAdmin = {
  id: 'PLATFORM-ADMIN-001',
  name: 'Morgan Ellis',
  email: 'platform-admin@sitesense.demo',
  role: 'super_admin',
  isActive: true,
  isOwner: true,
}

export const PLATFORM_DEMO_PASSWORD = 'PlatformDemo@2026'

export const INITIAL_PLATFORM_ADMINISTRATORS: PlatformAdminAccount[] = [
  { ...PLATFORM_ADMIN, password: PLATFORM_DEMO_PASSWORD },
]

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
  if (!input.name.trim()) errors.name = 'Administrator name is required.'
  const email = normalizePlatformAdminEmail(input.email)
  if (!email) errors.email = 'Email is required.'
  else if (!EMAIL_PATTERN.test(email)) errors.email = 'Enter a valid email address.'
  else if (!isPlatformAdminEmailUnique(email, administrators, editingId)) errors.email = 'A platform administrator with this email already exists.'
  if (!editingId && !input.password.trim()) errors.password = 'Demo password is required.'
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
  return {
    id: generatePlatformAdminId(administrators),
    name: input.name.trim(),
    email: normalizePlatformAdminEmail(input.email),
    password: input.password,
    role: 'super_admin',
    isActive: true,
    isOwner: false,
  }
}

export function updatePlatformAdminAccount(
  administrators: PlatformAdminAccount[],
  adminId: string,
  input: PlatformAdminInput,
): PlatformAdminAccount[] {
  return administrators.map(admin => admin.id === adminId
    ? {
      ...admin,
      name: input.name.trim(),
      email: normalizePlatformAdminEmail(input.email),
      password: input.password.trim() ? input.password : admin.password,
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

export function restorePersistedPlatformSession(): PlatformAdmin | null {
  try {
    const serialized = sessionStorage.getItem(PLATFORM_SESSION_KEY)
    if (!serialized) return null
    const session = JSON.parse(serialized) as Partial<PlatformAdmin> | null
    if (
      !session ||
      typeof session !== 'object' ||
      'password' in session ||
      !session.id ||
      !session.email ||
      !session.name ||
      session.role !== 'super_admin' ||
      session.isActive !== true
    ) {
      return null
    }
    return {
      id: String(session.id),
      name: String(session.name),
      email: normalizePlatformAdminEmail(String(session.email)),
      role: 'super_admin',
      isActive: true,
      isOwner: Boolean(session.isOwner),
    }
  } catch {
    return null
  }
}

export function clearPlatformSession(): void {
  try {
    sessionStorage.removeItem(PLATFORM_SESSION_KEY)
  } catch {
    // Keep the application usable if browser storage is unavailable.
  }
}
