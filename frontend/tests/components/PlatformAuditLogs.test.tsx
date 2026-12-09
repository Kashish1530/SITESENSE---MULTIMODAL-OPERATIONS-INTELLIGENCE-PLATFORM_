import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import PlatformAuditLogs from '../../src/components/platform/PlatformAuditLogs'
import {
  createPlatformAuditEvent,
  generatePlatformAuditEventId,
  sortPlatformAuditEventsNewestFirst,
  type NewPlatformAuditEvent,
} from '../../src/data/platformAuditLogs'

const actor = { id: 'PLATFORM-ADMIN-002', name: 'Taylor Admin', email: 'taylor@platform.demo' }
const baseEvent: NewPlatformAuditEvent = {
  category: 'companies', action: 'company_created', actor,
  targetType: 'Company', targetId: 'COMPANY-001', targetName: 'Summit Demo Group',
  timestamp: '2026-06-01T12:00:00.000Z', details: { code: 'SUMMIT' },
}

afterEach(() => cleanup())

describe('PlatformAuditLogs', () => {
  it('creates events with unique IDs, actor, target details, and deterministic timestamps', () => {
    const event = createPlatformAuditEvent({ ...baseEvent, timestamp: new Date('2026-06-01T12:00:00.000Z') })
    expect(event.id).toBeTruthy()
    expect(event).toMatchObject({ actor, targetType: 'Company', targetId: 'COMPANY-001', targetName: 'Summit Demo Group', timestamp: '2026-06-01T12:00:00.000Z' })
    expect(generatePlatformAuditEventId()).not.toBe(generatePlatformAuditEventId())
  })

  it('sorts newest events first without changing the input array', () => {
    const older = createPlatformAuditEvent({ ...baseEvent, timestamp: '2026-05-01T00:00:00.000Z' }, 'older')
    const newer = createPlatformAuditEvent({ ...baseEvent, action: 'company_edited', timestamp: '2026-06-01T00:00:00.000Z' }, 'newer')
    const input = [older, newer]
    expect(sortPlatformAuditEventsNewestFirst(input).map(event => event.id)).toEqual(['newer', 'older'])
    expect(input[0].id).toBe('older')
  })

  it('searches by actor, action, and target and filters by category and action', () => {
    const company = createPlatformAuditEvent(baseEvent, 'company')
    const login = createPlatformAuditEvent({ ...baseEvent, category: 'authentication', action: 'platform_login', targetType: 'Platform Workspace', targetName: 'SiteSense Platform', targetId: actor.id, details: {} }, 'login')
    render(<PlatformAuditLogs events={[company, login]} />)

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search audit logs' }), { target: { value: 'Taylor Admin' } })
    expect(screen.getByText(/Company: Summit Demo Group/)).toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search audit logs' }), { target: { value: 'platform login' } })
    expect(screen.getByText(/SiteSense Platform/)).toBeInTheDocument()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search audit logs' }), { target: { value: 'COMPANY-001' } })
    expect(screen.getByText(/Summit Demo Group/)).toBeInTheDocument()

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search audit logs' }), { target: { value: '' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter audit logs by category' }), { target: { value: 'authentication' } })
    let eventList = screen.getByRole('list', { name: 'Platform audit events, newest first' })
    expect(within(eventList).getByText('Platform Login')).toBeInTheDocument()
    expect(within(eventList).queryByText('Company Created')).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter audit logs by category' }), { target: { value: 'all' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter audit logs by action' }), { target: { value: 'company_created' } })
    eventList = screen.getByRole('list', { name: 'Platform audit events, newest first' })
    expect(within(eventList).getByText('Company Created')).toBeInTheDocument()
    expect(within(eventList).queryByText('Platform Login')).not.toBeInTheDocument()
  })

  it('shows a useful empty state when no audit events are present', () => {
    render(<PlatformAuditLogs events={[]} />)
    expect(screen.queryByText(/reset when the app is reloaded/)).not.toBeInTheDocument()
    expect(screen.getByText('No audit events yet')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Audit Logs' })).queryByRole('button')).not.toBeInTheDocument()
  })

  it('formats event timestamps using the selected platform date format', () => {
    render(<PlatformAuditLogs events={[createPlatformAuditEvent(baseEvent, 'dated')]} dateFormat="DD/MM/YYYY" />)
    expect(screen.getByText(/01\/06\/2026/)).toBeInTheDocument()
  })
})
