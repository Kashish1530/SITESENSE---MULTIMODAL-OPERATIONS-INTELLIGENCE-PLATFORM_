import type {
  DetectionReportEvidence,
  DetectionReportCompliance,
} from '../api/client'

export type ReportStatusMeta = {
  label: string
  description: string
  tone: 'complete' | 'missing' | 'error'
}

const STATUS_META: Record<string, ReportStatusMeta> = {
  complete: {
    label: 'Complete',
    description: 'Observation, compliance interpretation, and evidence are available.',
    tone: 'complete',
  },
  missing_finding: {
    label: 'Missing report',
    description:
      'No compliance finding references this detection yet, so the interpretation is unavailable.',
    tone: 'missing',
  },
  missing_evidence: {
    label: 'Missing evidence',
    description:
      'The compliance finding exists, but no renderable image or video evidence is attached.',
    tone: 'missing',
  },
}

export function getReportStatusMeta(status: string): ReportStatusMeta {
  return (
    STATUS_META[status] ?? {
      label: 'Unknown status',
      description: 'The backend returned an unrecognised report status.',
      tone: 'error',
    }
  )
}

export function formatConfidence(confidence: number): string {
  if (!Number.isFinite(confidence)) return 'Unavailable'
  const bounded = Math.min(Math.max(confidence, 0), 1)
  return `${(bounded * 100).toFixed(1)}%`
}

export function humanizeClass(classname: string): string {
  const cleaned = (classname || '').replace(/_/g, ' ').trim()
  if (!cleaned) return 'Unknown object'
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1)
}

export function getRecommendationSourceLabel(source: string): string {
  switch (source) {
    case 'rule_parameters':
      return 'Rule configuration'
    case 'system_default':
      return 'System recommendation'
    default:
      return 'Source unavailable'
  }
}

export function getComplianceTone(
  compliance?: DetectionReportCompliance | null,
): 'pass' | 'fail' | 'review' | 'none' {
  const status = (compliance?.status || '').toLowerCase()
  if (status === 'pass' || status === 'fail' || status === 'review') {
    return status
  }
  return 'none'
}

export type BboxPercent = {
  left: number
  top: number
  width: number
  height: number
}

/**
 * Convert absolute pixel bounding boxes to percentage positions so the overlay
 * scales with the rendered image without needing its display size.
 */
export function scaleBboxToPercent(
  bbox: number[] | null | undefined,
  naturalWidth: number,
  naturalHeight: number,
): BboxPercent | null {
  if (!Array.isArray(bbox) || bbox.length < 4) return null
  if (!Number.isFinite(naturalWidth) || !Number.isFinite(naturalHeight)) {
    return null
  }
  if (naturalWidth <= 0 || naturalHeight <= 0) return null

  const [x1, y1, x2, y2] = bbox
  if (![x1, y1, x2, y2].every(Number.isFinite)) return null

  const left = Math.min(x1, x2)
  const top = Math.min(y1, y2)
  const right = Math.max(x1, x2)
  const bottom = Math.max(y1, y2)

  const clamp = (value: number) => Math.min(Math.max(value, 0), 100)

  return {
    left: clamp((left / naturalWidth) * 100),
    top: clamp((top / naturalHeight) * 100),
    width: clamp(((right - left) / naturalWidth) * 100),
    height: clamp(((bottom - top) / naturalHeight) * 100),
  }
}

export function getEvidenceFallbackMessage(
  evidence?: DetectionReportEvidence | null,
): string {
  if (!evidence) {
    return 'No evidence media is linked to this detection.'
  }
  if (!['image', 'video'].includes(evidence.media_type)) {
    return 'The linked media is a document, so there is no image or video frame to display.'
  }
  return 'The annotated and original evidence files could not be loaded.'
}
