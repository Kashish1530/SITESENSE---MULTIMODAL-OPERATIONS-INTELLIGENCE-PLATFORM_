import { afterEach, describe, expect, it, vi } from 'vitest'
import {
    cleanup,
    fireEvent,
    render,
    screen,
    waitFor,
} from '@testing-library/react'
import { UiStateProvider, type NonHappyStateKind } from '../../src/contexts/UiStateContext'
import * as apiClient from '../../src/api/client'
import { DEMO_USERS } from '../../src/data/users'
import {
    CORRECTIVE_ACTIONS,
    INSPECTIONS,
    INSPECTION_EVIDENCE,
    INSPECTION_FINDINGS,
} from '../../src/data/inspectionData'
import Header from '../../src/components/layout/Header'
import Overview from '../../src/components/dashboard/Overview'
import ManagerDashboard from '../../src/components/dashboard/ManagerDashboard'
import SupervisorDashboard from '../../src/components/dashboard/SupervisorDashboard'
import EmployeeDashboard from '../../src/components/dashboard/EmployeeDashboard'
import TeamManagement from '../../src/components/dashboard/TeamManagement'
import InspectionDashboard from '../../src/components/inspections/InspectionDashboard'
import MyTasks from '../../src/components/inspections/MyTasks'
import MyHistory from '../../src/components/inspections/MyHistory'
import UploadPage from '../../src/components/upload/UploadPage'
import PolicyManagementPage from '../../src/components/policies/PolicyManagementPage'
import ReviewQueue from '../../src/components/inspections/ReviewQueue'
import ReportViewer from '../../src/components/reports/ReportViewer'
import SitesZonesPage from '../../src/components/zones/SitesZonesPage'
import ChatPage from '../../src/components/chat/ChatPage'
import AdminAuditLogs from '../../src/components/admin/AdminAuditLogs'
import AdminSettings from '../../src/components/admin/AdminSettings'
import HelpSupportPage from '../../src/components/common/HelpSupportPage'
import AgentTraceViewer from '../../src/components/agents/AgentTraceViewer'

const admin = DEMO_USERS.find(u => u.role === 'admin')!
const supervisor = DEMO_USERS.find(u => u.role === 'supervisor')!
const manager = DEMO_USERS.find(u => u.role === 'manager')!
const employee = DEMO_USERS.find(u => u.role === 'employee')!
const reviewer = DEMO_USERS.find(u => u.role === 'reviewer')!

const ALL_STATES: NonHappyStateKind[] = [
    'loading',
    'empty',
    'no_results',
    'service_unavailable',
    'permission_denied',
]

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    sessionStorage.clear()
    localStorage.clear()
})

const MAIN_SCREENS: Array<{ name: string; renderScreen: () => React.ReactNode }> = [
    { name: 'Overview', renderScreen: () => <Overview inspections={INSPECTIONS} /> },
    {
        name: 'ManagerDashboard',
        renderScreen: () => <ManagerDashboard currentUser={manager} users={DEMO_USERS} />,
    },
    {
        name: 'SupervisorDashboard',
        renderScreen: () => <SupervisorDashboard currentUser={supervisor} users={DEMO_USERS} />,
    },
    {
        name: 'EmployeeDashboard',
        renderScreen: () => (
            <EmployeeDashboard
                currentUser={employee}
                inspections={INSPECTIONS}
                onNavigate={vi.fn()}
            />
        ),
    },
    {
        name: 'TeamManagement',
        renderScreen: () => (
            <TeamManagement
                users={DEMO_USERS}
                onAddEmployee={vi.fn(() => null)}
                onReassignEmployee={vi.fn()}
                onDeactivateEmployee={vi.fn()}
                onPreviewUser={vi.fn()}
            />
        ),
    },
    {
        name: 'InspectionDashboard',
        renderScreen: () => (
            <InspectionDashboard
                currentUser={admin}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                setInspections={vi.fn()}
                findings={INSPECTION_FINDINGS}
                setFindings={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                setEvidence={vi.fn()}
                correctiveActions={CORRECTIVE_ACTIONS}
                setCorrectiveActions={vi.fn()}
            />
        ),
    },
    {
        name: 'MyTasks',
        renderScreen: () => (
            <MyTasks
                currentUser={employee}
                inspections={INSPECTIONS}
                onSubmitTaskPhotos={vi.fn(async () => true)}
            />
        ),
    },
    {
        name: 'MyHistory',
        renderScreen: () => (
            <MyHistory
                currentUser={employee}
                inspections={INSPECTIONS}
                evidence={INSPECTION_EVIDENCE}
            />
        ),
    },
    {
        name: 'UploadPage',
        renderScreen: () => (
            <UploadPage
                currentUser={admin}
                inspections={INSPECTIONS}
                evidence={INSPECTION_EVIDENCE}
                onNavigate={vi.fn()}
            />
        ),
    },
    {
        name: 'PolicyManagementPage',
        renderScreen: () => <PolicyManagementPage currentUser={admin} />,
    },
    {
        name: 'ReviewQueue',
        renderScreen: () => (
            <ReviewQueue
                currentUser={reviewer}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                setInspections={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
            />
        ),
    },
    {
        name: 'ReportViewer',
        renderScreen: () => (
            <ReportViewer
                currentUser={admin}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                findings={INSPECTION_FINDINGS}
                evidence={INSPECTION_EVIDENCE}
                correctiveActions={CORRECTIVE_ACTIONS}
            />
        ),
    },
    {
        name: 'SitesZonesPage',
        renderScreen: () => <SitesZonesPage currentUser={admin} />,
    },
    {
        name: 'ChatPage',
        renderScreen: () => <ChatPage currentUser={admin} />,
    },
    {
        name: 'AdminAuditLogs',
        renderScreen: () => <AdminAuditLogs />,
    },
    {
        name: 'AdminSettings',
        renderScreen: () => <AdminSettings onNavigate={vi.fn()} />,
    },
    {
        name: 'HelpSupportPage',
        renderScreen: () => (
            <HelpSupportPage currentUser={admin} onNavigate={vi.fn()} />
        ),
    },
    {
        name: 'AgentTraceViewer',
        renderScreen: () => <AgentTraceViewer currentUser={admin} />,
    },
]

describe('Feature 6.10: Loading, empty and error states across every main screen', () => {
    it.each(MAIN_SCREENS)(
        '$name demonstrates all 5 non-happy states on request via Header UI state switcher',
        async ({ renderScreen }) => {
            vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue(null)
            vi.spyOn(apiClient, 'getPoliciesApi').mockResolvedValue([])
            vi.spyOn(apiClient, 'getReviewQueueApi').mockResolvedValue([])
            vi.spyOn(apiClient, 'getReviewHistoryApi').mockResolvedValue([])
            vi.spyOn(apiClient, 'listChatSessionsApi').mockResolvedValue({
                items: [],
                total: 0,
                limit: 25,
                offset: 0,
            })

            const { container } = render(
                <UiStateProvider initialMode="normal">
                    <Header
                        onMenuClick={vi.fn()}
                        activePage="Overview"
                        currentUser={admin}
                        onLogout={vi.fn()}
                    />
                    {renderScreen()}
                </UiStateProvider>,
            )

            const selector = screen.getByLabelText('UI state mode') as HTMLSelectElement

            for (const state of ALL_STATES) {
                fireEvent.change(selector, { target: { value: state } })
                await waitFor(() => {
                    const panel = container.querySelector(`[data-screen-state="${state}"]`)
                    expect(panel).not.toBeNull()
                })
            }

            fireEvent.change(selector, { target: { value: 'normal' } })
            await waitFor(() => {
                expect(container.querySelector('[data-screen-state="permission_denied"]')).toBeNull()
            })
        },
    )

    it('Overview surfaces live 503 service unavailable with Retry and 403 permission denied', async () => {
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])

        const dashSpy = vi
            .spyOn(apiClient, 'getManagementDashboardApi')
            .mockRejectedValueOnce(new apiClient.ApiException(503, 'Database temporarily unreachable'))
            .mockResolvedValueOnce({
                total: 3,
                completed: 3,
                passed: 3,
                failed: 0,
                pass_rate: 100,
                failure_rate: 0,
                total_findings: 3,
                passed_findings: 3,
                failed_findings: 0,
                pending_reviews: 0,
                overdue: 0,
                trend: [],
                failed_rules: [],
                site_risks: [],
                pending_review_items: [],
            })

        const { container } = render(<Overview inspections={[]} />)

        await waitFor(() => {
            expect(container.querySelector('[data-screen-state="service_unavailable"]')).not.toBeNull()
        })

        fireEvent.click(screen.getByRole('button', { name: 'Retry' }))

        await waitFor(() => {
            expect(dashSpy).toHaveBeenCalledTimes(2)
            expect(container.querySelector('[data-screen-state="service_unavailable"]')).toBeNull()
        })

        dashSpy.mockRejectedValueOnce(new apiClient.ApiException(403, 'Admin role required'))
        const { container: c403 } = render(<Overview inspections={[]} />)
        await waitFor(() => {
            expect(c403.querySelector('[data-screen-state="permission_denied"]')).not.toBeNull()
        })
    })

    it('PolicyManagementPage distinguishes empty vs no_results and surfaces service unavailable with Retry', async () => {
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])
        const policiesSpy = vi
            .spyOn(apiClient, 'getPoliciesApi')
            .mockRejectedValueOnce(new apiClient.ApiException(503, 'Policy DB down'))
            .mockResolvedValueOnce([])
            .mockResolvedValueOnce([
                {
                    id: 'pol-1',
                    title: 'Warehouse PPE Standard',
                    version: '2.0',
                    source_file: 'ppe.pdf',
                    chunks_count: 4,
                },
            ])

        const { container } = render(<PolicyManagementPage currentUser={admin} />)

        await waitFor(() => {
            expect(container.querySelector('[data-screen-state="service_unavailable"]')).not.toBeNull()
        })

        // Retry -> returns 0 policies -> empty state ("No data yet")
        fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
        await waitFor(() => {
            expect(container.querySelector('[data-screen-state="empty"]')).not.toBeNull()
        })

        // Refresh -> returns 1 policy -> search filter with non-matching term shows no_results + Clear filters
        fireEvent.click(screen.getByRole('button', { name: /Refresh/i }))
        await waitFor(() => {
            expect(screen.getByText('Warehouse PPE Standard')).toBeInTheDocument()
        })
        expect(policiesSpy).toHaveBeenCalledTimes(3)

        fireEvent.change(
            screen.getByPlaceholderText(/Search uploaded documents/i),
            { target: { value: 'zzzz-no-match' } },
        )
        expect(container.querySelector('[data-screen-state="no_results"]')).not.toBeNull()

        fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
        expect(screen.getByText('Warehouse PPE Standard')).toBeInTheDocument()
    })

    it('ReviewQueue surfaces 403 permission denied, empty queue, and filtered no_results', async () => {
        vi.spyOn(apiClient, 'getReviewHistoryApi').mockResolvedValue([])
        const queueSpy = vi
            .spyOn(apiClient, 'getReviewQueueApi')
            .mockRejectedValueOnce(new apiClient.ApiException(403, 'Reviewer role required'))
            .mockResolvedValueOnce([
                {
                    id: 'rev-ext-1',
                    item_type: 'extraction',
                    title: 'OCR Signboard',
                    confidence_score: 0.42,
                    flagged_reason: 'Low OCR confidence score',
                },
            ])

        const { container } = render(
            <ReviewQueue
                currentUser={reviewer}
                users={DEMO_USERS}
                inspections={INSPECTIONS}
                setInspections={vi.fn()}
                evidence={INSPECTION_EVIDENCE}
                findings={INSPECTION_FINDINGS}
                correctiveActions={CORRECTIVE_ACTIONS}
            />,
        )

        await waitFor(() => {
            expect(container.querySelector('[data-screen-state="permission_denied"]')).not.toBeNull()
        })

        // Refresh -> loads 1 extraction item, then filter by Detections -> no_results
        fireEvent.click(screen.getByRole('button', { name: /Refresh Queue/i }))
        await waitFor(() => {
            expect(queueSpy).toHaveBeenCalledTimes(2)
            expect(screen.getAllByText('OCR Signboard').length).toBeGreaterThan(0)
        })

        fireEvent.click(screen.getByRole('button', { name: /Detections \(0\)/i }))
        expect(container.querySelector('[data-screen-state="no_results"]')).not.toBeNull()
        fireEvent.click(screen.getByRole('button', { name: 'Show all items' }))
        expect(screen.getAllByText('OCR Signboard').length).toBeGreaterThan(0)
    })
})
