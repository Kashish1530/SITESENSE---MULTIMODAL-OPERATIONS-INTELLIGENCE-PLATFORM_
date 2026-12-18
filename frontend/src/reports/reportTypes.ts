import type {
    AdvancedReportFormat,
    AdvancedReportKind,
    AdvancedReportScope,
} from '../api/client'

export type { AdvancedReportFormat, AdvancedReportKind, AdvancedReportScope }

export type ReportTypeOption = {
    id: AdvancedReportKind
    label: string
    shortLabel: string
    description: string
    audience: string
    supportedFormats: AdvancedReportFormat[]
    defaultBadge?: string
}

export const REPORT_TYPE_OPTIONS: ReportTypeOption[] = [
    {
        id: 'comprehensive',
        label: 'Comprehensive Inspection & Compliance Report',
        shortLabel: 'Comprehensive',
        description:
            'Combined executive deliverable covering cover metadata, upload summary, policies & rules, AI detections, visual evidence, findings, corrective actions, conclusion, and audit trail.',
        audience: 'Executive & External Audit',
        supportedFormats: ['pdf', 'xlsx', 'json'],
        defaultBadge: 'Default',
    },
    {
        id: 'inspection',
        label: 'Inspection Report',
        shortLabel: 'Inspection',
        description:
            'Focused inspection record with site and operational zone details, inspector metadata, checklist answers, observations, uploaded media summary, linked findings, and review sign-off.',
        audience: 'Operations & Site Lead',
        supportedFormats: ['pdf', 'xlsx', 'json'],
    },
    {
        id: 'detection_evidence',
        label: 'Detection & Evidence Report',
        shortLabel: 'Detection & Evidence',
        description:
            'Technical CV audit containing detection IDs, classes, confidence scores, bounding boxes, original vs AI-annotated references, model versions, timestamps, and human verification.',
        audience: 'AI & Technical Auditing',
        supportedFormats: ['pdf', 'xlsx', 'json'],
    },
    {
        id: 'compliance_findings',
        label: 'Compliance & Findings Report',
        shortLabel: 'Compliance & Findings',
        description:
            'Safety compliance audit detailing policies/rules evaluated, PASS/FAIL/REVIEW distribution, confirmed violations, severity tiers, corrective actions, personnel, and closure status.',
        audience: 'Safety & Compliance',
        supportedFormats: ['pdf', 'xlsx', 'json'],
    },
    {
        id: 'storage_manifest',
        label: 'Data & Storage Manifest',
        shortLabel: 'Storage Manifest',
        description:
            'Credential-safe technical export listing inspection IDs, media IDs, original filenames, file types, MinIO/storage object keys, processing status, detection IDs, finding IDs, and timestamps.',
        audience: 'Engineering & Governance',
        supportedFormats: ['xlsx', 'json', 'pdf'],
    },
]

export type ReportFormatOption = {
    id: AdvancedReportFormat
    label: string
    extension: string
    description: string
}

export const REPORT_FORMAT_OPTIONS: ReportFormatOption[] = [
    {
        id: 'pdf',
        label: 'PDF Document',
        extension: '.pdf',
        description: 'Branded multi-page printable report with cover header, tables, charts, page numbering, and embedded evidence images.',
    },
    {
        id: 'xlsx',
        label: 'Excel Workbook (.xlsx)',
        extension: '.xlsx',
        description: 'Multi-worksheet spreadsheet with frozen headers, auto-filters, and preserved record IDs.',
    },
    {
        id: 'json',
        label: 'Structured JSON',
        extension: '.json',
        description: 'Machine-readable canonical schema preserving IDs, relationships, timestamps, and typed fields.',
    },
]

export type ReportScopeOption = {
    id: AdvancedReportScope
    label: string
    description: string
    adminOnly?: boolean
}

export const REPORT_SCOPE_OPTIONS: ReportScopeOption[] = [
    {
        id: 'inspection',
        label: 'Selected Inspection',
        description: 'Generate a report for one specific inspection and its linked evidence, findings, and detections.',
    },
    {
        id: 'current_upload',
        label: 'Current Upload Session',
        description: 'Focus on the latest active upload batch or most recent field submission in scope.',
    },
    {
        id: 'filtered_recent',
        label: 'All Filtered Recent Uploads',
        description: 'Aggregate recent uploads matching your active filters (up to 25 recent inspection sessions).',
    },
    {
        id: 'site',
        label: 'Site Aggregation',
        description: 'Site-level safety performance, violation trends, zone repeats, and corrective-action closure rate.',
    },
    {
        id: 'company',
        label: 'Company Aggregation',
        description: 'Organization-wide cross-site aggregation across all authorized company sites (Admin only).',
        adminOnly: true,
    },
]

export type ReportFilterState = {
    companyId: string
    siteId: string
    zone: string
    fromDate: string
    toDate: string
    inspectionId: string
    severity: string
    category: string
    complianceStatus: string
    ticketStatus: string
    userId: string
    searchQuery: string
}

export type BackendReportHistoryItem = {
    id: string
    status: string
    format: string
    report_kind?: string
    scope?: string | null
    reporting_period?: string | null
    inspections_count?: number | null
    job_id?: string | null
    file_name?: string
    file_path: string
    file_size_bytes: number
    site_id?: string | null
    site_name?: string | null
    company_name?: string | null
    inspection_id?: string | null
    period?: string | null
    summary?: string | null
    generated_by?: string | null
    generated_by_name?: string | null
    created_at?: string | null
    evidence?: Record<string, any> | null
    metrics?: Record<string, any> | null
}
