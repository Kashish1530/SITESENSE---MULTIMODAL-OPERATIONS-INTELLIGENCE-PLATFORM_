import BarChart from '../analytics/BarChart'
import DonutChart from '../analytics/DonutChart'
import LineChart from '../analytics/LineChart'
import type { ClientAggregatedPerformance } from '../../reports/reportUtils'

type SiteComparisonRow = {
    site_id: string
    site_name: string
    inspections: number
    detections: number
    unique_findings: number
    confirmed_violations: number
    compliance_percentage: number
    open_actions: number
}

type Props = {
    siteLabel: string
    performance: ClientAggregatedPerformance
    sitesComparison?: SiteComparisonRow[]
    detectionAnalytics?: Record<string, any> | null
    overdueActions?: number
    sitesCovered?: number
}

export default function SiteSafetyPerformancePanel({
    siteLabel,
    performance,
    sitesComparison,
    detectionAnalytics,
    overdueActions = 0,
    sitesCovered,
}: Props) {
    const overallPct =
        performance.totalFindings > 0
            ? Math.round((performance.passedFindings / performance.totalFindings) * 1000) / 10
            : 100

    return (
        <section
            aria-label="Site-Level Safety Performance Report"
            className="space-y-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
                <div>
                    <p className="text-xs font-bold uppercase tracking-wider text-blue-600">
                        Organization & Site-Wise Safety Performance Analytics
                    </p>
                    <h2 className="mt-1 text-lg font-bold text-slate-900">{siteLabel}</h2>
                    <p className="mt-0.5 text-xs text-slate-500">
                        Hierarchical rollup across {sitesCovered ?? 1} site(s). Distinguishes raw AI detections from rule-evaluated findings and confirmed violations.
                    </p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <span className="rounded-lg bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-800">
                        Compliance Rate: {overallPct}%
                    </span>
                    <span className="rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700">
                        Action Closure Rate: {performance.closureRatePct}%
                    </span>
                    {overdueActions > 0 && (
                        <span className="rounded-lg bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800">
                            Overdue Actions: {overdueActions}
                        </span>
                    )}
                </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-[11px] font-medium text-slate-500">Total Inspections</p>
                    <p className="mt-1 text-xl font-bold text-slate-900">{performance.totalInspections}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-[11px] font-medium text-slate-500">AI Detections</p>
                    <p className="mt-1 text-xl font-bold text-indigo-700">{performance.totalDetections}</p>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <p className="text-[11px] font-medium text-slate-500">Unique Findings</p>
                    <p className="mt-1 text-xl font-bold text-slate-900">{performance.totalFindings}</p>
                </div>
                <div className="rounded-lg border border-red-200 bg-red-50 p-3">
                    <p className="text-[11px] font-medium text-red-700">Confirmed Violations</p>
                    <p className="mt-1 text-xl font-bold text-red-800">{performance.confirmedViolations}</p>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                    <p className="text-[11px] font-medium text-amber-700">Open Actions</p>
                    <p className="mt-1 text-xl font-bold text-amber-800">{performance.openCorrectiveActions}</p>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3">
                    <p className="text-[11px] font-medium text-emerald-700">Closed Actions</p>
                    <p className="mt-1 text-xl font-bold text-emerald-800">{performance.closedCorrectiveActions}</p>
                </div>
            </div>

            {Array.isArray(sitesComparison) && sitesComparison.length > 0 && (
                <div className="rounded-xl border border-slate-200 bg-slate-50/50 p-4">
                    <h3 className="text-sm font-semibold text-slate-900">
                        Site-Wise Compliance Comparison ({sitesComparison.length} sites)
                    </h3>
                    <div className="mt-2.5 overflow-x-auto">
                        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                            <thead>
                                <tr className="bg-white text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                                    <th className="px-3 py-2">Site</th>
                                    <th className="px-3 py-2">Inspections</th>
                                    <th className="px-3 py-2">AI Detections</th>
                                    <th className="px-3 py-2">Unique Findings</th>
                                    <th className="px-3 py-2">Violations</th>
                                    <th className="px-3 py-2">Compliance %</th>
                                    <th className="px-3 py-2">Open Actions</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 bg-white">
                                {sitesComparison.map(row => (
                                    <tr key={row.site_id}>
                                        <td className="px-3 py-2 font-semibold text-slate-900">{row.site_name}</td>
                                        <td className="px-3 py-2 text-slate-700">{row.inspections}</td>
                                        <td className="px-3 py-2 text-indigo-700">{row.detections}</td>
                                        <td className="px-3 py-2 text-slate-700">{row.unique_findings}</td>
                                        <td className="px-3 py-2 font-semibold text-red-700">{row.confirmed_violations}</td>
                                        <td className="px-3 py-2">
                                            <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${row.compliance_percentage >= 85 ? 'bg-emerald-50 text-emerald-700' : row.compliance_percentage >= 60 ? 'bg-amber-50 text-amber-800' : 'bg-red-50 text-red-700'}`}>
                                                {row.compliance_percentage}%
                                            </span>
                                        </td>
                                        <td className="px-3 py-2 text-slate-700">{row.open_actions}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </div>
            )}

            {detectionAnalytics && (
                <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-4 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="font-semibold text-indigo-950">AI Detection Verification & Confidence Summary</h3>
                        <span className="text-[11px] text-indigo-700">
                            Verified: {detectionAnalytics.verified_detections ?? 0} (Accepted {detectionAnalytics.accepted_detections ?? 0}, Rejected {detectionAnalytics.rejected_detections ?? 0}) · Unverified: {detectionAnalytics.unverified_detections ?? 0}
                        </span>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2">
                        {(detectionAnalytics.by_confidence_band || []).map((b: any) => (
                            <span key={b.band} className="rounded border border-indigo-200 bg-white px-2.5 py-1 font-medium text-indigo-900">
                                Conf {b.band}: {b.count}
                            </span>
                        ))}
                        {(detectionAnalytics.by_class || []).slice(0, 6).map((c: any) => (
                            <span key={c.class_name} className="rounded border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700">
                                {String(c.class_name).replace(/_/g, ' ')}: {c.count}
                            </span>
                        ))}
                    </div>
                </div>
            )}

            <div className="grid gap-5 lg:grid-cols-2">
                <DonutChart
                    title="Compliance Pass / Fail / Review Distribution"
                    description="Rule-evaluated findings outcome distribution (AI detections are not counted until rule-evaluated)."
                    centerLabel="Findings"
                    centerValue={String(performance.totalFindings)}
                    data={performance.complianceDistribution}
                    emptyMessage="No compliance findings evaluated in the selected scope."
                />
                <BarChart
                    title="Severity Distribution"
                    description="Confirmed findings grouped by severity classification."
                    data={performance.severityDistribution}
                    emptyMessage="No finding severities recorded."
                />
            </div>

            <div className="grid gap-5 lg:grid-cols-2">
                <BarChart
                    title="Most Frequently Violated Rules"
                    description="Top failing or review-flagged rules and categories."
                    data={performance.topCategories}
                    emptyMessage="No violation categories flagged."
                />
                <BarChart
                    title="Repeated Findings by Operational Zone"
                    description="Zones ranked by repeated compliance findings."
                    data={performance.zoneRepeats}
                    emptyMessage="No zone-level findings recorded."
                />
            </div>

            <LineChart
                title="Inspection & Violation Trends Over Time"
                description="Chronological inspection volume alongside confirmed FAIL vs PASS findings."
                data={performance.trendPoints}
                series={[
                    { key: 'inspections', label: 'Inspections', color: '#2563eb' },
                    { key: 'violations', label: 'Confirmed Violations', color: '#dc2626' },
                    { key: 'passed', label: 'Passed Checks', color: '#16a34a' },
                ]}
                emptyMessage="No dated inspection trends available for the current filters."
            />
        </section>
    )
}
