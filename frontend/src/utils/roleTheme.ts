// Role theme colours mirroring the Sidebar theme (Sidebar.tsx):
//   admin / super_admin -> indigo -> violet -> purple
//   reviewer            -> orange -> amber
//   manager             -> blue
//   everyone else       -> emerald -> green (field, employee, supervisor, …)
// Used to colour dashboard cards and per-user charts consistently by role.
export type RoleTheme = {
    /** Solid avatar / chip background with white text (mirrors the Header avatar). */
    solidClass: string
    /** Soft tinted background with dark text (avatars, badges). */
    softClass: string
    /** Hex colour for chart bars/lines. */
    chartColor: string
    /** Sidebar-style gradient classes. */
    gradientClass: string
}

const THEMES: Record<string, RoleTheme> = {
    admin: {
        solidClass: 'bg-indigo-600 text-white',
        softClass: 'bg-indigo-100 text-indigo-700',
        chartColor: '#6366f1',
        gradientClass: 'bg-gradient-to-r from-indigo-500 via-violet-500 to-purple-500',
    },
    super_admin: {
        solidClass: 'bg-indigo-600 text-white',
        softClass: 'bg-indigo-100 text-indigo-700',
        chartColor: '#6366f1',
        gradientClass: 'bg-gradient-to-r from-indigo-500 via-violet-500 to-purple-500',
    },
    reviewer: {
        solidClass: 'bg-orange-500 text-white',
        softClass: 'bg-orange-100 text-orange-700',
        chartColor: '#f97316',
        gradientClass: 'bg-gradient-to-r from-orange-500 to-amber-600',
    },
    manager: {
        solidClass: 'bg-blue-600 text-white',
        softClass: 'bg-blue-100 text-blue-700',
        chartColor: '#2563eb',
        gradientClass: 'bg-gradient-to-r from-blue-600 to-blue-500',
    },
}

const DEFAULT_THEME: RoleTheme = {
    solidClass: 'bg-emerald-500 text-white',
    softClass: 'bg-emerald-100 text-emerald-700',
    chartColor: '#10b981',
    gradientClass: 'bg-gradient-to-r from-emerald-500 to-green-500',
}

export function getRoleTheme(role?: string | null): RoleTheme {
    const key = (role ?? '').trim().toLowerCase()
    return THEMES[key] ?? DEFAULT_THEME
}
