/**
 * Agent execution trace API (M7.3).
 * Reuses the shared apiFetch wrapper for auth, refresh, and error handling.
 */

import { apiFetch } from './client'

export interface AgentRunSummary {
  id: string
  status: string
  route?: string | null
  user_id?: string | null
  user_name?: string | null
  session_id?: string | null
  site_id?: string | null
  site_name?: string | null
  started_at: string
  completed_at?: string | null
  latency_ms?: number | null
  total_tokens?: number | null
  token_source?: string | null
  cost_usd?: number | null
  cost_source?: string | null
  tool_call_count: number
  error?: string | null
}

export interface AgentRunDetail extends AgentRunSummary {
  input: string
  output?: string | null
  error_code?: string | null
}

export interface AgentToolCallItem {
  id: string
  step_index?: number | null
  tool_name: string
  status: string
  arguments: Record<string, unknown>
  result?: unknown
  latency_ms?: number | null
  created_at?: string | null
}

export interface AgentRunStats {
  window_days: number
  total_runs: number
  completed_runs: number
  failed_runs: number
  blocked_runs: number
  success_rate?: number | null
  latency_sample_size: number
  avg_latency_ms?: number | null
  p50_latency_ms?: number | null
  p95_latency_ms?: number | null
  latency_percentiles_available: boolean
  tokens_total?: number | null
  token_reported_runs: number
  cost_total?: number | null
  cost_available: boolean
  notes: string[]
}

export interface Paginated<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface AgentRunFilters {
  status?: string
  route?: string
  site_id?: string
  user_id?: string
  session_id?: string
  limit?: number
  offset?: number
}

function toQuery(params: AgentRunFilters): string {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      query.set(key, String(value))
    }
  })
  const text = query.toString()
  return text ? `?${text}` : ''
}

export async function getAgentRunsApi(
  params: AgentRunFilters = {},
): Promise<Paginated<AgentRunSummary>> {
  return apiFetch<Paginated<AgentRunSummary>>(`/agent-runs${toQuery(params)}`)
}

export async function getAgentRunApi(runId: string): Promise<AgentRunDetail> {
  return apiFetch<AgentRunDetail>(`/agent-runs/${runId}`)
}

export async function getAgentRunToolCallsApi(
  runId: string,
): Promise<AgentToolCallItem[]> {
  return apiFetch<AgentToolCallItem[]>(`/agent-runs/${runId}/tool-calls`)
}

export async function getAgentRunStatsApi(
  windowDays = 30,
): Promise<AgentRunStats> {
  return apiFetch<AgentRunStats>(`/agent-runs/stats?window_days=${windowDays}`)
}
