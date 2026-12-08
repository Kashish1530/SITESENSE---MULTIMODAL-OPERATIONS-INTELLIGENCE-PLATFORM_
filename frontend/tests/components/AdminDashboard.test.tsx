import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import AdminDashboard from '../../src/components/admin/AdminDashboard'
import Overview from '../../src/components/dashboard/Overview'
import { INSPECTIONS } from '../../src/data/inspectionData'
import { DEMO_USERS } from '../../src/data/users'

afterEach(() => {
  cleanup()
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
