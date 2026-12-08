import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import ManagerDashboard from '../../src/components/dashboard/ManagerDashboard'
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

    it('opens Approve Tickets and Site Performance modals from Quick Actions', () => {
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

        fireEvent.click(screen.getByRole('button', { name: /approve tickets/i }))
        expect(screen.getByRole('dialog', { name: 'Pending Ticket Approvals' })).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Open Approval Queue' }))
        expect(onNavigate).toHaveBeenCalledWith('Review Queue')

        fireEvent.click(screen.getByRole('button', { name: /site performance/i }))
        expect(screen.getByRole('dialog', { name: 'Site Performance Breakdown' })).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Close site performance modal' }))
        expect(screen.queryByRole('dialog', { name: 'Site Performance Breakdown' })).not.toBeInTheDocument()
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
})
