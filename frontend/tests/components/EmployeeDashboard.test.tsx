import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import EmployeeDashboard from '../../src/components/dashboard/EmployeeDashboard'
import { DEMO_USERS } from '../../src/data/users'
import { INSPECTIONS } from '../../src/data/inspectionData'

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

        fireEvent.click(
            screen.getByRole('button', { name: 'Open Field AI Agent Chatbot' }),
        )

        expect(
            screen.getByRole('dialog', { name: 'SiteSense AI Agent Chatbot' }),
        ).toBeInTheDocument()
        expect(screen.getByText('SiteSense AI Agent')).toBeInTheDocument()
        expect(
            screen.getByPlaceholderText('Ask AI Agent about PPE, zones, or media...'),
        ).toBeInTheDocument()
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
})
