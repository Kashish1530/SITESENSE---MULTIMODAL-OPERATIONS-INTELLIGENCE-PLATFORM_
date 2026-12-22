"""Per-detection agent report generation workflow (Feature 4.12).

Takes each eligible detection, runs an independent traced agent execution that:
  1. Retrieves supporting visual evidence (`analyse_media` + persisted Media/Detection context)
  2. Retrieves governing policy context (`search_policies` + linked Rule/Finding policy refs)
  3. Invokes `generate_detection_report` and persists the result against the detection
     with detection_id, inspection_id, site_id, evidence, policy_reference, and trace metadata.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = str(_ROOT_DIR / "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from agentic.guardrails import scan_untrusted_content
from agentic.security import (
    ToolContext,
    authorization_error,
    get_tool_context,
    reset_tool_context,
    set_tool_context,
)
from agentic.tools import registry
from agentic.tools.generate_report import (
    evaluate_detection_eligibility,
    generate_detection_report_impl,
)
from agentic.tracing_bridge import ensure_root_trace, link_agent_run, log_flow_step, trace_span


def _build_policy_query(detection: Any, rule: Any = None) -> str:
    cls_label = str(getattr(detection, "class_name", "") or "safety").replace("_", " ")
    zone_label = str(getattr(detection, "zone", "") or "").strip()
    rule_ref = str(getattr(rule, "policy_ref", "") or "").strip() if rule is not None else ""
    rule_name = str(getattr(rule, "name", "") or "").strip() if rule is not None else ""
    parts = [cls_label, zone_label, rule_ref, rule_name, "safety compliance requirement"]
    return " ".join(p for p in parts if p)


def _run_tool_step(
    *,
    tool_name: str,
    arguments: Dict[str, Any],
    step_num: int,
    fn: Any,
) -> Dict[str, Any]:
    """Execute one workflow tool step inside a trace span and collect audit telemetry."""
    t0 = time.perf_counter()
    with trace_span("tool", f"tool.{tool_name}", {"tool": tool_name, "step": step_num}) as span:
        try:
            res = fn()
            if isinstance(res, dict) and "success" in res and "result" not in res:
                ok = bool(res.get("success", True))
                payload = res
            elif isinstance(res, dict) and "result" in res:
                ok = bool(res.get("success", True))
                payload = res.get("result") if ok else res.get("error")
                if isinstance(payload, dict) and payload.get("success") is False:
                    ok = False
            else:
                ok = True
                payload = res
        except Exception as exc:
            ok = False
            payload = {"error": str(exc)}
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if span is not None:
            span.set_attribute("success", ok)
            if not ok:
                span.status = "error"
                span.error = str(payload)
    return {
        "step": step_num,
        "iteration": 1,
        "tool": tool_name,
        "arguments": arguments,
        "status": "success" if ok else "error",
        "latency_ms": latency_ms,
        "result": payload,
    }


def run_detection_report_for_detection(
    detection_id: Any,
    *,
    user_id: Optional[str] = None,
    user_role: Optional[str] = "admin",
    site_ids: Optional[Iterable[Any]] = None,
    company_id: Optional[str] = None,
    tool_context: Optional[ToolContext] = None,
    export_pdf: bool = True,
    min_confidence: float = 0.0,
    only_violations: bool = False,
    force: bool = True,
    log_run: bool = True,
    db: Any = None,
    policy_cache: Optional[Dict[str, Dict[str, Any]]] = None,
    media_cache: Optional[Dict[tuple, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Execute one dedicated agent run for a single eligible detection and persist its report."""
    from agentic.core import log_agent_run_to_neon
    from app.db.session import SessionLocal
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media
    from app.models.system import Report
    from app.models.users_sites import Site
    from app.services.detection_report_service import DetectionReportService

    ctx = tool_context or get_tool_context() or ToolContext.create(
        user_id,
        user_role,
        site_ids=site_ids,
        company_id=company_id,
    )
    denial = authorization_error("generate_detection_report", ctx)
    if denial:
        return {
            "success": False,
            "eligible": False,
            "status": "failed",
            "authorization_denied": True,
            "error": denial.get("error"),
        }

    try:
        det_uuid = uuid.UUID(str(detection_id).strip())
    except (ValueError, TypeError):
        return {
            "success": False,
            "eligible": False,
            "status": "failed",
            "error": f"Invalid detection_id '{detection_id}'.",
        }

    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        row = (
            sess.query(Detection, Media, Inspection, Site)
            .join(Media, Media.id == Detection.media_id)
            .join(Inspection, Inspection.id == Media.inspection_id)
            .join(Site, Site.id == Inspection.site_id)
            .filter(Detection.id == det_uuid)
            .first()
        )
        if not row:
            return {
                "success": False,
                "eligible": False,
                "status": "failed",
                "detection_id": str(det_uuid),
                "error": f"Detection '{detection_id}' not found.",
            }

        detection, media, inspection, site = row
        if (
            ctx
            and ctx.company_id
            and not ctx.is_super_admin
            and str(site.company_id or "").strip() != str(ctx.company_id).strip()
        ):
            return {
                "success": False,
                "eligible": False,
                "status": "failed",
                "authorization_denied": True,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "error": "Access denied: detection belongs to a company outside your authorized scope.",
            }
        if ctx and not ctx.can_access_site(site.id, site_company_id=site.company_id):
            return {
                "success": False,
                "eligible": False,
                "status": "failed",
                "authorization_denied": True,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "error": "Access denied: detection belongs to a site outside your authorized scope.",
            }

        finding, rule = DetectionReportService._resolve_finding(sess, inspection.id, detection)
        linked_findings = DetectionReportService._linked_findings(
            sess, inspection.id, detection
        )
        conflicting_findings = DetectionReportService._conflicting_findings(
            linked_findings
        )

        if conflicting_findings:
            conflict_detail = "; ".join(
                f"{item['status']} ({item['rule_name'] or 'unnamed rule'})"
                for item in conflicting_findings
            )
            reason = f"Conflicting linked findings require human review: {conflict_detail}."
            with ensure_root_trace(
                "agent.run",
                service="agent",
                attributes={
                    "workflow": "detection_report",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                },
            ) as (active_trace, _created_root):
                trace_id = active_trace.trace_id if active_trace is not None else str(uuid.uuid4().hex)
                with trace_span(
                    "guardrail",
                    "agent.detection_report_conflict",
                    {
                        "detection_id": str(detection.id),
                        "reason": reason,
                        "finding_count": len(conflicting_findings),
                    },
                ) as conflict_span:
                    if conflict_span is not None:
                        conflict_span.status = "error"
                        conflict_span.error = reason
                trace_spans = active_trace.get_spans() if active_trace is not None else []
            return {
                "success": False,
                "eligible": True,
                "uncertain": True,
                "status": "uncertain",
                "reason": reason,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "trace_id": trace_id,
                "trace_spans": trace_spans,
                "tools_used": [],
                "sources_used": [
                    f"finding:{item['finding_id']} ({item['status']})"
                    for item in conflicting_findings
                ],
            }

        elig = evaluate_detection_eligibility(
            detection,
            media,
            finding=finding,
            min_confidence=min_confidence,
            only_violations=only_violations,
        )
        if not elig["eligible"]:
            reason = elig["reason"]
            with ensure_root_trace(
                "agent.run",
                service="agent",
                attributes={
                    "workflow": "detection_report",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                },
            ) as (active_trace, _created_root):
                trace_id = active_trace.trace_id if active_trace is not None else str(uuid.uuid4().hex)
                with trace_span(
                    "guardrail",
                    "agent.detection_report_ineligible",
                    {"detection_id": str(detection.id), "reason": reason},
                ) as eligibility_span:
                    if eligibility_span is not None:
                        eligibility_span.status = "error"
                        eligibility_span.error = reason
            return {
                "success": False,
                "eligible": False,
                "status": "skipped_ineligible",
                "reason": reason,
                "detection_id": str(detection.id),
                "inspection_id": str(inspection.id),
                "site_id": str(site.id),
                "trace_id": trace_id,
            }

        if not force:
            existing = (
                sess.query(Report)
                .filter(Report.detection_id == detection.id)
                .order_by(Report.created_at.desc())
                .first()
            )
            # Only a completed artifact is reusable. Failed/uncertain rows are
            # retained for status visibility but must remain retryable.
            if existing is not None and str(existing.status or "").lower() == "completed":
                trace_meta = existing.agent_run_trace if isinstance(existing.agent_run_trace, dict) else {}
                return {
                    "success": True,
                    "eligible": True,
                    "status": "skipped_existing",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                    "report_id": str(existing.id),
                    "policy_reference": existing.policy_reference,
                    "evidence": existing.evidence,
                    "download_url": trace_meta.get("download_url"),
                    "summary": existing.summary,
                    "agent_run_id": trace_meta.get("agent_run_id"),
                    "trace_id": trace_meta.get("trace_id"),
                    "tools_used": list(trace_meta.get("tools_used") or []),
                    "sources_used": list(trace_meta.get("sources_used") or []),
                }

        started = time.time()
        token = set_tool_context(ctx)
        try:
            with ensure_root_trace(
                "agent.run",
                service="agent",
                attributes={
                    "workflow": "detection_report",
                    "detection_id": str(detection.id),
                    "inspection_id": str(inspection.id),
                    "site_id": str(site.id),
                },
            ) as (active_trace, _created):
                trace_id = active_trace.trace_id if active_trace is not None else str(uuid.uuid4().hex)
                tool_trace: List[Dict[str, Any]] = []
                sources_used: List[str] = []

                with trace_span(
                    "agent",
                    "agent.orchestrator",
                    {
                        "workflow": "detection_report",
                        "detection_id": str(detection.id),
                        "site_id": str(site.id),
                    },
                ) as orch_span:
                    # Step 1: Retrieve supporting visual evidence
                    media_args = {
                        "site_id": str(site.id),
                        "inspection_id": str(inspection.id),
                        "media_id": str(media.id),
                        "class_name": detection.class_name,
                    }
                    media_cache_key = (str(media.id), str(detection.class_name or ""))
                    if media_cache is not None and media_cache_key in media_cache:
                        cached_step1 = dict(media_cache[media_cache_key])
                        cached_step1["step"] = 1
                        cached_step1["arguments"] = media_args
                        step1 = cached_step1
                    else:
                        step1 = _run_tool_step(
                            tool_name="analyse_media",
                            arguments=media_args,
                            step_num=1,
                            fn=lambda: registry.execute("analyse_media", media_args),
                        )
                        if (
                            media_cache is not None
                            and step1.get("status") == "success"
                            and isinstance(step1.get("result"), dict)
                        ):
                            media_cache[media_cache_key] = dict(step1)
                    tool_trace.append(step1)
                    visual_result = step1.get("result")
                    if step1.get("status") != "success" or not isinstance(visual_result, dict):
                        err_detail = (
                            str(visual_result.get("error")).strip()
                            if isinstance(visual_result, dict) and visual_result.get("error")
                            else ""
                        )
                        reason = (
                            f"Visual evidence analysis returned an error or malformed result: {err_detail}"
                            if err_detail
                            else "Visual evidence analysis returned an error or malformed result."
                        )
                        with trace_span(
                            "guardrail",
                            "agent.detection_report_invalid_visual_result",
                            {"reason": reason, "step_status": step1.get("status", "unknown")},
                        ) as failure_span:
                            if failure_span is not None:
                                failure_span.status = "error"
                                failure_span.error = reason
                        return {
                            "success": False,
                            "eligible": True,
                            "status": "failed",
                            "reason": reason,
                            "detection_id": str(detection.id),
                            "inspection_id": str(inspection.id),
                            "site_id": str(site.id),
                            "trace_id": trace_id,
                            "tools_used": [t["tool"] for t in tool_trace],
                            "sources_used": sources_used,
                            "tool_trace": tool_trace,
                            "trace_spans": active_trace.get_spans() if active_trace is not None else [],
                        }
                    blocked_injections: List[Dict[str, str]] = []

                    def _scan_field(value: Any, *, source: str) -> Any:
                        if not isinstance(value, str) or not value.strip():
                            return value
                        is_clean, reason, sanitized = scan_untrusted_content(value, source=source)
                        if not is_clean:
                            blocked_injections.append({"source": source, "reason": reason})
                            with trace_span(
                                "guardrail",
                                "agent.detection_report_injection_blocked",
                                {
                                    "detection_id": str(detection.id),
                                    "source": source,
                                    "reason": reason,
                                },
                            ) as inj_span:
                                if inj_span is not None:
                                    inj_span.status = "error"
                                    inj_span.error = reason
                        return sanitized

                    evidence_ctx: Dict[str, Any] = {
                        "media_id": str(media.id),
                        "media_path": media.path,
                        "annotated_path": media.annotated_path,
                        "filename": _scan_field(media.filename, source="media_filename"),
                        "zone": _scan_field(detection.zone, source="detection_zone"),
                        "bbox": list(detection.bbox or []),
                        "confidence": detection.confidence,
                    }
                    m_meta_raw = media.metadata_json if isinstance(media.metadata_json, dict) else {}
                    for meta_key in ("ocr_text", "caption", "notes", "summary", "text"):
                        if isinstance(m_meta_raw.get(meta_key), str) and m_meta_raw.get(meta_key).strip():
                            evidence_ctx[meta_key] = _scan_field(
                                m_meta_raw.get(meta_key), source=f"media_metadata.{meta_key}"
                            )
                    d_meta_raw = detection.metadata_json if isinstance(detection.metadata_json, dict) else {}
                    for det_meta_key in ("ocr_text", "notes", "summary"):
                        if isinstance(d_meta_raw.get(det_meta_key), str) and d_meta_raw.get(det_meta_key).strip():
                            evidence_ctx[det_meta_key] = _scan_field(
                                d_meta_raw.get(det_meta_key), source=f"detection_metadata.{det_meta_key}"
                            )
                    if isinstance(visual_result, dict):
                        for det_item in visual_result.get("detections") or []:
                            if str(det_item.get("detection_id") or "") == str(detection.id):
                                for k, v in det_item.items():
                                    if v is not None:
                                        evidence_ctx[k] = (
                                            _scan_field(v, source=f"analyse_media.{k}")
                                            if isinstance(v, str)
                                            else v
                                        )
                                break
                    sources_used.append(
                        f"media:{media.id} ({media.filename or media.path or 'evidence'})"
                    )
                    if media.annotated_path:
                        sources_used.append(f"annotated_media:{media.annotated_path}")

                    # Step 2: Retrieve policy context & citations
                    policy_query = _build_policy_query(detection, rule=rule)
                    pol_args = {"query": policy_query}
                    if policy_cache is not None and policy_query in policy_cache:
                        cached_step2 = dict(policy_cache[policy_query])
                        cached_step2["step"] = 2
                        cached_step2["arguments"] = pol_args
                        step2 = cached_step2
                    else:
                        step2 = _run_tool_step(
                            tool_name="search_policies",
                            arguments=pol_args,
                            step_num=2,
                            fn=lambda: registry.execute("search_policies", pol_args),
                        )
                        if (
                            policy_cache is not None
                            and step2.get("status") == "success"
                            and isinstance(step2.get("result"), dict)
                        ):
                            policy_cache[policy_query] = dict(step2)
                    tool_trace.append(step2)

                    policy_passages: List[str] = []
                    policy_citations: List[str] = []
                    pol_result = step2.get("result")
                    policy_result_malformed = (
                        step2.get("status") == "success"
                        and (
                            not isinstance(pol_result, dict)
                            or not isinstance(pol_result.get("found"), bool)
                        )
                    )
                    if isinstance(pol_result, dict) and pol_result.get("found") is True:
                        policy_hits = pol_result.get("results")
                        if not isinstance(policy_hits, list):
                            policy_result_malformed = True
                            policy_hits = []
                        for hit in policy_hits[:3]:
                            if not isinstance(hit, dict):
                                policy_result_malformed = True
                                continue
                            src_file = (
                                hit.get("source_file")
                                or hit.get("document_title")
                                or hit.get("policy_code")
                            )
                            page_no = hit.get("page_number")
                            heading = _scan_field(
                                str(hit.get("section_heading") or ""), source="policy_heading"
                            )
                            raw_snippet = str(
                                hit.get("summary") or hit.get("content") or hit.get("text") or ""
                            ).strip()
                            snippet = _scan_field(raw_snippet, source="policy_document")
                            if not src_file or page_no is None or not snippet:
                                policy_result_malformed = True
                                continue
                            cite = f"{src_file}, Page {page_no}"
                            policy_citations.append(cite)
                            sources_used.append(f"policy:{cite}")
                            policy_passages.append(f"[{cite}] {heading}: {snippet[:300]}".strip())

                    rule_ref = getattr(rule, "policy_ref", None) if rule is not None else None
                    if rule_ref:
                        sources_used.append(f"rule:{rule_ref}")

                    ref_parts: List[str] = []
                    if rule_ref:
                        ref_parts.append(str(rule_ref))
                    if policy_citations:
                        ref_parts.extend(policy_citations[:2])
                    resolved_policy_ref = " | ".join(dict.fromkeys(ref_parts)) if ref_parts else None
                    policy_context_usable = bool(policy_passages and policy_citations)
                    if not policy_context_usable and not rule_ref:
                        reason = (
                            "Policy retrieval returned malformed results. Compliance remains uncertain pending policy review."
                            if policy_result_malformed
                            else "Policy retrieval returned no usable governing clause, and no linked rule reference is available. Compliance remains uncertain pending policy review."
                        )
                        with trace_span(
                            "guardrail",
                            "agent.detection_report_policy_unavailable",
                            {
                                "detection_id": str(detection.id),
                                "reason": reason,
                                "policy_tool_status": step2.get("status", "unknown"),
                                "malformed_result": policy_result_malformed,
                            },
                        ) as policy_span:
                            if policy_span is not None:
                                policy_span.status = "error"
                                policy_span.error = reason
                        return {
                            "success": False,
                            "eligible": True,
                            "uncertain": True,
                            "status": "uncertain",
                            "reason": reason,
                            "detection_id": str(detection.id),
                            "inspection_id": str(inspection.id),
                            "site_id": str(site.id),
                            "trace_id": trace_id,
                            "tools_used": [t["tool"] for t in tool_trace],
                            "sources_used": list(dict.fromkeys(sources_used)),
                            "tool_trace": tool_trace,
                            "trace_spans": active_trace.get_spans() if active_trace is not None else [],
                        }
                    policy_context_text = "\n".join(policy_passages) or (
                        _scan_field(str(finding.reasoning or ""), source="finding_reasoning")
                        if finding is not None
                        else ""
                    )

                    tools_used = [t["tool"] for t in tool_trace] + ["generate_detection_report"]
                    sources_dedup = list(dict.fromkeys(sources_used))

                    # Step 3: Generate and persist the detection-level report
                    gen_args = {
                        "detection_id": str(detection.id),
                        "policy_reference": resolved_policy_ref,
                        "export_pdf": export_pdf,
                    }
                    step3 = _run_tool_step(
                        tool_name="generate_detection_report",
                        arguments=gen_args,
                        step_num=3,
                        fn=lambda: generate_detection_report_impl(
                            detection_id=str(detection.id),
                            policy_reference=resolved_policy_ref,
                            policy_context=policy_context_text,
                            sources_used=sources_dedup,
                            tools_used=tools_used,
                            evidence_context=evidence_ctx,
                            export_pdf=export_pdf,
                            min_confidence=min_confidence,
                            only_violations=only_violations,
                            trace_id=trace_id,
                            db=sess,
                        ),
                    )
                    tool_trace.append(step3)
                    gen_res = step3.get("result") if isinstance(step3.get("result"), dict) else {}

                    if not gen_res.get("success"):
                        reason = gen_res.get("error") or gen_res.get("reason") or "Detection report generation failed."
                        return {
                            "success": False,
                            "eligible": bool(gen_res.get("eligible", False)),
                            "uncertain": bool(gen_res.get("uncertain")),
                            "status": "uncertain" if gen_res.get("uncertain") else "failed",
                            "detection_id": str(detection.id),
                            "inspection_id": str(inspection.id),
                            "site_id": str(site.id),
                            "trace_id": trace_id,
                            "tools_used": [t["tool"] for t in tool_trace],
                            "sources_used": sources_dedup,
                            "error": reason,
                            "reason": reason,
                            "tool_trace": tool_trace,
                            "trace_spans": active_trace.get_spans() if active_trace is not None else [],
                        }

                    if not all(gen_res.get(key) for key in ("report_id", "evidence", "summary", "observation", "recommendation")):
                        reason = "Detection report tool returned malformed output; no complete report can be trusted."
                        with trace_span(
                            "guardrail",
                            "agent.detection_report_invalid_output",
                            {"detection_id": str(detection.id), "reason": reason},
                        ) as output_span:
                            if output_span is not None:
                                output_span.status = "error"
                                output_span.error = reason
                        return {
                            "success": False,
                            "eligible": True,
                            "status": "failed",
                            "reason": reason,
                            "detection_id": str(detection.id),
                            "inspection_id": str(inspection.id),
                            "site_id": str(site.id),
                            "trace_id": trace_id,
                            "tools_used": [t["tool"] for t in tool_trace],
                            "sources_used": sources_dedup,
                            "tool_trace": tool_trace,
                            "trace_spans": active_trace.get_spans() if active_trace is not None else [],
                        }

                    final_sources = list(dict.fromkeys(gen_res.get("sources_used") or sources_dedup))
                    elapsed = max(0.001, time.time() - started)
                    prompt_label = (
                        f"Generate compliance report for detection {detection.id} "
                        f"({detection.class_name}) in inspection {inspection.id}"
                    )
                    agent_run_id = None
                    if log_run:
                        # Prefer ORM audit persistence on the active DB session (works on both PostgreSQL & SQLite)
                        try:
                            from datetime import datetime, timedelta, timezone
                            from app.models.agent_review import ChatMessage

                            audit_uuid = uuid.uuid4()
                            completed_dt = datetime.now(timezone.utc)
                            started_dt = completed_dt - timedelta(seconds=elapsed)
                            uid_val = None
                            raw_uid = ctx.user_id if ctx else user_id
                            if raw_uid:
                                try:
                                    uid_val = uuid.UUID(str(raw_uid))
                                except (ValueError, TypeError):
                                    uid_val = None
                            tool_lat_ms = round(sum(float(t.get("latency_ms") or 0.0) for t in tool_trace), 2)
                            with sess.begin_nested():
                                audit_msg = ChatMessage(
                                    id=audit_uuid,
                                    user_message=prompt_label,
                                    assistant_response=str(gen_res.get("summary") or ""),
                                    route="hybrid",
                                    started_at=started_dt,
                                    completed_at=completed_dt,
                                    total_tokens=0,
                                    prompt_tokens=0,
                                    completion_tokens=0,
                                    agent_tool_calls_latency_ms=tool_lat_ms,
                                    total_latency_ms=round(elapsed * 1000.0, 2),
                                    token_source="deterministic_workflow",
                                    cost_usd=0.0,
                                    cost_source="deterministic_workflow",
                                    tool_name=[t["tool"] for t in tool_trace],
                                    result=[
                                        {
                                            "step": t["step"],
                                            "tool": t["tool"],
                                            "status": t["status"],
                                            "sources": final_sources,
                                        }
                                        for t in tool_trace
                                    ],
                                    user_id=uid_val,
                                    site_id=site.id,
                                    attached_media_id=media.id,
                                )
                                sess.add(audit_msg)
                                sess.flush()
                            agent_run_id = str(audit_uuid)
                        except Exception:
                            agent_run_id = log_agent_run_to_neon(
                                user_id=ctx.user_id if ctx else user_id,
                                question=prompt_label,
                                route="hybrid",
                                tools_called=tool_trace,
                                tokens=0,
                                cost=0.0,
                                latency=elapsed,
                                output=str(gen_res.get("summary") or ""),
                                token_source="deterministic_workflow",
                                cost_source="deterministic_workflow",
                            )
                    resolved_run_id = agent_run_id or str(uuid.uuid4())
                    if orch_span is not None:
                        orch_span.set_attribute("route", "hybrid")
                        orch_span.set_attribute("tools_count", len(tool_trace))
                        orch_span.set_attribute("report_id", gen_res.get("report_id"))
                        orch_span.set_attribute("agent_run_id", resolved_run_id)

                    # Update stored Report.agent_run_trace with the persisted agent_run_id & trace spans
                    stored_report = (
                        sess.query(Report)
                        .filter(Report.id == uuid.UUID(str(gen_res["report_id"])))
                        .first()
                    )
                    span_summaries = (
                        [
                            {
                                "name": s.get("name"),
                                "category": s.get("category"),
                                "status": s.get("status"),
                                "duration_ms": s.get("duration_ms"),
                            }
                            for s in active_trace.get_spans()
                        ]
                        if active_trace is not None
                        else []
                    )
                    if stored_report is not None:
                        updated_trace = dict(stored_report.agent_run_trace or {})
                        updated_trace.update({
                            "agent_run_id": resolved_run_id,
                            "trace_id": trace_id,
                            "tools_used": [t["tool"] for t in tool_trace],
                            "sources_used": final_sources,
                            "tool_steps": [
                                {
                                    "step": t["step"],
                                    "tool": t["tool"],
                                    "status": t["status"],
                                    "latency_ms": t["latency_ms"],
                                }
                                for t in tool_trace
                            ],
                            "blocked_injections": blocked_injections,
                            "spans": span_summaries,
                        })
                        stored_report.agent_run_trace = updated_trace
                        sess.commit()
                        sess.refresh(stored_report)

                    if agent_run_id:
                        link_agent_run(str(agent_run_id))

                    return {
                        "success": True,
                        "eligible": True,
                        "status": "generated",
                        "detection_id": str(detection.id),
                        "inspection_id": str(inspection.id),
                        "site_id": str(site.id),
                        "report_id": gen_res.get("report_id"),
                        "policy_reference": gen_res.get("policy_reference"),
                        "evidence": gen_res.get("evidence"),
                        "download_url": gen_res.get("download_url"),
                        "pdf_path": gen_res.get("pdf_path"),
                        "summary": gen_res.get("summary"),
                        "observation": gen_res.get("observation"),
                        "recommendation": gen_res.get("recommendation"),
                        "agent_run_id": resolved_run_id,
                        "trace_id": trace_id,
                        "tools_used": [t["tool"] for t in tool_trace],
                        "sources_used": final_sources,
                        "blocked_injections": blocked_injections,
                        "tool_trace": tool_trace,
                        "trace_spans": span_summaries,
                    }
        finally:
            reset_tool_context(token)
    finally:
        if owns_session:
            try:
                sess.close()
            except Exception:
                pass


def run_inspection_detection_reports_workflow(
    inspection_id: Any,
    *,
    user_id: Optional[str] = None,
    user_role: Optional[str] = "admin",
    site_ids: Optional[Iterable[Any]] = None,
    company_id: Optional[str] = None,
    tool_context: Optional[ToolContext] = None,
    export_pdf: bool = True,
    min_confidence: float = 0.0,
    only_violations: bool = False,
    force: bool = True,
    log_run: bool = True,
    db: Any = None,
    policy_cache: Optional[Dict[str, Dict[str, Any]]] = None,
    media_cache: Optional[Dict[tuple, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Trigger an independent agent report run for every eligible detection in an inspection."""
    from app.db.session import SessionLocal
    from app.models.computer_vision import Detection
    from app.models.inspections_media import Inspection, Media

    ctx = tool_context or get_tool_context() or ToolContext.create(
        user_id,
        user_role,
        site_ids=site_ids,
        company_id=company_id,
    )
    denial = authorization_error("generate_detection_report", ctx)
    if denial:
        return {
            "success": False,
            "authorization_denied": True,
            "error": denial.get("error"),
        }

    try:
        insp_uuid = uuid.UUID(str(inspection_id).strip())
    except (ValueError, TypeError):
        return {"success": False, "error": f"Invalid inspection_id '{inspection_id}'."}

    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        inspection = sess.query(Inspection).filter(Inspection.id == insp_uuid).first()
        if not inspection:
            return {"success": False, "error": f"Inspection '{inspection_id}' not found."}

        det_rows = (
            sess.query(Detection)
            .join(Media, Media.id == Detection.media_id)
            .filter(Media.inspection_id == insp_uuid)
            .order_by(Detection.created_at.asc())
            .all()
        )

        items: List[Dict[str, Any]] = []
        eligible_count = 0
        generated_count = 0
        skipped_count = 0
        uncertain_count = 0
        failed_count = 0
        batch_policy_cache: Dict[str, Dict[str, Any]] = {}
        batch_media_cache: Dict[tuple, Dict[str, Any]] = {}

        for det in det_rows:
            res = run_detection_report_for_detection(
                det.id,
                user_id=user_id,
                user_role=user_role,
                site_ids=site_ids,
                company_id=company_id,
                tool_context=ctx,
                export_pdf=export_pdf,
                min_confidence=min_confidence,
                only_violations=only_violations,
                force=force,
                log_run=log_run,
                db=sess,
                policy_cache=batch_policy_cache,
                media_cache=batch_media_cache,
            )
            if res.get("authorization_denied"):
                return {
                    "success": False,
                    "authorization_denied": True,
                    "error": res.get("error"),
                }
            if res.get("eligible"):
                eligible_count += 1
            st = res.get("status")
            if st == "generated":
                generated_count += 1
            elif st in ("skipped_ineligible", "skipped_existing"):
                skipped_count += 1
            elif st == "uncertain":
                uncertain_count += 1
            else:
                failed_count += 1
            items.append(res)

        return {
            "success": True,
            "inspection_id": str(inspection.id),
            "site_id": str(inspection.site_id),
            "total_detections": len(det_rows),
            "eligible_count": eligible_count,
            "generated_count": generated_count,
            "skipped_count": skipped_count,
            "uncertain_count": uncertain_count,
            "failed_count": failed_count,
            "items": items,
        }
    finally:
        if owns_session:
            try:
                sess.close()
            except Exception:
                pass
