import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import EmployeeDashboard from '../../src/components/dashboard/EmployeeDashboard'
import * as apiClient from '../../src/api/client'
import { DEMO_USERS, getPermittedSiteIds } from '../../src/data/users'
import { INSPECTIONS } from '../../src/data/inspectionData'
import type { InspectionRecord } from '../../src/inspections/types'

afterEach(cleanup)

const fieldSupervisor = DEMO_USERS.find(u => u.role === 'employee')!

describe('Field Supervisor Dashboard (EmployeeDashboard)', () => {
    it('renders the 4 KPI cards, Start New Inspection, Upload Steps, Recent Inspections, and Site Quick Info', () => {
        const onNavigate = vi.fn()

        render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={INSPECTIONS}
                onNavigate={onNavigate}
            />,
        )

        const metricsRegion = screen.getByRole('region', {
            name: 'Field Supervisor Inspection Metrics',
        })
        expect(within(metricsRegion).getByText('My Inspections')).toBeInTheDocument()
        expect(within(metricsRegion).getByText('Processing')).toBeInTheDocument()
        expect(within(metricsRegion).getByText('Completed')).toBeInTheDocument()
        expect(within(metricsRegion).getByText('Action Required')).toBeInTheDocument()

        expect(screen.getByText('Start New Inspection')).toBeInTheDocument()
        expect(screen.getByText('Click to Upload')).toBeInTheDocument()
        expect(screen.getByText('Upload Steps')).toBeInTheDocument()
        expect(screen.getByText('Select Site')).toBeInTheDocument()
        expect(screen.getByText('Upload Media')).toBeInTheDocument()
        expect(screen.getByText('Add Details')).toBeInTheDocument()
        expect(screen.getByText('Submit')).toBeInTheDocument()

        expect(screen.getByText('Recent Inspections')).toBeInTheDocument()
        expect(screen.getByText('Site Quick Info')).toBeInTheDocument()
        expect(screen.getByText('Compliance:')).toBeInTheDocument()
    })

    it('navigates to Intelligence Chat when Open Chat is clicked', () => {
        const onNavigate = vi.fn()

        render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={INSPECTIONS}
                onNavigate={onNavigate}
            />,
        )

        fireEvent.click(screen.getByRole('button', { name: /Open Chat/i }))
        expect(onNavigate).toHaveBeenCalledWith('Intelligence Chat')
    })

    it('opens the embedded AI Agent Chatbot drawer when launcher is clicked', () => {
        const onNavigate = vi.fn()

        render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={INSPECTIONS}
                onNavigate={onNavigate}
            />,
        )

        const launcher = screen.getByRole('button', { name: 'Open Field AI Agent Chatbot' })
        // Mobile: circle icon-only launcher (label hidden below sm)
        expect(launcher.className).toContain('max-sm:h-14')
        expect(launcher.className).toContain('max-sm:w-14')
        expect(screen.getByText('Ask SiteSense AI Agent').className).toContain('max-sm:hidden')
        fireEvent.click(launcher)

        expect(
            screen.getByRole('dialog', { name: 'SiteSense AI Agent Chatbot' }),
        ).toBeInTheDocument()
        expect(screen.getByText('SiteSense AI Agent')).toBeInTheDocument()
        expect(
            screen.getByPlaceholderText('Ask AI Agent about PPE, zones, or media...'),
        ).toBeInTheDocument()
    })

    it('helper: explicit siteIds wins (including empty), siteId is only a fallback', () => {
        expect(getPermittedSiteIds({ siteId: 'SITE-001', siteIds: undefined })).toEqual(['SITE-001'])
        expect(getPermittedSiteIds({ siteId: 'SITE-001', siteIds: ['SITE-001', 'SITE-002'] })).toEqual(['SITE-001', 'SITE-002'])
        expect(getPermittedSiteIds({ siteId: 'SITE-001', siteIds: [] })).toEqual([])
        expect(getPermittedSiteIds({ siteId: null, siteIds: undefined })).toEqual([])
        expect(getPermittedSiteIds({ siteId: ' SITE-001 ', siteIds: [' SITE-002 ', 'SITE-002'] })).toEqual(['SITE-002'])
    })

    it('restricts site selector and inspections to the assigned site', () => {
        const user = { ...fieldSupervisor, siteId: 'SITE-001', siteIds: undefined }
        const mk = (id: string, title: string, siteId: string, assignedToUserId: string): InspectionRecord => ({
            ...INSPECTIONS[0],
            id,
            title,
            siteId,
            assignedToUserId,
        })
        render(
            <EmployeeDashboard
                currentUser={user}
                inspections={[
                    mk('INS-9001', 'Mine At Site One', 'SITE-001', user.id),
                    mk('INS-9002', 'Other At Site Two', 'SITE-002', 'USER-999'),
                    mk('INS-9003', 'Teammate At Site One', 'SITE-001', 'USER-999'),
                ]}
                onNavigate={vi.fn()}
            />,
        )

        const select = screen.getByLabelText('Select inspection site') as HTMLSelectElement
        expect(Array.from(select.options).map(o => o.value)).toEqual(['SITE-001'])
        expect(screen.getByText('INS-9001')).toBeInTheDocument()
        expect(screen.queryByText('INS-9003')).not.toBeInTheDocument()
        expect(screen.queryByText('INS-9002')).not.toBeInTheDocument()
    })

    it('includes all permitted sites when siteIds has multiple assignments and still isolates assigned tasks', () => {
        const user = { ...fieldSupervisor, siteId: 'SITE-001', siteIds: ['SITE-001', 'SITE-002'] }
        const mk = (id: string, title: string, siteId: string, assignedToUserId = user.id): InspectionRecord => ({
            ...INSPECTIONS[0],
            id,
            title,
            siteId,
            assignedToUserId,
        })
        render(
            <EmployeeDashboard
                currentUser={user}
                inspections={[
                    mk('INS-9001', 'At Site One', 'SITE-001', user.id),
                    mk('INS-9002', 'At Site Two', 'SITE-002', user.id),
                    mk('INS-9003', 'Teammate At Site Two', 'SITE-002', 'USER-999'),
                ]}
                onNavigate={vi.fn()}
            />,
        )

        const select = screen.getByLabelText('Select inspection site') as HTMLSelectElement
        expect(Array.from(select.options).map(o => o.value)).toEqual(['SITE-001', 'SITE-002'])
        expect(screen.getByText('INS-9002')).toBeInTheDocument()
        expect(screen.queryByText('INS-9003')).not.toBeInTheDocument()
    })

    it('blocks creation and shows no sites when the employee has no assignments', () => {
        const createSpy = vi.spyOn(apiClient, 'createInspectionApi')
        const batchSpy = vi.spyOn(apiClient, 'batchUploadMediaApi')
        const user = { ...fieldSupervisor, siteId: null, siteIds: undefined }
        render(
            <EmployeeDashboard
                currentUser={user}
                inspections={INSPECTIONS}
                onNavigate={vi.fn()}
            />,
        )

        const select = screen.getByLabelText('Select inspection site') as HTMLSelectElement
        expect(select.options).toHaveLength(0)
        expect(screen.getByText(/No assigned site available/i)).toBeInTheDocument()
        const submit = screen.getByRole('button', { name: /New Inspection/i })
        expect(submit).toBeDisabled()
        fireEvent.click(submit)
        expect(createSpy).not.toHaveBeenCalled()
        expect(batchSpy).not.toHaveBeenCalled()
    })

    it('does not fall back to siteId when siteIds is explicitly empty', () => {
        const user = { ...fieldSupervisor, siteId: 'SITE-001', siteIds: [] as string[] }
        render(
            <EmployeeDashboard
                currentUser={user}
                inspections={INSPECTIONS}
                onNavigate={vi.fn()}
            />,
        )

        const select = screen.getByLabelText('Select inspection site') as HTMLSelectElement
        expect(select.options).toHaveLength(0)
        expect(screen.getByText(/No assigned site available/i)).toBeInTheDocument()
    })

    it('shows an error and creates no local record when quick-create API returns 403', async () => {
        const siteUuid = '3591c762-1cb9-4fd4-9be0-f15ca5514c64'
        const user = { ...fieldSupervisor, siteId: siteUuid, siteIds: [siteUuid] }
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            { id: siteUuid, name: 'Live Site One' },
        ] as any)
        vi.spyOn(apiClient, 'createInspectionApi').mockRejectedValue(
            Object.assign(new Error('Access denied: you are not assigned to this site.'), { status: 403 }),
        )
        const onCreateInspection = vi.fn()

        const { container } = render(
            <EmployeeDashboard
                currentUser={user}
                inspections={[]}
                onNavigate={vi.fn()}
                onCreateInspection={onCreateInspection}
            />,
        )

        sessionStorage.setItem('sitesense_access_token', 'fake-jwt-token')
        const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
        // Wait for the mocked live site list to load before submitting.
        expect(await screen.findByRole('option', { name: 'Live Site One' })).toBeInTheDocument()
        fireEvent.change(fileInput, {
            target: { files: [new File(['x'], 'site.jpg', { type: 'image/jpeg' })] },
        })

        fireEvent.click(await screen.findByRole('button', { name: /Submit 1 File/i }))

        expect(
            await screen.findByText(/Access denied: you are not assigned to this site\./i),
        ).toBeInTheDocument()
        expect(onCreateInspection).not.toHaveBeenCalled()
        expect(screen.queryByText(/AI processing started/i)).not.toBeInTheDocument()
        sessionStorage.removeItem('sitesense_access_token')
    })

    it('renders Recent Inspections as stacked cards on mobile only (table preserved on desktop)', () => {
        const { container } = render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={INSPECTIONS}
                onNavigate={vi.fn()}
            />,
        )

        // Same single DOM serves both layouts: table restyles into cards below lg.
        const table = container.querySelector('table')!
        expect(table.className).toContain('min-w-[560px]')
        expect(table.className).toContain('max-lg:block')
        expect(table.className).toContain('max-lg:min-w-0')
        expect(table.querySelector('thead')!.className).toContain('max-lg:hidden')
        expect(table.querySelector('tbody')!.className).toContain('max-lg:space-y-3')

        const row = table.querySelector('tbody tr')!
        expect(row.className).toContain('max-lg:block')
        expect(row.className).toContain('max-lg:rounded-xl')
        expect(row.className).toContain('max-lg:border')

        const labels = Array.from(row.querySelectorAll('td[data-label]')).map(
            td => td.getAttribute('data-label'),
        )
        expect(labels).toEqual(['Inspection ID', 'Site', 'Uploaded On', 'Status'])
        row.querySelectorAll('td[data-label]').forEach(td => {
            expect(td.className).toContain('max-lg:block')
            expect(td.className).toContain('max-lg:before:content-[attr(data-label)]')
        })

        // Touch-friendly View action inside the mobile card; still opens the modal.
        const viewButton = within(row as HTMLElement).getByRole('button', { name: 'View' })
        expect(viewButton.className).toContain('max-lg:py-2')
        fireEvent.click(viewButton)
        expect(screen.getByRole('dialog', { name: 'Inspection details' })).toBeInTheDocument()
    })

    it('opens inspection details modal when View is clicked', () => {
        const onNavigate = vi.fn()

        render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={INSPECTIONS}
                onNavigate={onNavigate}
            />,
        )

        const viewButtons = screen.getAllByRole('button', { name: 'View' })
        expect(viewButtons.length).toBeGreaterThan(0)

        fireEvent.click(viewButtons[0])
        expect(
            screen.getByRole('dialog', { name: 'Inspection details' }),
        ).toBeInTheDocument()
    })

    it('isolates field inspector dashboard to strictly their own assigned inspections and surfaces task alerts', async () => {
        const onNavigate = vi.fn()
        sessionStorage.setItem('sitesense_access_token', 'fake-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])
        vi.spyOn(apiClient, 'getNotificationsApi').mockResolvedValue({
            items: [
                {
                    id: 'notif-task-1',
                    title: 'New Inspection Task Assigned',
                    message: 'Manager assigned you Bay 1 Safety Audit.',
                    notification_type: 'task_assigned',
                    status: 'unread',
                    is_read: false,
                    created_at: new Date().toISOString(),
                },
            ],
            total: 1,
            unread_count: 1,
        })

        const myTask: InspectionRecord = {
            ...INSPECTIONS[0],
            id: 'INS-9901',
            siteId: fieldSupervisor.siteId || 'SITE-001',
            assignedToUserId: fieldSupervisor.id,
        }
        const coworkerTaskSameSite: InspectionRecord = {
            ...INSPECTIONS[1],
            id: 'INS-9902',
            siteId: fieldSupervisor.siteId || 'SITE-001',
            assignedToUserId: 'USER-OTHER-FIELD',
        }

        render(
            <EmployeeDashboard
                currentUser={fieldSupervisor}
                inspections={[myTask, coworkerTaskSameSite]}
                onNavigate={onNavigate}
            />,
        )

        expect(
            await screen.findByText(/Manager assigned you Bay 1 Safety Audit\./i),
        ).toBeInTheDocument()
        expect(screen.getByText('INS-9901')).toBeInTheDocument()
        expect(screen.queryByText('INS-9902')).not.toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Perform Task' }))
        expect(onNavigate).toHaveBeenCalledWith('My Tasks')
        sessionStorage.removeItem('sitesense_access_token')
    })
})
