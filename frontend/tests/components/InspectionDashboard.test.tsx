
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { Dispatch, SetStateAction } from 'react'

import InspectionDashboard from '../../src/components/inspections/InspectionDashboard'
import { DEMO_USERS } from '../../src/data/users'
import {
    INSPECTIONS,
    INSPECTION_FINDINGS,
    INSPECTION_EVIDENCE,
    CORRECTIVE_ACTIONS,
} from '../../src/data/inspectionData'
import type { DemoUser } from '../../src/data/users'
import type { InspectionRecord } from '../../src/inspections/types'

vi.mock('../../src/components/analytics/LineChart', () => ({
    default: ({ title }: { title: string }) => <h2>{title}</h2>,
}))

vi.mock('../../src/components/analytics/DonutChart', () => ({
    default: () => null,
}))

vi.mock('../../src/components/analytics/BarChart', () => ({
    default: () => null,
}))

vi.mock('../../src/components/inspections/CreateInspectionModal', () => ({
    default: ({ onClose, onCreate }: {
        onClose: () => void
        onCreate: (inspection: InspectionRecord) => void
    }) => (
        <div role="dialog" aria-label="Create inspection test modal">
            <button type="button" onClick={onClose}>
                Close modal
            </button>
            <button
                type="button"
                onClick={() => onCreate({
                    id: 'INS-TEST-001',
                    title: 'New Dashboard Test Inspection',
                    description: 'Created during dashboard testing.',
                    type: 'Safety',
                    siteId: 'SITE-001',
                    zone: 'Test Zone',
                    status: 'Scheduled',
                    assignedToUserId: 'USER-011',
                    assignedByUserId: 'USER-005',
                    createdAt: '2026-11-19T08:00:00.000Z',
                    dueDate: '2026-11-25T17:00:00.000Z',
                    answers: [],
                    observations: [],
                    findingIds: [],
                    evidenceIds: [],
                })}
            >
                Create test inspection
            </button>
        </div>
    ),
}))

afterEach(() => {
    cleanup()
})

const admin = DEMO_USERS.find(user => user.role === 'admin')!
const supervisor = DEMO_USERS.find(user => user.id === 'USER-002')!
const manager = DEMO_USERS.find(user => user.id === 'USER-005')!
const employee = DEMO_USERS.find(user => user.id === 'USER-011')!
const southEmployee = DEMO_USERS.find(user => user.id === 'USER-016')!

function renderDashboard(
    currentUser: DemoUser = admin,
    overrides: {
        inspections?: InspectionRecord[]
        findings?: typeof INSPECTION_FINDINGS
        evidence?: typeof INSPECTION_EVIDENCE
        correctiveActions?: typeof CORRECTIVE_ACTIONS
        users?: DemoUser[]
        setInspections?: Dispatch<SetStateAction<InspectionRecord[]>>
    } = {},
) {
    const setInspections =
        overrides.setInspections ??
        (vi.fn() as Dispatch<SetStateAction<InspectionRecord[]>>)

    const result = render(
        <InspectionDashboard
            currentUser={currentUser}
            users={overrides.users ?? DEMO_USERS}
            inspections={overrides.inspections ?? INSPECTIONS}
            setInspections={setInspections}
            findings={overrides.findings ?? INSPECTION_FINDINGS}
            setFindings={vi.fn()}
            evidence={overrides.evidence ?? INSPECTION_EVIDENCE}
            setEvidence={vi.fn()}
            correctiveActions={overrides.correctiveActions ?? CORRECTIVE_ACTIONS}
            setCorrectiveActions={vi.fn()}
        />,
    )

    return { ...result, setInspections }
}

function openTab(name: string) {
    fireEvent.click(screen.getByRole('button', { name }))
}

function getInspectionRows() {
    return screen.getAllByRole('row').slice(1)
}

describe('InspectionDashboard', () => {
    it('renders the initial overview without repeating the page heading', () => {
        renderDashboard()

        expect(screen.queryByRole('heading', { name: 'Inspections' })).not.toBeInTheDocument()
        expect(screen.queryByText('Viewing: Organisation-wide')).not.toBeInTheDocument()
        expect(screen.getByText('Total Inspections')).toBeInTheDocument()
        expect(screen.getByText('Inspection Completion Trend')).toBeInTheDocument()
    })

    it('shows all inspections to an admin', () => {
        renderDashboard(admin)
        openTab('All Inspections')

        expect(getInspectionRows()).toHaveLength(INSPECTIONS.length)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.getByText('Central Distribution Equipment Review')).toBeInTheDocument()
    })

    it('limits a supervisor to inspections at their assigned site', () => {
        renderDashboard(supervisor)
        openTab('All Inspections')

        expect(screen.queryByText('Viewing: North Warehouse')).not.toBeInTheDocument()
        expect(getInspectionRows()).toHaveLength(2)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.queryByText('South Warehouse Fire Safety Check')).not.toBeInTheDocument()
    })

    it('shows no inspections to a supervisor with no assigned site', () => {
        renderDashboard({ ...supervisor, siteId: null, siteIds: undefined })
        openTab('All Inspections')

        // Only the empty-state row remains — no inspection rows.
        expect(getInspectionRows()).toHaveLength(1)
        expect(screen.getByText('No inspections recorded yet.')).toBeInTheDocument()
        expect(screen.queryByText('North Warehouse Safety Inspection')).not.toBeInTheDocument()
    })

    it('shows all permitted sites to a supervisor with multiple site assignments', () => {
        renderDashboard({ ...supervisor, siteId: 'SITE-001', siteIds: ['SITE-001', 'SITE-002'] })
        openTab('All Inspections')

        expect(getInspectionRows()).toHaveLength(4)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.getByText('South Warehouse Fire Safety Check')).toBeInTheDocument()
    })

    it('limits a manager to their direct reports and own assigned inspections', () => {
        renderDashboard(manager)
        openTab('All Inspections')

        expect(screen.queryByText('Viewing: Your assigned team')).not.toBeInTheDocument()
        expect(
            screen.queryByText('Monitor, manage and review inspection activity.'),
        ).not.toBeInTheDocument()
        expect(getInspectionRows()).toHaveLength(2)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.getByText('North Warehouse Equipment Check')).toBeInTheDocument()
        expect(screen.queryByText('South Warehouse Fire Safety Check')).not.toBeInTheDocument()
    })

    it('limits an employee to their own assigned inspections', () => {
        renderDashboard(employee)
        openTab('All Inspections')

        expect(screen.queryByText('Viewing: Your personal inspections')).not.toBeInTheDocument()
        expect(getInspectionRows()).toHaveLength(1)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.queryByText('North Warehouse Equipment Check')).not.toBeInTheDocument()
    })

    it('shows only findings associated with inspections in the employee scope', () => {
        renderDashboard(employee)
        openTab('Findings')

        expect(screen.getByText('Emergency walkway partially obstructed')).toBeInTheDocument()
        expect(screen.queryByText('Fire extinguisher inspection tag expired')).not.toBeInTheDocument()
    })

    it('shows evidence count only for inspections in the current scope', () => {
        renderDashboard(employee)
        openTab('Findings')

        expect(screen.getByText('1 evidence files in this scope')).toBeInTheDocument()
    })

    it('shows the corrective action status associated with a finding', () => {
        renderDashboard(employee)
        openTab('Findings')

        expect(screen.getByText('Action: In Progress')).toBeInTheDocument()
    })

    it('shows the empty findings state when no findings are in scope', () => {
        renderDashboard(southEmployee, { findings: [] })
        openTab('Findings')

        expect(screen.getByText('No findings in this scope.')).toBeInTheDocument()
    })

    it('searches inspections by title', () => {
        renderDashboard()
        openTab('All Inspections')

        fireEvent.change(
            screen.getByPlaceholderText('Search inspection name or ID...'),
            { target: { value: 'Fire Safety' } },
        )

        expect(getInspectionRows()).toHaveLength(1)
        expect(screen.getByText('South Warehouse Fire Safety Check')).toBeInTheDocument()
    })

    it('searches inspections by ID', () => {
        renderDashboard()
        openTab('All Inspections')

        fireEvent.change(
            screen.getByPlaceholderText('Search inspection name or ID...'),
            { target: { value: 'INS-2026-005' } },
        )

        expect(getInspectionRows()).toHaveLength(1)
        expect(screen.getByText('Central Distribution Safety Inspection')).toBeInTheDocument()
    })

    it('filters inspections by status', () => {
        renderDashboard()
        openTab('All Inspections')

        fireEvent.change(screen.getByRole('combobox'), {
            target: { value: 'Completed' },
        })

        expect(getInspectionRows()).toHaveLength(1)
        expect(screen.getByText('North Warehouse Safety Inspection')).toBeInTheDocument()
        expect(screen.queryByText('South Warehouse Fire Safety Check')).not.toBeInTheDocument()
    })

    it('shows an empty state when no inspections match the search', () => {
        renderDashboard()
        openTab('All Inspections')

        fireEvent.change(
            screen.getByPlaceholderText('Search inspection name or ID...'),
            { target: { value: 'does-not-exist' } },
        )

        expect(screen.getByText('No inspections found.')).toBeInTheDocument()
    })

    it('renders the available inspection templates', () => {
        renderDashboard()
        openTab('Templates')

        expect(screen.getByText('General Workplace Safety')).toBeInTheDocument()
        expect(screen.getByText('Equipment Inspection')).toBeInTheDocument()
        expect(screen.getByText('Fire Safety Inspection')).toBeInTheDocument()
        expect(screen.getByText('Housekeeping Inspection')).toBeInTheDocument()
    })

    it('allows managers to create inspections', () => {
        renderDashboard(manager)

        expect(screen.getByRole('button', { name: '+ Create Inspection' })).toBeInTheDocument()
    })

    it('does not allow employees to create inspections', () => {
        renderDashboard(employee)

        expect(screen.queryByRole('button', { name: '+ Create Inspection' })).not.toBeInTheDocument()
    })

    it('adds a created inspection and switches to All Inspections', () => {
        const setInspections = vi.fn()
        renderDashboard(admin, { setInspections })

        fireEvent.click(screen.getByRole('button', { name: '+ Create Inspection' }))

        expect(
            screen.getByRole('dialog', { name: 'Create inspection test modal' }),
        ).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Create test inspection' }))

        expect(setInspections).toHaveBeenCalledTimes(1)

        const updater = setInspections.mock.calls[0][0]
        const updatedInspections = updater(INSPECTIONS)

        expect(updatedInspections[0].id).toBe('INS-TEST-001')
        expect(updatedInspections[0].title).toBe('New Dashboard Test Inspection')

        // The dashboard switches tabs; the parent owns the updated inspections state.
        expect(
            screen.getByPlaceholderText('Search inspection name or ID...'),
        ).toBeInTheDocument()
    })

    it('shows Delete button in All Inspections only to admin and removes inspection on confirm', async () => {
        // Non-admin (supervisor) does not see Delete action
        renderDashboard(supervisor)
        openTab('All Inspections')
        expect(screen.queryByRole('button', { name: /delete /i })).not.toBeInTheDocument()

        cleanup()

        // Admin sees Delete action and confirms deletion
        const setInspections = vi.fn()
        renderDashboard(admin, { setInspections })
        openTab('All Inspections')

        const firstDeleteBtn = screen.getByRole('button', {
            name: `Delete ${INSPECTIONS[0].title}`,
        })
        fireEvent.click(firstDeleteBtn)

        expect(
            screen.getByRole('dialog', { name: 'Delete inspection confirmation' }),
        ).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /confirm & delete/i }))

        expect(setInspections).toHaveBeenCalled()
        const updater = setInspections.mock.calls[0][0]
        const remaining = updater(INSPECTIONS)
        expect(remaining.some((i: any) => i.id === INSPECTIONS[0].id)).toBe(false)
    })

    it('does not offer inspection deletion to non-admins and makes no delete API call', async () => {
        const apiClient = await import('../../src/api/client')
        const deleteSpy = vi.spyOn(apiClient, 'deleteInspectionApi')

        renderDashboard(manager)
        openTab('All Inspections')

        expect(screen.queryByRole('button', { name: /^Delete /i })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Delete selected inspections' })).not.toBeInTheDocument()
        expect(deleteSpy).not.toHaveBeenCalled()
    })

    it('supports selecting multiple or all inspections and bulk deleting for admin only', () => {
        // Non-admin does not see selection checkboxes or bulk delete
        renderDashboard(supervisor)
        openTab('All Inspections')
        expect(screen.queryByRole('checkbox', { name: /select all inspections/i })).not.toBeInTheDocument()

        cleanup()

        // Admin selects two specific rows and deletes them
        const setInspections = vi.fn()
        renderDashboard(admin, { setInspections })
        openTab('All Inspections')

        fireEvent.click(screen.getByRole('checkbox', { name: `Select ${INSPECTIONS[0].title}` }))
        fireEvent.click(screen.getByRole('checkbox', { name: `Select ${INSPECTIONS[1].title}` }))

        expect(screen.getByText('2 inspections selected')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Delete selected inspections' }))

        expect(
            screen.getByRole('dialog', { name: 'Delete inspection confirmation' }),
        ).toBeInTheDocument()
        expect(screen.getByText('Delete 2 Inspections?')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: /confirm & delete/i }))

        expect(setInspections).toHaveBeenCalled()
        const updater = setInspections.mock.calls[0][0]
        const remaining = updater(INSPECTIONS)
        expect(remaining.some((i: any) => i.id === INSPECTIONS[0].id)).toBe(false)
        expect(remaining.some((i: any) => i.id === INSPECTIONS[1].id)).toBe(false)
        expect(remaining).toHaveLength(INSPECTIONS.length - 2)
    })

    it('supports select-all toggle and clear selection in All Inspections', () => {
        renderDashboard(admin)
        openTab('All Inspections')

        const selectAll = screen.getByRole('checkbox', { name: 'Select all inspections' }) as HTMLInputElement
        fireEvent.click(selectAll)

        expect(screen.getByText(`${INSPECTIONS.length} inspections selected`)).toBeInTheDocument()
        expect(selectAll.checked).toBe(true)

        fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
        expect(screen.queryByText(/inspections selected/i)).not.toBeInTheDocument()
        expect(selectAll.checked).toBe(false)
    })

    it('renders serial number, media count, and pass rate in All Inspections and supports Refresh, Templates Use Template, and Findings View Inspection', () => {
        const onRefresh = vi.fn()
        const enrichedInspections: InspectionRecord[] = [
            {
                ...INSPECTIONS[0],
                serialNo: 42,
                passRate: 92,
                evidenceIds: [INSPECTION_EVIDENCE[0].id],
            },
            ...INSPECTIONS.slice(1),
        ]

        render(
            <InspectionDashboard
                currentUser={admin}
                users={DEMO_USERS}
                inspections={enrichedInspections}
                setInspections={vi.fn()}
                findings={INSPECTION_FINDINGS}
                setFindings={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                setEvidence={vi.fn()}
                correctiveActions={CORRECTIVE_ACTIONS}
                setCorrectiveActions={vi.fn()}
                onRefresh={onRefresh}
            />,
        )

        fireEvent.click(screen.getByRole('button', { name: /refresh/i }))
        expect(onRefresh).toHaveBeenCalledTimes(1)

        openTab('All Inspections')
        expect(screen.getByText('INS-42')).toBeInTheDocument()
        expect(screen.getByText('92%')).toBeInTheDocument()
        expect(screen.getAllByText('1 media').length).toBeGreaterThan(0)

        openTab('Templates')
        const useTemplateButtons = screen.getAllByRole('button', { name: /use template/i })
        expect(useTemplateButtons.length).toBeGreaterThan(0)
        fireEvent.click(useTemplateButtons[0])
        expect(
            screen.getByRole('dialog', { name: 'Create inspection test modal' }),
        ).toBeInTheDocument()
        fireEvent.click(screen.getByRole('button', { name: 'Close modal' }))

        openTab('Findings')
        const viewInspBtns = screen.getAllByRole('button', { name: 'View Inspection' })
        expect(viewInspBtns.length).toBeGreaterThan(0)
        fireEvent.click(viewInspBtns[0])
        expect(screen.getByRole('button', { name: /back to inspections/i })).toBeInTheDocument()
    })

    it('shows backend company/site inspections to a manager even when created by company admin, while isolating other managers', () => {
        const companyId = 'aea5ff50-1ca1-46dc-abd0-6522605a0c13'
        const siteAId = 'bf0eb95d-33c0-4a3d-aec6-ee0ae0bbf411'
        const siteBId = '4f18fc09-1232-406d-a021-24a42f057013'
        const backendMgr1 = {
            ...manager,
            id: '2d8f2098-2a6d-4627-94dd-21fc9fb66c54',
            name: 'Jheel Mehta',
            companyId,
            siteId: siteAId,
        }
        const backendMgr2 = {
            ...manager,
            id: 'eda9f6c2-d87a-48d4-9a56-4b7ca7ea48a7',
            name: 'Kriti Shah',
            companyId,
            siteId: siteBId,
        }
        const companyAdmin = {
            ...DEMO_USERS[0],
            id: 'f481bde6-5d01-4b53-9fcf-c494d1c3eaed',
            companyId,
        }
        const scopedInspections = [
            {
                ...INSPECTIONS[0],
                id: 'ddf1ab31-fa08-4741-acd4-9e264a6c6ab1',
                title: 'KS Infratech Admin Inspection',
                siteId: siteAId,
                siteName: 'KS Infratech',
                assignedToUserId: companyAdmin.id,
            },
            {
                ...INSPECTIONS[1],
                id: 'd3d90fea-cfba-44c9-8a0f-b8a207bcca24',
                title: 'Other Manager Buildtech Inspection',
                siteId: siteBId,
                siteName: 'KS Buildtech',
                assignedToUserId: backendMgr2.id,
            },
        ]

        renderDashboard(backendMgr1, {
            users: [backendMgr1, backendMgr2, companyAdmin],
            inspections: scopedInspections,
        })
        openTab('All Inspections')

        expect(screen.getByText('KS Infratech Admin Inspection')).toBeInTheDocument()
        expect(screen.queryByText('Other Manager Buildtech Inspection')).not.toBeInTheDocument()
    })

    it('shows Edit button in All Inspections strictly for manager and saves inspection updates', () => {
        // 1. Admin does NOT see Edit in All Inspections
        renderDashboard(admin)
        openTab('All Inspections')
        expect(screen.queryByRole('button', { name: /^Edit /i })).not.toBeInTheDocument()
        cleanup()

        // 2. Employee does NOT see Edit in All Inspections
        renderDashboard(employee)
        openTab('All Inspections')
        expect(screen.queryByRole('button', { name: /^Edit /i })).not.toBeInTheDocument()
        cleanup()

        // 3. Manager sees Edit in All Inspections and can update the inspection
        let currentList = [...INSPECTIONS]
        const setInspectionsMock = vi.fn((updater: any) => {
            currentList = typeof updater === 'function' ? updater(currentList) : updater
        })
        const { rerender } = render(
            <InspectionDashboard
                currentUser={manager}
                users={DEMO_USERS}
                inspections={currentList}
                setInspections={setInspectionsMock}
                findings={INSPECTION_FINDINGS}
                setFindings={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                setEvidence={vi.fn()}
                correctiveActions={CORRECTIVE_ACTIONS}
                setCorrectiveActions={vi.fn()}
            />,
        )
        openTab('All Inspections')

        const editBtn = screen.getAllByRole('button', { name: /^Edit /i })[0]
        fireEvent.click(editBtn)

        expect(screen.getByRole('dialog', { name: 'Edit inspection' })).toBeInTheDocument()
        const titleInput = screen.getByLabelText('Title') as HTMLInputElement
        fireEvent.change(titleInput, { target: { value: 'Updated North Warehouse Safety Sweep' } })
        fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'In Progress' } })
        fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))

        expect(screen.queryByRole('dialog', { name: 'Edit inspection' })).not.toBeInTheDocument()
        expect(setInspectionsMock).toHaveBeenCalled()
        rerender(
            <InspectionDashboard
                currentUser={manager}
                users={DEMO_USERS}
                inspections={currentList}
                setInspections={setInspectionsMock}
                findings={INSPECTION_FINDINGS}
                setFindings={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                setEvidence={vi.fn()}
                correctiveActions={CORRECTIVE_ACTIONS}
                setCorrectiveActions={vi.fn()}
            />,
        )
        expect(screen.getByText('Updated North Warehouse Safety Sweep')).toBeInTheDocument()
    })
})
