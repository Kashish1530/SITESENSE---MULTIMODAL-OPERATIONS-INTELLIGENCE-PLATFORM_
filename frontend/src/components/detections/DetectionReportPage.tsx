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
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="border-b border-slate-100 px-5 py-3">
        <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      </div>
      <div className="p-5 text-sm text-slate-700">{children}</div>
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
  if (detections.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-500">
        No detections were produced for this inspection.
      </div>
    )
  }

  return (
    <ul className="space-y-2">
      {detections.map(detection => {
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
                  ? 'border-blue-500 bg-blue-50 ring-1 ring-blue-400'
                  : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-slate-800">
                  {humanizeClass(detection.class_name)}
                </span>
                <div className="flex items-center gap-1.5">
                  {batchItem && (
                    <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${badgeTone}`}>
                      {batchItem.status === 'skipped_existing'
                        ? 'generated'
                        : batchItem.status.replace('_', ' ')}
                    </span>
                  )}
                  <span className="text-xs font-semibold text-slate-600">
                    {formatConfidence(detection.confidence)}
                  </span>
                </div>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {detection.zone || 'Zone unavailable'}
                {detection.frame_no !== null &&
                detection.frame_no !== undefined
                  ? ` · Frame ${detection.frame_no}`
                  : ''}
              </p>
              <p className="mt-1 truncate text-xs text-slate-400">
                {mediaNames.get(detection.media_id) || 'Media unavailable'}
              </p>
            </button>
          </li>
        )
      })}
    </ul>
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

  return (
    <div className="space-y-4" data-testid="detection-report">
      <div className="rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">
              {humanizeClass(report.class_name)} detection report
            </h2>
            <p className="mt-1 text-xs text-slate-500">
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
                className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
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
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ${
                STATUS_TONES[status.tone]
              }`}
            >
              {status.label}
            </span>
          </div>
        </div>
        {downloadError && (
          <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
            {downloadError}
          </p>
        )}
        <p className="mt-3 text-sm text-slate-600">{status.description}</p>
        {report.message && (
          <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">
            {report.message}
          </p>
        )}
        {onOpenReviewQueue && (
          <button
            type="button"
            onClick={() => onOpenReviewQueue(report.detection_id)}
            className="mt-3 inline-flex items-center rounded-full bg-amber-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-amber-600"
          >
            Review this detection
          </button>
        )}
      </div>

      <Section title="Observation">
        <p>{report.observation}</p>
        <dl className="mt-3 grid gap-2 text-xs text-slate-500 sm:grid-cols-3">
          <div>
            <dt className="font-semibold text-slate-600">Confidence</dt>
            <dd>{formatConfidence(report.confidence)}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-600">Zone</dt>
            <dd>{report.zone || 'Not recorded'}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-600">Frame</dt>
            <dd>
              {report.frame_no !== null && report.frame_no !== undefined
                ? report.frame_no
                : 'Still image / not recorded'}
            </dd>
          </div>
        </dl>
      </Section>

      <Section title="Compliance interpretation">
        {report.compliance ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                  COMPLIANCE_TONES[complianceTone]
                }`}
              >
                {(report.compliance.status || 'unknown').toUpperCase()}
              </span>
              {report.compliance.severity && (
                <span className="text-xs text-slate-500">
                  Severity: {report.compliance.severity}
                </span>
              )}
            </div>
            <p>
              {report.compliance.interpretation ||
                'No interpretation text was recorded for the linked finding.'}
            </p>
            <p className="text-xs text-slate-500">
              Rule: {report.compliance.rule_name || 'Unnamed rule'}
            </p>
          </div>
        ) : (
          <p className="rounded-lg border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
            No compliance finding is linked to this detection. This is an
            explicit missing-report state, not a pass result.
          </p>
        )}
      </Section>

      <Section title="Policy reference">
        <p>
          {resolvedPolicyRef ||
            'No policy reference is available without a linked finding.'}
        </p>
      </Section>

      <Section title="Recommendation">
        <p>{report.recommendation}</p>
        <p className="mt-2 text-xs text-slate-500">
          Source: {getRecommendationSourceLabel(report.recommendation_source)}
        </p>
      </Section>

      <Section title="Evidence">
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
          <p className="rounded-lg border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
            No evidence media is linked to this detection.
          </p>
        )}
      </Section>

      <Section title="Report metadata">
        <dl className="grid gap-2 text-xs text-slate-500 sm:grid-cols-2">
          <div>
            <dt className="font-semibold text-slate-600">Model version</dt>
            <dd>{report.model_version || 'Not recorded'}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-600">Media ID</dt>
            <dd className="break-all">{report.media_id}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-600">Detection created</dt>
            <dd>{formatDate(report.created_at)}</dd>
          </div>
          <div>
            <dt className="font-semibold text-slate-600">Bounding box</dt>
            <dd>
              {report.bbox.length === 4
                ? `[${report.bbox.join(', ')}]`
                : 'Not recorded'}
            </dd>
          </div>
        </dl>
      </Section>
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
          <dl className="grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
            {report.report_id && (
              <div>
                <dt className="font-semibold text-slate-700">Stored Report ID</dt>
                <dd className="font-mono">{report.report_id}</dd>
              </div>
            )}
            {report.site_id && (
              <div>
                <dt className="font-semibold text-slate-700">Site ID</dt>
                <dd className="font-mono">{report.site_id}</dd>
              </div>
            )}
            {resolvedPolicyRef && (
              <div>
                <dt className="font-semibold text-slate-700">Policy Reference</dt>
                <dd>{resolvedPolicyRef}</dd>
              </div>
            )}
            {report.agent_run_id && (
              <div>
                <dt className="font-semibold text-slate-700">Agent Run ID</dt>
                <dd className="font-mono">{report.agent_run_id}</dd>
              </div>
            )}
            {report.trace_id && (
              <div>
                <dt className="font-semibold text-slate-700">Trace ID</dt>
                <dd className="font-mono">{report.trace_id}</dd>
              </div>
            )}
          </dl>
          {report.tools_used && report.tools_used.length > 0 && (
            <p className="mt-2 text-xs text-slate-600">
              <span className="font-semibold text-slate-700">Tools Used:</span>{' '}
              {report.tools_used.join(', ')}
            </p>
          )}
          {report.sources_used && report.sources_used.length > 0 && (
            <p className="mt-1 text-xs text-slate-600">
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
              className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {agentGenerating ? 'Generating…' : 'Generate all eligible reports'}
            </button>
          )}
        </div>
        {batchStatus && (
          <p className="mt-2 text-xs text-slate-600">{batchStatus}</p>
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
