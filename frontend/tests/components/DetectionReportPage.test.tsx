import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'

import {
  ApiException,
  type BackendInspectionDetail,
  type BackendInspectionItem,
  type DetectionReport,
} from '../../src/api/client'
import DetectionReportPage from '../../src/components/detections/DetectionReportPage'

const apiMocks = vi.hoisted(() => ({
  getInspectionsApi: vi.fn(),
  getInspectionDetailApi: vi.fn(),
  getDetectionReportApi: vi.fn(),
  generateInspectionDetectionReportsApi: vi.fn(),
  generateDetectionAgentReportApi: vi.fn(),
  fetchAnnotatedMediaBlobApi: vi.fn(),
  fetchMediaBlobApi: vi.fn(),
}))

vi.mock('../../src/api/client', async importOriginal => {
  const actual = await importOriginal<typeof import('../../src/api/client')>()
  return {
    ...actual,
    getInspectionsApi: apiMocks.getInspectionsApi,
    getInspectionDetailApi: apiMocks.getInspectionDetailApi,
    getDetectionReportApi: apiMocks.getDetectionReportApi,
    generateInspectionDetectionReportsApi: apiMocks.generateInspectionDetectionReportsApi,
    generateDetectionAgentReportApi: apiMocks.generateDetectionAgentReportApi,
    fetchAnnotatedMediaBlobApi: apiMocks.fetchAnnotatedMediaBlobApi,
    fetchMediaBlobApi: apiMocks.fetchMediaBlobApi,
  }
})

const inspection: BackendInspectionItem = {
  id: 'insp-1',
  site_id: 'site-1',
  site_name: 'Warehouse Site',
  status: 'completed',
  created_at: '2026-12-01T09:00:00.000Z',
}

const detail: BackendInspectionDetail = {
  inspection,
  media: [
    {
      id: 'media-1',
      inspection_id: 'insp-1',
      type: 'image',
      path: 'uploads/site.jpg',
      filename: 'site_camera.jpg',
    },
  ],
  detections: [
    {
      id: 'det-1',
      media_id: 'media-1',
      class_name: 'person',
      bbox: [100, 50, 600, 300],
      confidence: 0.87,
      zone: 'General Site Area',
      frame_no: null,
    },
  ],
  extractions: [],
  findings: [],
}

const report: DetectionReport = {
  detection_id: 'det-1',
  inspection_id: 'insp-1',
  media_id: 'media-1',
  class_name: 'person',
  confidence: 0.87,
  zone: 'General Site Area',
  frame_no: null,
  bbox: [100, 50, 600, 300],
  model_version: 'yolo11s_sitesense_best3',
  created_at: '2026-12-01T09:05:00.000Z',
  observation: 'Detected person at 87.0% confidence. Spatial zone: General Site Area.',
  compliance: {
    finding_id: 'finding-1',
    status: 'fail',
    severity: 'critical',
    rule_id: 'rule-1',
    rule_name: 'Hardhat Mandate on Active Site',
    interpretation:
      '2 of 3 detected worker(s) observed without mandatory safety helmet.',
    policy_reference: 'PPE-001 · Head Protection',
  },
  recommendation: 'Stop work and re-inspect before work resumes.',
  recommendation_source: 'rule_parameters',
  report_status: 'complete',
  message: null,
  evidence: {
    media_id: 'media-1',
    media_type: 'image',
    filename: 'site_camera.jpg',
    mime_type: 'image/jpeg',
    is_annotated: true,
    annotated_available: true,
    original_available: true,
    frame_no: null,
    bbox: [100, 50, 600, 300],
  },
  generated_at: '2026-12-01T09:06:00.000Z',
}

function blob(type = 'image/jpeg') {
  return new Blob(['evidence'], { type })
}

async function selectDetection() {
  const button = await screen.findByRole('button', { name: /Person/i })
  fireEvent.click(button)
}

beforeEach(() => {
  apiMocks.getInspectionsApi.mockReset()
  apiMocks.getInspectionDetailApi.mockReset()
  apiMocks.getDetectionReportApi.mockReset()
  apiMocks.fetchAnnotatedMediaBlobApi.mockReset()
  apiMocks.fetchMediaBlobApi.mockReset()

  apiMocks.getInspectionsApi.mockResolvedValue([inspection])
  apiMocks.getInspectionDetailApi.mockResolvedValue(detail)
  apiMocks.getDetectionReportApi.mockResolvedValue(report)
  apiMocks.fetchAnnotatedMediaBlobApi.mockResolvedValue(blob())
  apiMocks.fetchMediaBlobApi.mockResolvedValue(blob())

  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => 'blob:evidence')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('DetectionReportPage', () => {
  it('renders the page, inspection selector, and detection list', async () => {
    render(<DetectionReportPage />)

    expect(
      screen.getByRole('heading', { name: 'Detection Reports' }),
    ).toBeInTheDocument()

    await waitFor(() => {
      expect(apiMocks.getInspectionDetailApi).toHaveBeenCalledWith('insp-1')
    })

    expect(
      await screen.findByRole('button', { name: /Person/i }),
    ).toBeInTheDocument()
    expect(screen.getByText('site_camera.jpg')).toBeInTheDocument()
    expect(
      screen.getByText('Select a detection to open its generated report.'),
    ).toBeInTheDocument()
  })

  it('opens a detection report with observation, compliance, policy, recommendation, and evidence', async () => {
    render(<DetectionReportPage />)
    await selectDetection()

    expect(
      await screen.findByText(/Detected person at 87.0% confidence/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        '2 of 3 detected worker(s) observed without mandatory safety helmet.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText('PPE-001 · Head Protection')).toBeInTheDocument()
    expect(
      screen.getByText('Stop work and re-inspect before work resumes.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Source: Rule configuration')).toBeInTheDocument()
    expect(screen.getByTestId('detection-report')).toBeInTheDocument()

    expect(apiMocks.getDetectionReportApi).toHaveBeenCalledWith(
      'insp-1',
      'det-1',
    )
    expect(
      await screen.findByAltText('Annotated detection evidence'),
    ).toBeInTheDocument()
  })

  it('shows the explicit missing-report state when no finding is linked', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      compliance: null,
      report_status: 'missing_finding',
      message:
        'No compliance finding references this detection. The detection exists, but its report cannot be completed.',
      recommendation:
        'No compliance finding is linked to this detection. Re-run detection before acting.',
      recommendation_source: 'system_default',
    })

    render(<DetectionReportPage />)
    await selectDetection()

    expect(await screen.findByText('Missing report')).toBeInTheDocument()
    expect(
      screen.getAllByText(/No compliance finding is linked to this detection/)
        .length,
    ).toBeGreaterThan(0)
    expect(
      screen.getAllByText(/No policy reference is available without a linked finding/)
        .length,
    ).toBeGreaterThan(0)
  })

  it('shows the explicit missing-evidence state for non-visual media', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      report_status: 'missing_evidence',
      message:
        'The linked finding is available, but no renderable image or video evidence is attached.',
      evidence: {
        ...report.evidence!,
        media_type: 'doc',
        annotated_available: false,
        is_annotated: false,
      },
    })

    render(<DetectionReportPage />)
    await selectDetection()

    expect(await screen.findByText('Missing evidence')).toBeInTheDocument()
    expect(
      screen.getAllByText(/no renderable image or video evidence/).length,
    ).toBeGreaterThan(0)
    expect(
      await screen.findByText(/linked media is a document/i),
    ).toBeInTheDocument()
  })

  it('shows a failed state and retries the report request', async () => {
    apiMocks.getDetectionReportApi
      .mockRejectedValueOnce(new ApiException(500, 'Server error'))
      .mockResolvedValueOnce(report)

    render(<DetectionReportPage />)
    await selectDetection()

    expect(await screen.findByText('Report failed to load')).toBeInTheDocument()
    expect(screen.getByText('Server error')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Retry report' }))

    expect(
      await screen.findByText(/Detected person at 87.0% confidence/),
    ).toBeInTheDocument()
    expect(apiMocks.getDetectionReportApi).toHaveBeenCalledTimes(2)
  })

  it('maps a 404 to a report-not-found state', async () => {
    apiMocks.getDetectionReportApi.mockRejectedValue(
      new ApiException(404, 'missing'),
    )

    render(<DetectionReportPage />)
    await selectDetection()

    expect(
      await screen.findByText(/Report not found/),
    ).toBeInTheDocument()
  })

  it('maps a 403 to a site-access-denied state', async () => {
    apiMocks.getDetectionReportApi.mockRejectedValue(
      new ApiException(403, 'forbidden'),
    )

    render(<DetectionReportPage />)
    await selectDetection()

    expect(
      await screen.findByText(/Site access denied/),
    ).toBeInTheDocument()
  })

  it('shows an empty detection state', async () => {
    apiMocks.getInspectionDetailApi.mockResolvedValue({
      ...detail,
      detections: [],
    })

    render(<DetectionReportPage />)

    expect(
      await screen.findByText(
        'No detections were produced for this inspection.',
      ),
    ).toBeInTheDocument()
  })

  it('shows an empty inspection state', async () => {
    apiMocks.getInspectionsApi.mockResolvedValue([])

    render(<DetectionReportPage />)

    expect(
      await screen.findByText(
        'No inspections are available for your sites yet.',
      ),
    ).toBeInTheDocument()
  })

  it('falls back to the original media when annotated evidence is unavailable', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      evidence: { ...report.evidence!, annotated_available: false },
    })
    apiMocks.fetchAnnotatedMediaBlobApi.mockRejectedValue(
      new ApiException(404, 'no annotation'),
    )

    render(<DetectionReportPage />)
    await selectDetection()

    expect(
      await screen.findByAltText('Original detection evidence'),
    ).toBeInTheDocument()
    expect(screen.getByText('Original media')).toBeInTheDocument()
  })

  it('renders video evidence with frame metadata', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      frame_no: 42,
      evidence: {
        ...report.evidence!,
        media_type: 'video',
        frame_no: 42,
        annotated_available: false,
      },
    })
    apiMocks.fetchAnnotatedMediaBlobApi.mockRejectedValue(
      new ApiException(404, 'no annotation'),
    )
    apiMocks.fetchMediaBlobApi.mockResolvedValue(blob('video/mp4'))

    render(<DetectionReportPage />)
    await selectDetection()

    expect(
      await screen.findByLabelText('Detection video evidence'),
    ).toBeInTheDocument()
    expect(screen.getByText(/Frame 42/)).toBeInTheDocument()
  })

  it('preselects the given inspection and detection and calls onBack', async () => {
    const onBack = vi.fn()
    render(
      <DetectionReportPage
        initialInspectionId="insp-1"
        initialDetectionId="det-1"
        onBack={onBack}
      />,
    )

    expect(
      await screen.findByText(/Detected person at 87\.0% confidence/),
    ).toBeInTheDocument()
    expect(apiMocks.getDetectionReportApi).toHaveBeenCalledWith('insp-1', 'det-1')

    fireEvent.click(screen.getByRole('button', { name: /Back to inspection/i }))
    expect(onBack).toHaveBeenCalledTimes(1)
  })

  it('seeks video evidence to the detection timestamp on loadedmetadata', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      frame_no: 315,
      evidence: {
        ...report.evidence!,
        media_type: 'video',
        frame_no: 315,
        timestamp_sec: 12.5,
        annotated_available: false,
      },
    })
    apiMocks.fetchMediaBlobApi.mockResolvedValue(blob('video/mp4'))

    render(<DetectionReportPage />)
    await selectDetection()

    const video = (await screen.findByLabelText(
      'Detection video evidence',
    )) as HTMLVideoElement
    Object.defineProperty(video, 'duration', {
      configurable: true,
      value: 60,
    })
    fireEvent.loadedMetadata(video)

    expect(video.currentTime).toBe(12.5)
    expect(screen.getByText(/Frame 315/)).toBeInTheDocument()
    expect(screen.getByText(/12\.50s/)).toBeInTheDocument()
  })

  it('overlays the bounding box once natural image dimensions are known', async () => {
    render(<DetectionReportPage />)
    await selectDetection()

    const image = await screen.findByAltText('Annotated detection evidence')

    Object.defineProperty(image, 'naturalWidth', {
      configurable: true,
      value: 1000,
    })
    Object.defineProperty(image, 'naturalHeight', {
      configurable: true,
      value: 500,
    })
    fireEvent.load(image)

    const overlay = await screen.findByTestId('detection-bbox')
    expect(overlay).toHaveStyle({
      left: '10%',
      top: '10%',
      width: '50%',
      height: '50%',
    })
  })

  it('shows an inline load error when inspection detail fails', async () => {
    apiMocks.getInspectionDetailApi.mockRejectedValue(
      new ApiException(500, 'detail failed'),
    )

    render(<DetectionReportPage />)

    expect(await screen.findByText('detail failed')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Retry detections' }),
    ).toBeInTheDocument()
  })

  it('displays agent policy_reference fallback, Download PDF button, and batch status badges', async () => {
    apiMocks.getDetectionReportApi.mockResolvedValue({
      ...report,
      report_id: 'rep-agent-1',
      site_id: 'site-1',
      policy_reference: 'Site_Safety_Policy.pdf, Page 3',
      agent_run_id: 'run-123',
      trace_id: 'trace-123',
      tools_used: ['analyse_media', 'search_policies', 'generate_detection_report'],
      sources_used: ['media:media-1', 'policy:Site_Safety_Policy.pdf, Page 3'],
      download_url: '/api/v1/reports/files/DET-123.pdf',
      compliance: {
        ...report.compliance!,
        policy_reference: null,
      },
    })
    apiMocks.generateInspectionDetectionReportsApi.mockResolvedValue({
      inspection_id: 'insp-1',
      site_id: 'site-1',
      total_detections: 1,
      eligible_count: 1,
      generated_count: 1,
      skipped_count: 0,
      failed_count: 0,
      items: [
        {
          detection_id: 'det-1',
          inspection_id: 'insp-1',
          site_id: 'site-1',
          eligible: true,
          status: 'generated',
          report_id: 'rep-agent-1',
          policy_reference: 'Site_Safety_Policy.pdf, Page 3',
          tools_used: ['analyse_media', 'search_policies', 'generate_detection_report'],
          sources_used: ['media:media-1'],
        },
      ],
    })

    render(<DetectionReportPage />)
    fireEvent.click(await screen.findByRole('button', { name: /Generate all eligible reports/i }))

    expect(await screen.findByText(/Generated 1\/1 eligible detection report/i)).toBeInTheDocument()
    expect(await screen.findAllByText('Site_Safety_Policy.pdf, Page 3')).toHaveLength(2)
    expect(screen.getByRole('button', { name: /Download PDF/i })).toBeInTheDocument()
    expect(screen.getByText('trace-123')).toBeInTheDocument()
  })
})
