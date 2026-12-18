import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import ManagerDashboard from '../../src/components/dashboard/ManagerDashboard'
import * as apiClient from '../../src/api/client'
import {
    CORRECTIVE_ACTIONS,
    INSPECTIONS,
    INSPECTION_FINDINGS,
} from '../../src/data/inspectionData'
import { DEMO_USERS } from '../../src/data/users'

afterEach(() => {
    cleanup()
})

const managerUser = DEMO_USERS.find((u) => u.role === 'manager')!

describe('ManagerDashboard', () => {
    it('renders the 5 KPI cards, compliance by site, violation distribution, recent inspections, and quick actions', () => {
        const onNavigate = vi.fn()

        render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={onNavigate}
            />,
        )

        expect(screen.getByRole('heading', { name: 'Manager Dashboard' })).toBeInTheDocument()
        expect(screen.getByText('Overall Compliance')).toBeInTheDocument()
        expect(screen.getByText('Total Violations')).toBeInTheDocument()
        expect(screen.getByText('Inspections')).toBeInTheDocument()
        expect(screen.getByText('Active Sites')).toBeInTheDocument()
        expect(screen.getByText('Pending Approvals')).toBeInTheDocument()

        expect(screen.getByText('Compliance by Site')).toBeInTheDocument()
        expect(screen.getByText('Violation Distribution')).toBeInTheDocument()
        expect(screen.getByText('Recent Inspections')).toBeInTheDocument()
        expect(screen.getByText('Quick Actions')).toBeInTheDocument()

        // Preserved team overview sections
        expect(screen.getByText('Team Overview')).toBeInTheDocument()
        expect(screen.getByText('Team Members')).toBeInTheDocument()
        expect(screen.getByText('My Employees')).toBeInTheDocument()
        expect(screen.getByText('Team Tasks')).toBeInTheDocument()
        expect(screen.getByText('Team Activity')).toBeInTheDocument()

        // Quick Actions & View All navigation
        fireEvent.click(screen.getByRole('button', { name: /view reports/i }))
        expect(onNavigate).toHaveBeenCalledWith('Report Viewer')

        fireEvent.click(screen.getByRole('button', { name: /ask ai assistant/i }))
        expect(onNavigate).toHaveBeenCalledWith('Intelligence Chat')

        fireEvent.click(screen.getByRole('button', { name: /view all/i }))
        expect(onNavigate).toHaveBeenCalledWith('Inspections')
    })

    it('renders Recent Inspections and Team Tasks as stacked cards on mobile only (tables preserved on desktop)', () => {
        const onNavigate = vi.fn()

        const { container } = render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={onNavigate}
            />,
        )

        const tables = Array.from(container.querySelectorAll('table'))
        const recentTable = tables.find(t => t.className.includes('min-w-[540px]'))!
        const tasksTable = tables.find(t => t.className.includes('min-w-[570px]'))!
        expect(recentTable).toBeTruthy()
        expect(tasksTable).toBeTruthy()

        for (const [table, expectedLabels] of [
            [recentTable, ['Inspection ID', 'Site', 'Date', 'Compliance', 'Status']],
            [tasksTable, ['Task', 'Assignee', 'Due', 'Status']],
        ] as const) {
            expect(table.className).toContain('max-lg:block')
            expect(table.className).toContain('max-lg:min-w-0')
            expect(table.querySelector('thead')!.className).toContain('max-lg:hidden')
            expect(table.querySelector('tbody')!.className).toContain('max-lg:space-y-3')

            const row = table.querySelector('tbody tr')!
            expect(row.className).toContain('max-lg:rounded-xl')
            expect(row.className).toContain('max-lg:border')
            const labels = Array.from(row.querySelectorAll('td[data-label]')).map(td => td.getAttribute('data-label'))
            expect(labels).toEqual(expectedLabels)
            row.querySelectorAll('td[data-label]').forEach(td => {
                expect(td.className).toContain('max-lg:block')
                expect(td.className).toContain('max-lg:before:content-[attr(data-label)]')
            })
        }

        // Recent inspection cards keep the whole-row navigation behavior.
        fireEvent.click(recentTable.querySelector('tbody tr')!)
        expect(onNavigate).toHaveBeenCalledWith('Inspections')
    })

    it('opens Pending Ticket Approvals and Site Performance modals without showing Approve Tickets in Quick Actions', () => {
        const onNavigate = vi.fn()

        render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={onNavigate}
            />,
        )

        expect(screen.queryByRole('button', { name: /approve tickets/i })).not.toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: /pending approvals/i }))
        expect(screen.getByRole('dialog', { name: 'Pending Ticket Approvals' })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Open Approval Queue' })).not.toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Close' }))
        expect(screen.queryByRole('dialog', { name: 'Pending Ticket Approvals' })).not.toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /site performance/i }))
        expect(screen.getByRole('dialog', { name: 'Site Performance Breakdown' })).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Close site performance modal' }))
        expect(screen.queryByRole('dialog', { name: 'Site Performance Breakdown' })).not.toBeInTheDocument()
    })

    it('blocks ticket decisions for non-manager/non-admin roles without calling the API', async () => {
        const employee = DEMO_USERS.find((u) => u.role === 'employee')!
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(apiClient, 'getTicketsApi').mockResolvedValue([
            {
                id: 'ticket-1',
                title: 'Fix PPE violation',
                description: 'Provide helmets',
                priority: 'high',
                status: 'proposed',
                created_at: '2026-12-07T10:00:00Z',
            },
        ] as any)
        const approveSpy = vi.spyOn(apiClient, 'approveTicketApi')
        const rejectSpy = vi.spyOn(apiClient, 'rejectTicketApi')

        render(
            <ManagerDashboard
                currentUser={employee}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={vi.fn()}
            />,
        )

        fireEvent.click(screen.getByRole('button', { name: /pending approvals/i }))
        expect(await screen.findByText('Fix PPE violation', {}, { timeout: 6000 })).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /^Approve$/i }))
        expect(
            await screen.findByText(/Only managers or administrators can approve or reject tickets\./i),
        ).toBeInTheDocument()
        expect(approveSpy).not.toHaveBeenCalled()

        fireEvent.click(screen.getByRole('button', { name: /^Reject$/i }))
        await waitFor(() =>
            expect(
                screen.getByText(/Only managers or administrators can approve or reject tickets\./i),
            ).toBeInTheDocument(),
        )
        expect(rejectSpy).not.toHaveBeenCalled()
        sessionStorage.removeItem('sitesense_access_token')
    })

    it('approves a ticket for managers and shows success feedback', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        vi.spyOn(apiClient, 'getTicketsApi').mockResolvedValue([
            {
                id: 'ticket-1',
                title: 'Fix PPE violation',
                description: 'Provide helmets',
                priority: 'high',
                status: 'proposed',
                created_at: '2026-12-07T10:00:00Z',
            },
        ] as any)
        const approveSpy = vi
            .spyOn(apiClient, 'approveTicketApi')
            .mockResolvedValue({ id: 'ticket-1', status: 'approved' } as any)

        render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={vi.fn()}
            />,
        )

        fireEvent.click(screen.getByRole('button', { name: /pending approvals/i }))
        expect(await screen.findByText('Fix PPE violation', {}, { timeout: 6000 })).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: /^Approve$/i }))

        expect(await screen.findByText(/Ticket approved successfully\./i)).toBeInTheDocument()
        expect(approveSpy).toHaveBeenCalledWith(
            'ticket-1',
            'Approved by Manager via Manager Dashboard',
        )
        sessionStorage.removeItem('sitesense_access_token')
    })

    it('filters dashboard when site dropdown changes and keeps backwards compatibility when optional props are omitted', () => {
        render(<ManagerDashboard currentUser={managerUser} users={DEMO_USERS} />)

        expect(screen.getByRole('heading', { name: 'Manager Dashboard' })).toBeInTheDocument()
        expect(screen.getByText('Team Members')).toBeInTheDocument()

        const siteSelect = screen.getByLabelText('Filter by site') as HTMLSelectElement
        if (siteSelect.options.length > 1) {
            fireEvent.change(siteSelect, { target: { value: siteSelect.options[1].value } })
            expect(screen.getByRole('button', { name: /clear filter/i })).toBeInTheDocument()
            fireEvent.click(screen.getByRole('button', { name: /clear filter/i }))
            expect(siteSelect.value).toBe('all')
        }
    })

    it('uses DB-backed management figures with site filter and hides date inputs and assigned employees pill', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')
        const metricsSpy = vi.spyOn(apiClient, 'getManagementDashboardApi').mockResolvedValue({
            total: 42,
            completed: 40,
            passed: 29,
            failed: 11,
            pass_rate: 72,
            failure_rate: 28,
            total_findings: 30,
            passed_findings: 21,
            failed_findings: 9,
            pending_reviews: 4,
            overdue: 1,
            trend: [],
            failed_rules: [
                { rule_id: 'rule-1', rule_name: 'Hard Hat Rule', count: 9 },
            ],
            site_risks: [
                {
                    site_id: 'site-x',
                    site_name: 'Bay Site',
                    total_inspections: 10,
                    failed_inspections: 4,
                    failed_findings: 9,
                    overdue_inspections: 1,
                    pending_reviews: 2,
                    score: 20,
                    pass_rate: 60,
                },
            ],
            pending_review_items: [],
        } as any)

        render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
                onNavigate={vi.fn()}
            />,
        )

        await waitFor(() => expect(metricsSpy).toHaveBeenCalled())
        expect(metricsSpy).toHaveBeenCalledWith({
            siteId: 'all',
        })
        // KPI + violation slices now come from the DB payload, not local aggregates
        expect(await screen.findByText('72%')).toBeInTheDocument()
        expect(screen.getByText('42')).toBeInTheDocument()
        expect(screen.getByText('Hard Hat Rule')).toBeInTheDocument()
        expect(screen.getByText('Bay Site')).toBeInTheDocument()

        expect(screen.queryByLabelText('From date')).not.toBeInTheDocument()
        expect(screen.queryByLabelText('To date')).not.toBeInTheDocument()
        expect(screen.queryByText(/^\d+\s+assigned employees$/i)).not.toBeInTheDocument()

        const siteSelect = screen.getByLabelText('Filter by site') as HTMLSelectElement
        fireEvent.change(siteSelect, { target: { value: siteSelect.options[1].value } })
        await waitFor(() =>
            expect(metricsSpy).toHaveBeenLastCalledWith({
                siteId: siteSelect.options[1].value,
            }),
        )
        sessionStorage.removeItem('sitesense_access_token')
    })

    it('updates team task metrics and table rows accurately across ongoing, review, and completed tasks without demo fallback', () => {
        const directEmployee = DEMO_USERS.find(
            (u) => u.role === 'employee' && u.managerId === managerUser.id,
        )!
        const baseInspection = INSPECTIONS[0]
        const taskInspections = [
            {
                ...baseInspection,
                id: 'TASK-ONGOING',
                title: 'Scaffold Perimeter Audit',
                siteId: 'SITE-001',
                siteName: 'North Plant',
                zoneName: 'Zone A',
                inspectorId: managerUser.id,
                inspectorName: managerUser.name,
                assignedToUserId: directEmployee.id,
                assignedByUserId: managerUser.id,
                date: '2026-12-15',
                dueDate: '2026-12-18',
                status: 'In Progress' as const,
                complianceScore: 0,
                findingsCount: 0,
                criticalCount: 0,
                highCount: 0,
                mediumCount: 0,
                lowCount: 0,
                mediaCount: 0,
                summary: 'Scaffold Perimeter Audit',
            },
            {
                ...baseInspection,
                id: 'TASK-REVIEW',
                title: 'Electrical Panel Check',
                siteId: 'SITE-001',
                siteName: 'North Plant',
                zoneName: 'Zone B',
                inspectorId: directEmployee.id,
                inspectorName: directEmployee.name,
                assignedToUserId: directEmployee.id,
                assignedByUserId: managerUser.id,
                date: '2026-12-15',
                dueDate: '2026-12-19',
                status: 'Under Review' as const,
                complianceScore: 95,
                findingsCount: 1,
                criticalCount: 0,
                highCount: 0,
                mediumCount: 1,
                lowCount: 0,
                mediaCount: 2,
                summary: 'Electrical Panel Check',
            },
            {
                ...baseInspection,
                id: 'TASK-DONE',
                title: 'Fire Extinguisher Verification',
                siteId: 'SITE-001',
                siteName: 'North Plant',
                zoneName: 'Zone C',
                inspectorId: directEmployee.id,
                inspectorName: directEmployee.name,
                assignedToUserId: directEmployee.id,
                assignedByUserId: managerUser.id,
                date: '2026-12-15',
                dueDate: '2026-12-16',
                status: 'Completed' as const,
                complianceScore: 100,
                findingsCount: 0,
                criticalCount: 0,
                highCount: 0,
                mediumCount: 0,
                lowCount: 0,
                mediaCount: 1,
                summary: 'Fire Extinguisher Verification',
            },
        ]

        render(
            <ManagerDashboard
                currentUser={managerUser}
                users={DEMO_USERS}
                inspections={taskInspections}
                findings={[]}
                correctiveActions={[]}
                onNavigate={vi.fn()}
            />,
        )

        expect(screen.getByText('Scaffold Perimeter Audit')).toBeInTheDocument()
        expect(screen.getByText('Electrical Panel Check')).toBeInTheDocument()
        expect(screen.getByText('Fire Extinguisher Verification')).toBeInTheDocument()
        expect(screen.queryByText('TSK-104')).not.toBeInTheDocument()
        expect(screen.getByText('1 ongoing · 1 in review')).toBeInTheDocument()

        const statusFilter = screen.getByLabelText('Filter team tasks') as HTMLSelectElement
        fireEvent.change(statusFilter, { target: { value: 'Done' } })

        expect(screen.getByText('Fire Extinguisher Verification')).toBeInTheDocument()
        expect(screen.queryByText('Scaffold Perimeter Audit')).not.toBeInTheDocument()
        expect(screen.queryByText('Electrical Panel Check')).not.toBeInTheDocument()
    })
})
