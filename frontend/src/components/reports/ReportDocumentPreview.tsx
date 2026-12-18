import { useState } from 'react'
import {
    Building2,
    CheckCircle2,
    ChevronDown,
    ChevronRight,
    Clock,
    FileText,
    ImageOff,
    ShieldAlert,
} from 'lucide-react'
import { INSPECTION_TEMPLATES } from '../../data/inspectionData'
import { formatStandardDateTime } from '../../data/platformSettings'
import type {
    ChecklistAnswer,
    CorrectiveAction,
    InspectionEvidence,
    InspectionFinding,
} from '../../inspections/types'
import type { AdvancedReportKind, AdvancedReportScope } from '../../reports/reportTypes'
import {
    getReportCompletionLabel,
    sanitizeManifestStorageKey,
    type InspectionReportData,
} from '../../reports/reportUtils'
import BarChart from '../analytics/BarChart'
import PieChart from '../analytics/PieChart'

type BackendSectionItem = Record<string, any>

type Props = {
    reportKind: AdvancedReportKind
    dataScope: AdvancedReportScope
    report: InspectionReportData | null
    backendPayload?: Record<string, any> | null
    liveDetail?: any | null
    companyName: string
    siteLabel: string
    dateRangeLabel: string
    generatorName: string
    detailPage: number
    detailPageSize: number
    onDetailPageChange: (nextPage: number) => void
    onOpenDetectionsTab: () => void
}

function formatDate(value?: string) {
    return formatStandardDateTime(value, 'Not recorded')
}

function Section({
    title,
    children,
}: {
    title: string
    children: React.ReactNode
}) {
    return (
        <section className="rounded-xl border border-slate-200 bg-white">
            <div className="border-b border-slate-100 px-5 py-4">
                <h2 className="font-semibold text-slate-900">{title}</h2>
            </div>
            <div className="p-5">{children}</div>
        </section>
    )
}

function severityPillClass(severity?: string): string {
    const low = String(severity || '').toLowerCase()
    if (low === 'critical') return 'bg-red-100 text-red-800 border-red-200'
    if (low === 'high') return 'bg-orange-100 text-orange-800 border-orange-200'
    if (low === 'low') return 'bg-blue-100 text-blue-800 border-blue-200'
    return 'bg-amber-100 text-amber-800 border-amber-200'
}

function compliancePillClass(status?: string): string {
    const low = String(status || '').toLowerCase()
    if (low === 'pass' || low === 'passed' || low === 'resolved' || low === 'verified') {
        return 'bg-emerald-100 text-emerald-800 border-emerald-200'
    }
    if (low === 'fail' || low === 'failed' || low === 'open' || low === 'action required') {
        return 'bg-red-100 text-red-800 border-red-200'
    }
    return 'bg-amber-100 text-amber-800 border-amber-200'
}

export default function ReportDocumentPreview({
    reportKind,
    dataScope,
    report,
    backendPayload,
    liveDetail,
    companyName,
    siteLabel,
    dateRangeLabel,
    generatorName,
    detailPage,
    detailPageSize,
    onDetailPageChange,
    onOpenDetectionsTab,
}: Props) {
    const [expandedSites, setExpandedSites] = useState<Record<string, boolean>>({})

    const toggleSite = (siteId: string) =>
        setExpandedSites(prev => ({ ...prev, [siteId]: !(prev[siteId] ?? true) }))

    const isMultiScope = dataScope !== 'inspection'
    const template = report
        ? INSPECTION_TEMPLATES.find(item => item.id === report.inspection.templateId)
        : undefined
    const completionLabel = report ? getReportCompletionLabel(report.inspection) : 'No approval recorded'

    const es = backendPayload?.executive_summary
    const siteSummaries: BackendSectionItem[] = Array.isArray(backendPayload?.site_summaries)
        ? backendPayload.site_summaries
        : []
    const inspectionsBySite: BackendSectionItem[] = Array.isArray(backendPayload?.inspections_by_site)
        ? backendPayload.inspections_by_site
        : []
    const backendDetections: BackendSectionItem[] = Array.isArray(backendPayload?.detections)
        ? backendPayload.detections
        : Array.isArray(liveDetail?.detections)
          ? liveDetail.detections
          : []
    const backendRules: BackendSectionItem[] = Array.isArray(backendPayload?.rules) ? backendPayload.rules : []
    const backendPolicies: BackendSectionItem[] = Array.isArray(backendPayload?.policies)
        ? backendPayload.policies
        : []
    const backendManifest: BackendSectionItem[] = Array.isArray(backendPayload?.storage_manifest)
        ? backendPayload.storage_manifest
        : []
    const backendReviews: BackendSectionItem[] = Array.isArray(backendPayload?.reviews)
        ? backendPayload.reviews
        : []
    const backendFindings: BackendSectionItem[] = Array.isArray(backendPayload?.findings)
        ? backendPayload.findings
        : []
    const backendTickets: BackendSectionItem[] = Array.isArray(backendPayload?.corrective_actions)
        ? backendPayload.corrective_actions
        : []
    const paginationInfo = backendPayload?.pagination

    const passedCount =
        es?.passed_findings ??
        report?.inspection.answers.filter((a: ChecklistAnswer) => a.result === 'Passed').length ??
        0
    const failedCount =
        es?.confirmed_violations ??
        report?.inspection.answers.filter((a: ChecklistAnswer) => a.result === 'Failed').length ??
        0
    const notApplicableCount =
        report?.inspection.answers.filter((a: ChecklistAnswer) => a.result === 'Not Applicable').length ?? 0
    const reviewFindingsCount = es?.review_findings ?? 0

    const severityColors: Record<string, string> = {
        Critical: '#ef4444',
        High: '#f97316',
        Medium: '#eab308',
        Low: '#3b82f6',
    }
    const findingsForCharts: InspectionFinding[] = report?.findings ?? []
    const findingsBySeverity = ['Critical', 'High', 'Medium', 'Low']
        .map(severity => ({
            id: severity,
            label: severity,
            value:
                backendFindings.length > 0
                    ? backendFindings.filter(f => String(f.severity).toLowerCase() === severity.toLowerCase()).length
                    : findingsForCharts.filter(f => f.severity === severity).length,
            color: severityColors[severity],
        }))
        .filter(item => item.value > 0)

    const fallbackManifest: BackendSectionItem[] = (report?.evidence ?? []).map((ev: InspectionEvidence) => ({
        media_id: ev.id,
        inspection_id: ev.inspectionId,
        site_name: report?.siteName || siteLabel,
        filename: ev.fileName,
        type: ev.type,
        storage_key: ev.previewUrl
            ? sanitizeManifestStorageKey(ev.previewUrl, ev.fileName)
            : `inspections/${ev.inspectionId}/${ev.fileName}`,
        annotated_storage_key: ev.isAnnotated ? sanitizeManifestStorageKey(ev.annotatedPreviewUrl, ev.fileName) : null,
        processing_status: report?.inspection.status || 'Unknown',
        detection_ids: [],
        finding_ids: ev.findingId ? [ev.findingId] : [],
        uploaded_at: ev.uploadedAt,
    }))
    const manifestRows = backendManifest.length > 0 ? backendManifest : fallbackManifest

    const titleByKind: Record<AdvancedReportKind, string> = {
        comprehensive: 'Comprehensive Inspection & Compliance Report',
        inspection: 'Inspection Report',
        detection_evidence: 'Detection & Evidence Report',
        compliance_findings: 'Compliance & Findings Report',
        storage_manifest: 'Data & Storage Manifest',
    }

    const totalInspections = es?.total_inspections ?? (report ? 1 : 0)
    const sitesCovered = es?.sites_covered ?? (report ? 1 : 0)
    const totalMedia = es?.total_media_files ?? (report?.evidence.length ?? 0)
    const uploadedImages =
        es?.uploaded_images ??
        (report?.evidence.filter(e => e.type === 'Photo').length ?? 0)
    const uploadedVideos =
        es?.uploaded_videos ??
        (report?.evidence.filter(e => e.type === 'Video').length ?? 0)
    const uploadedDocs =
        es?.uploaded_documents ??
        (report?.evidence.filter(e => e.type === 'Document').length ?? 0)
    const totalDetections = es?.total_ai_detections ?? backendDetections.length
    const confirmedViolations =
        es?.confirmed_violations ??
        (report?.findings.filter(f => f.status !== 'Resolved' && f.status !== 'Verified').length ?? 0)
    const openActionsCount =
        es?.open_corrective_actions ??
        (report?.correctiveActions.filter(a => a.status !== 'Completed').length ?? 0)
    const compliancePct =
        es?.overall_compliance_pct ??
        (passedCount + failedCount > 0 ? Math.round((passedCount / (passedCount + failedCount)) * 1000) / 10 : 100)

    const reportIdDisplay = backendPayload?.report_code || report?.inspection.id || 'PREVIEW'
    const isHumanApproved =
        Boolean(backendPayload?.conclusion?.human_approved) ||
        report?.inspection.reviewStatus === 'Approved'
    const reportStatusLabel = isHumanApproved
        ? 'Approved (Verified Human Record)'
        : backendPayload?.report_status || completionLabel

    const effectiveSiteHeading =
        dataScope === 'inspection' && report ? report.siteName : siteLabel

    const showInspectionDetails =
        report !== null && !isMultiScope && (reportKind === 'comprehensive' || reportKind === 'inspection')
    const showHierarchicalSites =
        isMultiScope && siteSummaries.length > 0 && reportKind !== 'storage_manifest'
    const showChecklistAndFindings =
        reportKind === 'comprehensive' || reportKind === 'inspection' || reportKind === 'compliance_findings'
    const showPoliciesRules = reportKind === 'comprehensive' || reportKind === 'compliance_findings'
    const showDetectionsSection = reportKind === 'comprehensive' || reportKind === 'detection_evidence'
    const showEvidenceImages =
        reportKind === 'comprehensive' || reportKind === 'inspection' || reportKind === 'detection_evidence'
    const showActionsAndConclusion =
        reportKind === 'comprehensive' || reportKind === 'inspection' || reportKind === 'compliance_findings'
    const showManifest = reportKind === 'storage_manifest'

    const totalDetailMax = Math.max(
        paginationInfo?.total_detections ?? backendDetections.length,
        paginationInfo?.total_findings ?? backendFindings.length,
        paginationInfo?.total_media ?? manifestRows.length,
    )
    const totalDetailPages = Math.max(1, Math.ceil(totalDetailMax / detailPageSize))

    return (
        <article className="report-document space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-8">
            {/* A. Cover Page & Executive Summary */}
            <header className="border-b border-slate-200 pb-5">
                <div className="flex flex-wrap items-start justify-between gap-4">
                    <div>
                        <p className="text-xs font-bold uppercase tracking-widest text-blue-600">
                            {companyName} · SiteSense {titleByKind[reportKind]}
                        </p>
                        <h1 className="mt-2 text-2xl font-bold text-slate-900">
                            {!isMultiScope && report ? report.inspection.title : titleByKind[reportKind]}
                        </h1>
                        <p className="mt-1 text-sm text-slate-500">
                            Report ID: {reportIdDisplay} · Sites Covered: {sitesCovered} ({effectiveSiteHeading}) · Period: {dateRangeLabel}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-400">
                            Generated by: {generatorName} · {formatDate(new Date().toISOString())}
                        </p>
                    </div>

                    <div className="flex flex-col items-end gap-1.5">
                        <span
                            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold ${
                                isHumanApproved
                                    ? 'bg-emerald-100 text-emerald-800'
                                    : 'bg-slate-100 text-slate-700'
                            }`}
                        >
                            {isHumanApproved ? <CheckCircle2 size={13} /> : <Clock size={13} />}
                            {reportStatusLabel}
                        </span>
                        <span className="text-[11px] text-slate-500">
                            Overall Compliance: <strong>{compliancePct}%</strong>
                        </span>
                    </div>
                </div>

                {!isMultiScope && report && report.inspection.status !== 'Completed' && (
                    <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                        Draft report — this inspection has not been completed and must not be treated as a final report.
                    </p>
                )}

                {es?.ai_summary && (
                    <p className="mt-4 rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs leading-relaxed text-slate-700">
                        <span className="font-semibold text-slate-900">AI Executive Summary (DB-grounded): </span>
                        {es.ai_summary}
                    </p>
                )}

                <div className="mt-4 grid gap-3 sm:grid-cols-4 lg:grid-cols-7">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <p className="text-[11px] text-slate-500">Sites</p>
                        <p className="mt-1 text-lg font-bold text-slate-900">{sitesCovered}</p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <p className="text-[11px] text-slate-500">Inspections</p>
                        <p className="mt-1 text-lg font-bold text-slate-900">{totalInspections}</p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <p className="text-[11px] text-slate-500">Media Files</p>
                        <p className="mt-1 text-lg font-bold text-slate-900">{totalMedia}</p>
                    </div>
                    <div className="rounded-lg border border-indigo-200 bg-indigo-50 p-3">
                        <p className="text-[11px] text-indigo-700">AI Detections</p>
                        <p className="mt-1 text-lg font-bold text-indigo-900">{totalDetections}</p>
                    </div>
                    <div className="rounded-lg border border-red-200 bg-red-50 p-3">
                        <p className="text-[11px] text-red-700">Violations</p>
                        <p className="mt-1 text-lg font-bold text-red-900">{confirmedViolations}</p>
                    </div>
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                        <p className="text-[11px] text-amber-700">Review</p>
                        <p className="mt-1 text-lg font-bold text-amber-900">{reviewFindingsCount}</p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <p className="text-[11px] text-slate-500">Open Actions</p>
                        <p className="mt-1 text-lg font-bold text-slate-900">{openActionsCount}</p>
                    </div>
                </div>
            </header>

            {/* C & D Hierarchical Rollup: Company -> Sites -> Inspections */}
            {showHierarchicalSites && (
                <Section title={`Site-Wise & Inspection Hierarchy (${siteSummaries.length} sites)`}>
                    <div className="space-y-3">
                        {siteSummaries.map(site => {
                            const isOpen = expandedSites[site.site_id] ?? (siteSummaries.length <= 3)
                            const siteGroup = inspectionsBySite.find(g => g.site_id === site.site_id)
                            const siteInsps: BackendSectionItem[] = siteGroup?.inspections || []
                            return (
                                <div key={site.site_id} className="rounded-xl border border-slate-200">
                                    <button
                                        type="button"
                                        onClick={() => toggleSite(site.site_id)}
                                        className="flex w-full flex-wrap items-center justify-between gap-2 bg-slate-50/80 px-4 py-3 text-left hover:bg-slate-100/70"
                                    >
                                        <div className="flex items-center gap-2">
                                            {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                                            <Building2 size={15} className="text-blue-600" />
                                            <div>
                                                <span className="text-sm font-semibold text-slate-900">{site.site_name}</span>
                                                <span className="ml-2 text-xs text-slate-500">{site.location}</span>
                                            </div>
                                        </div>
                                        <div className="flex flex-wrap gap-2 text-[11px]">
                                            <span className="rounded bg-white px-2 py-0.5 font-medium text-slate-700 border border-slate-200">
                                                Inspections: {site.total_inspections} (Done {site.completed_inspections})
                                            </span>
                                            <span className="rounded bg-white px-2 py-0.5 font-medium text-indigo-700 border border-slate-200">
                                                Detections: {site.total_ai_detections}
                                            </span>
                                            <span className="rounded bg-white px-2 py-0.5 font-medium text-red-700 border border-slate-200">
                                                Violations: {site.confirmed_violations}
                                            </span>
                                            <span className="rounded bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700 border border-emerald-200">
                                                {site.compliance_percentage}% Compliant
                                            </span>
                                        </div>
                                    </button>
                                    {isOpen && (
                                        <div className="border-t border-slate-200 p-4">
                                            {site.top_recurring_violations?.length > 0 && (
                                                <p className="mb-3 text-xs text-slate-600">
                                                    <span className="font-semibold text-slate-800">Top Recurring Rules: </span>
                                                    {site.top_recurring_violations.map((r: any) => `${r.rule} (${r.count})`).join(', ')}
                                                </p>
                                            )}
                                            {siteInsps.length === 0 ? (
                                                <p className="text-xs text-slate-500">No inspections in this site filter.</p>
                                            ) : (
                                                <div className="overflow-x-auto">
                                                    <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                                        <thead>
                                                            <tr className="bg-slate-50 text-[11px] font-semibold text-slate-600">
                                                                <th className="px-2.5 py-1.5">Inspection</th>
                                                                <th className="px-2.5 py-1.5">Zone</th>
                                                                <th className="px-2.5 py-1.5">Inspector</th>
                                                                <th className="px-2.5 py-1.5">Status</th>
                                                                <th className="px-2.5 py-1.5">P/F/R</th>
                                                                <th className="px-2.5 py-1.5">Ev / Det / Find</th>
                                                                <th className="px-2.5 py-1.5">Approval</th>
                                                            </tr>
                                                        </thead>
                                                        <tbody className="divide-y divide-slate-100">
                                                            {siteInsps.slice(0, 25).map(insp => (
                                                                <tr key={insp.inspection_id}>
                                                                    <td className="px-2.5 py-1.5 font-medium text-slate-900">
                                                                        {insp.title} <span className="font-mono text-[10px] text-slate-400">({insp.inspection_id.slice(0, 8)})</span>
                                                                    </td>
                                                                    <td className="px-2.5 py-1.5 text-slate-600">{(insp.zones || []).join(', ')}</td>
                                                                    <td className="px-2.5 py-1.5 text-slate-600">{insp.inspector_name}</td>
                                                                    <td className="px-2.5 py-1.5 text-slate-700">{insp.status}</td>
                                                                    <td className="px-2.5 py-1.5 text-slate-700">
                                                                        {insp.checklist_summary?.pass ?? 0}/{insp.checklist_summary?.fail ?? 0}/{insp.checklist_summary?.review ?? 0}
                                                                    </td>
                                                                    <td className="px-2.5 py-1.5 text-slate-600">
                                                                        {insp.evidence_count} / {insp.detection_count} / {insp.finding_count}
                                                                    </td>
                                                                    <td className="px-2.5 py-1.5 text-[11px] text-slate-500">
                                                                        {insp.human_approved ? 'Approved' : 'Pending Review'}
                                                                    </td>
                                                                </tr>
                                                            ))}
                                                        </tbody>
                                                    </table>
                                                </div>
                                            )}
                                        </div>
                                    )}
                                </div>
                            )
                        })}
                    </div>
                </Section>
            )}

            {showInspectionDetails && report && (
                <Section title="Inspection information">
                    <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                        <div>
                            <dt className="text-xs text-slate-500">Site</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.siteName}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Zone</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.inspection.zone}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Inspection type</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.inspection.type}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Template</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.templateName}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Assigned employee</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.assignedUserName}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Assigned by</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{report.assignedByUserName}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Created</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{formatDate(report.inspection.createdAt)}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Due date</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{formatDate(report.inspection.dueDate)}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Submitted</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{formatDate(report.inspection.submittedAt)}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Completed</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">{formatDate(report.inspection.completedAt)}</dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Upload Summary</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {uploadedImages} photo(s) · {uploadedVideos} video(s) · {uploadedDocs} doc(s)
                            </dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Processing Status</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {report.inspection.status} (Pending: {es?.pending_processing ?? 0}, Failed: {es?.failed_processing ?? 0})
                            </dd>
                        </div>
                    </dl>
                </Section>
            )}

            {showPoliciesRules && (
                <Section title={`Applicable policies & rules (${backendRules.length || backendPolicies.length})`}>
                    {backendPolicies.length === 0 && backendRules.length === 0 ? (
                        <p className="text-sm text-slate-500">
                            No explicit rule metadata loaded for this view (policy references remain shown on evaluated findings below when recorded).
                        </p>
                    ) : (
                        <div className="space-y-3">
                            {backendPolicies.length > 0 && (
                                <div className="flex flex-wrap gap-2">
                                    {backendPolicies.map(p => (
                                        <div key={p.policy_id} className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs">
                                            <span className="font-semibold text-blue-900">{p.title}</span>
                                            <span className="ml-2 text-blue-700">
                                                v{p.version || '1.0'} · {p.company_scope || companyName}
                                            </span>
                                        </div>
                                    ))}
                                </div>
                            )}
                            {backendRules.length > 0 && (
                                <div className="overflow-x-auto">
                                    <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                        <thead>
                                            <tr className="bg-slate-50 font-semibold text-slate-600">
                                                <th className="px-3 py-2">Rule</th>
                                                <th className="px-3 py-2">Policy Ref</th>
                                                <th className="px-3 py-2">Type</th>
                                                <th className="px-3 py-2">Severity</th>
                                                <th className="px-3 py-2">Description</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100">
                                            {backendRules.slice(0, 20).map(r => (
                                                <tr key={r.rule_id}>
                                                    <td className="px-3 py-2 font-medium text-slate-800">{r.rule_name}</td>
                                                    <td className="px-3 py-2 font-mono text-[11px] text-blue-700">{r.policy_ref || 'Unavailable'}</td>
                                                    <td className="px-3 py-2 text-slate-600">{r.rule_type}</td>
                                                    <td className="px-3 py-2">
                                                        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${severityPillClass(r.severity)}`}>
                                                            {r.severity}
                                                        </span>
                                                    </td>
                                                    <td className="px-3 py-2 text-slate-600">{r.description}</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            )}
                        </div>
                    )}
                </Section>
            )}

            {showChecklistAndFindings && (
                <>
                    <Section title="Checklist summary">
                        <div className="mb-5 grid grid-cols-3 gap-3">
                            <div className="rounded-lg bg-green-50 p-3">
                                <p className="text-xs text-green-700">Passed</p>
                                <p className="mt-1 text-2xl font-bold text-green-800">{passedCount}</p>
                            </div>
                            <div className="rounded-lg bg-red-50 p-3">
                                <p className="text-xs text-red-700">Failed</p>
                                <p className="mt-1 text-2xl font-bold text-red-800">{failedCount}</p>
                            </div>
                            <div className="rounded-lg bg-slate-100 p-3">
                                <p className="text-xs text-slate-600">Not applicable</p>
                                <p className="mt-1 text-2xl font-bold text-slate-800">{notApplicableCount}</p>
                            </div>
                        </div>

                        <div className="mb-5 grid grid-cols-1 gap-5 lg:grid-cols-2">
                            <PieChart
                                title="Checklist outcomes"
                                description="Distribution of compliance evaluations — detections are evaluated against rules before classification"
                                data={[
                                    { label: 'Passed', value: passedCount, color: '#22c55e' },
                                    { label: 'Failed', value: failedCount, color: '#ef4444' },
                                    { label: 'Not applicable', value: notApplicableCount, color: '#94a3b8' },
                                ]}
                            />
                            <BarChart
                                title="Severity breakdown"
                                description="Findings in this report grouped by severity"
                                data={findingsBySeverity}
                                emptyMessage="No findings recorded for this inspection."
                            />
                        </div>

                        {!isMultiScope && (!report || report.inspection.answers.length === 0) ? (
                            <p className="text-sm text-slate-500">No checklist answers recorded.</p>
                        ) : !isMultiScope && report ? (
                            <div className="space-y-3">
                                {report.inspection.answers.map((answer, index) => {
                                    const question = template?.checklist.find(item => item.id === answer.questionId)
                                    return (
                                        <div key={answer.questionId} className="rounded-lg border border-slate-200 p-4">
                                            <div className="flex flex-wrap justify-between gap-2">
                                                <p className="text-sm font-medium text-slate-800">
                                                    {index + 1}. {question?.question ?? answer.questionId}
                                                </p>
                                                <span className="text-xs font-semibold text-slate-600">
                                                    {answer.result}
                                                </span>
                                            </div>
                                            <p className="mt-2 text-sm text-slate-600">
                                                Comment: {answer.comment?.trim() || 'No comment recorded'}
                                            </p>
                                            <p className="mt-1 text-xs text-slate-400">
                                                Question ID: {answer.questionId}
                                            </p>
                                        </div>
                                    )
                                })}
                            </div>
                        ) : null}
                    </Section>

                    <Section title={`Findings (${paginationInfo?.total_findings ?? (backendFindings.length > 0 ? backendFindings.length : (report?.findings.length ?? 0))})`}>
                        {(backendFindings.length === 0 && (!report || report.findings.length === 0)) ? (
                            <p className="text-sm text-slate-500">No findings recorded.</p>
                        ) : (
                            <div className="space-y-3">
                                {(!isMultiScope && report ? report.findings : []).map(finding => {
                                    const findingEvidence = report?.evidence.filter(item => item.findingId === finding.id) ?? []
                                    const matchedBackend = backendFindings.find(bf => bf.finding_id === finding.id)
                                    return (
                                        <div key={finding.id} className="rounded-lg border border-slate-200 p-4">
                                            <div className="flex flex-wrap justify-between gap-2">
                                                <h3 className="font-semibold text-slate-800">{finding.title}</h3>
                                                <span className="text-xs font-semibold text-slate-600">
                                                    {finding.severity} · {finding.status}
                                                </span>
                                            </div>
                                            <p className="mt-2 text-sm text-slate-600">{finding.description}</p>
                                            <p className="mt-2 text-xs text-slate-500">
                                                Location: {finding.location} · Finding ID: {finding.id}
                                                {matchedBackend?.policy_ref ? ` · Policy: ${matchedBackend.policy_ref}` : ''}
                                            </p>
                                            {matchedBackend?.linked_detection_ids && matchedBackend.linked_detection_ids.length > 0 && (
                                                <p className="mt-1 text-xs text-slate-500">
                                                    Linked detections ({matchedBackend.linked_detection_ids.length}): {matchedBackend.linked_detection_ids.map((x: string) => x.slice(0, 8)).join(', ')}
                                                </p>
                                            )}
                                            <p className="mt-1 text-sm text-slate-600">
                                                Recommended action: {finding.recommendedAction}
                                            </p>
                                            <button
                                                type="button"
                                                onClick={onOpenDetectionsTab}
                                                className="mt-2 inline-flex items-center rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100"
                                            >
                                                View detection reports
                                            </button>
                                            {findingEvidence.length > 0 && (
                                                <div className="mt-3 border-t border-slate-100 pt-3">
                                                    <p className="text-xs font-semibold text-slate-600">
                                                        Finding evidence ({findingEvidence.length})
                                                    </p>
                                                    <div className="mt-2 space-y-1">
                                                        {findingEvidence.map(item => (
                                                            <div key={item.id} className="flex flex-wrap items-center gap-2 text-sm">
                                                                <span className="break-all text-slate-700">{item.fileName}</span>
                                                                {item.previewUrl ? (
                                                                    <a
                                                                        href={item.previewUrl}
                                                                        target="_blank"
                                                                        rel="noreferrer"
                                                                        className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                                                    >
                                                                        Open preview
                                                                    </a>
                                                                ) : (
                                                                    <span className="text-xs text-slate-500">
                                                                        Metadata only · preview unavailable
                                                                    </span>
                                                                )}
                                                            </div>
                                                        ))}
                                                    </div>
                                                </div>
                                            )}
                                        </div>
                                    )
                                })}
                                {isMultiScope && backendFindings.length > 0 && (
                                    <div className="overflow-x-auto">
                                        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                            <thead>
                                                <tr className="bg-slate-50 font-semibold text-slate-600">
                                                    <th className="px-3 py-2">Finding ID</th>
                                                    <th className="px-3 py-2">Site</th>
                                                    <th className="px-3 py-2">Rule & Policy</th>
                                                    <th className="px-3 py-2">Status</th>
                                                    <th className="px-3 py-2">Severity</th>
                                                    <th className="px-3 py-2">Detections</th>
                                                </tr>
                                            </thead>
                                            <tbody className="divide-y divide-slate-100">
                                                {backendFindings.map(bf => (
                                                    <tr key={bf.finding_id}>
                                                        <td className="px-3 py-2 font-mono text-[11px]">{String(bf.finding_id).slice(0, 8)}</td>
                                                        <td className="px-3 py-2 font-medium text-slate-800">{bf.site_name}</td>
                                                        <td className="px-3 py-2">{bf.rule_name} ({bf.policy_ref})</td>
                                                        <td className="px-3 py-2">
                                                            <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${compliancePillClass(bf.compliance_status)}`}>
                                                                {bf.compliance_status}
                                                            </span>
                                                        </td>
                                                        <td className="px-3 py-2">
                                                            <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${severityPillClass(bf.severity)}`}>
                                                                {bf.severity}
                                                            </span>
                                                        </td>
                                                        <td className="px-3 py-2 text-slate-600">{(bf.linked_detection_ids || []).length}</td>
                                                    </tr>
                                                ))}
                                            </tbody>
                                        </table>
                                    </div>
                                )}
                            </div>
                        )}
                    </Section>
                </>
            )}

            {showDetectionsSection && (
                <Section title={`AI detection appendix page (${paginationInfo?.total_detections ?? backendDetections.length} total)`}>
                    {backendDetections.length === 0 ? (
                        <div className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600">
                            <ShieldAlert size={18} className="mt-0.5 text-slate-400" />
                            <div>
                                <p className="font-medium text-slate-800">No AI object detections recorded</p>
                                <p className="mt-0.5 text-xs text-slate-500">
                                    AI detections are technical CV observations and are never treated as violations until evaluated against a compliance rule.
                                </p>
                            </div>
                        </div>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                <thead>
                                    <tr className="bg-slate-50 font-semibold text-slate-600">
                                        <th className="px-3 py-2">Detection ID</th>
                                        <th className="px-3 py-2">Site</th>
                                        <th className="px-3 py-2">Class</th>
                                        <th className="px-3 py-2">Confidence</th>
                                        <th className="px-3 py-2">Zone</th>
                                        <th className="px-3 py-2">Bounding Box</th>
                                        <th className="px-3 py-2">Model</th>
                                        <th className="px-3 py-2">Human Verification</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                    {backendDetections.map(d => (
                                        <tr key={d.detection_id || d.id}>
                                            <td className="px-3 py-2 font-mono text-[11px] text-slate-700">
                                                {String(d.detection_id || d.id).slice(0, 8)}
                                            </td>
                                            <td className="px-3 py-2 text-slate-600">{d.site_name || effectiveSiteHeading}</td>
                                            <td className="px-3 py-2 font-medium text-slate-900">
                                                {String(d.class_name || 'object').replace(/_/g, ' ')}
                                            </td>
                                            <td className="px-3 py-2 text-slate-700">
                                                {(Number(d.confidence || 0) * 100).toFixed(1)}%
                                            </td>
                                            <td className="px-3 py-2 text-slate-600">{d.zone || 'Unspecified'}</td>
                                            <td className="px-3 py-2 font-mono text-[11px] text-slate-500">
                                                {Array.isArray(d.bounding_box || d.bbox)
                                                    ? `[${(d.bounding_box || d.bbox).map((n: number) => Math.round(n)).join(', ')}]`
                                                    : 'Unavailable'}
                                            </td>
                                            <td className="px-3 py-2 text-slate-600">{d.model_version || 'YOLO11s'}</td>
                                            <td className="px-3 py-2">
                                                <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
                                                    {d.human_verification_status || d.review_status || 'UNVERIFIED'}
                                                </span>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </Section>
            )}

            {showActionsAndConclusion && (
                <Section title={`Corrective actions (${backendTickets.length > 0 ? backendTickets.length : (report?.correctiveActions.length ?? 0)})`}>
                    {(backendTickets.length === 0 && (!report || report.correctiveActions.length === 0)) ? (
                        <p className="text-sm text-slate-500">No corrective actions recorded.</p>
                    ) : (
                        <div className="space-y-3">
                            {(!isMultiScope && report ? report.correctiveActions : []).map((action: CorrectiveAction) => (
                                <div key={action.id} className="rounded-lg border border-slate-200 p-4">
                                    <div className="flex flex-wrap justify-between gap-2">
                                        <h3 className="font-semibold text-slate-800">{action.title}</h3>
                                        <span className="text-xs font-semibold text-slate-600">{action.status}</span>
                                    </div>
                                    <p className="mt-2 text-sm text-slate-600">{action.description}</p>
                                    <p className="mt-2 text-xs text-slate-500">
                                        Action ID: {action.id} · Finding ID: {action.findingId}
                                    </p>
                                    <p className="mt-1 text-xs text-slate-500">Due: {formatDate(action.dueDate)}</p>
                                    {action.completionNotes && (
                                        <p className="mt-2 text-sm text-slate-600">
                                            Completion notes: {action.completionNotes}
                                        </p>
                                    )}
                                </div>
                            ))}
                            {(isMultiScope || (report?.correctiveActions.length ?? 0) === 0) &&
                                backendTickets.map(t => (
                                    <div key={t.ticket_id} className="rounded-lg border border-slate-200 p-4 text-sm">
                                        <div className="flex justify-between font-semibold text-slate-800">
                                            <span>
                                                {t.title}
                                                {t.is_overdue && (
                                                    <span className="ml-2 rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-bold text-red-700">
                                                        OVERDUE
                                                    </span>
                                                )}
                                            </span>
                                            <span className="text-xs uppercase text-slate-600">{t.status}</span>
                                        </div>
                                        <p className="mt-1 text-xs text-slate-500">
                                            Owner: {t.assigned_to} · Approved by: {t.approved_by}
                                        </p>
                                    </div>
                                ))}
                        </div>
                    )}
                </Section>
            )}

            {showEvidenceImages && !isMultiScope && report && (
                <Section title={`Evidence (${report.evidence.length})`}>
                    {report.evidence.length === 0 ? (
                        <p className="text-sm text-slate-500">No evidence linked.</p>
                    ) : (
                        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                            {report.evidence.map(item => (
                                <div key={item.id} className="break-inside-avoid rounded-lg border border-slate-200 p-3">
                                    {item.previewUrl && item.type === 'Photo' ? (
                                        <img
                                            src={item.previewUrl}
                                            alt={item.caption || item.fileName}
                                            className="mb-2.5 max-h-48 w-full rounded-lg object-contain"
                                        />
                                    ) : item.previewUrl && item.type === 'Video' ? (
                                        <video
                                            src={item.previewUrl}
                                            controls
                                            playsInline
                                            preload="metadata"
                                            aria-label={`Video evidence: ${item.fileName}`}
                                            className="mb-2.5 max-h-48 w-full rounded-lg bg-black object-contain"
                                        />
                                    ) : item.previewUrl && item.type === 'Document' ? (
                                        <div className="mb-2.5 flex min-h-20 flex-col items-center justify-center gap-1.5 rounded-lg bg-slate-50 px-3 py-3 text-center text-sm text-slate-600">
                                            <FileText size={20} className="text-slate-400" />
                                            <a
                                                href={item.previewUrl}
                                                target="_blank"
                                                rel="noreferrer"
                                                className="inline-flex max-w-full items-center gap-1.5 break-all rounded-lg border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                            >
                                                Open document: {item.fileName}
                                            </a>
                                        </div>
                                    ) : (
                                        <div className="mb-2.5 flex min-h-20 flex-col items-center justify-center gap-1 rounded-lg bg-slate-50 px-3 py-3 text-center text-sm text-slate-500">
                                            <ImageOff size={18} className="text-slate-400" />
                                            <span className="font-medium text-slate-600">
                                                {item.type === 'Photo' ? 'Photo preview unavailable' : `${item.type} preview unavailable`}
                                            </span>
                                            <span className="text-xs">
                                                No preview file is attached to this evidence record.
                                            </span>
                                        </div>
                                    )}
                                    <p className="break-all text-sm font-semibold text-slate-800">{item.fileName}</p>
                                    <p className="mt-1 text-xs text-slate-500">
                                        {item.type} · {item.fileSizeLabel} · {item.mimeType}
                                    </p>
                                    {item.caption && <p className="mt-1.5 text-xs text-slate-600">{item.caption}</p>}
                                    <p className="mt-1 text-[11px] text-slate-400">Evidence ID: {item.id}</p>
                                </div>
                            ))}
                        </div>
                    )}
                </Section>
            )}

            {showManifest && (
                <Section title={`Data & Storage Manifest (${paginationInfo?.total_media ?? manifestRows.length}) — Credential-Safe`}>
                    {manifestRows.length === 0 ? (
                        <p className="text-sm text-slate-500">No media storage records found in selected scope.</p>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                                <thead>
                                    <tr className="bg-slate-50 font-semibold text-slate-600">
                                        <th className="px-3 py-2">Media ID</th>
                                        <th className="px-3 py-2">Site</th>
                                        <th className="px-3 py-2">Inspection ID</th>
                                        <th className="px-3 py-2">File Name</th>
                                        <th className="px-3 py-2">Type</th>
                                        <th className="px-3 py-2">Storage / MinIO Key</th>
                                        <th className="px-3 py-2">Status</th>
                                        <th className="px-3 py-2">Detections / Findings</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100">
                                    {manifestRows.map(row => (
                                        <tr key={row.media_id}>
                                            <td className="px-3 py-2 font-mono text-[11px] text-slate-700">
                                                {String(row.media_id).slice(0, 8)}
                                            </td>
                                            <td className="px-3 py-2 text-slate-600">{row.site_name || effectiveSiteHeading}</td>
                                            <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                                                {row.inspection_id ? String(row.inspection_id).slice(0, 8) : 'N/A'}
                                            </td>
                                            <td className="px-3 py-2 font-medium text-slate-800">{row.filename}</td>
                                            <td className="px-3 py-2 text-slate-600">{row.type}</td>
                                            <td className="max-w-xs truncate px-3 py-2 font-mono text-[11px] text-slate-500" title={row.storage_key}>
                                                {row.storage_key}
                                            </td>
                                            <td className="px-3 py-2 text-slate-700">{row.processing_status}</td>
                                            <td className="px-3 py-2 text-slate-600">
                                                {(row.detection_ids?.length ?? 0)} det / {(row.finding_ids?.length ?? 0)} find
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </Section>
            )}

            {/* Server-side lazy pagination bar when detailed records span multiple pages */}
            {totalDetailPages > 1 && (
                <div className="report-controls flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-700">
                    <span>
                        Detailed appendix preview page {detailPage} of {totalDetailPages} ({totalDetailMax} max records across tables)
                    </span>
                    <div className="flex gap-2">
                        <button
                            type="button"
                            disabled={detailPage <= 1}
                            onClick={() => onDetailPageChange(detailPage - 1)}
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-semibold hover:bg-slate-50 disabled:opacity-45"
                        >
                            Previous page
                        </button>
                        <button
                            type="button"
                            disabled={detailPage >= totalDetailPages}
                            onClick={() => onDetailPageChange(detailPage + 1)}
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-semibold hover:bg-slate-50 disabled:opacity-45"
                        >
                            Next page
                        </button>
                    </div>
                </div>
            )}

            {showActionsAndConclusion && (
                <Section title="Review information">
                    <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                        <div>
                            <dt className="text-xs text-slate-500">Review status</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {report?.inspection.reviewStatus ?? (backendReviews[0]?.action || 'Not recorded')}
                            </dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Reviewer</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {report?.reviewerName ?? backendReviews[0]?.reviewer_name ?? 'Not recorded'}
                            </dd>
                        </div>
                        <div>
                            <dt className="text-xs text-slate-500">Reviewed at</dt>
                            <dd className="mt-1 text-sm font-medium text-slate-800">
                                {formatDate(report?.inspection.reviewedAt || backendReviews[0]?.reviewed_at)}
                            </dd>
                        </div>
                    </dl>
                    <div className="mt-4">
                        <p className="text-xs text-slate-500">Review notes</p>
                        <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">
                            {report?.inspection.reviewNotes?.trim() ||
                                backendReviews[0]?.reviewer_notes ||
                                'No review notes recorded.'}
                        </p>
                    </div>
                </Section>
            )}

            <footer className="border-t border-slate-200 pt-4 text-xs text-slate-400">
                Generated from SiteSense Operations Intelligence Platform · Inspection ID: {report?.inspection.id ?? reportIdDisplay}
            </footer>
        </article>
    )
}
