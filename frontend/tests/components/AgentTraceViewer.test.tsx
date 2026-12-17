import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import AgentTraceViewer from '../../src/components/agents/AgentTraceViewer'
import { DEMO_USERS } from '../../src/data/users'
import {
  getAgentRunApi,
  getAgentRunStatsApi,
  getAgentRunToolCallsApi,
  getAgentRunsApi,
  type AgentRunStats,
  type AgentRunSummary,
} from '../../src/api/agentRuns'

vi.mock('../../src/api/agentRuns', () => ({
  getAgentRunsApi: vi.fn(),
  getAgentRunApi: vi.fn(),
  getAgentRunToolCallsApi: vi.fn(),
  getAgentRunStatsApi: vi.fn(),
}))

const admin = DEMO_USERS.find(user => user.role === 'admin')!

const run: AgentRunSummary = {
  id: 'run-0001',
  status: 'completed',
  route: 'policy',
  user_id: 'user-1',
  user_name: 'Trace Admin',
  session_id: 'session-1',
  site_id: 'site-1',
  site_name: 'Trace Warehouse',
  started_at: '2026-12-08T10:00:00.000Z',
  completed_at: '2026-12-08T10:00:01.000Z',
  latency_ms: 1200,
  total_tokens: 100,
  token_source: 'provider',
  cost_usd: null,
  cost_source: 'unavailable',
  tool_call_count: 2,
  error: null,
}

const stats: AgentRunStats = {
  window_days: 30,
  total_runs: 1,
  completed_runs: 1,
  failed_runs: 0,
  blocked_runs: 0,
  success_rate: 1,
  latency_sample_size: 1,
  avg_latency_ms: 1200,
  p50_latency_ms: null,
  p95_latency_ms: null,
  latency_percentiles_available: false,
  tokens_total: 100,
  token_reported_runs: 1,
  cost_total: null,
  cost_available: false,
  notes: [],
}

function mockPage(overrides: Partial<{ items: AgentRunSummary[]; total: number }> = {}) {
  vi.mocked(getAgentRunsApi).mockResolvedValue({
    items: overrides.items ?? [run],
    total: overrides.total ?? 1,
    limit: 10,
    offset: 0,
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  mockPage()
  vi.mocked(getAgentRunStatsApi).mockResolvedValue(stats)
  vi.mocked(getAgentRunApi).mockResolvedValue({
    ...run,
    input: 'What PPE is mandatory?',
    output: 'High-visibility vests and helmets.',
  })
  vi.mocked(getAgentRunToolCallsApi).mockResolvedValue([
    {
      id: 'call-2',
      step_index: 1,
      tool_name: 'second_tool',
      status: 'success',
      arguments: { query: 'select 1' },
      result: { ok: true },
      latency_ms: 12.5,
    },
    {
      id: 'call-1',
      step_index: 0,
      tool_name: 'search_policies',
      status: 'failure',
      arguments: { password: '<redacted>' },
      result: null,
      latency_ms: 7.5,
    },
  ])
})

afterEach(() => {
  cleanup()
})

describe('AgentTraceViewer', () => {
  it('renders persisted runs returned by the API', async () => {
    render(<AgentTraceViewer currentUser={admin} />)

    expect(screen.getByRole('heading', { name: 'Agent Trace Viewer' })).toBeInTheDocument()
    expect(await screen.findByText('Trace Admin')).toBeInTheDocument()
    expect(screen.getByText('Trace Warehouse')).toBeInTheDocument()
    expect(screen.getAllByText('completed').length).toBeGreaterThan(0)
    expect(screen.getAllByText('policy').length).toBeGreaterThan(0)
    expect(await screen.findByText('Runs (30d)')).toBeInTheDocument()
  })

  it('opens the preselected run from initialRunId on mount', async () => {
    render(<AgentTraceViewer currentUser={admin} initialRunId="run-0001" />)

    expect(await screen.findByText('High-visibility vests and helmets.')).toBeInTheDocument()
    expect(vi.mocked(getAgentRunApi)).toHaveBeenCalledWith('run-0001')
    expect(vi.mocked(getAgentRunToolCallsApi)).toHaveBeenCalledWith('run-0001')
  })

  it('shows an empty state when no runs exist', async () => {
    mockPage({ items: [], total: 0 })
    render(<AgentTraceViewer currentUser={admin} />)

    expect(await screen.findByText('No agent executions found')).toBeInTheDocument()
  })

  it('shows an error state with retry', async () => {
    vi.mocked(getAgentRunsApi).mockRejectedValueOnce(new Error('backend offline'))
    render(<AgentTraceViewer currentUser={admin} />)

    expect(await screen.findByText('Could not load agent executions.')).toBeInTheDocument()
    expect(screen.getByText('backend offline')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('shows an unauthorized state for 403 responses', async () => {
    vi.mocked(getAgentRunsApi).mockRejectedValueOnce(Object.assign(new Error('forbidden'), { status: 403 }))
    render(<AgentTraceViewer currentUser={admin} />)

    expect(
      await screen.findByText('You are not authorized to view agent executions.'),
    ).toBeInTheDocument()
  })

  it('opens a run and renders ordered tool-call details', async () => {
    render(<AgentTraceViewer currentUser={admin} />)

    fireEvent.click(await screen.findByText('Trace Admin'))

    expect(await screen.findByText('Execution detail')).toBeInTheDocument()
    expect(await screen.findByText('What PPE is mandatory?')).toBeInTheDocument()
    expect(screen.getByText('High-visibility vests and helmets.')).toBeInTheDocument()
    expect(screen.getByText('search_policies')).toBeInTheDocument()
    expect(screen.getByText('second_tool')).toBeInTheDocument()
    expect(screen.getByText('#0')).toBeInTheDocument()
    expect(screen.getByText('#1')).toBeInTheDocument()

    const toolItems = screen.getAllByRole('listitem')
    expect(toolItems).toHaveLength(2)
    expect(toolItems[0]).toHaveTextContent('search_policies')
    expect(toolItems[1]).toHaveTextContent('second_tool')
  })

  it('re-queries from offset 0 when a filter changes', async () => {
    render(<AgentTraceViewer currentUser={admin} />)
    await screen.findByText('Trace Admin')

    fireEvent.change(screen.getByLabelText('Filter by status'), {
      target: { value: 'blocked' },
    })

    await waitFor(() => {
      expect(getAgentRunsApi).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'blocked', offset: 0 }),
      )
    })
  })

  it('keeps the runs table scrollable and hides secondary columns on mobile', async () => {
    const { container } = render(<AgentTraceViewer currentUser={admin} />)
    await screen.findByText('Trace Admin')

    expect(container.querySelector('.overflow-x-auto')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'User' })).toHaveClass('hidden', 'lg:table-cell')
    expect(screen.getByRole('columnheader', { name: 'Site' })).toHaveClass('hidden', 'lg:table-cell')
    expect(screen.getByRole('columnheader', { name: 'Route' })).toHaveClass('hidden', 'sm:table-cell')
    expect(screen.getByRole('columnheader', { name: 'Latency' })).toHaveClass('hidden', 'md:table-cell')
    // Essential columns stay visible at every width.
    expect(screen.getByRole('columnheader', { name: 'Status' })).not.toHaveClass('hidden')
    expect(screen.getByRole('columnheader', { name: 'Tools' })).not.toHaveClass('hidden')
  })

  it('paginates with the current filters', async () => {
    mockPage({ total: 25 })
    render(<AgentTraceViewer currentUser={admin} />)
    await screen.findByText('Trace Admin')

    fireEvent.click(screen.getByRole('button', { name: 'Next' }))

    await waitFor(() => {
      expect(getAgentRunsApi).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 10, limit: 10 }),
      )
    })
  })
})
