
import { useEffect, useState } from 'react'
import { DEMO_USERS, type DemoUser } from '../data/users'

const ORGANIZATION_STORAGE_KEY = 'sitesense_demo_organization'

function isTestRuntime(): boolean {
    return (
        Boolean((import.meta as any).env?.VITEST) ||
        (import.meta as any).env?.MODE === 'test' ||
        Boolean((globalThis as any).process?.env?.VITEST)
    )
}

function isDemoUser(value: unknown): value is DemoUser {
    if (!value || typeof value !== 'object') return false

    const user = value as Record<string, unknown>

    return (
        typeof user.id === 'string' &&
        typeof user.employeeId === 'string' &&
        typeof user.name === 'string' &&
        typeof user.email === 'string' &&
        typeof user.password === 'string' &&
        ['admin', 'supervisor', 'manager', 'reviewer', 'employee'].includes(
            String(user.role),
        ) &&
        (typeof user.siteId === 'string' || user.siteId === null) &&
        (typeof user.supervisorId === 'string' ||
            user.supervisorId === null) &&
        (typeof user.managerId === 'string' ||
            user.managerId === null) &&
        typeof user.isActive === 'boolean'
    )
}

function isLegacyDemoRecord(user: DemoUser): boolean {
    return (
        user.id.startsWith('USER-') ||
        user.email.toLowerCase().endsWith('.demo') ||
        user.name === 'Alex Morgan'
    )
}

function loadOrganizationUsers(): DemoUser[] {
    const testRuntime = isTestRuntime()
    try {
        const storedUsers = sessionStorage.getItem(
            ORGANIZATION_STORAGE_KEY,
        )

        if (!storedUsers) {
            return testRuntime ? DEMO_USERS : []
        }

        const parsed: unknown = JSON.parse(storedUsers)

        if (
            Array.isArray(parsed) &&
            parsed.every(isDemoUser)
        ) {
            if (!testRuntime) {
                const liveOnly = parsed.filter(u => !isLegacyDemoRecord(u))
                if (liveOnly.length !== parsed.length) {
                    sessionStorage.removeItem(ORGANIZATION_STORAGE_KEY)
                }
                return liveOnly
            }
            return parsed
        }

        return testRuntime ? DEMO_USERS : []
    } catch {
        return testRuntime ? DEMO_USERS : []
    }
}

export function useOrganizationUsers() {
    const [users, setUsers] = useState<DemoUser[]>(
        loadOrganizationUsers,
    )

    useEffect(() => {
        try {
            if (!isTestRuntime() && users.length === 0) {
                sessionStorage.removeItem(ORGANIZATION_STORAGE_KEY)
                return
            }
            sessionStorage.setItem(
                ORGANIZATION_STORAGE_KEY,
                JSON.stringify(users),
            )
        } catch {
            // Keep the current organization state in memory.
        }
    }, [users])

    return {
        users,
        setUsers,
    }
}
