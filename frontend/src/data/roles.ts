export type UserRole = 'admin' | 'supervisor' | 'manager' | 'reviewer' | 'employee'
export type DemoRole = UserRole

export type RoleConfig = {
    id: UserRole
    name: string
    title: string
    initials: string
    description: string
    navigation: string[]
}

export const ROLE_CONFIGS: RoleConfig[] = [
    {
        id: 'admin',
        name: 'Admin',
        title: 'Administrator',
        initials: 'AD',
        description: 'Organization-wide access and management.',
        navigation: [
            'Overview',
            'Team',
            'Sites & Zones',
            'Policies & Knowledge',
            'Inspections',
            'Upload',
            'Review Queue',
            'Intelligence Chat',
            'Audit Logs',
            'Report Viewer',
            'Agent Trace',
            'Settings',
        ],
    },
    {
        id: 'supervisor',
        name: 'Supervisor',
        title: 'Supervisor',
        initials: 'SV',
        description: 'Oversee assigned sites, managers and teams.',
        navigation: [
            'Overview',
            'Team',
            'Inspections',
            'Upload',
            'Policies & Knowledge',
            'Review Queue',
            'Intelligence Chat',
            'Report Viewer',
            'Agent Trace',
            'Sites & Zones',
        ],
    },
    {
        id: 'manager',
        name: 'Manager',
        title: 'Manager',
        initials: 'MG',
        description: 'Manage assigned employees and operations.',
        navigation: [
            'Overview',
            'Team',
            'Inspections',
            'Upload',
            'Policies & Knowledge',
            'Review Queue',
            'Intelligence Chat',
            'Report Viewer',
            'Agent Trace',
        ],
    },
    {
        id: 'reviewer',
        name: 'Reviewer',
        title: 'Compliance Reviewer',
        initials: 'RV',
        description: 'Verify flagged findings, low-confidence detections, and inspection submissions.',
        navigation: [
            'Review Queue',
            'Detections Review',
            'Document Review',
            'My Reviews',
            'Review History',
            'Inspections',
            'Policies & Knowledge',
            'Intelligence Chat',
            'Report Viewer',
            'Agent Trace',
            'Help & Support',
        ],
    },
    {
        id: 'employee',
        name: 'Field Supervisor',
        title: 'Field Supervisor',
        initials: 'FS',
        description: 'Capture site data, upload inspections and track processing status.',
        navigation: [
            'My Dashboard',
            'My Tasks',
            'Inspections',
            'Upload',
            'My History',
            'Policies & Knowledge',
            'Intelligence Chat',
            'Help & Support',
        ],
    },
]

export function getRoleConfig(role: UserRole): RoleConfig {
    return ROLE_CONFIGS.find((item) => item.id === role) ?? ROLE_CONFIGS[0]
}

export const DEMO_ROLES = ROLE_CONFIGS
