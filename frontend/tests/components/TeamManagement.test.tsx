import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import TeamManagement from '../../src/components/dashboard/TeamManagement'
import {
  createAdminUserApi,
  mapBackendUserToRecord,
  updateAdminUserApi,
} from '../../src/api/client'
import type { DemoUser } from '../../src/data/users'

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

describe('Users Table Full-Column Integration & Demo Removal', () => {
  it('maps normalized user, company, assigned sites, and address columns cleanly', async () => {
    const mapped = mapBackendUserToRecord({
      id: '11111111-1111-1111-1111-111111111111',
      serial_no: 7,
      first_name: 'Maya',
      last_name: 'Lin',
      name: 'Maya Lin',
      email: 'maya@company.io',
      role: 'reviewer',
      supervision: 'Admin User',
      company_id: '99999999-9999-9999-9999-999999999999',
      company_name: 'Apex Logistics Group',
      site_id: null,
      site_ids: [
        '22222222-2222-2222-2222-222222222222',
        '33333333-3333-3333-3333-333333333333',
      ],
      site_names: ['Apex Central Hub', 'Apex West Center'],
      gender: 'Female',
      is_active: true,
      address: {
        city: 'London',
        state: 'Greater London',
        country: 'United Kingdom',
        pincode: 'EC2A 4NE',
      },
      last_login_at: '2026-12-09T12:00:00Z',
    })

    expect(mapped.employeeId).toBe('REV-007')
    expect(mapped.serialNo).toBe(7)
    expect(mapped.firstName).toBe('Maya')
    expect(mapped.lastName).toBe('Lin')
    expect(mapped.supervision).toBe('Admin User')
    expect(mapped.companyName).toBe('Apex Logistics Group')
    expect(mapped.siteId).toBeNull()
    expect(mapped.siteIds).toEqual([
      '22222222-2222-2222-2222-222222222222',
      '33333333-3333-3333-3333-333333333333',
    ])
    expect(mapped.siteNames).toEqual(['Apex Central Hub', 'Apex West Center'])
    expect(mapped.gender).toBe('Female')
    expect(mapped.address?.city).toBe('London')
    expect(mapped.lastLoginAt).toBe('2026-12-09T12:00:00Z')

    const requests: Array<{ url: string; method: string; body: any }> = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      const method = (init?.method || 'GET').toUpperCase()
      const body = init?.body ? JSON.parse(String(init.body)) : null
      requests.push({ url, method, body })
      return jsonResponse({ id: mapped.id, name: 'Maya Lin', email: 'maya@company.io', role: 'reviewer' })
    })

    await createAdminUserApi({
      first_name: 'Maya',
      last_name: 'Lin',
      name: 'Maya Lin',
      email: 'maya@company.io',
      password: 'Password#1',
      role: 'supervisor',
      company_id: '99999999-9999-9999-9999-999999999999',
      site_id: null,
      site_ids: ['22222222-2222-2222-2222-222222222222', '33333333-3333-3333-3333-333333333333'],
      supervision: 'Admin User',
      gender: 'Female',
      country: 'United Kingdom',
      state: 'Greater London',
      city: 'London',
      pincode: 'EC2A 4NE',
    })

    await updateAdminUserApi(mapped.id, {
      is_active: false,
      site_id: null,
      site_ids: [],
    })

    expect(requests[0].method).toBe('POST')
    expect(requests[0].body.role).toBe('reviewer')
    expect(requests[0].body.site_id).toBeNull()
    expect(requests[0].body.site_ids).toHaveLength(2)
    expect(requests[0].body.city).toBe('London')
    expect('phone_number' in requests[0].body).toBe(false)
    expect('is_valid' in requests[0].body).toBe(false)

    expect(requests[1].method).toBe('PATCH')
    expect(requests[1].body.is_active).toBe(false)
    expect(requests[1].body.site_id).toBeNull()
  })

  it('displays normalized company, multi-site memberships, supervision, and separated address columns', async () => {
    sessionStorage.setItem('sitesense_access_token', 'mock-admin-jwt')

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      if (url.includes('/sites')) {
        return jsonResponse({
          items: [
            {
              id: 'site-uuid-1',
              name: 'Apex Central Logistics',
              type: 'warehouse',
              location: 'London',
              company_id: 'comp-uuid-1',
              company_name: 'Apex Logistics Group',
              active: true,
            },
            {
              id: 'site-uuid-2',
              name: 'Apex West Coast Hub',
              type: 'warehouse',
              location: 'Oakland',
              company_id: 'comp-uuid-1',
              company_name: 'Apex Logistics Group',
              active: true,
            },
          ],
        })
      }
      if (url.includes('/admin/companies')) {
        return jsonResponse([
          { id: 'comp-uuid-1', serial_no: 1, name: 'Apex Logistics Group', code: 'APEX' },
        ])
      }
      return jsonResponse([])
    })

    const dbUsers: DemoUser[] = [
      {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        employeeId: 'ADM-001',
        serialNo: 1,
        firstName: 'Admin',
        lastName: 'User',
        name: 'Admin User',
        email: 'admin@sitesense.io',
        password: '',
        role: 'admin',
        companyId: 'comp-uuid-1',
        companyName: 'Apex Logistics Group',
        supervision: 'Morgan Ellis',
        siteId: null,
        siteIds: ['site-uuid-1', 'site-uuid-2'],
        siteNames: ['Apex Central Logistics', 'Apex West Coast Hub'],
        supervisorId: null,
        managerId: null,
        gender: 'Male',
        address: {
          city: 'London',
          state: 'Greater London',
          country: 'United Kingdom',
          pincode: 'EC2A 4NE',
        },
        isActive: true,
        lastLoginAt: '2026-12-09T11:30:00Z',
      },
      {
        id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        employeeId: 'EMP-002',
        serialNo: 2,
        firstName: 'Sam',
        lastName: 'Operator',
        name: 'Sam Operator',
        email: 'sam@sitesense.io',
        password: '',
        role: 'employee',
        companyId: 'comp-uuid-1',
        companyName: 'Apex Logistics Group',
        supervision: 'admin@sitesense.io',
        siteId: 'site-uuid-1',
        siteIds: ['site-uuid-1'],
        siteNames: ['Apex Central Logistics'],
        supervisorId: null,
        managerId: null,
        gender: 'Female',
        address: {
          city: 'Manchester',
          country: 'United Kingdom',
        },
        isActive: false,
        lastLoginAt: null,
      },
    ]

    const onCreateUser = vi.fn(async (input) => ({
      ...dbUsers[1],
      id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
      employeeId: 'EMP-003',
      serialNo: 3,
      firstName: input.first_name || 'Jordan',
      lastName: input.last_name || 'Miles',
      name: `${input.first_name} ${input.last_name}`.trim(),
      email: input.email,
      gender: input.gender || null,
      isActive: input.is_active ?? true,
      address: { city: input.city, country: input.country },
    }))
    const onUpdateUser = vi.fn(async () => ({ ...dbUsers[1], isActive: true }))

    render(
      <TeamManagement
        users={dbUsers}
        currentUser={dbUsers[0]}
        onAddEmployee={vi.fn(() => null)}
        onReassignEmployee={vi.fn()}
        onDeactivateEmployee={vi.fn()}
        onPreviewUser={vi.fn()}
        isLiveSynced
        onCreateUser={onCreateUser}
        onUpdateUser={onUpdateUser}
      />,
    )

    expect(screen.queryByText(/Demo organization/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Connected to PostgreSQL/i)).not.toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getAllByText('Apex Central Logistics').length).toBeGreaterThanOrEqual(2)
    })
    expect(screen.getByText('Apex West Coast Hub')).toBeInTheDocument()
    expect(screen.getByText('assigned sites (2)')).toBeInTheDocument()
    expect(screen.getByText('Morgan Ellis')).toBeInTheDocument()
    expect(screen.getAllByText('Admin User').length).toBeGreaterThanOrEqual(2)
    expect(screen.queryByRole('columnheader', { name: 'Serial / ID' })).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Company Name' })).not.toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Assigned Sites' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Country' })).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'State' })).not.toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'City' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Pincode' })).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Activity & Logins' })).not.toBeInTheDocument()
    expect(screen.getByText('London')).toBeInTheDocument()
    expect(screen.getByText('Manchester')).toBeInTheDocument()

    // Filter by role -> shows Employee row only
    fireEvent.change(screen.getByDisplayValue('All roles'), { target: { value: 'employee' } })
    expect(screen.getByText('Sam Operator')).toBeInTheDocument()
    expect(screen.queryByText('admin@sitesense.io')).not.toBeInTheDocument()

    // Reset filter and open full-column Edit modal for Sam Operator
    fireEvent.change(screen.getByDisplayValue('Field Inspectors'), { target: { value: 'all' } })
    const editButtons = screen.getAllByRole('button', { name: /Edit/i })
    fireEvent.click(editButtons[1])

    expect(screen.getByText('Edit User Record')).toBeInTheDocument()
    expect((screen.getByPlaceholderText('e.g. Admin User') as HTMLInputElement).value).toBe('Admin User')
    // Admin must be able to assign any role, including Reviewer (regression:
    // the admin edit form previously offered only Manager/Admin)
    expect(screen.getByRole('option', { name: 'Reviewer / Supervisor' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Field Inspector' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText(/^Role$/i), { target: { value: 'reviewer' } })
    fireEvent.change(screen.getByLabelText(/^City$/i), { target: { value: 'Leeds' } })
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }))

    await waitFor(() => {
      expect(onUpdateUser).toHaveBeenCalledWith(
        'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        expect.objectContaining({
          first_name: 'Sam',
          last_name: 'Operator',
          role: 'reviewer',
          city: 'Leeds',
        }),
      )
    })

    // Open Add User form and create new DB user
    fireEvent.click(screen.getByRole('button', { name: /Add User/i }))
    expect(screen.getByRole('option', { name: 'Reviewer / Supervisor' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Field Inspector' })).toBeInTheDocument()
    fireEvent.change(screen.getByPlaceholderText('e.g. Jordan'), { target: { value: 'Nadia' } })
    fireEvent.change(screen.getByPlaceholderText('e.g. Smith'), { target: { value: 'Kaur' } })
    fireEvent.change(screen.getByPlaceholderText('jordan.smith@company.io'), { target: { value: 'nadia.kaur@company.io' } })
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))

    await waitFor(() => {
      expect(onCreateUser).toHaveBeenCalledWith(
        expect.objectContaining({
          first_name: 'Nadia',
          last_name: 'Kaur',
          email: 'nadia.kaur@company.io',
          role: 'manager',
        }),
      )
    })
  })

  it('allows Manager to add only Field Inspector and Reviewer roles', async () => {
    const mgrUser: DemoUser = {
      id: '33333333-3333-3333-3333-333333333333',
      employeeId: 'MGR-003',
      name: 'Sam Manager',
      email: 'sam.mgr@company.io',
      password: '',
      role: 'manager',
      siteId: null,
      supervisorId: null,
      managerId: null,
      isActive: true,
      companyId: '22222222-2222-2222-2222-222222222222',
      companyName: 'Alpha Industrial',
    }
    const onCreateUser = vi.fn().mockResolvedValue({
      ...mgrUser,
      id: '44444444-4444-4444-4444-444444444444',
      name: 'Riya Reviewer',
      email: 'riya@company.io',
      role: 'reviewer',
    })

    render(
      <TeamManagement
        users={[mgrUser]}
        currentUser={mgrUser}
        isLiveSynced
        onAddEmployee={vi.fn()}
        onReassignEmployee={vi.fn()}
        onPreviewUser={vi.fn()}
        onCreateUser={onCreateUser}
        onUpdateUser={vi.fn()}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: /Add User/i }))
    expect(screen.queryByRole('option', { name: 'Manager' })).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Admin' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Field Inspector' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Reviewer / Supervisor' })).toBeInTheDocument()

    fireEvent.change(screen.getByPlaceholderText('e.g. Jordan'), { target: { value: 'Riya' } })
    fireEvent.change(screen.getByPlaceholderText('jordan.smith@company.io'), { target: { value: 'riya@company.io' } })
    fireEvent.change(screen.getByDisplayValue('Field Inspector'), { target: { value: 'reviewer' } })
    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))

    await waitFor(() => {
      expect(onCreateUser).toHaveBeenCalledWith(
        expect.objectContaining({
          email: 'riya@company.io',
          role: 'reviewer',
        }),
      )
    })
  })

  it('renders the users directory as stacked cards on mobile only (table preserved on desktop)', () => {
    const user: DemoUser = {
      id: '55555555-5555-5555-5555-555555555555',
      employeeId: 'EMP-005',
      name: 'Mobile Card User',
      email: 'mobile.card.user@company.io',
      password: '',
      role: 'employee',
      siteId: null,
      supervisorId: null,
      managerId: null,
      isActive: true,
      supervision: 'Sam Manager',
      address: { city: 'Leeds' },
    }

    const { container } = render(
      <TeamManagement
        users={[user]}
        currentUser={user}
        isLiveSynced
        onAddEmployee={vi.fn()}
        onReassignEmployee={vi.fn()}
        onPreviewUser={vi.fn()}
        onUpdateUser={vi.fn()}
      />,
    )

    // Same single DOM serves both layouts: table restyles into cards below lg.
    const table = container.querySelector('table')!
    expect(table.className).toContain('min-w-[820px]')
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
    expect(labels).toEqual(['User & Email', 'Role', 'Supervision', 'Assigned Sites', 'City'])
    row.querySelectorAll('td[data-label]').forEach(td => {
      expect(td.className).toContain('max-lg:block')
      expect(td.className).toContain('max-lg:before:content-[attr(data-label)]')
    })
  })
})
