import { DEMO_SITES, type DemoUser } from '../data/users'
import { INSPECTION_TEMPLATES } from '../data/inspectionData'
import type {
    CorrectiveAction,
    InspectionEvidence,
    InspectionFinding,
    InspectionRecord,
} from '../inspections/types'

type ReportDateFields = {
    createdAt?: string
    scheduledAt?: string
    submittedAt?: string
}

export type ReportInspection = InspectionRecord & ReportDateFields

export type InspectionReportData = {
    inspection: ReportInspection
    siteName: string
    templateName: string
    assignedUserName: string
    assignedByUserName: string
    reviewerName: string
    findings: InspectionFinding[]
    evidence: InspectionEvidence[]
    correctiveActions: CorrectiveAction[]
}

function getUserName(users: DemoUser[], userId?: string): string {
    if (!userId) return 'Not recorded'
    return users.find(user => user.id === userId)?.name ?? 'Unknown user'
}

export function getVisibleReportInspections(
    currentUser: DemoUser,
    users: DemoUser[],
    inspections: InspectionRecord[],
): ReportInspection[] {
    if (!currentUser) return []
    const reportableInspections = inspections.filter(inspection => {
        const summary = `${inspection.title || ''} ${inspection.description || ''}`.trim()
        return !/^chat session(?:\s|$)/i.test(summary)
    })
    if (currentUser.role === 'admin') {
        return reportableInspections
    }

    if (currentUser.role === 'supervisor') {
        return reportableInspections.filter(
            inspection => inspection.siteId === currentUser.siteId,
        )
    }

    if (currentUser.role === 'manager') {
        const teamIds = users
            .filter(user => user.managerId === currentUser.id)
            .map(user => user.id)

        return reportableInspections.filter(
            inspection =>
                teamIds.includes(inspection.assignedToUserId) ||
                inspection.assignedToUserId === currentUser.id,
        )
    }

    return []
}

export function buildInspectionReport(
    inspection: ReportInspection,
    users: DemoUser[],
    findings: InspectionFinding[],
    evidence: InspectionEvidence[],
    correctiveActions: CorrectiveAction[],
): InspectionReportData {
    const linkedFindings = findings.filter(
        finding =>
            finding.inspectionId === inspection.id ||
            inspection.findingIds.includes(finding.id),
    )

    const findingIds = new Set(linkedFindings.map(finding => finding.id))

    const linkedEvidence = evidence.filter(
        item =>
            item.inspectionId === inspection.id ||
            inspection.evidenceIds.includes(item.id),
    )

    const linkedActions = correctiveActions.filter(
        action =>
            action.inspectionId === inspection.id ||
            findingIds.has(action.findingId),
    )

    const site = DEMO_SITES.find(item => item.id === inspection.siteId)
    const template = INSPECTION_TEMPLATES.find(
        item => item.id === inspection.templateId,
    )

    return {
        inspection,
        siteName: site?.name ?? 'Unknown site',
        templateName: template?.name ?? 'Template unavailable',
        assignedUserName: getUserName(users, inspection.assignedToUserId),
        assignedByUserName: getUserName(users, inspection.assignedByUserId),
        reviewerName: getUserName(users, inspection.reviewerUserId),
        findings: linkedFindings,
        evidence: linkedEvidence,
        correctiveActions: linkedActions,
    }
}

export function getReportCompletionLabel(
    inspection: ReportInspection,
): string {
    if (inspection.status !== 'Completed') {
        return 'Draft - inspection not completed'
    }

    if (inspection.reviewStatus === 'Approved') {
        return 'Completed and approved'
    }

    if (inspection.reviewStatus === 'Changes Requested') {
        return 'Completed - changes requested'
    }

    if (inspection.reviewStatus === 'Under Review') {
        return 'Completed - under review'
    }

    if (inspection.reviewStatus === 'Pending') {
        return 'Completed - awaiting review'
    }

    return 'Completed - approval not recorded'
}

export function sanitizeManifestStorageKey(rawPath?: string | null, fallbackName?: string): string {
    if (!rawPath) return fallbackName ? `unavailable (${fallbackName})` : 'Unavailable'
    let cleaned = String(rawPath).trim().replace(/\\/g, '/')
    cleaned = cleaned.replace(/^https?:\/\/[^/]+\//i, '')
    cleaned = cleaned.split('?')[0].split('#')[0]
    cleaned = cleaned.replace(/^[a-zA-Z]:\//, '')
    for (const marker of ['media_storage/', 'storage/', 'uploads/']) {
        const idx = cleaned.indexOf(marker)
        if (idx >= 0) {
            cleaned = cleaned.slice(idx + marker.length)
            break
        }
    }
    return cleaned.replace(/^\/+/, '') || fallbackName || 'storage-object'
}

export function filterScopedInspections(
    visibleInspections: ReportInspection[],
    users: DemoUser[],
    filters: {
        siteId?: string
        zone?: string
        fromDate?: string
        toDate?: string
        userId?: string
        searchQuery?: string
    },
): ReportInspection[] {
    const q = (filters.searchQuery || '').trim().toLowerCase()
    const zoneQ = (filters.zone || '').trim().toLowerCase()
    const fromMs = filters.fromDate ? Date.parse(`${filters.fromDate}T00:00:00Z`) : Number.NaN
    const toMs = filters.toDate ? Date.parse(`${filters.toDate}T23:59:59Z`) : Number.NaN

    const matchedUserIds = new Set<string>()
    if (q) {
        for (const u of users) {
            if (
                u.id.toLowerCase().includes(q) ||
                u.name.toLowerCase().includes(q) ||
                u.email.toLowerCase().includes(q)
            ) {
                matchedUserIds.add(u.id.toLowerCase())
            }
        }
    }

    return visibleInspections.filter(item => {
        if (filters.siteId && item.siteId !== filters.siteId) return false
        if (zoneQ && (item.zone || '').toLowerCase() !== zoneQ) return false
        if (filters.userId) {
            const uidLow = filters.userId.trim().toLowerCase()
            const itemUsers = [
                item.assignedToUserId,
                item.assignedByUserId,
                item.createdByUserId,
                item.reviewerUserId,
            ]
                .filter(Boolean)
                .map(x => String(x).toLowerCase())
            if (!itemUsers.includes(uidLow)) return false
        }
        const dateStr = item.submittedAt || item.createdAt || item.completedAt || item.dueDate
        if (dateStr && (!Number.isNaN(fromMs) || !Number.isNaN(toMs))) {
            const ts = Date.parse(dateStr)
            if (!Number.isNaN(ts)) {
                if (!Number.isNaN(fromMs) && ts < fromMs) return false
                if (!Number.isNaN(toMs) && ts > toMs) return false
            }
        }
        if (q) {
            const directMatch =
                item.title.toLowerCase().includes(q) ||
                item.id.toLowerCase().includes(q) ||
                (item.zone || '').toLowerCase().includes(q)
            if (directMatch) return true
            const candidateUserIds = [
                item.assignedToUserId,
                item.assignedByUserId,
                item.createdByUserId,
                item.reviewerUserId,
            ]
                .filter(Boolean)
                .map(val => String(val).toLowerCase())
            if (!candidateUserIds.some(uid => uid.includes(q) || matchedUserIds.has(uid))) {
                return false
            }
        }
        return true
    })
}

export type ClientAggregatedPerformance = {
    totalInspections: number
    totalDetections: number
    totalFindings: number
    confirmedViolations: number
    reviewFindings: number
    passedFindings: number
    openCorrectiveActions: number
    closedCorrectiveActions: number
    closureRatePct: number
    complianceDistribution: Array<{ label: string; value: number; color: string }>
    severityDistribution: Array<{ id: string; label: string; value: number; color: string }>
    topCategories: Array<{ id: string; label: string; value: number; color: string }>
    zoneRepeats: Array<{ id: string; label: string; value: number; color: string }>
    trendPoints: Array<{ id: string; label: string; inspections: number; violations: number; passed: number }>
}

export function buildLocalAggregatedPerformance(
    inspections: ReportInspection[],
    findings: InspectionFinding[],
    correctiveActions: CorrectiveAction[],
    detectionsCount = 0,
): ClientAggregatedPerformance {
    const inspIds = new Set(inspections.map(i => i.id))
    const scopedFindings = findings.filter(f => inspIds.has(f.inspectionId))
    const findingIds = new Set(scopedFindings.map(f => f.id))
    const scopedActions = correctiveActions.filter(
        a => inspIds.has(a.inspectionId) || findingIds.has(a.findingId),
    )

    let passedFindings = 0
    let failedFindings = 0
    let reviewFindings = 0

    for (const f of scopedFindings) {
        const rs = String(f.ruleStatus || f.status || '').toLowerCase()
        if (rs === 'pass' || rs === 'passed' || rs === 'resolved' || rs === 'verified') {
            passedFindings += 1
        } else if (rs === 'fail' || rs === 'failed' || rs === 'open' || rs === 'action required') {
            failedFindings += 1
        } else {
            reviewFindings += 1
        }
    }

    const openActions = scopedActions.filter(a => a.status !== 'Completed').length
    const closedActions = scopedActions.filter(a => a.status === 'Completed').length
    const closureRatePct = scopedActions.length > 0 ? Math.round((closedActions / scopedActions.length) * 1000) / 10 : 0

    const sevPalette: Record<string, string> = {
        Critical: '#ef4444',
        High: '#f97316',
        Medium: '#eab308',
        Low: '#3b82f6',
    }
    const sevMap = new Map<string, number>([
        ['Critical', 0],
        ['High', 0],
        ['Medium', 0],
        ['Low', 0],
    ])
    const catMap = new Map<string, number>()
    const zoneMap = new Map<string, number>()

    for (const f of scopedFindings) {
        sevMap.set(f.severity, (sevMap.get(f.severity) ?? 0) + 1)
        const cat = f.ruleName || f.title || 'Compliance Check'
        catMap.set(cat, (catMap.get(cat) ?? 0) + 1)
        const insp = inspections.find(i => i.id === f.inspectionId)
        const z = insp?.zone || f.location || 'Unspecified Zone'
        zoneMap.set(z, (zoneMap.get(z) ?? 0) + 1)
    }

    const dayMap = new Map<string, { inspections: number; violations: number; passed: number }>()
    for (const insp of inspections) {
        const raw = (insp.completedAt || insp.submittedAt || insp.createdAt || '').slice(0, 10) || 'Recent'
        const prev = dayMap.get(raw) ?? { inspections: 0, violations: 0, passed: 0 }
        prev.inspections += 1
        dayMap.set(raw, prev)
    }
    for (const f of scopedFindings) {
        const insp = inspections.find(i => i.id === f.inspectionId)
        const raw = (f.createdAt || insp?.createdAt || '').slice(0, 10) || 'Recent'
        const prev = dayMap.get(raw) ?? { inspections: 0, violations: 0, passed: 0 }
        const rs = String(f.ruleStatus || f.status || '').toLowerCase()
        if (rs === 'pass' || rs === 'passed' || rs === 'verified' || rs === 'resolved') {
            prev.passed += 1
        } else {
            prev.violations += 1
        }
        dayMap.set(raw, prev)
    }

    return {
        totalInspections: inspections.length,
        totalDetections: detectionsCount,
        totalFindings: scopedFindings.length,
        confirmedViolations: failedFindings,
        reviewFindings,
        passedFindings,
        openCorrectiveActions: openActions,
        closedCorrectiveActions: closedActions,
        closureRatePct,
        complianceDistribution: [
            { label: 'PASS', value: passedFindings, color: '#16a34a' },
            { label: 'FAIL', value: failedFindings, color: '#dc2626' },
            { label: 'REVIEW', value: reviewFindings, color: '#d97706' },
        ],
        severityDistribution: Array.from(sevMap.entries())
            .filter(([, v]) => v > 0)
            .map(([label, value]) => ({ id: label, label, value, color: sevPalette[label] })),
        topCategories: Array.from(catMap.entries())
            .sort((a, b) => b[1] - a[1])
            .slice(0, 6)
            .map(([label, value]) => ({ id: label, label, value, color: '#dc2626' })),
        zoneRepeats: Array.from(zoneMap.entries())
            .sort((a, b) => b[1] - a[1])
            .slice(0, 6)
            .map(([label, value]) => ({ id: label, label, value, color: '#0ea5e9' })),
        trendPoints: Array.from(dayMap.entries())
            .sort((a, b) => a[0].localeCompare(b[0]))
            .map(([label, vals]) => ({ id: label, label, ...vals })),
    }
}
