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
  it('renders KPI strip, trend chart, system overview, recent activities, and quick actions', () => {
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
    expect(screen.getByText(/Vision Service/i)).toBeInTheDocument()
    expect(screen.getByText('PostgreSQL DB')).toBeInTheDocument()

    expect(screen.getByText('Recent Admin Activities')).toBeInTheDocument()
    expect(screen.getByText('Quick Actions')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /add user/i }))
    expect(onNavigate).toHaveBeenCalledWith('Team')

    fireEvent.click(screen.getByRole('button', { name: /manage models/i }))
    expect(onNavigate).toHaveBeenCalledWith('Model Management')

    fireEvent.click(screen.getByRole('button', { name: /configure rules/i }))
    expect(onNavigate).toHaveBeenCalledWith('System Configuration')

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
    vi.spyOn(apiClient, 'getAdminAuditLogsApi').mockResolvedValue({ items: [], total: 0 })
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

    fireEvent.click(screen.getByRole('button', { name: /add site/i }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Site Name/i), {
      target: { value: 'Site 11 - Pune Hub' },
    })
    fireEvent.change(screen.getByLabelText(/Site Type/i), {
      target: { value: 'warehouse' },
    })
    fireEvent.change(screen.getByLabelText(/Company/i), {
      target: { value: '11111111-1111-4111-8111-111111111111' },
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
    fireEvent.change(screen.getByLabelText(/Assigned Lead/i), {
      target: { value: '22222222-2222-4222-8222-222222222222' },
    })

    fireEvent.click(screen.getByRole('button', { name: /Save Site/i }))

    await waitFor(() => {
      expect(createSiteSpy).toHaveBeenCalledWith({
        name: 'Site 11 - Pune Hub',
        type: 'warehouse',
        company_id: '11111111-1111-4111-8111-111111111111',
        user_id: '22222222-2222-4222-8222-222222222222',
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
