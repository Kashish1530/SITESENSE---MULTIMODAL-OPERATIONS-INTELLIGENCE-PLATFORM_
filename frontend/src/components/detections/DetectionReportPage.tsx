import { useEffect, useMemo, useState } from 'react'

import {
  API_BASE_URL,
  ApiException,
  generateDetectionAgentReportApi,
  generateInspectionDetectionReportsApi,
  getDetectionReportApi,
  getInspectionDetailApi,
  getInspectionsApi,
  getStoredAccessToken,
  type BackendDetectionItem,
  type BackendInspectionDetail,
  type BackendInspectionItem,
  type DetectionAgentReportItem,
  type DetectionReport,
} from '../../api/client'
import {
  formatConfidence,
  getComplianceTone,
  getRecommendationSourceLabel,
  getReportStatusMeta,
  humanizeClass,
} from '../../detections/detectionReport'
import DetectionEvidence from './DetectionEvidence'

function formatDate(value?: string | null) {
  if (!value) return 'Not recorded'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Not recorded'
  return date.toLocaleString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

function describeError(error: unknown, fallback: string): string {
  if (error instanceof ApiException) {
    if (error.status === 403) {
      return 'Site access denied. You are not assigned to this site.'
    }
    if (error.status === 404) {
      return 'Report not found. The detection may have been removed or belongs to another inspection.'
    }
    if (error.status === 401) {
      return 'Authentication required. Sign in again to view this report.'
    }
    return error.message || fallback
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

const STATUS_TONES: Record<string, string> = {
  complete: 'bg-emerald-100 text-emerald-800',
  missing: 'bg-amber-100 text-amber-800',
  error: 'bg-rose-100 text-rose-800',
}

const COMPLIANCE_TONES: Record<string, string> = {
  pass: 'bg-emerald-100 text-emerald-800',
  fail: 'bg-rose-100 text-rose-800',
  review: 'bg-amber-100 text-amber-800',
  none: 'bg-slate-100 text-slate-700',
}

function Section({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-xs">
      <div className="border-b border-slate-100 px-4 py-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-700">
          {title}
        </h3>
      </div>
      <div className="p-4 text-sm text-slate-700">{children}</div>
    </section>
  )
}

function DetectionList({
  detections,
  mediaNames,
  selectedId,
  onSelect,
  batchStatuses,
}: {
  detections: BackendDetectionItem[]
  mediaNames: Map<string, string>
  selectedId: string | null
  onSelect: (detection: BackendDetectionItem) => void
  batchStatuses?: Record<string, DetectionAgentReportItem>
}) {
  const [filterText, setFilterText] = useState('')

  const visibleDetections = useMemo(() => {
    const q = filterText.trim().toLowerCase()
    if (!q) return detections
    return detections.filter(d => {
      const cls = humanizeClass(d.class_name).toLowerCase()
      const zone = (d.zone || '').toLowerCase()
      const media = (mediaNames.get(d.media_id) || '').toLowerCase()
      const st = (batchStatuses?.[d.id]?.status || '').toLowerCase()
      return cls.includes(q) || zone.includes(q) || media.includes(q) || st.includes(q)
    })
  }, [detections, filterText, mediaNames, batchStatuses])

  if (detections.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
        No detections were produced for this inspection.
      </div>
    )
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-2 shadow-xs">
      {detections.length > 5 && (
        <div className="mb-2 px-1 pt-0.5">
          <input
            type="search"
            value={filterText}
            onChange={e => setFilterText(e.target.value)}
            placeholder="Filter by class, zone, status…"
            aria-label="Filter detections"
            className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700 placeholder:text-slate-400 focus:border-indigo-400 focus:bg-white focus:outline-none"
          />
        </div>
      )}
      <ul className="max-h-[560px] space-y-1.5 overflow-y-auto pr-1">
        {visibleDetections.map(detection => {
          const selected = detection.id === selectedId
          const batchItem = batchStatuses?.[detection.id]
          const badgeTone =
            batchItem?.status === 'generated' || batchItem?.status === 'skipped_existing'
              ? 'bg-emerald-100 text-emerald-800'
              : batchItem?.status === 'uncertain' || batchItem?.status === 'failed'
                ? 'bg-amber-100 text-amber-800'
                : batchItem
                  ? 'bg-slate-100 text-slate-600'
                  : ''
          return (
            <li key={detection.id}>
              <button
                type="button"
                onClick={() => onSelect(detection)}
                aria-pressed={selected}
                className={`w-full rounded-lg border px-3 py-2 text-left transition ${
                  selected
                    ? 'border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-400'
                    : 'border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-semibold text-slate-800">
                    {humanizeClass(detection.class_name)}
                  </span>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {batchItem && (
                      <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold uppercase ${badgeTone}`}>
                        {batchItem.status === 'skipped_existing'
                          ? 'generated'
                          : batchItem.status.replace('_', ' ')}
                      </span>
                    )}
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold text-slate-700">
                      {formatConfidence(detection.confidence)}
                    </span>
                  </div>
                </div>
                <p className="mt-1 truncate text-[11px] text-slate-500">
                  {detection.zone || 'Zone unavailable'}
                  {detection.frame_no !== null &&
                  detection.frame_no !== undefined
                    ? ` · Frame ${detection.frame_no}`
                    : ''}
                </p>
                <p className="mt-0.5 truncate text-[11px] text-slate-400">
                  {mediaNames.get(detection.media_id) || 'Media unavailable'}
                </p>
              </button>
            </li>
          )
        })}
        {visibleDetections.length === 0 && (
          <li className="py-6 text-center text-xs text-slate-400">
            No detections match your filter.
          </li>
        )}
      </ul>
    </div>
  )
}

function ReportPanel({
  report,
  loading,
  error,
  onRetry,
  onOpenReviewQueue,
  generating,
  onGenerateAgentReport,
}: {
  report: DetectionReport | null
  loading: boolean
  error: string
  onRetry: () => void
  onOpenReviewQueue?: (detectionId: string) => void
  generating?: boolean
  onGenerateAgentReport?: () => void
}) {
  const [downloadingPdf, setDownloadingPdf] = useState(false)
  const [downloadError, setDownloadError] = useState('')

  if (loading) {
    return (
      <div
        role="status"
        className="flex min-h-60 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-sm text-slate-500"
      >
        Loading detection report…
      </div>
    )
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex flex-col items-start gap-3 rounded-xl border border-rose-300 bg-rose-50 px-5 py-6 text-sm text-rose-900"
      >
        <p className="font-semibold">Report failed to load</p>
        <p>{error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="rounded-md border border-rose-400 bg-white px-3 py-1 text-xs font-semibold text-rose-900 hover:bg-rose-100"
        >
          Retry report
        </button>
      </div>
    )
  }

  if (!report) {
    return (
      <div className="flex min-h-60 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
        Select a detection to open its generated report.
      </div>
    )
  }

  const status = getReportStatusMeta(report.report_status)
  const complianceTone = getComplianceTone(report.compliance)
  const evidence = report.evidence
  const resolvedPolicyRef =
    report.policy_reference || report.compliance?.policy_reference || null

  const handleDownloadPdf = async () => {
    if (!report.download_url || downloadingPdf) return
    setDownloadingPdf(true)
    setDownloadError('')
    try {
      const apiOrigin = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
      const url = report.download_url.startsWith('http')
        ? report.download_url
        : `${apiOrigin}${report.download_url.startsWith('/') ? '' : '/'}${report.download_url}`
      const token = getStoredAccessToken()
      const resp = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      })
      if (!resp.ok) {
        throw new Error(`PDF download failed (${resp.status})`)
      }
      const pdfBlob = await resp.blob()
      const blobUrl = URL.createObjectURL(pdfBlob)
      const anchor = document.createElement('a')
      anchor.href = blobUrl
      anchor.download = `Detection_Report_${report.detection_id.slice(0, 8)}.pdf`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      setTimeout(() => URL.revokeObjectURL(blobUrl), 1000)
    } catch (err: any) {
      setDownloadError(err?.message || 'Unable to download detection PDF.')
    } finally {
      setDownloadingPdf(false)
    }
  }

  const hasStoredAgentReport =
    Boolean(report.report_id) &&
    (report.generation_status || '').toLowerCase() === 'completed'
  const headerBadgeLabel =
    hasStoredAgentReport && report.report_status === 'missing_finding'
      ? 'Agent report ready'
      : status.label
  const headerBadgeTone =
    hasStoredAgentReport && report.report_status === 'missing_finding'
      ? STATUS_TONES.complete
      : STATUS_TONES[status.tone]

  return (
    <div className="space-y-3.5" data-testid="detection-report">
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">
                {humanizeClass(report.class_name)} detection report
              </h2>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${headerBadgeTone}`}
              >
                {headerBadgeLabel}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Detection {report.detection_id.slice(0, 8)} · Generated{' '}
              {formatDate(report.generated_at)}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {report.download_url && (
              <button
                type="button"
                onClick={handleDownloadPdf}
                disabled={downloadingPdf}
                className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
              >
                {downloadingPdf ? 'Downloading…' : 'Download PDF'}
              </button>
            )}
            {onGenerateAgentReport && (
              <button
                type="button"
                onClick={onGenerateAgentReport}
                disabled={Boolean(generating)}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {generating ? 'Running agent…' : report.report_id ? 'Regenerate agent report' : 'Generate agent report'}
              </button>
            )}
            {onOpenReviewQueue && (
              <button
                type="button"
                onClick={() => onOpenReviewQueue(report.detection_id)}
                className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 transition hover:bg-amber-100"
              >
                Review this detection
              </button>
            )}
          </div>
        </div>
        {downloadError && (
          <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
            {downloadError}
          </p>
        )}
        {(report.message || status.tone !== 'complete') && (
          <p className="mt-2.5 rounded-lg border border-slate-200/80 bg-slate-50 px-3 py-2 text-xs text-slate-600">
            {report.message || status.description}
          </p>
        )}
        <dl className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs sm:grid-cols-4">
          <div className="rounded-lg bg-slate-50 px-2.5 py-1.5">
            <dt className="text-[11px] font-medium text-slate-500">Confidence</dt>
            <dd className="font-semibold text-slate-800">{formatConfidence(report.confidence)}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 px-2.5 py-1.5">
            <dt className="text-[11px] font-medium text-slate-500">Zone</dt>
            <dd className="truncate font-semibold text-slate-800">{report.zone || 'Not recorded'}</dd>
          </div>
          <div className="rounded-lg bg-slate-50 px-2.5 py-1.5">
            <dt className="text-[11px] font-medium text-slate-500">Frame</dt>
            <dd className="font-semibold text-slate-800">
              {report.frame_no !== null && report.frame_no !== undefined
                ? report.frame_no
                : 'Still image'}
            </dd>
          </div>
          <div className="rounded-lg bg-slate-50 px-2.5 py-1.5">
            <dt className="text-[11px] font-medium text-slate-500">Model</dt>
            <dd className="truncate font-semibold text-slate-800">{report.model_version || 'Not recorded'}</dd>
          </div>
        </dl>
      </div>

      <div className="grid gap-3.5 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,0.9fr)]">
        <div className="space-y-3.5">
          <Section title="Observation & Compliance">
            <div className="space-y-3.5">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Observation
                </p>
                <p className="mt-1 text-sm text-slate-700">{report.observation}</p>
              </div>

              <div className="border-t border-slate-100 pt-3">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Compliance interpretation
                </p>
                {report.compliance ? (
                  <div className="mt-1.5 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          COMPLIANCE_TONES[complianceTone]
                        }`}
                      >
                        {(report.compliance.status || 'unknown').toUpperCase()}
                      </span>
                      {report.compliance.severity && (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          Severity: {report.compliance.severity}
                        </span>
                      )}
                      <span className="text-xs text-slate-500">
                        Rule: {report.compliance.rule_name || 'Unnamed rule'}
                      </span>
                    </div>
                    <p className="text-sm text-slate-700">
                      {report.compliance.interpretation ||
                        'No interpretation text was recorded for the linked finding.'}
                    </p>
                  </div>
                ) : (
                  <p className="mt-1.5 rounded-lg border border-dashed border-amber-300 bg-amber-50/70 px-3 py-2 text-xs text-amber-900">
                    No compliance finding is linked to this detection. This is an
                    explicit missing-report state, not a pass result.
                  </p>
                )}
              </div>

              <div className="border-t border-slate-100 pt-3">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Policy reference
                </p>
                <p className="mt-1 text-sm font-medium text-slate-800">
                  {resolvedPolicyRef ||
                    'No policy reference is available without a linked finding.'}
                </p>
              </div>

              <div className="border-t border-slate-100 pt-3">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Recommendation
                </p>
                <p className="mt-1 text-sm text-slate-700">{report.recommendation}</p>
                <p className="mt-1 text-[11px] text-slate-400">
                  Source: {getRecommendationSourceLabel(report.recommendation_source)}
                </p>
              </div>
            </div>
          </Section>
        </div>

        <div className="space-y-3.5">
          <Section title="Evidence & Metadata">
            <div className="space-y-3">
              {evidence ? (
                <DetectionEvidence
                  mediaId={evidence.media_id}
                  mediaType={evidence.media_type}
                  annotatedAvailable={evidence.annotated_available}
                  bbox={evidence.bbox}
                  frameNo={evidence.frame_no}
                  timestampSec={evidence.timestamp_sec}
                  filename={evidence.filename}
                />
              ) : (
                <p className="rounded-lg border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  No evidence media is linked to this detection.
                </p>
              )}

              <dl className="grid gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500 sm:grid-cols-2">
                <div>
                  <dt className="font-semibold text-slate-600">Media ID</dt>
                  <dd className="break-all font-mono text-[11px]">{report.media_id}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-600">Detection created</dt>
                  <dd>{formatDate(report.created_at)}</dd>
                </div>
                <div className="sm:col-span-2">
                  <dt className="font-semibold text-slate-600">Bounding box</dt>
                  <dd className="font-mono text-[11px]">
                    {report.bbox.length === 4
                      ? `[${report.bbox.join(', ')}]`
                      : 'Not recorded'}
                  </dd>
                </div>
              </dl>
            </div>
          </Section>
        </div>
      </div>

      {(report.report_id ||
        report.agent_run_id ||
        report.trace_id ||
        report.generation_error ||
        (report.tools_used && report.tools_used.length > 0)) && (
        <Section title="Agent Report Record & Trace">
          {report.generation_error && (
            <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              {report.generation_error}
            </p>
          )}
          <dl className="grid gap-2.5 text-xs text-slate-600 sm:grid-cols-2 lg:grid-cols-3">
            {report.report_id && (
              <div>
                <dt className="font-semibold text-slate-700">Stored Report ID</dt>
                <dd className="break-all font-mono text-[11px]">{report.report_id}</dd>
              </div>
            )}
            {report.site_id && (
              <div>
                <dt className="font-semibold text-slate-700">Site ID</dt>
                <dd className="break-all font-mono text-[11px]">{report.site_id}</dd>
              </div>
            )}
            {resolvedPolicyRef && (
              <div>
                <dt className="font-semibold text-slate-700">Policy Reference</dt>
                <dd className="text-slate-800">{resolvedPolicyRef}</dd>
              </div>
            )}
            {report.agent_run_id && (
              <div>
                <dt className="font-semibold text-slate-700">Agent Run ID</dt>
                <dd className="break-all font-mono text-[11px]">{report.agent_run_id}</dd>
              </div>
            )}
            {report.trace_id && (
              <div>
                <dt className="font-semibold text-slate-700">Trace ID</dt>
                <dd className="break-all font-mono text-[11px]">{report.trace_id}</dd>
              </div>
            )}
          </dl>
          {report.tools_used && report.tools_used.length > 0 && (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-xs">
              <span className="font-semibold text-slate-700">Tools Used:</span>
              {report.tools_used.map(tool => (
                <span
                  key={tool}
                  className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700"
                >
                  {tool}
                </span>
              ))}
            </div>
          )}
          {report.sources_used && report.sources_used.length > 0 && (
            <p className="mt-2 text-xs text-slate-600">
              <span className="font-semibold text-slate-700">Sources Used:</span>{' '}
              {report.sources_used.join(' · ')}
            </p>
          )}
        </Section>
      )}
    </div>
  )
}

export default function DetectionReportPage({
  initialInspectionId,
  initialDetectionId,
  onBack,
  onOpenReviewQueue,
}: {
  initialInspectionId?: string
  initialDetectionId?: string
  onBack?: () => void
  onOpenReviewQueue?: (detectionId: string) => void
} = {}) {
  const [inspections, setInspections] = useState<BackendInspectionItem[]>([])
  const [inspectionsLoading, setInspectionsLoading] = useState(true)
  const [inspectionsError, setInspectionsError] = useState('')
  const [inspectionRetry, setInspectionRetry] = useState(0)
  const [selectedInspectionId, setSelectedInspectionId] = useState(
    initialInspectionId ?? '',
  )

  const [detail, setDetail] = useState<BackendInspectionDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [detailRetry, setDetailRetry] = useState(0)

  const [selectedDetectionId, setSelectedDetectionId] = useState<string | null>(
    null,
  )
  const [report, setReport] = useState<DetectionReport | null>(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [reportError, setReportError] = useState('')
  const [reportRetry, setReportRetry] = useState(0)
  const [agentGenerating, setAgentGenerating] = useState(false)
  const [batchStatus, setBatchStatus] = useState('')
  const [batchStatuses, setBatchStatuses] = useState<Record<string, DetectionAgentReportItem>>({})

  useEffect(() => {
    let active = true
    setInspectionsLoading(true)
    setInspectionsError('')

    getInspectionsApi()
      .then(items => {
        if (!active) return
        setInspections(items)
        if (items.length > 0) {
          setSelectedInspectionId(current => current || items[0].id)
        }
      })
      .catch(error => {
        if (!active) return
        setInspectionsError(
          describeError(error, 'Inspections could not be loaded.'),
        )
      })
      .finally(() => {
        if (active) setInspectionsLoading(false)
      })

    return () => {
      active = false
    }
  }, [inspectionRetry])

  useEffect(() => {
    if (!selectedInspectionId) {
      setDetail(null)
      return
    }

    let active = true
    setDetailLoading(true)
    setDetailError('')
    setDetail(null)
    setSelectedDetectionId(null)
    setReport(null)
    setReportError('')
    setBatchStatus('')
    setBatchStatuses({})

    getInspectionDetailApi(selectedInspectionId)
      .then(result => {
        if (!active) return
        setDetail(result)
      })
      .catch(error => {
        if (!active) return
        setDetailError(
          describeError(error, 'Inspection detail could not be loaded.'),
        )
      })
      .finally(() => {
        if (active) setDetailLoading(false)
      })

    return () => {
      active = false
    }
  }, [selectedInspectionId, detailRetry])

  useEffect(() => {
    if (!selectedInspectionId || !selectedDetectionId) return

    let active = true
    setReportLoading(true)
    setReportError('')
    setReport(null)

    getDetectionReportApi(selectedInspectionId, selectedDetectionId)
      .then(result => {
        if (!active) return
        setReport(result)
      })
      .catch(error => {
        if (!active) return
        setReportError(
          describeError(error, 'Detection report could not be loaded.'),
        )
      })
      .finally(() => {
        if (active) setReportLoading(false)
      })

    return () => {
      active = false
    }
  }, [selectedInspectionId, selectedDetectionId, reportRetry])

  // Preselect the detection the user opened this report from (e.g. the
  // InspectionDetail detections table), once its inspection detail loads.
  useEffect(() => {
    if (!initialDetectionId || !detail) return
    if (detail.detections.some(detection => detection.id === initialDetectionId)) {
      setSelectedDetectionId(initialDetectionId)
    }
  }, [detail, initialDetectionId])

  const mediaNames = useMemo(() => {
    const map = new Map<string, string>()
    detail?.media?.forEach(item => {
      map.set(item.id, item.filename || item.path || 'Media')
    })
    return map
  }, [detail])

  const detections = detail?.detections ?? []

  return (
    <div className="space-y-5">
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-2 text-sm font-medium text-blue-600 hover:text-blue-800"
        >
          <span aria-hidden="true">←</span> Back to inspection
        </button>
      )}
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">
          Detection Reports
        </h1>
        <p className="mt-1 text-sm text-slate-500">
          Open the generated report for each detection, including its
          observation, compliance interpretation, policy reference, and linked
          evidence.
        </p>
      </header>

      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0 flex-1">
            <label
              className="block text-xs font-semibold uppercase tracking-wide text-slate-500"
              htmlFor="detection-report-inspection"
            >
              Inspection
            </label>
            <select
              id="detection-report-inspection"
              value={selectedInspectionId}
              onChange={event => setSelectedInspectionId(event.target.value)}
              disabled={inspectionsLoading || inspections.length === 0}
              className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 disabled:bg-slate-100"
            >
              {inspections.length === 0 && (
                <option value="">
                  {inspectionsLoading ? 'Loading inspections…' : 'No inspections'}
                </option>
              )}
              {inspections.map(item => (
                <option key={item.id} value={item.id}>
                  {item.site_name || 'Site'} · {item.id.slice(0, 8)} ·{' '}
                  {item.status}
                </option>
              ))}
            </select>
          </div>
          {selectedInspectionId && detections.length > 0 && (
            <button
              type="button"
              disabled={agentGenerating}
              onClick={() => {
                setAgentGenerating(true)
                setBatchStatus('')
                generateInspectionDetectionReportsApi(selectedInspectionId)
                  .then(res => {
                    const nextMap: Record<string, DetectionAgentReportItem> = {}
                    for (const item of res.items || []) {
                      nextMap[item.detection_id] = item
                    }
                    setBatchStatuses(nextMap)
                    setBatchStatus(
                      `Generated ${res.generated_count}/${res.eligible_count} eligible detection report(s)` +
                        (res.skipped_count ? ` · ${res.skipped_count} skipped` : '') +
                        (res.uncertain_count ? ` · ${res.uncertain_count} uncertain` : '') +
                        (res.failed_count ? ` · ${res.failed_count} failed` : '') +
                        '.',
                    )
                    if (!selectedDetectionId && res.items && res.items.length > 0) {
                      setSelectedDetectionId(res.items[0].detection_id)
                    } else if (selectedDetectionId) {
                      setReportRetry(v => v + 1)
                    }
                  })
                  .catch(err => setBatchStatus(describeError(err, 'Batch generation failed.')))
                  .finally(() => setAgentGenerating(false))
              }}
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-slate-800 disabled:opacity-50"
            >
              {agentGenerating ? 'Generating…' : 'Generate all eligible reports'}
            </button>
          )}
        </div>
        {batchStatus && (
          <p
            className={`mt-2.5 rounded-lg border px-3 py-1.5 text-xs font-medium ${
              batchStatus.includes('failed') || batchStatus.includes('uncertain')
                ? 'border-amber-200 bg-amber-50 text-amber-800'
                : 'border-emerald-200 bg-emerald-50 text-emerald-800'
            }`}
          >
            {batchStatus}
          </p>
        )}
      </div>

      {inspectionsError && (
        <div
          role="alert"
          className="flex flex-col items-start gap-3 rounded-xl border border-rose-300 bg-rose-50 px-5 py-4 text-sm text-rose-900"
        >
          <p>{inspectionsError}</p>
          <button
            type="button"
            onClick={() => setInspectionRetry(value => value + 1)}
            className="rounded-md border border-rose-400 bg-white px-3 py-1 text-xs font-semibold text-rose-900 hover:bg-rose-100"
          >
            Retry inspections
          </button>
        </div>
      )}

      {!inspectionsLoading && !inspectionsError && inspections.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
          No inspections are available for your sites yet.
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[320px_minmax(0,1fr)]">
        <aside className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Detections</h2>
            <span className="text-xs text-slate-500">
              {detections.length} found
            </span>
          </div>

          {detailLoading && (
            <div
              role="status"
              className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-6 text-center text-sm text-slate-500"
            >
              Loading detections…
            </div>
          )}

          {detailError && (
            <div
              role="alert"
              className="flex flex-col items-start gap-3 rounded-xl border border-rose-300 bg-rose-50 px-4 py-4 text-sm text-rose-900"
            >
              <p>{detailError}</p>
              <button
                type="button"
                onClick={() => setDetailRetry(value => value + 1)}
                className="rounded-md border border-rose-400 bg-white px-3 py-1 text-xs font-semibold text-rose-900 hover:bg-rose-100"
              >
                Retry detections
              </button>
            </div>
          )}

          {!detailLoading && !detailError && detail && (
            <DetectionList
              detections={detections}
              mediaNames={mediaNames}
              selectedId={selectedDetectionId}
              batchStatuses={batchStatuses}
              onSelect={detection => {
                setSelectedDetectionId(detection.id)
              }}
            />
          )}
        </aside>

        <div>
          <ReportPanel
            report={report}
            loading={reportLoading}
            error={reportError}
            onRetry={() => setReportRetry(value => value + 1)}
            onOpenReviewQueue={onOpenReviewQueue}
            generating={agentGenerating}
            onGenerateAgentReport={() => {
              if (!selectedInspectionId || !selectedDetectionId) return
              setAgentGenerating(true)
              generateDetectionAgentReportApi(selectedInspectionId, selectedDetectionId)
                .then(res => {
                  setBatchStatuses(prev => ({ ...prev, [res.detection_id]: res }))
                  if (res.report) setReport(res.report)
                  else setReportRetry(v => v + 1)
                })
                .catch(err => setReportError(describeError(err, 'Agent report generation failed.')))
                .finally(() => setAgentGenerating(false))
            }}
          />
        </div>
      </div>
    </div>
  )
}
