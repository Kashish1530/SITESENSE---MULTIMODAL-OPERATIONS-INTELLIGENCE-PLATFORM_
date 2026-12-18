import { apiFetch } from './client'

export interface EndpointLatencyStat {
  method: string
  path: string
  request_count: number
  error_count: number
  error_rate: number
  avg_latency_ms: number
  p50_latency_ms: number
  p95_latency_ms: number
}

export interface DailySpendItem {
  date: string
  total_cost_usd: number
  total_tokens: number
  agent_questions: number
  inspections: number
}

export interface CostVolumeProjection {
  window_days: number
  observed_daily_agent_questions: number
  observed_daily_inspections: number
  stated_daily_agent_questions: number
  stated_daily_inspections: number
  cost_per_agent_question_usd: number
  cost_per_inspection_usd: number
  stated_daily_spend_usd: number
  projected_monthly_cost_usd: number
  projected_monthly_cost_10x_usd: number
}

export interface CostLatencyOverview {
  window_days: number
  site_id?: string | null
  total_requests_traced: number
  total_tokens: number
  total_cost_usd: number
  agent_questions_count: number
  inspections_count: number
  cost_per_agent_question_usd: number
  cost_per_inspection_usd: number
  endpoint_latencies: EndpointLatencyStat[]
  daily_spend: DailySpendItem[]
  projection: CostVolumeProjection
}

export interface DailyDriftPoint {
  date: string
  detection_count: number
  avg_confidence?: number | null
  low_confidence_count: number
  low_confidence_rate: number
  confidence_buckets: Record<string, number>
  agent_questions: number
  refusal_or_blocked_count: number
  refusal_rate: number
  is_anomalous: boolean
  severity: string
  anomaly_reasons: string[]
}

export interface DriftMonitoringOverview {
  window_days: number
  site_id?: string | null
  status: string
  anomalous_days_count: number
  daily_metrics: DailyDriftPoint[]
  anomalous_days: DailyDriftPoint[]
}

export async function getCostLatencyOverviewApi(
  windowDays = 30,
): Promise<CostLatencyOverview> {
  return apiFetch<CostLatencyOverview>(`/traces/observability/cost-latency?window_days=${windowDays}`)
}

export async function getDriftMonitoringApi(
  windowDays = 30,
): Promise<DriftMonitoringOverview> {
  return apiFetch<DriftMonitoringOverview>(`/traces/observability/drift?window_days=${windowDays}`)
}
