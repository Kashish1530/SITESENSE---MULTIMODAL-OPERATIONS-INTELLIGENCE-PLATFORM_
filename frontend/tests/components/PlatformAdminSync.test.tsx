import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import PlatformLayout from '../../src/components/platform/PlatformLayout'
import AdminAuditLogs from '../../src/components/admin/AdminAuditLogs'
import AdminDashboard from '../../src/components/admin/AdminDashboard'
import AdminSettings from '../../src/components/admin/AdminSettings'
import AdminSystemConfig from '../../src/components/admin/AdminSystemConfig'
import { INITIAL_PLATFORM_ADMINISTRATORS, toPlatformAdminIdentity } from '../../src/data/platformAdmin'
import { INITIAL_PLATFORM_COMPANIES } from '../../src/data/platformCompanies'
import { INITIAL_PLATFORM_COMPANY_REQUESTS } from '../../src/data/platformCompanyRequests'
import { getDefaultPlatformSettings } from '../../src/data/platformSettings'

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  sessionStorage.clear()
  localStorage.clear()
})

describe('Super Admin & Company Admin PostgreSQL Sync', () => {
  it('propagates Super Admin settings changes to AdminSettings and persists organization settings', async () => {
    sessionStorage.setItem('sitesense_access_token', 'mock-admin-jwt')

    const putPayloads: any[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const method = (init?.method || 'GET').toUpperCase()
      if (url.includes('/admin/settings') && method === 'GET') {
        return jsonResponse({
          platform_settings: {
            platform_name: 'SiteSense Enterprise Sync',
            company_admin_invitation_validity_days: 14,
            date_format: 'DD/MM/YYYY',
            dashboard_density: 'Compact',
            notifications: {
              platformActivity: true,
              companyRequests: true,
              superAdminActivity: false,
            },
            updated_at: '2026-12-09T06:00:00Z',
          },
          organization_settings: {
            organization_name: 'Apex Safety Ops',
            default_review_threshold: 80,
            require_dual_approval_high_risk: true,
            email_alerts_for_critical_hazards: true,
            audit_retention_days: 730,
          },
        })
      }
      if (url.includes('/admin/settings') && method === 'PUT') {
        const parsed = JSON.parse(String(init?.body || '{}'))
        putPayloads.push(parsed)
        return jsonResponse({
          platform_settings: {
            platform_name: 'SiteSense Enterprise Sync',
            company_admin_invitation_validity_days: 14,
            date_format: 'DD/MM/YYYY',
            dashboard_density: 'Compact',
            notifications: {
              platformActivity: true,
              companyRequests: true,
              superAdminActivity: false,
            },
          },
          organization_settings: parsed,
        })
      }
      return jsonResponse({})
    })

    render(<AdminSettings />)

    await waitFor(() => {
      expect(screen.getByText('Platform Governance (Synced from Super Admin)')).toBeInTheDocument()
      expect(screen.getByText('SiteSense Enterprise Sync')).toBeInTheDocument()
      expect(screen.getByText('14 days')).toBeInTheDocument()
      expect(screen.getByText('DD/MM/YYYY')).toBeInTheDocument()
      expect(screen.getByText('Compact')).toBeInTheDocument()
    })

    const orgInput = screen.getByLabelText(/Organization Display Name/i) as HTMLInputElement
    expect(orgInput.value).toBe('Apex Safety Ops')

    fireEvent.change(orgInput, { target: { value: 'Apex Global Operations' } })
    fireEvent.click(screen.getByRole('button', { name: /Save Settings/i }))

    await waitFor(() => {
      expect(screen.getByText('Organization settings saved to PostgreSQL.')).toBeInTheDocument()
    })
    expect(putPayloads).toHaveLength(1)
    expect(putPayloads[0].organization_name).toBe('Apex Global Operations')
  })

  it('displays companies and status changes made by Super Admin inside AdminSystemConfig and AdminDashboard', async () => {
    sessionStorage.setItem('sitesense_access_token', 'mock-admin-jwt')

    const syncedCompanies = [
      {
        id: 'comp-sync-1',
        serial_no: 1,
        name: 'Harbor Logistics',
        code: 'HARB',
        industry: 'logistics',
        contact_person: 'Priya Nair',
        contact_email: 'priya@harbor.io',
        country: 'United Kingdom',
        state: 'Greater London',
        city: 'London',
        pincode: 'E16 2PX',
        user_id: 'user-adm-1',
        site_count: 3,
        active_site_count: 3,
      },
      {
        id: 'comp-sync-2',
        serial_no: 2,
        name: 'Suspended Foundry',
        code: 'SUSP',
        industry: 'manufacturing',
        contact_person: 'Raj Mehta',
        contact_email: 'raj@foundry.io',
        country: 'United States',
        state: 'Ohio',
        city: 'Cleveland',
        pincode: '44114',
        user_id: null,
        site_count: 1,
        active_site_count: 0,
      },
    ]

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      if (url.includes('/admin/companies')) return jsonResponse(syncedCompanies)
      if (url.includes('/admin/settings')) {
        return jsonResponse({
          platform_settings: {
            platform_name: 'SiteSense Cloud',
            company_admin_invitation_validity_days: 10,
            date_format: 'YYYY-MM-DD',
            dashboard_density: 'Comfortable',
            notifications: {
              platformActivity: true,
              companyRequests: true,
              superAdminActivity: true,
            },
          },
          organization_settings: {
            organization_name: 'SiteSense Operations',
            default_review_threshold: 70,
            require_dual_approval_high_risk: true,
            email_alerts_for_critical_hazards: true,
            audit_retention_days: 365,
          },
        })
      }
      if (url.includes('/admin/audit-logs')) {
        return jsonResponse({
          total: 2,
          items: [
            {
              id: 'aud-1',
              user_id: 'sa-1',
              user_name: 'Platform Super Admin',
              action: 'company_deactivated',
              entity_type: 'company',
              entity_id: 'comp-sync-2',
              details: { targetName: 'Suspended Foundry', code: 'SUSP' },
              created_at: new Date().toISOString(),
            },
            {
              id: 'aud-2',
              user_id: 'sa-1',
              user_name: 'Platform Super Admin',
              action: 'platform_settings_updated',
              entity_type: 'platform_settings',
              entity_id: 'PLATFORM-SETTINGS',
              details: { targetName: 'SiteSense Cloud' },
              created_at: new Date().toISOString(),
            },
          ],
        })
      }
      if (url.includes('/admin/stats')) {
        return jsonResponse({ total_users: 4, total_sites: 3, total_inspections: 2, pass_rate: 85 })
      }
      if (url.includes('/health')) {
        return jsonResponse({
          status: 'ok',
          version: '1.0.0',
          environment: 'development',
          database: { connected: true, latency_ms: 12 },
        })
      }
      if (url.includes('/modules')) return jsonResponse({ modules: [] })
      if (url.includes('/rules')) return jsonResponse([])
      if (url.includes('/sites')) return jsonResponse([])
      if (url.includes('/policies')) return jsonResponse([])
      return jsonResponse({})
    })

    const onNavigate = vi.fn()
    render(<AdminSystemConfig onNavigate={onNavigate} />)

    await waitFor(() => {
      expect(screen.getByText('Registered Companies (Synced from Super Admin)')).toBeInTheDocument()
      expect(screen.getByText('Harbor Logistics')).toBeInTheDocument()
      expect(screen.getByText('Suspended Foundry')).toBeInTheDocument()
      expect(screen.getByText('3/3 active')).toBeInTheDocument()
    })

    cleanup()

    render(<AdminDashboard inspections={[]} users={[]} onNavigate={onNavigate} />)

    await waitFor(() => {
      expect(screen.getByText('Platform Sync Summary')).toBeInTheDocument()
      expect(screen.getByText('Platform: SiteSense Cloud')).toBeInTheDocument()
      expect(screen.getByText(/Harbor Logistics \(HARB\)/)).toBeInTheDocument()
      expect(screen.getByText(/Suspended Foundry \(SUSP\)/)).toBeInTheDocument()
      expect(screen.getByText('Company deactivated: Suspended Foundry')).toBeInTheDocument()
      expect(screen.getByText('Platform settings updated: SiteSense Cloud')).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /View governance/i }))
    expect(onNavigate).toHaveBeenCalledWith('Settings')

    cleanup()

    render(<AdminAuditLogs />)
    await waitFor(() => {
      expect(screen.getByText('company_deactivated')).toBeInTheDocument()
      expect(screen.getByText('platform_settings_updated')).toBeInTheDocument()
    })
    expect(screen.getByRole('option', { name: 'Companies' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Platform Settings' })).toBeInTheDocument()
  })

  it('routes synced Super Admin PlatformLayout edits through async persistence handlers cleanly', async () => {
    const admin = toPlatformAdminIdentity(INITIAL_PLATFORM_ADMINISTRATORS[0])
    const onCreateCompany = vi.fn(async (input) => ({
      ...input,
      id: 'COMP-SYNC-99',
      serialNo: 5,
      siteCount: 0,
      createdDate: '2026-12-09',
    }))
    const onCompaniesChange = vi.fn()
    const onSaveSettings = vi.fn(async () => true)

    render(
      <PlatformLayout
        admin={admin}
        platformName="SiteSense"
        administrators={INITIAL_PLATFORM_ADMINISTRATORS}
        onAdministratorsChange={vi.fn()}
        auditEvents={[]}
        onRecordAuditEvent={vi.fn()}
        settings={getDefaultPlatformSettings()}
        onSaveSettings={onSaveSettings}
        invitations={[]}
        onInvitationsChange={vi.fn()}
        isSynced
        companies={INITIAL_PLATFORM_COMPANIES}
        onCompaniesChange={onCompaniesChange}
        requests={INITIAL_PLATFORM_COMPANY_REQUESTS}
        onRequestsChange={vi.fn()}
        onCreateCompany={onCreateCompany}
        onLogout={vi.fn()}
      />,
    )

    fireEvent.click(screen.getAllByRole('button', { name: /Companies/i })[0])
    fireEvent.click(screen.getByRole('button', { name: /Add Company/i }))
    fireEvent.change(screen.getByLabelText(/Company Name/i), { target: { value: 'Orbital Port' } })
    fireEvent.change(screen.getByLabelText(/Company Code/i), { target: { value: 'ORBP' } })
    fireEvent.change(screen.getByLabelText(/Contact Person/i), { target: { value: 'Neha Rao' } })
    fireEvent.change(screen.getByLabelText(/Contact Email/i), { target: { value: 'neha@orbital.io' } })
    fireEvent.click(screen.getByRole('button', { name: /Create Company/i }))

    await waitFor(() => {
      expect(onCreateCompany).toHaveBeenCalledTimes(1)
      expect(onCompaniesChange).toHaveBeenCalledTimes(1)
    })

    fireEvent.click(screen.getAllByRole('button', { name: /Platform Settings/i })[0])
    fireEvent.change(screen.getByRole('textbox', { name: 'Platform name' }), {
      target: { value: 'SiteSense Synced' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }))

    await waitFor(() => {
      expect(onSaveSettings).toHaveBeenCalledTimes(1)
      expect(
        screen.getByText('Platform settings saved to PostgreSQL and synced with the Company Admin portal.'),
      ).toBeInTheDocument()
    })
  })

  it('keeps audit log details folded with a Read more toggle', async () => {
    sessionStorage.setItem('sitesense_access_token', 'mock-admin-jwt')
    const longNote = 'x'.repeat(200)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      if (url.includes('/admin/audit-logs')) {
        return jsonResponse({
          total: 1,
          items: [
            {
              id: 'aud-long-1',
              user_id: 'sa-1',
              user_name: 'Platform Super Admin',
              action: 'platform_settings_updated',
              entity_type: 'platform_settings',
              entity_id: 'PLATFORM-SETTINGS',
              details: { targetName: 'SiteSense Cloud', note: longNote },
              created_at: new Date().toISOString(),
            },
          ],
        })
      }
      return jsonResponse({})
    })

    render(<AdminAuditLogs />)

    await waitFor(() => {
      expect(screen.getByText('platform_settings_updated')).toBeInTheDocument()
    })

    const readMore = screen.getByRole('button', { name: 'Read more' })
    expect(readMore).toHaveAttribute('aria-expanded', 'false')
    const detailsSpan = readMore.parentElement?.querySelector('span')
    expect(detailsSpan?.className).toContain('line-clamp-2')

    fireEvent.click(readMore)

    expect(screen.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true')
    expect(detailsSpan?.className).not.toContain('line-clamp-2')
    expect(detailsSpan?.textContent).toContain(longNote)
  })
})
