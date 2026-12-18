"""Observability services for Feature 7.5 (Cost & Latency) and Feature 7.6 (Drift Monitoring)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
import statistics
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_accessible_site_ids, verify_site_access
from app.models.agent_review import ChatMessage, ChatSession
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.system import Report, RequestTraceRecord
from app.models.users_sites import User
from app.schemas.observability import (
    CostLatencyOverviewResponse,
    CostVolumeProjection,
    DailyDriftPoint,
    DailySpendItem,
    DriftBaselineSummary,
    DriftMonitoringResponse,
    EndpointLatencyStat,
)

_REFUSAL_MARKERS = (
    "not contained in the",
    "cannot answer",
    "do not have enough",
    "insufficient evidence",
    "no matching policy",
    "outside my remit",
    "blocked by",
    "unable to verify",
    "cannot find any policy",
)


def _percentile(sorted_vals: List[float], fraction: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    pos = max(0.0, min(1.0, fraction)) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return round(sorted_vals[lo], 2)
    weight = pos - lo
    val = sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight
    return round(val, 2)


def _day_key(dt: Optional[datetime]) -> str:
    if dt is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d")


def _confidence_bucket(conf: float) -> str:
    if conf < 0.50:
        return "<0.50"
    if conf < 0.75:
        return "0.50-0.74"
    if conf < 0.90:
        return "0.75-0.89"
    return ">=0.90"


def _is_refusal_or_blocked(msg: ChatMessage) -> bool:
    route = str(getattr(msg, "route", "") or "").strip().lower()
    if route == "blocked":
        return True
    text = str(getattr(msg, "assistant_response", "") or "").lower()
    return any(marker in text for marker in _REFUSAL_MARKERS)


class ObservabilityService:
    """Computes tenant-scoped cost/latency aggregates and drift anomaly signals."""

    @staticmethod
    def _scope_site_ids(
        db: Session,
        current_user: User,
        site_id: Optional[uuid.UUID] = None,
    ) -> Optional[List[uuid.UUID]]:
        if site_id is not None:
            verify_site_access(site_id, current_user, db)
            return [site_id]
        if str(current_user.role or "").strip().lower() == "super_admin":
            return None
        return get_accessible_site_ids(db, current_user) or []

    @staticmethod
    def _scope_company_user_ids(db: Session, current_user: User) -> Optional[List[uuid.UUID]]:
        role = str(current_user.role or "").strip().lower()
        if role == "super_admin":
            return None
        if current_user.company_id is None:
            return [current_user.id]
        rows = db.query(User.id).filter(User.company_id == current_user.company_id).all()
        ids = [r[0] for r in rows]
        if current_user.id not in ids:
            ids.append(current_user.id)
        return ids

    @classmethod
    def get_cost_and_latency(
        cls,
        db: Session,
        current_user: User,
        *,
        site_id: Optional[uuid.UUID] = None,
        window_days: int = 30,
        stated_daily_questions: Optional[float] = None,
        stated_daily_inspections: Optional[float] = None,
    ) -> CostLatencyOverviewResponse:
        since = datetime.now(timezone.utc) - timedelta(days=window_days)
        allowed_sites = cls._scope_site_ids(db, current_user, site_id=site_id)
        allowed_users = cls._scope_company_user_ids(db, current_user)

        # 1. Per-endpoint p50 and p95 latency from RequestTraceRecord
        trace_q = db.query(RequestTraceRecord).filter(RequestTraceRecord.created_at >= since)
        if allowed_users is not None:
            trace_q = trace_q.filter(RequestTraceRecord.user_id.in_(allowed_users))
        trace_rows = trace_q.all()

        endpoint_durations: Dict[tuple[str, str], List[float]] = defaultdict(list)
        endpoint_errors: Dict[tuple[str, str], int] = defaultdict(int)
        for tr in trace_rows:
            method = str(tr.method or "GET").upper()
            path = str(tr.path or tr.root_name or "/unknown")
            key = (method, path)
            endpoint_durations[key].append(float(tr.total_duration_ms or 0.0))
            if str(tr.status or "").lower() != "ok" or (tr.status_code is not None and int(tr.status_code) >= 400):
                endpoint_errors[key] += 1

        endpoint_stats: List[EndpointLatencyStat] = []
        for (method, path), durs in sorted(endpoint_durations.items(), key=lambda kv: (-len(kv[1]), kv[0][1])):
            sorted_d = sorted(durs)
            cnt = len(sorted_d)
            err_cnt = endpoint_errors[(method, path)]
            endpoint_stats.append(
                EndpointLatencyStat(
                    method=method,
                    path=path,
                    request_count=cnt,
                    error_count=err_cnt,
                    error_rate=round(err_cnt / cnt, 4) if cnt else 0.0,
                    avg_latency_ms=round(sum(sorted_d) / cnt, 2),
                    p50_latency_ms=_percentile(sorted_d, 0.50),
                    p95_latency_ms=_percentile(sorted_d, 0.95),
                )
            )

        # 2. Chat / agent token & cost telemetry (site/company scoped)
        msg_q = (
            db.query(ChatMessage, ChatSession.site_id)
            .outerjoin(ChatSession, ChatSession.id == ChatMessage.session_id)
            .filter(ChatMessage.started_at >= since)
        )
        if allowed_sites is not None:
            if site_id is not None:
                msg_q = msg_q.filter(ChatSession.site_id == site_id)
            else:
                msg_q = msg_q.filter(
                    (ChatSession.site_id.in_(allowed_sites) if allowed_sites else False)
                    | (ChatMessage.user_id.in_(allowed_users) if allowed_users is not None else False)
                )
        msg_rows = msg_q.all()

        # 3. Inspections in window
        insp_q = db.query(Inspection).filter(
            Inspection.is_active.is_(True),
            Inspection.created_at >= since,
        )
        if allowed_sites is not None:
            insp_q = insp_q.filter(Inspection.site_id.in_(allowed_sites) if allowed_sites else False)
        insp_rows = insp_q.all()
        insp_ids = [i.id for i in insp_rows]

        # Include detection-level/inspection report token spend if present in Report.agent_run_trace
        report_cost_total = 0.0
        report_tokens_total = 0
        if insp_ids or allowed_sites is None:
            rep_q = db.query(Report).filter(Report.created_at >= since)
            if allowed_sites is not None:
                rep_q = rep_q.filter(
                    (Report.site_id.in_(allowed_sites) if allowed_sites else False)
                    | (Report.inspection_id.in_(insp_ids) if insp_ids else False)
                )
            for rep in rep_q.all():
                trace_meta = rep.agent_run_trace if isinstance(rep.agent_run_trace, dict) else {}
                if trace_meta.get("cost_usd") is not None:
                    try:
                        report_cost_total += float(trace_meta["cost_usd"])
                    except (TypeError, ValueError):
                        pass
                if trace_meta.get("total_tokens") is not None:
                    try:
                        report_tokens_total += int(trace_meta["total_tokens"])
                    except (TypeError, ValueError):
                        pass

        daily_buckets: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"cost_usd": 0.0, "tokens": 0, "agent_questions": 0, "inspections": 0}
        )

        agent_cost_total = 0.0
        agent_tokens_total = 0
        for msg, _sess_site in msg_rows:
            c = float(msg.cost_usd or 0.0)
            t = int(msg.total_tokens or 0)
            agent_cost_total += c
            agent_tokens_total += t
            dk = _day_key(msg.started_at or msg.created_at)
            daily_buckets[dk]["cost_usd"] += c
            daily_buckets[dk]["tokens"] += t
            daily_buckets[dk]["agent_questions"] += 1

        for insp in insp_rows:
            dk = _day_key(insp.created_at)
            daily_buckets[dk]["inspections"] += 1

        total_cost_usd = round(agent_cost_total + report_cost_total, 6)
        total_tokens = int(agent_tokens_total + report_tokens_total)
        questions_count = len(msg_rows)
        inspections_count = len(insp_rows)

        cost_per_question = round(agent_cost_total / questions_count, 6) if questions_count > 0 else 0.0
        # Cost per inspection attributes inspection report/CV/LLM runs + prorated site agent cost when inspections exist
        cost_per_inspection = (
            round((report_cost_total + (agent_cost_total if report_cost_total == 0.0 else 0.0)) / inspections_count, 6)
            if inspections_count > 0
            else 0.0
        )

        active_days = max(1, len(daily_buckets)) if daily_buckets else max(1, window_days)
        obs_daily_questions = round(questions_count / active_days, 4)
        obs_daily_inspections = round(inspections_count / active_days, 4)

        eff_daily_questions = (
            float(stated_daily_questions) if stated_daily_questions is not None else obs_daily_questions
        )
        eff_daily_inspections = (
            float(stated_daily_inspections) if stated_daily_inspections is not None else obs_daily_inspections
        )

        # Avoid double counting when agent_cost_total was proxied into cost_per_inspection
        eff_insp_unit = (
            round(report_cost_total / inspections_count, 6)
            if (inspections_count > 0 and report_cost_total > 0.0)
            else (cost_per_inspection if questions_count == 0 else 0.0)
        )
        stated_daily_spend = round(
            (eff_daily_questions * cost_per_question) + (eff_daily_inspections * eff_insp_unit),
            6,
        )
        if stated_daily_spend == 0.0 and total_cost_usd > 0.0:
            stated_daily_spend = round(total_cost_usd / active_days, 6)
        projected_monthly = round(stated_daily_spend * 30.0, 4)
        projected_monthly_10x = round(projected_monthly * 10.0, 4)

        daily_spend = [
            DailySpendItem(
                date=day,
                total_cost_usd=round(vals["cost_usd"], 6),
                total_tokens=int(vals["tokens"]),
                agent_questions=int(vals["agent_questions"]),
                inspections=int(vals["inspections"]),
            )
            for day, vals in sorted(daily_buckets.items())
        ]

        return CostLatencyOverviewResponse(
            window_days=window_days,
            site_id=site_id,
            total_requests_traced=len(trace_rows),
            total_tokens=total_tokens,
            total_cost_usd=total_cost_usd,
            agent_questions_count=questions_count,
            inspections_count=inspections_count,
            cost_per_agent_question_usd=cost_per_question,
            cost_per_inspection_usd=cost_per_inspection,
            endpoint_latencies=endpoint_stats,
            daily_spend=daily_spend,
            projection=CostVolumeProjection(
                window_days=window_days,
                observed_daily_agent_questions=obs_daily_questions,
                observed_daily_inspections=obs_daily_inspections,
                stated_daily_agent_questions=round(eff_daily_questions, 2),
                stated_daily_inspections=round(eff_daily_inspections, 2),
                cost_per_agent_question_usd=cost_per_question,
                cost_per_inspection_usd=cost_per_inspection,
                stated_daily_spend_usd=stated_daily_spend,
                projected_monthly_cost_usd=projected_monthly,
                projected_monthly_cost_10x_usd=projected_monthly_10x,
            ),
        )

    @classmethod
    def get_drift_report(
        cls,
        db: Session,
        current_user: User,
        *,
        site_id: Optional[uuid.UUID] = None,
        window_days: int = 30,
        z_threshold: float = 2.5,
    ) -> DriftMonitoringResponse:
        since = datetime.now(timezone.utc) - timedelta(days=window_days)
        allowed_sites = cls._scope_site_ids(db, current_user, site_id=site_id)
        allowed_users = cls._scope_company_user_ids(db, current_user)

        det_q = (
            db.query(Detection)
            .join(Media, Media.id == Detection.media_id)
            .join(Inspection, Inspection.id == Media.inspection_id)
            .filter(
                Inspection.is_active.is_(True),
                Media.is_active.is_(True),
                Detection.created_at >= since,
            )
        )
        if allowed_sites is not None:
            det_q = det_q.filter(Inspection.site_id.in_(allowed_sites) if allowed_sites else False)
        det_rows = det_q.all()

        msg_q = (
            db.query(ChatMessage)
            .outerjoin(ChatSession, ChatSession.id == ChatMessage.session_id)
            .filter(ChatMessage.started_at >= since)
        )
        if allowed_sites is not None:
            if site_id is not None:
                msg_q = msg_q.filter(ChatSession.site_id == site_id)
            else:
                msg_q = msg_q.filter(
                    (ChatSession.site_id.in_(allowed_sites) if allowed_sites else False)
                    | (ChatMessage.user_id.in_(allowed_users) if allowed_users is not None else False)
                )
        msg_rows = msg_q.all()

        det_by_day: Dict[str, List[float]] = defaultdict(list)
        for d in det_rows:
            det_by_day[_day_key(d.created_at)].append(float(d.confidence or 0.0))

        msg_by_day: Dict[str, List[ChatMessage]] = defaultdict(list)
        for m in msg_rows:
            msg_by_day[_day_key(m.started_at or m.created_at)].append(m)

        all_days = sorted(set(det_by_day.keys()) | set(msg_by_day.keys()))
        raw_points: List[DailyDriftPoint] = []
        for day in all_days:
            confs = det_by_day.get(day, [])
            msgs = msg_by_day.get(day, [])
            buckets = {"<0.50": 0, "0.50-0.74": 0, "0.75-0.89": 0, ">=0.90": 0}
            low_conf = 0
            for c in confs:
                buckets[_confidence_bucket(c)] += 1
                if c < 0.70:
                    low_conf += 1
            det_cnt = len(confs)
            avg_conf = round(sum(confs) / det_cnt, 4) if det_cnt else None
            low_rate = round(low_conf / det_cnt, 4) if det_cnt else 0.0

            refusals = sum(1 for m in msgs if _is_refusal_or_blocked(m))
            q_cnt = len(msgs)
            ref_rate = round(refusals / q_cnt, 4) if q_cnt else 0.0

            raw_points.append(
                DailyDriftPoint(
                    date=day,
                    detection_count=det_cnt,
                    avg_confidence=avg_conf,
                    low_confidence_count=low_conf,
                    low_confidence_rate=low_rate,
                    confidence_buckets=buckets,
                    agent_questions=q_cnt,
                    refusal_or_blocked_count=refusals,
                    refusal_rate=ref_rate,
                )
            )

        # Evaluate each day against leave-one-out baseline of other days in window
        flagged: List[DailyDriftPoint] = []
        for idx, pt in enumerate(raw_points):
            others = [p for j, p in enumerate(raw_points) if j != idx]
            if len(others) < 2:
                continue
            reasons: List[str] = []

            other_counts = [float(p.detection_count) for p in others if p.detection_count > 0 or pt.detection_count > 0]
            if len(other_counts) >= 2:
                base_mean_cnt = statistics.mean(other_counts)
                base_std_cnt = statistics.pstdev(other_counts) if len(other_counts) > 1 else 0.0
                if (
                    pt.detection_count >= 5
                    and base_mean_cnt > 0
                    and pt.detection_count >= max(base_mean_cnt + z_threshold * max(base_std_cnt, 1.0), base_mean_cnt * 2.5)
                ):
                    reasons.append(
                        f"detection_count_spike ({pt.detection_count} vs baseline avg {base_mean_cnt:.1f})"
                    )
                elif base_mean_cnt >= 5.0 and pt.detection_count <= base_mean_cnt * 0.2:
                    reasons.append(
                        f"detection_count_drop ({pt.detection_count} vs baseline avg {base_mean_cnt:.1f})"
                    )

            other_confs = [float(p.avg_confidence) for p in others if p.avg_confidence is not None and p.detection_count > 0]
            if pt.avg_confidence is not None and pt.detection_count >= 3 and len(other_confs) >= 2:
                base_conf_mean = statistics.mean(other_confs)
                base_conf_std = statistics.pstdev(other_confs) if len(other_confs) > 1 else 0.0
                if pt.avg_confidence <= base_conf_mean - max(0.15, z_threshold * max(base_conf_std, 0.02)):
                    reasons.append(
                        f"confidence_drop ({pt.avg_confidence:.2f} vs baseline {base_conf_mean:.2f})"
                    )

            other_low_rates = [float(p.low_confidence_rate) for p in others if p.detection_count > 0]
            if pt.detection_count >= 3 and len(other_low_rates) >= 2:
                base_low = statistics.mean(other_low_rates)
                if pt.low_confidence_rate - base_low >= 0.25 and pt.low_confidence_rate >= 0.40:
                    reasons.append(
                        f"low_confidence_spike ({pt.low_confidence_rate * 100:.1f}% vs baseline {base_low * 100:.1f}%)"
                    )

            other_refusals = [float(p.refusal_rate) for p in others if p.agent_questions > 0]
            if pt.agent_questions >= 3 and len(other_refusals) >= 2:
                base_ref = statistics.mean(other_refusals)
                if pt.refusal_rate - base_ref >= 0.25 and pt.refusal_rate >= 0.40:
                    reasons.append(
                        f"refusal_rate_spike ({pt.refusal_rate * 100:.1f}% vs baseline {base_ref * 100:.1f}%)"
                    )

            if reasons:
                pt.is_anomalous = True
                pt.severity = "high" if len(reasons) >= 2 else "medium"
                pt.anomaly_reasons = reasons
                flagged.append(pt)

        days_with_det = [p for p in raw_points if p.detection_count > 0]
        days_with_msg = [p for p in raw_points if p.agent_questions > 0]
        baseline = DriftBaselineSummary(
            days_observed=len(raw_points),
            avg_daily_detections=round(
                sum(p.detection_count for p in raw_points) / len(raw_points), 2
            )
            if raw_points
            else 0.0,
            avg_confidence=round(
                sum(float(p.avg_confidence or 0.0) for p in days_with_det) / len(days_with_det), 4
            )
            if days_with_det
            else None,
            avg_low_confidence_rate=round(
                sum(p.low_confidence_rate for p in days_with_det) / len(days_with_det), 4
            )
            if days_with_det
            else 0.0,
            avg_refusal_rate=round(
                sum(p.refusal_rate for p in days_with_msg) / len(days_with_msg), 4
            )
            if days_with_msg
            else 0.0,
        )

        return DriftMonitoringResponse(
            window_days=window_days,
            site_id=site_id,
            status="anomalous" if flagged else "healthy",
            anomalous_days_count=len(flagged),
            baseline=baseline,
            daily_metrics=raw_points,
            anomalous_days=flagged,
        )
