import { render, screen, fireEvent } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import * as apiClient from '../../src/api/client'
import UploadPage from '../../src/components/upload/UploadPage'
import { DEMO_USERS } from '../../src/data/users'
import { INSPECTIONS } from '../../src/data/inspectionData'

describe('UploadPage component', () => {
    const adminUser = DEMO_USERS.find(u => u.role === 'admin') || DEMO_USERS[0]

    afterEach(() => {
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

        // Section 8: Information Panel
        expect(screen.getByText('Information & Upload Instructions')).toBeInTheDocument()
        expect(screen.getAllByText(/MinIO Object Storage/i).length).toBeGreaterThan(0)

        // Final Section: Report Generation Options on All Points
        expect(screen.getByText('Report Generation on All Inspection Points')).toBeInTheDocument()
        expect(screen.getByText(/1\. Select Report Type/i)).toBeInTheDocument()
        expect(screen.getByText(/2\. Output Format/i)).toBeInTheDocument()
        expect(screen.getByText(/3\. Target Scope/i)).toBeInTheDocument()
        expect(screen.getAllByText(/Generate Official Report on All Points/i).length).toBeGreaterThan(0)
    })

    it('allows changing report options and compiling report', async () => {
        render(
            <UploadPage
                currentUser={adminUser}
                inspections={INSPECTIONS}
                evidence={[]}
                onInspect={vi.fn()}
                onNavigate={vi.fn()}
            />
        )

        const generateBtn = screen.getAllByText(/Generate Official Report on All Points/i)[0]
        expect(generateBtn).toBeInTheDocument()
        fireEvent.click(generateBtn)

        expect(await screen.findByText(/Compiling All Data Points/i)).toBeInTheDocument()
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
        expect(batchSpy).toHaveBeenCalledWith(inspUuid, [pdfFile], expect.any(Function))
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

    it('accepts JPG, PNG, MP4, MOV, PDF, and DOCX files together in a single batch selection', async () => {
        vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-upload')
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
        const jpg = new File(['jpg'], 'photo.jpg', { type: 'image/jpeg' })
        const mov = new File(['mov'], 'walk.mov', { type: 'video/quicktime' })
        const pdf = new File(['%PDF-1.4'], 'permit.pdf', { type: 'application/pdf' })
        const docx = new File(['docx'], 'checklist.docx', {
            type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        })

        fireEvent.change(fileInput, { target: { files: [jpg, mov, pdf, docx] } })

        expect(await screen.findByText(/Upload & Process 4 File\(s\)/i)).toBeInTheDocument()
        expect(screen.getByText('checklist.docx')).toBeInTheDocument()
        expect(screen.getByText('walk.mov')).toBeInTheDocument()
    })
})
