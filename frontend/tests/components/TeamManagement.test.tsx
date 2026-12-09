import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import TeamManagement from '../../src/components/dashboard/TeamManagement'
import type { DemoUser } from '../../src/data/users'
import type { CreateAdminUserInput } from '../../src/api/client'
import * as apiClient from '../../src/api/client'
import { UiStateProvider } from '../../src/contexts/UiStateContext'

const adminActor: DemoUser = {
  id: 'admin-1',
  employeeId: 'EMP-ADMIN1',
  name: 'Divyani Sharma',
  email: 'divyani@company.com',
  password: '',
  role: 'admin',
  siteId: null,
  companyId: '33333333-3333-4333-8333-333333333333',
  companyName: 'Skyline Construction Corp',
  supervisorId: null,
  managerId: null,
  isActive: true,
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('TeamManagement database-backed Add User workflow', () => {
  it('supports manager, reviewer, and field inspector roles and stamps admin supervision', async () => {
    vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('live-jwt')
    vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
      { id: '11111111-1111-4111-8111-111111111111', name: 'Site Alpha', region: 'Pune, India' },
    ])

    const capturedPayloads: CreateAdminUserInput[] = []

    function Harness() {
      const [users, setUsers] = useState<DemoUser[]>([adminActor])
      async function handleCreate(payload: CreateAdminUserInput): Promise<DemoUser> {
        capturedPayloads.push(payload)
        const created: DemoUser = {
          id: '22222222-2222-4222-8222-222222222222',
          employeeId: 'EMP-222222',
          firstName: payload.first_name,
          lastName: payload.last_name,
          name: `${payload.first_name} ${payload.last_name || ''}`.trim(),
          email: payload.email,
          password: '',
          role: 'reviewer',
          siteId: payload.site_id || null,
          supervisorId: null,
          managerId: null,
          supervision: payload.supervision || adminActor.name,
          gender: payload.gender,
          phoneNumber: payload.phone_number,
          isValid: payload.is_valid,
          address: payload.address,
          isActive: payload.is_active ?? true,
        }
        setUsers(prev => [created, ...prev])
        return created
      }

      return (
        <UiStateProvider>
          <TeamManagement
            currentUser={adminActor}
            users={users}
            onCreateUser={handleCreate}
            onAddEmployee={vi.fn(() => null)}
            onReassignEmployee={vi.fn()}
            onDeactivateEmployee={vi.fn()}
            onPreviewUser={vi.fn()}
          />
        </UiStateProvider>
      )
    }

    render(<Harness />)

    fireEvent.click(screen.getByRole('button', { name: /add user/i }))

    const roleSelect = screen.getByLabelText(/^Role/i) as HTMLSelectElement
    const optionValues = Array.from(roleSelect.options).map(o => o.value)
    expect(optionValues).toEqual(['manager', 'reviewer', 'field'])
    expect(Array.from(roleSelect.options).map(o => o.text)).toEqual([
      'Manager',
      'Reviewer',
      'Field Inspector',
    ])

    // Supervision defaults to supervising admin's name and is read-only
    const supervisionInput = screen.getByLabelText(/Supervision/i) as HTMLInputElement
    expect(supervisionInput.value).toBe('Divyani Sharma')
    expect(supervisionInput).toHaveAttribute('readonly')

    fireEvent.change(screen.getByLabelText(/First name/i), { target: { value: 'Rohan' } })
    fireEvent.change(screen.getByLabelText(/Last name/i), { target: { value: 'Patil' } })
    fireEvent.change(screen.getByLabelText(/Email address/i), { target: { value: 'rohan@company.com' } })
    fireEvent.change(screen.getByLabelText(/Password/i), { target: { value: 'Secret@123' } })
    fireEvent.change(roleSelect, { target: { value: 'reviewer' } })
    await waitFor(() => expect(screen.getByText(/Site Alpha/)).toBeInTheDocument())
    fireEvent.change(screen.getByLabelText(/Assigned site/i), {
      target: { value: '11111111-1111-4111-8111-111111111111' },
    })
    fireEvent.change(screen.getByLabelText(/Gender/i), { target: { value: 'Male' } })
    fireEvent.change(screen.getByLabelText(/^City$/i), { target: { value: 'Pune' } })
    fireEvent.change(screen.getByLabelText(/^State$/i), { target: { value: 'Maharashtra' } })
    fireEvent.change(screen.getByLabelText(/^Country$/i), { target: { value: 'India' } })
    fireEvent.change(screen.getByLabelText(/^Pincode$/i), { target: { value: '411001' } })

    fireEvent.click(screen.getByRole('button', { name: /Create Account/i }))

    expect(await screen.findByRole('status')).toHaveTextContent('User account created and saved to PostgreSQL')
    expect(capturedPayloads).toHaveLength(1)
    expect(capturedPayloads[0]).toEqual({
      name: 'Rohan Patil',
      first_name: 'Rohan',
      last_name: 'Patil',
      email: 'rohan@company.com',
      password: 'Secret@123',
      role: 'reviewer',
      site_id: '11111111-1111-4111-8111-111111111111',
      company_id: '33333333-3333-4333-8333-333333333333',
      company_name: 'Skyline Construction Corp',
      supervision: 'Divyani Sharma',
      gender: 'Male',
      city: 'Pune',
      state: 'Maharashtra',
      country: 'India',
      pincode: '411001',
      is_active: true,
      address: {
        city: 'Pune',
        state: 'Maharashtra',
        country: 'India',
        pincode: '411001',
      },
    })

    expect(screen.getAllByText('Rohan Patil').length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText('Divyani Sharma').length).toBeGreaterThanOrEqual(2)
  })
})
