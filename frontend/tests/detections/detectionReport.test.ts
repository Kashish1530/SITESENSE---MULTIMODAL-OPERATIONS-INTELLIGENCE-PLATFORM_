import { describe, expect, it } from 'vitest'

import {
  formatConfidence,
  getComplianceTone,
  getEvidenceFallbackMessage,
  getRecommendationSourceLabel,
  getReportStatusMeta,
  humanizeClass,
  scaleBboxToPercent,
} from '../../src/detections/detectionReport'

describe('detection report helpers', () => {
  it('maps every report status to explicit copy', () => {
    expect(getReportStatusMeta('complete').tone).toBe('complete')
    expect(getReportStatusMeta('missing_finding').label).toBe('Missing report')
    expect(getReportStatusMeta('missing_evidence').label).toBe('Missing evidence')
    expect(getReportStatusMeta('mystery').tone).toBe('error')
  })

  it('formats and clamps confidence values', () => {
    expect(formatConfidence(0.8734)).toBe('87.3%')
    expect(formatConfidence(1.4)).toBe('100.0%')
    expect(formatConfidence(-1)).toBe('0.0%')
    expect(formatConfidence(Number.NaN)).toBe('Unavailable')
  })

  it('humanizes class names', () => {
    expect(humanizeClass('safety_helmet')).toBe('Safety helmet')
    expect(humanizeClass('')).toBe('Unknown object')
  })

  it('labels recommendation sources', () => {
    expect(getRecommendationSourceLabel('rule_parameters')).toBe(
      'Rule configuration',
    )
    expect(getRecommendationSourceLabel('system_default')).toBe(
      'System recommendation',
    )
    expect(getRecommendationSourceLabel('other')).toBe('Source unavailable')
  })

  it('maps compliance status to a tone', () => {
    expect(getComplianceTone({ status: 'pass' })).toBe('pass')
    expect(getComplianceTone({ status: 'fail' })).toBe('fail')
    expect(getComplianceTone({ status: 'review' })).toBe('review')
    expect(getComplianceTone(null)).toBe('none')
  })

  it('scales a bounding box to percentage positions', () => {
    expect(
      scaleBboxToPercent([100, 50, 600, 300], 1000, 500),
    ).toEqual({ left: 10, top: 10, width: 50, height: 50 })
  })

  it('normalizes reversed coordinates and rejects invalid boxes', () => {
    expect(
      scaleBboxToPercent([600, 300, 100, 50], 1000, 500),
    ).toEqual({ left: 10, top: 10, width: 50, height: 50 })
    expect(scaleBboxToPercent([1, 2, 3], 1000, 500)).toBeNull()
    expect(scaleBboxToPercent([1, 2, 3, 4], 0, 500)).toBeNull()
    expect(scaleBboxToPercent([1, 2, 3, 4], 1000, 500)).not.toBeNull()
  })

  it('describes evidence fallback reasons', () => {
    expect(getEvidenceFallbackMessage(null)).toContain('No evidence media')
    expect(
      getEvidenceFallbackMessage({
        media_id: 'm',
        media_type: 'doc',
        is_annotated: false,
        annotated_available: false,
        original_available: true,
        bbox: [],
      }),
    ).toContain('document')
    expect(
      getEvidenceFallbackMessage({
        media_id: 'm',
        media_type: 'image',
        is_annotated: false,
        annotated_available: false,
        original_available: true,
        bbox: [],
      }),
    ).toContain('could not be loaded')
  })
})
