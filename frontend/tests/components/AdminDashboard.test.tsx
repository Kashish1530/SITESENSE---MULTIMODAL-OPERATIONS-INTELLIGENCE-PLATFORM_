import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import AdminDashboard from '../../src/components/admin/AdminDashboard'
import Overview from '../../src/components/dashboard/Overview'
import { INSPECTIONS } from '../../src/data/inspectionData'
import { DEMO_USERS } from '../../src/data/users'
import * as apiClient from '../../src/api/client'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('AdminDashboard & Overview integration', () => {
  it('renders KPI strip, trend chart, system overview, recent activities, and quick actions', async () => {
    // Merged AdminDashboard always renders System Overview + Recent Admin
    // Activities, and renders Platform Sync Summary when governance/company
    // sync data loads (component: `(platformGovernance || syncCompanies.length > 0)`).
    // Mock the sync APIs so the preserved Platform Sync Summary section appears.
    vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('live-jwt-token')
    vi.spyOn(apiClient, 'getAdminStatsApi').mockResolvedValue({
      total_users: 24,
      total_sites: 10,
      total_inspections: 100,
      total_findings: 5,
      total_tickets: 2,
      pass_rate: 95,
    })
    vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getPoliciesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getRulesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getHealthApi').mockResolvedValue({
      status: 'healthy',
      timestamp: new Date().toISOString(),
      environment: 'development',
      version: '1.0.0',
      uptime_seconds: 10,
      database: { status: 'healthy', connected: true, dialect: 'postgresql', latency_ms: 12 },
    })
    vi.spyOn(apiClient, 'getAdminCompaniesApi').mockResolvedValue([
      {
        id: '11111111-1111-4111-8111-111111111111',
        name: 'Apex Logistics',
        code: 'APEX',
        site_count: 1,
        active_site_count: 1,
      },
    ] as any)
    vi.spyOn(apiClient, 'getAdminSettingsSyncApi').mockResolvedValue({
      platform_settings: {
        platform_name: 'SiteSense',
        company_admin_invitation_validity_days: 7,
        date_format: 'DD-MM-YYYY',
        dashboard_density: 'Comfortable',
        notifications: { platformActivity: true, companyRequests: true, superAdminActivity: true },
      },
      organization_settings: {
        organization_name: 'Apex Logistics',
        default_review_threshold: 80,
        require_dual_approval_high_risk: false,
        email_alerts_for_critical_hazards: true,
        audit_retention_days: 90,
      },
    } as any)

    const onNavigate = vi.fn()
    render(
      <AdminDashboard
        inspections={INSPECTIONS}
        users={DEMO_USERS}
        onNavigate={onNavigate}
      />,
    )

    expect(screen.getByText('Admin Dashboard')).toBeInTheDocument()
    expect(screen.getByText('Total Users')).toBeInTheDocument()
    expect(screen.getByText('Active Sites')).toBeInTheDocument()
    expect(screen.getByText('Total Inspections')).toBeInTheDocument()
    expect(screen.getByText('Policies & Rules')).toBeInTheDocument()
    expect(screen.getByText('System Uptime')).toBeInTheDocument()

    expect(screen.getByText('Inspection Trend')).toBeInTheDocument()
    expect(screen.getByText('System Overview')).toBeInTheDocument()
    expect(screen.getByText('Recent Admin Activities')).toBeInTheDocument()
    expect(await screen.findByText('Platform Sync Summary')).toBeInTheDocument()
    expect(screen.getByText('Quick Actions')).toBeInTheDocument()
    expect(screen.queryByText('My Sites')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /add user/i }))
    expect(onNavigate).toHaveBeenCalledWith('Team')

    fireEvent.click(screen.getByRole('button', { name: /manage models/i }))
    expect(onNavigate).toHaveBeenCalledWith('Settings')

    fireEvent.click(screen.getByRole('button', { name: /configure rules/i }))
    expect(onNavigate).toHaveBeenCalledWith('Settings')

    fireEvent.click(screen.getByRole('button', { name: /system settings/i }))
    expect(onNavigate).toHaveBeenCalledWith('Settings')
  })

  it('opens Add Site modal with database fields and submits to createSiteApi without mock fallback', async () => {
    vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('live-jwt-token')
    vi.spyOn(apiClient, 'getAdminStatsApi').mockResolvedValue({
      total_users: 24,
      total_sites: 10,
      total_inspections: 100,
      total_findings: 5,
      total_tickets: 2,
      pass_rate: 95,
    })
    vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getPoliciesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getRulesApi').mockResolvedValue([])
    vi.spyOn(apiClient, 'getHealthApi').mockResolvedValue({
      status: 'healthy',
      timestamp: new Date().toISOString(),
      environment: 'development',
      version: '1.0.0',
      uptime_seconds: 10,
      database: { status: 'healthy', connected: true, dialect: 'postgresql', latency_ms: 12 },
    })
    vi.spyOn(apiClient, 'getCompaniesApi').mockResolvedValue([
      { id: '11111111-1111-4111-8111-111111111111', name: 'Apex Logistics', code: 'APEX', industry: 'warehouse' },
    ])
    vi.spyOn(apiClient, 'getUsersDirectoryApi').mockResolvedValue([
      { id: '22222222-2222-4222-8222-222222222222', name: 'Site Lead', email: 'lead@sitesense.io', role: 'manager' },
    ])
    const createSiteSpy = vi.spyOn(apiClient, 'createSiteApi').mockResolvedValue({
      id: '33333333-3333-4333-8333-333333333333',
      name: 'Site 11 - Pune Hub',
      region: 'Pune, Maharashtra, India',
      type: 'warehouse',
      location: 'Pune, Maharashtra, India',
      active: true,
    })

    render(
      <AdminDashboard
        inspections={INSPECTIONS}
        users={DEMO_USERS}
        onNavigate={vi.fn()}
      />,
    )

    fireEvent.click(screen.getAllByRole('button', { name: /add site/i })[0])
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Site Name/i), {
      target: { value: 'Site 11 - Pune Hub' },
    })
    fireEvent.change(screen.getByLabelText(/Site Type/i), {
      target: { value: 'warehouse' },
    })
    fireEvent.change(screen.getByLabelText(/^City/i), {
      target: { value: 'Pune' },
    })
    fireEvent.change(screen.getByLabelText(/State \/ Province/i), {
      target: { value: 'Maharashtra' },
    })
    fireEvent.change(screen.getByLabelText(/^Country/i), {
      target: { value: 'India' },
    })
    fireEvent.change(screen.getByLabelText(/Pincode/i), {
      target: { value: '411001' },
    })
    expect(screen.getByLabelText(/Site Supervisor/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Save Site/i }))

    await waitFor(() => {
      expect(createSiteSpy).toHaveBeenCalledWith({
        name: 'Site 11 - Pune Hub',
        type: 'warehouse',
        company_id: null,
        user_id: null,
        supervisor_name: null,
        city: 'Pune',
        state: 'Maharashtra',
        country: 'India',
        pincode: '411001',
        active: true,
        is_active: true,
      })
    })

    expect(
      await screen.findByText(/Site "Site 11 - Pune Hub" created and saved to PostgreSQL/i),
    ).toBeInTheDocument()
  })

  it('preserves existing Operational Risk & Compliance Analytics sections in Overview', () => {
    render(
      <Overview
        inspections={INSPECTIONS}
        users={DEMO_USERS}
        onNavigate={vi.fn()}
      />,
    )

    expect(screen.getByText('Admin Dashboard')).toBeInTheDocument()
    expect(screen.getByText('Dashboard filters')).toBeInTheDocument()
    expect(screen.getByText('Most frequently failing rules')).toBeInTheDocument()
    expect(screen.getByText('Site risk ranking')).toBeInTheDocument()
    expect(screen.getByText('Items pending review')).toBeInTheDocument()
  })
})
