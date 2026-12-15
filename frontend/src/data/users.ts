
import type { DemoRole } from './roles'

export type DemoSite = {
    id: string
    name: string
    region: string
    type?: string
    location?: string
    active?: boolean
    companyId?: string | null
    companyName?: string | null
    userId?: string | null
    supervisorName?: string | null
}

export type SiteRecord = DemoSite
export type UserRecord = DemoUser

export type UserAddress = {
    city?: string
    state?: string
    country?: string
    pincode?: string
}

export type DemoUser = {
    id: string
    employeeId: string
    serialNo?: number | null
    firstName?: string | null
    lastName?: string | null
    name: string
    email: string
    password: string
    role: DemoRole
    supervision?: string | null
    companyId?: string | null
    companyName?: string | null
    siteId: string | null
    siteIds?: string[]
    siteNames?: string[]
    supervisorId: string | null
    managerId: string | null
    gender?: string | null
    address?: UserAddress | null
    isActive: boolean
    createdAt?: string | null
    updatedAt?: string | null
    lastLoginAt?: string | null
    emailDeliveryStatus?: 'sent' | 'failed' | 'skipped' | null
    emailDeliveryRecipient?: string | null
    emailDeliveryError?: string | null
}

export const DEMO_SITES: DemoSite[] = [
    {
        id: 'SITE-001',
        name: 'North Warehouse',
        region: 'North Region',
    },
    {
        id: 'SITE-002',
        name: 'South Warehouse',
        region: 'South Region',
    },
    {
        id: 'SITE-003',
        name: 'Central Distribution Centre',
        region: 'Central Region',
    },
]

export const DATABASE_USERS: DemoUser[] = [
    {
        id: '54361c29-10d9-4f26-a7e1-503ba89f0c49',
        employeeId: 'ADM-001',
        name: 'Admin User',
        email: 'admin@sitesense.io',
        password: 'SiteSense@2026',
        role: 'admin',
        siteId: null,
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: 'fd52f202-36ac-4c06-8690-0c8040e88f2c',
        employeeId: 'MGR-001',
        name: 'Operations Manager',
        email: 'manager@sitesense.io',
        password: 'SiteSense@2026',
        role: 'manager',
        siteId: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        supervisorId: 'e699200e-8730-4531-b5c9-e2f8f45db05b',
        managerId: null,
        isActive: true,
    },
    {
        id: 'e699200e-8730-4531-b5c9-e2f8f45db05b',
        employeeId: 'SUP-001',
        name: 'Compliance Reviewer 1',
        email: 'reviewer1@sitesense.io',
        password: 'SiteSense@2026',
        role: 'reviewer',
        siteId: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: '9aaa6833-f612-4c50-a181-e6a5801c1037',
        employeeId: 'EMP-001',
        name: 'Field Supervisor 1',
        email: 'field1@sitesense.io',
        password: 'SiteSense@2026',
        role: 'employee',
        siteId: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        supervisorId: 'e699200e-8730-4531-b5c9-e2f8f45db05b',
        managerId: 'fd52f202-36ac-4c06-8690-0c8040e88f2c',
        isActive: true,
    },
]

export const DEMO_USERS: DemoUser[] = [
    // ADMIN
    {
        id: 'USER-001',
        employeeId: 'ADM-001',
        name: 'Alex Morgan',
        email: 'admin@sitesense.demo',
        password: 'SiteDemo#ADM001',
        role: 'admin',
        siteId: null,
        supervisorId: null,
        managerId: null,
        isActive: true,
    },

    // SUPERVISORS
    {
        id: 'USER-002',
        employeeId: 'SUP-001',
        name: 'Sarah Mitchell',
        email: 'sarah.mitchell@sitesense.demo',
        password: 'SiteDemo#SUP001',
        role: 'supervisor',
        siteId: 'SITE-001',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: 'USER-003',
        employeeId: 'SUP-002',
        name: 'Daniel Carter',
        email: 'daniel.carter@sitesense.demo',
        password: 'SiteDemo#SUP002',
        role: 'supervisor',
        siteId: 'SITE-002',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: 'USER-004',
        employeeId: 'SUP-003',
        name: 'Olivia Bennett',
        email: 'olivia.bennett@sitesense.demo',
        password: 'SiteDemo#SUP003',
        role: 'supervisor',
        siteId: 'SITE-003',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },

    // MANAGERS — SUPERVISOR 1
    {
        id: 'USER-005',
        employeeId: 'MGR-001',
        name: 'James Wilson',
        email: 'james.wilson@sitesense.demo',
        password: 'SiteDemo#MGR001',
        role: 'manager',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: null,
        isActive: true,
    },
    {
        id: 'USER-006',
        employeeId: 'MGR-002',
        name: 'Emily Davis',
        email: 'emily.davis@sitesense.demo',
        password: 'SiteDemo#MGR002',
        role: 'manager',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: null,
        isActive: true,
    },

    // MANAGERS — SUPERVISOR 2
    {
        id: 'USER-007',
        employeeId: 'MGR-003',
        name: 'Michael Brown',
        email: 'michael.brown@sitesense.demo',
        password: 'SiteDemo#MGR003',
        role: 'manager',
        siteId: 'SITE-002',
        supervisorId: 'USER-003',
        managerId: null,
        isActive: true,
    },
    {
        id: 'USER-008',
        employeeId: 'MGR-004',
        name: 'Sophia Taylor',
        email: 'sophia.taylor@sitesense.demo',
        password: 'SiteDemo#MGR004',
        role: 'manager',
        siteId: 'SITE-002',
        supervisorId: 'USER-003',
        managerId: null,
        isActive: true,
    },

    // MANAGERS — SUPERVISOR 3
    {
        id: 'USER-009',
        employeeId: 'MGR-005',
        name: 'William Anderson',
        email: 'william.anderson@sitesense.demo',
        password: 'SiteDemo#MGR005',
        role: 'manager',
        siteId: 'SITE-003',
        supervisorId: 'USER-004',
        managerId: null,
        isActive: true,
    },
    {
        id: 'USER-010',
        employeeId: 'MGR-006',
        name: 'Ava Thomas',
        email: 'ava.thomas@sitesense.demo',
        password: 'SiteDemo#MGR006',
        role: 'manager',
        siteId: 'SITE-003',
        supervisorId: 'USER-004',
        managerId: null,
        isActive: true,
    },

    // EMPLOYEES — MANAGER 1
    {
        id: 'USER-011',
        employeeId: 'EMP-001',
        name: 'Noah Martin',
        email: 'noah.martin@sitesense.demo',
        password: 'SiteDemo#EMP001',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: 'USER-005',
        isActive: true,
    },
    {
        id: 'USER-012',
        employeeId: 'EMP-002',
        name: 'Isabella Lee',
        email: 'isabella.lee@sitesense.demo',
        password: 'SiteDemo#EMP002',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: 'USER-005',
        isActive: true,
    },
    {
        id: 'USER-013',
        employeeId: 'EMP-003',
        name: 'Ethan Clark',
        email: 'ethan.clark@sitesense.demo',
        password: 'SiteDemo#EMP003',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: 'USER-005',
        isActive: true,
    },

    // EMPLOYEES — MANAGER 2
    {
        id: 'USER-014',
        employeeId: 'EMP-004',
        name: 'Mia Rodriguez',
        email: 'mia.rodriguez@sitesense.demo',
        password: 'SiteDemo#EMP004',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: 'USER-006',
        isActive: true,
    },
    {
        id: 'USER-015',
        employeeId: 'EMP-005',
        name: 'Lucas Lewis',
        email: 'lucas.lewis@sitesense.demo',
        password: 'SiteDemo#EMP005',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: 'USER-002',
        managerId: 'USER-006',
        isActive: true,
    },

    // EMPLOYEES — MANAGER 3
    {
        id: 'USER-016',
        employeeId: 'EMP-006',
        name: 'Charlotte Walker',
        email: 'charlotte.walker@sitesense.demo',
        password: 'SiteDemo#EMP006',
        role: 'employee',
        siteId: 'SITE-002',
        supervisorId: 'USER-003',
        managerId: 'USER-007',
        isActive: true,
    },
    {
        id: 'USER-017',
        employeeId: 'EMP-007',
        name: 'Benjamin Hall',
        email: 'benjamin.hall@sitesense.demo',
        password: 'SiteDemo#EMP007',
        role: 'employee',
        siteId: 'SITE-002',
        supervisorId: 'USER-003',
        managerId: 'USER-007',
        isActive: true,
    },

    // EMPLOYEES — MANAGER 4
    {
        id: 'USER-018',
        employeeId: 'EMP-008',
        name: 'Amelia Young',
        email: 'amelia.young@sitesense.demo',
        password: 'SiteDemo#EMP008',
        role: 'employee',
        siteId: 'SITE-002',
        supervisorId: 'USER-003',
        managerId: 'USER-008',
        isActive: true,
    },

    // EMPLOYEES — MANAGER 5
    {
        id: 'USER-019',
        employeeId: 'EMP-009',
        name: 'Henry Allen',
        email: 'henry.allen@sitesense.demo',
        password: 'SiteDemo#EMP009',
        role: 'employee',
        siteId: 'SITE-003',
        supervisorId: 'USER-004',
        managerId: 'USER-009',
        isActive: true,
    },

    // EMPLOYEES — MANAGER 6
    {
        id: 'USER-020',
        employeeId: 'EMP-010',
        name: 'Harper King',
        email: 'harper.king@sitesense.demo',
        password: 'SiteDemo#EMP010',
        role: 'employee',
        siteId: 'SITE-003',
        supervisorId: 'USER-004',
        managerId: 'USER-010',
        isActive: true,
    },

    // LIVE BACKEND & DATABASE ROLES
    {
        id: '54361c29-10d9-4f26-a7e1-503ba89f0c49',
        employeeId: 'ADM-000',
        name: 'Admin User',
        email: 'admin@sitesense.io',
        password: 'SiteSense@2026',
        role: 'admin',
        siteId: null,
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: 'fd52f202-36ac-4c06-8690-0c8040e88f2c',
        employeeId: 'MGR-000',
        name: 'Operations Manager',
        email: 'manager@sitesense.io',
        password: 'SiteSense@2026',
        role: 'manager',
        siteId: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: 'e699200e-8730-4531-b5c9-e2f8f45db05b',
        employeeId: 'SUP-000',
        name: 'Compliance Reviewer 1',
        email: 'reviewer1@sitesense.io',
        password: 'SiteSense@2026',
        role: 'reviewer',
        siteId: 'SITE-001',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
    {
        id: '9aaa6833-f612-4c50-a181-e6a5801c1037',
        employeeId: 'EMP-000',
        name: 'Field Supervisor 1',
        email: 'field1@sitesense.io',
        password: 'SiteSense@2026',
        role: 'employee',
        siteId: 'SITE-001',
        supervisorId: null,
        managerId: null,
        isActive: true,
    },
]

export function findDemoUser(identifier: string): DemoUser | undefined {
    const normalized = identifier.trim().toLowerCase()

    return DEMO_USERS.find(
        (user) =>
            user.email.toLowerCase() === normalized ||
            user.employeeId.toLowerCase() === normalized,
    )
}

export function getDemoSite(siteId: string | null): DemoSite | undefined {
    if (!siteId) return undefined

    return DEMO_SITES.find((site) => site.id === siteId)
}

/**
 * Site IDs a user is assigned to. An explicitly provided `siteIds`
 * array is authoritative (including an empty array); only when it is
 * null/undefined does the legacy single `siteId` apply. IDs are
 * trimmed, empty values dropped, and duplicates removed without
 * inventing assignments.
 */
export function getPermittedSiteIds(
    user: Pick<DemoUser, 'siteId' | 'siteIds'> | null | undefined,
): string[] {
    const rawIds = Array.isArray(user?.siteIds)
        ? user.siteIds
        : user?.siteId
          ? [user.siteId]
          : []
    const seen = new Set<string>()
    const permitted: string[] = []
    for (const rawId of rawIds) {
        const id = typeof rawId === 'string' ? rawId.trim() : ''
        if (!id || seen.has(id)) continue
        seen.add(id)
        permitted.push(id)
    }
    return permitted
}

export function getDirectReports(userId: string, users: DemoUser[] = DEMO_USERS): DemoUser[] {
    const list = users && users.length > 0 ? users : DEMO_USERS
    return list.filter(
        (user) =>
            user.supervisorId === userId ||
            user.managerId === userId,
    )
}
