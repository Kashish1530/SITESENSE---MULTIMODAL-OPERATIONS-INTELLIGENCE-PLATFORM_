"""Pydantic schemas for Feature 7.5 (Cost & Latency Tracking) and Feature 7.6 (Drift Monitoring)."""

from __future__ import annotations

from typing import Dict, List, Optional
import uuid

from pydantic import BaseModel, Field


class EndpointLatencyStat(BaseModel):
    method: str
    path: str
    request_count: int
    error_count: int = 0
    error_rate: float = 0.0
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float


class DailySpendItem(BaseModel):
    date: str
    total_cost_usd: float
    total_tokens: int
    agent_questions: int
    inspections: int


class CostVolumeProjection(BaseModel):
    window_days: int
    observed_daily_agent_questions: float
    observed_daily_inspections: float
    stated_daily_agent_questions: float
    stated_daily_inspections: float
    cost_per_agent_question_usd: float
    cost_per_inspection_usd: float
    stated_daily_spend_usd: float
    projected_monthly_cost_usd: float
    projected_monthly_cost_10x_usd: float


class CostLatencyOverviewResponse(BaseModel):
    window_days: int
    site_id: Optional[uuid.UUID] = None
    total_requests_traced: int
    total_tokens: int
    total_cost_usd: float
    agent_questions_count: int
    inspections_count: int
    cost_per_agent_question_usd: float
    cost_per_inspection_usd: float
    endpoint_latencies: List[EndpointLatencyStat] = Field(default_factory=list)
    daily_spend: List[DailySpendItem] = Field(default_factory=list)
    projection: CostVolumeProjection


class DailyDriftPoint(BaseModel):
    date: str
    detection_count: int
    avg_confidence: Optional[float] = None
    low_confidence_count: int = 0
    low_confidence_rate: float = 0.0
    confidence_buckets: Dict[str, int] = Field(default_factory=dict)
    agent_questions: int = 0
    refusal_or_blocked_count: int = 0
    refusal_rate: float = 0.0
    is_anomalous: bool = False
    severity: str = "normal"
    anomaly_reasons: List[str] = Field(default_factory=list)


class DriftBaselineSummary(BaseModel):
    days_observed: int
    avg_daily_detections: float
    avg_confidence: Optional[float] = None
    avg_low_confidence_rate: float
    avg_refusal_rate: float


class DriftMonitoringResponse(BaseModel):
    window_days: int
    site_id: Optional[uuid.UUID] = None
    status: str = Field(description="healthy | anomalous")
    anomalous_days_count: int = 0
    baseline: DriftBaselineSummary
    daily_metrics: List[DailyDriftPoint] = Field(default_factory=list)
    anomalous_days: List[DailyDriftPoint] = Field(default_factory=list)
