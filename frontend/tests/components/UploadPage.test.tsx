import { cleanup, render, screen, fireEvent } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as apiClient from '../../src/api/client'
import UploadPage from '../../src/components/upload/UploadPage'
import { DEMO_USERS } from '../../src/data/users'
import { INSPECTIONS } from '../../src/data/inspectionData'

describe('UploadPage component', () => {
    const adminUser = DEMO_USERS.find(u => u.role === 'admin') || DEMO_USERS[0]

    afterEach(() => {
        cleanup()
        vi.restoreAllMocks()
    })

    it('renders all 8 required sections and report generation options', () => {
        render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        // Section 1: Upload Statistics
        expect(screen.getByText('Total Uploads')).toBeInTheDocument()
        expect(screen.getAllByText('Completed').length).toBeGreaterThan(0)
        expect(screen.getAllByText('Processing').length).toBeGreaterThan(0)
        expect(screen.getAllByText('Failed').length).toBeGreaterThan(0)

        // Section 2: Inspection Details
        expect(screen.getByText('Inspection Details')).toBeInTheDocument()
        expect(screen.getByText(/Site Location/i)).toBeInTheDocument()
        expect(screen.getByText(/Operational Zone/i)).toBeInTheDocument()
        expect(screen.getByText(/Inspection Name \/ Title/i)).toBeInTheDocument()
        expect(screen.getByText(/Inspection Date/i)).toBeInTheDocument()
        expect(screen.getByText(/Camera \/ Capture Source/i)).toBeInTheDocument()

        // Section 3: Upload Files
        expect(screen.getByText('Upload Files')).toBeInTheDocument()
        expect(screen.getByText(/Drag and drop files here to upload/i)).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Browse Files/i })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Capture Photo/i })).toBeInTheDocument()

        // Removed duplicate Recent Uploads & Previous Inspections section (now in Inspections -> All Inspections)
        expect(screen.queryByText('Recent Uploads & Previous Inspections')).not.toBeInTheDocument()

        // Information Panel removed
        expect(screen.queryByText('Information & Upload Instructions')).not.toBeInTheDocument()
        expect(screen.queryByText(/MinIO Object Storage/i)).not.toBeInTheDocument()

        // Final Section: Report Generation removed
        expect(screen.queryByText('Report Generation on All Inspection Points')).not.toBeInTheDocument()
        expect(screen.queryByText(/1\. Select Report Type/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/2\. Output Format/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/3\. Target Scope/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/Generate Official Report on All Points/i)).not.toBeInTheDocument()
    })

    it('does not render the removed report generation section', async () => {
        render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        expect(screen.queryByText(/Generate Official Report on All Points/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/Open Report Viewer/i)).not.toBeInTheDocument()
    })

    it('enlarges uploaded photos, videos, and docs and allows swapping across all selected files', async () => {
        vi.spyOn(URL, 'createObjectURL')
            .mockReturnValueOnce('blob:mock-upload-image-1')
            .mockReturnValueOnce('blob:mock-upload-video-2')
            .mockReturnValueOnce('blob:mock-upload-pdf-3')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const { container } = render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        expect(fileInput).not.toBeNull()

        const file1 = new File(['fake-image-1'], 'helmet-check.png', {
            type: 'image/png',
        })
        const file2 = new File(['fake-video-2'], 'dock-camera.mp4', {
            type: 'video/mp4',
        })
        const file3 = new File(['%PDF-1.4'], 'audit-checklist.pdf', {
            type: 'application/pdf',
        })
        fireEvent.change(fileInput, { target: { files: [file1, file2, file3] } })

        const enlargePdfBtn = await screen.findByRole('button', {
            name: 'Enlarge audit-checklist.pdf',
        })
        fireEvent.click(enlargePdfBtn)

        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of audit-checklist.pdf',
            }),
        ).toBeInTheDocument()
        expect(screen.getByTitle('PDF preview of audit-checklist.pdf')).toBeInTheDocument()
        expect(screen.getByText('3 / 3')).toBeInTheDocument()

        // Swap to video via Previous button
        fireEvent.click(screen.getByRole('button', { name: 'Previous photo' }))
        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of dock-camera.mp4',
            }),
        ).toBeInTheDocument()
        expect(screen.getByLabelText('Video player for dock-camera.mp4')).toBeInTheDocument()
        expect(screen.getByText('2 / 3')).toBeInTheDocument()

        // Swap to photo via Previous button
        fireEvent.click(screen.getByRole('button', { name: 'Previous photo' }))
        expect(
            await screen.findByRole('dialog', {
                name: 'Enlarged preview of helmet-check.png',
            }),
        ).toBeInTheDocument()
        expect(screen.getByText('1 / 3')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Close image preview' }))
        expect(
            screen.queryByRole('dialog', { name: 'Enlarged preview of helmet-check.png' }),
        ).not.toBeInTheDocument()
    })

    it('calls createInspectionApi and batchUploadMediaApi and reports indexed document chunks', async () => {
        const siteUuid = '3591c762-1cb9-4fd4-9be0-f15ca5514c64'
        const inspUuid = 'bbf7b0ef-013e-4fbb-8f97-5749900a72e7'

        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: siteUuid, name: 'Site 7 - North Warehouse', code: 'S7', timezone: 'UTC', isActive: true },
        ] as any)
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: inspUuid,
            site_id: siteUuid,
        } as any)
        const batchSpy = vi.spyOn(apiClient, 'batchUploadMediaApi').mockResolvedValue({
            uploaded: [
                {
                    id: 'doc-1',
                    inspection_id: inspUuid,
                    type: 'doc',
                    filename: 'policy.pdf',
                    ocr_summary: { ingested: true, chunks_created: 5, retention_days: 30 },
                },
            ],
            total_uploaded: 1,
            errors: [],
            status: 'completed',
        } as any)

        const { container } = render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        const pdfFile = new File(['%PDF-1.4\ntest content'], 'policy.pdf', { type: 'application/pdf' })
        fireEvent.change(fileInput, { target: { files: [pdfFile] } })

        const uploadBtn = await screen.findByRole('button', { name: /Upload & Process 1 File\(s\)/i })
        fireEvent.click(uploadBtn)

        expect(await screen.findByText(/indexed 5 chunk\(s\) into Neon document_chunks/i, {}, { timeout: 5000 })).toBeInTheDocument()
        expect(createSpy).toHaveBeenCalledTimes(1)
        expect(batchSpy).toHaveBeenCalledWith(
            inspUuid,
            [pdfFile],
            expect.any(Function),
            expect.objectContaining({
                deviceType: expect.any(String),
                capturedAt: expect.any(String),
            }),
        )
    })

    it('clearly labels unauthenticated demo mode instead of claiming PostgreSQL persistence', async () => {
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue(null)
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])

        const { container } = render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        const pdfFile = new File(['%PDF-1.4\ntest content'], 'offline.pdf', { type: 'application/pdf' })
        fireEvent.change(fileInput, { target: { files: [pdfFile] } })

        const uploadBtn = await screen.findByRole('button', { name: /Upload & Process 1 File\(s\)/i })
        fireEvent.click(uploadBtn)

        expect(await screen.findByText(/Demo \/ offline mode: simulated upload/i, {}, { timeout: 5000 })).toBeInTheDocument()
        expect(screen.queryByText(/logged metadata in PostgreSQL/i)).not.toBeInTheDocument()
    })

    it('submits JPG, PNG, MP4, MOV, PDF, and DOCX files together in one batch request', async () => {
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-upload')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: '3591c762-1cb9-4fd4-9be0-f15ca5514c64', name: 'Site 7 - North Warehouse', code: 'S7', timezone: 'UTC', isActive: true },
        ] as any)
        vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: 'bbf7b0ef-013e-4fbb-8f97-5749900a72e7',
            site_id: '3591c762-1cb9-4fd4-9be0-f15ca5514c64',
        } as any)
        const uploadSpy = vi.spyOn(apiClient, 'batchUploadMediaApi').mockResolvedValue({
            uploaded: [
                { id: 'm-jpg', type: 'image', filename: 'photo.jpg' },
                { id: 'm-mov', type: 'video', filename: 'walk.mov' },
                { id: 'm-pdf', type: 'doc', filename: 'permit.pdf' },
                { id: 'm-docx', type: 'doc', filename: 'checklist.docx' },
                { id: 'm-txt', type: 'doc', filename: 'notes.txt' },
                { id: 'm-xlsx', type: 'doc', filename: 'report.xlsx' },
            ],
            total_uploaded: 6,
            errors: [],
            flagged: [],
            status: 'completed',
        } as any)

        const { container } = render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        const jpg = new File(['jpg'], 'photo.jpg', { type: 'image/jpeg' })
        const mov = new File(['mov'], 'walk.mov', { type: 'video/quicktime' })
        const pdf = new File(['%PDF-1.4'], 'permit.pdf', { type: 'application/pdf' })
        const docx = new File(['docx'], 'checklist.docx', {
            type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        })
        const txt = new File(['notes'], 'notes.txt', { type: 'text/plain' })
        const xlsx = new File(['xlsx'], 'report.xlsx', {
            type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })

        fireEvent.change(fileInput, { target: { files: [jpg, mov, pdf, docx, txt, xlsx] } })

        expect(await screen.findByText(/Upload & Process 6 File\(s\)/i)).toBeInTheDocument()
        expect(screen.getByText('checklist.docx')).toBeInTheDocument()
        expect(screen.getByText('walk.mov')).toBeInTheDocument()
        expect(screen.getByText('notes.txt')).toBeInTheDocument()
        expect(screen.getByText('report.xlsx')).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: /Upload & Process 6 File\(s\)/i }))
        await vi.waitFor(() => expect(uploadSpy).toHaveBeenCalledTimes(1))
        expect(uploadSpy.mock.calls[0][1]).toEqual([jpg, mov, pdf, docx, txt, xlsx])
    })

    it('polls queued background job_id via getJobStatusApi until completed and reports chunks', async () => {
        const siteUuid = '3591c762-1cb9-4fd4-9be0-f15ca5514c64'
        const inspUuid = 'bbf7b0ef-013e-4fbb-8f97-5749900a72e7'
        const jobUuid = 'job-99999999-9999-4999-8999-999999999999'

        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: siteUuid, name: 'Site 7 - North Warehouse', code: 'S7', timezone: 'UTC', isActive: true },
        ] as any)
        vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: inspUuid,
            site_id: siteUuid,
        } as any)
        vi.spyOn(apiClient, 'batchUploadMediaApi').mockResolvedValue({
            uploaded: [
                {
                    id: 'doc-1',
                    inspection_id: inspUuid,
                    type: 'doc',
                    filename: 'policy.pdf',
                    ocr_summary: null,
                },
            ],
            total_uploaded: 1,
            errors: [],
            job_id: jobUuid,
            status: 'queued',
        } as any)

        const pollSpy = vi
            .spyOn(apiClient, 'getJobStatusApi')
            .mockResolvedValueOnce({
                id: jobUuid,
                job_type: 'vision_ocr_batch',
                status: 'processing',
                progress: 60,
            })
            .mockResolvedValueOnce({
                id: jobUuid,
                job_type: 'vision_ocr_batch',
                status: 'completed',
                progress: 100,
                result_payload: {
                    total_doc_chunks: 4,
                    items: [
                        {
                            media_id: 'doc-1',
                            filename: 'policy.pdf',
                            media_type: 'doc',
                            ocr_summary: { ingested: true, chunks_created: 4 },
                        },
                    ],
                    errors: [],
                },
            })

        const { container } = render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        const pdfFile = new File(['%PDF-1.4\ntest content'], 'policy.pdf', { type: 'application/pdf' })
        fireEvent.change(fileInput, { target: { files: [pdfFile] } })

        const uploadBtn = await screen.findByRole('button', { name: /Upload & Process 1 File\(s\)/i })
        fireEvent.click(uploadBtn)

        expect(await screen.findByText(/indexed 4 chunk\(s\) into Neon document_chunks/i, {}, { timeout: 6000 })).toBeInTheDocument()
        expect(pollSpy).toHaveBeenCalledWith(jobUuid)
        expect(pollSpy).toHaveBeenCalledTimes(2)
    })

    it('uploads 15 files from a phone-sized viewport with per-file progress bars and recoverable errors', async () => {
        const origInnerWidth = window.innerWidth
        const origInnerHeight = window.innerHeight
        Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 375 })
        Object.defineProperty(window, 'innerHeight', { writable: true, configurable: true, value: 667 })
        window.dispatchEvent(new Event('resize'))

        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-15')
        vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

        const siteUuid = '3591c762-1cb9-4fd4-9be0-f15ca5514c64'
        const inspUuid = 'bbf7b0ef-013e-4fbb-8f97-5749900a72e7'

        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: siteUuid, name: 'Site 7 - North Warehouse', code: 'S7', timezone: 'UTC', isActive: true },
        ] as any)
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: inspUuid,
            site_id: siteUuid,
        } as any)

        // Per-file responses from a single batch allow successful items to
        // complete while failed items remain available for a batch retry.
        const transientFailures = new Set(['06', '07', '08', '09', '10'])
        const attemptsByName = new Map<string, number>()
        const batchSpy = vi
            .spyOn(apiClient, 'batchUploadMediaApi')
            .mockImplementation(async (_inspId, files, onProg) => {
                expect(files.length).toBeGreaterThan(0)
                onProg?.(40)
                const uploaded: Array<{ id: string; type: string; filename: string }> = []
                const errors: Array<{ filename: string; error: string }> = []
                for (const file of files) {
                    const attempt = (attemptsByName.get(file.name) ?? 0) + 1
                    attemptsByName.set(file.name, attempt)
                    if (transientFailures.has(file.name.slice(11, 13)) && attempt === 1) {
                        errors.push({ filename: file.name, error: 'Network connection interrupted' })
                    } else {
                        uploaded.push({ id: `m-${file.name}`, type: 'image', filename: file.name })
                    }
                }
                onProg?.(100)
                return {
                    uploaded,
                    total_uploaded: uploaded.length,
                    errors,
                    flagged: [],
                    status: 'completed',
                }
            })

        try {
            const { container } = render(
                <UploadPage
                    currentUser={adminUser}
                    inspections={INSPECTIONS}
                    evidence={[]}
                    onInspect={vi.fn()}
                    onNavigate={vi.fn()}
                />,
            )

            // Verify phone-friendly camera capture (multiple + environment) & full-width touch buttons
            const cameraInput = container.querySelector('input[capture="environment"]') as HTMLInputElement
            expect(cameraInput).not.toBeNull()
            expect(cameraInput.multiple).toBe(true)

            // Mix 15 valid photos + 1 invalid file to test type validation & one-tap removal
            const valid15 = Array.from({ length: 15 }, (_, idx) =>
                new File([`img-${idx}`], `site-photo-${String(idx + 1).padStart(2, '0')}.jpg`, { type: 'image/jpeg' }),
            )
            const invalidExe = new File(['bad'], 'unsupported.exe', { type: 'application/octet-stream' })

            const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
            fireEvent.change(fileInput, { target: { files: [...valid15, invalidExe] } })

            // Invalid file flagged cleanly and removable in one tap
            expect(screen.getByText('unsupported.exe')).toBeInTheDocument()
            const removeInvalidBtn = await screen.findByRole('button', { name: /Remove Invalid \(1\)/i })
            fireEvent.click(removeInvalidBtn)
            expect(screen.queryByText('unsupported.exe')).not.toBeInTheDocument()

            // Verify all 15 files queued
            expect(await screen.findByRole('button', { name: /Upload & Process 15 File\(s\)/i })).toBeInTheDocument()
            fireEvent.click(screen.getByRole('button', { name: /Upload & Process 15 File\(s\)/i }))

            // Files 1..5 & 11..15 succeed; files 6..10 remain failed & recoverable with progress bars + Retry
            const retryAllBtn = await screen.findByRole('button', { name: /Retry Failed \(5\)/i }, { timeout: 6000 })
            expect(retryAllBtn).toBeInTheDocument()
            expect(screen.getByRole('button', { name: 'Retry site-photo-06.jpg' })).toBeInTheDocument()
            expect(screen.getByRole('progressbar', { name: 'Upload progress for site-photo-06.jpg' })).toBeInTheDocument()
            expect(createSpy).toHaveBeenCalledTimes(1)

            // Retry the 5 failed files cleanly
            fireEvent.click(retryAllBtn)
            expect(await screen.findByText(/Successfully uploaded 5 file\(s\)/i, {}, { timeout: 6000 })).toBeInTheDocument()
            // One initial batch request and one request for the five retries.
            expect(batchSpy).toHaveBeenCalledTimes(2)
            expect(batchSpy.mock.calls[0][1]).toHaveLength(15)
            expect(batchSpy.mock.calls[1][1]).toHaveLength(5)
            expect(createSpy).toHaveBeenCalledTimes(1)
        } finally {
            Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: origInnerWidth })
            Object.defineProperty(window, 'innerHeight', { writable: true, configurable: true, value: origInnerHeight })
        }
    }, 15000)

    it('renders only required upload sections (Inspection Details and Upload Files) for managers', () => {
        const managerUser = DEMO_USERS.find(u => u.role === 'manager')!

        render(
            <UploadPage
                currentUser={managerUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />,
        )

        expect(screen.getByRole('button', { name: /Reset Form/i })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Go to Reports/i })).toBeInTheDocument()
        expect(screen.getByText('Total Uploads')).toBeInTheDocument()
        expect(screen.getByText('Inspection Details')).toBeInTheDocument()
        expect(screen.getByText('Upload Files')).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Browse Files/i })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Capture Photo/i })).toBeInTheDocument()

        expect(screen.queryByText('Information & Upload Instructions')).not.toBeInTheDocument()
        expect(screen.queryByText('Report Generation on All Inspection Points')).not.toBeInTheDocument()
    })

    it('limits an employee site selector to their permitted site', () => {
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue(null)
        const employee = {
            ...DEMO_USERS.find(u => u.role === 'employee')!,
            siteId: 'SITE-001',
            siteIds: undefined,
        }

        const { container } = render(
            <UploadPage
                currentUser={employee}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />,
        )

        const siteSelect = Array.from(container.querySelectorAll('select')).find(s =>
            Array.from(s.options).some(o => o.value === 'SITE-001'),
        ) as HTMLSelectElement
        expect(siteSelect).toBeTruthy()
        expect(Array.from(siteSelect.options).map(o => o.value)).toEqual(['SITE-001'])
    })

    it('never attaches an upload to another site\u2019s inspection', async () => {
        const permittedSite = '3591c762-1cb9-4fd4-9be0-f15ca5514c64'
        const otherSite = '11111111-2222-3333-4444-555555555555'
        const otherInspection = 'bbf7b0ef-013e-4fbb-8f97-5749900a72e7'
        const createdInspection = '22222222-3333-4444-5555-666666666666'
        const employee = {
            ...DEMO_USERS.find(u => u.role === 'employee')!,
            siteId: permittedSite,
            siteIds: [permittedSite],
        }

        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: permittedSite, name: 'Permitted Site' },
        ] as any)
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: createdInspection,
            site_id: permittedSite,
        } as any)
        const batchSpy = vi.spyOn(apiClient, 'batchUploadMediaApi').mockResolvedValue({
            uploaded: [{ id: 'm-1', inspection_id: createdInspection, type: 'doc', filename: 'policy.pdf', ocr_summary: { chunks_created: 2 } }],
            total_uploaded: 1,
            errors: [],
            status: 'completed',
        } as any)

        const { container } = render(
            <UploadPage
                currentUser={employee}
                inspections={[
                    { ...INSPECTIONS[0], id: otherInspection, siteId: otherSite },
                ]}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />,
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        fireEvent.change(fileInput, {
            target: { files: [new File(['%PDF-1.4'], 'policy.pdf', { type: 'application/pdf' })] },
        })
        fireEvent.click(await screen.findByRole('button', { name: /Upload & Process 1 File\(s\)/i }))

        await vi.waitFor(() => expect(batchSpy).toHaveBeenCalled())
        expect(createSpy).toHaveBeenCalledWith(permittedSite, expect.anything())
        expect(batchSpy.mock.calls[0][0]).toBe(createdInspection)
        expect(batchSpy.mock.calls[0][0]).not.toBe(otherInspection)
    })

    it('errors instead of substituting another site when the selected non-UUID site has no remote match', async () => {
        const employee = {
            ...DEMO_USERS.find(u => u.role === 'employee')!,
            siteId: 'SITE-001',
            siteIds: undefined,
        }
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([] as any)
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi')
        const batchSpy = vi.spyOn(apiClient, 'batchUploadMediaApi')

        const { container } = render(
            <UploadPage
                currentUser={employee}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />,
        )

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        fireEvent.change(fileInput, {
            target: { files: [new File(['%PDF-1.4'], 'policy.pdf', { type: 'application/pdf' })] },
        })
        fireEvent.click(await screen.findByRole('button', { name: /Upload & Process 1 File\(s\)/i }))

        expect(
            await screen.findByText(/No registered facility site found to attach this upload to\./i),
        ).toBeInTheDocument()
        expect(createSpy).not.toHaveBeenCalled()
        expect(batchSpy).not.toHaveBeenCalled()
    })

    it('accepts multi-format files (photo, video, PDF, DOCX) and passes GPS & capture metadata in one batch', async () => {
        const siteUuid = '11111111-1111-4111-8111-111111111111'
        const inspUuid = '22222222-2222-4222-8222-222222222222'
        const scopedAdmin = {
            ...adminUser,
            siteId: siteUuid,
            siteIds: [siteUuid],
        }
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getZonesApi').mockResolvedValue([] as any)
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi').mockResolvedValue({
            id: inspUuid,
            site_id: siteUuid,
        } as any)
        const batchSpy = vi.spyOn(apiClient, 'batchUploadMediaApi').mockResolvedValue({
            uploaded: [
                { id: 'm1', type: 'image', filename: 'site.jpg' },
                { id: 'm2', type: 'video', filename: 'clip.mov' },
                { id: 'm3', type: 'doc', filename: 'audit.pdf' },
                { id: 'm4', type: 'doc', filename: 'notes.docx' },
            ],
            total_uploaded: 4,
            errors: [],
            flagged: [],
            status: 'completed',
        } as any)

        const { container } = render(
            <UploadPage
                currentUser={scopedAdmin}
                inspections={[{ ...INSPECTIONS[0], id: inspUuid, siteId: siteUuid }]}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />,
        )

        fireEvent.change(screen.getByLabelText('GPS Latitude'), { target: { value: '19.0760' } })
        fireEvent.change(screen.getByLabelText('GPS Longitude'), { target: { value: '72.8777' } })

        const fileInput = container.querySelector('input[type="file"][multiple]') as HTMLInputElement
        fireEvent.change(fileInput, {
            target: {
                files: [
                    new File(['img'], 'site.jpg', { type: 'image/jpeg' }),
                    new File(['vid'], 'clip.mov', { type: 'video/quicktime' }),
                    new File(['%PDF-1.4'], 'audit.pdf', { type: 'application/pdf' }),
                    new File(['docx'], 'notes.docx', {
                        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    }),
                ],
            },
        })

        fireEvent.click(await screen.findByRole('button', { name: /Upload & Process 4 File\(s\)/i }))
        await vi.waitFor(() => expect(batchSpy).toHaveBeenCalled())

        expect(createSpy).not.toHaveBeenCalled()
        expect(batchSpy.mock.calls[0][1]).toHaveLength(4)
        expect(batchSpy.mock.calls[0][3]).toEqual(
            expect.objectContaining({
                gpsLatitude: 19.076,
                gpsLongitude: 72.8777,
                capturedAt: expect.stringMatching(/^\d{4}-\d{2}-\d{2}T/),
            }),
        )
    })
})
